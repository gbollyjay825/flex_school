from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from django.core.files.storage import default_storage
from django.db.models import Q, Sum
from django.http import FileResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.access import has_unscoped_student_read
from apps.academics.models import AcademicYearStatus, SchoolClass, Student, StudentStatus
from apps.billing.access import FinanceAccessScope, finance_access_scope
from apps.billing.models import Invoice, InvoiceState
from apps.core.api_types import AuthenticatedRequest
from apps.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from apps.core.pagination import StableCursorPagination
from apps.core.requests import request_id, source_ip
from apps.core.tenant import set_school_context
from apps.identity.models import (
    Invitation,
    InvitationStatus,
    MembershipStatus,
    School,
    SchoolStatus,
    SettlementReadiness,
    User,
)
from apps.rbac.models import AuditEvent, RoleCode, effective_role_assignment_q
from apps.rbac.services import (
    activate_platform_access,
    activate_school_access,
    has_permission,
)
from apps.reporting.models import ReportExport, ReportStatus, ReportType
from apps.reporting.serializers import (
    PlatformDashboardSerializer,
    ReportExportPageSerializer,
    ReportExportRequestSerializer,
    ReportExportSerializer,
    SchoolDashboardSerializer,
)
from apps.reporting.services import request_report_export

REPORT_PERMISSIONS: dict[str, tuple[str, ...]] = {
    ReportType.STUDENTS: ("school.students.read",),
    ReportType.INVOICES: ("school.invoices.read",),
    ReportType.AUDIT: ("platform.audit.export", "school.audit.export"),
}


def _has_unscoped_report_access(
    request: AuthenticatedRequest,
    school_id: UUID,
    report_type: str,
) -> bool:
    if report_type == ReportType.STUDENTS:
        return has_unscoped_student_read(request.user, school_id)
    if report_type == ReportType.INVOICES:
        return finance_access_scope(request.user, school_id) == FinanceAccessScope.UNSCOPED
    return True


def _authorise_report_type(
    request: AuthenticatedRequest,
    school_id: UUID,
    report_type: str,
) -> None:
    activate_school_access(
        request.user,
        school_id,
        REPORT_PERMISSIONS[report_type],
    )
    if not _has_unscoped_report_access(request, school_id, report_type):
        raise PermissionDeniedError(
            message="School-wide exports require an unscoped data-access role.",
            details={"report_type": report_type},
        )


def _authorised_report_types(
    request: AuthenticatedRequest,
    school_id: UUID,
) -> tuple[str, ...]:
    set_school_context(school_id)
    allowed = tuple(
        report_type
        for report_type, permissions in REPORT_PERMISSIONS.items()
        if any(has_permission(request.user, permission, school_id) for permission in permissions)
        and _has_unscoped_report_access(request, school_id, report_type)
    )
    if not allowed:
        raise PermissionDeniedError(
            message="School-wide exports require an unscoped data-access role.",
        )
    return allowed


def _percent(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100, 2)


def _invoice_totals(school_id: UUID) -> tuple[int, int]:
    totals = (
        Invoice.objects.filter(school_id=school_id)
        .exclude(state__in=[InvoiceState.DRAFT, InvoiceState.VOID])
        .aggregate(
            original=Sum("original_amount_kobo"),
            adjustments=Sum("adjustment_total_kobo"),
            paid=Sum("paid_amount_kobo"),
        )
    )
    billed = int(totals["original"] or 0) + int(totals["adjustments"] or 0)
    return billed, int(totals["paid"] or 0)


def _dashboard_school(school: School) -> dict[str, Any]:
    primary = (
        school.contacts.filter(is_primary=True, archived_at__isnull=True).order_by("id").first()
    )
    billed, paid = _invoice_totals(school.id)
    location = ", ".join(part for part in (school.city, school.state) if part) or None
    return {
        "id": school.id,
        "name": school.name,
        "slug": school.slug,
        "code": school.slug,
        "status": school.status,
        "location": location,
        "plan": school.plan_code,
        "student_count": Student.objects.filter(
            school_id=school.id,
            archived_at__isnull=True,
            status=StudentStatus.ACTIVE,
        ).count(),
        "staff_count": (
            school.memberships.filter(
                effective_role_assignment_q("user__role_assignments__"),
                status=MembershipStatus.ACTIVE,
                user__role_assignments__school=school,
                user__role_assignments__revoked_at__isnull=True,
                user__role_assignments__role__code__in=[
                    RoleCode.SCHOOL_OWNER,
                    RoleCode.SCHOOL_ADMIN,
                    RoleCode.BURSAR,
                    RoleCode.ACCOUNTANT,
                    RoleCode.TEACHER,
                ],
            )
            .distinct()
            .count()
        ),
        "collection_rate": _percent(paid, billed),
        "primary_contact": (
            {"full_name": primary.name, "email": primary.email or None} if primary else None
        ),
        "payment_account_ready": bool(
            school.settlement_readiness == SettlementReadiness.READY
            and school.payment_subaccount_reference
        ),
        "created_at": school.created_at,
    }


