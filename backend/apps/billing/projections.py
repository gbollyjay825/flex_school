from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.billing.models import (
    DeliveryChannel,
    DeliveryStatus,
    Invoice,
    InvoiceDeliveryEvent,
    InvoiceState,
    InvoiceStateEvent,
)
from apps.core.tenant import set_school_context

NO_DELIVERABLE_CHANNEL_REASON = "Invoice has no deliverable guardian email or WhatsApp destination"
ALL_DELIVERY_ATTEMPTS_FAILED_REASON = "All latest invoice delivery attempts failed"
DELIVERY_RECOVERED_REASON = "Invoice delivery has an active or successful latest attempt"


@dataclass(frozen=True)
class DeliveryProjection:
    failed: bool
    reason: str


def _expected_delivery_channels(invoice: Invoice) -> set[str]:
    snapshot = invoice.recipient_snapshot
    channels: set[str] = set()
    if str(snapshot.get("guardian_email", "")).strip():
        channels.add(DeliveryChannel.EMAIL)
    if str(snapshot.get("guardian_phone", "")).strip():
        channels.add(DeliveryChannel.WHATSAPP)
    return channels


def _latest_delivery_statuses(invoice: Invoice) -> dict[str, str]:
    latest: dict[str, str] = {}
    rows = (
        InvoiceDeliveryEvent.objects.filter(
            school_id=invoice.school_id,
            invoice_id=invoice.id,
        )
        .order_by("channel", "attempt_number", "created_at", "id")
        .values_list("channel", "status")
    )
    for channel, status in rows:
        latest[channel] = status
    return latest


def invoice_delivery_projection(invoice: Invoice) -> DeliveryProjection:
    expected_channels = _expected_delivery_channels(invoice)
    latest_statuses = _latest_delivery_statuses(invoice)
    relevant_channels = expected_channels | set(latest_statuses)
    if not relevant_channels:
        return DeliveryProjection(
            failed=True,
            reason=NO_DELIVERABLE_CHANNEL_REASON,
        )
    if relevant_channels <= set(latest_statuses) and all(
        latest_statuses[channel] == DeliveryStatus.FAILED for channel in relevant_channels
    ):
        return DeliveryProjection(
            failed=True,
            reason=ALL_DELIVERY_ATTEMPTS_FAILED_REASON,
        )
    return DeliveryProjection(
        failed=False,
        reason=DELIVERY_RECOVERED_REASON,
    )


def projected_invoice_state(
    invoice: Invoice,
    *,
    balance_kobo: int | None = None,
    paid_amount_kobo: int | None = None,
    as_of: date | None = None,
) -> tuple[str, str]:
    if invoice.state == InvoiceState.DRAFT:
        return InvoiceState.DRAFT, "Draft invoices are not delivery eligible"
    if invoice.state == InvoiceState.VOID or invoice.voided_at is not None:
        return InvoiceState.VOID, "Void invoices retain their terminal state"

    resolved_balance = invoice.balance_kobo if balance_kobo is None else balance_kobo
    resolved_paid = invoice.paid_amount_kobo if paid_amount_kobo is None else paid_amount_kobo
    if resolved_balance == 0:
        return InvoiceState.PAID, "Invoice balance is fully paid"
    if resolved_paid > 0:
        return InvoiceState.PART_PAID, "Invoice has an allocated partial payment"

    delivery = invoice_delivery_projection(invoice)
    if delivery.failed:
        return InvoiceState.DELIVERY_FAILED, delivery.reason
    effective_date = as_of or timezone.localdate()
    if invoice.due_date < effective_date:
        return InvoiceState.OVERDUE, f"Invoice is overdue as of {effective_date.isoformat()}"
    return InvoiceState.ISSUED, delivery.reason


@transaction.atomic
def project_invoice_delivery_state(
    *,
    school_id: UUID,
    invoice_id: UUID,
    as_of: date | None = None,
) -> Invoice:
    set_school_context(school_id)
    invoice = Invoice.objects.select_for_update().get(
        id=invoice_id,
        school_id=school_id,
    )
    desired_state, reason = projected_invoice_state(invoice, as_of=as_of)
    if desired_state == invoice.state:
        return invoice
    previous_state = invoice.state
    now = timezone.now()
    Invoice.objects.filter(id=invoice.id, school_id=school_id).update(
        state=desired_state,
        updated_at=now,
    )
    InvoiceStateEvent.objects.create(
        school_id=school_id,
        invoice=invoice,
        previous_state=previous_state,
        current_state=desired_state,
        reason=reason,
        actor=None,
    )
    invoice.state = desired_state
    invoice.updated_at = now
    return invoice
