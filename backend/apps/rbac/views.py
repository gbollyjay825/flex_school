from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from django.db.models import Q, QuerySet
from django.http import HttpResponse
from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_types import AuthenticatedRequest as Request
from apps.core.pagination import StableCursorPagination
from apps.core.requests import request_id, source_ip
from apps.identity.models import School
from apps.rbac.models import (
    AuditEvent,
    Permission,
    Role,
    RoleAssignment,
    RoleScope,
    effective_role_assignment_q,
)
from apps.rbac.serializers import (
    AuditEventPageSerializer,
    AuditEventSerializer,
    PermissionPageSerializer,
    PermissionSerializer,
    RoleAssignmentCreateSerializer,
    RoleAssignmentPageSerializer,
    RoleAssignmentSerializer,
    RolePageSerializer,
    RoleRevocationSerializer,
    RoleSerializer,
)
from apps.rbac.services import (
    activate_platform_access,
    activate_school_access,
    create_role_assignment,
    record_audit_event,
    revoke_role_assignment,
)

_SPREADSHEET_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_AUDIT_FILTER_PARAMETERS = [
    OpenApiParameter(
        "school_id",
        OpenApiTypes.UUID,
        required=False,
        description="Limit results to one authorized school.",
    ),
    OpenApiParameter(
        "actor_user_id",
        OpenApiTypes.UUID,
        required=False,
        description="Limit results to events attributed to this user.",
    ),
    OpenApiParameter(
        "action",
        OpenApiTypes.STR,
        required=False,
        description="Exact audit action code.",
    ),
    OpenApiParameter(
        "outcome",
        OpenApiTypes.STR,
        required=False,
        enum=["success", "denied", "failure"],
    ),
    OpenApiParameter(
        "q",
        OpenApiTypes.STR,
        required=False,
        description="Search action, resource type or ID, and request ID.",
    ),
    OpenApiParameter(
        "occurred_from",
        OpenApiTypes.DATETIME,
        required=False,
        description="Inclusive RFC 3339 timestamp. An explicit timezone is required.",
    ),
    OpenApiParameter(
        "occurred_before",
        OpenApiTypes.DATETIME,
        required=False,
        description="Exclusive RFC 3339 timestamp. An explicit timezone is required.",
    ),
]
_AUDIT_LIST_PARAMETERS = [
    *_AUDIT_FILTER_PARAMETERS,
    OpenApiParameter(
        "cursor",
        OpenApiTypes.STR,
        required=False,
        description="Opaque stable cursor returned by the previous page.",
    ),
    OpenApiParameter(
        "page_size",
        OpenApiTypes.INT,
        required=False,
        description="Number of records to return, from 1 to 100.",
    ),
]


