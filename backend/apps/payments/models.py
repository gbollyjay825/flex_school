from __future__ import annotations

from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel, UUIDModel


class CheckoutStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    INITIALIZED = "initialized", "Initialized"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    EXPIRED = "expired", "Expired"


class PaymentSource(models.TextChoices):
    WEBHOOK = "webhook", "Webhook"
    VERIFICATION = "verification", "Verification"
    RECONCILIATION = "reconciliation", "Reconciliation"


class AllocationSource(models.TextChoices):
    CHECKOUT = "checkout", "Checkout"
    MANUAL = "manual", "Manual reconciliation"
    REVERSAL = "reversal", "Provider reversal"


class RefundStatus(models.TextChoices):
    REQUESTED = "requested", "Requested"
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    NEEDS_ATTENTION = "needs_attention", "Needs attention"
    FAILED = "failed", "Failed"
    PROCESSED = "processed", "Processed"


class ReceiptStatus(models.TextChoices):
    UPLOADED = "uploaded", "Uploaded"
    SCANNING = "scanning", "Scanning"
    INFECTED = "infected", "Infected"
    SCAN_FAILED = "scan_failed", "Scan failed"
    OCR_PENDING = "ocr_pending", "OCR pending"
    OCR_READY = "ocr_ready", "OCR ready"
    OCR_FAILED = "ocr_failed", "OCR failed"
    REVIEWED = "reviewed", "Reviewed"
    REJECTED = "rejected", "Rejected"


class ScanOutcome(models.TextChoices):
    CLEAN = "clean", "Clean"
    INFECTED = "infected", "Infected"
    ERROR = "error", "Error"


class ReceiptReviewDecision(models.TextChoices):
    ACCEPT = "accept", "Accept"
    REJECT = "reject", "Reject"


class ReconciliationCaseStatus(models.TextChoices):
    OPEN = "open", "Open"
    PARTIALLY_RESOLVED = "partially_resolved", "Partially resolved"
    RESOLVED = "resolved", "Resolved"
    ESCALATED = "escalated", "Escalated"


class ReconciliationDecisionKind(models.TextChoices):
    MATCH = "match", "Match"
    ESCALATE = "escalate", "Escalate"
    CLOSE = "close", "Close without allocation"


class CheckoutSession(TimeStampedUUIDModel):
    objects: models.Manager[CheckoutSession] = models.Manager()
    school_id: UUID
    invoice_id: UUID
    payment_link_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="payment_checkouts",
    )
    invoice = models.ForeignKey(
        "billing.Invoice",
        on_delete=models.PROTECT,
        related_name="payment_checkouts",
    )
    payment_link = models.ForeignKey(
        "billing.PublicPaymentLink",
        on_delete=models.PROTECT,
        related_name="payment_checkouts",
    )
    reference = models.CharField(max_length=100, unique=True)
    idempotency_key_digest = models.CharField(max_length=64)
    amount_kobo = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3, default="NGN", editable=False)
    recipient_email_digest = models.CharField(max_length=64)
    status = models.CharField(
        max_length=20,
        choices=CheckoutStatus.choices,
        default=CheckoutStatus.PENDING,
        db_index=True,
    )
    authorization_url = models.URLField(max_length=1000, blank=True)
    access_code = models.CharField(max_length=255, blank=True)
    initialized_at = models.DateTimeField(null=True, blank=True)
    succeeded_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=80, blank=True)

    SOURCE_FIELDS = (
        "school_id",
        "invoice_id",
        "payment_link_id",
        "reference",
        "idempotency_key_digest",
        "amount_kobo",
        "currency",
        "recipient_email_digest",
        "created_at",
    )

    class Meta:
        db_table = "payments_checkout_sessions"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_checkout_id_school",
            ),
            models.UniqueConstraint(
                fields=["payment_link", "idempotency_key_digest"],
                name="uq_pay_checkout_link_key",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gte=100),
                name="ck_pay_checkout_min_amount",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_pay_checkout_status",
            ),
            models.Index(
                fields=["invoice", "status"],
                name="idx_pay_checkout_invoice",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if any(
                getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
            ):
                raise RuntimeError("Checkout source facts are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Checkout sessions cannot be deleted")


class SubaccountReadinessSnapshot(UUIDModel):
    objects: models.Manager[SubaccountReadinessSnapshot] = models.Manager()
    school_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="payment_readiness_history",
    )
    provider_reference = models.CharField(max_length=120)
    provider_id = models.CharField(max_length=120)
    active = models.BooleanField()
    is_verified = models.BooleanField()
    currency = models.CharField(max_length=3)
    settlement_schedule = models.CharField(max_length=64, blank=True)
    settlement_ready = models.BooleanField()
    response_digest = models.CharField(max_length=64)
    checked_at = models.DateTimeField()

    class Meta:
        db_table = "payments_subaccount_snapshots"
        ordering = ("-checked_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_subacct_id_school",
            ),
            models.UniqueConstraint(
                fields=["school", "provider_reference", "response_digest"],
                name="uq_pay_subacct_snapshot",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "checked_at"],
                name="idx_pay_subacct_checked",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Subaccount readiness history is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Subaccount readiness history cannot be deleted")


