from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.communications.models import (
    AudienceKind,
    MessageDeliveryAttempt,
    MessageDeliveryEvent,
    MessageJob,
    MessageRecipient,
    MessageTemplate,
    SuppressionAction,
    SuppressionEvent,
    TemplatePurpose,
)
from apps.core.errors import UnprocessableEntityError


class StrictSerializer(serializers.Serializer[Any]):
    def to_internal_value(self, data: Any) -> Any:
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError(
                    {"unknown_fields": [f"Unsupported field: {field}" for field in unknown]}
                )
        return super().to_internal_value(data)


def validate_supported_channel(value: str) -> str:
    normalized = value.strip().lower()
    if normalized not in {"email", "whatsapp"}:
        raise UnprocessableEntityError(
            code="unsupported_channel",
            message="Only email and WhatsApp messaging are supported.",
            details={"channel": value},
        )
    return normalized


class MessageTemplateSerializer(serializers.ModelSerializer[MessageTemplate]):
    class Meta:
        model = MessageTemplate
        fields = (
            "id",
            "family_id",
            "version",
            "previous_version_id",
            "code",
            "name",
            "channel",
            "purpose",
            "subject",
            "body_text",
            "body_html",
            "provider_template_name",
            "provider_language_code",
            "variable_names",
            "status",
            "created_by_id",
            "approved_by_id",
            "approved_at",
            "retired_by_id",
            "retired_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class MessageTemplateCreateSerializer(StrictSerializer):
    code = serializers.SlugField(max_length=80)
    name = serializers.CharField(max_length=200, trim_whitespace=True)
    channel = serializers.CharField(max_length=32)
    purpose = serializers.ChoiceField(
        choices=TemplatePurpose.choices,
        required=False,
        default=TemplatePurpose.GENERAL,
    )
    subject = serializers.CharField(max_length=300, required=False, allow_blank=True)
    body_text = serializers.CharField(max_length=100_000)
    body_html = serializers.CharField(
        max_length=250_000,
        required=False,
        allow_blank=True,
    )
    provider_template_name = serializers.CharField(
        max_length=512,
        required=False,
        allow_blank=True,
    )
    provider_language_code = serializers.CharField(
        max_length=20,
        required=False,
        default="en",
    )

    def validate_channel(self, value: str) -> str:
        return validate_supported_channel(value)


class MessageTemplatePatchSerializer(StrictSerializer):
    name = serializers.CharField(max_length=200, trim_whitespace=True, required=False)
    subject = serializers.CharField(
        max_length=300,
        required=False,
        allow_blank=True,
    )
    body_text = serializers.CharField(max_length=100_000, required=False)
    body_html = serializers.CharField(
        max_length=250_000,
        required=False,
        allow_blank=True,
    )
    provider_template_name = serializers.CharField(
        max_length=512,
        required=False,
        allow_blank=True,
    )
    provider_language_code = serializers.CharField(max_length=20, required=False)


class CommunicationReasonSerializer(StrictSerializer):
    reason = serializers.CharField(min_length=5, max_length=500, trim_whitespace=True)


class MessageJobCreateSerializer(StrictSerializer):
    template_id = serializers.UUIDField()
    name = serializers.CharField(max_length=200, trim_whitespace=True)
    audience_kind = serializers.CharField(max_length=48)
    target_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_audience_kind(self, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in AudienceKind.values:
            raise UnprocessableEntityError(
                code="unsupported_audience",
                message="The requested audience is not supported.",
                details={"audience_kind": value},
            )
        return normalized


class MessageJobScheduleSerializer(StrictSerializer):
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True)


class MessageJobSerializer(serializers.ModelSerializer[MessageJob]):
    template_version = serializers.IntegerField(source="template.version", read_only=True)
    channel = serializers.CharField(source="template.channel", read_only=True)

    class Meta:
        model = MessageJob
        fields = (
            "id",
            "template_id",
            "template_version",
            "channel",
            "name",
            "audience_kind",
            "target_id",
            "source",
            "status",
            "snapshot_at",
            "snapshot_checksum",
            "total_recipients",
            "queued_recipients",
            "submitted_recipients",
            "delivered_recipients",
            "failed_recipients",
            "suppressed_recipients",
            "scheduled_for",
            "started_at",
            "completed_at",
            "cancelled_at",
            "cancellation_reason",
            "created_by_id",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class MessageJobPreviewSerializer(StrictSerializer):
    message_job_id = serializers.UUIDField()
    channel = serializers.CharField()
    sample_recipient_name = serializers.CharField()
    total_recipients = serializers.IntegerField()
    subject = serializers.CharField(allow_blank=True)
    body_text = serializers.CharField()
    body_html = serializers.CharField(allow_blank=True)
    provider_template_name = serializers.CharField(allow_blank=True)
    provider_language_code = serializers.CharField()


def _mask_destination(destination: str, channel: str) -> str:
    if channel == "email" and "@" in destination:
        local, domain = destination.split("@", 1)
        return f"{local[:1]}***@{domain}"
    if len(destination) > 4:
        return f"***{destination[-4:]}"
    return "***"


class MessageRecipientSerializer(serializers.ModelSerializer[MessageRecipient]):
    destination_hint = serializers.SerializerMethodField()
    latest_status = serializers.SerializerMethodField()
    attempt_count = serializers.SerializerMethodField()

    class Meta:
        model = MessageRecipient
        fields = (
            "id",
            "guardian_id",
            "student_id",
            "invoice_id",
            "channel",
            "destination_hint",
            "recipient_name",
            "latest_status",
            "attempt_count",
            "created_at",
        )
        read_only_fields = fields

    def get_destination_hint(self, recipient: MessageRecipient) -> str:
        return _mask_destination(recipient.destination, recipient.channel)

    def get_latest_status(self, recipient: MessageRecipient) -> str:
        attempt = recipient.delivery_attempts.order_by("-attempt_number").first()
        return attempt.status if attempt else "not_queued"

    def get_attempt_count(self, recipient: MessageRecipient) -> int:
        return recipient.delivery_attempts.count()


class MessageDeliveryEventSerializer(serializers.ModelSerializer[MessageDeliveryEvent]):
    class Meta:
        model = MessageDeliveryEvent
        fields = (
            "id",
            "status",
            "provider",
            "provider_event_id",
            "occurred_at",
            "failure_code",
            "detail",
            "event_metadata",
            "created_at",
        )
        read_only_fields = fields


class MessageDeliveryAttemptSerializer(serializers.ModelSerializer[MessageDeliveryAttempt]):
    channel = serializers.CharField(source="recipient.channel", read_only=True)
    message_job_id = serializers.UUIDField(source="recipient.message_job_id", read_only=True)
    destination_hint = serializers.SerializerMethodField()
    events = MessageDeliveryEventSerializer(many=True, read_only=True)

    class Meta:
        model = MessageDeliveryAttempt
        fields = (
            "id",
            "message_job_id",
            "recipient_id",
            "channel",
            "destination_hint",
            "attempt_number",
            "status",
            "provider",
            "provider_message_id",
            "failure_code",
            "failure_detail",
            "requested_by_id",
            "started_at",
            "submitted_at",
            "finalized_at",
            "events",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_destination_hint(self, attempt: MessageDeliveryAttempt) -> str:
        return _mask_destination(attempt.recipient.destination, attempt.recipient.channel)


class SuppressionMutationSerializer(StrictSerializer):
    channel = serializers.CharField(max_length=32)
    destination = serializers.CharField(max_length=320, trim_whitespace=True)
    action = serializers.ChoiceField(choices=SuppressionAction.choices)
    reason = serializers.CharField(min_length=5, max_length=500, trim_whitespace=True)

    def validate_channel(self, value: str) -> str:
        return validate_supported_channel(value)


class SuppressionEventSerializer(serializers.ModelSerializer[SuppressionEvent]):
    class Meta:
        model = SuppressionEvent
        fields = (
            "id",
            "channel",
            "destination_digest",
            "action",
            "source",
            "reason",
            "actor_id",
            "provider_event_id",
            "created_at",
        )
        read_only_fields = fields


class MessageTemplatePageSerializer(StrictSerializer):
    items = MessageTemplateSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class MessageJobPageSerializer(StrictSerializer):
    items = MessageJobSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class MessageRecipientPageSerializer(StrictSerializer):
    items = MessageRecipientSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class MessageDeliveryAttemptPageSerializer(StrictSerializer):
    items = MessageDeliveryAttemptSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class SuppressionEventPageSerializer(StrictSerializer):
    items = SuppressionEventSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class WebhookAcceptedSerializer(StrictSerializer):
    accepted = serializers.BooleanField()
    duplicate = serializers.BooleanField(required=False)
    accepted_events = serializers.IntegerField(required=False)


class MetaChallengeSerializer(StrictSerializer):
    challenge = serializers.CharField()
