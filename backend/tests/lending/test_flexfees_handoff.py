from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import (
    AcademicYear,
    AnnualEnrolment,
    Guardian,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
    YearGroup,
)
from apps.billing import services as billing_services
from apps.billing.models import BatchRunKind, FeeSchedule, FeeScheduleItem, Invoice, InvoiceBatch
from apps.billing.services import (
    create_public_payment_link,
    preview_invoice_batch,
    process_invoice_batch,
    publish_fee_schedule,
    queue_invoice_batch,
    revoke_public_payment_link,
)
from apps.lending.models import FLEXFEES_DESTINATION, FlexFeesHandoffEvent
from apps.rbac.models import RoleCode
from tests.conftest import assign_role, create_membership, create_school, create_user

pytestmark = pytest.mark.django_db


def _create_live_payment_link() -> tuple[Invoice, str, object, object]:
    user = create_user(
        email=f"bursar-{uuid4()}@example.invalid",
        subject=f"auth0|bursar-{uuid4()}",
        full_name="Billing Bursar",
    )
    school = create_school(slug=f"flexfees-{uuid4()}")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.BURSAR, school=school)
    year = AcademicYear.objects.create(
        school=school,
        name="2026/27",
        starts_on=date(2026, 9, 1),
        ends_on=date(2027, 7, 31),
        status="active",
    )
    year_group = YearGroup.objects.create(
        school=school,
        name="Primary 5",
        code="primary-5",
        sequence=5,
    )
    school_class = SchoolClass.objects.create(
        school=school,
        academic_year=year,
        year_group=year_group,
        name="Primary 5 A",
        code="primary-5-a",
    )
    student = Student.objects.create(
        school=school,
        student_number="FLEX-1001",
        first_name="Adaeze",
        last_name="Nwosu",
    )
    AnnualEnrolment.objects.create(
        school=school,
        student=student,
        academic_year=year,
        school_class=school_class,
        enrolled_on=date(2026, 9, 1),
    )
    guardian = Guardian.objects.create(
        school=school,
        full_name="Chidinma Nwosu",
        email="parent@example.invalid",
        normalized_email="parent@example.invalid",
        phone="+2348000001001",
        normalized_phone="+2348000001001",
    )
    StudentGuardianRelationship.objects.create(
        school=school,
        student=student,
        guardian=guardian,
        is_primary_contact=True,
        is_billing_contact=True,
    )
    schedule = FeeSchedule.objects.create(
        school=school,
        name="Term one tuition",
        academic_year_id=year.id,
        created_by=user,
    )
    FeeScheduleItem.objects.create(
        school=school,
        schedule=schedule,
        code="tuition",
        name="Tuition",
        amount_kobo=30_000_00,
    )
    schedule = publish_fee_schedule(
        school_id=school.id,
        schedule_id=schedule.id,
        actor=user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    batch = InvoiceBatch.objects.create(
        school=school,
        fee_schedule=schedule,
        fee_schedule_version=schedule.version,
        name="Term one invoices",
        due_date=timezone.localdate() + timedelta(days=30),
        created_by=user,
    )
    preview_invoice_batch(
        school_id=school.id,
        batch_id=batch.id,
        student_ids=[student.id],
        actor=user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    run = queue_invoice_batch(
        school_id=school.id,
        batch_id=batch.id,
        actor=user,
        kind=BatchRunKind.ISSUE,
        request_id=str(uuid4()),
        ip_address=None,
    )
    process_invoice_batch(
        school_id=school.id,
        batch_id=batch.id,
        run_id=run.id,
    )
    invoice = Invoice.objects.get(batch=batch)
    link, token = create_public_payment_link(
        school_id=school.id,
        invoice_id=invoice.id,
        expires_at=timezone.now() + timedelta(days=7),
        actor=user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    return invoice, token, link, user


def _handoff_url(token: str) -> str:
    return f"/api/v1/public/payment-links/{token}/flexfees-handoffs"


def test_handoff_returns_only_exact_external_url_without_mutating_finances(
    api_client: APIClient,
) -> None:
    invoice, token, link, _user = _create_live_payment_link()
    before = (invoice.state, invoice.paid_amount_kobo, invoice.balance_kobo)

    response = api_client.post(
        _handoff_url(token),
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="handoff-attempt-1",
    )

    assert response.status_code == 201
    assert response.json() == {"url": FLEXFEES_DESTINATION}
    destination = urlsplit(response.json()["url"])
    assert destination.scheme == "https"
    assert destination.netloc == "flexfees.lsq.app"
    assert destination.path == "/"
    assert parse_qsl(destination.query) == []
    assert destination.fragment == ""
    assert response["Cache-Control"] == "no-store"
    assert response["Referrer-Policy"] == "no-referrer"

    event = FlexFeesHandoffEvent.objects.get()
    assert event.payment_link_id == link.id
    assert event.invoice_id == invoice.id
    assert event.destination_url == FLEXFEES_DESTINATION
    assert event.actor_context == "public_payment_link"
    invoice.refresh_from_db()
    assert (invoice.state, invoice.paid_amount_kobo, invoice.balance_kobo) == before


def test_handoff_retry_is_idempotent_and_body_cannot_carry_financial_data(
    api_client: APIClient,
) -> None:
    _invoice, token, _link, _user = _create_live_payment_link()
    headers = {"HTTP_IDEMPOTENCY_KEY": "same-browser-retry"}

    first = api_client.post(_handoff_url(token), {}, format="json", **headers)
    replay = api_client.post(_handoff_url(token), {}, format="json", **headers)
    rejected = api_client.post(
        _handoff_url(token),
        {"amount_kobo": 1, "student_name": "Not accepted"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="invalid-payload",
    )

    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json() == {"url": FLEXFEES_DESTINATION}
    assert FlexFeesHandoffEvent.objects.count() == 1
    assert rejected.status_code == 422
    assert FlexFeesHandoffEvent.objects.count() == 1


def test_expired_or_revoked_links_never_create_handoff_events(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoice, expired_token, expired_link, user = _create_live_payment_link()
    after_expiry = expired_link.expires_at + timedelta(seconds=1)
    with monkeypatch.context() as clock:
        clock.setattr(billing_services.timezone, "now", lambda: after_expiry)
        expired = api_client.post(
            _handoff_url(expired_token),
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY="expired-link",
        )
    assert expired.status_code == 404

    active_link, active_token = create_public_payment_link(
        school_id=invoice.school_id,
        invoice_id=invoice.id,
        expires_at=timezone.now() + timedelta(days=3),
        actor=user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    revoke_public_payment_link(
        school_id=invoice.school_id,
        link_id=active_link.id,
        reason="Parent requested a replacement link",
        actor=user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    revoked = api_client.post(
        _handoff_url(active_token),
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="revoked-link",
    )

    assert revoked.status_code == 404
    assert FlexFeesHandoffEvent.objects.count() == 0


def test_handoff_event_is_append_only() -> None:
    _invoice, token, _link, _user = _create_live_payment_link()
    client = APIClient()
    response = client.post(
        _handoff_url(token),
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="append-only",
    )
    assert response.status_code == 201
    event = FlexFeesHandoffEvent.objects.get()
    event.request_id = "tampered"
    with pytest.raises(RuntimeError, match="append-only"):
        event.save()
    with pytest.raises(RuntimeError, match="cannot be deleted"):
        event.delete()