class SchoolPaymentAccount(TimeStampedUUIDModel):
    objects: models.Manager[SchoolPaymentAccount] = models.Manager()
    school_id: UUID
    linked_by_id: UUID

    school = models.OneToOneField(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="verified_payment_account",
    )
    provider = models.CharField(max_length=32, default="paystack", editable=False)
    provider_reference = models.CharField(max_length=120, unique=True)
    provider_id = models.CharField(max_length=120)
    active = models.BooleanField()
    is_verified = models.BooleanField()
    currency = models.CharField(max_length=3)
    settlement_schedule = models.CharField(max_length=64, blank=True)
    response_digest = models.CharField(max_length=64)
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_accounts_linked",
    )

    SOURCE_FIELDS = (
        "school_id",
        "provider",
        "provider_reference",
        "provider_id",
        "linked_by_id",
        "created_at",
    )

    class Meta:
        db_table = "payments_school_accounts"
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_account_id_school",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if any(
                getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
            ):
                raise RuntimeError("Payment-account identity is immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Linked payment accounts cannot be deleted")


class CheckoutStatusEvent(UUIDModel):
    objects: models.Manager[CheckoutStatusEvent] = models.Manager()
    school_id: UUID
    checkout_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="checkout_status_events",
    )
    checkout = models.ForeignKey(
        CheckoutSession,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    previous_status = models.CharField(max_length=20, choices=CheckoutStatus.choices)
    current_status = models.CharField(max_length=20, choices=CheckoutStatus.choices)
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_checkout_status_events"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_checkout_event_school",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Checkout status history is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Checkout status history cannot be deleted")


class Payment(UUIDModel):
    objects: models.Manager[Payment] = models.Manager()
    school_id: UUID
    refund_requests: models.Manager[RefundRequest]
    allocations: models.Manager[PaymentAllocation]

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="payments",
    )
    provider = models.CharField(max_length=32, default="paystack", editable=False)
    provider_transaction_id = models.PositiveBigIntegerField()
    reference = models.CharField(max_length=100)
    amount_kobo = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3, default="NGN", editable=False)
    paid_at = models.DateTimeField()
    channel = models.CharField(max_length=40, blank=True)
    customer_code_digest = models.CharField(max_length=64, blank=True)
    source = models.CharField(max_length=20, choices=PaymentSource.choices)
    provider_event_id = models.CharField(max_length=255, blank=True)
    response_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_payments"
        ordering = ("-paid_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_payment_id_school",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_transaction_id"],
                name="uq_pay_provider_transaction",
            ),
            models.UniqueConstraint(
                fields=["provider", "reference"],
                name="uq_pay_provider_reference",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_pay_payment_amount",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "paid_at"],
                name="idx_pay_payment_school_paid",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Payments are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Payments cannot be deleted")


class ReconciliationCase(TimeStampedUUIDModel):
    objects: models.Manager[ReconciliationCase] = models.Manager()
    school_id: UUID
    payment_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="reconciliation_cases",
    )
    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="reconciliation_cases",
    )
    reason_code = models.CharField(max_length=80)
    amount_kobo = models.PositiveBigIntegerField()
    detail = models.CharField(max_length=500, blank=True)
    status = models.CharField(
        max_length=24,
        choices=ReconciliationCaseStatus.choices,
        default=ReconciliationCaseStatus.OPEN,
        db_index=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    SOURCE_FIELDS = (
        "school_id",
        "payment_id",
        "reason_code",
        "amount_kobo",
        "detail",
        "created_at",
    )

    class Meta:
        db_table = "payments_reconciliation_cases"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_recon_id_school",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_pay_recon_amount",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_pay_recon_status",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if any(
                getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
            ):
                raise RuntimeError("Reconciliation case source facts are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Reconciliation cases cannot be deleted")


