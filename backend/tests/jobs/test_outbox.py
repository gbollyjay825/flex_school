# ruff: noqa: S101
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.db import transaction
from django.test import override_settings
from django.utils import timezone

from apps.core.logging import JsonFormatter
from apps.jobs.errors import JobError, OutboxPayloadConflictError
from apps.jobs.models import (
    DeadLetterRecord,
    OutboxEvent,
    OutboxStatus,
    ProviderWebhookReceipt,
    TaskRunState,
)
from apps.jobs.providers.http import HttpRequest, HttpResponse, JsonHttpClient
from apps.jobs.registry import HandlerRegistry
from apps.jobs.services import (
    ProcessingResult,
    enqueue_outbox,
    finish_task_run,
    ingest_verified_webhook,
    mark_webhook_failed,
    mark_webhook_processed,
    process_outbox_event,
    recover_stale_events,
    requeue_dead_letter,
    retry_delay_seconds,
    schedule_due_events,
    start_task_run,
)
from apps.jobs.tasks import dispatch_outbox_event

pytestmark = pytest.mark.django_db(transaction=True)


def _enqueue(
    *,
    key: str = "invoice:1",
    max_attempts: int = 3,
    scheduler: Callable[[object, str], None] | None = None,
    headers: Mapping[str, str] | None = None,
    payload: Mapping[str, Any] | None = None,
) -> OutboxEvent:
    active_scheduler = scheduler or (lambda event_id, queue: None)
    with transaction.atomic():
        return enqueue_outbox(
            topic="billing.invoice.issued",
            deduplication_key=key,
            payload=payload or {"invoice_id": "11111111-1111-1111-1111-111111111111"},
            queue="billing",
            headers=headers,
            max_attempts=max_attempts,
            scheduler=active_scheduler,
        )


def test_enqueue_requires_source_transaction() -> None:
    with pytest.raises(RuntimeError, match="transaction.atomic"):
        enqueue_outbox(
            topic="billing.invoice.issued",
            deduplication_key="invoice:1",
            payload={"invoice_id": "1"},
        )


def test_enqueue_schedules_only_after_commit_and_deduplicates() -> None:
    scheduled: list[tuple[object, str]] = []

    def scheduler(event_id: object, queue: str) -> None:
        scheduled.append((event_id, queue))

    with transaction.atomic():
        first = enqueue_outbox(
            topic="billing.invoice.issued",
            deduplication_key="invoice:1",
            payload={"invoice_id": "1"},
            queue="billing",
            scheduler=scheduler,
        )
        second = enqueue_outbox(
            topic="billing.invoice.issued",
            deduplication_key="invoice:1",
            payload={"invoice_id": "1"},
            queue="billing",
            scheduler=scheduler,
        )
        assert scheduled == []
        assert first.id == second.id
    assert scheduled == [(first.id, "billing"), (first.id, "billing")]
    assert OutboxEvent.objects.count() == 1


def test_enqueue_captures_the_originating_request_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "apps.jobs.services.get_request_id",
        lambda: "origin-request-123",
    )

    event = _enqueue(key="invoice:origin-request")

    assert event.headers["request_id"] == "origin-request-123"


def test_deduplication_key_rejects_different_payload() -> None:
    _enqueue()
    with transaction.atomic(), pytest.raises(OutboxPayloadConflictError):
        enqueue_outbox(
            topic="billing.invoice.issued",
            deduplication_key="invoice:1",
            payload={"invoice_id": "2"},
            queue="billing",
        )


def test_duplicate_delivery_executes_handler_once() -> None:
    event = _enqueue()
    calls: list[str] = []
    registry = HandlerRegistry()

    def handler(payload: object, headers: object) -> dict[str, str]:
        del payload, headers
        calls.append("called")
        return {"provider_reference": "provider-1"}

    registry.register(event.topic, handler)
    first = process_outbox_event(event.id, registry=registry)
    second = process_outbox_event(event.id, registry=registry)
    event.refresh_from_db()
    assert first.state == OutboxStatus.DISPATCHED
    assert second.state == OutboxStatus.DISPATCHED
    assert event.status == OutboxStatus.DISPATCHED
    assert event.attempt_count == 1
    assert calls == ["called"]
    assert first.result_metadata == {"provider_reference": "provider-1"}


