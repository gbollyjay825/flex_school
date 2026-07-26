# ruff: noqa: S101
from __future__ import annotations

import json
from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.core.files.storage import default_storage
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import (
    AnnualEnrolment,
    Guardian,
    Student,
    StudentGuardianRelationship,
)
from apps.billing import services
from apps.billing.documents import canonical_json
from apps.billing.models import (
    AdjustmentKind,
    BatchRecipientStatus,
    BatchRunKind,
    BatchRunStatus,
    BillingDocument,
    FeeSchedule,
    FeeScheduleScope,
    Invoice,
    InvoiceBatch,
    InvoiceBatchStatus,
    InvoiceState,
    PublicLinkAccessOutcome,
    PublicPaymentLinkAccess,
)
from apps.billing.services import (
    RecipientIssueError,
    create_fee_schedule_version,
    create_invoice_adjustment,
    create_public_payment_link,
    generate_invoice_document,
    process_invoice_batch,
    queue_invoice_batch,
    revoke_public_payment_link,
    void_invoice,
)
from apps.billing.tokens import payment_link_token_digest
from apps.core.errors import ConflictError, UnprocessableEntityError
from apps.jobs.models import OutboxEvent, OutboxStatus
from apps.jobs.services import process_outbox_event
from apps.rbac.models import AuditEvent
from tests.billing.conftest import (
    BillingContext,
    create_previewed_batch,
    create_published_schedule,
)
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)

pytestmark = pytest.mark.django_db


def _queue_and_process(context: BillingContext, batch: InvoiceBatch) -> Invoice:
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
    return Invoice.objects.get(batch=batch)