class PaymentAllocation(UUIDModel):
    objects: models.Manager[PaymentAllocation] = models.Manager()
    school_id: UUID
    payment_id: UUID
    invoice_id: UUID
    reconciliation_case_id: UUID | None

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="payment_allocations",
    )
    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="allocations",
    )
    invoice = models.ForeignKey(
        "billing.Invoice",
        on_delete=models.PROTECT,
        related_name="payment_allocations",
    )
    reconciliation_case = models.ForeignKey(
        ReconciliationCase,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="allocations",
    )
    amount_kobo = models.PositiveBigIntegerField()
    source = models.CharField(max_length=20, choices=AllocationSource.choices)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payment_allocations_created",
    )
    idempotency_key_digest = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_allocations"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_allocation_id_school",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_pay_allocation_amount",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "payment", "created_at"],
                name="idx_pay_alloc_payment",
            ),
            models.Index(
                fields=["school", "invoice", "created_at"],
                name="idx_pay_alloc_invoice",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Payment allocations are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Payment allocations cannot be deleted")


class PaymentAllocationReversal(UUIDModel):
    objects: models.Manager[PaymentAllocationReversal] = models.Manager()
    school_id: UUID
    allocation_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="allocation_reversals",
    )
    allocation = models.ForeignKey(
        PaymentAllocation,
        on_delete=models.PROTECT,
        related_name="reversals",
    )
    amount_kobo = models.PositiveBigIntegerField()
    reason = models.TextField()
    source = models.CharField(max_length=20, choices=AllocationSource.choices)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="allocation_reversals_created",
    )
    provider_event_id = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_allocation_reversals"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_alloc_rev_id_school",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_pay_alloc_rev_amount",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "allocation", "created_at"],
                name="idx_pay_alloc_rev_alloc",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Allocation reversals are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Allocation reversals cannot be deleted")


class PaymentReversal(UUIDModel):
    objects: models.Manager[PaymentReversal] = models.Manager()
    school_id: UUID
    payment_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="payment_reversals",
    )
    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="reversals",
    )
    amount_kobo = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=500)
    provider_event_id = models.CharField(max_length=255, unique=True)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_payment_reversals"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_payment_rev_id_school",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_pay_payment_rev_amount",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Payment reversals are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Payment reversals cannot be deleted")


class RefundRequest(UUIDModel):
    objects: models.Manager[RefundRequest] = models.Manager()
    school_id: UUID
    payment_id: UUID
    status_history: models.Manager[RefundStatusEvent]

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="refund_requests",
    )
    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="refund_requests",
    )
    amount_kobo = models.PositiveBigIntegerField()
    reason = models.TextField()
    operation_reference = models.CharField(max_length=100, unique=True)
    idempotency_key_digest = models.CharField(max_length=64)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="refund_requests_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_refund_requests"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_refund_req_id_school",
            ),
            models.UniqueConstraint(
                fields=["school", "idempotency_key_digest"],
                name="uq_pay_refund_req_key",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__gt=0),
                name="ck_pay_refund_req_amount",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Refund requests are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Refund requests cannot be deleted")


class RefundStatusEvent(UUIDModel):
    objects: models.Manager[RefundStatusEvent] = models.Manager()
    school_id: UUID
    refund_request_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="refund_status_events",
    )
    refund_request = models.ForeignKey(
        RefundRequest,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    status = models.CharField(max_length=24, choices=RefundStatus.choices)
    provider_refund_id = models.PositiveBigIntegerField(null=True, blank=True)
    provider_event_id = models.CharField(max_length=255, blank=True)
    response_digest = models.CharField(max_length=64, blank=True)
    failure_code = models.CharField(max_length=80, blank=True)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_refund_status_events"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_refund_event_id_school",
            ),
            models.UniqueConstraint(
                fields=["refund_request", "status", "provider_event_id"],
                name="uq_pay_refund_status_event",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_pay_refund_status",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Refund status events are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Refund status events cannot be deleted")