def test_retry_exhaustion_creates_one_dead_letter() -> None:
    event = _enqueue(max_attempts=2)
    registry = HandlerRegistry()

    def failing_handler(payload: object, headers: object) -> None:
        del payload, headers
        raise JobError(code="provider_busy", message="Provider is busy.", retryable=True)

    registry.register(event.topic, failing_handler)
    first = process_outbox_event(event.id, registry=registry)
    assert first.state == OutboxStatus.RETRYING
    OutboxEvent.objects.filter(id=event.id).update(available_at=timezone.now())
    second = process_outbox_event(event.id, registry=registry)
    third = process_outbox_event(event.id, registry=registry)
    event.refresh_from_db()
    assert second.state == OutboxStatus.DEAD_LETTER
    assert third.state == OutboxStatus.DEAD_LETTER
    assert event.attempt_count == 2
    record = DeadLetterRecord.objects.get(outbox_event_id=event.id)
    assert record.reason_code == "provider_busy"
    assert DeadLetterRecord.objects.count() == 1


def test_non_retryable_failure_dead_letters_immediately() -> None:
    event = _enqueue(max_attempts=8)
    registry = HandlerRegistry()

    def failing_handler(payload: object, headers: object) -> None:
        del payload, headers
        raise JobError(code="invalid_payload", message="Payload is invalid.", retryable=False)

    registry.register(event.topic, failing_handler)
    result = process_outbox_event(event.id, registry=registry)
    event.refresh_from_db()
    assert result.state == OutboxStatus.DEAD_LETTER
    assert event.attempt_count == 1


@override_settings(RELEASE_SHA="c" * 40, RUNTIME_ROLE="worker")
def test_outbox_and_provider_logs_keep_correlation_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    request_id = "origin-request-provider-123"
    secret = "provider-secret-token"
    event = _enqueue(
        key="invoice:provider-logging",
        headers={"request_id": request_id},
        payload={
            "invoice_id": "11111111-1111-1111-1111-111111111111",
            "access_token": secret,
        },
    )
    registry = HandlerRegistry()

    def transport(request: HttpRequest) -> HttpResponse:
        assert request.headers["Authorization"] == f"Bearer {secret}"
        return HttpResponse(
            status_code=200,
            headers={"content-type": "application/json"},
            body=b'{"accepted":true}',
        )

    def failing_handler(
        payload: Mapping[str, Any],
        headers: Mapping[str, str],
    ) -> None:
        assert payload["access_token"] == secret
        assert headers["request_id"] == request_id
        client = JsonHttpClient("resend", transport=transport)
        client.request_json(
            "POST",
            "https://api.resend.com/emails?opaque=provider-secret-token",
            headers={"Authorization": f"Bearer {secret}"},
            payload={"token": secret},
        )
        raise JobError(
            code="provider_rejected",
            message=f"The provider rejected {secret}.",
            retryable=False,
        )

    registry.register(event.topic, failing_handler)
    caplog.set_level(logging.INFO)

    result = process_outbox_event(event.id, registry=registry)

    assert result.state == OutboxStatus.DEAD_LETTER
    provider_record = next(
        record for record in caplog.records if record.getMessage() == "provider_request_succeeded"
    )
    failure_record = next(
        record for record in caplog.records if record.getMessage() == "outbox_handler_failed"
    )
    for record in (provider_record, failure_record):
        assert record.request_id == request_id
        assert record.outbox_event_id == str(event.id)
        assert record.service == "flexschools-worker"
        assert record.release_sha == "c" * 40
    assert provider_record.provider == "resend"
    assert failure_record.error_code == "provider_rejected"

    formatted = "\n".join(JsonFormatter().format(record) for record in caplog.records)
    assert secret not in formatted
    assert "api.resend.com" not in formatted


