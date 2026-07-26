from __future__ import annotations

from uuid import UUID

from django.db import IntegrityError, transaction

from apps.billing.models import DeliveryStatus as BillingDeliveryStatus
from apps.communications.billing_bridge import (
    append_invoice_source_failure,
    invoice_delivery_source,
)
from apps.communications.models import (
    AudienceKind,
    MessageJob,
    MessageJobStatus,
    MessageSource,
    MessageTemplate,
    TemplatePurpose,
    TemplateStatus,
)
from apps.communications.services import create_message_job, queue_message_job
from apps.core.errors import AppError
from apps.jobs.errors import JobError


def prepare_invoice_delivery(
    *,
    school_id: UUID,
    delivery_event_id: UUID,
    request_id: str,
) -> MessageJob:
    source = invoice_delivery_source(
        school_id=school_id,
        delivery_event_id=delivery_event_id,
    )
    existing = MessageJob.objects.filter(
        school_id=school_id,
        source=MessageSource.INVOICE_DELIVERY,
        source_id=source.id,
    ).first()
    if existing is not None:
        if existing.status == MessageJobStatus.DRAFT:
            return queue_message_job(
                school_id=school_id,
                job_id=existing.id,
                actor=existing.created_by,
                scheduled_for=None,
                request_id=request_id,
                ip_address=None,
            )
        return existing
    if source.status != BillingDeliveryStatus.QUEUED:
        raise JobError(
            code="invoice_delivery_source_invalid",
            message="The invoice delivery request is no longer queued.",
            retryable=False,
        )
    try:
        template = MessageTemplate.objects.get(
            school_id=school_id,
            channel=source.channel,
            purpose=TemplatePurpose.INVOICE_ISSUED,
            status=TemplateStatus.APPROVED,
        )
    except MessageTemplate.DoesNotExist as exc:
        append_invoice_source_failure(
            source=source,
            failure_code="invoice_template_not_configured",
            detail="No approved invoice delivery template is configured for this channel.",
        )
        raise JobError(
            code="invoice_template_not_configured",
            message="No approved invoice delivery template is configured for this channel.",
            retryable=False,
        ) from exc
    actor = source.invoice.batch.created_by
    try:
        with transaction.atomic():
            job = create_message_job(
                school_id=school_id,
                template_id=template.id,
                name=f"Invoice delivery {source.invoice.invoice_number}",
                audience_kind=AudienceKind.INVOICE_GUARDIAN,
                target_id=source.invoice_id,
                actor=actor,
                request_id=request_id,
                ip_address=None,
                source=MessageSource.INVOICE_DELIVERY,
                source_id=source.id,
            )
    except (AppError, IntegrityError) as exc:
        existing = MessageJob.objects.filter(
            school_id=school_id,
            source=MessageSource.INVOICE_DELIVERY,
            source_id=source.id,
        ).first()
        if existing is None:
            append_invoice_source_failure(
                source=source,
                failure_code="invoice_audience_unavailable",
                detail="The invoice has no valid recipient for this delivery channel.",
            )
            raise JobError(
                code="invoice_audience_unavailable",
                message="The invoice has no valid recipient for this delivery channel.",
                retryable=False,
            ) from exc
        job = existing
    if job.status == MessageJobStatus.DRAFT:
        job = queue_message_job(
            school_id=school_id,
            job_id=job.id,
            actor=actor,
            scheduled_for=None,
            request_id=request_id,
            ip_address=None,
        )
    return job
