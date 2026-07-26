from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from django.utils import timezone

from apps.billing.documents import canonical_json, checksum
from apps.billing.models import (
    BatchRecipientStatus,
    FeeSchedule,
    FeeScheduleScope,
    FeeScheduleStatus,
    Invoice,
    InvoiceBatch,
    InvoiceBatchRecipient,
    InvoiceBatchStatus,
    InvoiceState,
)
from apps.billing.services import create_public_payment_link
from apps.identity.models import School, SettlementReadiness, User


@dataclass(frozen=True)
class IssuedInvoiceContext:
    school: School
    user: User
    invoice: Invoice
    token: str


def issued_invoice_context(
    *,
    school: School,
    user: User,
    amount_kobo: int = 5_000_000,
    invoice_number: str = "INV-000001",
    student_id: UUID | None = None,
    guardian_id: UUID | None = None,
    guardian_name: str = "Test Guardian",
    guardian_email: str = "guardian@example.invalid",
    guardian_phone: str = "+2348012345678",
) -> IssuedInvoiceContext:
    resolved_student_id = student_id or UUID("00000000-0000-0000-0000-000000000101")
    resolved_guardian_id = guardian_id or UUID("00000000-0000-0000-0000-000000000102")
    snapshot = {
        "student_id": str(resolved_student_id),
        "student_number": "STU-001",
        "student_name": "Test Student",
        "guardian_id": str(resolved_guardian_id),
        "guardian_name": guardian_name,
        "guardian_email": guardian_email,
        "guardian_phone": guardian_phone,
    }
    fee_snapshot = [
        {
            "item_id": "00000000-0000-0000-0000-000000000103",
            "code": "tuition",
            "name": "Tuition",
            "description": "",
            "amount_kobo": amount_kobo,
            "mandatory": True,
            "sort_order": 0,
        }
    ]
    schedule = FeeSchedule.objects.create(
        school=school,
        name="Term fees",
        scope=FeeScheduleScope.SCHOOL,
        status=FeeScheduleStatus.PUBLISHED,
        published_at=timezone.now(),
        published_by=user,
        created_by=user,
    )
    batch = InvoiceBatch.objects.create(
        school=school,
        fee_schedule=schedule,
        name="Term invoice",
        due_date=timezone.localdate() + timedelta(days=30),
        status=InvoiceBatchStatus.COMPLETED,
        fee_schedule_version=1,
        fee_snapshot=fee_snapshot,
        fee_snapshot_checksum=checksum(canonical_json(fee_snapshot)),
        subtotal_kobo=amount_kobo,
        recipient_snapshot_checksum=checksum(canonical_json([snapshot])),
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
        recipient_snapshot_checksum=checksum(canonical_json(snapshot)),
        status=BatchRecipientStatus.ISSUED,
    )
    invoice = Invoice.objects.create(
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
        original_amount_kobo=amount_kobo,
        balance_kobo=amount_kobo,
        due_date=batch.due_date,
        state=InvoiceState.ISSUED,
        issued_at=timezone.now(),
    )
    _, token = create_public_payment_link(
        school_id=school.id,
        invoice_id=invoice.id,
        expires_at=timezone.now() + timedelta(days=7),
        actor=user,
        request_id="test-request",
        ip_address=None,
    )
    school.payment_subaccount_reference = "ACCT_TESTSCHOOL"
    school.settlement_readiness = SettlementReadiness.READY
    school.save(
        update_fields=[
            "payment_subaccount_reference",
            "settlement_readiness",
            "updated_at",
        ]
    )
    return IssuedInvoiceContext(school=school, user=user, invoice=invoice, token=token)
