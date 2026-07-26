from __future__ import annotations

from django.db import models

from apps.core.models import TimeStampedUUIDModel


class OutboxStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    DISPATCHING = "dispatching", "Dispatching"
    RETRYING = "retrying", "Retrying"
    DISPATCHED = "dispatched", "Dispatched"
    DEAD_LETTER = "dead_letter", "Dead letter"


class TaskRunState(models.TextChoices):
    RECEIVED = "received", "Received"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    RETRYING = "retrying", "Retrying"
    FAILED = "failed", "Failed"
    DEAD_LETTER = "dead_letter", "Dead letter"


class WebhookStatus(models.TextChoices):
    RECEIVED = "received", "Received"
    PROCESSED = "processed", "Processed"
    FAILED = "failed", "Failed"


class OutboxEvent(TimeStampedUUIDModel):
    objects: models.Manager[OutboxEvent] = models.Manager()

    topic = models.CharField(max_length=160)
    queue = models.CharField(max_length=64, default="default")
    deduplication_key = models.CharField(max_length=255)
    school_id = models.UUIDField(null=True, blank=True, db_index=True)
    aggregate_type = models.CharField(max_length=80, blank=True)
    aggregate_id = models.UUIDField(null=True, blank=True)
    payload = models.JSONField()
    payload_digest = models.CharField(max_length=64)
    headers = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=20,
        choices=OutboxStatus.choices,
        default=OutboxStatus.PENDING,
        db_index=True,
    )
    available_at = models.DateTimeField(db_index=True)
    attempt_count = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=8)
    lock_token = models.UUIDField(null=True, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    dead_lettered_at = models.DateTimeField(null=True, blank=True)
    first_failed_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=80, blank=True)
    last_error_message = models.TextField(blank=True)

    class Meta:
        app_label = "jobs"
        db_table = "jobs_outbox_events"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["topic", "deduplication_key"],
                name="uq_jobs_outbox_topic_key",
            ),
            models.CheckConstraint(
                condition=models.Q(max_attempts__gte=1),
                name="ck_jobs_outbox_attempts",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "available_at", "created_at"],
                name="idx_jobs_outbox_ready",
            ),
            models.Index(
                fields=["topic", "status"],
                name="idx_jobs_outbox_topic",
            ),
            models.Index(
                fields=["status", "locked_at"],
                name="idx_jobs_outbox_lock",
            ),
        ]


class TaskRun(TimeStampedUUIDModel):
    objects: models.Manager[TaskRun] = models.Manager()

    task_id = models.CharField(max_length=255, unique=True)
    task_name = models.CharField(max_length=160)
    outbox_event_id = models.UUIDField(null=True, blank=True, db_index=True)
    queue = models.CharField(max_length=64, default="default")
    state = models.CharField(
        max_length=20,
        choices=TaskRunState.choices,
        default=TaskRunState.RECEIVED,
        db_index=True,
    )
    delivery_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    retry_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=80, blank=True)
    last_error_message = models.TextField(blank=True)
    result_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        app_label = "jobs"
        db_table = "jobs_task_runs"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=["state", "created_at"],
                name="idx_jobs_task_state",
            ),
            models.Index(
                fields=["outbox_event_id", "state"],
                name="idx_jobs_task_outbox",
            ),
        ]


class DeadLetterRecord(TimeStampedUUIDModel):
    objects: models.Manager[DeadLetterRecord] = models.Manager()

    outbox_event_id = models.UUIDField(db_index=True)
    school_id = models.UUIDField(null=True, blank=True, db_index=True)
    occurrence = models.PositiveIntegerField()
    topic = models.CharField(max_length=160)
    queue = models.CharField(max_length=64)
    payload_digest = models.CharField(max_length=64)
    attempts = models.PositiveIntegerField()
    reason_code = models.CharField(max_length=80)
    reason_message = models.TextField()
    first_failed_at = models.DateTimeField()
    last_failed_at = models.DateTimeField()
    requeued_at = models.DateTimeField(null=True, blank=True)
    requeued_by = models.CharField(max_length=255, blank=True)
    requeue_reason = models.TextField(blank=True)

    class Meta:
        app_label = "jobs"
        db_table = "jobs_dead_letters"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["outbox_event_id", "occurrence"],
                name="uq_jobs_dead_occurrence",
            ),
        ]
        indexes = [
            models.Index(
                fields=["requeued_at", "created_at"],
                name="idx_jobs_dead_open",
            ),
        ]


class ProviderWebhookReceipt(TimeStampedUUIDModel):
    objects: models.Manager[ProviderWebhookReceipt] = models.Manager()

    provider = models.CharField(max_length=32)
    school_id = models.UUIDField(null=True, blank=True, db_index=True)
    event_id = models.CharField(max_length=255)
    event_type = models.CharField(max_length=160)
    payload = models.JSONField()
    payload_digest = models.CharField(max_length=64)
    status = models.CharField(
        max_length=20,
        choices=WebhookStatus.choices,
        default=WebhookStatus.RECEIVED,
        db_index=True,
    )
    verified_at = models.DateTimeField()
    processed_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=80, blank=True)
    last_error_message = models.TextField(blank=True)

    class Meta:
        app_label = "jobs"
        db_table = "jobs_provider_webhooks"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "event_id"],
                name="uq_jobs_webhook_provider_event",
            )
        ]
        indexes = [
            models.Index(
                fields=["provider", "status", "created_at"],
                name="idx_jobs_webhook_status",
            ),
        ]
