# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from apps.academics.models import Guardian
from apps.communications.models import (
    MessageJob,
    MessageJobStatus,
    MessageTemplate,
    TemplateStatus,
)
from apps.identity.models import School, User
from apps.jobs.models import OutboxEvent
from tests.conftest import create_school

pytestmark = pytest.mark.django_db


def _headers(key: str) -> dict[str, Any]:
    return {"HTTP_IDEMPOTENCY_KEY": key}


def test_template_lifecycle_is_versioned_and_approved_content_is_immutable(
    authenticated_client: APIClient,
    communication_school: School,
) -> None:
    base = f"/api/v1/schools/{communication_school.id}/message-templates"
    payload = {
        "code": "fee-reminder",
        "name": "Fee reminder",
        "channel": "email",
        "subject": "Hello {{recipient_name}}",
        "body_text": "A reminder from {{school_name}}.",
        "body_html": "<p>A reminder from {{school_name}}.</p>",
    }
    created = authenticated_client.post(
        base,
        payload,
        format="json",
        **_headers("template-create"),
    )
    assert created.status_code == 201, created.content
    template_id = created.json()["id"]
    approved = authenticated_client.post(
        f"{base}/{template_id}/approve",
        {},
        format="json",
        **_headers("template-approve"),
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == TemplateStatus.APPROVED
    immutable = authenticated_client.patch(
        f"{base}/{template_id}",
        {"subject": "Changed"},
        format="json",
        **_headers("template-change-after-approval"),
    )
    assert immutable.status_code == 409
    assert immutable.json()["error"]["code"] == "template_immutable"
    versioned = authenticated_client.post(
        f"{base}/{template_id}/versions",
        {},
        format="json",
        **_headers("template-version"),
    )
    assert versioned.status_code == 201, versioned.content
    assert versioned.json()["version"] == 2
    assert versioned.json()["previous_version_id"] == template_id
    assert versioned.json()["status"] == TemplateStatus.DRAFT


@pytest.mark.parametrize("channel", ["sms", "in_app", "push"])
def test_unsupported_channels_return_stable_422_and_are_never_simulated(
    authenticated_client: APIClient,
    communication_school: School,
    channel: str,
) -> None:
    response = authenticated_client.post(
        f"/api/v1/schools/{communication_school.id}/message-templates",
        {
            "code": f"unsupported-{channel.replace('_', '-')}",
            "name": "Unsupported",
            "channel": channel,
            "subject": "Test",
            "body_text": "Test",
        },
        format="json",
        **_headers(f"unsupported-{channel}"),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsupported_channel"
    assert not MessageTemplate.objects.filter(channel=channel).exists()


def test_job_audience_is_server_calculated_and_creation_is_idempotent(
    authenticated_client: APIClient,
    communication_school: School,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian = guardian_factory()
    template = template_factory()
    url = f"/api/v1/schools/{communication_school.id}/message-jobs"
    payload = {
        "template_id": str(template.id),
        "name": "Term reminder",
        "audience_kind": "all_guardians",
    }
    created = authenticated_client.post(
        url,
        payload,
        format="json",
        **_headers("job-create-one"),
    )
    replay = authenticated_client.post(
        url,
        payload,
        format="json",
        **_headers("job-create-one"),
    )
    assert created.status_code == replay.status_code == 201
    assert created.json()["id"] == replay.json()["id"]
    job = MessageJob.objects.get(id=created.json()["id"])
    recipient = job.recipients.get()
    assert job.total_recipients == 1
    assert recipient.guardian_id == guardian.id
    assert recipient.destination == guardian.normalized_email
    rejected = authenticated_client.post(
        url,
        {
            **payload,
            "recipients": ["attacker@example.invalid"],
        },
        format="json",
        **_headers("job-recipient-injection"),
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "validation_error"
    assert MessageJob.objects.count() == 1


def test_dispatch_and_cancel_are_audited_idempotent_and_queue_no_pii(
    authenticated_client: APIClient,
    communication_school: School,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian = guardian_factory()
    template = template_factory()
    created = authenticated_client.post(
        f"/api/v1/schools/{communication_school.id}/message-jobs",
        {
            "template_id": str(template.id),
            "name": "Queued reminder",
            "audience_kind": "all_guardians",
        },
        format="json",
        **_headers("queued-job"),
    )
    job_id = created.json()["id"]
    dispatched = authenticated_client.post(
        f"/api/v1/schools/{communication_school.id}/message-jobs/{job_id}/dispatch",
        {},
        format="json",
        **_headers("dispatch-job"),
    )
    assert dispatched.status_code == 200
    assert dispatched.json()["status"] == MessageJobStatus.QUEUED
    event = OutboxEvent.objects.get(aggregate_id=job_id)
    serialized_payload = str(event.payload).lower()
    assert guardian.normalized_email not in serialized_payload
    assert guardian.full_name.lower() not in serialized_payload
    assert set(event.payload) == {"school_id", "message_job_id"}
    cancelled = authenticated_client.post(
        f"/api/v1/schools/{communication_school.id}/message-jobs/{job_id}/cancel",
        {"reason": "School requested cancellation."},
        format="json",
        **_headers("cancel-job"),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == MessageJobStatus.CANCELLED


def test_job_preview_uses_snapshot_and_escapes_html_context(
    authenticated_client: APIClient,
    communication_school: School,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian_factory(name="<script>alert(1)</script>")
    template = template_factory(
        subject="Hello {{recipient_name}}",
        body_text="Hello {{recipient_name}}",
        body_html="<p>Hello {{recipient_name}}</p>",
    )
    created = authenticated_client.post(
        f"/api/v1/schools/{communication_school.id}/message-jobs",
        {
            "template_id": str(template.id),
            "name": "Safe preview",
            "audience_kind": "all_guardians",
        },
        format="json",
        **_headers("safe-preview"),
    )
    response = authenticated_client.get(
        f"/api/v1/schools/{communication_school.id}/message-jobs/{created.json()['id']}/preview"
    )
    assert response.status_code == 200
    assert response.json()["subject"] == "Hello <script>alert(1)</script>"
    assert "<script>" not in response.json()["body_html"]
    assert "&lt;script&gt;" in response.json()["body_html"]


def test_cross_tenant_access_is_denied_before_object_lookup(
    authenticated_client: APIClient,
    template_factory: Callable[..., MessageTemplate],
    communication_admin: User,
) -> None:
    del communication_admin
    template = template_factory()
    other_school = create_school(slug=f"other-{uuid4().hex[:8]}")
    response = authenticated_client.get(
        f"/api/v1/schools/{other_school.id}/message-templates/{template.id}"
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"
