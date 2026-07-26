from __future__ import annotations

import uuid
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel, UUIDModel


class FeeScheduleStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PUBLISHED = "published", "Published"
    ARCHIVED = "archived", "Archived"


class FeeScheduleScope(models.TextChoices):
    SCHOOL = "school", "School"
    CLASS = "class", "Class"
    STUDENT = "student", "Student"


class InvoiceBatchStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PREVIEWED = "previewed", "Previewed"
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    COMPLETED = "completed", "Completed"
    PARTIAL_FAILURE = "partial_failure", "Partial failure"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class BatchRecipientStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    ISSUED = "issued", "Issued"
    FAILED = "failed", "Failed"


class BatchRunKind(models.TextChoices):
    ISSUE = "issue", "Issue"
    RETRY = "retry", "Retry"


class BatchRunStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    COMPLETED = "completed", "Completed"
    PARTIAL_FAILURE = "partial_failure", "Partial failure"
    FAILED = "failed", "Failed"


class InvoiceState(models.TextChoices):
    DRAFT = "draft", "Draft"
    ISSUED = "issued", "Issued"
    PART_PAID = "part_paid", "Part paid"
    PAID = "paid", "Paid"
    OVERDUE = "overdue", "Overdue"
    VOID = "void", "Void"
    DELIVERY_FAILED = "delivery_failed", "Delivery failed"


class AdjustmentKind(models.TextChoices):
    DEBIT = "debit", "Debit"
    CREDIT = "credit", "Credit"


class DeliveryChannel(models.TextChoices):
    EMAIL = "email", "Email"
    WHATSAPP = "whatsapp", "WhatsApp"


class DeliveryStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    SENT = "sent", "Sent"
    DELIVERED = "delivered", "Delivered"
    FAILED = "failed", "Failed"


class BillingDocumentType(models.TextChoices):
    INVOICE = "invoice", "Invoice"
    STATEMENT = "statement", "Statement"
    RECEIPT = "receipt", "Receipt"


class PublicLinkAccessOutcome(models.TextChoices):
    VIEWED = "viewed", "Viewed"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"
    NOT_PAYABLE = "not_payable", "Not payable"


