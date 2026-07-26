# ruff: noqa: S101
from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import (
    AnnualEnrolment,
    Guardian,
    Student,
    StudentGuardianRelationship,
)
from apps.billing import services
from apps.billing.models import BatchRunKind, Invoice, InvoiceBatch
from apps.billing.services import (
    create_public_payment_link,
    generate_invoice_document,
    process_invoice_batch,
    queue_invoice_batch,
)
from apps.rbac.models import RoleCode
from tests.billing.conftest import BillingContext, create_previewed_batch
from tests.conftest import assign_role, authenticate, create_membership, create_user

pytestmark = pytest.mark.django_db


def _issue_family_invoices(
    context: BillingContext,
) -> tuple[
    object,
    StudentGuardianRelationship,
    InvoiceBatch,
    Invoice,
    Invoice,
    str,
]:
    parent = create_user(
        email="family-parent@example.invalid",
        subject=f"auth0|family-parent-{uuid4().hex}",
        full_name="Family Parent",
    )
    create_membership(user=parent, school=context.school)
    assign_role(user=parent, role_code=RoleCode.PARENT, school=context.school)
    context.guardian.user = parent
    context.guardian.save(update_fields=["user", "updated_at"])
    relationship = StudentGuardianRelationship.objects.get(
        school=context.school,
        guardian=context.guardian,
        student=context.student,
    )

    other_student = Student.objects.create(
        school=context.school,
        student_number="STU-OTHER-FAMILY",
        first_name="Other",
        last_name="Family",
    )
    AnnualEnrolment.objects.create(
        school=context.school,
        student=other_student,
        academic_year=context.year,
        school_class=context.school_class,
        enrolled_on=date(2026, 9, 1),
    )
    other_guardian = Guardian.objects.create(
        school=context.school,
        full_name="Other Guardian",
        email="other-family@example.invalid",
        normalized_email="other-family@example.invalid",
    )
    StudentGuardianRelationship.objects.create(
        school=context.school,
        student=other_student,
        guardian=other_guardian,
        is_billing_contact=True,
    )
    batch = create_previewed_batch(
        context,
        student_ids=[context.student.id, other_student.id],
    )
    run = queue_invoice_batch(
        school_id=context.school.id,
        batch_id=batch.id,
        actor=context.user,
        kind=BatchRunKind.ISSUE,
        request_id=str(uuid4()),
        ip_address=None,
    )
    process_invoice_batch(
        school_id=context.school.id,
        batch_id=batch.id,
        run_id=run.id,
    )
    own_invoice = Invoice.objects.get(batch=batch, student_id=context.student.id)
    other_invoice = Invoice.objects.get(batch=batch, student_id=other_student.id)
    _, own_token = create_public_payment_link(
        school_id=context.school.id,
        invoice_id=own_invoice.id,
        expires_at=timezone.now() + timedelta(days=7),
        actor=context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    create_public_payment_link(
        school_id=context.school.id,
        invoice_id=other_invoice.id,
        expires_at=timezone.now() + timedelta(days=7),
        actor=context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    return parent, relationship, batch, own_invoice, other_invoice, own_token


def test_parent_finance_reads_are_limited_to_active_guardian_relationships(
    api_client: APIClient,
    billing_context: BillingContext,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: object,
    settings: object,
) -> None:
    monkeypatch.setattr(services, "render_invoice_pdf", lambda snapshot: b"%PDF-family-invoice")
    monkeypatch.setattr(
        services,
        "render_statement_pdf",
        lambda snapshot: b"%PDF-family-statement",
    )
    settings.MEDIA_ROOT = str(tmp_path)  # type: ignore[attr-defined]
    parent, relationship, batch, own_invoice, other_invoice, own_token = _issue_family_invoices(
        billing_context
    )
    other_document = generate_invoice_document(
        school_id=billing_context.school.id,
        invoice_id=other_invoice.id,
        actor=billing_context.user,
    )
    authenticate(api_client, parent)
    base = f"/api/v1/schools/{billing_context.school.id}"

    invoices = api_client.get(f"{base}/invoices")
    assert invoices.status_code == 200
    assert [item["id"] for item in invoices.json()["items"]] == [str(own_invoice.id)]

    own_detail = api_client.get(f"{base}/invoices/{own_invoice.id}")
    assert own_detail.status_code == 200
    assert own_detail.json()["recipient_snapshot"]["student_id"] == str(billing_context.student.id)
    assert own_detail.json()["recipient_snapshot"]["guardian_id"] is None
    assert own_detail.json()["recipient_snapshot"]["guardian_email"] == ""
    assert all(event["actor_id"] is None for event in own_detail.json()["state_history"])
    assert all(
        event["provider_message_id"] == "" and event["failure_code"] == "" and event["detail"] == ""
        for event in own_detail.json()["delivery_history"]
    )
    hidden_detail = api_client.get(f"{base}/invoices/{other_invoice.id}")
    assert hidden_detail.status_code == 404

    own_pdf = api_client.post(
        f"{base}/invoices/{own_invoice.id}/pdf",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"family-pdf-{uuid4()}",
    )
    assert own_pdf.status_code == 201
    hidden_pdf = api_client.post(
        f"{base}/invoices/{other_invoice.id}/pdf",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"other-family-pdf-{uuid4()}",
    )
    assert hidden_pdf.status_code == 404

    own_statement = api_client.post(
        f"{base}/students/{billing_context.student.id}/statement",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"family-statement-{uuid4()}",
    )
    assert own_statement.status_code == 201
    hidden_statement = api_client.post(
        f"{base}/students/{other_invoice.student_id}/statement",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"other-family-statement-{uuid4()}",
    )
    assert hidden_statement.status_code == 404

    own_download = api_client.get(f"{base}/billing-documents/{own_pdf.json()['id']}")
    assert own_download.status_code == 200
    assert own_download["X-Content-SHA256"]
    assert own_download["Cache-Control"] == "private, no-store, max-age=0"
    assert own_download["Pragma"] == "no-cache"
    assert own_download["ETag"].startswith('"sha256-')
    assert own_download["Content-Security-Policy"] == "default-src 'none'; sandbox"
    hidden_download = api_client.get(f"{base}/billing-documents/{other_document.id}")
    assert hidden_download.status_code == 404

    own_links = api_client.get(f"{base}/invoices/{own_invoice.id}/payment-links")
    assert own_links.status_code == 200
    assert len(own_links.json()["items"]) == 1
    assert "token" not in own_links.json()["items"][0]
    own_link_id = own_links.json()["items"][0]["id"]
    hidden_links = api_client.get(f"{base}/invoices/{other_invoice.id}/payment-links")
    assert hidden_links.status_code == 404

    public_invoice = api_client.get(f"/api/v1/public/payment-links/{own_token}")
    assert public_invoice.status_code == 200
    assert public_invoice.json() == {
        "invoice": {
            "id": str(own_invoice.id),
            "invoice_number": own_invoice.invoice_number,
            "currency": "NGN",
            "amount_due_kobo": own_invoice.balance_kobo,
            "due_date": own_invoice.due_date.isoformat(),
            "state": own_invoice.state,
        },
        "school": {"name": billing_context.school.name},
    }

    assert api_client.get(f"{base}/invoice-batches").status_code == 403
    assert api_client.get(f"{base}/invoice-batches/{batch.id}").status_code == 403
    assert api_client.get(f"{base}/invoice-batches/{batch.id}/failures.csv").status_code == 403
    denied_adjustment = api_client.post(
        f"{base}/invoices/{own_invoice.id}/adjustments",
        {
            "kind": "credit",
            "amount_kobo": 100,
            "reason": "Parent must not mutate invoices",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"parent-adjustment-{uuid4()}",
    )
    assert denied_adjustment.status_code == 403
    assert (
        api_client.post(
            f"{base}/invoices/{own_invoice.id}/void",
            {"reason": "Parents cannot void invoices"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"parent-void-{uuid4()}",
        ).status_code
        == 403
    )
    assert (
        api_client.post(
            f"{base}/invoices/{own_invoice.id}/payment-links",
            {"expires_at": (timezone.now() + timedelta(days=3)).isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"parent-link-{uuid4()}",
        ).status_code
        == 403
    )
    assert (
        api_client.post(
            f"{base}/payment-links/{own_link_id}/revoke",
            {"reason": "Parents cannot revoke payment links"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"parent-link-revoke-{uuid4()}",
        ).status_code
        == 403
    )

    authenticate(api_client, billing_context.user)
    bursar_detail = api_client.get(f"{base}/invoices/{other_invoice.id}")
    assert bursar_detail.status_code == 200
    assert (
        bursar_detail.json()["recipient_snapshot"]["guardian_email"]
        == "other-family@example.invalid"
    )
    assert api_client.get(f"{base}/invoice-batches/{batch.id}").status_code == 200

    authenticate(api_client, parent)
    relationship.archived_at = timezone.now()
    relationship.save(update_fields=["archived_at", "updated_at"])
    after_revocation = api_client.get(f"{base}/invoices")
    assert after_revocation.status_code == 200
    assert after_revocation.json()["items"] == []
    assert api_client.get(f"{base}/invoices/{own_invoice.id}").status_code == 404


def test_teacher_cannot_use_finance_reads_or_enumerate_invoice_ids(
    api_client: APIClient,
    billing_context: BillingContext,
) -> None:
    _, _, _, own_invoice, _, _ = _issue_family_invoices(billing_context)
    teacher = create_user(
        email="finance-teacher@example.invalid",
        subject=f"auth0|finance-teacher-{uuid4().hex}",
    )
    create_membership(user=teacher, school=billing_context.school)
    assign_role(user=teacher, role_code=RoleCode.TEACHER, school=billing_context.school)
    authenticate(api_client, teacher)
    base = f"/api/v1/schools/{billing_context.school.id}"

    assert api_client.get(f"{base}/invoices").status_code == 403
    assert api_client.get(f"{base}/invoices/{own_invoice.id}").status_code == 403
