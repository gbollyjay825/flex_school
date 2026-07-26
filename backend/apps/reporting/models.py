from __future__ import annotations

from typing import Any

from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class ReportType(models.TextChoices):
    STUDENTS = "students", "Students"
    INVOICES = "invoices", "Invoices"
    AUDIT = "audit", "Audit"


class ReportFormat(models.TextChoices):
    CSV = "csv", "CSV"


class ReportStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    EXPIRED = "expired", "Expired"


class ReportExport(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="report_exports",
    )
    report_type = models.CharField(max_length=32, choices=ReportType.choices)
    format = models.CharField(
        max_length=8,
        choices=ReportFormat.choices,
        default=ReportFormat.CSV,
    )
    filters = models.JSONField(default=dict, blank=True)
    snapshot_at = models.DateTimeField()
    status = models.CharField(
        max_length=20,
        choices=ReportStatus.choices,
        default=ReportStatus.QUEUED,
        db_index=True,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="report_exports_requested",
    )
    outbox_event_id = models.UUIDField(null=True, blank=True, unique=True)
    object_key = models.CharField(max_length=500, blank=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.PositiveBigIntegerField(default=0)
    row_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    purged_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=80, blank=True)
    failure_message = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = "reporting_exports"
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(size_bytes__gte=0),
                name="ck_report_export_size_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(row_count__gte=0),
                name="ck_report_export_rows_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_report_school_status",
            ),
            models.Index(
                fields=["status", "expires_at"],
                name="idx_report_export_expiry",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.purged_at is not None and self.status != ReportStatus.EXPIRED:
            raise RuntimeError("Only expired report exports can be marked purged")
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            immutable = (
                "school_id",
                "report_type",
                "format",
                "filters",
                "snapshot_at",
                "requested_by_id",
                "outbox_event_id",
                "expires_at",
            )
            if any(getattr(original, field) != getattr(self, field) for field in immutable):
                raise RuntimeError("Report export request facts are immutable")
            if original.status == ReportStatus.COMPLETED:
                raise RuntimeError("Completed report exports are immutable")
            if original.status == ReportStatus.EXPIRED:
                raise RuntimeError("Expired report exports are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Report export history cannot be deleted")
