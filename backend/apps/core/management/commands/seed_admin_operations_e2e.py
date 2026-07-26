from __future__ import annotations

import hashlib
import json
import os
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.core.tenant import set_platform_context
from apps.jobs.models import (
    DeadLetterRecord,
    OutboxEvent,
    OutboxStatus,
    TaskRun,
    TaskRunState,
)

OUTBOX_EVENT_ID = UUID("40000000-0000-4000-8000-000000000001")
DEAD_LETTER_ID = UUID("40000000-0000-4000-8000-000000000002")
TASK_RUN_ID = UUID("40000000-0000-4000-8000-000000000003")


class Command(BaseCommand):
    help = "Seed a deterministic failed job for the real admin/Django Playwright stack."

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        del args, options
        if settings.ENVIRONMENT != "test":
            raise CommandError(
                "seed_admin_operations_e2e is restricted to FLEXSCHOOLS_ENVIRONMENT=test."
            )
        if not settings.AUTH_TEST_BYPASS_ENABLED:
            raise CommandError("seed_admin_operations_e2e requires the test authentication bypass.")
        if connection.vendor == "postgresql":
            database_name = str(connection.settings_dict.get("NAME", "")).lower()
            allowed = os.getenv("FLEXSCHOOLS_E2E_ALLOW_POSTGRES") == "1"
            if not allowed or not any(marker in database_name for marker in ("e2e", "test")):
                raise CommandError(
                    "PostgreSQL seeding requires FLEXSCHOOLS_E2E_ALLOW_POSTGRES=1 "
                    "and an E2E/test-named database."
                )
        elif connection.vendor != "sqlite":
            raise CommandError(
                "seed_admin_operations_e2e supports only ephemeral SQLite or PostgreSQL."
            )

        set_platform_context()
        now = timezone.now()
        first_failed_at = now - timedelta(minutes=12)
        payload = {"operation_id": "admin-operations-e2e"}
        payload_digest = hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        event, _ = OutboxEvent.objects.get_or_create(
            id=OUTBOX_EVENT_ID,
            defaults={
                "topic": "e2e.operations.failure",
                "queue": "operations",
                "deduplication_key": "admin-operations-e2e",
                "payload": payload,
                "payload_digest": payload_digest,
                "headers": {},
                "status": OutboxStatus.DEAD_LETTER,
                "available_at": first_failed_at,
                "attempt_count": 3,
                "max_attempts": 3,
                "dead_lettered_at": now,
                "first_failed_at": first_failed_at,
                "last_error_code": "e2e_provider_unavailable",
                "last_error_message": "Credential-free E2E recovery fixture.",
            },
        )
        TaskRun.objects.get_or_create(
            id=TASK_RUN_ID,
            defaults={
                "task_id": "admin-operations-e2e-task",
                "task_name": "jobs.dispatch_outbox_event",
                "outbox_event_id": event.id,
                "queue": "operations",
                "state": TaskRunState.DEAD_LETTER,
                "delivery_count": 3,
                "started_at": first_failed_at,
                "finished_at": now,
                "last_error_code": "e2e_provider_unavailable",
                "last_error_message": "Credential-free E2E recovery fixture.",
                "result_metadata": {},
            },
        )
        DeadLetterRecord.objects.get_or_create(
            id=DEAD_LETTER_ID,
            defaults={
                "outbox_event_id": event.id,
                "school_id": None,
                "occurrence": 1,
                "topic": event.topic,
                "queue": event.queue,
                "payload_digest": event.payload_digest,
                "attempts": event.attempt_count,
                "reason_code": event.last_error_code,
                "reason_message": event.last_error_message,
                "first_failed_at": first_failed_at,
                "last_failed_at": now,
                "requeued_at": None,
                "requeued_by": "",
                "requeue_reason": "",
            },
        )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded admin operations dead-letter {DEAD_LETTER_ID}.")
        )
