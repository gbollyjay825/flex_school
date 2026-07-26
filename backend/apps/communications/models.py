from __future__ import annotations

import uuid
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel, UUIDModel


class MessageChannel(models.TextChoices):
    EMAIL = "email", "Email"
    WHATSAPP = "whatsapp", "WhatsApp"


class TemplateStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    APPROVED = "approved", "Approved"
    RETIRED = "retired", "Retired"


class TemplatePurpose(models.TextChoices):
    GENERAL = "general", "General"
    INVOICE_ISSUED = "invoice_issued", "Invoice issued"


class AudienceKind(models.TextChoices):
    ALL_GUARDIANS = "all_guardians", "All guardians"
    CLASS_GUARDIANS = "class_guardians", "Class guardians"
    STUDENT_GUARDIANS = "student_guardians", "Student guardians"
    OUTSTANDING_INVOICE_GUARDIANS = (
        "outstanding_invoice_guardians",
        "Guardians with outstanding invoices",
    )
    INVOICE_GUARDIAN = "invoice_guardian", "Invoice guardian"


class MessageSource(models.TextChoices):
    PORTAL = "portal", "Portal"
    INVOICE_DELIVERY = "invoice_delivery", "Invoice delivery"


class MessageJobStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SCHEDULED = "scheduled", "Scheduled"
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    COMPLETED = "completed", "Completed"
    PARTIAL_FAILURE = "partial_failure", "Partial failure"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class DeliveryStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    SUBMITTED = "submitted", "Submitted"
    DELIVERED = "delivered", "Delivered"
    READ = "read", "Read"
    FAILED = "failed", "Failed"
    SUPPRESSED = "suppressed", "Suppressed"
    CANCELLED = "cancelled", "Cancelled"


class SuppressionAction(models.TextChoices):
    SUPPRESS = "suppress", "Suppress"
    RELEASE = "release", "Release"


class SuppressionSource(models.TextChoices):
    MANUAL = "manual", "Manual"
    PROVIDER_BOUNCE = "provider_bounce", "Provider bounce"
    PROVIDER_COMPLAINT = "provider_complaint", "Provider complaint"
    PROVIDER_INVALID = "provider_invalid", "Provider invalid recipient"


class MessageTemplate(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="communication_templates",
    )
    family_id = models.UUIDField(default=uuid.uuid4, editable=False)
    version = models.PositiveIntegerField(default=1)
    previous_version = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="next_versions",
    )
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=200)
    channel = models.CharField(max_length=16, choices=MessageChannel.choices)
    purpose = models.CharField(
        max_length=32,
        choices=TemplatePurpose.choices,
        default=TemplatePurpose.GENERAL,
    )
    subject = models.CharField(max_length=300, blank=True)
    body_text = models.TextField()
    body_html = models.TextField(blank=True)
    provider_template_name = models.CharField(max_length=512, blank=True)
    provider_language_code = models.CharField(max_length=20, default="en")
    variable_names = models.JSONField(default=list)
    status = models.CharField(
        max_length=16,
        choices=TemplateStatus.choices,
        default=TemplateStatus.DRAFT,
        db_index=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="communication_templates_created",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="communication_templates_approved",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="communication_templates_retired",
    )
    retired_at = models.DateTimeField(null=True, blank=True)

    SOURCE_FIELDS = (
        "school_id",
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
        "created_by_id",
        "approved_by_id",
        "approved_at",
        "created_at",
    )

    class Meta:
        db_table = "communications_templates"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "family_id", "version"],
                name="uq_comm_template_family_version",
            ),
            models.UniqueConstraint(
                fields=["school", "code", "version"],
                name="uq_comm_template_code_version",
            ),
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_comm_template_id_school",
            ),
            models.UniqueConstraint(
                fields=["school", "channel"],
                condition=Q(
                    status=TemplateStatus.APPROVED,
                    purpose=TemplatePurpose.INVOICE_ISSUED,
                ),
                name="uq_comm_active_template_purpose",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_comm_template_version_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "channel", "purpose"],
                name="idx_comm_template_catalog",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.code = self.code.strip().lower()
        self.name = " ".join(self.name.split())
        self.subject = self.subject.strip()
        self.provider_template_name = self.provider_template_name.strip()
        self.provider_language_code = self.provider_language_code.strip()
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            identity_fields = (
                "school_id",
                "family_id",
                "version",
                "previous_version_id",
                "code",
                "channel",
                "purpose",
                "created_by_id",
                "created_at",
            )
            if any(getattr(original, field) != getattr(self, field) for field in identity_fields):
                raise RuntimeError("Communication template identity is immutable")
            if original.status != TemplateStatus.DRAFT:
                if any(
                    getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
                ):
                    raise RuntimeError("Approved communication template content is immutable")
                if not (
                    original.status == TemplateStatus.APPROVED
                    and self.status == TemplateStatus.RETIRED
                    and self.retired_at is not None
                    and self.retired_by_id is not None
                ):
                    raise RuntimeError("Approved templates may only be retired")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.status != TemplateStatus.DRAFT:
            raise RuntimeError("Approved communication templates cannot be deleted")
        return super().delete(*args, **kwargs)


