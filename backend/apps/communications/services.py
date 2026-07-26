from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.communications.audiences import audience_checksum, resolve_audience
from apps.communications.billing_bridge import append_invoice_delivery_event
from apps.communications.models import (
    DeliveryStatus,
    MessageChannel,
    MessageDeliveryAttempt,
    MessageDeliveryEvent,
    MessageJob,
    MessageJobStatus,
    MessageRecipient,
    MessageSource,
    MessageTemplate,
    SuppressionAction,
    SuppressionEvent,
    TemplateStatus,
)
from apps.communications.privacy import destination_digest
from apps.communications.templates import validate_template_content
from apps.communications.topics import DELIVERY_SEND_TOPIC, MESSAGE_JOB_DISPATCH_TOPIC
from apps.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from apps.core.tenant import set_school_context
from apps.identity.models import School, User
from apps.jobs.services import enqueue_outbox
from apps.rbac.services import record_audit_event

MAX_AUDIENCE_SIZE = 50_000
MAX_DELIVERY_ATTEMPTS = 20


def _school(school_id: UUID) -> School:
    try:
        return School.objects.get(id=school_id)
    except School.DoesNotExist as exc:
        raise NotFoundError(message="School was not found.") from exc


@transaction.atomic
def create_template(
    *,
    school_id: UUID,
    actor: User,
    values: dict[str, Any],
    request_id: str,
    ip_address: str | None,
) -> MessageTemplate:
    set_school_context(school_id)
    school = _school(school_id)
    variable_names = validate_template_content(
        channel=str(values["channel"]),
        subject=str(values.get("subject", "")),
        body_text=str(values["body_text"]),
        body_html=str(values.get("body_html", "")),
        provider_template_name=str(values.get("provider_template_name", "")),
        provider_language_code=str(values.get("provider_language_code", "en")),
    )
    template = MessageTemplate.objects.create(
        school=school,
        code=str(values["code"]),
        name=str(values["name"]),
        channel=str(values["channel"]),
        purpose=str(values.get("purpose", "general")),
        subject=str(values.get("subject", "")),
        body_text=str(values["body_text"]),
        body_html=str(values.get("body_html", "")),
        provider_template_name=str(values.get("provider_template_name", "")),
        provider_language_code=str(values.get("provider_language_code", "en")),
        variable_names=variable_names,
        created_by=actor,
    )
    record_audit_event(
        actor=actor,
        school=school,
        action="communications.template.created",
        target_type="message_template",
        target_id=str(template.id),
        metadata={
            "channel": template.channel,
            "code": template.code,
            "purpose": template.purpose,
            "version": template.version,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return template


@transaction.atomic
def update_template(
    *,
    school_id: UUID,
    template_id: UUID,
    actor: User,
    values: dict[str, Any],
    request_id: str,
    ip_address: str | None,
) -> MessageTemplate:
    set_school_context(school_id)
    try:
        template = (
            MessageTemplate.objects.select_for_update()
            .select_related("school")
            .get(
                id=template_id,
                school_id=school_id,
            )
        )
    except MessageTemplate.DoesNotExist as exc:
        raise NotFoundError(message="Message template was not found.") from exc
    if template.status != TemplateStatus.DRAFT:
        raise ConflictError(
            code="template_immutable",
            message="Approved message templates are immutable; create a new version.",
        )
    editable = (
        "name",
        "subject",
        "body_text",
        "body_html",
        "provider_template_name",
        "provider_language_code",
    )
    for field in editable:
        if field in values:
            setattr(template, field, values[field])
    template.variable_names = validate_template_content(
        channel=template.channel,
        subject=template.subject,
        body_text=template.body_text,
        body_html=template.body_html,
        provider_template_name=template.provider_template_name,
        provider_language_code=template.provider_language_code,
    )
    template.save()
    record_audit_event(
        actor=actor,
        school=template.school,
        action="communications.template.updated",
        target_type="message_template",
        target_id=str(template.id),
        metadata={"fields": sorted(values)},
        request_id=request_id,
        ip_address=ip_address,
    )
    return template


@transaction.atomic
def create_template_version(
    *,
    school_id: UUID,
    template_id: UUID,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> MessageTemplate:
    set_school_context(school_id)
    try:
        source = (
            MessageTemplate.objects.select_for_update()
            .select_related("school")
            .get(
                id=template_id,
                school_id=school_id,
            )
        )
    except MessageTemplate.DoesNotExist as exc:
        raise NotFoundError(message="Message template was not found.") from exc
    if source.status == TemplateStatus.DRAFT:
        raise ConflictError(message="Approve the current draft before creating another version.")
    latest = (
        MessageTemplate.objects.select_for_update()
        .filter(school_id=school_id, family_id=source.family_id)
        .aggregate(value=Max("version"))["value"]
        or 0
    )
    version = MessageTemplate.objects.create(
        school=source.school,
        family_id=source.family_id,
        version=latest + 1,
        previous_version=source,
        code=source.code,
        name=source.name,
        channel=source.channel,
        purpose=source.purpose,
        subject=source.subject,
        body_text=source.body_text,
        body_html=source.body_html,
        provider_template_name=source.provider_template_name,
        provider_language_code=source.provider_language_code,
        variable_names=source.variable_names,
        created_by=actor,
    )
    record_audit_event(
        actor=actor,
        school=source.school,
        action="communications.template.version_created",
        target_type="message_template",
        target_id=str(version.id),
        metadata={"previous_version_id": str(source.id), "version": version.version},
        request_id=request_id,
        ip_address=ip_address,
    )
    return version


@transaction.atomic
def approve_template(
    *,
    school_id: UUID,
    template_id: UUID,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> MessageTemplate:
    set_school_context(school_id)
    try:
        template = (
            MessageTemplate.objects.select_for_update()
            .select_related("school")
            .get(
                id=template_id,
                school_id=school_id,
            )
        )
    except MessageTemplate.DoesNotExist as exc:
        raise NotFoundError(message="Message template was not found.") from exc
    if template.status != TemplateStatus.DRAFT:
        raise ConflictError(message="Only draft templates can be approved.")
    if (
        template.purpose == "invoice_issued"
        and MessageTemplate.objects.filter(
            school_id=school_id,
            channel=template.channel,
            purpose=template.purpose,
            status=TemplateStatus.APPROVED,
        )
        .exclude(id=template.id)
        .exists()
    ):
        raise ConflictError(
            code="invoice_template_already_approved",
            message="Retire the active invoice template for this channel before approving another.",
        )
    template.variable_names = validate_template_content(
        channel=template.channel,
        subject=template.subject,
        body_text=template.body_text,
        body_html=template.body_html,
        provider_template_name=template.provider_template_name,
        provider_language_code=template.provider_language_code,
    )
    template.status = TemplateStatus.APPROVED
    template.approved_by = actor
    template.approved_at = timezone.now()
    template.save()
    record_audit_event(
        actor=actor,
        school=template.school,
        action="communications.template.approved",
        target_type="message_template",
        target_id=str(template.id),
        metadata={
            "channel": template.channel,
            "purpose": template.purpose,
            "version": template.version,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return template


@transaction.atomic
def retire_template(
    *,
    school_id: UUID,
    template_id: UUID,
    actor: User,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> MessageTemplate:
    set_school_context(school_id)
    try:
        template = (
            MessageTemplate.objects.select_for_update()
            .select_related("school")
            .get(
                id=template_id,
                school_id=school_id,
            )
        )
    except MessageTemplate.DoesNotExist as exc:
        raise NotFoundError(message="Message template was not found.") from exc
    if template.status != TemplateStatus.APPROVED:
        raise ConflictError(message="Only approved templates can be retired.")
    template.status = TemplateStatus.RETIRED
    template.retired_by = actor
    template.retired_at = timezone.now()
    template.save()
    record_audit_event(
        actor=actor,
        school=template.school,
        action="communications.template.retired",
        target_type="message_template",
        target_id=str(template.id),
        metadata={"reason": reason},
        request_id=request_id,
        ip_address=ip_address,
    )
    return template


@transaction.atomic
def create_message_job(
    *,
    school_id: UUID,
    template_id: UUID,
    name: str,
    audience_kind: str,
    target_id: UUID | None,
    actor: User,
    request_id: str,
    ip_address: str | None,
    source: str = MessageSource.PORTAL,
    source_id: UUID | None = None,
) -> MessageJob:
    set_school_context(school_id)
    try:
        template = MessageTemplate.objects.select_related("school").get(
            id=template_id,
            school_id=school_id,
            status=TemplateStatus.APPROVED,
        )
    except MessageTemplate.DoesNotExist as exc:
        raise NotFoundError(message="Approved message template was not found.") from exc
    recipients = resolve_audience(
        school_id=school_id,
        template=template,
        audience_kind=audience_kind,
        target_id=target_id,
    )
    if len(recipients) > MAX_AUDIENCE_SIZE:
        raise UnprocessableEntityError(
            code="audience_too_large",
            message=f"Message audiences cannot exceed {MAX_AUDIENCE_SIZE:,} recipients.",
        )
    snapshot_at = timezone.now()
    job = MessageJob.objects.create(
        school=template.school,
        template=template,
        name=name,
        audience_kind=audience_kind,
        target_id=target_id,
        source=source,
        source_id=source_id,
        snapshot_at=snapshot_at,
        snapshot_checksum=audience_checksum(recipients, template.channel),
        total_recipients=len(recipients),
        created_by=actor,
    )
    MessageRecipient.objects.bulk_create(
        [
            MessageRecipient(
                school=template.school,
                message_job=job,
                guardian_id=recipient.guardian_id,
                student_id=recipient.student_id,
                invoice_id=recipient.invoice_id,
                channel=template.channel,
                destination=recipient.destination,
                destination_digest=recipient.destination_digest(template.channel),
                recipient_name=recipient.recipient_name,
                template_context=recipient.context,
                snapshot_checksum=recipient.checksum(template.channel),
            )
            for recipient in recipients
        ]
    )
    record_audit_event(
        actor=actor,
        school=template.school,
        action="communications.message_job.created",
        target_type="message_job",
        target_id=str(job.id),
        metadata={
            "audience_kind": audience_kind,
            "target_id": str(target_id) if target_id else None,
            "template_id": str(template.id),
            "template_version": template.version,
            "total_recipients": len(recipients),
            "source": source,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return job


@transaction.atomic
def queue_message_job(
    *,
    school_id: UUID,
    job_id: UUID,
    actor: User,
    scheduled_for: datetime | None,
    request_id: str,
    ip_address: str | None,
) -> MessageJob:
    set_school_context(school_id)
    try:
        job = (
            MessageJob.objects.select_for_update()
            .select_related("school")
            .get(
                id=job_id,
                school_id=school_id,
            )
        )
    except MessageJob.DoesNotExist as exc:
        raise NotFoundError(message="Message job was not found.") from exc
    if job.status != MessageJobStatus.DRAFT:
        raise ConflictError(message="Only draft message jobs can be sent or scheduled.")
    now = timezone.now()
    run_at = scheduled_for or now
    if scheduled_for is not None and scheduled_for <= now:
        raise UnprocessableEntityError(
            details={"scheduled_for": "Scheduled delivery must be in the future."}
        )
    job.status = (
        MessageJobStatus.SCHEDULED if scheduled_for is not None else MessageJobStatus.QUEUED
    )
    job.scheduled_for = scheduled_for
    job.save(update_fields=["status", "scheduled_for", "updated_at"])
    enqueue_outbox(
        topic=MESSAGE_JOB_DISPATCH_TOPIC,
        deduplication_key=str(job.id),
        payload={"school_id": str(school_id), "message_job_id": str(job.id)},
        queue="communications",
        school_id=school_id,
        aggregate_type="message_job",
        aggregate_id=job.id,
        available_at=run_at,
    )
    record_audit_event(
        actor=actor,
        school=job.school,
        action=(
            "communications.message_job.scheduled"
            if scheduled_for is not None
            else "communications.message_job.queued"
        ),
        target_type="message_job",
        target_id=str(job.id),
        metadata={"scheduled_for": scheduled_for.isoformat() if scheduled_for else None},
        request_id=request_id,
        ip_address=ip_address,
    )
    return job


def _latest_suppression(
    *,
    school_id: UUID,
    channel: str,
    digest: str,
) -> SuppressionEvent | None:
    return (
        SuppressionEvent.objects.filter(
            school_id=school_id,
            channel=channel,
            destination_digest=digest,
        )
        .order_by("-created_at", "-id")
        .first()
    )


def is_suppressed(*, school_id: UUID, channel: str, digest: str) -> bool:
    latest = _latest_suppression(
        school_id=school_id,
        channel=channel,
        digest=digest,
    )
    return latest is not None and latest.action == SuppressionAction.SUPPRESS


def _create_attempt(
    *,
    recipient: MessageRecipient,
    attempt_number: int,
    requested_by: User | None,
) -> MessageDeliveryAttempt:
    provider = "resend" if recipient.channel == MessageChannel.EMAIL else "meta"
    attempt = MessageDeliveryAttempt.objects.create(
        school_id=recipient.school_id,
        recipient=recipient,
        attempt_number=attempt_number,
        provider=provider,
        requested_by=requested_by,
    )
    if is_suppressed(
        school_id=recipient.school_id,
        channel=recipient.channel,
        digest=recipient.destination_digest,
    ):
        attempt.status = DeliveryStatus.SUPPRESSED
        attempt.failure_code = "recipient_suppressed"
        attempt.failure_detail = "Delivery was blocked by the suppression registry."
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
            school_id=recipient.school_id,
            attempt=attempt,
            status=DeliveryStatus.SUPPRESSED,
            provider=provider,
            occurred_at=attempt.finalized_at,
            failure_code=attempt.failure_code,
            detail=attempt.failure_detail,
        )
        append_invoice_delivery_event(
            attempt=attempt,
            status=DeliveryStatus.SUPPRESSED,
            failure_code=attempt.failure_code,
            detail=attempt.failure_detail,
        )
        return attempt
    MessageDeliveryEvent.objects.create(
        school_id=recipient.school_id,
        attempt=attempt,
        status=DeliveryStatus.QUEUED,
        provider=provider,
        occurred_at=timezone.now(),
    )
    enqueue_outbox(
        topic=DELIVERY_SEND_TOPIC,
        deduplication_key=str(attempt.id),
        payload={"school_id": str(recipient.school_id), "delivery_attempt_id": str(attempt.id)},
        queue="communications",
        school_id=recipient.school_id,
        aggregate_type="message_delivery",
        aggregate_id=attempt.id,
    )
    return attempt


@transaction.atomic
def dispatch_message_job(*, school_id: UUID, job_id: UUID) -> MessageJob:
    set_school_context(school_id)
    try:
        job = MessageJob.objects.select_for_update().get(id=job_id, school_id=school_id)
    except MessageJob.DoesNotExist as exc:
        raise NotFoundError(message="Message job was not found.") from exc
    if job.status == MessageJobStatus.CANCELLED:
        return job
    if job.status in {
        MessageJobStatus.COMPLETED,
        MessageJobStatus.PARTIAL_FAILURE,
        MessageJobStatus.FAILED,
    }:
        return job
    if job.status not in {
        MessageJobStatus.SCHEDULED,
        MessageJobStatus.QUEUED,
        MessageJobStatus.PROCESSING,
    }:
        raise ConflictError(message="The message job is not ready for dispatch.")
    job.status = MessageJobStatus.PROCESSING
    job.started_at = job.started_at or timezone.now()
    job.save(update_fields=["status", "started_at", "updated_at"])
    recipients = MessageRecipient.objects.filter(message_job=job).order_by("id")
    for recipient in recipients:
        if recipient.delivery_attempts.exists():
            continue
        _create_attempt(
            recipient=recipient,
            attempt_number=1,
            requested_by=job.created_by,
        )
    return recompute_message_job(job.id, school_id=school_id)


@transaction.atomic
def recompute_message_job(job_id: UUID, *, school_id: UUID) -> MessageJob:
    set_school_context(school_id)
    job = MessageJob.objects.select_for_update().get(id=job_id, school_id=school_id)
    latest_attempts: list[MessageDeliveryAttempt] = []
    for recipient in MessageRecipient.objects.filter(message_job=job).prefetch_related(
        "delivery_attempts"
    ):
        attempt = max(
            recipient.delivery_attempts.all(),
            key=lambda item: item.attempt_number,
            default=None,
        )
        if attempt is not None:
            latest_attempts.append(attempt)
    counts = {status: 0 for status in DeliveryStatus.values}
    for attempt in latest_attempts:
        counts[attempt.status] += 1
    job.queued_recipients = counts[DeliveryStatus.QUEUED] + counts[DeliveryStatus.PROCESSING]
    job.submitted_recipients = (
        counts[DeliveryStatus.SUBMITTED]
        + counts[DeliveryStatus.DELIVERED]
        + counts[DeliveryStatus.READ]
    )
    job.delivered_recipients = counts[DeliveryStatus.DELIVERED] + counts[DeliveryStatus.READ]
    job.failed_recipients = counts[DeliveryStatus.FAILED] + counts[DeliveryStatus.CANCELLED]
    job.suppressed_recipients = counts[DeliveryStatus.SUPPRESSED]
    terminal = sum(
        counts[status]
        for status in (
            DeliveryStatus.SUBMITTED,
            DeliveryStatus.DELIVERED,
            DeliveryStatus.READ,
            DeliveryStatus.FAILED,
            DeliveryStatus.SUPPRESSED,
            DeliveryStatus.CANCELLED,
        )
    )
    if latest_attempts and terminal == len(latest_attempts):
        if job.failed_recipients == len(latest_attempts):
            job.status = MessageJobStatus.FAILED
        elif job.failed_recipients:
            job.status = MessageJobStatus.PARTIAL_FAILURE
        else:
            job.status = MessageJobStatus.COMPLETED
        job.completed_at = job.completed_at or timezone.now()
    job.save(
        update_fields=[
            "queued_recipients",
            "submitted_recipients",
            "delivered_recipients",
            "failed_recipients",
            "suppressed_recipients",
            "status",
            "completed_at",
            "updated_at",
        ]
    )
    return job


@transaction.atomic
def cancel_message_job(
    *,
    school_id: UUID,
    job_id: UUID,
    actor: User,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> MessageJob:
    set_school_context(school_id)
    try:
        job = (
            MessageJob.objects.select_for_update()
            .select_related("school")
            .get(
                id=job_id,
                school_id=school_id,
            )
        )
    except MessageJob.DoesNotExist as exc:
        raise NotFoundError(message="Message job was not found.") from exc
    if job.status not in {
        MessageJobStatus.DRAFT,
        MessageJobStatus.SCHEDULED,
        MessageJobStatus.QUEUED,
    }:
        raise ConflictError(message="This message job can no longer be cancelled.")
    now = timezone.now()
    job.status = MessageJobStatus.CANCELLED
    job.cancelled_at = now
    job.cancelled_by = actor
    job.cancellation_reason = reason
    job.completed_at = now
    job.save(
        update_fields=[
            "status",
            "cancelled_at",
            "cancelled_by",
            "cancellation_reason",
            "completed_at",
            "updated_at",
        ]
    )
    attempts = MessageDeliveryAttempt.objects.select_for_update().filter(
        recipient__message_job=job,
        status=DeliveryStatus.QUEUED,
    )
    for attempt in attempts:
        attempt.status = DeliveryStatus.CANCELLED
        attempt.failure_code = "job_cancelled"
        attempt.failure_detail = "The message job was cancelled before provider submission."
        attempt.finalized_at = now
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
            occurred_at=now,
            failure_code=attempt.failure_code,
            detail=attempt.failure_detail,
        )
        append_invoice_delivery_event(
            attempt=attempt,
            status=DeliveryStatus.CANCELLED,
            failure_code=attempt.failure_code,
            detail=attempt.failure_detail,
        )
    record_audit_event(
        actor=actor,
        school=job.school,
        action="communications.message_job.cancelled",
        target_type="message_job",
        target_id=str(job.id),
        metadata={"reason": reason},
        request_id=request_id,
        ip_address=ip_address,
    )
    return job


@transaction.atomic
def retry_delivery(
    *,
    school_id: UUID,
    attempt_id: UUID,
    actor: User,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> MessageDeliveryAttempt:
    set_school_context(school_id)
    try:
        attempt = (
            MessageDeliveryAttempt.objects.select_for_update()
            .select_related("recipient", "recipient__message_job", "recipient__message_job__school")
            .get(id=attempt_id, school_id=school_id)
        )
    except MessageDeliveryAttempt.DoesNotExist as exc:
        raise NotFoundError(message="Delivery attempt was not found.") from exc
    if attempt.status not in {
        DeliveryStatus.FAILED,
        DeliveryStatus.SUPPRESSED,
        DeliveryStatus.CANCELLED,
    }:
        raise ConflictError(message="Only failed, suppressed, or cancelled deliveries can retry.")
    if attempt.recipient.message_job.status == MessageJobStatus.CANCELLED:
        raise ConflictError(message="A cancelled message job cannot be retried.")
    latest_attempt = (
        MessageDeliveryAttempt.objects.filter(recipient=attempt.recipient)
        .order_by("-attempt_number")
        .first()
    )
    if latest_attempt is None or latest_attempt.id != attempt.id:
        raise ConflictError(
            code="delivery_retry_superseded",
            message="A newer delivery attempt already exists for this recipient.",
        )
    if is_suppressed(
        school_id=school_id,
        channel=attempt.recipient.channel,
        digest=attempt.recipient.destination_digest,
    ):
        raise ConflictError(
            code="recipient_suppressed",
            message="Release the recipient suppression before retrying.",
        )
    last_number = (
        MessageDeliveryAttempt.objects.filter(recipient=attempt.recipient).aggregate(
            value=Max("attempt_number")
        )["value"]
        or 0
    )
    if last_number >= MAX_DELIVERY_ATTEMPTS:
        raise ConflictError(message="The maximum delivery retry count has been reached.")
    retried = _create_attempt(
        recipient=attempt.recipient,
        attempt_number=last_number + 1,
        requested_by=actor,
    )
    message_job = attempt.recipient.message_job
    message_job.status = MessageJobStatus.PROCESSING
    message_job.completed_at = None
    message_job.save(update_fields=["status", "completed_at", "updated_at"])
    record_audit_event(
        actor=actor,
        school=attempt.recipient.message_job.school,
        action="communications.delivery.retried",
        target_type="message_delivery_attempt",
        target_id=str(retried.id),
        metadata={
            "previous_attempt_id": str(attempt.id),
            "reason": reason,
            "attempt_number": retried.attempt_number,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return retried


@transaction.atomic
def create_suppression_event(
    *,
    school_id: UUID,
    channel: str,
    destination: str,
    action: str,
    source: str,
    reason: str,
    actor: User | None,
    request_id: str = "",
    ip_address: str | None = None,
    provider_event_id: str = "",
) -> SuppressionEvent:
    set_school_context(school_id)
    if channel not in MessageChannel.values:
        raise UnprocessableEntityError(
            code="unsupported_channel",
            message="Only email and WhatsApp messaging are supported.",
            details={"channel": channel},
        )
    if action not in SuppressionAction.values:
        raise UnprocessableEntityError(details={"action": "Unsupported suppression action."})
    school = School.objects.select_for_update().filter(id=school_id).first()
    if school is None:
        raise NotFoundError(message="School was not found.")
    digest = destination_digest(channel, destination)
    latest = _latest_suppression(school_id=school_id, channel=channel, digest=digest)
    desired_active = action == SuppressionAction.SUPPRESS
    if latest is not None and (latest.action == SuppressionAction.SUPPRESS) == desired_active:
        if provider_event_id and latest.provider_event_id == provider_event_id:
            return latest
        raise ConflictError(
            code="suppression_state_unchanged",
            message="The destination already has the requested suppression state.",
        )
    try:
        event = SuppressionEvent.objects.create(
            school=school,
            channel=channel,
            destination_digest=digest,
            action=action,
            source=source,
            reason=reason,
            actor=actor,
            provider_event_id=provider_event_id,
        )
    except IntegrityError:
        if provider_event_id:
            return SuppressionEvent.objects.get(provider_event_id=provider_event_id)
        raise
    record_audit_event(
        actor=actor,
        school=school,
        action=f"communications.suppression.{action}",
        target_type="suppression_event",
        target_id=str(event.id),
        metadata={
            "channel": channel,
            "destination_digest": digest,
            "reason": reason,
            "source": source,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return event