def _dashboard_audit(event: AuditEvent) -> dict[str, Any]:
    metadata = event.event_metadata if isinstance(event.event_metadata, dict) else {}
    target_label = metadata.get("target_label")
    reason = metadata.get("reason")
    return {
        "id": event.id,
        "actor": (
            {
                "id": event.actor_user.id,
                "full_name": event.actor_user.full_name,
                "email": event.actor_user.email,
            }
            if event.actor_user
            else None
        ),
        "action": event.action,
        "target_type": event.target_type,
        "target_id": event.target_id,
        "target_label": target_label if isinstance(target_label, str) else None,
        "outcome": event.outcome,
        "details": reason if isinstance(reason, str) else "",
        "event_metadata": metadata,
        "request_id": event.request_id or None,
        "ip_address": event.ip_address,
        "created_at": event.created_at,
    }


class PlatformDashboardView(APIView):
    @extend_schema(
        operation_id="platform_dashboard_retrieve",
        responses=PlatformDashboardSerializer,
    )
    def get(self, request: AuthenticatedRequest) -> Response:
        activate_platform_access(request.user, "platform.dashboard.read")
        onboarding = list(
            School.objects.filter(status__in=[SchoolStatus.DRAFT, SchoolStatus.ONBOARDING])
            .prefetch_related("contacts", "memberships")
            .order_by("-created_at", "-id")[:5]
        )
        recent_audit = list(
            AuditEvent.objects.select_related("actor_user").order_by("-created_at", "-id")[:10]
        )
        flagged_since = timezone.now() - timedelta(hours=24)
        body = {
            "active_schools": School.objects.filter(status=SchoolStatus.ACTIVE).count(),
            "onboarding_schools_count": School.objects.filter(
                status__in=[SchoolStatus.DRAFT, SchoolStatus.ONBOARDING]
            ).count(),
            "total_users": User.objects.count(),
            "pending_invites": Invitation.objects.filter(status=InvitationStatus.PENDING).count(),
            "flagged_events": AuditEvent.objects.filter(
                created_at__gte=flagged_since,
                outcome__in=["denied", "failure"],
            ).count(),
            "generated_at": timezone.now(),
            "onboarding_schools": [_dashboard_school(school) for school in onboarding],
            "recent_audit": [_dashboard_audit(event) for event in recent_audit],
        }
        return Response(PlatformDashboardSerializer(body).data)