class MessageJob(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="message_jobs",
    )
    template = models.ForeignKey(
        MessageTemplate,
        on_delete=models.PROTECT,
        related_name="message_jobs",
    )
    name = models.CharField(max_length=200)
    audience_kind = models.CharField(max_length=48, choices=AudienceKind.choices)
    target_id = models.UUIDField(null=True, blank=True)
    source = models.CharField(
        max_length=24,
        choices=MessageSource.choices,
        default=MessageSource.PORTAL,
    )
    source_id = models.UUIDField(null=True, blank=True)
    status = models.CharField(
        max_length=24,
        choices=MessageJobStatus.choices,
        default=MessageJobStatus.DRAFT,
        db_index=True,
    )
    snapshot_at = models.DateTimeField()
    snapshot_checksum = models.CharField(max_length=64)
    total_recipients = models.PositiveIntegerField(default=0)
    queued_recipients = models.PositiveIntegerField(default=0)
    submitted_recipients = models.PositiveIntegerField(default=0)
    delivered_recipients = models.PositiveIntegerField(default=0)
    failed_recipients = models.PositiveIntegerField(default=0)
    suppressed_recipients = models.PositiveIntegerField(default=0)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="message_jobs_created",
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="message_jobs_cancelled",
    )

    SOURCE_FIELDS = (
        "school_id",
        "template_id",
        "name",
        "audience_kind",
        "target_id",
        "source",
        "source_id",
        "snapshot_at",
        "snapshot_checksum",
        "total_recipients",
        "created_by_id",
        "created_at",
    )

    class Meta:
        db_table = "communications_message_jobs"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_comm_job_id_school",
            ),
            models.UniqueConstraint(
                fields=["school", "source", "source_id"],
                condition=Q(source_id__isnull=False),
                name="uq_comm_job_source",
            ),
            models.CheckConstraint(
                condition=Q(total_recipients__gte=1),
                name="ck_comm_job_has_recipients",
            ),
            models.CheckConstraint(
                condition=Q(status=MessageJobStatus.SCHEDULED, scheduled_for__isnull=False)
                | ~Q(status=MessageJobStatus.SCHEDULED),
                name="ck_comm_scheduled_has_time",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "scheduled_for"],
                name="idx_comm_job_schedule",
            ),
            models.Index(
                fields=["school", "source", "source_id"],
                name="idx_comm_job_source",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = " ".join(self.name.split())
        if self.template_id and self.school_id != self.template.school_id:
            raise ValueError("Message job school must match its template")
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if any(
                getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
            ):
                raise RuntimeError("Message audience and snapshot facts are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Message jobs cannot be deleted")


class MessageRecipient(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="message_recipients",
    )
    message_job = models.ForeignKey(
        MessageJob,
        on_delete=models.PROTECT,
        related_name="recipients",
    )
    guardian_id = models.UUIDField(null=True, blank=True)
    student_id = models.UUIDField(null=True, blank=True)
    invoice_id = models.UUIDField(null=True, blank=True)
    channel = models.CharField(max_length=16, choices=MessageChannel.choices)
    destination = models.CharField(max_length=320)
    destination_digest = models.CharField(max_length=64)
    recipient_name = models.CharField(max_length=200)
    template_context = models.JSONField(default=dict)
    snapshot_checksum = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communications_recipients"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_comm_recipient_id_school",
            ),
            models.UniqueConstraint(
                fields=["message_job", "destination_digest"],
                name="uq_comm_job_destination",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "message_job", "channel"],
                name="idx_comm_recipient_job",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Recipient snapshots are append-only")
        if self.message_job_id and self.school_id != self.message_job.school_id:
            raise ValueError("Recipient school must match its message job")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Recipient snapshots cannot be deleted")


