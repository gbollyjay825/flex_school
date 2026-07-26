# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import close_old_connections, connection

from apps.academics.models import Guardian
from apps.communications.models import AudienceKind, MessageDeliveryAttempt, MessageTemplate
from apps.communications.services import create_message_job, dispatch_message_job
from apps.identity.models import School, User

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        connection.vendor != "postgresql",
        reason="PostgreSQL FORCE RLS and trigger verification.",
    ),
]


def test_communications_tables_force_rls_and_runtime_cannot_delete() -> None:
    tables = (
        "communications_templates",
        "communications_message_jobs",
        "communications_recipients",
        "communications_delivery_attempts",
        "communications_delivery_events",
        "communications_suppressions",
    )
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname = ANY(%s)
            ORDER BY relname
            """,
            [list(tables)],
        )
        rows = cursor.fetchall()
        assert len(rows) == len(tables)
        assert all(row[1] and row[2] for row in rows)
        cursor.execute(
            """
            SELECT tablename, policyname
            FROM pg_policies
            WHERE tablename = ANY(%s)
            """,
            [list(tables)],
        )
        policies = cursor.fetchall()
        assert {row[0] for row in policies} == set(tables)


def test_append_only_and_composite_tenant_guards_are_installed() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT tgname
            FROM pg_trigger
            WHERE NOT tgisinternal
              AND tgname LIKE 'trg_comm_%'
            """
        )
        triggers = {row[0] for row in cursor.fetchall()}
        assert {
            "trg_comm_template_guard",
            "trg_comm_job_guard",
            "trg_comm_attempt_guard",
            "trg_comm_recipient_append_only",
            "trg_comm_delivery_event_append_only",
            "trg_comm_suppression_append_only",
        } <= triggers
        cursor.execute(
            """
            SELECT conname
            FROM pg_constraint
            WHERE conname LIKE 'fk_comm_%_school'
            """
        )
        constraints = {row[0] for row in cursor.fetchall()}
        assert {
            "fk_comm_template_previous_school",
            "fk_comm_job_template_school",
            "fk_comm_recipient_job_school",
            "fk_comm_attempt_recipient_school",
            "fk_comm_event_attempt_school",
        } <= constraints


def test_concurrent_message_dispatch_creates_one_attempt(
    monkeypatch: pytest.MonkeyPatch,
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian_factory()
    template = template_factory()
    job = create_message_job(
        school_id=communication_school.id,
        template_id=template.id,
        name="Concurrent dispatch",
        audience_kind=AudienceKind.ALL_GUARDIANS,
        target_id=None,
        actor=communication_admin,
        request_id="concurrent-dispatch",
        ip_address=None,
    )
    job.status = "queued"
    job.save(update_fields=["status", "updated_at"])
    monkeypatch.setattr(
        "apps.jobs.services._default_scheduler",
        lambda event_id, queue: None,
    )

    def dispatch() -> str:
        close_old_connections()
        try:
            return dispatch_message_job(
                school_id=communication_school.id,
                job_id=job.id,
            ).status
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(lambda _: dispatch(), range(2)))
    assert len(statuses) == 2
    assert MessageDeliveryAttempt.objects.filter(recipient__message_job=job).count() == 1