def test_preview_uses_only_server_derived_student_and_guardian_facts(
    api_client: APIClient,
    billing_context: BillingContext,
    idempotency_headers: object,
) -> None:
    schedule = create_published_schedule(billing_context)
    batch = InvoiceBatch.objects.create(
        school=billing_context.school,
        fee_schedule=schedule,
        fee_schedule_version=schedule.version,
        name="Authoritative audience",
        due_date=date(2026, 10, 15),
        created_by=billing_context.user,
    )
    url = f"/api/v1/schools/{billing_context.school.id}/invoice-batches/{batch.id}/preview"
    headers = idempotency_headers()  # type: ignore[operator]
    rejected = api_client.post(
        url,
        {
            "student_ids": [str(billing_context.student.id)],
            "recipients": [
                {
                    "student_id": str(billing_context.student.id),
                    "student_name": "Caller controlled",
                    "guardian_email": "attacker@example.invalid",
                }
            ],
            "subtotal_kobo": 1,
        },
        format="json",
        **headers,
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "validation_error"
    assert batch.recipients.count() == 0

    previewed = api_client.post(
        url,
        {"student_ids": [str(billing_context.student.id)]},
        format="json",
        **idempotency_headers(),  # type: ignore[operator]
    )
    assert previewed.status_code == 200, previewed.content
    recipient = batch.recipients.get()
    assert recipient.recipient_snapshot == {
        "student_id": str(billing_context.student.id),
        "student_number": "STU-1001",
        "student_name": "Adaeze Nwosu",
        "guardian_id": str(billing_context.guardian.id),
        "guardian_name": "Chidinma Nwosu",
        "guardian_email": "parent@example.invalid",
        "guardian_phone": "+2348000001001",
    }
    assert previewed.json()["subtotal_kobo"] == 30_000_00


def test_preview_rejects_cross_tenant_student_and_class_scope_mismatch(
    billing_context: BillingContext,
) -> None:
    other_school = create_school(slug=f"other-billing-{uuid4()}")
    other_student = Student.objects.create(
        school=other_school,
        student_number="OTHER-1",
        first_name="Other",
        last_name="Student",
    )
    batch = create_previewed_batch(billing_context)
    replacement = InvoiceBatch.objects.create(
        school=billing_context.school,
        fee_schedule=batch.fee_schedule,
        fee_schedule_version=batch.fee_schedule.version,
        name="Cross tenant attempt",
        due_date=date(2026, 10, 15),
        created_by=billing_context.user,
    )
    with pytest.raises(UnprocessableEntityError) as cross_tenant:
        services.preview_invoice_batch(
            school_id=billing_context.school.id,
            batch_id=replacement.id,
            student_ids=[other_student.id],
            actor=billing_context.user,
            request_id=str(uuid4()),
            ip_address=None,
        )
    assert cross_tenant.value.app_code == "invoice_recipients_not_found"
    assert replacement.recipients.count() == 0

    another_student = Student.objects.create(
        school=billing_context.school,
        student_number="STU-OUTSIDE",
        first_name="Outside",
        last_name="Class",
    )
    class_schedule = create_published_schedule(
        billing_context,
        scope=FeeScheduleScope.CLASS,
        target_id=billing_context.school_class.id,
    )
    class_batch = InvoiceBatch.objects.create(
        school=billing_context.school,
        fee_schedule=class_schedule,
        fee_schedule_version=class_schedule.version,
        name="Class-scoped batch",
        due_date=date(2026, 10, 15),
        created_by=billing_context.user,
    )
    with pytest.raises(UnprocessableEntityError) as outside_class:
        services.preview_invoice_batch(
            school_id=billing_context.school.id,
            batch_id=class_batch.id,
            student_ids=[another_student.id],
            actor=billing_context.user,
            request_id=str(uuid4()),
            ip_address=None,
        )
    assert outside_class.value.app_code == "recipient_outside_fee_schedule_scope"


def test_published_fee_schedule_is_versioned_and_immutable(
    billing_context: BillingContext,
) -> None:
    published = create_published_schedule(billing_context)
    published.name = "Tampered"
    with pytest.raises(RuntimeError, match="immutable"):
        published.save()
    item = published.items.first()
    assert item is not None
    item.amount_kobo = 1
    with pytest.raises(RuntimeError, match="immutable"):
        item.save()

    draft = create_fee_schedule_version(
        school_id=billing_context.school.id,
        schedule_id=published.id,
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    assert draft.version == 2
    assert draft.previous_version_id == published.id
    assert list(draft.items.values_list("amount_kobo", flat=True)) == [
        25_000_00,
        5_000_00,
    ]
    draft_item = draft.items.get(code="tuition")
    draft_item.amount_kobo = 26_000_00
    draft_item.save()
    assert published.items.get(code="tuition").amount_kobo == 25_000_00


def test_batch_submission_and_issuance_are_idempotent_and_outbox_backed(
    api_client: APIClient,
    billing_context: BillingContext,
    idempotency_headers: object,
) -> None:
    schedule = create_published_schedule(billing_context)
    create_url = f"/api/v1/schools/{billing_context.school.id}/invoice-batches"
    payload = {
        "fee_schedule_id": str(schedule.id),
        "name": "Idempotent batch",
        "due_date": "2026-10-15",
    }
    headers = idempotency_headers()  # type: ignore[operator]
    first = api_client.post(create_url, payload, format="json", **headers)
    replay = api_client.post(create_url, payload, format="json", **headers)
    assert first.status_code == replay.status_code == 201
    assert first.json()["id"] == replay.json()["id"]
    assert InvoiceBatch.objects.filter(name="Idempotent batch").count() == 1

    batch = InvoiceBatch.objects.get(id=first.json()["id"])
    services.preview_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        student_ids=[billing_context.student.id],
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    issue_url = f"/api/v1/schools/{billing_context.school.id}/invoice-batches/{batch.id}/issue"
    issue_headers = idempotency_headers()  # type: ignore[operator]
    issued = api_client.post(issue_url, {}, format="json", **issue_headers)
    issue_replay = api_client.post(issue_url, {}, format="json", **issue_headers)
    assert issued.status_code == issue_replay.status_code == 202
    assert issued.json()["id"] == issue_replay.json()["id"]
    run_id = issued.json()["id"]
    assert (
        OutboxEvent.objects.filter(
            topic="billing.invoice_batch.issue",
            deduplication_key=run_id,
        ).count()
        == 1
    )

    process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=run_id,
    )
    process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=run_id,
    )
    assert Invoice.objects.filter(batch=batch).count() == 1
    batch.refresh_from_db()
    assert batch.status == InvoiceBatchStatus.COMPLETED
    assert batch.issued_recipients == 1