class FeeSchedule(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="fee_schedules",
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
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    scope = models.CharField(
        max_length=20,
        choices=FeeScheduleScope.choices,
        default=FeeScheduleScope.SCHOOL,
    )
    target_id = models.UUIDField(null=True, blank=True)
    academic_year_id = models.UUIDField(null=True, blank=True)
    term_id = models.UUIDField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="NGN", editable=False)
    status = models.CharField(
        max_length=20,
        choices=FeeScheduleStatus.choices,
        default=FeeScheduleStatus.DRAFT,
        db_index=True,
    )
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="fee_schedules_published",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="fee_schedules_created",
    )

    class Meta:
        db_table = "billing_fee_schedules"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "family_id", "version"],
                name="uq_fee_schedule_family_version",
            ),
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_fee_schedule_id_school",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_fee_schedule_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(scope=FeeScheduleScope.SCHOOL, target_id__isnull=True)
                    | Q(scope__in=[FeeScheduleScope.CLASS, FeeScheduleScope.STUDENT])
                    & Q(target_id__isnull=False)
                ),
                name="ck_fee_schedule_scope_target",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True)
                | Q(effective_from__isnull=True)
                | Q(effective_to__gte=models.F("effective_from")),
                name="ck_fee_schedule_effective_dates",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_fee_schedule_school_status",
            ),
            models.Index(
                fields=["school", "family_id", "version"],
                name="idx_fee_schedule_family",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = self.name.strip()
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if original.status != FeeScheduleStatus.DRAFT:
                raise RuntimeError("Published fee schedules are immutable; create a new version")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.status != FeeScheduleStatus.DRAFT:
            raise RuntimeError("Published fee schedules cannot be deleted")
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"


class FeeScheduleItem(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="fee_schedule_items",
    )
    schedule = models.ForeignKey(
        FeeSchedule,
        on_delete=models.PROTECT,
        related_name="items",
    )
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    amount_kobo = models.PositiveBigIntegerField()
    mandatory = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "billing_fee_schedule_items"
        ordering = ("sort_order", "code", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["schedule", "code"],
                name="uq_fee_schedule_item_code",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_fee_schedule_item_amount_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "schedule"],
                name="idx_fee_item_school_schedule",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.code = self.code.strip().lower()
        self.name = self.name.strip()
        if self.schedule_id and self.school_id != self.schedule.school_id:
            raise ValueError("Fee item school must match its schedule")
        if self.schedule_id and self.schedule.status != FeeScheduleStatus.DRAFT:
            raise RuntimeError("Published fee schedule items are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.schedule.status != FeeScheduleStatus.DRAFT:
            raise RuntimeError("Published fee schedule items cannot be deleted")
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.schedule_id}:{self.code}"


class InvoiceBatch(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_batches",
    )
    fee_schedule = models.ForeignKey(
        FeeSchedule,
        on_delete=models.PROTECT,
        related_name="invoice_batches",
    )
    name = models.CharField(max_length=200)
    due_date = models.DateField()
    notes = models.TextField(blank=True)
    currency = models.CharField(max_length=3, default="NGN", editable=False)
    status = models.CharField(
        max_length=24,
        choices=InvoiceBatchStatus.choices,
        default=InvoiceBatchStatus.DRAFT,
        db_index=True,
    )
    fee_schedule_version = models.PositiveIntegerField()
    fee_snapshot = models.JSONField(default=list)
    fee_snapshot_checksum = models.CharField(max_length=64, blank=True)
    subtotal_kobo = models.PositiveBigIntegerField(default=0)
    recipient_snapshot_checksum = models.CharField(max_length=64, blank=True)
    total_recipients = models.PositiveIntegerField(default=0)
    processed_recipients = models.PositiveIntegerField(default=0)
    issued_recipients = models.PositiveIntegerField(default=0)
    failed_recipients = models.PositiveIntegerField(default=0)
    previewed_at = models.DateTimeField(null=True, blank=True)
    queued_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="invoice_batches_created",
    )

    class Meta:
        db_table = "billing_invoice_batches"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_invoice_batch_id_school",
            ),
            models.CheckConstraint(
                condition=Q(subtotal_kobo__gte=0),
                name="ck_invoice_batch_subtotal_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(processed_recipients__lte=models.F("total_recipients")),
                name="ck_invoice_batch_processed_total",
            ),
            models.CheckConstraint(
                condition=Q(issued_recipients__lte=models.F("total_recipients")),
                name="ck_invoice_batch_issued_total",
            ),
            models.CheckConstraint(
                condition=Q(failed_recipients__lte=models.F("total_recipients")),
                name="ck_invoice_batch_failed_total",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_inv_batch_school_status",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = self.name.strip()
        if self.fee_schedule_id and self.school_id != self.fee_schedule.school_id:
            raise ValueError("Invoice batch school must match its fee schedule")
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class InvoiceBatchRun(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_batch_runs",
    )
    batch = models.ForeignKey(
        InvoiceBatch,
        on_delete=models.PROTECT,
        related_name="runs",
    )
    kind = models.CharField(max_length=16, choices=BatchRunKind.choices)
    status = models.CharField(
        max_length=24,
        choices=BatchRunStatus.choices,
        default=BatchRunStatus.QUEUED,
        db_index=True,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="invoice_batch_runs_requested",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=100, blank=True)

    class Meta:
        db_table = "billing_invoice_batch_runs"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_batch_run_school_status",
            )
        ]


class InvoiceBatchRecipient(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_batch_recipients",
    )
    batch = models.ForeignKey(
        InvoiceBatch,
        on_delete=models.PROTECT,
        related_name="recipients",
    )
    student_id = models.UUIDField()
    recipient_snapshot = models.JSONField()
    recipient_snapshot_checksum = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16,
        choices=BatchRecipientStatus.choices,
        default=BatchRecipientStatus.PENDING,
        db_index=True,
    )
    attempt_count = models.PositiveSmallIntegerField(default=0)
    error_code = models.CharField(max_length=100, blank=True)
    error_message = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = "billing_invoice_batch_recipients"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_batch_recipient_id_school",
            ),
            models.UniqueConstraint(
                fields=["batch", "student_id"],
                name="uq_invoice_batch_student",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "batch", "status"],
                name="idx_batch_recipient_status",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.batch_id and self.school_id != self.batch.school_id:
            raise ValueError("Batch recipient school must match its batch")
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if original.recipient_snapshot != self.recipient_snapshot:
                raise RuntimeError("Invoice recipient snapshots are immutable")
            if original.student_id != self.student_id or original.batch_id != self.batch_id:
                raise RuntimeError("Invoice batch recipient identity is immutable")
        super().save(*args, **kwargs)