class ReceiptUpload(TimeStampedUUIDModel):
    objects: models.Manager[ReceiptUpload] = models.Manager()
    school_id: UUID
    uploaded_by_id: UUID
    scan_history: models.Manager[ReceiptScanEvent]
    ocr_suggestions: models.Manager[ReceiptOCRSuggestion]
    reviews: models.Manager[ReceiptReview]

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="receipt_uploads",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="receipt_uploads",
    )
    storage_key = models.CharField(max_length=500, unique=True)
    storage_version_id = models.CharField(max_length=255, blank=True)
    filename_digest = models.CharField(max_length=64)
    checksum_sha256 = models.CharField(max_length=64)
    byte_size = models.PositiveBigIntegerField()
    content_type = models.CharField(max_length=100)
    status = models.CharField(
        max_length=24,
        choices=ReceiptStatus.choices,
        default=ReceiptStatus.UPLOADED,
        db_index=True,
    )
    last_error_code = models.CharField(max_length=80, blank=True)

    SOURCE_FIELDS = (
        "school_id",
        "uploaded_by_id",
        "storage_key",
        "storage_version_id",
        "filename_digest",
        "checksum_sha256",
        "byte_size",
        "content_type",
        "created_at",
    )

    class Meta:
        db_table = "payments_receipt_uploads"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_receipt_id_school",
            ),
            models.UniqueConstraint(
                fields=["school", "checksum_sha256"],
                name="uq_pay_receipt_checksum",
            ),
            models.CheckConstraint(
                condition=Q(byte_size__gt=0),
                name="ck_pay_receipt_size",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_pay_receipt_status",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            original = type(self).objects.get(id=self.id)
            if any(
                getattr(original, field) != getattr(self, field) for field in self.SOURCE_FIELDS
            ):
                raise RuntimeError("Receipt source facts are immutable")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Receipt uploads cannot be deleted")


class ReceiptScanEvent(UUIDModel):
    objects: models.Manager[ReceiptScanEvent] = models.Manager()
    school_id: UUID
    receipt_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="receipt_scan_events",
    )
    receipt = models.ForeignKey(
        ReceiptUpload,
        on_delete=models.PROTECT,
        related_name="scan_history",
    )
    outcome = models.CharField(max_length=16, choices=ScanOutcome.choices)
    scanner = models.CharField(max_length=64)
    signature_version = models.CharField(max_length=120, blank=True)
    detail_code = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_receipt_scan_events"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_scan_event_id_school",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Receipt scan events are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Receipt scan events cannot be deleted")