def test_invoice_batch_outbox_handler_returns_safe_operational_metadata(
    billing_context: BillingContext,
) -> None:
    batch = create_previewed_batch(billing_context)
    run = queue_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        actor=billing_context.user,
        kind=BatchRunKind.ISSUE,
        request_id=str(uuid4()),
        ip_address=None,
    )
    event = OutboxEvent.objects.get(
        topic="billing.invoice_batch.issue",
        deduplication_key=str(run.id),
    )

    result = process_outbox_event(event.id)

    assert result.state == OutboxStatus.DISPATCHED
    assert result.result_metadata == {
        "external_id": str(run.id),
        "status": BatchRunStatus.COMPLETED,
        "processed_count": 1,
        "failed_count": 0,
    }
    event.refresh_from_db()
    assert event.status == OutboxStatus.DISPATCHED
    assert event.last_error_code == ""
    assert Invoice.objects.filter(batch=batch).count() == 1


def test_partial_failure_export_and_retry_issue_each_student_once(
    monkeypatch: pytest.MonkeyPatch,
    billing_context: BillingContext,
) -> None:
    second_student = Student.objects.create(
        school=billing_context.school,
        student_number="STU-1002",
        first_name="Chidi",
        last_name="Okafor",
    )
    AnnualEnrolment.objects.create(
        school=billing_context.school,
        student=second_student,
        academic_year=billing_context.year,
        school_class=billing_context.school_class,
        enrolled_on=date(2026, 9, 1),
    )
    second_guardian = Guardian.objects.create(
        school=billing_context.school,
        full_name="Ngozi Okafor",
        email="ngozi@example.invalid",
        normalized_email="ngozi@example.invalid",
    )
    StudentGuardianRelationship.objects.create(
        school=billing_context.school,
        student=second_student,
        guardian=second_guardian,
        is_billing_contact=True,
    )
    batch = create_previewed_batch(
        billing_context,
        student_ids=[billing_context.student.id, second_student.id],
    )
    failed_recipient = batch.recipients.get(student_id=second_student.id)
    original_issue = services._issue_recipient

    def fail_one_recipient(*, school_id: object, recipient_id: object, run_id: object) -> Invoice:
        if recipient_id == failed_recipient.id:
            raise RecipientIssueError("provider_unavailable", "Temporary issuance failure.")
        return original_issue(
            school_id=school_id,  # type: ignore[arg-type]
            recipient_id=recipient_id,  # type: ignore[arg-type]
            run_id=run_id,  # type: ignore[arg-type]
        )

    monkeypatch.setattr(services, "_issue_recipient", fail_one_recipient)
    first_run = queue_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        actor=billing_context.user,
        kind=BatchRunKind.ISSUE,
        request_id=str(uuid4()),
        ip_address=None,
    )
    first_run = process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=first_run.id,
    )
    assert first_run.status == BatchRunStatus.PARTIAL_FAILURE
    assert Invoice.objects.filter(batch=batch).count() == 1
    failed_recipient.refresh_from_db()
    assert failed_recipient.status == BatchRecipientStatus.FAILED
    assert failed_recipient.error_code == "provider_unavailable"

    monkeypatch.setattr(services, "_issue_recipient", original_issue)
    retry = queue_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        actor=billing_context.user,
        kind=BatchRunKind.RETRY,
        request_id=str(uuid4()),
        ip_address=None,
    )
    retry = process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=retry.id,
    )
    assert retry.status == BatchRunStatus.COMPLETED
    assert Invoice.objects.filter(batch=batch).count() == 2
    assert batch.recipients.filter(status=BatchRecipientStatus.ISSUED).count() == 2


