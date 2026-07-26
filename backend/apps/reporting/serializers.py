from __future__ import annotations

from typing import Any

from django.utils import timezone
from rest_framework import serializers

from apps.reporting.models import ReportExport, ReportFormat, ReportStatus, ReportType


class DashboardContactSerializer(serializers.Serializer[Any]):
    full_name = serializers.CharField(allow_null=True)
    email = serializers.EmailField(allow_null=True)


class DashboardSchoolSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.SlugField()
    code = serializers.CharField()
    status = serializers.CharField()
    location = serializers.CharField(allow_null=True)
    plan = serializers.CharField()
    student_count = serializers.IntegerField()
    staff_count = serializers.IntegerField()
    collection_rate = serializers.FloatField()
    primary_contact = DashboardContactSerializer(allow_null=True)
    payment_account_ready = serializers.BooleanField()
    created_at = serializers.DateTimeField()


class DashboardActorSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    full_name = serializers.CharField()
    email = serializers.EmailField()


class DashboardAuditSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    actor = DashboardActorSerializer(allow_null=True)
    action = serializers.CharField()
    target_type = serializers.CharField()
    target_id = serializers.CharField()
    target_label = serializers.CharField(allow_null=True)
    outcome = serializers.CharField()
    details = serializers.CharField()
    event_metadata = serializers.JSONField()
    request_id = serializers.CharField(allow_null=True)
    ip_address = serializers.IPAddressField(allow_null=True)
    created_at = serializers.DateTimeField()


class PlatformDashboardSerializer(serializers.Serializer[Any]):
    active_schools = serializers.IntegerField()
    onboarding_schools_count = serializers.IntegerField()
    total_users = serializers.IntegerField()
    pending_invites = serializers.IntegerField()
    flagged_events = serializers.IntegerField()
    generated_at = serializers.DateTimeField()
    onboarding_schools = DashboardSchoolSerializer(many=True)
    recent_audit = DashboardAuditSerializer(many=True)


class AgeingBucketsSerializer(serializers.Serializer[Any]):
    current_amount_kobo = serializers.IntegerField()
    days_1_30_amount_kobo = serializers.IntegerField()
    days_31_60_amount_kobo = serializers.IntegerField()
    days_61_90_amount_kobo = serializers.IntegerField()
    over_90_days_amount_kobo = serializers.IntegerField()


class RecentInvoiceSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    invoice_number = serializers.CharField()
    student_id = serializers.UUIDField()
    student_name = serializers.CharField()
    state = serializers.CharField()
    total_amount_kobo = serializers.IntegerField()
    paid_amount_kobo = serializers.IntegerField()
    balance_amount_kobo = serializers.IntegerField()
    due_date = serializers.DateField()
    issued_at = serializers.DateTimeField(allow_null=True)


class SchoolDashboardSerializer(serializers.Serializer[Any]):
    school_id = serializers.UUIDField()
    generated_at = serializers.DateTimeField()
    currency = serializers.CharField()
    student_count = serializers.IntegerField()
    class_count = serializers.IntegerField()
    invoice_count = serializers.IntegerField()
    amount_billed_kobo = serializers.IntegerField()
    amount_collected_kobo = serializers.IntegerField()
    outstanding_amount_kobo = serializers.IntegerField()
    overdue_amount_kobo = serializers.IntegerField()
    collection_rate = serializers.FloatField()
    ageing = AgeingBucketsSerializer()
    recent_invoices = RecentInvoiceSerializer(many=True)


class ReportExportRequestSerializer(serializers.Serializer[Any]):
    report_type = serializers.ChoiceField(choices=ReportType.choices)
    format = serializers.ChoiceField(
        choices=ReportFormat.choices,
        default=ReportFormat.CSV,
    )
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        date_from = attrs.get("date_from")
        date_to = attrs.get("date_to")
        if date_from and date_to and date_to < date_from:
            raise serializers.ValidationError({"date_to": "Must be on or after date_from."})
        return attrs


class ReportExportSerializer(serializers.ModelSerializer[ReportExport]):
    download_ready = serializers.SerializerMethodField()
    snapshot_at = serializers.DateTimeField(
        help_text=(
            "Immutable request-time inclusion cutoff. Records created after this "
            "timestamp are excluded; mutable field values are read when the worker "
            "generates the export."
        )
    )

    class Meta:
        model = ReportExport
        fields = (
            "id",
            "report_type",
            "format",
            "filters",
            "snapshot_at",
            "status",
            "download_ready",
            "checksum_sha256",
            "content_type",
            "size_bytes",
            "row_count",
            "started_at",
            "completed_at",
            "expires_at",
            "failure_code",
            "failure_message",
            "created_at",
        )
        read_only_fields = fields

    def get_download_ready(self, export: ReportExport) -> bool:
        return (
            export.status == ReportStatus.COMPLETED
            and bool(export.object_key)
            and export.expires_at > timezone.now()
        )


class ReportExportPageSerializer(serializers.Serializer[Any]):
    items = ReportExportSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()
