from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from celery import shared_task
from celery.exceptions import MaxRetriesExceededError, Retry
from django.utils import timezone

from apps.jobs.logging import (
    bind_outbox_log_context,
    job_error_fields,
    job_log_extra,
)
from apps.jobs.models import OutboxEvent, OutboxStatus, TaskRunState
from apps.jobs.services import (
    fail_task_run,
    finish_task_run,
    process_outbox_event,
    recover_stale_events,
    schedule_due_events,
    start_task_run,
)

logger = logging.getLogger(__name__)


def _task_identity(task: Any) -> tuple[str, str]:
    request = task.request
    task_id = str(request.id or uuid4())
    delivery_info = request.delivery_info or {}
    queue = str(delivery_info.get("routing_key") or "default")
    return task_id, queue


@shared_task(
    bind=True,
    name="jobs.dispatch_outbox_event",
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=100,
)  # type: ignore[misc]
def dispatch_outbox_event(task: Any, event_id: str) -> dict[str, Any]:
    event_uuid = UUID(event_id)
    task_id, queue = _task_identity(task)
    event = (
        OutboxEvent.objects.only(
            "id",
            "queue",
            "topic",
            "headers",
            "payload",
            "school_id",
            "attempt_count",
            "max_attempts",
        )
        .filter(id=event_uuid)
        .first()
    )
    with bind_outbox_log_context(event, event_id=event_uuid):
        logger.info(
            "celery_outbox_task_received",
            extra=job_log_extra(
                task_id=task_id,
                task_name="jobs.dispatch_outbox_event",
                queue=queue,
                state=TaskRunState.RECEIVED,
            ),
        )
        try:
            run, _ = start_task_run(
                task_id=task_id,
                task_name="jobs.dispatch_outbox_event",
                event_id=event_uuid,
                queue=queue,
            )
        except Exception as exc:
            logger.error(
                "celery_outbox_task_start_failed",
                extra=job_log_extra(
                    task_id=task_id,
                    task_name="jobs.dispatch_outbox_event",
                    queue=queue,
                    state=TaskRunState.FAILED,
                    **job_error_fields(exc, default_code="task_start_failed"),
                ),
            )
            raise
        if run.state == TaskRunState.SUCCEEDED:
            logger.info(
                "celery_outbox_task_already_succeeded",
                extra=job_log_extra(
                    task_id=task_id,
                    task_name="jobs.dispatch_outbox_event",
                    queue=queue,
                    state=run.state,
                    delivery_count=run.delivery_count,
                    outcome="duplicate_ignored",
                ),
            )
            return {"state": "already_succeeded", "event_id": event_id}
        try:
            result = process_outbox_event(event_uuid)
            completed = finish_task_run(run, result)
            if result.state in {OutboxStatus.PENDING, OutboxStatus.RETRYING}:
                retry_at = result.retry_at
                countdown = 15
                if isinstance(retry_at, datetime):
                    countdown = max(1, int((retry_at - timezone.now()).total_seconds()))
                logger.warning(
                    "celery_outbox_task_retrying",
                    extra=job_log_extra(
                        task_id=task_id,
                        task_name="jobs.dispatch_outbox_event",
                        queue=queue,
                        state=completed.state,
                        delivery_count=completed.delivery_count,
                        retry_in_seconds=countdown,
                        error_code=completed.last_error_code or "handler_retry",
                    ),
                )
                raise task.retry(countdown=countdown)

            log_method = (
                logger.warning if completed.state == TaskRunState.DEAD_LETTER else logger.info
            )
            log_method(
                "celery_outbox_task_finished",
                extra=job_log_extra(
                    task_id=task_id,
                    task_name="jobs.dispatch_outbox_event",
                    queue=queue,
                    state=completed.state,
                    delivery_count=completed.delivery_count,
                    outcome="completed",
                    error_code=completed.last_error_code or None,
                ),
            )
            return {
                "state": completed.state,
                "event_id": event_id,
                "delivery_count": completed.delivery_count,
            }
        except MaxRetriesExceededError as exc:
            logger.error(
                "celery_outbox_task_failed",
                extra=job_log_extra(
                    task_id=task_id,
                    task_name="jobs.dispatch_outbox_event",
                    queue=queue,
                    state=TaskRunState.FAILED,
                    **job_error_fields(exc, default_code="max_retries_exceeded"),
                ),
            )
            fail_task_run(run, exc)
            raise
        except Retry:
            raise
        except Exception as exc:
            logger.error(
                "celery_outbox_task_failed",
                extra=job_log_extra(
                    task_id=task_id,
                    task_name="jobs.dispatch_outbox_event",
                    queue=queue,
                    state=TaskRunState.FAILED,
                    **job_error_fields(exc, default_code="task_failed"),
                ),
            )
            fail_task_run(run, exc)
            raise


@shared_task(name="jobs.sweep_outbox")  # type: ignore[misc]
def sweep_outbox(limit: int = 500) -> dict[str, int]:
    scheduled = schedule_due_events(limit=limit)
    if scheduled:
        logger.info(
            "celery_outbox_sweep_scheduled",
            extra=job_log_extra(scheduled=scheduled),
        )
    return {"scheduled": scheduled}


@shared_task(name="jobs.recover_stale_outbox")  # type: ignore[misc]
def recover_stale_outbox(lock_timeout_seconds: int = 900) -> dict[str, int]:
    recovered = recover_stale_events(lock_timeout_seconds=lock_timeout_seconds)
    scheduled = schedule_due_events(limit=max(recovered, 1))
    if recovered or scheduled:
        logger.warning(
            "celery_outbox_recovery_completed",
            extra=job_log_extra(recovered=recovered, scheduled=scheduled),
        )
    return {"recovered": recovered, "scheduled": scheduled}