class SchoolInvoiceSequence(models.Model):
    school = models.OneToOneField(
        "identity.School",
        on_delete=models.PROTECT,
        primary_key=True,
        related_name="invoice_sequence",
    )
    next_value = models.PositiveBigIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "billing_school_invoice_sequences"

    def __str__(self) -> str:
        return f"{self.school_id}:{self.next_value}"


class Invoice(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    batch = models.ForeignKey(
        InvoiceBatch,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    batch_recipient = models.OneToOneField(
        InvoiceBatchRecipient,
        on_delete=models.PROTECT,
        related_name="invoice",
    )
    invoice_number = models.CharField(max_length=64)
    student_id = models.UUIDField(db_index=True)
    recipient_snapshot = models.JSONField()
    recipient_snapshot_checksum = models.CharField(max_length=64)
    fee_schedule_id_snapshot = models.UUIDField()
    fee_schedule_version = models.PositiveIntegerField()
    fee_snapshot = models.JSONField()
    fee_snapshot_checksum = models.CharField(max_length=64)
    currency = models.CharField(max_length=3, default="NGN", editable=False)
    original_amount_kobo = models.PositiveBigIntegerField()
    adjustment_total_kobo = models.BigIntegerField(default=0)
    paid_amount_kobo = models.PositiveBigIntegerField(default=0)
    balance_kobo = models.PositiveBigIntegerField()
    due_date = models.DateField()
    notes_snapshot = models.TextField(blank=True)
    state = models.CharField(
        max_length=24,
        choices=InvoiceState.choices,
        default=InvoiceState.DRAFT,
        db_index=True,
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)

    IMMUTABLE_AFTER_ISSUE = (
        "school_id",
        "batch_id",
        "batch_recipient_id",
        "invoice_number",
        "student_id",
        "recipient_snapshot",
        "recipient_snapshot_checksum",
        "fee_schedule_id_snapshot",
        "fee_schedule_version",
        "fee_snapshot",
        "fee_snapshot_checksum",
        "currency",
        "original_amount_kobo",
        "due_date",
        "notes_snapshot",
        "issued_at",
    )

    class Meta:
        db_table = "billing_invoices"
        ordering = ("-issued_at", "-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_invoice_id_school",
            ),
            models.UniqueConstraint(
                fields=["school", "invoice_number"],
                name="uq_invoice_school_number",
            ),
            models.CheckConstraint(
                condition=Q(original_amount_kobo__gt=0),
                name="ck_invoice_original_amount_positive",
            ),
            models.CheckConstraint(
                condition=Q(paid_amount_kobo__gte=0),
                name="ck_invoice_paid_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(balance_kobo__gte=0),
                name="ck_invoice_balance_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "state", "due_date"],
                name="idx_invoice_school_state_due",
            ),
            models.Index(
                fields=["school", "student_id", "issued_at"],
                name="idx_invoice_student_issued",
            ),
        ]

    @property
    def total_amount_kobo(self) -> int:
        return self.original_amount_kobo + self.adjustment_total_kobo

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.batch_id and self.school_id != self.batch.school_id:
            raise ValueError("Invoice school must match its batch")
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if original.issued_at is not None:
                for field in self.IMMUTABLE_AFTER_ISSUE:
                    if getattr(original, field) != getattr(self, field):
                        raise RuntimeError("Issued invoice facts and snapshots are immutable")
        expected_balance = (
            0 if self.state == InvoiceState.VOID else self.total_amount_kobo - self.paid_amount_kobo
        )
        if self.total_amount_kobo < 0 or expected_balance < 0:
            raise ValueError("Invoice financial projection is invalid")
        if self.balance_kobo != expected_balance:
            raise ValueError("Invoice balance does not match its immutable facts")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.issued_at is not None:
            raise RuntimeError("Issued invoices cannot be deleted")
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return self.invoice_number


class InvoiceAdjustment(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_adjustments",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="adjustments",
    )
    kind = models.CharField(max_length=16, choices=AdjustmentKind.choices)
    amount_kobo = models.PositiveBigIntegerField()
    signed_amount_kobo = models.BigIntegerField()
    reason = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="invoice_adjustments_created",
    )
    resulting_balance_kobo = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_invoice_adjustments"
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_invoice_adjustment_amount_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "invoice", "created_at"],
                name="idx_invoice_adjustment_invoice",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Invoice adjustments are append-only")
        expected = self.amount_kobo if self.kind == AdjustmentKind.DEBIT else -self.amount_kobo
        if self.signed_amount_kobo != expected:
            raise ValueError("Adjustment sign does not match its kind")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Invoice adjustments cannot be deleted")


