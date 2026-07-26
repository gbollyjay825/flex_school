from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.communications.billing_bridge import append_invoice_delivery_event
from apps.communications.models import (
    DeliveryStatus,
    MessageDeliveryAttempt,
    MessageDeliveryEvent,
    SuppressionAction,
    SuppressionSource,
)
from apps.communications.services import create_suppression_event, recompute_message_job
from apps.core.tenant import set_platform_context, set_school_context
from apps.jobs.errors import JobError
from apps.jobs.models import ProviderWebhookReceipt
from apps.jobs.services import mark_webhook_failed, mark_webhook_processed

STATUS_PRIORITY: dict[str, int] = {
    DeliveryStatus.QUEUED: 0,
    DeliveryStatus.PROCESSING: 1,
    DeliveryStatus.SUBMITTED: 2,
    DeliveryStatus.FAILED: 3,
    DeliveryStatus.DELIVERED: 4,
    DeliveryStatus.READ: 5,
    DeliveryStatus.SUPPRESSED: 6,
    DeliveryStatus.CANCELLED: 6,
}

# Meta reports both provider/traffic failures and recipient-specific permanent
# failures through the same "failed" status. Only the documented undeliverable
# destination and recipient marketing opt-out codes are safe to turn into a
# persistent suppression. Rate limits, account state, and provider outages must
# remain retryable operational failures.
META_PERMANENT_RECIPIENT_ERROR_CODES = frozenset({"131026", "131050"})


def _occurred_at(value: object) -> datetime:
    if isinstance(value, int | float):
        return datetime.fromtimestamp(float(value), tz=UTC)
    if isinstance(value, str) and value:
        try:
            if value.isdigit():
                return datetime.fromtimestamp(float(value), tz=UTC)
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except (ValueError, OverflowError):
            return timezone.now()
    return timezone.now()


def _correlation_error(provider: str, message_id: str) -> JobError:
    del message_id
    return JobError(
        code=f"{provider}_delivery_correlation_pending",
        message=f"The {provider} delivery event is waiting for provider-message correlation.",
        retryable=True,
    )


def _apply_provider_status(
    *,
    provider: str,
    provider_message_id: str,
    provider_event_id: str,
    status: str,
    occurred_at: datetime,
    failure_code: str = "",
    detail: str = "",
    metadata: dict[str, str | int | bool] | None = None,
    suppression_source: str | None = None,
) -> MessageDeliveryEvent:
    set_platform_context()
    try:
        mapped = MessageDeliveryAttempt.objects.select_related(
            "recipient",
            "recipient__message_job",
        ).get(provider=provider, provider_message_id=provider_message_id)
    except MessageDeliveryAttempt.DoesNotExist as exc:
        raise _correlation_error(provider, provider_message_id) from exc
    set_school_context(mapped.school_id)
    with transaction.atomic():
        existing = MessageDeliveryEvent.objects.filter(
            provider=provider,
            provider_event_id=provider_event_id,
        ).first()
        if existing is not None:
            return existing
        attempt = (
            MessageDeliveryAttempt.objects.select_for_update()
            .select_related("recipient", "recipient__message_job")
            .get(id=mapped.id, school_id=mapped.school_id)
        )
        try:
            event = MessageDeliveryEvent.objects.create(
                school_id=attempt.school_id,
                attempt=attempt,
                status=status,
                provider=provider,
                provider_event_id=provider_event_id,
                occurred_at=occurred_at,
                failure_code=failure_code[:100],
                detail=detail[:500],
                event_metadata=metadata or {},
            )
        except IntegrityError:
            return MessageDeliveryEvent.objects.get(
                provider=provider,
                provider_event_id=provider_event_id,
            )
        applied = (
            attempt.status not in {DeliveryStatus.SUPPRESSED, DeliveryStatus.CANCELLED}
            and STATUS_PRIORITY[status] > STATUS_PRIORITY[attempt.status]
        )
        if applied:
            attempt.status = status
            if status == DeliveryStatus.FAILED:
                attempt.failure_code = failure_code[:100] or f"{provider}_delivery_failed"
                attempt.failure_detail = detail[:500] or "The provider reported delivery failure."
                attempt.finalized_at = occurred_at
            elif status in {DeliveryStatus.DELIVERED, DeliveryStatus.READ}:
                attempt.failure_code = ""
                attempt.failure_detail = ""
                attempt.finalized_at = occurred_at
            elif status == DeliveryStatus.SUBMITTED:
                attempt.submitted_at = attempt.submitted_at or occurred_at
            attempt.save(
                update_fields=[
                    "status",
                    "failure_code",
                    "failure_detail",
                    "submitted_at",
                    "finalized_at",
                    "updated_at",
                ]
            )
    if applied:
        append_invoice_delivery_event(
            attempt=attempt,
            status=status,
            failure_code=attempt.failure_code,
            detail=attempt.failure_detail or detail,
        )
        if suppression_source and status == DeliveryStatus.FAILED:
            create_suppression_event(
                school_id=attempt.school_id,
                channel=attempt.recipient.channel,
                destination=attempt.recipient.destination,
                action=SuppressionAction.SUPPRESS,
                source=suppression_source,
                reason=detail or "The provider rejected this destination.",
                actor=None,
                provider_event_id=provider_event_id,
            )
        recompute_message_job(
            attempt.recipient.message_job_id,
            school_id=attempt.school_id,
        )
    return event


