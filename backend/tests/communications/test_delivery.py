# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from django.db import transaction

from apps.academics.models import Guardian
from apps.billing.models import (
    DeliveryChannel as BillingDeliveryChannel,
)
from apps.billing.models import (
    DeliveryStatus as BillingDeliveryStatus,
)
from apps.billing.models import (
    Invoice,
    InvoiceDeliveryEvent,
    InvoiceState,
)
from apps.communications.delivery import send_delivery_attempt
from apps.communications.invoice_delivery import prepare_invoice_delivery
from apps.communications.models import (
    AudienceKind,
    DeliveryStatus,
    MessageChannel,
    MessageDeliveryAttempt,
    MessageJob,
    MessageTemplate,
    SuppressionAction,
    SuppressionEvent,
    TemplatePurpose,
)
from apps.communications.services import (
    create_message_job,
    dispatch_message_job,
    queue_message_job,
    retry_delivery,
)
from apps.communications.webhooks import process_meta_webhook, process_resend_webhook
from apps.identity.models import School, User
from apps.jobs.models import OutboxEvent
from apps.jobs.providers.base import ProviderRequestError
from apps.jobs.providers.meta import MetaCloudAdapter
from apps.jobs.providers.resend import ResendAdapter
from apps.jobs.services import ingest_verified_webhook, process_outbox_event

pytestmark = pytest.mark.django_db


class RecordingResend:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_email(self, **values: Any) -> dict[str, str]:
        self.calls.append(values)
        return {"id": "resend-message-001"}


class RecordingMeta:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_template(self, **values: Any) -> dict[str, list[dict[str, str]]]:
        self.calls.append(values)
        return {"messages": [{"id": "wamid.001"}]}


class FailingResend:
    def send_email(self, **values: Any) -> dict[str, str]:
        del values
        raise ProviderRequestError(
            "resend",
            code="network_error",
            message="Resend could not be reached.",
            retryable=True,
        )


def _job_with_attempt(
    *,
    school: School,
    actor: User,
    template: MessageTemplate,
) -> tuple[MessageJob, MessageDeliveryAttempt]:
    job = create_message_job(
        school_id=school.id,
        template_id=template.id,
        name="Delivery test",
        audience_kind=AudienceKind.ALL_GUARDIANS,
        target_id=None,
        actor=actor,
        request_id="test-request",
        ip_address=None,
    )
    job.status = "queued"
    job.save(update_fields=["status", "updated_at"])
    dispatch_message_job(school_id=school.id, job_id=job.id)
    return job, MessageDeliveryAttempt.objects.get(recipient__message_job=job)


def _ingest_resend(
    *,
    school_id: UUID,
    event_id: str,
    event_type: str,
    provider_message_id: str,
) -> UUID:
    with transaction.atomic():
        receipt, _, _ = ingest_verified_webhook(
            provider="resend",
            event_id=event_id,
            event_type="delivery",
            payload={
                "type": event_type,
                "created_at": "2026-07-26T10:00:00Z",
                "data": {"email_id": provider_message_id},
            },
            school_id=school_id,
            scheduler=lambda event_id, queue: None,
        )
    return receipt.id


def test_email_delivery_uses_immutable_snapshot_and_is_idempotent(
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian = guardian_factory()
    template = template_factory()
    job, attempt = _job_with_attempt(
        school=communication_school,
        actor=communication_admin,
        template=template,
    )
    adapter = RecordingResend()
    sent = send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )
    repeated = send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )
    assert sent.status == repeated.status == DeliveryStatus.SUBMITTED
    assert len(adapter.calls) == 1
    assert adapter.calls[0]["recipients"] == [guardian.normalized_email]
    assert adapter.calls[0]["idempotency_key"] == f"flexschools-delivery-{attempt.id}"
    assert sent.provider_message_id == "resend-message-001"
    assert job.recipients.get().snapshot_checksum
    queued = OutboxEvent.objects.get(aggregate_id=attempt.id)
    assert set(queued.payload) == {"school_id", "delivery_attempt_id"}
    assert guardian.normalized_email not in str(queued.payload)


def test_registered_dispatch_handler_completes_with_safe_job_metadata(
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
        name="Registered handler",
        audience_kind=AudienceKind.ALL_GUARDIANS,
        target_id=None,
        actor=communication_admin,
        request_id="registered-handler",
        ip_address=None,
    )
    monkeypatch.setattr(
        "apps.jobs.services._default_scheduler",
        lambda event_id, queue: None,
    )
    queue_message_job(
        school_id=communication_school.id,
        job_id=job.id,
        actor=communication_admin,
        scheduled_for=None,
        request_id="registered-handler",
        ip_address=None,
    )
    event = OutboxEvent.objects.get(
        topic="communications.message_job.dispatch",
        aggregate_id=job.id,
    )
    result = process_outbox_event(event.id)
    assert result.state == "dispatched"
    assert result.result_metadata == {
        "status": "processing",
        "processed_count": 1,
        "failed_count": 0,
    }