def _csv_safe(value: object) -> object:
    """Prevent spreadsheet formula execution when an export is opened."""

    if isinstance(value, str) and value.startswith(_SPREADSHEET_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _utc_query_timestamp(request: Request, parameter: str) -> datetime | None:
    raw_value = request.query_params.get(parameter)
    if not raw_value:
        return None
    try:
        value = parse_datetime(raw_value)
    except (OverflowError, ValueError):
        value = None
    if value is None or not is_aware(value):
        raise ValidationError(
            {
                parameter: (
                    "Must be an RFC 3339 timestamp with an explicit timezone, "
                    "for example 2026-07-26T00:00:00Z."
                )
            }
        )
    return value.astimezone(UTC)


def _school_id(request: Request) -> UUID | None:
    value = request.query_params.get("school_id")
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError:
        raise ValidationError({"school_id": "Must be a UUID."}) from None


def _authorise_catalog(request: Request, school_id: UUID | None) -> None:
    if school_id is None:
        activate_platform_access(request.user, "platform.users.read")
    else:
        activate_school_access(
            request.user,
            school_id,
            ("platform.roles.assign", "school.permissions.read"),
        )


def _paginate(
    request: Request,
    queryset: QuerySet[Any],
    serializer_class: type,
) -> Response:
    paginator = StableCursorPagination()
    page = cast(list[Any], paginator.paginate_queryset(queryset, request))
    serializer = serializer_class(page, many=True)
    return paginator.get_paginated_response(serializer.data)


class RoleListView(APIView):
    @extend_schema(
        parameters=[OpenApiParameter("school_id", UUID, required=False)],
        operation_id="admin_roles_list",
        responses=RolePageSerializer,
    )
    def get(self, request: Request) -> Response:
        school_id = _school_id(request)
        _authorise_catalog(request, school_id)
        queryset = Role.objects.prefetch_related("permissions")
        if school_id is not None:
            queryset = queryset.filter(scope=RoleScope.SCHOOL)
        return _paginate(request, queryset, RoleSerializer)


class PermissionListView(APIView):
    @extend_schema(
        parameters=[OpenApiParameter("school_id", UUID, required=False)],
        operation_id="admin_permissions_list",
        responses=PermissionPageSerializer,
    )
    def get(self, request: Request) -> Response:
        school_id = _school_id(request)
        _authorise_catalog(request, school_id)
        queryset = Permission.objects.all()
        if school_id is not None:
            queryset = queryset.filter(code__startswith="school.")
        return _paginate(request, queryset, PermissionSerializer)


class RoleAssignmentListCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "include_revoked",
                bool,
                required=False,
                description=(
                    "Include revoked and invitation-reserved assignments for "
                    "audited history. Defaults to false."
                ),
            )
        ],
        responses=RoleAssignmentPageSerializer,
    )
    def get(self, request: Request) -> Response:
        school_id = _school_id(request)
        _authorise_catalog(request, school_id)
        queryset = RoleAssignment.objects.select_related("role")
        user_id = request.query_params.get("user_id")
        include_revoked = request.query_params.get("include_revoked", "false").lower() == "true"
        if school_id is not None:
            queryset = queryset.filter(school_id=school_id)
        if user_id:
            try:
                queryset = queryset.filter(user_id=UUID(user_id))
            except ValueError:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"user_id": "Must be a UUID."}) from None
        if not include_revoked:
            queryset = queryset.filter(
                effective_role_assignment_q(),
                revoked_at__isnull=True,
            )
        return _paginate(request, queryset, RoleAssignmentSerializer)

    @extend_schema(
        request=RoleAssignmentCreateSerializer,
        responses={201: RoleAssignmentSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = RoleAssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = create_role_assignment(
            actor=request.user,
            user_id=serializer.validated_data["user_id"],
            role_code=serializer.validated_data["role_code"],
            school_id=serializer.validated_data.get("school_id"),
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        assignment = RoleAssignment.objects.select_related("role").get(id=assignment.id)
        return Response(
            RoleAssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


class RoleAssignmentRevokeView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=RoleRevocationSerializer, responses=RoleAssignmentSerializer)
    def post(self, request: Request, assignment_id: UUID) -> Response:
        serializer = RoleRevocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = revoke_role_assignment(
            actor=request.user,
            assignment_id=assignment_id,
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        assignment = RoleAssignment.objects.select_related("role").get(id=assignment.id)
        return Response(RoleAssignmentSerializer(assignment).data)


def _audit_queryset(request: Request) -> tuple[QuerySet[AuditEvent], UUID | None]:
    school_id = _school_id(request)
    if school_id is None:
        activate_platform_access(request.user, "platform.audit.read")
    else:
        activate_school_access(
            request.user,
            school_id,
            ("platform.audit.read", "school.audit.read"),
        )
    queryset = AuditEvent.objects.all()
    if school_id is not None:
        queryset = queryset.filter(school_id=school_id)
    actor_user_id = request.query_params.get("actor_user_id")
    action = request.query_params.get("action")
    outcome = request.query_params.get("outcome")
    query = request.query_params.get("q", "").strip()
    occurred_from = _utc_query_timestamp(request, "occurred_from")
    occurred_before = _utc_query_timestamp(request, "occurred_before")
    if occurred_from and occurred_before and occurred_from >= occurred_before:
        raise ValidationError({"occurred_before": "Must be later than occurred_from."})
    if actor_user_id:
        try:
            queryset = queryset.filter(actor_user_id=UUID(actor_user_id))
        except ValueError:
            raise ValidationError({"actor_user_id": "Must be a UUID."}) from None
    if action:
        queryset = queryset.filter(action=action)
    if outcome:
        queryset = queryset.filter(outcome=outcome)
    if query:
        queryset = queryset.filter(
            Q(action__icontains=query)
            | Q(target_type__icontains=query)
            | Q(target_id__icontains=query)
            | Q(request_id__icontains=query)
        )
    if occurred_from:
        queryset = queryset.filter(created_at__gte=occurred_from)
    if occurred_before:
        queryset = queryset.filter(created_at__lt=occurred_before)
    return queryset, school_id


class AuditEventListView(APIView):
    @extend_schema(
        parameters=_AUDIT_LIST_PARAMETERS,
        responses=AuditEventPageSerializer,
    )
    def get(self, request: Request) -> Response:
        queryset, _ = _audit_queryset(request)
        return _paginate(request, queryset, AuditEventSerializer)


class AuditExportView(APIView):
    throttle_scope = "exports"

    @extend_schema(
        parameters=_AUDIT_FILTER_PARAMETERS,
        responses={(200, "text/csv"): bytes},
    )
    def get(self, request: Request) -> HttpResponse:
        queryset, school_id = _audit_queryset(request)
        if school_id is None:
            activate_platform_access(request.user, "platform.audit.export")
            school = None
        else:
            activate_school_access(
                request.user,
                school_id,
                ("platform.audit.export", "school.audit.export"),
            )
            school = School.objects.filter(id=school_id).first()
        response = HttpResponse(content_type="text/csv")
        timestamp = datetime.now().strftime("%Y%m%dT%H%M%SZ")
        response["Content-Disposition"] = f'attachment; filename="audit-{timestamp}.csv"'
        writer = csv.writer(response)
        writer.writerow(
            [
                "id",
                "created_at",
                "actor_user_id",
                "school_id",
                "action",
                "target_type",
                "target_id",
                "outcome",
                "event_metadata",
                "request_id",
                "ip_address",
            ]
        )
        for event in queryset.iterator(chunk_size=1000):
            writer.writerow(
                map(
                    _csv_safe,
                    [
                        event.id,
                        event.created_at.isoformat(),
                        event.actor_user_id or "",
                        event.school_id or "",
                        event.action,
                        event.target_type,
                        event.target_id,
                        event.outcome,
                        json.dumps(
                            event.event_metadata,
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                        event.request_id,
                        event.ip_address or "",
                    ],
                )
            )
        record_audit_event(
            actor=request.user,
            school=school,
            action="audit.exported",
            target_type="audit_export",
            target_id=request_id(request),
            metadata={"school_id": str(school_id) if school_id else None},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return response