class SchoolDashboardView(APIView):
    @extend_schema(
        operation_id="school_dashboard_retrieve",
        responses=SchoolDashboardSerializer,
    )
    def get(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        activate_school_access(
            request.user,
            school_id,
            ("platform.dashboard.read", "school.reporting.read"),
        )
        today = timezone.localdate()
        live_invoices = Invoice.objects.filter(school_id=school_id).exclude(
            state__in=[InvoiceState.DRAFT, InvoiceState.VOID]
        )
        totals = live_invoices.aggregate(
            original=Sum("original_amount_kobo"),
            adjustments=Sum("adjustment_total_kobo"),
            paid=Sum("paid_amount_kobo"),
            outstanding=Sum("balance_kobo"),
        )
        billed = int(totals["original"] or 0) + int(totals["adjustments"] or 0)
        collected = int(totals["paid"] or 0)
        outstanding = int(totals["outstanding"] or 0)

        def balance_for(query: Q) -> int:
            aggregate = live_invoices.filter(query).aggregate(value=Sum("balance_kobo"))
            return int(aggregate["value"] or 0)

        ageing = {
            "current_amount_kobo": balance_for(Q(due_date__gte=today)),
            "days_1_30_amount_kobo": balance_for(
                Q(due_date__lt=today, due_date__gte=today - timedelta(days=30))
            ),
            "days_31_60_amount_kobo": balance_for(
                Q(
                    due_date__lt=today - timedelta(days=30),
                    due_date__gte=today - timedelta(days=60),
                )
            ),
            "days_61_90_amount_kobo": balance_for(
                Q(
                    due_date__lt=today - timedelta(days=60),
                    due_date__gte=today - timedelta(days=90),
                )
            ),
            "over_90_days_amount_kobo": balance_for(Q(due_date__lt=today - timedelta(days=90))),
        }
        recent = [
            {
                "id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "student_id": invoice.student_id,
                "student_name": str(invoice.recipient_snapshot.get("student_name", "")),
                "state": invoice.state,
                "total_amount_kobo": invoice.total_amount_kobo,
                "paid_amount_kobo": invoice.paid_amount_kobo,
                "balance_amount_kobo": invoice.balance_kobo,
                "due_date": invoice.due_date,
                "issued_at": invoice.issued_at,
            }
            for invoice in live_invoices.order_by("-issued_at", "-created_at", "-id")[:10]
        ]
        body = {
            "school_id": school_id,
            "generated_at": timezone.now(),
            "currency": "NGN",
            "student_count": Student.objects.filter(
                school_id=school_id,
                archived_at__isnull=True,
                status=StudentStatus.ACTIVE,
            ).count(),
            "class_count": SchoolClass.objects.filter(
                school_id=school_id,
                archived_at__isnull=True,
                academic_year__status=AcademicYearStatus.ACTIVE,
                academic_year__archived_at__isnull=True,
            ).count(),
            "invoice_count": live_invoices.count(),
            "amount_billed_kobo": billed,
            "amount_collected_kobo": collected,
            "outstanding_amount_kobo": outstanding,
            "overdue_amount_kobo": balance_for(Q(due_date__lt=today)),
            "collection_rate": _percent(collected, billed),
            "ageing": ageing,
            "recent_invoices": recent,
        }
        return Response(SchoolDashboardSerializer(body).data)


class ReportExportListCreateView(APIView):
    throttle_scope = "exports"

    @extend_schema(
        operation_id="school_report_exports_list",
        responses=ReportExportPageSerializer,
    )
    def get(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        allowed_types = _authorised_report_types(request, school_id)
        queryset = ReportExport.objects.filter(
            school_id=school_id,
            report_type__in=allowed_types,
        )
        paginator = StableCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(list(ReportExportSerializer(page, many=True).data))

    @extend_schema(
        operation_id="school_report_export_create",
        request=ReportExportRequestSerializer,
        responses={202: ReportExportSerializer},
    )
    def post(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        serializer = ReportExportRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _authorise_report_type(
            request,
            school_id,
            serializer.validated_data["report_type"],
        )
        export = request_report_export(
            school_id=school_id,
            report_type=serializer.validated_data["report_type"],
            report_format=serializer.validated_data["format"],
            date_from=serializer.validated_data.get("date_from"),
            date_to=serializer.validated_data.get("date_to"),
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(
            ReportExportSerializer(export).data,
            status=status.HTTP_202_ACCEPTED,
        )


class ReportExportDetailView(APIView):
    @extend_schema(
        operation_id="school_report_export_retrieve",
        responses=ReportExportSerializer,
    )
    def get(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        export_id: UUID,
    ) -> Response:
        set_school_context(school_id)
        try:
            export = ReportExport.objects.get(id=export_id, school_id=school_id)
        except ReportExport.DoesNotExist as exc:
            raise NotFoundError(message="Report export was not found.") from exc
        _authorise_report_type(request, school_id, export.report_type)
        return Response(ReportExportSerializer(export).data)


class ReportExportDownloadView(APIView):
    @extend_schema(
        operation_id="school_report_export_download",
        responses={(200, "text/csv"): bytes},
    )
    def get(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        export_id: UUID,
    ) -> FileResponse:
        set_school_context(school_id)
        try:
            export = ReportExport.objects.get(id=export_id, school_id=school_id)
        except ReportExport.DoesNotExist as exc:
            raise NotFoundError(message="Report export was not found.") from exc
        _authorise_report_type(request, school_id, export.report_type)
        if export.expires_at <= timezone.now():
            raise ConflictError(
                code="report_export_expired",
                message="The report export has expired.",
            )
        if export.status != ReportStatus.COMPLETED or not export.object_key:
            raise ConflictError(
                code="report_export_not_ready",
                message="The report export is not ready for download.",
            )
        if not default_storage.exists(export.object_key):
            raise ConflictError(
                code="report_export_missing",
                message="The report export object is unavailable.",
            )
        filename = (
            f"flexschools-{export.report_type}-"
            f"{export.snapshot_at.date().isoformat()}.{export.format}"
        )
        response = FileResponse(
            default_storage.open(export.object_key, "rb"),
            content_type=export.content_type,
            as_attachment=True,
            filename=filename,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-SHA256"] = export.checksum_sha256
        return response