def test_whatsapp_delivery_uses_real_meta_adapter_contract(
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian = guardian_factory()
    template = template_factory(
        channel=MessageChannel.WHATSAPP,
        body_text="Hello {{recipient_name}} from {{school_name}}",
    )
    _, attempt = _job_with_attempt(
        school=communication_school,
        actor=communication_admin,
        template=template,
    )
    adapter = RecordingMeta()
    sent = send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        meta_adapter=cast(MetaCloudAdapter, adapter),
    )
    assert sent.status == DeliveryStatus.SUBMITTED
    assert adapter.calls[0]["recipient_e164"] == guardian.normalized_phone
    assert adapter.calls[0]["template_name"] == "flexschools_notice"
    assert adapter.calls[0]["components"][0]["type"] == "body"
    with transaction.atomic():
        receipt, _, _ = ingest_verified_webhook(
            provider="meta",
            event_id="meta-webhook-delivered",
            event_type="delivery",
            payload={
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "statuses": [
                                        {
                                            "id": "wamid.001",
                                            "status": "delivered",
                                            "timestamp": "1785056400",
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            },
            scheduler=lambda event_id, queue: None,
        )
    process_meta_webhook(receipt.id)
    sent.refresh_from_db()
    assert sent.status == DeliveryStatus.DELIVERED


@pytest.mark.parametrize(
    ("error_code", "expects_suppression"),
    [
        ("130429", False),
        ("131026", True),
        ("131050", True),
    ],
)
def test_meta_only_suppresses_permanent_recipient_failures(
    error_code: str,
    expects_suppression: bool,
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian_factory()
    template = template_factory(
        channel=MessageChannel.WHATSAPP,
        body_text="Hello {{recipient_name}} from {{school_name}}",
    )
    _, attempt = _job_with_attempt(
        school=communication_school,
        actor=communication_admin,
        template=template,
    )
    send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        meta_adapter=cast(MetaCloudAdapter, RecordingMeta()),
    )
    with transaction.atomic():
        receipt, _, _ = ingest_verified_webhook(
            provider="meta",
            event_id=f"meta-webhook-failed-{error_code}",
            event_type="delivery",
            payload={
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "statuses": [
                                        {
                                            "id": "wamid.001",
                                            "status": "failed",
                                            "timestamp": "1785056400",
                                            "errors": [{"code": int(error_code)}],
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            },
            scheduler=lambda event_id, queue: None,
        )
    process_meta_webhook(receipt.id)
    attempt.refresh_from_db()
    assert attempt.status == DeliveryStatus.FAILED
    assert SuppressionEvent.objects.exists() is expects_suppression


def test_provider_failure_is_persisted_and_manual_retry_creates_new_attempt(
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian_factory()
    template = template_factory()
    _, attempt = _job_with_attempt(
        school=communication_school,
        actor=communication_admin,
        template=template,
    )
    with pytest.raises(ProviderRequestError):
        send_delivery_attempt(
            school_id=communication_school.id,
            attempt_id=attempt.id,
            resend_adapter=cast(ResendAdapter, FailingResend()),
        )
    attempt.refresh_from_db()
    assert attempt.status == DeliveryStatus.FAILED
    assert attempt.failure_code == "resend_network_error"
    retry = retry_delivery(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        actor=communication_admin,
        reason="Provider connectivity has recovered.",
        request_id="retry-request",
        ip_address=None,
    )
    assert retry.attempt_number == 2
    assert retry.status == DeliveryStatus.QUEUED


def test_resend_webhooks_are_idempotent_out_of_order_safe_and_suppress_bounces(
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian_factory()
    template = template_factory()
    _, attempt = _job_with_attempt(
        school=communication_school,
        actor=communication_admin,
        template=template,
    )
    adapter = RecordingResend()
    send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )
    delivered_id = _ingest_resend(
        school_id=communication_school.id,
        event_id="svix-delivered",
        event_type="email.delivered",
        provider_message_id="resend-message-001",
    )
    process_resend_webhook(delivered_id)
    sent_id = _ingest_resend(
        school_id=communication_school.id,
        event_id="svix-sent-late",
        event_type="email.sent",
        provider_message_id="resend-message-001",
    )
    process_resend_webhook(sent_id)
    attempt.refresh_from_db()
    assert attempt.status == DeliveryStatus.DELIVERED
    bounced_id = _ingest_resend(
        school_id=communication_school.id,
        event_id="svix-bounced-late",
        event_type="email.bounced",
        provider_message_id="resend-message-001",
    )
    process_resend_webhook(bounced_id)
    attempt.refresh_from_db()
    assert attempt.status == DeliveryStatus.DELIVERED
    assert not SuppressionEvent.objects.exists()


def test_bounce_creates_hash_only_suppression_for_undelivered_recipient(
    communication_school: School,
    communication_admin: User,
    guardian_factory: Callable[..., Guardian],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    guardian = guardian_factory(email="bounce@example.invalid")
    template = template_factory()
    _, attempt = _job_with_attempt(
        school=communication_school,
        actor=communication_admin,
        template=template,
    )
    adapter = RecordingResend()
    send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )
    receipt_id = _ingest_resend(
        school_id=communication_school.id,
        event_id="svix-bounce",
        event_type="email.bounced",
        provider_message_id="resend-message-001",
    )
    process_resend_webhook(receipt_id)
    attempt.refresh_from_db()
    suppression = SuppressionEvent.objects.get()
    assert attempt.status == DeliveryStatus.FAILED
    assert suppression.action == SuppressionAction.SUPPRESS
    assert guardian.normalized_email not in suppression.destination_digest


def test_invoice_delivery_appends_status_events_without_mutating_invoice_facts(
    communication_school: School,
    communication_admin: User,
    invoice_factory: Callable[..., Invoice],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    invoice = invoice_factory()
    template_factory(
        purpose=TemplatePurpose.INVOICE_ISSUED,
        code="invoice-issued-email",
        subject="Invoice {{invoice_number}}",
        body_text="Hello {{recipient_name}}, invoice {{invoice_number}} is outstanding.",
        body_html="<p>Invoice {{invoice_number}}</p>",
    )
    source = InvoiceDeliveryEvent.objects.create(
        school=communication_school,
        invoice=invoice,
        channel=BillingDeliveryChannel.EMAIL,
        status=BillingDeliveryStatus.QUEUED,
        attempt_number=1,
    )
    original_snapshot = dict(invoice.recipient_snapshot)
    original_balance = invoice.balance_kobo
    original_state = invoice.state
    job = prepare_invoice_delivery(
        school_id=communication_school.id,
        delivery_event_id=source.id,
        request_id="invoice-delivery-request",
    )
    dispatch_message_job(school_id=communication_school.id, job_id=job.id)
    attempt = MessageDeliveryAttempt.objects.get(recipient__message_job=job)
    adapter = RecordingResend()
    send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )
    assert InvoiceDeliveryEvent.objects.filter(
        invoice=invoice,
        status=BillingDeliveryStatus.SENT,
    ).exists()
    receipt_id = _ingest_resend(
        school_id=communication_school.id,
        event_id=f"svix-invoice-{uuid4()}",
        event_type="email.delivered",
        provider_message_id="resend-message-001",
    )
    process_resend_webhook(receipt_id)
    assert InvoiceDeliveryEvent.objects.filter(
        invoice=invoice,
        status=BillingDeliveryStatus.DELIVERED,
    ).exists()
    invoice.refresh_from_db()
    assert invoice.recipient_snapshot == original_snapshot
    assert invoice.balance_kobo == original_balance
    assert invoice.state == original_state


def test_actual_invoice_delivery_failure_and_successful_retry_project_state(
    communication_school: School,
    communication_admin: User,
    invoice_factory: Callable[..., Invoice],
    template_factory: Callable[..., MessageTemplate],
) -> None:
    invoice = invoice_factory(guardian_phone="")
    template_factory(
        purpose=TemplatePurpose.INVOICE_ISSUED,
        code="invoice-retry-email",
        subject="Invoice {{invoice_number}}",
        body_text="Hello {{recipient_name}}, invoice {{invoice_number}} is outstanding.",
        body_html="<p>Invoice {{invoice_number}}</p>",
    )
    source = InvoiceDeliveryEvent.objects.create(
        school=communication_school,
        invoice=invoice,
        channel=BillingDeliveryChannel.EMAIL,
        status=BillingDeliveryStatus.QUEUED,
        attempt_number=1,
    )
    job = prepare_invoice_delivery(
        school_id=communication_school.id,
        delivery_event_id=source.id,
        request_id="invoice-failure-request",
    )
    dispatch_message_job(school_id=communication_school.id, job_id=job.id)
    attempt = MessageDeliveryAttempt.objects.get(recipient__message_job=job)

    with pytest.raises(ProviderRequestError):
        send_delivery_attempt(
            school_id=communication_school.id,
            attempt_id=attempt.id,
            resend_adapter=cast(ResendAdapter, FailingResend()),
        )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.DELIVERY_FAILED

    retry = retry_delivery(
        school_id=communication_school.id,
        attempt_id=attempt.id,
        actor=communication_admin,
        reason="The provider is reachable again.",
        request_id="invoice-delivery-retry",
        ip_address=None,
    )
    send_delivery_attempt(
        school_id=communication_school.id,
        attempt_id=retry.id,
        resend_adapter=cast(ResendAdapter, RecordingResend()),
    )
    invoice.refresh_from_db()
    assert invoice.state == InvoiceState.ISSUED
    assert list(invoice.state_history.values_list("current_state", flat=True)) == [
        InvoiceState.DELIVERY_FAILED,
        InvoiceState.ISSUED,
    ]