@override_settings(RELEASE_SHA="d" * 40, RUNTIME_ROLE="worker")
def test_celery_dispatch_logs_the_outbox_request_id(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = "origin-request-celery-456"
    event = _enqueue(
        key="invoice:celery-logging",
        headers={"request_id": request_id},
    )
    monkeypatch.setattr(
        "apps.jobs.tasks.process_outbox_event",
        lambda event_id: ProcessingResult(OutboxStatus.DISPATCHED, event_id),
    )
    caplog.set_level(logging.INFO)

    eager_result = dispatch_outbox_event.apply(
        args=[str(event.id)],
        throw=True,
    )

    assert eager_result.get()["state"] == TaskRunState.SUCCEEDED
    task_record = next(
        record for record in caplog.records if record.getMessage() == "celery_outbox_task_finished"
    )
    assert task_record.request_id == request_id
    assert task_record.outbox_event_id == str(event.id)
    assert task_record.service == "flexschools-worker"
    assert task_record.release_sha == "d" * 40


def test_handler_cannot_persist_pii_as_operational_result_metadata() -> None:
    event = _enqueue()
    registry = HandlerRegistry()
    registry.register(
        event.topic,
        lambda payload, headers: {"email": "parent@example.invalid"},
    )
    result = process_outbox_event(event.id, registry=registry)
    event.refresh_from_db()
    assert result.state == OutboxStatus.DEAD_LETTER
    assert event.last_error_code == "unsafe_result_metadata"


def test_handler_can_persist_bounded_report_result_metadata() -> None:
    event = _enqueue(key="report-export:bounded-metadata")
    registry = HandlerRegistry()
    expected = {
        "checksum_sha256": "a" * 64,
        "row_count": 125,
        "size_bytes": 4096,
    }
    registry.register(
        event.topic,
        lambda payload, headers: expected,
    )

    result = process_outbox_event(event.id, registry=registry)
    event.refresh_from_db()

    assert result.state == OutboxStatus.DISPATCHED
    assert result.result_metadata == expected
    assert event.status == OutboxStatus.DISPATCHED


@pytest.mark.parametrize(
    "metadata",
    [
        {"row_count": {"student_id": "sensitive"}},
        {"size_bytes": ["not", "a", "scalar"]},
        {"row_count": 1, "student_name": "Sensitive Student"},
    ],
)
def test_report_result_metadata_still_rejects_structured_or_unapproved_values(
    metadata: dict[str, Any],
) -> None:
    event = _enqueue(key=f"report-export:unsafe-metadata:{uuid4()}")
    registry = HandlerRegistry()
    registry.register(
        event.topic,
        lambda payload, headers: metadata,
    )

    result = process_outbox_event(event.id, registry=registry)
    event.refresh_from_db()

    assert result.state == OutboxStatus.DEAD_LETTER
    assert event.last_error_code == "unsafe_result_metadata"


def test_stale_worker_lease_is_recovered_without_resetting_attempts() -> None:
    event = _enqueue()
    run, _ = start_task_run(
        task_id="lost-worker-task",
        task_name="jobs.dispatch_outbox_event",
        event_id=event.id,
        queue="billing",
    )
    OutboxEvent.objects.filter(id=event.id).update(
        status=OutboxStatus.DISPATCHING,
        attempt_count=1,
        lock_token=uuid4(),
        locked_at=timezone.now() - timedelta(minutes=20),
    )
    assert recover_stale_events(lock_timeout_seconds=300) == 1
    event.refresh_from_db()
    assert event.status == OutboxStatus.RETRYING
    assert event.attempt_count == 1
    assert event.lock_token is None
    assert event.last_error_code == "worker_lost"
    assert event.first_failed_at is not None
    run.refresh_from_db()
    assert run.state == TaskRunState.FAILED
    assert run.last_error_code == "worker_lost"


def test_dead_letter_can_be_requeued_once_with_audit_metadata() -> None:
    event = _enqueue(max_attempts=1)
    result = process_outbox_event(event.id, registry=HandlerRegistry())
    assert result.state == OutboxStatus.DEAD_LETTER
    record = DeadLetterRecord.objects.get(outbox_event_id=event.id)
    scheduled: list[tuple[object, str]] = []

    def scheduler(event_id: object, queue: str) -> None:
        scheduled.append((event_id, queue))

    requeued = requeue_dead_letter(
        record_id=record.id,
        actor_reference="operator@example.com",
        reason="Provider credentials were repaired.",
        scheduler=scheduler,
    )
    record.refresh_from_db()
    assert requeued.status == OutboxStatus.PENDING
    assert requeued.attempt_count == 0
    assert record.requeued_by == "operator@example.com"
    assert scheduled == [(event.id, "billing")]
    with pytest.raises(ValueError, match="already been requeued"):
        requeue_dead_letter(
            record_id=record.id,
            actor_reference="operator@example.com",
            reason="Trying a duplicate requeue.",
            scheduler=scheduler,
        )


def test_verified_webhook_is_durable_and_idempotent() -> None:
    scheduled: list[tuple[object, str]] = []
    school_id = uuid4()

    def scheduler(event_id: object, queue: str) -> None:
        scheduled.append((event_id, queue))

    first_receipt, first_event, created = ingest_verified_webhook(
        provider="paystack",
        event_id="evt-1",
        event_type="charge.success",
        payload={"event": "charge.success", "data": {"reference": "ref-1"}},
        school_id=school_id,
        scheduler=scheduler,
    )
    second_receipt, second_event, second_created = ingest_verified_webhook(
        provider="paystack",
        event_id="evt-1",
        event_type="charge.success",
        payload={"event": "charge.success", "data": {"reference": "ref-1"}},
        school_id=school_id,
        scheduler=scheduler,
    )
    assert created is True
    assert second_created is False
    assert first_receipt.id == second_receipt.id
    assert first_event.id == second_event.id
    assert first_receipt.school_id == school_id
    assert first_event.school_id == school_id
    assert ProviderWebhookReceipt.objects.count() == 1
    assert OutboxEvent.objects.count() == 1
    failed = mark_webhook_failed(
        first_receipt.id,
        JobError(code="temporary_error", message="Temporary failure.", retryable=True),
    )
    assert failed.status == "failed"
    processed = mark_webhook_processed(first_receipt.id)
    assert processed.status == "processed"
    assert processed.processed_at is not None
    assert mark_webhook_processed(first_receipt.id).processed_at == processed.processed_at
    with pytest.raises(OutboxPayloadConflictError):
        ingest_verified_webhook(
            provider="paystack",
            event_id="evt-1",
            event_type="charge.success",
            payload={"event": "charge.success", "data": {"reference": "changed"}},
            school_id=school_id,
            scheduler=scheduler,
        )


def test_task_run_same_delivery_id_cannot_regress_after_success() -> None:
    event = _enqueue()
    registry = HandlerRegistry()
    registry.register(event.topic, lambda payload, headers: {"outcome": "completed"})
    run, created = start_task_run(
        task_id="celery-1",
        task_name="jobs.dispatch_outbox_event",
        event_id=event.id,
        queue="billing",
    )
    assert created is True
    result = process_outbox_event(event.id, registry=registry)
    completed = finish_task_run(run, result)
    assert completed.state == TaskRunState.SUCCEEDED
    same_run, created_again = start_task_run(
        task_id="celery-1",
        task_name="jobs.dispatch_outbox_event",
        event_id=event.id,
        queue="billing",
    )
    assert created_again is False
    assert same_run.delivery_count == 1


def test_sweeper_is_safe_when_the_same_event_is_scheduled_repeatedly() -> None:
    event = _enqueue()
    scheduled: list[object] = []

    def scheduler(event_id: object, queue: str) -> None:
        assert queue == "billing"
        scheduled.append(event_id)

    assert schedule_due_events(scheduler=scheduler) == 1
    assert schedule_due_events(scheduler=scheduler) == 1
    assert scheduled == [event.id, event.id]


@override_settings(RELEASE_SHA="e" * 40, RUNTIME_ROLE="worker")
def test_schedule_failure_log_keeps_the_outbox_request_id_without_error_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    request_id = "origin-request-schedule-789"
    secret = "scheduler-secret-token"
    event = _enqueue(
        key="invoice:schedule-logging",
        headers={"request_id": request_id},
    )

    def failing_scheduler(event_id: object, queue: str) -> None:
        assert event_id == event.id
        assert queue == "billing"
        raise RuntimeError(f"failed with {secret}")

    caplog.set_level(logging.INFO)

    assert schedule_due_events(scheduler=failing_scheduler) == 0
    schedule_record = next(
        record for record in caplog.records if record.getMessage() == "outbox_schedule_failed"
    )
    assert schedule_record.request_id == request_id
    assert schedule_record.outbox_event_id == str(event.id)
    assert schedule_record.error_type == "RuntimeError"
    assert secret not in JsonFormatter().format(schedule_record)


def test_retry_backoff_is_bounded() -> None:
    assert retry_delay_seconds(1) == 15
    assert retry_delay_seconds(2) == 30
    assert retry_delay_seconds(100) == 3600
