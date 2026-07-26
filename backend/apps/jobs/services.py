from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

from django.db import connection, transaction
from django.db.models import Count, Min, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core.middleware import get_request_id
from apps.jobs.errors import JobError, OutboxPayloadConflictError
from apps.jobs.logging import (
    bind_outbox_log_context,
    job_error_fields,
    job_log_extra,
    outbox_request_id,
    safe_request_id,
)
from apps.jobs.models import (
    DeadLetterRecord,
    OutboxEvent,
    OutboxStatus,
    ProviderWebhookReceipt,
    TaskRun,
    TaskRunState,
    WebhookStatus,
)
from apps.jobs.registry import HandlerRegistry, handler_registry

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE_LENGTH = 1000
MAX_OUTBOX_PAYLOAD_BYTES = 256 * 1024
MAX_OUTBOX_HEADERS_BYTES = 8 * 1024
DEFAULT_LOCK_TIMEOUT_SECONDS = 900
DEFAULT_RETRY_BASE_SECONDS = 15
DEFAULT_RETRY_MAX_SECONDS = 3600
ALLOWED_RESULT_METADATA_KEYS = frozenset(
    {
        "already_processed",
        "checksum_sha256",
        "count",
        "duplicate",
        "external_id",
        "failed_count",
        "object_key",
        "outcome",
        "processed_count",
        "provider_id",
        "provider_reference",
        "row_count",
        "size_bytes",
        "status",
        "version_id",
        "webhook_receipt_id",
    }
)

ScheduleCallback = Callable[[UUID, str], None]
WEBHOOK_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,159}$")


@dataclass(frozen=True)
class ProcessingResult:
    state: str
    event_id: UUID
    retry_at: datetime | None = None
    result_metadata: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class QueueSnapshot:
    pending: int
    dispatching: int
    retrying: int
    dispatched: int
    dead_letter: int
    unresolved_dead_letters: int
    unprocessed_webhooks: int
    oldest_ready_at: datetime | None
    oldest_unprocessed_webhook_at: datetime | None
    total_attempts: int
    total_retries: int


