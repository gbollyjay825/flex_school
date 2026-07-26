from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_types import AuthenticatedRequest as Request
from apps.core.errors import ConflictError, NotFoundError
from apps.core.pagination import StableCursorPagination
from apps.core.requests import request_id, source_ip
from apps.jobs.metrics import queue_metrics
from apps.jobs.models import DeadLetterRecord, OutboxEvent, TaskRun
from apps.jobs.providers.readiness import provider_readiness
from apps.jobs.serializers import (
    DeadLetterPageSerializer,
    DeadLetterRecordSerializer,
    OutboxEventPageSerializer,
    OutboxEventSerializer,
    ProviderReadinessResponseSerializer,
    QueueMetricsSerializer,
    RequeueDeadLetterSerializer,
    TaskRunPageSerializer,
    TaskRunSerializer,
)
from apps.jobs.services import requeue_dead_letter
from apps.rbac.services import activate_platform_access, record_audit_event

_PAGINATION_PARAMETERS = [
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


def _paginate(
    request: Request,
    queryset: QuerySet[Any],
    serializer_class: type,
) -> Response:
    paginator = StableCursorPagination()
    page = cast(list[Any], paginator.paginate_queryset(queryset, request))
    serializer = serializer_class(page, many=True)
    return paginator.get_paginated_response(serializer.data)


class ProviderReadinessView(APIView):
    @extend_schema(responses=ProviderReadinessResponseSerializer)
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.providers.read")
        providers = provider_readiness(probe=False)
        return Response(
            {
                "configuration_ready": all(item.ready for item in providers),
                "probe_performed": False,
                "probe_checked_at": None,
                "providers": [
                    {
                        "provider": item.provider,
                        "configured": item.configured,
                        "configuration_ready": item.ready,
                        "reachable": None,
                        "mode": item.mode,
                        "reason": item.reason,
                    }
                    for item in providers
                ],
            }
        )


class QueueMetricsView(APIView):
    @extend_schema(responses=QueueMetricsSerializer)
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.dashboard.read")
        return Response(queue_metrics())


class OutboxEventListView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("topic", str, required=False),
            *_PAGINATION_PARAMETERS,
        ],
        responses=OutboxEventPageSerializer,
    )
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.dashboard.read")
        queryset = OutboxEvent.objects.all()
        if state := request.query_params.get("status", "").strip():
            queryset = queryset.filter(status=state)
        if topic := request.query_params.get("topic", "").strip():
            queryset = queryset.filter(topic=topic)
        return _paginate(request, queryset, OutboxEventSerializer)


class TaskRunListView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("state", str, required=False),
            OpenApiParameter("task_name", str, required=False),
            *_PAGINATION_PARAMETERS,
        ],
        responses=TaskRunPageSerializer,
    )
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.dashboard.read")
        queryset = TaskRun.objects.all()
        if state := request.query_params.get("state", "").strip():
            queryset = queryset.filter(state=state)
        if task_name := request.query_params.get("task_name", "").strip():
            queryset = queryset.filter(task_name=task_name)
        return _paginate(request, queryset, TaskRunSerializer)


class DeadLetterListView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("include_requeued", bool, required=False),
            *_PAGINATION_PARAMETERS,
        ],
        responses=DeadLetterPageSerializer,
    )
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.dashboard.read")
        queryset = DeadLetterRecord.objects.all()
        include_requeued = request.query_params.get("include_requeued", "false").lower() == "true"
        if not include_requeued:
            queryset = queryset.filter(requeued_at__isnull=True)
        return _paginate(request, queryset, DeadLetterRecordSerializer)


class DeadLetterRequeueView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        request=RequeueDeadLetterSerializer,
        responses={200: OutboxEventSerializer},
    )
    def post(self, request: Request, record_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.jobs.manage")
        serializer = RequeueDeadLetterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                event = requeue_dead_letter(
                    record_id=record_id,
                    actor_reference=str(request.user.id),
                    reason=serializer.validated_data["reason"],
                )
                record_audit_event(
                    actor=request.user,
                    school=None,
                    action="jobs.dead_letter.requeued",
                    target_type="outbox_event",
                    target_id=str(event.id),
                    metadata={
                        "dead_letter_record_id": str(record_id),
                        "reason": serializer.validated_data["reason"],
                    },
                    request_id=request_id(request),
                    ip_address=source_ip(request),
                )
        except DeadLetterRecord.DoesNotExist as exc:
            raise NotFoundError(message="Dead-letter record was not found.") from exc
        except OutboxEvent.DoesNotExist as exc:
            raise NotFoundError(message="Outbox event was not found.") from exc
        except ValueError as exc:
            raise ConflictError(message=str(exc)) from exc
        return Response(OutboxEventSerializer(event).data, status=status.HTTP_200_OK)
