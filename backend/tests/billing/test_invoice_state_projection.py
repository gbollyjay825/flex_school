# ruff: noqa: S101
from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.conf import settings
from django.db import connection
from django.utils import timezone
from psycopg import sql

from apps.billing.models import (
    BatchRecipientStatus,
    DeliveryChannel,
    DeliveryStatus,
    FeeSchedule,
    FeeScheduleScope,
    FeeScheduleStatus,
    Invoice,
    InvoiceBatch,
    InvoiceBatchRecipient,
    InvoiceBatchStatus,
    InvoiceDeliveryEvent,
    InvoiceState,
)
from apps.billing.projections import project_invoice_delivery_state
from apps.billing.services import (
    process_invoice_batch,
    queue_invoice_batch,
    queue_invoice_delivery_retry,
)
from apps.billing.tasks import project_overdue_invoices
from apps.communications.billing_bridge import append_invoice_source_failure
from apps.identity.models import School, User
from tests.billing.conftest import BillingContext, create_previewed_batch
from tests.conftest import create_school, create_user
from tests.postgresql_roles import configured_runtime_roles

pytestmark = pytest.mark.django_db


def _issued_invoice(
    *,
    school: School,
    user: User,
    due_date: date,
    invoice_number: str,
    guardian_email: str = "guardian@example.invalid",
    guardian_phone: str = "+2348012345678",
) -> Invoice:
    schedule = FeeSchedule.objects.create(
        school=school,
        name=f"Schedule {invoice_number}",
        scope=FeeScheduleScope.SCHOOL,
        status=FeeScheduleStatus.PUBLISHED,
        published_at=timezone.now(),
        published_by=user,
        created_by=user,
    )
    fee_snapshot = [
        {
            "code": "tuition",
            "name": "Tuition",
            "amount_kobo": 100_000,
            "mandatory": True,
        }
    ]
    snapshot = {
        "student_id": str(uuid4()),
        "student_number": f"ST-{invoice_number}",
        "student_name": "Test Student",
        "guardian_id": str(uuid4()),
        "guardian_name": "Test Guardian",
        "guardian_email": guardian_email,
        "guardian_phone": guardian_phone,
    }
    batch = InvoiceBatch.objects.create(
        school=school,
        fee_schedule=schedule,
        name=f"Batch {invoice_number}",
        due_date=due_date,
        status=InvoiceBatchStatus.COMPLETED,
        fee_schedule_version=1,
        fee_snapshot=fee_snapshot,
        fee_snapshot_checksum="a" * 64,
        subtotal_kobo=100_000,
        recipient_snapshot_checksum="b" * 64,
        total_recipients=1,
        processed_recipients=1,
        issued_recipients=1,
        created_by=user,
    )
    recipient = InvoiceBatchRecipient.objects.create(
        school=school,
        batch=batch,
        student_id=snapshot["student_id"],
        recipient_snapshot=snapshot,
        recipient_snapshot_checksum="c" * 64,
        status=BatchRecipientStatus.ISSUED,
    )
    return Invoice.objects.create(
        school=school,
        batch=batch,
        batch_recipient=recipient,
        invoice_number=invoice_number,
        student_id=snapshot["student_id"],
        recipient_snapshot=snapshot,
        recipient_snapshot_checksum=recipient.recipient_snapshot_checksum,
        fee_schedule_id_snapshot=schedule.id,
        fee_schedule_version=1,
        fee_snapshot=fee_snapshot,
        fee_snapshot_checksum=batch.fee_snapshot_checksum,
        original_amount_kobo=100_000,
        balance_kobo=100_000,
        due_date=due_date,
        state=InvoiceState.ISSUED,
        issued_at=timezone.now(),
    )


def _queue_source(
    *,
    invoice: Invoice,
    channel: str,
    attempt_number: int = 1,
) -> InvoiceDeliveryEvent:
    return InvoiceDeliveryEvent.objects.create(
        school_id=invoice.school_id,
        invoice=invoice,
        channel=channel,
        status=DeliveryStatus.QUEUED,
        attempt_number=attempt_number,
    )


def _grant_overdue_task_test_access(worker_role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(worker_role))
        )
        for table, privileges in (
            ("identity_schools", "SELECT"),
            ("identity_memberships", "SELECT"),
            ("billing_invoices", "SELECT, UPDATE"),
            ("billing_invoice_state_events", "SELECT, INSERT"),
        ):
            cursor.execute(
                sql.SQL("GRANT {} ON TABLE {} TO {}").format(
                    sql.SQL(privileges),
                    sql.Identifier(table),
                    sql.Identifier(worker_role),
                )
            )


