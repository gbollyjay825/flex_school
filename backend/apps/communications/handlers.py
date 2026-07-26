from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from apps.communications.delivery import send_delivery_attempt
from apps.communications.invoice_delivery import prepare_invoice_delivery
from apps.communications.models import MessageDeliveryAttempt
from apps.communications.services import dispatch_message_job
from apps.communications.topics import (
    DELIVERY_SEND_TOPIC,
    INVOICE_DELIVERY_TOPIC,
    MESSAGE_JOB_DISPATCH_TOPIC,
    META_WEBHOOK_TOPIC,
    RESEND_WEBHOOK_TOPIC,
)
from apps.communications.webhooks import process_meta_webhook, process_resend_webhook
from apps.jobs.providers.base import ProviderRequestError
from apps.jobs.registry import job_handler


@job_handler(MESSAGE_JOB_DISPATCH_TOPIC)
def dispatch_message_job_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    job = dispatch_message_job(
        school_id=UUID(str(payload["school_id"])),
        job_id=UUID(str(payload["message_job_id"])),
    )
    return {
        "status": job.status,
        "processed_count": job.total_recipients,
        "failed_count": job.failed_recipients,
    }


@job_handler(DELIVERY_SEND_TOPIC)
def send_delivery_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    school_id = UUID(str(payload["school_id"]))
    attempt_id = UUID(str(payload["delivery_attempt_id"]))
    try:
        attempt = send_delivery_attempt(
            school_id=school_id,
            attempt_id=attempt_id,
        )
    except ProviderRequestError:
        attempt = MessageDeliveryAttempt.objects.get(id=attempt_id, school_id=school_id)
        if attempt.provider != "meta":
            raise
        # Meta has no idempotency key. An ambiguous transport failure must be
        # reviewed and manually retried rather than risking duplicate WhatsApp.
        return {"status": attempt.status, "outcome": "manual_retry_required"}
    return {
        "status": attempt.status,
        "provider_id": attempt.provider_message_id,
    }


@job_handler(INVOICE_DELIVERY_TOPIC)
def prepare_invoice_delivery_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    job = prepare_invoice_delivery(
        school_id=UUID(str(payload["school_id"])),
        delivery_event_id=UUID(str(payload["delivery_event_id"])),
        request_id=str(headers.get("request_id", "")),
    )
    return {"status": job.status, "processed_count": job.total_recipients}


@job_handler(RESEND_WEBHOOK_TOPIC)
def process_resend_webhook_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    receipt = process_resend_webhook(UUID(str(payload["webhook_receipt_id"])))
    return {"status": receipt.status, "webhook_receipt_id": str(receipt.id)}


@job_handler(META_WEBHOOK_TOPIC)
def process_meta_webhook_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    receipt = process_meta_webhook(UUID(str(payload["webhook_receipt_id"])))
    return {"status": receipt.status, "webhook_receipt_id": str(receipt.id)}
