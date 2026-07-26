# ruff: noqa: S101

from __future__ import annotations

from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from apps.identity.models import User
from apps.jobs.models import TaskRun
from apps.jobs.providers.base import ProviderReadiness
from apps.rbac.models import RoleCode
from tests.conftest import assign_role, authenticate, create_user

pytestmark = pytest.mark.django_db


def test_provider_readiness_api_reports_configuration_without_claiming_reachability(
    api_client: APIClient,
    platform_admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []

    def readiness(*, probe: bool = False) -> tuple[ProviderReadiness, ...]:
        calls.append(probe)
        return (
            ProviderReadiness(
                provider="paystack",
                configured=True,
                ready=True,
                mode="live",
                reason="configured",
            ),
        )

    monkeypatch.setattr("apps.jobs.views.provider_readiness", readiness)
    authenticate(api_client, platform_admin)

    response = api_client.get("/api/v1/admin/providers/readiness")

    assert response.status_code == 200
    assert calls == [False]
    assert response.json() == {
        "configuration_ready": True,
        "probe_performed": False,
        "probe_checked_at": None,
        "providers": [
            {
                "provider": "paystack",
                "configured": True,
                "configuration_ready": True,
                "reachable": None,
                "mode": "live",
                "reason": "configured",
            }
        ],
    }
    assert "ready" not in response.json()


def test_task_run_diagnostics_are_cursor_paginated_without_payload_or_phantom_fields(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    run = TaskRun.objects.create(
        task_id="diagnostic-task",
        task_name="jobs.dispatch_outbox_event",
        queue="operations",
    )
    authenticate(api_client, platform_admin)

    response = api_client.get("/api/v1/admin/jobs/task-runs")

    assert response.status_code == 200
    assert set(response.json()) == {"items", "next_cursor", "has_more"}
    item = response.json()["items"][0]
    assert item["id"] == str(run.id)
    assert "school_id" not in item
    assert "payload" not in item
    metrics = api_client.get("/api/v1/admin/jobs/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["task_states"]["received"] == 1


def test_task_run_diagnostics_honor_bounded_cursor_pages(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    for index in range(3):
        TaskRun.objects.create(
            task_id=f"paginated-diagnostic-{index}",
            task_name="jobs.dispatch_outbox_event",
            queue="operations",
        )
    authenticate(api_client, platform_admin)

    first = api_client.get("/api/v1/admin/jobs/task-runs?page_size=1")

    assert first.status_code == 200
    assert len(first.json()["items"]) == 1
    assert first.json()["has_more"] is True
    cursor = first.json()["next_cursor"]
    assert cursor

    second = api_client.get(
        "/api/v1/admin/jobs/task-runs",
        {"page_size": 1, "cursor": cursor},
    )

    assert second.status_code == 200
    assert len(second.json()["items"]) == 1
    assert second.json()["items"][0]["id"] != first.json()["items"][0]["id"]


def test_support_admin_can_read_jobs_but_cannot_requeue(
    api_client: APIClient,
) -> None:
    support = create_user(
        email="support-jobs@example.invalid",
        subject="auth0|support-jobs",
    )
    assign_role(user=support, role_code=RoleCode.SUPPORT_ADMIN)
    authenticate(api_client, support)

    assert api_client.get("/api/v1/admin/jobs/metrics").status_code == 200
    denied = api_client.post(
        f"/api/v1/admin/jobs/dead-letters/{uuid4()}/requeue",
        {"reason": "Provider recovered"},
        format="json",
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "permission_denied"
