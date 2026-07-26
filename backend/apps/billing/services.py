from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, connection, transaction
from django.db.models import Max
from django.utils import timezone

from apps.billing.documents import (
    canonical_json,
    checksum,
    render_invoice_pdf,
    render_receipt_pdf,
    render_statement_pdf,
)
from apps.billing.models import (
    AdjustmentKind,
    BatchRecipientStatus,
    BatchRunKind,
    BatchRunStatus,
    BillingDocument,
    BillingDocumentType,
    DeliveryChannel,
    DeliveryStatus,
    FeeSchedule,
    FeeScheduleItem,
    FeeScheduleStatus,
    Invoice,
    InvoiceAdjustment,
    InvoiceBatch,
    InvoiceBatchRecipient,
    InvoiceBatchRun,
    InvoiceBatchStatus,
    InvoiceDeliveryEvent,
    InvoiceState,
    InvoiceStateEvent,
    InvoiceVoidEvent,
    PublicLinkAccessOutcome,
    PublicPaymentLink,
    PublicPaymentLinkAccess,
    SchoolInvoiceSequence,
)
from apps.billing.projections import (
    project_invoice_delivery_state,
    projected_invoice_state,
)
from apps.billing.recipients import resolve_invoice_recipients
from apps.billing.tokens import (
    is_valid_payment_link_token,
    payment_link_token,
    payment_link_token_digest,
)
from apps.billing.topics import BATCH_ISSUE_TOPIC, INVOICE_DELIVERY_TOPIC
from apps.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from apps.core.tenant import set_school_context
from apps.identity.models import School, User
from apps.jobs.services import enqueue_outbox
from apps.rbac.services import record_audit_event

logger = logging.getLogger(__name__)


class RecipientIssueError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message


def _fee_snapshot(schedule: FeeSchedule) -> tuple[list[dict[str, Any]], str, int]:
    items = list(schedule.items.order_by("sort_order", "code", "id"))
    if not items:
        raise UnprocessableEntityError(
            code="empty_fee_schedule",
            message="A fee schedule must contain at least one item.",
        )
    snapshot = [
        {
            "item_id": str(item.id),
            "code": item.code,
            "name": item.name,
            "description": item.description,
            "amount_kobo": item.amount_kobo,
            "mandatory": item.mandatory,
            "sort_order": item.sort_order,
        }
        for item in items
    ]
    total = sum(item.amount_kobo for item in items)
    return snapshot, checksum(canonical_json(snapshot)), total


