from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.payments.financials import allocation_active_amount, payment_capacity
from apps.payments.models import (
    CheckoutSession,
    Payment,
    PaymentAllocation,
    PaymentAllocationReversal,
    ReceiptOCRSuggestion,
    ReceiptReview,
    ReceiptReviewDecision,
    ReceiptScanEvent,
    ReceiptUpload,
    ReconciliationCase,
    ReconciliationDecision,
    ReconciliationDecisionKind,
    RefundRequest,
    SettlementSnapshot,
    SettlementTransaction,
    SubaccountReadinessSnapshot,
)


class StrictSerializer(serializers.Serializer[Any]):
    def to_internal_value(self, data: Any) -> Any:
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError(
                    {"unknown_fields": [f"Unsupported field: {field}" for field in unknown]}
                )
        return super().to_internal_value(data)


class PublicCheckoutSerializer(serializers.ModelSerializer[CheckoutSession]):
    class Meta:
        model = CheckoutSession
        fields = (
            "reference",
            "amount_kobo",
            "currency",
            "status",
            "authorization_url",
            "access_code",
            "initialized_at",
            "succeeded_at",
        )
        read_only_fields = fields


class PaymentAllocationSerializer(serializers.ModelSerializer[PaymentAllocation]):
    active_amount_kobo = serializers.SerializerMethodField()
    created_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = PaymentAllocation
        fields = (
            "id",
            "payment_id",
            "invoice_id",
            "reconciliation_case_id",
            "amount_kobo",
            "active_amount_kobo",
            "source",
            "created_by_id",
            "created_at",
        )
        read_only_fields = fields

    def get_active_amount_kobo(self, allocation: PaymentAllocation) -> int:
        return allocation_active_amount(allocation)

    def to_representation(self, instance: PaymentAllocation) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["created_by_id"] = None
        return data


class PaymentSerializer(serializers.ModelSerializer[Payment]):
    allocated_amount_kobo = serializers.SerializerMethodField()
    reversed_amount_kobo = serializers.SerializerMethodField()
    available_amount_kobo = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields: tuple[str, ...] = (
            "id",
            "provider",
            "provider_transaction_id",
            "reference",
            "amount_kobo",
            "currency",
            "paid_at",
            "channel",
            "source",
            "allocated_amount_kobo",
            "reversed_amount_kobo",
            "available_amount_kobo",
            "created_at",
        )
        read_only_fields: tuple[str, ...] = fields

    def get_allocated_amount_kobo(self, payment: Payment) -> int:
        return payment_capacity(payment).allocated_kobo

    def get_reversed_amount_kobo(self, payment: Payment) -> int:
        return payment_capacity(payment).reversed_kobo

    def get_available_amount_kobo(self, payment: Payment) -> int:
        return payment_capacity(payment).available_kobo


class PaymentDetailSerializer(PaymentSerializer):
    allocations = PaymentAllocationSerializer(many=True, read_only=True)

    class Meta(PaymentSerializer.Meta):
        fields = PaymentSerializer.Meta.fields + ("allocations",)
        read_only_fields = fields


class RefundRequestCreateSerializer(StrictSerializer):
    amount_kobo = serializers.IntegerField(min_value=1, max_value=10_000_000_000_000)
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class RefundRequestSerializer(serializers.ModelSerializer[RefundRequest]):
    status = serializers.SerializerMethodField()
    provider_refund_id = serializers.SerializerMethodField()
    requested_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = RefundRequest
        fields = (
            "id",
            "payment_id",
            "amount_kobo",
            "reason",
            "operation_reference",
            "requested_by_id",
            "status",
            "provider_refund_id",
            "created_at",
        )
        read_only_fields = fields

    def _latest(self, refund_request: RefundRequest) -> Any:
        return refund_request.status_history.order_by(
            "-effective_at",
            "-created_at",
            "-id",
        ).first()

    def get_status(self, refund_request: RefundRequest) -> str:
        latest = self._latest(refund_request)
        return str(latest.status) if latest is not None else "requested"

    def get_provider_refund_id(self, refund_request: RefundRequest) -> int | None:
        latest = self._latest(refund_request)
        return latest.provider_refund_id if latest is not None else None

    def to_representation(self, instance: RefundRequest) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["operation_reference"] = ""
            data["requested_by_id"] = None
            data["provider_refund_id"] = None
        return data