class InvoiceVoidEvent(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_void_events",
    )
    invoice = models.OneToOneField(
        Invoice,
        on_delete=models.PROTECT,
        related_name="void_event",
    )
    reason = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="invoice_void_events_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_invoice_void_events"
        ordering = ("created_at", "id")

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Invoice void events are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Invoice void events cannot be deleted")


class InvoiceStateEvent(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_state_events",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="state_history",
    )
    previous_state = models.CharField(max_length=24, choices=InvoiceState.choices)
    current_state = models.CharField(max_length=24, choices=InvoiceState.choices)
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invoice_state_events_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_invoice_state_events"
        ordering = ("created_at", "id")
        indexes = [
            models.Index(
                fields=["school", "invoice", "created_at"],
                name="idx_invoice_state_history",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Invoice state history is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Invoice state history cannot be deleted")


class InvoiceDeliveryEvent(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="invoice_delivery_events",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="delivery_history",
    )
    channel = models.CharField(max_length=16, choices=DeliveryChannel.choices)
    status = models.CharField(max_length=16, choices=DeliveryStatus.choices)
    attempt_number = models.PositiveSmallIntegerField()
    provider_message_id = models.CharField(max_length=255, blank=True)
    failure_code = models.CharField(max_length=100, blank=True)
    detail = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_invoice_delivery_events"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "channel", "attempt_number", "status"],
                name="uq_invoice_delivery_status",
            )
        ]
        indexes = [
            models.Index(
                fields=["school", "invoice", "created_at"],
                name="idx_invoice_delivery_history",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Invoice delivery history is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Invoice delivery history cannot be deleted")


class BillingDocument(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="billing_documents",
    )
    document_type = models.CharField(max_length=16, choices=BillingDocumentType.choices)
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="documents",
    )
    student_id = models.UUIDField(null=True, blank=True)
    payment_id = models.UUIDField(null=True, blank=True)
    storage_key = models.CharField(max_length=500, unique=True)
    checksum_sha256 = models.CharField(max_length=64)
    byte_size = models.PositiveBigIntegerField()
    content_type = models.CharField(max_length=100, default="application/pdf")
    source_snapshot = models.JSONField()
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="billing_documents_generated",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_documents"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "document_type"],
                condition=Q(
                    invoice__isnull=False,
                    document_type=BillingDocumentType.INVOICE,
                ),
                name="uq_invoice_immutable_pdf",
            ),
            models.UniqueConstraint(
                fields=["payment_id", "document_type"],
                condition=Q(
                    payment_id__isnull=False,
                    document_type=BillingDocumentType.RECEIPT,
                ),
                name="uq_payment_immutable_receipt",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "document_type", "created_at"],
                name="idx_bill_doc_school_type",
            ),
            models.Index(
                fields=["school", "student_id", "created_at"],
                name="idx_billing_document_student",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Billing documents are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Billing documents cannot be deleted")


class PublicPaymentLink(TimeStampedUUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="public_payment_links",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="public_payment_links",
    )
    token_digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_reason = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="public_payment_links_created",
    )
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="public_payment_links_revoked",
    )

    class Meta:
        db_table = "billing_public_payment_links"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_payment_link_id_school",
            )
        ]
        indexes = [
            models.Index(
                fields=["school", "invoice", "expires_at"],
                name="idx_paylink_invoice_expiry",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            immutable = ("school_id", "invoice_id", "token_digest", "expires_at", "created_by_id")
            if any(getattr(original, field) != getattr(self, field) for field in immutable):
                raise RuntimeError("Public payment link identity is immutable")
            if original.revoked_at is not None:
                raise RuntimeError("Revoked public payment links are immutable")
            if self.revoked_at is None or not self.revocation_reason.strip():
                raise RuntimeError("Public payment links only support a reasoned revocation")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Public payment links cannot be deleted")

    def __str__(self) -> str:
        return str(self.id)


class PublicPaymentLinkAccess(UUIDModel):
    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="public_payment_link_accesses",
    )
    payment_link = models.ForeignKey(
        PublicPaymentLink,
        on_delete=models.PROTECT,
        related_name="access_history",
    )
    outcome = models.CharField(max_length=20, choices=PublicLinkAccessOutcome.choices)
    request_id = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_public_payment_link_accesses"
        ordering = ("created_at", "id")
        indexes = [
            models.Index(
                fields=["school", "payment_link", "created_at"],
                name="idx_paylink_access_history",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Public payment link access history is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Public payment link access history cannot be deleted")