def test_invoice_without_a_deliverable_guardian_channel_fails_at_issue_once(
    billing_context: BillingContext,
) -> None:
    billing_context.guardian.email = ""
    billing_context.guardian.normalized_email = ""
    billing_context.guardian.phone = ""
    billing_context.guardian.normalized_phone = ""
    billing_context.guardian.save(
        update_fields=[
            "email",
            "normalized_email",
            "phone",
            "normalized_phone",
            "updated_at",
        ]
    )
    batch = create_previewed_batch(billing_context)
    run = queue_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        actor=billing_context.user,
        kind="issue",
        request_id="zero-channel-issue",
        ip_address=None,
    )

    process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=run.id,
    )
    invoice = Invoice.objects.get(batch=batch)
    assert invoice.state == InvoiceState.DELIVERY_FAILED
    assert invoice.delivery_history.count() == 0
    assert list(invoice.state_history.values_list("previous_state", "current_state", "reason")) == [
        (InvoiceState.DRAFT, InvoiceState.ISSUED, "Invoice batch issued"),
        (
            InvoiceState.ISSUED,
            InvoiceState.DELIVERY_FAILED,
            "Invoice has no deliverable guardian email or WhatsApp destination",
        ),
    ]

    process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=run.id,
    )
    assert invoice.state_history.count() == 2


