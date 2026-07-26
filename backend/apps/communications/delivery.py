from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.communications.billing_bridge import append_invoice_delivery_event
from apps.communications.models import (
    DeliveryStatus,
    MessageChannel,
    MessageDeliveryAttempt,
    MessageDeliveryEvent,
    MessageJobStatus,
)
from apps.communications.services import recompute_message_job
from apps.communications.templates import render_email, render_whatsapp_components
from apps.core.errors import NotFoundError
from apps.core.tenant import set_school_context
from apps.jobs.errors import JobError
from apps.jobs.providers.meta import MetaCloudAdapter
from apps.jobs.providers.resend import ResendAdapter


def _record_failure(
    *,
    school_id: UUID,
    attempt_id: UUID,
    error: BaseException,
) -> MessageDeliveryAttempt:
    safe_message = (
        error.safe_message if isinstance(error, JobError) else "The provider request failed."
    )
    code = error.code if isinstance(error, JobError) else "provider_request_failed"
    with transaction.atomic():
        set_school_context(school_id)
        attempt = (
            MessageDeliveryAttempt.objects.select_for_update()
            .select_related("recipient", "recipient__message_job")
            .get(id=attempt_id, school_id=school_id)
        )
        if attempt.status in {
            DeliveryStatus.SUBMITTED,
            DeliveryStatus.DELIVERED,
            DeliveryStatus.READ,
        }:
            return attempt
        attempt.status = DeliveryStatus.FAILED
        attempt.failure_code = code[:100]
        attempt.failure_detail = safe_message[:500]
        attempt.finalized_at = timezone.now()
        attempt.save(
            update_fields=[
                "status",
                "failure_code",
                "failure_detail",
                "finalized_at",
                "updated_at",
            ]
        )
        MessageDeliveryEvent.objects.create(
            school_id=school_id,
            attempt=attempt,
            status=DeliveryStatus.FAILED,
            provider=attempt.provider,
            occurred_at=attempt.finalized_at,
            failure_code=attempt.failure_code,
            detail=attempt.failure_detail,
        )
    append_invoice_delivery_event(
        attempt=attempt,
        status=DeliveryStatus.FAILED,
        failure_code=attempt.failure_code,
        detail=attempt.failure_detail,
    )
    recompute_message_job(
        attempt.recipient.message_job_id,
        school_id=school_id,
    )
    return attempt


def send_delivery_attempt(
    *,
    school_id: UUID,
    attempt_id: UUID,
    resend_adapter: ResendAdapter | None = None,
    meta_adapter: MetaCloudAdapter | None = None,
) -> MessageDeliveryAttempt:
    with transaction.atomic():
        set_school_context(school_id)
        try:
            attempt = (
                MessageDeliveryAttempt.objects.select_for_update()
                .select_related(
                    "recipient",
                    "recipient__message_job",
                    "recipient__message_job__template",
                )
                .get(id=attempt_id, school_id=school_id)
            )
        except MessageDeliveryAttempt.DoesNotExist as exc:
            raise NotFoundError(message="Delivery attempt was not found.") from exc
        if attempt.status in {
            DeliveryStatus.SUBMITTED,
            DeliveryStatus.DELIVERED,
            DeliveryStatus.READ,
            DeliveryStatus.SUPPRESSED,
            DeliveryStatus.CANCELLED,
        }:
            return attempt
        if attempt.recipient.message_job.status == MessageJobStatus.CANCELLED:
            attempt.status = DeliveryStatus.CANCELLED
            attempt.failure_code = "job_cancelled"
            attempt.failure_detail = "The message job was cancelled before provider submission."
            attempt.finalized_at = timezone.now()
            attempt.save(
                update_fields=[
                    "status",
                    "failure_code",
                    "failure_detail",
                    "finalized_at",
                    "updated_at",
                ]
            )
            MessageDeliveryEvent.objects.create(
                school_id=school_id,
                attempt=attempt,
                status=DeliveryStatus.CANCELLED,
                provider=attempt.provider,
                occurred_at=attempt.finalized_at,
                failure_code=attempt.failure_code,
                detail=attempt.failure_detail,
            )
            append_invoice_delivery_event(
                attempt=attempt,
                status=DeliveryStatus.CANCELLED,
                failure_code=attempt.failure_code,
                detail=attempt.failure_detail,
            )
            return attempt
        attempt.status = DeliveryStatus.PROCESSING
        attempt.started_at = attempt.started_at or timezone.now()
        attempt.failure_code = ""
        attempt.failure_detail = ""
        attempt.save(
            update_fields=[
                "status",
                "started_at",
                "failure_code",
                "failure_detail",
                "updated_at",
            ]
        )
        MessageDeliveryEvent.objects.create(
            school_id=school_id,
            attempt=attempt,
            status=DeliveryStatus.PROCESSING,
            provider=attempt.provider,
            occurred_at=timezone.now(),
        )
        recipient = attempt.recipient
        template = recipient.message_job.template
        destination = recipient.destination
        context = dict(recipient.template_context)
    try:
        response: dict[str, Any]
        if recipient.channel == MessageChannel.EMAIL:
            subject, text, html = render_email(template, context)
            response = (resend_adapter or ResendAdapter()).send_email(
                recipients=[destination],
                subject=subject,
                text=text,
                html=html,
                idempotency_key=f"flexschools-delivery-{attempt_id}",
            )
            provider_message_id = str(response["id"])
        else:
            response = (meta_adapter or MetaCloudAdapter()).send_template(
                recipient_e164=destination,
                template_name=template.provider_template_name,
                language_code=template.provider_language_code,
                components=render_whatsapp_components(template, context),
            )
            messages = response["messages"]
            provider_message_id = str(messages[0]["id"])
            if not provider_message_id:
                raise ValueError("Meta returned an empty provider message identifier.")
    except Exception as exc:
        _record_failure(school_id=school_id, attempt_id=attempt_id, error=exc)
        raise
    with transaction.atomic():
        set_school_context(school_id)
        attempt = (
            MessageDeliveryAttempt.objects.select_for_update()
            .select_related("recipient", "recipient__message_job")
            .get(id=attempt_id, school_id=school_id)
        )
        if attempt.status in {
            DeliveryStatus.SUBMITTED,
            DeliveryStatus.DELIVERED,
            DeliveryStatus.READ,
        }:
            return attempt
        now = timezone.now()
        attempt.status = DeliveryStatus.SUBMITTED
        attempt.provider_message_id = provider_message_id
        attempt.failure_code = ""
        attempt.failure_detail = ""
        attempt.submitted_at = now
        attempt.finalized_at = None
        attempt.save(
            update_fields=[
                "status",
                "provider_message_id",
                "failure_code",
                "failure_detail",
                "submitted_at",
                "finalized_at",
                "updated_at",
            ]
        )
        MessageDeliveryEvent.objects.create(
            school_id=school_id,
            attempt=attempt,
            status=DeliveryStatus.SUBMITTED,
            provider=attempt.provider,
            occurred_at=now,
            event_metadata={"provider_message_id": provider_message_id},
        )
    append_invoice_delivery_event(
        attempt=attempt,
        status=DeliveryStatus.SUBMITTED,
        detail="Accepted by the communications provider.",
    )
    recompute_message_job(
        attempt.recipient.message_job_id,
        school_id=school_id,
    )
    return attempt