class ReceiptOCRSuggestion(UUIDModel):
    objects: models.Manager[ReceiptOCRSuggestion] = models.Manager()
    school_id: UUID
    receipt_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="receipt_ocr_suggestions",
    )
    receipt = models.ForeignKey(
        ReceiptUpload,
        on_delete=models.PROTECT,
        related_name="ocr_suggestions",
    )
    provider = models.CharField(max_length=32, default="google_vision", editable=False)
    amount_kobo = models.PositiveBigIntegerField(null=True, blank=True)
    transaction_reference = models.CharField(max_length=160, blank=True)
    transaction_date = models.DateField(null=True, blank=True)
    confidence = models.FloatField(null=True, blank=True)
    extracted_fields = models.JSONField(default=dict)
    raw_text_digest = models.CharField(max_length=64)
    response_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_receipt_ocr_suggestions"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_ocr_id_school",
            ),
            models.UniqueConstraint(
                fields=["receipt", "response_digest"],
                name="uq_pay_ocr_response",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__isnull=True) | Q(amount_kobo__gt=0),
                name="ck_pay_ocr_amount",
            ),
            models.CheckConstraint(
                condition=Q(confidence__isnull=True)
                | Q(confidence__gte=0.0) & Q(confidence__lte=1.0),
                name="ck_pay_ocr_confidence",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("OCR suggestions are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("OCR suggestions cannot be deleted")


class ReceiptReview(UUIDModel):
    objects: models.Manager[ReceiptReview] = models.Manager()
    school_id: UUID
    receipt_id: UUID
    suggestion_id: UUID | None

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="receipt_reviews",
    )
    receipt = models.ForeignKey(
        ReceiptUpload,
        on_delete=models.PROTECT,
        related_name="reviews",
    )
    suggestion = models.ForeignKey(
        ReceiptOCRSuggestion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviews",
    )
    decision = models.CharField(max_length=16, choices=ReceiptReviewDecision.choices)
    confirmed_amount_kobo = models.PositiveBigIntegerField(null=True, blank=True)
    confirmed_reference = models.CharField(max_length=160, blank=True)
    confirmed_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="receipt_reviews",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_receipt_reviews"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_review_id_school",
            ),
            models.CheckConstraint(
                condition=Q(confirmed_amount_kobo__isnull=True) | Q(confirmed_amount_kobo__gt=0),
                name="ck_pay_review_amount",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Receipt reviews are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Receipt reviews cannot be deleted")


class ReconciliationDecision(UUIDModel):
    objects: models.Manager[ReconciliationDecision] = models.Manager()
    school_id: UUID
    reconciliation_case_id: UUID
    invoice_id: UUID | None
    allocation_id: UUID | None

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="reconciliation_decisions",
    )
    reconciliation_case = models.ForeignKey(
        ReconciliationCase,
        on_delete=models.PROTECT,
        related_name="decisions",
    )
    kind = models.CharField(max_length=16, choices=ReconciliationDecisionKind.choices)
    invoice = models.ForeignKey(
        "billing.Invoice",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reconciliation_decisions",
    )
    allocation = models.ForeignKey(
        PaymentAllocation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reconciliation_decisions",
    )
    amount_kobo = models.PositiveBigIntegerField(null=True, blank=True)
    reason = models.TextField()
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reconciliation_decisions",
    )
    idempotency_key_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_reconciliation_decisions"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_recon_dec_id_school",
            ),
            models.UniqueConstraint(
                fields=["reconciliation_case", "idempotency_key_digest"],
                name="uq_pay_recon_decision_key",
            ),
            models.CheckConstraint(
                condition=Q(amount_kobo__isnull=True) | Q(amount_kobo__gt=0),
                name="ck_pay_recon_dec_amount",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Reconciliation decisions are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Reconciliation decisions cannot be deleted")


class SettlementSnapshot(UUIDModel):
    objects: models.Manager[SettlementSnapshot] = models.Manager()
    school_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="settlement_snapshots",
    )
    provider = models.CharField(max_length=32, default="paystack", editable=False)
    provider_settlement_id = models.PositiveBigIntegerField()
    provider_subaccount = models.CharField(max_length=120)
    status = models.CharField(max_length=32)
    currency = models.CharField(max_length=3, default="NGN", editable=False)
    amount_kobo = models.BigIntegerField()
    fees_kobo = models.BigIntegerField(default=0)
    transaction_count = models.PositiveIntegerField(default=0)
    settlement_date = models.DateTimeField(null=True, blank=True)
    response_digest = models.CharField(max_length=64)
    captured_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_settlement_snapshots"
        ordering = ("-captured_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_settle_id_school",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_settlement_id", "response_digest"],
                name="uq_pay_settle_snapshot",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "captured_at"],
                name="idx_pay_settle_school",
            ),
            models.Index(
                fields=["provider", "provider_settlement_id"],
                name="idx_pay_settle_provider",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Settlement snapshots are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Settlement snapshots cannot be deleted")


class SettlementTransaction(UUIDModel):
    objects: models.Manager[SettlementTransaction] = models.Manager()
    school_id: UUID
    settlement_id: UUID

    school = models.ForeignKey(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="settlement_transactions",
    )
    settlement = models.ForeignKey(
        SettlementSnapshot,
        on_delete=models.PROTECT,
        related_name="transactions",
    )
    provider_transaction_id = models.PositiveBigIntegerField()
    reference = models.CharField(max_length=100)
    gross_amount_kobo = models.BigIntegerField()
    fees_kobo = models.BigIntegerField(default=0)
    net_amount_kobo = models.BigIntegerField()
    paid_at = models.DateTimeField(null=True, blank=True)
    response_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments_settlement_transactions"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_settle_tx_id_school",
            ),
            models.UniqueConstraint(
                fields=["settlement", "provider_transaction_id"],
                name="uq_pay_settle_transaction",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "reference"],
                name="idx_pay_settle_tx_ref",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Settlement transactions are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Settlement transactions cannot be deleted")


class ProviderReconciliationCursor(TimeStampedUUIDModel):
    objects: models.Manager[ProviderReconciliationCursor] = models.Manager()
    school_id: UUID

    school = models.OneToOneField(
        "identity.School",
        on_delete=models.PROTECT,
        related_name="payment_reconciliation_cursor",
    )
    provider = models.CharField(max_length=32, default="paystack", editable=False)
    reconciled_through = models.DateTimeField()
    last_provider_transaction_id = models.PositiveBigIntegerField(null=True, blank=True)
    last_run_started_at = models.DateTimeField()
    last_run_completed_at = models.DateTimeField()
    last_processed_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "payments_reconciliation_cursors"
        constraints = [
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_pay_cursor_id_school",
            )
        ]

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Reconciliation cursors cannot be deleted")