class MessageDeliveryAttempt(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="message_delivery_attempts",
    )
    recipient = models.ForeignKey(
        MessageRecipient,
        on_delete=models.PROTECT,
        related_name="delivery_attempts",
    )
    attempt_number = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.QUEUED,
        db_index=True,
    )
    provider = models.CharField(max_length=32)
    provider_message_id = models.CharField(max_length=255, blank=True)
    failure_code = models.CharField(max_length=100, blank=True)
    failure_detail = models.CharField(max_length=500, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="message_delivery_attempts_requested",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    finalized_at = models.DateTimeField(null=True, blank=True)

    SOURCE_FIELDS = (
        "school_id",
        "recipient_id",
        "attempt_number",
        "provider",
        "requested_by_id",
        "created_at",
    )

    class Meta:
        db_table = "communications_delivery_attempts"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_comm_attempt_id_school",
            ),
            models.UniqueConstraint(
                fields=["recipient", "attempt_number"],
                name="uq_comm_recipient_attempt",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_message_id"],
                condition=~Q(provider_message_id=""),
                name="uq_comm_provider_message",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_comm_attempt_status",
            ),
            models.Index(
                fields=["provider", "provider_message_id"],
                name="idx_comm_provider_message",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.recipient_id and self.school_id != self.recipient.school_id:
            raise ValueError("Delivery attempt school must match its recipient")
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if any(
                getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
            ):
                raise RuntimeError("Delivery attempt identity is immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Delivery attempts cannot be deleted")


class MessageDeliveryEvent(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="message_delivery_events",
    )
    attempt = models.ForeignKey(
        MessageDeliveryAttempt,
        on_delete=models.PROTECT,
        related_name="events",
    )
    status = models.CharField(max_length=16, choices=DeliveryStatus.choices)
    provider = models.CharField(max_length=32)
    provider_event_id = models.CharField(max_length=255, blank=True)
    occurred_at = models.DateTimeField()
    failure_code = models.CharField(max_length=100, blank=True)
    detail = models.CharField(max_length=500, blank=True)
    event_metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communications_delivery_events"
        ordering = ("occurred_at", "created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_comm_delivery_event_id_school",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_event_id"],
                condition=~Q(provider_event_id=""),
                name="uq_comm_provider_event",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "attempt", "occurred_at"],
                name="idx_comm_delivery_history",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Delivery events are append-only")
        if self.attempt_id and self.school_id != self.attempt.school_id:
            raise ValueError("Delivery event school must match its attempt")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Delivery events cannot be deleted")


class SuppressionEvent(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="communication_suppression_events",
    )
    channel = models.CharField(max_length=16, choices=MessageChannel.choices)
    destination_digest = models.CharField(max_length=64)
    action = models.CharField(max_length=16, choices=SuppressionAction.choices)
    source = models.CharField(max_length=32, choices=SuppressionSource.choices)
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="communication_suppression_events",
    )
    provider_event_id = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communications_suppressions"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["provider_event_id"],
                condition=~Q(provider_event_id=""),
                name="uq_comm_suppression_provider_event",
            )
        ]
        indexes = [
            models.Index(
                fields=["school", "channel", "destination_digest", "created_at"],
                name="idx_comm_suppression_state",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Suppression events are append-only")
        self.reason = " ".join(self.reason.split())
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Suppression events cannot be deleted")