@transaction.atomic
def publish_fee_schedule(
    *,
    school_id: UUID,
    schedule_id: UUID,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> FeeSchedule:
    set_school_context(school_id)
    try:
        schedule = FeeSchedule.objects.select_for_update().get(
            id=schedule_id,
            school_id=school_id,
        )
    except FeeSchedule.DoesNotExist as exc:
        raise NotFoundError(message="Fee schedule was not found.") from exc
    if schedule.status != FeeScheduleStatus.DRAFT:
        raise ConflictError(message="Only a draft fee schedule can be published.")
    _fee_snapshot(schedule)
    schedule.status = FeeScheduleStatus.PUBLISHED
    schedule.published_at = timezone.now()
    schedule.published_by = actor
    schedule.save(
        update_fields=[
            "status",
            "published_at",
            "published_by",
            "updated_at",
        ]
    )
    record_audit_event(
        actor=actor,
        school=schedule.school,
        action="fee_schedule.published",
        target_type="fee_schedule",
        target_id=str(schedule.id),
        metadata={"family_id": str(schedule.family_id), "version": schedule.version},
        request_id=request_id,
        ip_address=ip_address,
    )
    return schedule


@transaction.atomic
def create_fee_schedule_version(
    *,
    school_id: UUID,
    schedule_id: UUID,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> FeeSchedule:
    set_school_context(school_id)
    try:
        source = FeeSchedule.objects.select_for_update().get(
            id=schedule_id,
            school_id=school_id,
        )
    except FeeSchedule.DoesNotExist as exc:
        raise NotFoundError(message="Fee schedule was not found.") from exc
    if source.status == FeeScheduleStatus.DRAFT:
        raise ConflictError(message="Publish the current draft before creating a new version.")
    if FeeSchedule.objects.filter(
        school_id=school_id,
        family_id=source.family_id,
        status=FeeScheduleStatus.DRAFT,
    ).exists():
        raise ConflictError(message="This fee schedule already has an open draft version.")
    latest_version = (
        FeeSchedule.objects.filter(
            school_id=school_id,
            family_id=source.family_id,
        ).aggregate(value=Max("version"))["value"]
        or source.version
    )
    draft = FeeSchedule.objects.create(
        school_id=school_id,
        family_id=source.family_id,
        version=latest_version + 1,
        previous_version=source,
        name=source.name,
        description=source.description,
        scope=source.scope,
        target_id=source.target_id,
        academic_year_id=source.academic_year_id,
        term_id=source.term_id,
        effective_from=source.effective_from,
        effective_to=source.effective_to,
        created_by=actor,
    )
    FeeScheduleItem.objects.bulk_create(
        [
            FeeScheduleItem(
                school_id=school_id,
                schedule=draft,
                code=item.code,
                name=item.name,
                description=item.description,
                amount_kobo=item.amount_kobo,
                mandatory=item.mandatory,
                sort_order=item.sort_order,
            )
            for item in source.items.all()
        ]
    )
    record_audit_event(
        actor=actor,
        school=source.school,
        action="fee_schedule.version_created",
        target_type="fee_schedule",
        target_id=str(draft.id),
        metadata={
            "source_schedule_id": str(source.id),
            "family_id": str(source.family_id),
            "version": draft.version,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return draft


@transaction.atomic
def preview_invoice_batch(
    *,
    school_id: UUID,
    batch_id: UUID,
    student_ids: list[UUID],
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> InvoiceBatch:
    set_school_context(school_id)
    try:
        batch = (
            InvoiceBatch.objects.select_for_update()
            .select_related("fee_schedule", "school")
            .get(id=batch_id, school_id=school_id)
        )
    except InvoiceBatch.DoesNotExist as exc:
        raise NotFoundError(message="Invoice batch was not found.") from exc
    if batch.status not in {InvoiceBatchStatus.DRAFT, InvoiceBatchStatus.PREVIEWED}:
        raise ConflictError(message="This invoice batch can no longer be previewed.")
    if batch.fee_schedule.status != FeeScheduleStatus.PUBLISHED:
        raise ConflictError(message="Invoice batches require a published fee schedule.")
    if Invoice.objects.filter(batch=batch).exists():
        raise ConflictError(message="A batch with issued invoices cannot be re-previewed.")
    fee_snapshot, fee_checksum, subtotal = _fee_snapshot(batch.fee_schedule)
    recipients = resolve_invoice_recipients(
        school_id=school_id,
        schedule=batch.fee_schedule,
        student_ids=student_ids,
    )
    recipient_snapshots = [recipient.snapshot() for recipient in recipients]
    recipient_checksum = checksum(
        canonical_json(sorted(recipient_snapshots, key=lambda value: value["student_id"]))
    )
    InvoiceBatchRecipient.objects.filter(batch=batch).delete()
    InvoiceBatchRecipient.objects.bulk_create(
        [
            InvoiceBatchRecipient(
                school_id=school_id,
                batch=batch,
                student_id=recipient.student_id,
                recipient_snapshot=snapshot,
                recipient_snapshot_checksum=checksum(canonical_json(snapshot)),
            )
            for recipient, snapshot in zip(recipients, recipient_snapshots, strict=True)
        ]
    )
    batch.status = InvoiceBatchStatus.PREVIEWED
    batch.fee_schedule_version = batch.fee_schedule.version
    batch.fee_snapshot = fee_snapshot
    batch.fee_snapshot_checksum = fee_checksum
    batch.subtotal_kobo = subtotal
    batch.recipient_snapshot_checksum = recipient_checksum
    batch.total_recipients = len(recipients)
    batch.processed_recipients = 0
    batch.issued_recipients = 0
    batch.failed_recipients = 0
    batch.previewed_at = timezone.now()
    batch.queued_at = None
    batch.completed_at = None
    batch.save()
    record_audit_event(
        actor=actor,
        school=batch.school,
        action="invoice_batch.previewed",
        target_type="invoice_batch",
        target_id=str(batch.id),
        metadata={
            "recipient_count": len(recipients),
            "subtotal_kobo": subtotal,
            "fee_schedule_id": str(batch.fee_schedule_id),
            "fee_schedule_version": batch.fee_schedule_version,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return batch


@transaction.atomic
def queue_invoice_batch(
    *,
    school_id: UUID,
    batch_id: UUID,
    actor: User,
    kind: str,
    request_id: str,
    ip_address: str | None,
) -> InvoiceBatchRun:
    set_school_context(school_id)
    try:
        batch = (
            InvoiceBatch.objects.select_for_update()
            .select_related("school")
            .get(id=batch_id, school_id=school_id)
        )
    except InvoiceBatch.DoesNotExist as exc:
        raise NotFoundError(message="Invoice batch was not found.") from exc
    if kind == BatchRunKind.ISSUE:
        if batch.status != InvoiceBatchStatus.PREVIEWED:
            raise ConflictError(message="Only a previewed batch can be issued.")
    elif kind == BatchRunKind.RETRY:
        if batch.status not in {InvoiceBatchStatus.PARTIAL_FAILURE, InvoiceBatchStatus.FAILED}:
            raise ConflictError(message="Only a failed batch can be retried.")
        InvoiceBatchRecipient.objects.filter(
            batch=batch,
            status=BatchRecipientStatus.FAILED,
        ).update(
            status=BatchRecipientStatus.PENDING,
            error_code="",
            error_message="",
        )
    else:
        raise ValueError("Unsupported batch run kind")
    batch.status = InvoiceBatchStatus.QUEUED
    batch.queued_at = timezone.now()
    batch.completed_at = None
    batch.save(update_fields=["status", "queued_at", "completed_at", "updated_at"])
    run = InvoiceBatchRun.objects.create(
        school_id=school_id,
        batch=batch,
        kind=kind,
        requested_by=actor,
    )
    enqueue_outbox(
        topic=BATCH_ISSUE_TOPIC,
        deduplication_key=str(run.id),
        payload={
            "school_id": str(school_id),
            "batch_id": str(batch.id),
            "run_id": str(run.id),
        },
        queue="billing",
        school_id=school_id,
        aggregate_type="invoice_batch_run",
        aggregate_id=run.id,
    )
    record_audit_event(
        actor=actor,
        school=batch.school,
        action=f"invoice_batch.{kind}_queued",
        target_type="invoice_batch",
        target_id=str(batch.id),
        metadata={"run_id": str(run.id)},
        request_id=request_id,
        ip_address=ip_address,
    )
    return run


def _next_invoice_number(school_id: UUID, issued_at: datetime) -> str:
    SchoolInvoiceSequence.objects.get_or_create(school_id=school_id)
    sequence = SchoolInvoiceSequence.objects.select_for_update().get(school_id=school_id)
    value = sequence.next_value
    sequence.next_value = value + 1
    sequence.save(update_fields=["next_value", "updated_at"])
    return f"INV-{issued_at.year}-{value:08d}"


@transaction.atomic
def _issue_recipient(
    *,
    school_id: UUID,
    recipient_id: UUID,
    run_id: UUID,
) -> Invoice:
    set_school_context(school_id)
    recipient = (
        InvoiceBatchRecipient.objects.select_for_update()
        .select_related("batch", "batch__fee_schedule", "batch__school")
        .get(id=recipient_id, school_id=school_id)
    )
    existing = Invoice.objects.filter(batch_recipient=recipient).first()
    if existing is not None:
        if recipient.status != BatchRecipientStatus.ISSUED:
            InvoiceBatchRecipient.objects.filter(id=recipient.id).update(
                status=BatchRecipientStatus.ISSUED,
                error_code="",
                error_message="",
            )
        return existing
    snapshot = recipient.recipient_snapshot
    if not str(snapshot.get("student_name", "")).strip():
        raise RecipientIssueError(
            "recipient_name_missing",
            "The student name is missing from the recipient snapshot.",
        )
    batch = recipient.batch
    if not batch.fee_snapshot or batch.subtotal_kobo <= 0:
        raise RecipientIssueError(
            "fee_snapshot_invalid",
            "The batch fee snapshot is incomplete.",
        )
    issued_at = timezone.now()
    invoice_number = _next_invoice_number(school_id, issued_at)
    invoice = Invoice.objects.create(
        school_id=school_id,
        batch=batch,
        batch_recipient=recipient,
        invoice_number=invoice_number,
        student_id=recipient.student_id,
        recipient_snapshot=recipient.recipient_snapshot,
        recipient_snapshot_checksum=recipient.recipient_snapshot_checksum,
        fee_schedule_id_snapshot=batch.fee_schedule_id,
        fee_schedule_version=batch.fee_schedule_version,
        fee_snapshot=batch.fee_snapshot,
        fee_snapshot_checksum=batch.fee_snapshot_checksum,
        original_amount_kobo=batch.subtotal_kobo,
        balance_kobo=batch.subtotal_kobo,
        due_date=batch.due_date,
        notes_snapshot=batch.notes,
        state=InvoiceState.ISSUED,
        issued_at=issued_at,
    )
    InvoiceStateEvent.objects.create(
        school_id=school_id,
        invoice=invoice,
        previous_state=InvoiceState.DRAFT,
        current_state=InvoiceState.ISSUED,
        reason="Invoice batch issued",
        actor=InvoiceBatchRun.objects.get(id=run_id).requested_by,
    )
    channels: list[str] = []
    if str(snapshot.get("guardian_email", "")).strip():
        channels.append(DeliveryChannel.EMAIL)
    if str(snapshot.get("guardian_phone", "")).strip():
        channels.append(DeliveryChannel.WHATSAPP)
    for channel in channels:
        delivery_event = InvoiceDeliveryEvent.objects.create(
            school_id=school_id,
            invoice=invoice,
            channel=channel,
            status=DeliveryStatus.QUEUED,
            attempt_number=1,
            detail="Queued for the communications provider",
        )
        enqueue_outbox(
            topic=INVOICE_DELIVERY_TOPIC,
            deduplication_key=str(delivery_event.id),
            payload={
                "school_id": str(school_id),
                "invoice_id": str(invoice.id),
                "delivery_event_id": str(delivery_event.id),
                "channel": channel,
            },
            queue="communications",
            school_id=school_id,
            aggregate_type="invoice_delivery",
            aggregate_id=delivery_event.id,
        )
    invoice = project_invoice_delivery_state(
        school_id=school_id,
        invoice_id=invoice.id,
    )
    recipient.status = BatchRecipientStatus.ISSUED
    recipient.attempt_count += 1
    recipient.error_code = ""
    recipient.error_message = ""
    recipient.save(
        update_fields=[
            "status",
            "attempt_count",
            "error_code",
            "error_message",
            "updated_at",
        ]
    )
    return invoice


@transaction.atomic
def _mark_recipient_failed(
    *,
    school_id: UUID,
    recipient_id: UUID,
    code: str,
    message: str,
) -> None:
    set_school_context(school_id)
    recipient = InvoiceBatchRecipient.objects.select_for_update().get(
        id=recipient_id,
        school_id=school_id,
    )
    if recipient.status == BatchRecipientStatus.ISSUED:
        return
    recipient.status = BatchRecipientStatus.FAILED
    recipient.attempt_count += 1
    recipient.error_code = code
    recipient.error_message = message[:500]
    recipient.save(
        update_fields=[
            "status",
            "attempt_count",
            "error_code",
            "error_message",
            "updated_at",
        ]
    )


def process_invoice_batch(
    *,
    school_id: UUID,
    batch_id: UUID,
    run_id: UUID,
) -> InvoiceBatchRun:
    set_school_context(school_id)
    with transaction.atomic():
        try:
            run = (
                InvoiceBatchRun.objects.select_for_update()
                .select_related("batch")
                .get(id=run_id, school_id=school_id, batch_id=batch_id)
            )
        except InvoiceBatchRun.DoesNotExist as exc:
            raise NotFoundError(message="Invoice batch run was not found.") from exc
        if run.status == BatchRunStatus.COMPLETED:
            return run
        if run.status not in {
            BatchRunStatus.QUEUED,
            BatchRunStatus.PROCESSING,
            BatchRunStatus.PARTIAL_FAILURE,
            BatchRunStatus.FAILED,
        }:
            raise ConflictError(message="Invoice batch run cannot be processed.")
        InvoiceBatchRun.objects.filter(id=run.id).update(
            status=BatchRunStatus.PROCESSING,
            started_at=run.started_at or timezone.now(),
            error_code="",
            updated_at=timezone.now(),
        )
        InvoiceBatch.objects.filter(id=batch_id).update(
            status=InvoiceBatchStatus.PROCESSING,
            updated_at=timezone.now(),
        )
        recipient_ids = list(
            InvoiceBatchRecipient.objects.filter(
                batch_id=batch_id,
                school_id=school_id,
                status__in=[BatchRecipientStatus.PENDING, BatchRecipientStatus.FAILED],
            ).values_list("id", flat=True)
        )
    for recipient_id in recipient_ids:
        try:
            _issue_recipient(
                school_id=school_id,
                recipient_id=recipient_id,
                run_id=run_id,
            )
        except RecipientIssueError as exc:
            _mark_recipient_failed(
                school_id=school_id,
                recipient_id=recipient_id,
                code=exc.code,
                message=exc.safe_message,
            )
        except Exception:
            logger.exception(
                "invoice_batch_recipient_failed",
                extra={
                    "batch_id": str(batch_id),
                    "recipient_id": str(recipient_id),
                    "run_id": str(run_id),
                },
            )
            _mark_recipient_failed(
                school_id=school_id,
                recipient_id=recipient_id,
                code="invoice_issue_failed",
                message="Invoice issuance failed and can be retried.",
            )
    set_school_context(school_id)
    with transaction.atomic():
        batch = InvoiceBatch.objects.select_for_update().get(
            id=batch_id,
            school_id=school_id,
        )
        issued = InvoiceBatchRecipient.objects.filter(
            batch=batch,
            status=BatchRecipientStatus.ISSUED,
        ).count()
        failed = InvoiceBatchRecipient.objects.filter(
            batch=batch,
            status=BatchRecipientStatus.FAILED,
        ).count()
        processed = issued + failed
        if issued == batch.total_recipients:
            batch_status = InvoiceBatchStatus.COMPLETED
            run_status = BatchRunStatus.COMPLETED
        elif issued > 0:
            batch_status = InvoiceBatchStatus.PARTIAL_FAILURE
            run_status = BatchRunStatus.PARTIAL_FAILURE
        else:
            batch_status = InvoiceBatchStatus.FAILED
            run_status = BatchRunStatus.FAILED
        now = timezone.now()
        InvoiceBatch.objects.filter(id=batch.id).update(
            status=batch_status,
            processed_recipients=processed,
            issued_recipients=issued,
            failed_recipients=failed,
            completed_at=now,
            updated_at=now,
        )
        InvoiceBatchRun.objects.filter(id=run_id).update(
            status=run_status,
            completed_at=now,
            error_code="" if failed == 0 else "recipient_failures",
            updated_at=now,
        )
        return InvoiceBatchRun.objects.get(id=run_id)


def _state_for_balance(invoice: Invoice, balance: int) -> str:
    state, _reason = projected_invoice_state(
        invoice,
        balance_kobo=balance,
    )
    return state


@transaction.atomic
def create_invoice_adjustment(
    *,
    school_id: UUID,
    invoice_id: UUID,
    kind: str,
    amount_kobo: int,
    reason: str,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> InvoiceAdjustment:
    set_school_context(school_id)
    try:
        invoice = (
            Invoice.objects.select_for_update()
            .select_related("school")
            .get(id=invoice_id, school_id=school_id)
        )
    except Invoice.DoesNotExist as exc:
        raise NotFoundError(message="Invoice was not found.") from exc
    if invoice.state == InvoiceState.VOID:
        raise ConflictError(message="A void invoice cannot be adjusted.")
    signed = amount_kobo if kind == AdjustmentKind.DEBIT else -amount_kobo
    new_adjustment_total = invoice.adjustment_total_kobo + signed
    new_total = invoice.original_amount_kobo + new_adjustment_total
    if new_total < invoice.paid_amount_kobo:
        raise ConflictError(
            code="adjustment_exceeds_outstanding_liability",
            message="The adjustment would reduce the invoice below its allocated payments.",
        )
    new_balance = new_total - invoice.paid_amount_kobo
    adjustment = InvoiceAdjustment.objects.create(
        school_id=school_id,
        invoice=invoice,
        kind=kind,
        amount_kobo=amount_kobo,
        signed_amount_kobo=signed,
        reason=reason,
        created_by=actor,
        resulting_balance_kobo=new_balance,
    )
    previous_state = invoice.state
    new_state = _state_for_balance(invoice, new_balance)
    now = timezone.now()
    Invoice.objects.filter(id=invoice.id).update(
        adjustment_total_kobo=new_adjustment_total,
        balance_kobo=new_balance,
        state=new_state,
        updated_at=now,
    )
    if new_state != previous_state:
        InvoiceStateEvent.objects.create(
            school_id=school_id,
            invoice=invoice,
            previous_state=previous_state,
            current_state=new_state,
            reason="Invoice adjustment changed the balance",
            actor=actor,
        )
    record_audit_event(
        actor=actor,
        school=invoice.school,
        action="invoice.adjusted",
        target_type="invoice",
        target_id=str(invoice.id),
        metadata={
            "adjustment_id": str(adjustment.id),
            "kind": kind,
            "amount_kobo": amount_kobo,
            "reason": reason,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return adjustment


@transaction.atomic
def void_invoice(
    *,
    school_id: UUID,
    invoice_id: UUID,
    reason: str,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> InvoiceVoidEvent:
    set_school_context(school_id)
    try:
        invoice = (
            Invoice.objects.select_for_update()
            .select_related("school")
            .get(id=invoice_id, school_id=school_id)
        )
    except Invoice.DoesNotExist as exc:
        raise NotFoundError(message="Invoice was not found.") from exc
    if invoice.state == InvoiceState.VOID:
        raise ConflictError(message="The invoice is already void.")
    if invoice.paid_amount_kobo > 0:
        raise ConflictError(
            code="invoice_has_payments",
            message="Allocated payments must be reversed or refunded before voiding.",
        )
    event = InvoiceVoidEvent.objects.create(
        school_id=school_id,
        invoice=invoice,
        reason=reason,
        created_by=actor,
    )
    previous_state = invoice.state
    now = timezone.now()
    Invoice.objects.filter(id=invoice.id).update(
        state=InvoiceState.VOID,
        balance_kobo=0,
        voided_at=now,
        updated_at=now,
    )
    InvoiceStateEvent.objects.create(
        school_id=school_id,
        invoice=invoice,
        previous_state=previous_state,
        current_state=InvoiceState.VOID,
        reason=reason,
        actor=actor,
    )
    PublicPaymentLink.objects.filter(
        invoice=invoice,
        revoked_at__isnull=True,
    ).update(
        revoked_at=now,
        revoked_by=actor,
        revocation_reason="Invoice voided",
        updated_at=now,
    )
    record_audit_event(
        actor=actor,
        school=invoice.school,
        action="invoice.voided",
        target_type="invoice",
        target_id=str(invoice.id),
        metadata={"void_event_id": str(event.id), "reason": reason},
        request_id=request_id,
        ip_address=ip_address,
    )
    return event


@transaction.atomic
def queue_invoice_delivery_retry(
    *,
    school_id: UUID,
    invoice_id: UUID,
    channel: str,
    actor: User,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> InvoiceDeliveryEvent:
    set_school_context(school_id)
    try:
        invoice = (
            Invoice.objects.select_for_update()
            .select_related("school")
            .get(id=invoice_id, school_id=school_id)
        )
    except Invoice.DoesNotExist as exc:
        raise NotFoundError(message="Invoice was not found.") from exc
    if invoice.state == InvoiceState.VOID:
        raise ConflictError(message="A void invoice cannot be delivered.")
    last_attempt = (
        InvoiceDeliveryEvent.objects.filter(invoice=invoice, channel=channel).aggregate(
            value=Max("attempt_number")
        )["value"]
        or 0
    )
    event = InvoiceDeliveryEvent.objects.create(
        school_id=school_id,
        invoice=invoice,
        channel=channel,
        status=DeliveryStatus.QUEUED,
        attempt_number=last_attempt + 1,
        detail=reason,
    )
    enqueue_outbox(
        topic=INVOICE_DELIVERY_TOPIC,
        deduplication_key=str(event.id),
        payload={
            "school_id": str(school_id),
            "invoice_id": str(invoice.id),
            "delivery_event_id": str(event.id),
            "channel": channel,
        },
        queue="communications",
        school_id=school_id,
        aggregate_type="invoice_delivery",
        aggregate_id=event.id,
    )
    project_invoice_delivery_state(
        school_id=school_id,
        invoice_id=invoice.id,
    )
    record_audit_event(
        actor=actor,
        school=invoice.school,
        action="invoice.delivery_retry_queued",
        target_type="invoice",
        target_id=str(invoice.id),
        metadata={"delivery_event_id": str(event.id), "channel": channel, "reason": reason},
        request_id=request_id,
        ip_address=ip_address,
    )
    return event


def _invoice_document_snapshot(invoice: Invoice) -> dict[str, Any]:
    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "school_id": str(invoice.school_id),
        "school_name": invoice.school.name,
        "student_id": str(invoice.student_id),
        "recipient": invoice.recipient_snapshot,
        "fee_schedule_id": str(invoice.fee_schedule_id_snapshot),
        "fee_schedule_version": invoice.fee_schedule_version,
        "fee_items": invoice.fee_snapshot,
        "currency": invoice.currency,
        "original_amount_kobo": invoice.original_amount_kobo,
        "adjustment_total_kobo": invoice.adjustment_total_kobo,
        "paid_amount_kobo": invoice.paid_amount_kobo,
        "balance_kobo": invoice.balance_kobo,
        "state": invoice.state,
        "due_date": invoice.due_date.isoformat(),
        "issued_at": invoice.issued_at.isoformat() if invoice.issued_at else None,
        "notes": invoice.notes_snapshot,
    }


def _persist_document(
    *,
    document_id: UUID,
    school_id: UUID,
    document_type: str,
    source_snapshot: dict[str, Any],
    pdf: bytes,
    generated_by: User | None,
    invoice_id: UUID | None = None,
    student_id: UUID | None = None,
    payment_id: UUID | None = None,
) -> BillingDocument:
    digest = checksum(pdf)
    storage_key = f"billing/{school_id}/{document_type}/{document_id}-{digest[:16]}.pdf"
    saved_key = default_storage.save(storage_key, ContentFile(pdf))
    try:
        with transaction.atomic():
            set_school_context(school_id)
            return BillingDocument.objects.create(
                id=document_id,
                school_id=school_id,
                document_type=document_type,
                invoice_id=invoice_id,
                student_id=student_id,
                payment_id=payment_id,
                storage_key=saved_key,
                checksum_sha256=digest,
                byte_size=len(pdf),
                source_snapshot=source_snapshot,
                generated_by=generated_by,
            )
    except Exception:
        default_storage.delete(saved_key)
        raise


def generate_invoice_document(
    *,
    school_id: UUID,
    invoice_id: UUID,
    actor: User,
    document_id: UUID | None = None,
) -> BillingDocument:
    set_school_context(school_id)
    with transaction.atomic():
        existing = BillingDocument.objects.filter(
            school_id=school_id,
            invoice_id=invoice_id,
            document_type=BillingDocumentType.INVOICE,
        ).first()
        if existing is not None:
            if document_id is not None and existing.id != document_id:
                raise ConflictError(
                    code="billing_document_id_collision",
                    message="The requested billing document identifier is already in use.",
                )
            return existing
        if document_id is not None and BillingDocument.objects.filter(id=document_id).exists():
            raise ConflictError(
                code="billing_document_id_collision",
                message="The requested billing document identifier is already in use.",
            )
        try:
            invoice = (
                Invoice.objects.select_for_update()
                .select_related("school")
                .get(id=invoice_id, school_id=school_id)
            )
        except Invoice.DoesNotExist as exc:
            raise NotFoundError(message="Invoice was not found.") from exc
        if invoice.issued_at is None:
            raise ConflictError(message="Only an issued invoice has an immutable PDF.")
        snapshot = _invoice_document_snapshot(invoice)
    pdf = render_invoice_pdf(snapshot)
    resolved_document_id = document_id or uuid.uuid4()
    try:
        return _persist_document(
            document_id=resolved_document_id,
            school_id=school_id,
            document_type=BillingDocumentType.INVOICE,
            source_snapshot=snapshot,
            pdf=pdf,
            generated_by=actor,
            invoice_id=invoice_id,
            student_id=invoice.student_id,
        )
    except IntegrityError as exc:
        set_school_context(school_id)
        concurrent = BillingDocument.objects.filter(
            school_id=school_id,
            invoice_id=invoice_id,
            document_type=BillingDocumentType.INVOICE,
        ).first()
        if concurrent is None:
            raise
        if document_id is not None and concurrent.id != document_id:
            raise ConflictError(
                code="billing_document_id_collision",
                message="The requested billing document identifier is already in use.",
            ) from exc
        return concurrent


def generate_statement_document(
    *,
    school_id: UUID,
    student_id: UUID,
    actor: User,
) -> BillingDocument:
    set_school_context(school_id)
    school = School.objects.get(id=school_id)
    invoices = list(
        Invoice.objects.filter(school_id=school_id, student_id=student_id)
        .exclude(state=InvoiceState.DRAFT)
        .order_by("issued_at", "id")
    )
    if not invoices:
        raise NotFoundError(message="No invoices were found for this student.")
    recipient = invoices[-1].recipient_snapshot
    outstanding = sum(
        invoice.balance_kobo for invoice in invoices if invoice.state != InvoiceState.VOID
    )
    snapshot = {
        "school_id": str(school_id),
        "school_name": school.name,
        "student_id": str(student_id),
        "student_name": recipient.get("student_name", ""),
        "generated_at": timezone.now().isoformat(),
        "outstanding_kobo": outstanding,
        "currency": "NGN",
        "invoices": [
            {
                "id": str(invoice.id),
                "invoice_number": invoice.invoice_number,
                "issued_at": invoice.issued_at.isoformat() if invoice.issued_at else None,
                "state": invoice.state,
                "balance_kobo": invoice.balance_kobo,
            }
            for invoice in invoices
        ],
    }
    pdf = render_statement_pdf(snapshot)
    return _persist_document(
        document_id=uuid.uuid4(),
        school_id=school_id,
        document_type=BillingDocumentType.STATEMENT,
        source_snapshot=snapshot,
        pdf=pdf,
        generated_by=actor,
        student_id=student_id,
    )


def generate_receipt_document(
    *,
    school_id: UUID,
    invoice_id: UUID,
    payment_id: UUID,
    receipt_reference: str,
    amount_kobo: int,
    received_at: datetime,
    generated_by: User | None,
) -> BillingDocument:
    if amount_kobo <= 0:
        raise ValueError("Receipt amount must be positive")
    set_school_context(school_id)
    existing = BillingDocument.objects.filter(
        school_id=school_id,
        payment_id=payment_id,
        document_type=BillingDocumentType.RECEIPT,
    ).first()
    if existing is not None:
        return existing
    try:
        invoice = Invoice.objects.select_related("school").get(
            id=invoice_id,
            school_id=school_id,
        )
    except Invoice.DoesNotExist as exc:
        raise NotFoundError(message="Invoice was not found.") from exc
    snapshot = {
        "school_id": str(school_id),
        "school_name": invoice.school.name,
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "payment_id": str(payment_id),
        "receipt_reference": receipt_reference,
        "amount_kobo": amount_kobo,
        "currency": invoice.currency,
        "received_at": received_at.isoformat(),
    }
    pdf = render_receipt_pdf(snapshot)
    try:
        return _persist_document(
            document_id=uuid.uuid4(),
            school_id=school_id,
            document_type=BillingDocumentType.RECEIPT,
            source_snapshot=snapshot,
            pdf=pdf,
            generated_by=generated_by,
            invoice_id=invoice_id,
            student_id=invoice.student_id,
            payment_id=payment_id,
        )
    except IntegrityError:
        set_school_context(school_id)
        return BillingDocument.objects.get(
            school_id=school_id,
            payment_id=payment_id,
            document_type=BillingDocumentType.RECEIPT,
        )


@transaction.atomic
def create_public_payment_link(
    *,
    school_id: UUID,
    invoice_id: UUID,
    expires_at: datetime,
    actor: User,
    request_id: str,
    ip_address: str | None,
    link_id: UUID | None = None,
) -> tuple[PublicPaymentLink, str]:
    set_school_context(school_id)
    try:
        invoice = (
            Invoice.objects.select_for_update()
            .select_related("school")
            .get(id=invoice_id, school_id=school_id)
        )
    except Invoice.DoesNotExist as exc:
        raise NotFoundError(message="Invoice was not found.") from exc
    if invoice.state in {InvoiceState.DRAFT, InvoiceState.PAID, InvoiceState.VOID}:
        raise ConflictError(message="The invoice is not eligible for a payment link.")
    if invoice.balance_kobo <= 0:
        raise ConflictError(message="The invoice has no outstanding balance.")
    now = timezone.now()
    if expires_at <= now:
        raise UnprocessableEntityError(details={"expires_at": "Must be in the future."})
    if expires_at > now + timedelta(days=365):
        raise UnprocessableEntityError(
            details={"expires_at": "Cannot be more than 365 days in the future."}
        )
    resolved_id = link_id or uuid.uuid4()
    token = payment_link_token(resolved_id)
    link = PublicPaymentLink.objects.create(
        id=resolved_id,
        school_id=school_id,
        invoice=invoice,
        token_digest=payment_link_token_digest(token),
        expires_at=expires_at,
        created_by=actor,
    )
    record_audit_event(
        actor=actor,
        school=invoice.school,
        action="payment_link.created",
        target_type="public_payment_link",
        target_id=str(link.id),
        metadata={"invoice_id": str(invoice.id), "expires_at": expires_at.isoformat()},
        request_id=request_id,
        ip_address=ip_address,
    )
    return link, token


@transaction.atomic
def revoke_public_payment_link(
    *,
    school_id: UUID,
    link_id: UUID,
    reason: str,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> PublicPaymentLink:
    set_school_context(school_id)
    try:
        link = (
            PublicPaymentLink.objects.select_for_update()
            .select_related("school")
            .get(id=link_id, school_id=school_id)
        )
    except PublicPaymentLink.DoesNotExist as exc:
        raise NotFoundError(message="Payment link was not found.") from exc
    if link.revoked_at is not None:
        raise ConflictError(message="The payment link is already revoked.")
    link.revoked_at = timezone.now()
    link.revocation_reason = reason
    link.revoked_by = actor
    link.save(
        update_fields=[
            "revoked_at",
            "revocation_reason",
            "revoked_by",
            "updated_at",
        ]
    )
    record_audit_event(
        actor=actor,
        school=link.school,
        action="payment_link.revoked",
        target_type="public_payment_link",
        target_id=str(link.id),
        metadata={"invoice_id": str(link.invoice_id), "reason": reason},
        request_id=request_id,
        ip_address=ip_address,
    )
    return link


def _set_public_token_context(token_digest: str) -> None:
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config(%s, %s, true)",
            ["flexschools.public_payment_token_digest", token_digest],
        )


@transaction.atomic
def resolve_public_payment_link(
    *,
    token: str,
    request_id: str,
) -> tuple[PublicPaymentLink | None, str | None]:
    if not is_valid_payment_link_token(token):
        return None, None
    digest = payment_link_token_digest(token)
    _set_public_token_context(digest)
    try:
        link_identity = PublicPaymentLink.objects.only("id", "school_id").get(token_digest=digest)
    except PublicPaymentLink.DoesNotExist:
        return None, None
    set_school_context(link_identity.school_id)
    try:
        link = PublicPaymentLink.objects.select_related("invoice", "school").get(
            id=link_identity.id,
            token_digest=digest,
            school_id=link_identity.school_id,
        )
    except PublicPaymentLink.DoesNotExist:
        return None, None
    if link.revoked_at is not None:
        outcome = PublicLinkAccessOutcome.REVOKED
    elif link.expires_at <= timezone.now():
        outcome = PublicLinkAccessOutcome.EXPIRED
    elif link.invoice.state in {InvoiceState.DRAFT, InvoiceState.PAID, InvoiceState.VOID}:
        outcome = PublicLinkAccessOutcome.NOT_PAYABLE
    elif link.invoice.balance_kobo <= 0:
        outcome = PublicLinkAccessOutcome.NOT_PAYABLE
    else:
        outcome = PublicLinkAccessOutcome.VIEWED
    PublicPaymentLinkAccess.objects.create(
        school_id=link.school_id,
        payment_link=link,
        outcome=outcome,
        request_id=request_id,
    )
    return link, outcome


@transaction.atomic
def mark_overdue_invoices(*, school_id: UUID, as_of: date | None = None) -> int:
    set_school_context(school_id)
    effective_date = as_of or timezone.localdate()
    invoice_ids = list(
        Invoice.objects.select_for_update()
        .filter(
            school_id=school_id,
            state=InvoiceState.ISSUED,
            due_date__lt=effective_date,
            balance_kobo__gt=0,
        )
        .values_list("id", flat=True)
    )
    now = timezone.now()
    updated = Invoice.objects.filter(id__in=invoice_ids).update(
        state=InvoiceState.OVERDUE,
        updated_at=now,
    )
    InvoiceStateEvent.objects.bulk_create(
        [
            InvoiceStateEvent(
                school_id=school_id,
                invoice_id=invoice_id,
                previous_state=InvoiceState.ISSUED,
                current_state=InvoiceState.OVERDUE,
                reason=f"Due date passed as of {effective_date.isoformat()}",
            )
            for invoice_id in invoice_ids
        ]
    )
    return updated