def test_latest_attempts_project_delivery_failure_and_retry_recovery(
    billing_context: BillingContext,
) -> None:
    invoice = _issued_invoice(
        school=billing_context.school,
        user=billing_context.user,
        due_date=timezone.localdate() + timedelta(days=5),
        invoice_number="INV-DELIVERY-PROJECTION",
    )
    email = _queue_source(invoice=invoice, channel=DeliveryChannel.EMAIL)
    whatsapp = _queue_source(invoice=invoice, channel=DeliveryChannel.WHATSAPP)

    append_invoice_source_failure(
        source=email,
        failure_code="email_failed",
        detail="Email provider rejected the recipient.",
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.ISSUED

    append_invoice_source_failure(
        source=whatsapp,
        failure_code="whatsapp_failed",
        detail="WhatsApp provider rejected the recipient.",
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.DELIVERY_FAILED
    assert (
        invoice.state_history.filter(
            previous_state=InvoiceState.ISSUED,
            current_state=InvoiceState.DELIVERY_FAILED,
        ).count()
        == 1
    )

    append_invoice_source_failure(
        source=whatsapp,
        failure_code="whatsapp_failed",
        detail="Duplicate terminal provider event.",
    )
    assert invoice.state_history.count() == 1

    retry = queue_invoice_delivery_retry(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        channel=DeliveryChannel.EMAIL,
        actor=billing_context.user,
        reason="Guardian confirmed the email address.",
        request_id="delivery-retry",
        ip_address=None,
    )
    invoice.refresh_from_db()
    assert retry.attempt_number == 2
    assert invoice.state == InvoiceState.ISSUED

    append_invoice_source_failure(
        source=retry,
        failure_code="email_failed_again",
        detail="The second attempt also failed.",
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.DELIVERY_FAILED
    assert list(invoice.state_history.values_list("current_state", flat=True)) == [
        InvoiceState.DELIVERY_FAILED,
        InvoiceState.ISSUED,
        InvoiceState.DELIVERY_FAILED,
    ]


def test_retry_recovers_a_past_due_delivery_failure_to_overdue(
    billing_context: BillingContext,
) -> None:
    invoice = _issued_invoice(
        school=billing_context.school,
        user=billing_context.user,
        due_date=timezone.localdate() - timedelta(days=1),
        invoice_number="INV-OVERDUE-DELIVERY-RETRY",
        guardian_phone="",
    )
    source = _queue_source(invoice=invoice, channel=DeliveryChannel.EMAIL)
    append_invoice_source_failure(
        source=source,
        failure_code="email_failed",
        detail="The only delivery attempt failed.",
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.DELIVERY_FAILED

    queue_invoice_delivery_retry(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
        channel=DeliveryChannel.EMAIL,
        actor=billing_context.user,
        reason="Retry the corrected address.",
        request_id="overdue-delivery-retry",
        ip_address=None,
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.OVERDUE
    assert list(invoice.state_history.values_list("current_state", flat=True)) == [
        InvoiceState.DELIVERY_FAILED,
        InvoiceState.OVERDUE,
    ]


@pytest.mark.parametrize(
    ("state", "paid_amount_kobo", "balance_kobo", "voided"),
    [
        (InvoiceState.PART_PAID, 10_000, 90_000, False),
        (InvoiceState.PAID, 100_000, 0, False),
        (InvoiceState.VOID, 0, 0, True),
    ],
)
def test_delivery_failure_never_overrides_financial_or_void_precedence(
    billing_context: BillingContext,
    state: str,
    paid_amount_kobo: int,
    balance_kobo: int,
    voided: bool,
) -> None:
    invoice = _issued_invoice(
        school=billing_context.school,
        user=billing_context.user,
        due_date=timezone.localdate() - timedelta(days=1),
        invoice_number=f"INV-PRECEDENCE-{state}",
        guardian_phone="",
    )
    source = _queue_source(invoice=invoice, channel=DeliveryChannel.EMAIL)
    append_invoice_source_failure(
        source=source,
        failure_code="delivery_failed",
        detail="The only delivery attempt failed.",
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.DELIVERY_FAILED

    Invoice.objects.filter(id=invoice.id).update(
        state=state,
        paid_amount_kobo=paid_amount_kobo,
        balance_kobo=balance_kobo,
        voided_at=timezone.now() if voided else None,
    )
    history_count = invoice.state_history.count()
    project_invoice_delivery_state(
        school_id=billing_context.school.id,
        invoice_id=invoice.id,
    )
    invoice.refresh_from_db()
    assert invoice.state == state
    assert invoice.state_history.count() == history_count


def test_overdue_task_projects_all_tenants_once_and_is_routed_to_operations(
    billing_context: BillingContext,
) -> None:
    today = timezone.localdate()
    first = _issued_invoice(
        school=billing_context.school,
        user=billing_context.user,
        due_date=today - timedelta(days=1),
        invoice_number="INV-OVERDUE-FIRST",
    )
    future = _issued_invoice(
        school=billing_context.school,
        user=billing_context.user,
        due_date=today + timedelta(days=1),
        invoice_number="INV-FUTURE",
    )
    second_school = create_school(slug=f"overdue-second-{uuid4()}")
    second_user = create_user(
        email=f"overdue-owner-{uuid4()}@example.invalid",
        subject=f"auth0|{uuid4()}",
    )
    second = _issued_invoice(
        school=second_school,
        user=second_user,
        due_date=today - timedelta(days=2),
        invoice_number="INV-OVERDUE-SECOND",
    )

    result = project_overdue_invoices()
    assert result == {"schools_processed": 2, "invoices_marked": 2}
    first.refresh_from_db()
    second.refresh_from_db()
    future.refresh_from_db()
    assert first.state == second.state == InvoiceState.OVERDUE
    assert future.state == InvoiceState.ISSUED
    assert first.state_history.filter(current_state=InvoiceState.OVERDUE).count() == 1
    assert second.state_history.filter(current_state=InvoiceState.OVERDUE).count() == 1

    assert project_overdue_invoices() == {
        "schools_processed": 2,
        "invoices_marked": 0,
    }
    assert first.state_history.filter(current_state=InvoiceState.OVERDUE).count() == 1
    assert settings.CELERY_TASK_ROUTES["billing.project_overdue_invoices"] == {
        "queue": "operations"
    }
    schedule = settings.CELERY_BEAT_SCHEDULE["billing-project-overdue-invoices"]
    assert schedule == {
        "task": "billing.project_overdue_invoices",
        "schedule": 900.0,
        "options": {"queue": "operations"},
    }


@pytest.mark.django_db(transaction=True)
def test_overdue_task_runs_with_worker_identity_under_forced_postgresql_rls(
    billing_context: BillingContext,
) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only worker RLS test")
    worker_role = configured_runtime_roles().worker
    _grant_overdue_task_test_access(worker_role)
    invoice = _issued_invoice(
        school=billing_context.school,
        user=billing_context.user,
        due_date=timezone.localdate() - timedelta(days=1),
        invoice_number="INV-WORKER-RLS",
    )

    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(worker_role)))
    try:
        assert project_overdue_invoices()["invoices_marked"] == 1
    finally:
        with connection.cursor() as cursor:
            cursor.execute("RESET SESSION AUTHORIZATION")

    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.OVERDUE
    assert (
        invoice.state_history.filter(
            previous_state=InvoiceState.ISSUED,
            current_state=InvoiceState.OVERDUE,
        ).count()
        == 1
    )
