# ruff: noqa: S101

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.core.management.commands.seed_admin_operations_e2e import (
    DEAD_LETTER_ID,
    OUTBOX_EVENT_ID,
    TASK_RUN_ID,
)
from apps.jobs.models import DeadLetterRecord, OutboxEvent, OutboxStatus, TaskRun

pytestmark = pytest.mark.django_db


def test_operations_seed_is_idempotent_and_contains_no_provider_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLEXSCHOOLS_E2E_ALLOW_POSTGRES", "1")

    call_command("seed_admin_operations_e2e")
    call_command("seed_admin_operations_e2e")

    event = OutboxEvent.objects.get(id=OUTBOX_EVENT_ID)
    assert event.status == OutboxStatus.DEAD_LETTER
    assert event.payload == {"operation_id": "admin-operations-e2e"}
    assert "provider_reference" not in event.payload
    assert TaskRun.objects.filter(id=TASK_RUN_ID).count() == 1
    assert DeadLetterRecord.objects.filter(id=DEAD_LETTER_ID).count() == 1


def test_operations_seed_refuses_non_test_environments() -> None:
    with override_settings(ENVIRONMENT="production"):
        with pytest.raises(CommandError, match="restricted"):
            call_command("seed_admin_operations_e2e")


def test_operations_seed_refuses_disabled_authentication_bypass() -> None:
    with override_settings(AUTH_TEST_BYPASS_ENABLED=False):
        with pytest.raises(CommandError, match="authentication bypass"):
            call_command("seed_admin_operations_e2e")
