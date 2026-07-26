from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.billing.models import (
    AdjustmentKind,
    BillingDocument,
    DeliveryChannel,
    FeeSchedule,
    FeeScheduleItem,
    FeeScheduleScope,
    Invoice,
    InvoiceAdjustment,
    InvoiceBatch,
    InvoiceBatchRun,
    InvoiceDeliveryEvent,
    InvoiceStateEvent,
    InvoiceVoidEvent,
    PublicPaymentLink,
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


class FeeScheduleItemSerializer(serializers.ModelSerializer[FeeScheduleItem]):
    class Meta:
        model = FeeScheduleItem
        fields = (
            "id",
            "code",
            "name",
            "description",
            "amount_kobo",
            "mandatory",
            "sort_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class FeeScheduleSerializer(serializers.ModelSerializer[FeeSchedule]):
    items = FeeScheduleItemSerializer(many=True, read_only=True)
    total_amount_kobo = serializers.SerializerMethodField()

    class Meta:
        model = FeeSchedule
        fields = (
            "id",
            "family_id",
            "version",
            "previous_version_id",
            "name",
            "description",
            "scope",
            "target_id",
            "academic_year_id",
            "term_id",
            "currency",
            "status",
            "effective_from",
            "effective_to",
            "published_at",
            "published_by_id",
            "total_amount_kobo",
            "items",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "family_id",
            "version",
            "previous_version_id",
            "currency",
            "status",
            "published_at",
            "published_by_id",
            "created_at",
            "updated_at",
        )

    def get_total_amount_kobo(self, schedule: FeeSchedule) -> int:
        return sum(item.amount_kobo for item in schedule.items.all())


class FeeScheduleCreateSerializer(StrictSerializer):
    name = serializers.CharField(max_length=200, trim_whitespace=True)
    description = serializers.CharField(required=False, allow_blank=True)
    scope = serializers.ChoiceField(choices=FeeScheduleScope.choices)
    target_id = serializers.UUIDField(required=False, allow_null=True)
    academic_year_id = serializers.UUIDField(required=False, allow_null=True)
    term_id = serializers.UUIDField(required=False, allow_null=True)
    effective_from = serializers.DateField(required=False, allow_null=True)
    effective_to = serializers.DateField(required=False, allow_null=True)
    items = FeeScheduleItemSerializer(many=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs["items"]:
            raise serializers.ValidationError(
                {"items": "A fee schedule must contain at least one item."}
            )
        scope = attrs["scope"]
        target_id = attrs.get("target_id")
        if scope == FeeScheduleScope.SCHOOL and target_id is not None:
            raise serializers.ValidationError(
                {"target_id": "School-wide schedules cannot have target_id."}
            )
        if scope != FeeScheduleScope.SCHOOL and target_id is None:
            raise serializers.ValidationError(
                {"target_id": "Class and student schedules require target_id."}
            )
        effective_from = attrs.get("effective_from")
        effective_to = attrs.get("effective_to")
        if effective_from and effective_to and effective_to < effective_from:
            raise serializers.ValidationError(
                {"effective_to": "Must be on or after effective_from."}
            )
        codes = [str(item["code"]).lower() for item in attrs["items"]]
        if len(codes) != len(set(codes)):
            raise serializers.ValidationError({"items": "Fee item codes must be unique."})
        return attrs


class FeeSchedulePatchSerializer(StrictSerializer):
    name = serializers.CharField(max_length=200, trim_whitespace=True, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    effective_from = serializers.DateField(required=False, allow_null=True)
    effective_to = serializers.DateField(required=False, allow_null=True)


class InvoiceBatchCreateSerializer(StrictSerializer):
    fee_schedule_id = serializers.UUIDField()
    name = serializers.CharField(max_length=200, trim_whitespace=True)
    due_date = serializers.DateField()
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)


class InvoiceBatchPreviewSerializer(StrictSerializer):
    student_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        max_length=10000,
    )

    def validate_student_ids(self, student_ids: list[Any]) -> list[Any]:
        if len(student_ids) != len(set(student_ids)):
            raise serializers.ValidationError("A student can appear only once in a batch.")
        return student_ids


class InvoiceBatchSerializer(serializers.ModelSerializer[InvoiceBatch]):
    class Meta:
        model = InvoiceBatch
        fields = (
            "id",
            "fee_schedule_id",
            "fee_schedule_version",
            "name",
            "due_date",
            "notes",
            "currency",
            "status",
            "fee_snapshot",
            "fee_snapshot_checksum",
            "subtotal_kobo",
            "recipient_snapshot_checksum",
            "total_recipients",
            "processed_recipients",
            "issued_recipients",
            "failed_recipients",
            "previewed_at",
            "queued_at",
            "completed_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class InvoiceBatchRunSerializer(serializers.ModelSerializer[InvoiceBatchRun]):
    class Meta:
        model = InvoiceBatchRun
        fields = (
            "id",
            "batch_id",
            "kind",
            "status",
            "started_at",
            "completed_at",
            "error_code",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class InvoiceStateEventSerializer(serializers.ModelSerializer[InvoiceStateEvent]):
    class Meta:
        model = InvoiceStateEvent
        fields = (
            "id",
            "previous_state",
            "current_state",
            "reason",
            "actor_id",
            "created_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: InvoiceStateEvent) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["actor_id"] = None
        return data


class InvoiceDeliveryEventSerializer(serializers.ModelSerializer[InvoiceDeliveryEvent]):
    class Meta:
        model = InvoiceDeliveryEvent
        fields = (
            "id",
            "channel",
            "status",
            "attempt_number",
            "provider_message_id",
            "failure_code",
            "detail",
            "created_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: InvoiceDeliveryEvent) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["provider_message_id"] = ""
            data["failure_code"] = ""
            data["detail"] = ""
        return data


class InvoiceAdjustmentSerializer(serializers.ModelSerializer[InvoiceAdjustment]):
    created_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = InvoiceAdjustment
        fields = (
            "id",
            "kind",
            "amount_kobo",
            "signed_amount_kobo",
            "reason",
            "created_by_id",
            "resulting_balance_kobo",
            "created_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: InvoiceAdjustment) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["created_by_id"] = None
        return data


class InvoiceVoidEventSerializer(serializers.ModelSerializer[InvoiceVoidEvent]):
    class Meta:
        model = InvoiceVoidEvent
        fields = ("id", "reason", "created_by_id", "created_at")
        read_only_fields = fields


class InvoiceListSerializer(serializers.ModelSerializer[Invoice]):
    student_name = serializers.SerializerMethodField()
    total_amount_kobo = serializers.IntegerField(read_only=True)

    class Meta:
        model = Invoice
        fields = (
            "id",
            "invoice_number",
            "student_id",
            "student_name",
            "currency",
            "original_amount_kobo",
            "adjustment_total_kobo",
            "total_amount_kobo",
            "paid_amount_kobo",
            "balance_kobo",
            "due_date",
            "state",
            "issued_at",
            "voided_at",
            "created_at",
        )
        read_only_fields = fields

    def get_student_name(self, invoice: Invoice) -> str:
        return str(invoice.recipient_snapshot.get("student_name", ""))


class InvoiceDetailSerializer(InvoiceListSerializer):
    adjustments = InvoiceAdjustmentSerializer(many=True, read_only=True)
    state_history = InvoiceStateEventSerializer(many=True, read_only=True)
    delivery_history = InvoiceDeliveryEventSerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields: tuple[str, ...] = InvoiceListSerializer.Meta.fields + (
            "batch_id",
            "recipient_snapshot",
            "recipient_snapshot_checksum",
            "fee_schedule_id_snapshot",
            "fee_schedule_version",
            "fee_snapshot",
            "fee_snapshot_checksum",
            "notes_snapshot",
            "adjustments",
            "state_history",
            "delivery_history",
        )
        read_only_fields = fields

    def to_representation(self, instance: Invoice) -> dict[str, Any]:
        data = super().to_representation(instance)
        if not self.context.get("family_scoped"):
            return data
        snapshot = dict(data["recipient_snapshot"])
        snapshot.update(
            {
                "guardian_id": None,
                "guardian_name": "",
                "guardian_email": "",
                "guardian_phone": "",
            }
        )
        data["recipient_snapshot"] = snapshot
        return data


class InvoiceAdjustmentCreateSerializer(StrictSerializer):
    kind = serializers.ChoiceField(choices=AdjustmentKind.choices)
    amount_kobo = serializers.IntegerField(min_value=1, max_value=10_000_000_000_000)
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class ReasonSerializer(StrictSerializer):
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class DeliveryRetrySerializer(ReasonSerializer):
    channel = serializers.ChoiceField(choices=DeliveryChannel.choices)


class BillingDocumentSerializer(serializers.ModelSerializer[BillingDocument]):
    class Meta:
        model = BillingDocument
        fields = (
            "id",
            "document_type",
            "invoice_id",
            "student_id",
            "payment_id",
            "checksum_sha256",
            "byte_size",
            "content_type",
            "created_at",
        )
        read_only_fields = fields


class PublicPaymentLinkCreateSerializer(StrictSerializer):
    expires_at = serializers.DateTimeField()


class PublicPaymentLinkSerializer(serializers.ModelSerializer[PublicPaymentLink]):
    class Meta:
        model = PublicPaymentLink
        fields = (
            "id",
            "invoice_id",
            "expires_at",
            "revoked_at",
            "revocation_reason",
            "created_at",
        )
        read_only_fields = fields

    def to_representation(self, instance: PublicPaymentLink) -> dict[str, Any]:
        data = super().to_representation(instance)
        if self.context.get("family_scoped"):
            data["revocation_reason"] = ""
        return data


class PublicPaymentLinkCreatedSerializer(PublicPaymentLinkSerializer):
    token = serializers.CharField(read_only=True)

    class Meta:
        model = PublicPaymentLink
        fields: tuple[str, ...] = PublicPaymentLinkSerializer.Meta.fields + ("token",)
        read_only_fields = fields


class PublicInvoiceSerializer(StrictSerializer):
    invoice = serializers.DictField()
    school = serializers.DictField()


class CursorEnvelopeSerializer(StrictSerializer):
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class FeeSchedulePageSerializer(CursorEnvelopeSerializer):
    items = FeeScheduleSerializer(many=True)


class InvoiceBatchPageSerializer(CursorEnvelopeSerializer):
    items = InvoiceBatchSerializer(many=True)


class InvoicePageSerializer(CursorEnvelopeSerializer):
    items = InvoiceListSerializer(many=True)


class PublicPaymentLinkPageSerializer(CursorEnvelopeSerializer):
    items = PublicPaymentLinkSerializer(many=True)