class AllocationReversalCreateSerializer(StrictSerializer):
    amount_kobo = serializers.IntegerField(min_value=1, max_value=10_000_000_000_000)
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class AllocationReversalSerializer(serializers.ModelSerializer[PaymentAllocationReversal]):
    class Meta:
        model = PaymentAllocationReversal
        fields = (
            "id",
            "allocation_id",
            "amount_kobo",
            "reason",
            "source",
            "created_by_id",
            "created_at",
        )
        read_only_fields = fields


class ReceiptScanEventSerializer(serializers.ModelSerializer[ReceiptScanEvent]):
    class Meta:
        model = ReceiptScanEvent
        fields = (
            "id",
            "outcome",
            "scanner",
            "signature_version",
            "detail_code",
            "created_at",
        )
        read_only_fields = fields


class ReceiptOCRSuggestionSerializer(serializers.ModelSerializer[ReceiptOCRSuggestion]):
    class Meta:
        model = ReceiptOCRSuggestion
        fields = (
            "id",
            "provider",
            "amount_kobo",
            "transaction_reference",
            "transaction_date",
            "confidence",
            "extracted_fields",
            "created_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: ReceiptOCRSuggestion) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["amount_kobo"] = None
            data["transaction_reference"] = ""
            data["transaction_date"] = None
            data["confidence"] = None
            data["extracted_fields"] = {}
        return data


class ReceiptReviewSerializer(serializers.ModelSerializer[ReceiptReview]):
    reviewed_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = ReceiptReview
        fields = (
            "id",
            "suggestion_id",
            "decision",
            "confirmed_amount_kobo",
            "confirmed_reference",
            "confirmed_date",
            "notes",
            "reviewed_by_id",
            "created_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: ReceiptReview) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["confirmed_reference"] = ""
            data["notes"] = ""
            data["reviewed_by_id"] = None
        return data


class ReceiptUploadSerializer(serializers.ModelSerializer[ReceiptUpload]):
    scan_history = ReceiptScanEventSerializer(many=True, read_only=True)
    ocr_suggestions = ReceiptOCRSuggestionSerializer(many=True, read_only=True)
    reviews = ReceiptReviewSerializer(many=True, read_only=True)

    class Meta:
        model = ReceiptUpload
        fields = (
            "id",
            "checksum_sha256",
            "byte_size",
            "content_type",
            "status",
            "last_error_code",
            "scan_history",
            "ocr_suggestions",
            "reviews",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class ReceiptReviewCreateSerializer(StrictSerializer):
    decision = serializers.ChoiceField(choices=ReceiptReviewDecision.choices)
    suggestion_id = serializers.UUIDField(required=False, allow_null=True)
    confirmed_amount_kobo = serializers.IntegerField(
        min_value=1,
        max_value=10_000_000_000_000,
        required=False,
        allow_null=True,
    )
    confirmed_reference = serializers.CharField(
        max_length=160,
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )
    confirmed_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["decision"] == ReceiptReviewDecision.ACCEPT:
            missing = [
                field
                for field in ("suggestion_id", "confirmed_amount_kobo")
                if attrs.get(field) is None
            ]
            if missing:
                raise serializers.ValidationError(
                    {field: "This field is required when accepting." for field in missing}
                )
        elif any(
            (
                attrs.get("confirmed_amount_kobo") is not None,
                bool(attrs.get("confirmed_reference", "")),
                attrs.get("confirmed_date") is not None,
            )
        ):
            raise serializers.ValidationError(
                {"decision": "Rejected receipts cannot include confirmed financial fields."}
            )
        return attrs


class ReconciliationDecisionSerializer(serializers.ModelSerializer[ReconciliationDecision]):
    class Meta:
        model = ReconciliationDecision
        fields = (
            "id",
            "kind",
            "invoice_id",
            "allocation_id",
            "amount_kobo",
            "reason",
            "decided_by_id",
            "created_at",
        )
        read_only_fields = fields


class ReconciliationCaseSerializer(serializers.ModelSerializer[ReconciliationCase]):
    decisions = ReconciliationDecisionSerializer(many=True, read_only=True)
    payment = PaymentSerializer(read_only=True)

    class Meta:
        model = ReconciliationCase
        fields = (
            "id",
            "payment_id",
            "payment",
            "reason_code",
            "amount_kobo",
            "detail",
            "status",
            "resolved_at",
            "decisions",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: ReconciliationCase) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["detail"] = ""
            data["decisions"] = []
        return data


class ReconciliationDecisionCreateSerializer(StrictSerializer):
    kind = serializers.ChoiceField(choices=ReconciliationDecisionKind.choices)
    invoice_id = serializers.UUIDField(required=False)
    amount_kobo = serializers.IntegerField(
        min_value=1,
        max_value=10_000_000_000_000,
        required=False,
    )
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["kind"] == ReconciliationDecisionKind.MATCH:
            missing = [field for field in ("invoice_id", "amount_kobo") if field not in attrs]
            if missing:
                raise serializers.ValidationError(
                    {field: "This field is required for a match." for field in missing}
                )
        elif "invoice_id" in attrs or "amount_kobo" in attrs:
            raise serializers.ValidationError(
                {"kind": "Only match decisions accept invoice_id and amount_kobo."}
            )
        return attrs


class SettlementTransactionSerializer(serializers.ModelSerializer[SettlementTransaction]):
    class Meta:
        model = SettlementTransaction
        fields = (
            "id",
            "provider_transaction_id",
            "reference",
            "gross_amount_kobo",
            "fees_kobo",
            "net_amount_kobo",
            "paid_at",
            "created_at",
        )
        read_only_fields = fields


class SettlementSnapshotSerializer(serializers.ModelSerializer[SettlementSnapshot]):
    transactions = SettlementTransactionSerializer(many=True, read_only=True)

    class Meta:
        model = SettlementSnapshot
        fields = (
            "id",
            "provider",
            "provider_settlement_id",
            "status",
            "currency",
            "amount_kobo",
            "fees_kobo",
            "transaction_count",
            "settlement_date",
            "captured_at",
            "transactions",
            "created_at",
        )
        read_only_fields = fields


class SubaccountReadinessSerializer(serializers.ModelSerializer[SubaccountReadinessSnapshot]):
    class Meta:
        model = SubaccountReadinessSnapshot
        fields = (
            "id",
            "active",
            "is_verified",
            "currency",
            "settlement_schedule",
            "settlement_ready",
            "checked_at",
        )
        read_only_fields = fields


class SchoolPaymentAccountLinkSerializer(StrictSerializer):
    subaccount_code = serializers.RegexField(
        r"^ACCT_[A-Za-z0-9]+$",
        min_length=8,
        max_length=120,
        trim_whitespace=True,
    )
    reason = serializers.CharField(
        min_length=5,
        max_length=1000,
        trim_whitespace=True,
    )


class PaymentAccountStatusSerializer(StrictSerializer):
    payment_account_ready = serializers.BooleanField(read_only=True)
    active = serializers.BooleanField(read_only=True)
    is_verified = serializers.BooleanField(read_only=True)
    currency = serializers.CharField(read_only=True)
    settlement_schedule = serializers.CharField(read_only=True)
    checked_at = serializers.DateTimeField(read_only=True)


class ProviderReadinessSerializer(StrictSerializer):
    provider = serializers.CharField(read_only=True)
    configured = serializers.BooleanField(read_only=True)
    ready = serializers.BooleanField(read_only=True)
    mode = serializers.CharField(read_only=True)
    reason = serializers.CharField(read_only=True)


class CursorEnvelopeSerializer(StrictSerializer):
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class PaymentPageSerializer(CursorEnvelopeSerializer):
    items = PaymentSerializer(many=True)


class ReceiptPageSerializer(CursorEnvelopeSerializer):
    items = ReceiptUploadSerializer(many=True)


class RefundRequestPageSerializer(CursorEnvelopeSerializer):
    items = RefundRequestSerializer(many=True)


class ReconciliationCasePageSerializer(CursorEnvelopeSerializer):
    items = ReconciliationCaseSerializer(many=True)


class SettlementPageSerializer(CursorEnvelopeSerializer):
    items = SettlementSnapshotSerializer(many=True)
