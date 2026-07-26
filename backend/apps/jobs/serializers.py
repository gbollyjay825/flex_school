from __future__ import annotations

from rest_framework import serializers

from apps.jobs.models import DeadLetterRecord, OutboxEvent, TaskRun


class OutboxEventSerializer(serializers.ModelSerializer[OutboxEvent]):
    class Meta:
        model = OutboxEvent
        fields = (
            "id",
            "topic",
            "queue",
            "school_id",
            "aggregate_type",
            "aggregate_id",
            "payload_digest",
            "status",
            "available_at",
            "attempt_count",
            "max_attempts",
            "locked_at",
            "dispatched_at",
            "dead_lettered_at",
            "first_failed_at",
            "last_error_code",
            "last_error_message",
            "created_at",
            "updated_at",
        )


class TaskRunSerializer(serializers.ModelSerializer[TaskRun]):
    class Meta:
        model = TaskRun
        fields = (
            "id",
            "task_id",
            "task_name",
            "outbox_event_id",
            "queue",
            "state",
            "delivery_count",
            "started_at",
            "finished_at",
            "retry_at",
            "last_error_code",
            "last_error_message",
            "result_metadata",
            "created_at",
            "updated_at",
        )


class DeadLetterRecordSerializer(serializers.ModelSerializer[DeadLetterRecord]):
    class Meta:
        model = DeadLetterRecord
        fields = (
            "id",
            "outbox_event_id",
            "occurrence",
            "topic",
            "queue",
            "payload_digest",
            "attempts",
            "reason_code",
            "reason_message",
            "first_failed_at",
            "last_failed_at",
            "requeued_at",
            "requeued_by",
            "requeue_reason",
            "created_at",
        )


class RequeueDeadLetterSerializer(serializers.Serializer[dict[str, str]]):
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class OutboxEventPageSerializer(serializers.Serializer[dict[str, object]]):
    items = OutboxEventSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class TaskRunPageSerializer(serializers.Serializer[dict[str, object]]):
    items = TaskRunSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class DeadLetterPageSerializer(serializers.Serializer[dict[str, object]]):
    items = DeadLetterRecordSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class ProviderReadinessItemSerializer(serializers.Serializer[dict[str, object]]):
    provider = serializers.CharField()
    configured = serializers.BooleanField()
    configuration_ready = serializers.BooleanField()
    reachable = serializers.BooleanField(allow_null=True)
    mode = serializers.CharField()
    reason = serializers.CharField()


class ProviderReadinessResponseSerializer(serializers.Serializer[dict[str, object]]):
    configuration_ready = serializers.BooleanField()
    probe_performed = serializers.BooleanField()
    probe_checked_at = serializers.DateTimeField(allow_null=True)
    providers = ProviderReadinessItemSerializer(many=True)


class QueueMetricsSerializer(serializers.Serializer[dict[str, object]]):
    pending = serializers.IntegerField()
    dispatching = serializers.IntegerField()
    retrying = serializers.IntegerField()
    dispatched = serializers.IntegerField()
    dead_letter = serializers.IntegerField()
    unresolved_dead_letters = serializers.IntegerField()
    unprocessed_webhooks = serializers.IntegerField()
    total_attempts = serializers.IntegerField()
    total_retries = serializers.IntegerField()
    oldest_ready_age_seconds = serializers.FloatField(allow_null=True)
    oldest_unprocessed_webhook_age_seconds = serializers.FloatField(allow_null=True)
    oldest_running_task_age_seconds = serializers.FloatField(allow_null=True)
    task_states = serializers.DictField(child=serializers.IntegerField())
    webhook_lag_seconds = serializers.DictField(child=serializers.FloatField(allow_null=True))
