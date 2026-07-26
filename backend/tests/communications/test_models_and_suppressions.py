# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable

import pytest
from rest_framework.test import APIClient

from apps.academics.models import Guardian
from apps.communications.models import (
    AudienceKind,
    DeliveryStatus,
    MessageDeliveryAttempt,
    MessageDeliveryEvent,
    MessageJob,
    MessageRecipient,
    MessageTemplate,
    SuppressionAction,
    SuppressionEvent,
    SuppressionSource,
)
from apps.communications.services import (
    create_message_job,
    create_suppression_event,
    dispatch_message_job,
)
from apps.identity.models import School, User
from apps.jobs.models import OutboxEvent

pytestmark = pytest.mark.django_db


def test_recipient_delivery_and_suppression_facts_are_append_only(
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
        name="Append only",
        audience_kind=AudienceKind.ALL_GUARDIANS,
        target_id=None,
        actor=communication_admin,
        request_id="append-only",
        ip_address=None,
    )
    recipient = MessageRecipient.objects.get(message_job=job)
    recipient.recipient_name = "Changed"
    with pytest.raises(RuntimeError, match="append-only"):
        recipient.save()
    job.status = "queued"
    job.save(update_fields=["status", "updated_at"])
    dispatch_message_job(school_id=communication_school.id, job_id=job.id)
    attempt = MessageDeliveryAttempt.objects.get(recipient=recipient)
    event = MessageDeliveryEvent.objects.filter(attempt=attempt).first()
    assert event is not None
    with pytest.raises(RuntimeError, match="cannot be deleted"):
        event.delete()
    suppression = create_suppression_event(
        school_id=communication_school.id,
        channel="email",
        destination="blocked@example.invalid",
        action=SuppressionAction.SUPPRESS,
        source=SuppressionSource.MANUAL,
        reason="Recipient requested no further email.",
        actor=communication_admin,
    )
    with pytest.raises(RuntimeError, match="cannot be deleted"):
        suppression.delete()


def test_suppression_blocks_provider_queue_and_stores_only_digest(
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian = guardian_factory(email="suppressed@example.invalid")
    template = template_factory()
    suppression = create_suppression_event(
        school_id=communication_school.id,
        channel="email",
        destination=guardian.normalized_email,
        action=SuppressionAction.SUPPRESS,
        source=SuppressionSource.MANUAL,
        reason="Guardian opted out of email.",
        actor=communication_admin,
    )
    job = create_message_job(
        school_id=communication_school.id,
        template_id=template.id,
        name="Suppressed job",
        audience_kind=AudienceKind.ALL_GUARDIANS,
        target_id=None,
        actor=communication_admin,
        request_id="suppressed-job",
        ip_address=None,
    )
    job.status = "queued"
    job.save(update_fields=["status", "updated_at"])
    dispatch_message_job(school_id=communication_school.id, job_id=job.id)
    attempt = MessageDeliveryAttempt.objects.get(recipient__message_job=job)
    assert attempt.status == DeliveryStatus.SUPPRESSED
    assert not OutboxEvent.objects.filter(aggregate_id=attempt.id).exists()
    assert guardian.normalized_email not in suppression.destination_digest
    assert not any(
        guardian.normalized_email in str(value)
        for value in SuppressionEvent.objects.values_list("destination_digest", flat=True)
    )


def test_suppression_api_never_echoes_destination_and_rejects_sms(
    authenticated_client: APIClient,
    communication_school: School,
) -> None:
    url = f"/api/v1/schools/{communication_school.id}/message-suppressions"
    destination = "private.parent@example.invalid"
    created = authenticated_client.post(
        url,
        {
            "channel": "email",
            "destination": destination,
            "action": "suppress",
            "reason": "Recipient requested an opt-out.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="suppression-create",
    )
    assert created.status_code == 201, created.content
    assert destination not in str(created.json())
    unsupported = authenticated_client.post(
        url,
        {
            "channel": "sms",
            "destination": "+2348012345678",
            "action": "suppress",
            "reason": "Unsupported channel check.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="suppression-sms",
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["error"]["code"] == "unsupported_channel"


def test_message_source_facts_cannot_be_changed_after_snapshot(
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
        name="Immutable audience",
        audience_kind=AudienceKind.ALL_GUARDIANS,
        target_id=None,
        actor=communication_admin,
        request_id="immutable-job",
        ip_address=None,
    )
    job.target_id = template.id
    with pytest.raises(RuntimeError, match="immutable"):
        job.save()
    assert MessageJob.objects.get(id=job.id).target_id is None
