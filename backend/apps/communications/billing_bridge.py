from __future__ import annotations

from uuid import UUID

from django.db import IntegrityError, transaction

from apps.billing.models import (
    DeliveryStatus as BillingDeliveryStatus,
)
from apps.billing.models import (
    InvoiceDeliveryEvent,
)
from apps.billing.projections import project_invoice_delivery_state
from apps.communications.models import DeliveryStatus, MessageDeliveryAttempt, MessageSource
from apps.core.tenant import set_school_context

COMMUNICATION_TO_BILLING_STATUS: dict[str, str] = {
    DeliveryStatus.QUEUED: BillingDeliveryStatus.QUEUED,
    DeliveryStatus.SUBMITTED: BillingDeliveryStatus.SENT,
    DeliveryStatus.DELIVERED: BillingDeliveryStatus.DELIVERED,
    DeliveryStatus.READ: BillingDeliveryStatus.DELIVERED,
    DeliveryStatus.FAILED: BillingDeliveryStatus.FAILED,
    DeliveryStatus.SUPPRESSED: BillingDeliveryStatus.FAILED,
    DeliveryStatus.CANCELLED: BillingDeliveryStatus.FAILED,
}


@transaction.atomic
def append_invoice_delivery_event(
    *,
    attempt: MessageDeliveryAttempt,
    status: str,
    failure_code: str = "",
    detail: str = "",
) -> InvoiceDeliveryEvent | None:
    job = attempt.recipient.message_job
    if job.source != MessageSource.INVOICE_DELIVERY or job.source_id is None:
        return None
    mapped_status = COMMUNICATION_TO_BILLING_STATUS.get(status)
    if mapped_status is None:
        return None
    set_school_context(attempt.school_id)
    try:
        source = InvoiceDeliveryEvent.objects.select_related("invoice").get(
            id=job.source_id,
            school_id=attempt.school_id,
        )
    except InvoiceDeliveryEvent.DoesNotExist:
        return None
    existing = InvoiceDeliveryEvent.objects.filter(
        school_id=attempt.school_id,
        invoice=source.invoice,
        channel=source.channel,
        attempt_number=source.attempt_number,
        status=mapped_status,
    ).first()
    if existing is None:
        try:
            with transaction.atomic():
                existing = InvoiceDeliveryEvent.objects.create(
                    school_id=attempt.school_id,
                    invoice=source.invoice,
                    channel=source.channel,
                    status=mapped_status,
                    attempt_number=source.attempt_number,
                    provider_message_id=attempt.provider_message_id,
                    failure_code=failure_code[:100],
                    detail=detail[:500],
                )
        except IntegrityError:
            existing = InvoiceDeliveryEvent.objects.filter(
                school_id=attempt.school_id,
                invoice=source.invoice,
                channel=source.channel,
                attempt_number=source.attempt_number,
                status=mapped_status,
            ).first()
    project_invoice_delivery_state(
        school_id=attempt.school_id,
        invoice_id=source.invoice_id,
    )
    return existing


def invoice_delivery_source(
    *,
    school_id: UUID,
    delivery_event_id: UUID,
) -> InvoiceDeliveryEvent:
    set_school_context(school_id)
    return InvoiceDeliveryEvent.objects.select_related("invoice", "invoice__school").get(
        id=delivery_event_id,
        school_id=school_id,
    )


@transaction.atomic
def append_invoice_source_failure(
    *,
    source: InvoiceDeliveryEvent,
    failure_code: str,
    detail: str,
) -> InvoiceDeliveryEvent:
    set_school_context(source.school_id)
    existing = InvoiceDeliveryEvent.objects.filter(
        school_id=source.school_id,
        invoice=source.invoice,
        channel=source.channel,
        attempt_number=source.attempt_number,
        status=BillingDeliveryStatus.FAILED,
    ).first()
    if existing is None:
        try:
            with transaction.atomic():
                existing = InvoiceDeliveryEvent.objects.create(
                    school_id=source.school_id,
                    invoice=source.invoice,
                    channel=source.channel,
                    status=BillingDeliveryStatus.FAILED,
                    attempt_number=source.attempt_number,
                    failure_code=failure_code[:100],
                    detail=detail[:500],
                )
        except IntegrityError:
            existing = InvoiceDeliveryEvent.objects.get(
                school_id=source.school_id,
                invoice=source.invoice,
                channel=source.channel,
                attempt_number=source.attempt_number,
                status=BillingDeliveryStatus.FAILED,
            )
    project_invoice_delivery_state(
        school_id=source.school_id,
        invoice_id=source.invoice_id,
    )
    return existing