def test_adjustment_void_and_delivery_history_are_append_only(
    billing_context: BillingContext,
) -> None:
    invoice = _queue_and_process(
        billing_context,
        create_previewed_batch(billing_context),
    )
    with pytest.raises(ConflictError):
        create_invoice_adjustment(
            school_id=billing_context.school.id,
            invoice_id=invoice.id,
            kind=AdjustmentKind.CREDIT,
            amount_kobo=invoice.original_amount_kobo + 1,
            reason="Invalid excessive credit",
            actor=billing_context.user,
            request_id=str(uuid4()),
            ip_address=None,
        )
    adjustment = create_invoice_adjustment(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        kind=AdjustmentKind.DEBIT,
        amount_kobo=1_000_00,
        reason="Late registration surcharge",
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    invoice.refresh_from_db()
    assert invoice.balance_kobo == 31_000_00
    with pytest.raises(RuntimeError, match="append-only"):
        adjustment.save()
    with pytest.raises(RuntimeError, match="cannot be deleted"):
        adjustment.delete()

    link, _token = create_public_payment_link(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        expires_at=timezone.now() + timedelta(days=30),
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    void_event = void_invoice(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        reason="Invoice issued to the wrong class",
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    invoice.refresh_from_db()
    link.refresh_from_db()
    assert invoice.state == InvoiceState.VOID
    assert invoice.balance_kobo == 0
    assert link.revoked_at is not None
    assert invoice.state_history.filter(current_state=InvoiceState.VOID).exists()
    with pytest.raises(RuntimeError, match="append-only"):
        void_event.save()


def test_invoice_document_is_stored_once_from_invoice_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: object,
    billing_context: BillingContext,
) -> None:
    invoice = _queue_and_process(
        billing_context,
        create_previewed_batch(billing_context),
    )
    monkeypatch.setattr(
        services,
        "render_invoice_pdf",
        lambda snapshot: b"%PDF-1.7\n" + canonical_json(snapshot),
    )
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        first = generate_invoice_document(
            school_id=billing_context.school.id,
            invoice_id=invoice.id,
            actor=billing_context.user,
        )
        with default_storage.open(first.storage_key, "rb") as stored:
            original_pdf = stored.read()
        new_schedule = create_fee_schedule_version(
            school_id=billing_context.school.id,
            schedule_id=invoice.fee_schedule_id_snapshot,
            actor=billing_context.user,
            request_id=str(uuid4()),
            ip_address=None,
        )
        replacement_item = new_schedule.items.get(code="tuition")
        replacement_item.amount_kobo = 99_000_00
        replacement_item.save()
        second = generate_invoice_document(
            school_id=billing_context.school.id,
            invoice_id=invoice.id,
            actor=billing_context.user,
        )
        with default_storage.open(second.storage_key, "rb") as stored:
            repeated_pdf = stored.read()
    assert first.id == second.id
    assert first.checksum_sha256 == second.checksum_sha256
    assert original_pdf == repeated_pdf
    assert b"2500000" in original_pdf
    assert b"9900000" not in original_pdf
    assert BillingDocument.objects.filter(invoice=invoice, document_type="invoice").count() == 1


def test_public_payment_links_are_hash_only_minimal_expiring_and_revocable(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    billing_context: BillingContext,
) -> None:
    invoice = _queue_and_process(
        billing_context,
        create_previewed_batch(billing_context),
    )
    link, token = create_public_payment_link(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        expires_at=timezone.now() + timedelta(days=30),
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    assert len(token) == 64
    assert link.token_digest == payment_link_token_digest(token)
    assert token not in link.token_digest
    assert token not in repr(link.__dict__)

    public = api_client.get(f"/api/v1/public/payment-links/{token}")
    assert public.status_code == 200
    assert set(public.json()) == {"invoice", "school"}
    assert set(public.json()["invoice"]) == {
        "id",
        "invoice_number",
        "currency",
        "amount_due_kobo",
        "due_date",
        "state",
    }
    assert public.json()["school"] == {"name": billing_context.school.name}
    assert public["Referrer-Policy"] == "no-referrer"
    assert public["Cache-Control"] == "no-store"
    assert PublicPaymentLinkAccess.objects.filter(
        payment_link=link,
        outcome=PublicLinkAccessOutcome.VIEWED,
    ).exists()

    expires_at = timezone.now() + timedelta(days=1)
    expired_link, expired_token = create_public_payment_link(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        expires_at=expires_at,
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    with monkeypatch.context() as expired_clock:
        expired_clock.setattr(
            timezone,
            "now",
            lambda: expires_at + timedelta(seconds=1),
        )
        assert api_client.get(f"/api/v1/public/payment-links/{expired_token}").status_code == 404
    assert PublicPaymentLinkAccess.objects.filter(
        payment_link=expired_link,
        outcome=PublicLinkAccessOutcome.EXPIRED,
    ).exists()

    revoke_public_payment_link(
        school_id=billing_context.school.id,
        link_id=link.id,
        reason="Parent requested a replacement link",
        actor=billing_context.user,
        request_id=str(uuid4()),
        ip_address=None,
    )
    assert api_client.get(f"/api/v1/public/payment-links/{token}").status_code == 404
    assert PublicPaymentLinkAccess.objects.filter(
        payment_link=link,
        outcome=PublicLinkAccessOutcome.REVOKED,
    ).exists()


def test_cross_tenant_access_is_hidden_and_unauthenticated_access_is_rejected(
    api_client: APIClient,
    billing_context: BillingContext,
) -> None:
    schedule = create_published_schedule(billing_context)
    outsider = create_user(
        email="outsider@example.invalid",
        subject="auth0|billing-outsider",
    )
    outsider_school = create_school(slug=f"outsider-{uuid4()}")
    create_membership(user=outsider, school=outsider_school)
    assign_role(user=outsider, role_code="bursar", school=outsider_school)
    authenticate(api_client, outsider)
    hidden = api_client.get(
        f"/api/v1/schools/{billing_context.school.id}/fee-schedules/{schedule.id}"
    )
    assert hidden.status_code == 404

    api_client.credentials()
    unauthenticated = api_client.get(
        f"/api/v1/schools/{billing_context.school.id}/fee-schedules/{schedule.id}"
    )
    assert unauthenticated.status_code == 401


def test_audit_evidence_is_recorded_for_material_financial_changes(
    billing_context: BillingContext,
) -> None:
    invoice = _queue_and_process(
        billing_context,
        create_previewed_batch(billing_context),
    )
    create_invoice_adjustment(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        kind=AdjustmentKind.DEBIT,
        amount_kobo=500_00,
        reason="Approved activity fee",
        actor=billing_context.user,
        request_id="audit-request",
        ip_address=None,
    )
    assert AuditEvent.objects.filter(
        school=billing_context.school,
        action="invoice.adjusted",
        target_id=str(invoice.id),
        request_id="audit-request",
    ).exists()


def test_fee_item_lifecycle_records_complete_non_sensitive_audit_evidence(
    api_client: APIClient,
    billing_context: BillingContext,
) -> None:
    school_id = billing_context.school.id
    create_schedule = api_client.post(
        f"/api/v1/schools/{school_id}/fee-schedules",
        {
            "name": "Audited fee schedule",
            "scope": "school",
            "items": [
                {
                    "code": "tuition",
                    "name": "Tuition",
                    "description": "Initial fee",
                    "amount_kobo": 2_500_000,
                    "mandatory": True,
                    "sort_order": 1,
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"schedule-audit-{uuid4()}",
        HTTP_X_REQUEST_ID="fee-schedule-create-request",
        REMOTE_ADDR="203.0.113.10",
    )
    assert create_schedule.status_code == 201, create_schedule.content
    schedule = FeeSchedule.objects.get(id=create_schedule.json()["id"])
    initial_item = schedule.items.get(code="tuition")
    initial_event = AuditEvent.objects.get(
        action="fee_schedule_item.created",
        target_id=str(initial_item.id),
    )
    assert initial_event.request_id == "fee-schedule-create-request"
    assert initial_event.ip_address == "203.0.113.10"
    assert initial_event.event_metadata == {
        "schedule_id": str(schedule.id),
        "schedule_version": 1,
        "amount_kobo": 2_500_000,
        "mandatory": True,
        "sort_order": 1,
    }

    item_collection = f"/api/v1/schools/{school_id}/fee-schedules/{schedule.id}/items"
    created = api_client.post(
        item_collection,
        {
            "code": "transport",
            "name": "Transport",
            "description": "No personal data belongs in audit history",
            "amount_kobo": 450_000,
            "mandatory": False,
            "sort_order": 2,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"fee-item-create-{uuid4()}",
        HTTP_X_REQUEST_ID="fee-item-create-request",
        REMOTE_ADDR="203.0.113.11",
    )
    assert created.status_code == 201, created.content
    item_id = created.json()["id"]
    item_path = f"{item_collection}/{item_id}"
    create_event = AuditEvent.objects.get(
        action="fee_schedule_item.created",
        target_id=item_id,
    )
    assert create_event.request_id == "fee-item-create-request"
    assert create_event.ip_address == "203.0.113.11"

    sensitive_marker = "student-parent@example.invalid should never be audited"
    updated = api_client.patch(
        item_path,
        {
            "description": sensitive_marker,
            "amount_kobo": 500_000,
            "mandatory": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"fee-item-update-{uuid4()}",
        HTTP_X_REQUEST_ID="fee-item-update-request",
        REMOTE_ADDR="203.0.113.12",
    )
    assert updated.status_code == 200, updated.content
    update_event = AuditEvent.objects.get(
        action="fee_schedule_item.updated",
        target_id=item_id,
    )
    assert update_event.request_id == "fee-item-update-request"
    assert update_event.ip_address == "203.0.113.12"
    assert update_event.event_metadata["changed_fields"] == [
        "amount_kobo",
        "description",
        "mandatory",
    ]
    assert sensitive_marker not in json.dumps(update_event.event_metadata)

    deleted = api_client.delete(
        item_path,
        HTTP_IDEMPOTENCY_KEY=f"fee-item-delete-{uuid4()}",
        HTTP_X_REQUEST_ID="fee-item-delete-request",
        REMOTE_ADDR="203.0.113.13",
    )
    assert deleted.status_code == 204, deleted.content
    delete_event = AuditEvent.objects.get(
        action="fee_schedule_item.deleted",
        target_id=item_id,
    )
    assert delete_event.request_id == "fee-item-delete-request"
    assert delete_event.ip_address == "203.0.113.13"
    assert delete_event.event_metadata == {
        "schedule_id": str(schedule.id),
        "schedule_version": 1,
        "amount_kobo": 500_000,
        "mandatory": True,
        "sort_order": 2,
    }
    assert not schedule.items.filter(id=item_id).exists()


def test_document_generation_and_authorized_download_are_audited_without_pii(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: object,
    billing_context: BillingContext,
) -> None:
    invoice = _queue_and_process(
        billing_context,
        create_previewed_batch(billing_context),
    )
    monkeypatch.setattr(
        services,
        "render_invoice_pdf",
        lambda snapshot: b"%PDF-audited-invoice",
    )
    monkeypatch.setattr(
        services,
        "render_statement_pdf",
        lambda snapshot: b"%PDF-audited-statement",
    )
    school_id = billing_context.school.id
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        generated_invoice = api_client.post(
            f"/api/v1/schools/{school_id}/invoices/{invoice.id}/pdf",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"invoice-document-{uuid4()}",
            HTTP_X_REQUEST_ID="invoice-document-request",
            REMOTE_ADDR="203.0.113.20",
        )
        assert generated_invoice.status_code == 201, generated_invoice.content
        generated_statement = api_client.post(
            f"/api/v1/schools/{school_id}/students/{billing_context.student.id}/statement",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"statement-document-{uuid4()}",
            HTTP_X_REQUEST_ID="statement-document-request",
            REMOTE_ADDR="203.0.113.21",
        )
        assert generated_statement.status_code == 201, generated_statement.content
        downloaded = api_client.get(
            (f"/api/v1/schools/{school_id}/billing-documents/{generated_invoice.json()['id']}"),
            HTTP_X_REQUEST_ID="billing-document-download-request",
            REMOTE_ADDR="203.0.113.22",
        )

    assert downloaded.status_code == 200
    assert downloaded["Cache-Control"] == "private, no-store, max-age=0"
    assert downloaded["Pragma"] == "no-cache"
    assert downloaded["X-Content-Type-Options"] == "nosniff"
    assert downloaded["X-Content-SHA256"] == generated_invoice.json()["checksum_sha256"]
    assert downloaded["ETag"] == (f'"sha256-{generated_invoice.json()["checksum_sha256"]}"')
    assert downloaded["Content-Security-Policy"] == "default-src 'none'; sandbox"

    invoice_event = AuditEvent.objects.get(
        action="billing_document.generated",
        target_id=generated_invoice.json()["id"],
    )
    statement_event = AuditEvent.objects.get(
        action="billing_document.generated",
        target_id=generated_statement.json()["id"],
    )
    download_event = AuditEvent.objects.get(
        action="billing_document.downloaded",
        target_id=generated_invoice.json()["id"],
    )
    assert invoice_event.request_id == "invoice-document-request"
    assert invoice_event.ip_address == "203.0.113.20"
    assert invoice_event.event_metadata["source_type"] == "invoice"
    assert statement_event.request_id == "statement-document-request"
    assert statement_event.ip_address == "203.0.113.21"
    assert statement_event.event_metadata["source_type"] == "student_statement"
    assert download_event.request_id == "billing-document-download-request"
    assert download_event.ip_address == "203.0.113.22"
    assert download_event.event_metadata["checksum_sha256"] == downloaded["X-Content-SHA256"]
    audit_payload = json.dumps(
        [
            invoice_event.event_metadata,
            statement_event.event_metadata,
            download_event.event_metadata,
        ]
    )
    assert billing_context.student.first_name not in audit_payload
    assert billing_context.guardian.email not in audit_payload