def canonical_payload(payload: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    try:
        encoded = json.dumps(
            dict(payload),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("Outbox payload must contain JSON-serialisable values.") from exc
    if len(encoded) > MAX_OUTBOX_PAYLOAD_BYTES:
        raise ValueError("Outbox payload cannot exceed 256 KiB.")
    return json.loads(encoded), hashlib.sha256(encoded).hexdigest()


def _safe_error_message(error: BaseException) -> str:
    if isinstance(error, JobError):
        message = error.safe_message
    else:
        message = "The job handler failed unexpectedly."
    return message[:MAX_ERROR_MESSAGE_LENGTH]


def _error_code(error: BaseException) -> str:
    if isinstance(error, JobError):
        return error.code[:80]
    return "handler_error"


def _is_retryable(error: BaseException) -> bool:
    if isinstance(error, JobError):
        return error.retryable
    return True


def _default_scheduler(event_id: UUID, queue: str) -> None:
    from apps.jobs.tasks import dispatch_outbox_event

    dispatch_outbox_event.apply_async(args=[str(event_id)], queue=queue)


def _schedule_safely(
    event_id: UUID,
    queue: str,
    scheduler: ScheduleCallback,
    *,
    request_id: str = "",
) -> None:
    try:
        scheduler(event_id, queue)
    except Exception as exc:
        logger.error(
            "outbox_schedule_failed",
            extra=job_log_extra(
                request_id=request_id,
                outbox_event_id=event_id,
                queue=queue,
                **job_error_fields(exc, default_code="schedule_failed"),
            ),
        )


def enqueue_outbox(
    *,
    topic: str,
    deduplication_key: str,
    payload: Mapping[str, Any],
    queue: str = "default",
    school_id: UUID | None = None,
    aggregate_type: str = "",
    aggregate_id: UUID | None = None,
    headers: Mapping[str, str] | None = None,
    max_attempts: int = 8,
    available_at: datetime | None = None,
    scheduler: ScheduleCallback | None = None,
) -> OutboxEvent:
    if not connection.in_atomic_block:
        raise RuntimeError("enqueue_outbox must be called inside transaction.atomic().")
    normalised_topic = topic.strip()
    normalised_key = deduplication_key.strip()
    normalised_queue = queue.strip()
    if not normalised_topic or not normalised_key or not normalised_queue:
        raise ValueError("Topic, deduplication key, and queue are required.")
    if len(normalised_topic) > 160:
        raise ValueError("Topic cannot exceed 160 characters.")
    if len(normalised_key) > 255:
        raise ValueError("Deduplication key cannot exceed 255 characters.")
    if len(normalised_queue) > 64:
        raise ValueError("Queue cannot exceed 64 characters.")
    if len(aggregate_type.strip()) > 80:
        raise ValueError("Aggregate type cannot exceed 80 characters.")
    if max_attempts < 1 or max_attempts > 100:
        raise ValueError("max_attempts must be between 1 and 100.")
    clean_payload, digest = canonical_payload(payload)
    clean_headers = {str(key): str(value) for key, value in (headers or {}).items()}
    supplied_request_id = clean_headers.get("request_id")
    if supplied_request_id is not None and not safe_request_id(supplied_request_id):
        raise ValueError("Outbox request_id headers must be printable and at most 100 characters.")
    originating_request_id = (
        safe_request_id(supplied_request_id)
        or safe_request_id(get_request_id())
        or safe_request_id(clean_payload.get("request_id"))
    )
    if originating_request_id:
        clean_headers["request_id"] = originating_request_id
    if len(clean_headers) > 32:
        raise ValueError("Outbox headers cannot contain more than 32 entries.")
    encoded_headers = json.dumps(
        clean_headers,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(encoded_headers) > MAX_OUTBOX_HEADERS_BYTES:
        raise ValueError("Outbox headers cannot exceed 8 KiB.")
    ready_at = available_at or timezone.now()
    event, created = OutboxEvent.objects.get_or_create(
        topic=normalised_topic,
        deduplication_key=normalised_key,
        defaults={
            "queue": normalised_queue,
            "school_id": school_id,
            "aggregate_type": aggregate_type.strip(),
            "aggregate_id": aggregate_id,
            "payload": clean_payload,
            "payload_digest": digest,
            "headers": clean_headers,
            "max_attempts": max_attempts,
            "available_at": ready_at,
        },
    )
    if not created and (
        event.payload_digest != digest
        or event.queue != normalised_queue
        or event.school_id != school_id
        or event.aggregate_type != aggregate_type.strip()
        or event.aggregate_id != aggregate_id
    ):
        raise OutboxPayloadConflictError
    if event.status in {OutboxStatus.PENDING, OutboxStatus.RETRYING}:
        callback = scheduler or _default_scheduler
        event_request_id = outbox_request_id(event)
        transaction.on_commit(
            lambda: _schedule_safely(
                event.id,
                event.queue,
                callback,
                request_id=event_request_id,
            ),
            robust=True,
        )
    return event


def _claim_event(event_id: UUID) -> tuple[OutboxEvent | None, UUID | None]:
    now = timezone.now()
    with transaction.atomic():
        queryset = OutboxEvent.objects.select_for_update()
        event = queryset.filter(id=event_id).first()
        if event is None:
            return None, None
        if event.status not in {OutboxStatus.PENDING, OutboxStatus.RETRYING}:
            return event, None
        if event.available_at > now:
            return event, None
        token = uuid4()
        event.status = OutboxStatus.DISPATCHING
        event.lock_token = token
        event.locked_at = now
        event.attempt_count += 1
        event.save(
            update_fields=[
                "status",
                "lock_token",
                "locked_at",
                "attempt_count",
                "updated_at",
            ]
        )
        return event, token


def retry_delay_seconds(
    attempt_count: int,
    *,
    base_seconds: int = DEFAULT_RETRY_BASE_SECONDS,
    maximum_seconds: int = DEFAULT_RETRY_MAX_SECONDS,
) -> int:
    exponent = max(0, min(attempt_count - 1, 20))
    calculated = base_seconds * (2**exponent)
    return maximum_seconds if calculated > maximum_seconds else calculated


def _mark_succeeded(
    event_id: UUID,
    lock_token: UUID,
    metadata: Mapping[str, Any] | None,
) -> ProcessingResult:
    result_metadata = dict(metadata or {})
    unexpected_keys = sorted(set(result_metadata) - ALLOWED_RESULT_METADATA_KEYS)
    if unexpected_keys:
        raise JobError(
            code="unsafe_result_metadata",
            message=(
                "The job result contained unsupported operational metadata keys: "
                + ", ".join(unexpected_keys)
                + "."
            ),
            retryable=False,
        )
    if any(
        not isinstance(value, str | int | float | bool | type(None))
        or (isinstance(value, str) and len(value) > 500)
        for value in result_metadata.values()
    ):
        raise JobError(
            code="unsafe_result_metadata",
            message="Job result metadata must contain only bounded scalar values.",
            retryable=False,
        )
    encoded_metadata = json.dumps(
        result_metadata,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(encoded_metadata) > 16 * 1024:
        raise JobError(
            code="result_metadata_too_large",
            message="The job result metadata exceeded 16 KiB.",
            retryable=False,
        )
    now = timezone.now()
    with transaction.atomic():
        event = OutboxEvent.objects.select_for_update().get(id=event_id)
        if event.status == OutboxStatus.DISPATCHED:
            return ProcessingResult(OutboxStatus.DISPATCHED, event.id)
        if event.status != OutboxStatus.DISPATCHING or event.lock_token != lock_token:
            return ProcessingResult(event.status, event.id)
        event.status = OutboxStatus.DISPATCHED
        event.dispatched_at = now
        event.lock_token = None
        event.locked_at = None
        event.last_error_code = ""
        event.last_error_message = ""
        event.save(
            update_fields=[
                "status",
                "dispatched_at",
                "lock_token",
                "locked_at",
                "last_error_code",
                "last_error_message",
                "updated_at",
            ]
        )
    return ProcessingResult(
        OutboxStatus.DISPATCHED,
        event_id,
        result_metadata=result_metadata,
    )


def _mark_failed(
    event_id: UUID,
    lock_token: UUID,
    error: BaseException,
) -> ProcessingResult:
    now = timezone.now()
    code = _error_code(error)
    message = _safe_error_message(error)
    with transaction.atomic():
        event = OutboxEvent.objects.select_for_update().get(id=event_id)
        if event.status != OutboxStatus.DISPATCHING or event.lock_token != lock_token:
            return ProcessingResult(event.status, event.id)
        exhausted = event.attempt_count >= event.max_attempts or not _is_retryable(error)
        event.last_error_code = code
        event.last_error_message = message
        event.first_failed_at = event.first_failed_at or now
        event.lock_token = None
        event.locked_at = None
        if exhausted:
            event.status = OutboxStatus.DEAD_LETTER
            event.dead_lettered_at = now
            occurrence = DeadLetterRecord.objects.filter(outbox_event_id=event.id).count() + 1
            DeadLetterRecord.objects.create(
                outbox_event_id=event.id,
                school_id=event.school_id,
                occurrence=occurrence,
                topic=event.topic,
                queue=event.queue,
                payload_digest=event.payload_digest,
                attempts=event.attempt_count,
                reason_code=code,
                reason_message=message,
                first_failed_at=event.first_failed_at,
                last_failed_at=now,
            )
            retry_at = None
        else:
            event.status = OutboxStatus.RETRYING
            retry_at = now + timedelta(seconds=retry_delay_seconds(event.attempt_count))
            event.available_at = retry_at
        event.save(
            update_fields=[
                "status",
                "available_at",
                "dead_lettered_at",
                "first_failed_at",
                "last_error_code",
                "last_error_message",
                "lock_token",
                "locked_at",
                "updated_at",
            ]
        )
    return ProcessingResult(event.status, event.id, retry_at=retry_at)


def process_outbox_event(
    event_id: UUID,
    *,
    registry: HandlerRegistry | None = None,
) -> ProcessingResult:
    event, lock_token = _claim_event(event_id)
    if event is None:
        logger.warning(
            "outbox_event_not_found",
            extra=job_log_extra(
                outbox_event_id=event_id,
                error_code="outbox_event_not_found",
                state="not_found",
            ),
        )
        return ProcessingResult("not_found", event_id)
    if lock_token is None:
        retry_at = (
            event.available_at
            if event.status in {OutboxStatus.PENDING, OutboxStatus.RETRYING}
            else None
        )
        return ProcessingResult(event.status, event.id, retry_at=retry_at)
    active_registry = registry or handler_registry
    with bind_outbox_log_context(event):
        logger.info(
            "outbox_handler_started",
            extra=job_log_extra(event=event, state=OutboxStatus.DISPATCHING),
        )
        try:
            handler = active_registry.handler(event.topic)
            metadata = handler(event.payload, event.headers)
            result = _mark_succeeded(event.id, lock_token, metadata)
        except Exception as exc:
            result = _mark_failed(event.id, lock_token, exc)
            logger.warning(
                "outbox_handler_failed",
                extra=job_log_extra(
                    event=event,
                    state=result.state,
                    **job_error_fields(exc, default_code=_error_code(exc)),
                ),
            )
            return result
        logger.info(
            "outbox_handler_succeeded",
            extra=job_log_extra(event=event, state=result.state, outcome="completed"),
        )
        return result


def start_task_run(
    *,
    task_id: str,
    task_name: str,
    event_id: UUID | None,
    queue: str,
) -> tuple[TaskRun, bool]:
    now = timezone.now()
    with transaction.atomic():
        run, created = TaskRun.objects.select_for_update().get_or_create(
            task_id=task_id,
            defaults={
                "task_name": task_name,
                "outbox_event_id": event_id,
                "queue": queue,
                "state": TaskRunState.RECEIVED,
            },
        )
        if not created and (
            run.task_name != task_name or run.outbox_event_id != event_id or run.queue != queue
        ):
            raise JobError(
                code="task_identity_conflict",
                message="The task delivery ID is already associated with different work.",
                retryable=False,
            )
        if run.state == TaskRunState.SUCCEEDED:
            return run, False
        run.state = TaskRunState.RUNNING
        run.delivery_count += 1
        run.started_at = run.started_at or now
        run.finished_at = None
        run.retry_at = None
        run.save(
            update_fields=[
                "state",
                "delivery_count",
                "started_at",
                "finished_at",
                "retry_at",
                "updated_at",
            ]
        )
    return run, created


def finish_task_run(run: TaskRun, result: ProcessingResult) -> TaskRun:
    now = timezone.now()
    with transaction.atomic():
        current = TaskRun.objects.select_for_update().get(id=run.id)
        if result.state in {OutboxStatus.PENDING, OutboxStatus.RETRYING}:
            current.state = TaskRunState.RETRYING
            current.retry_at = result.retry_at
            event = OutboxEvent.objects.filter(id=result.event_id).first()
            if event is not None:
                current.last_error_code = event.last_error_code
                current.last_error_message = event.last_error_message
        elif result.state == OutboxStatus.DEAD_LETTER:
            current.state = TaskRunState.DEAD_LETTER
            current.finished_at = now
            event = OutboxEvent.objects.filter(id=result.event_id).first()
            if event is not None:
                current.last_error_code = event.last_error_code
                current.last_error_message = event.last_error_message
        elif result.state in {OutboxStatus.DISPATCHED, OutboxStatus.DISPATCHING}:
            current.state = TaskRunState.SUCCEEDED
            current.finished_at = now
        else:
            current.state = TaskRunState.FAILED
            current.finished_at = now
            current.last_error_code = "outbox_event_not_found"
            current.last_error_message = "The referenced outbox event was not found."
        current.result_metadata = dict(result.result_metadata or {})
        current.save(
            update_fields=[
                "state",
                "retry_at",
                "finished_at",
                "result_metadata",
                "last_error_code",
                "last_error_message",
                "updated_at",
            ]
        )
    return current


def fail_task_run(run: TaskRun, error: BaseException) -> TaskRun:
    with transaction.atomic():
        current = TaskRun.objects.select_for_update().get(id=run.id)
        current.state = TaskRunState.FAILED
        current.finished_at = timezone.now()
        current.last_error_code = _error_code(error)
        current.last_error_message = _safe_error_message(error)
        current.save(
            update_fields=[
                "state",
                "finished_at",
                "last_error_code",
                "last_error_message",
                "updated_at",
            ]
        )
    return current


def schedule_due_events(
    *,
    limit: int = 500,
    scheduler: ScheduleCallback | None = None,
) -> int:
    if limit < 1 or limit > 5000:
        raise ValueError("limit must be between 1 and 5000.")
    now = timezone.now()
    events = list(
        OutboxEvent.objects.filter(
            status__in=(OutboxStatus.PENDING, OutboxStatus.RETRYING),
            available_at__lte=now,
        )
        .order_by("available_at", "created_at", "id")
        .only(
            "id",
            "queue",
            "topic",
            "headers",
            "payload",
            "school_id",
            "attempt_count",
            "max_attempts",
        )[:limit]
    )
    callback = scheduler or _default_scheduler
    scheduled = 0
    for event in events:
        with bind_outbox_log_context(event):
            try:
                callback(event.id, event.queue)
            except Exception as exc:
                logger.error(
                    "outbox_schedule_failed",
                    extra=job_log_extra(
                        event=event,
                        **job_error_fields(exc, default_code="schedule_failed"),
                    ),
                )
            else:
                scheduled += 1
    return scheduled


def recover_stale_events(
    *,
    lock_timeout_seconds: int = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> int:
    if lock_timeout_seconds < 30:
        raise ValueError("lock_timeout_seconds must be at least 30.")
    now = timezone.now()
    cutoff = now - timedelta(seconds=lock_timeout_seconds)
    with transaction.atomic():
        stale_ids = list(
            OutboxEvent.objects.select_for_update()
            .filter(
                status=OutboxStatus.DISPATCHING,
                locked_at__lt=cutoff,
            )
            .values_list("id", flat=True)
        )
        if not stale_ids:
            return 0
        recovered = OutboxEvent.objects.filter(id__in=stale_ids).update(
            status=OutboxStatus.RETRYING,
            available_at=now,
            lock_token=None,
            locked_at=None,
            last_error_code="worker_lost",
            last_error_message="The worker lease expired before completion.",
            first_failed_at=Coalesce("first_failed_at", now),
            updated_at=now,
        )
        TaskRun.objects.filter(
            outbox_event_id__in=stale_ids,
            state=TaskRunState.RUNNING,
        ).update(
            state=TaskRunState.FAILED,
            finished_at=now,
            last_error_code="worker_lost",
            last_error_message="The worker lease expired before completion.",
            updated_at=now,
        )
        return recovered


def requeue_dead_letter(
    *,
    record_id: UUID,
    actor_reference: str,
    reason: str,
    scheduler: ScheduleCallback | None = None,
) -> OutboxEvent:
    clean_actor = actor_reference.strip()
    clean_reason = reason.strip()
    if not clean_actor:
        raise ValueError("actor_reference is required.")
    if len(clean_reason) < 5:
        raise ValueError("A requeue reason of at least five characters is required.")
    now = timezone.now()
    with transaction.atomic():
        record = DeadLetterRecord.objects.select_for_update().get(id=record_id)
        if record.requeued_at is not None:
            raise ValueError("This dead-letter occurrence has already been requeued.")
        event = OutboxEvent.objects.select_for_update().get(id=record.outbox_event_id)
        if event.status != OutboxStatus.DEAD_LETTER:
            raise ValueError("The outbox event is not currently dead-lettered.")
        record.requeued_at = now
        record.requeued_by = clean_actor
        record.requeue_reason = clean_reason
        record.save(
            update_fields=[
                "requeued_at",
                "requeued_by",
                "requeue_reason",
                "updated_at",
            ]
        )
        event.status = OutboxStatus.PENDING
        event.available_at = now
        event.attempt_count = 0
        event.dead_lettered_at = None
        event.first_failed_at = None
        event.last_error_code = ""
        event.last_error_message = ""
        event.save(
            update_fields=[
                "status",
                "available_at",
                "attempt_count",
                "dead_lettered_at",
                "first_failed_at",
                "last_error_code",
                "last_error_message",
                "updated_at",
            ]
        )
        callback = scheduler or _default_scheduler
        event_request_id = outbox_request_id(event)
        transaction.on_commit(
            lambda: _schedule_safely(
                event.id,
                event.queue,
                callback,
                request_id=event_request_id,
            ),
            robust=True,
        )
    return event


def ingest_verified_webhook(
    *,
    provider: str,
    event_id: str,
    event_type: str,
    payload: Mapping[str, Any],
    school_id: UUID | None = None,
    queue: str = "webhooks",
    scheduler: ScheduleCallback | None = None,
) -> tuple[ProviderWebhookReceipt, OutboxEvent, bool]:
    clean_provider = provider.strip().lower()
    clean_event_id = event_id.strip()
    clean_event_type = event_type.strip()
    if not clean_provider or not clean_event_id or not clean_event_type:
        raise ValueError("Provider, event_id, and event_type are required.")
    if not WEBHOOK_NAME_PATTERN.fullmatch(clean_provider):
        raise ValueError("Provider name is invalid.")
    if not WEBHOOK_NAME_PATTERN.fullmatch(clean_event_type):
        raise ValueError("Webhook event type is invalid.")
    if len(clean_event_id) > 255:
        raise ValueError("Webhook event_id cannot exceed 255 characters.")
    clean_payload, digest = canonical_payload(payload)
    with transaction.atomic():
        receipt, created = ProviderWebhookReceipt.objects.get_or_create(
            provider=clean_provider,
            event_id=clean_event_id,
            defaults={
                "event_type": clean_event_type,
                "school_id": school_id,
                "payload": clean_payload,
                "payload_digest": digest,
                "verified_at": timezone.now(),
            },
        )
        if not created and (
            receipt.payload_digest != digest or receipt.event_type != clean_event_type
        ):
            raise OutboxPayloadConflictError
        event = enqueue_outbox(
            topic=f"webhooks.{clean_provider}.{clean_event_type}",
            deduplication_key=f"{clean_provider}:{clean_event_id}",
            payload={
                "webhook_receipt_id": str(receipt.id),
                "provider": clean_provider,
                "event_id": clean_event_id,
                "event_type": clean_event_type,
            },
            queue=queue,
            school_id=school_id,
            max_attempts=12,
            scheduler=scheduler,
        )
    return receipt, event, created


def mark_webhook_processed(receipt_id: UUID) -> ProviderWebhookReceipt:
    with transaction.atomic():
        receipt = ProviderWebhookReceipt.objects.select_for_update().get(id=receipt_id)
        if receipt.status == WebhookStatus.PROCESSED:
            return receipt
        receipt.status = WebhookStatus.PROCESSED
        receipt.processed_at = timezone.now()
        receipt.last_error_code = ""
        receipt.last_error_message = ""
        receipt.save(
            update_fields=[
                "status",
                "processed_at",
                "last_error_code",
                "last_error_message",
                "updated_at",
            ]
        )
    return receipt


def mark_webhook_failed(
    receipt_id: UUID,
    error: BaseException,
) -> ProviderWebhookReceipt:
    with transaction.atomic():
        receipt = ProviderWebhookReceipt.objects.select_for_update().get(id=receipt_id)
        if receipt.status == WebhookStatus.PROCESSED:
            return receipt
        receipt.status = WebhookStatus.FAILED
        receipt.last_error_code = _error_code(error)
        receipt.last_error_message = _safe_error_message(error)
        receipt.save(
            update_fields=[
                "status",
                "last_error_code",
                "last_error_message",
                "updated_at",
            ]
        )
    return receipt


def queue_snapshot() -> QueueSnapshot:
    status_counts = {
        row["status"]: row["count"]
        for row in OutboxEvent.objects.values("status").annotate(count=Count("id"))
    }
    ready = OutboxEvent.objects.filter(
        status__in=(OutboxStatus.PENDING, OutboxStatus.RETRYING)
    ).aggregate(oldest=Min("available_at"))
    attempts = OutboxEvent.objects.aggregate(
        total=Sum("attempt_count"),
        attempted=Count("id", filter=Q(attempt_count__gt=0)),
    )
    webhook = ProviderWebhookReceipt.objects.exclude(status="processed").aggregate(
        oldest=Min("created_at")
    )
    return QueueSnapshot(
        pending=status_counts.get(OutboxStatus.PENDING, 0),
        dispatching=status_counts.get(OutboxStatus.DISPATCHING, 0),
        retrying=status_counts.get(OutboxStatus.RETRYING, 0),
        dispatched=status_counts.get(OutboxStatus.DISPATCHED, 0),
        dead_letter=status_counts.get(OutboxStatus.DEAD_LETTER, 0),
        unresolved_dead_letters=DeadLetterRecord.objects.filter(requeued_at__isnull=True).count(),
        unprocessed_webhooks=ProviderWebhookReceipt.objects.exclude(status="processed").count(),
        oldest_ready_at=ready["oldest"],
        oldest_unprocessed_webhook_at=webhook["oldest"],
        total_attempts=attempts["total"] or 0,
        total_retries=max(
            0,
            (attempts["total"] or 0) - (attempts["attempted"] or 0),
        ),
    )


def oldest_running_task_at() -> datetime | None:
    value = TaskRun.objects.filter(state=TaskRunState.RUNNING).aggregate(oldest=Min("started_at"))
    return cast(datetime | None, value["oldest"])


def task_state_counts() -> dict[str, int]:
    return {
        row["state"]: row["count"]
        for row in TaskRun.objects.values("state").annotate(count=Count("id"))
    }


def webhook_lag_by_provider() -> dict[str, datetime | None]:
    return {
        row["provider"]: row["oldest"]
        for row in ProviderWebhookReceipt.objects.filter(~Q(status="processed"))
        .values("provider")
        .annotate(oldest=Min("created_at"))
    }