def _resend_event(receipt: ProviderWebhookReceipt) -> None:
    payload = receipt.payload
    event_type = str(payload.get("type", "")).lower()
    data = payload.get("data")
    if not isinstance(data, dict):
        raise JobError(
            code="resend_invalid_webhook",
            message="The verified Resend webhook payload is missing delivery data.",
            retryable=False,
        )
    message_id = str(data.get("email_id") or data.get("id") or "")
    if not message_id:
        raise JobError(
            code="resend_invalid_webhook",
            message="The verified Resend webhook payload is missing its message identifier.",
            retryable=False,
        )
    status_map = {
        "email.sent": DeliveryStatus.SUBMITTED,
        "email.delivered": DeliveryStatus.DELIVERED,
        "email.bounced": DeliveryStatus.FAILED,
        "email.complained": DeliveryStatus.FAILED,
        "email.failed": DeliveryStatus.FAILED,
    }
    status = status_map.get(event_type)
    if status is None:
        return
    suppression = None
    if event_type == "email.bounced":
        suppression = SuppressionSource.PROVIDER_BOUNCE
    elif event_type == "email.complained":
        suppression = SuppressionSource.PROVIDER_COMPLAINT
    _apply_provider_status(
        provider="resend",
        provider_message_id=message_id,
        provider_event_id=receipt.event_id,
        status=status,
        occurred_at=_occurred_at(payload.get("created_at")),
        failure_code=event_type.replace(".", "_") if status == DeliveryStatus.FAILED else "",
        detail=(
            "Resend reported a permanent delivery failure."
            if status == DeliveryStatus.FAILED
            else ""
        ),
        metadata={"event_type": event_type},
        suppression_source=suppression,
    )


def process_resend_webhook(receipt_id: UUID) -> ProviderWebhookReceipt:
    set_platform_context()
    receipt = ProviderWebhookReceipt.objects.get(id=receipt_id, provider="resend")
    try:
        _resend_event(receipt)
    except Exception as exc:
        mark_webhook_failed(receipt.id, exc)
        raise
    return mark_webhook_processed(receipt.id)


def _meta_statuses(payload: dict[str, Any]) -> list[dict[str, Any]]:
    statuses: list[dict[str, Any]] = []
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return statuses
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict):
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            values = value.get("statuses")
            if not isinstance(values, list):
                continue
            statuses.extend(item for item in values if isinstance(item, dict))
    return statuses


def _meta_event(receipt: ProviderWebhookReceipt) -> None:
    payload = receipt.payload
    statuses = _meta_statuses(payload)
    for index, value in enumerate(statuses):
        provider_message_id = str(value.get("id", ""))
        raw_status = str(value.get("status", "")).lower()
        status = {
            "sent": DeliveryStatus.SUBMITTED,
            "delivered": DeliveryStatus.DELIVERED,
            "read": DeliveryStatus.READ,
            "failed": DeliveryStatus.FAILED,
        }.get(raw_status)
        if not provider_message_id or status is None:
            continue
        errors = value.get("errors")
        error_codes = (
            [
                str(item.get("code"))
                for item in errors
                if isinstance(item, dict) and item.get("code") is not None
            ]
            if isinstance(errors, list)
            else []
        )
        permanent_recipient_failure = bool(
            META_PERMANENT_RECIPIENT_ERROR_CODES.intersection(error_codes)
        )
        event_seed = (
            f"{receipt.event_id}:{index}:{provider_message_id}:"
            f"{raw_status}:{value.get('timestamp', '')}"
        )
        provider_event_id = "meta:" + hashlib.sha256(event_seed.encode()).hexdigest()
        _apply_provider_status(
            provider="meta",
            provider_message_id=provider_message_id,
            provider_event_id=provider_event_id,
            status=status,
            occurred_at=_occurred_at(value.get("timestamp")),
            failure_code=(f"meta_{error_codes[0]}" if error_codes else "meta_delivery_failed")
            if status == DeliveryStatus.FAILED
            else "",
            detail=(
                "Meta reported a WhatsApp delivery failure."
                if status == DeliveryStatus.FAILED
                else ""
            ),
            metadata={"event_type": raw_status, "error_count": len(error_codes)},
            suppression_source=(
                SuppressionSource.PROVIDER_INVALID
                if status == DeliveryStatus.FAILED and permanent_recipient_failure
                else None
            ),
        )


def process_meta_webhook(receipt_id: UUID) -> ProviderWebhookReceipt:
    set_platform_context()
    receipt = ProviderWebhookReceipt.objects.get(id=receipt_id, provider="meta")
    try:
        _meta_event(receipt)
    except Exception as exc:
        mark_webhook_failed(receipt.id, exc)
        raise
    return mark_webhook_processed(receipt.id)
