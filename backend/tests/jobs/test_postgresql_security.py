# ruff: noqa: S101
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from uuid import uuid4

import pytest
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.utils import timezone

from apps.core.tenant import set_platform_context
from apps.jobs.models import DeadLetterRecord, OutboxEvent, ProviderWebhookReceipt
from apps.jobs.registry import HandlerRegistry
from apps.jobs.services import process_outbox_event

pytestmark = pytest.mark.django_db(transaction=True)


def _require_postgresql() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only jobs security test")


def test_jobs_tables_force_rls_and_install_fact_integrity_triggers() -> None:
    _require_postgresql()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname IN (
                'jobs_outbox_events',
                'jobs_provider_webhooks',
                'jobs_dead_letters',
                'jobs_task_runs'
            )
            ORDER BY relname
            """
        )
        rows = cursor.fetchall()
        cursor.execute(
            """
            SELECT tgname
            FROM pg_trigger
            WHERE NOT tgisinternal
              AND tgname IN (
                'trg_jobs_webhook_lifecycle',
                'trg_jobs_dead_requeue',
                'trg_jobs_outbox_immutable',
                'trg_jobs_task_run_immutable'
              )
            ORDER BY tgname
            """
        )
        triggers = [row[0] for row in cursor.fetchall()]
    assert rows == [
        ("jobs_dead_letters", True, True),
        ("jobs_outbox_events", True, True),
        ("jobs_provider_webhooks", True, True),
        ("jobs_task_runs", True, True),
    ]
    assert triggers == [
        "trg_jobs_dead_requeue",
        "trg_jobs_outbox_immutable",
        "trg_jobs_task_run_immutable",
        "trg_jobs_webhook_lifecycle",
    ]


def test_postgresql_rejects_source_fact_mutation_and_deletion() -> None:
    _require_postgresql()
    set_platform_context()
    school_id = uuid4()
    now = timezone.now()
    event = OutboxEvent.objects.create(
        topic="security.test",
        queue="security",
        deduplication_key=str(uuid4()),
        school_id=school_id,
        payload={"fact": "original"},
        payload_digest="a" * 64,
        available_at=now,
    )
    receipt = ProviderWebhookReceipt.objects.create(
        provider="paystack",
        school_id=school_id,
        event_id=str(uuid4()),
        event_type="charge.success",
        payload={"fact": "original"},
        payload_digest="b" * 64,
        verified_at=now,
    )
    dead = DeadLetterRecord.objects.create(
        outbox_event_id=event.id,
        school_id=school_id,
        occurrence=1,
        topic=event.topic,
        queue=event.queue,
        payload_digest=event.payload_digest,
        attempts=1,
        reason_code="security_test",
        reason_message="Security test failure.",
        first_failed_at=now,
        last_failed_at=now,
    )

    with pytest.raises(DatabaseError, match="source facts are immutable"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE jobs_outbox_events SET payload = %s WHERE id = %s",
                ['{"fact":"tampered"}', event.id],
            )
    with pytest.raises(DatabaseError, match="source facts are immutable"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE jobs_provider_webhooks SET event_type = %s WHERE id = %s",
                ["tampered", receipt.id],
            )
    with pytest.raises(DatabaseError, match="cannot be deleted"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM jobs_dead_letters WHERE id = %s", [dead.id])


def test_concurrent_duplicate_delivery_invokes_handler_once() -> None:
    _require_postgresql()
    event = OutboxEvent.objects.create(
        topic="security.concurrent",
        queue="security",
        deduplication_key=str(uuid4()),
        payload={"operation_id": str(uuid4())},
        payload_digest="c" * 64,
        available_at=timezone.now(),
    )
    registry = HandlerRegistry()
    handler_entered = Event()
    release_handler = Event()
    calls: list[str] = []
    calls_lock = Lock()

    def handler(payload: object, headers: object) -> dict[str, str]:
        del payload, headers
        with calls_lock:
            calls.append("called")
        handler_entered.set()
        assert release_handler.wait(timeout=5)
        return {"provider_reference": "provider-1"}

    registry.register(event.topic, handler)

    def process() -> str:
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('flexschools.platform_access', 'on', false)")
            return process_outbox_event(event.id, registry=registry).state
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(process)
        assert handler_entered.wait(timeout=5)
        duplicate = executor.submit(process)
        duplicate_state = duplicate.result(timeout=5)
        release_handler.set()
        first_state = first.result(timeout=5)
    assert first_state == "dispatched"
    assert duplicate_state == "dispatching"
    assert calls == ["called"]
