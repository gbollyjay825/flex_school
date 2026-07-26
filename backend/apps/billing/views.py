from __future__ import annotations

import csv
import hashlib
import hmac
import json
import logging
from typing import Any, cast
from uuid import UUID

from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.access import (
    FinanceAccessScope,
    finance_access_scope,
    require_unscoped_finance_access,
    visible_billing_documents,
    visible_invoices,
    visible_payment_links,
)
from apps.billing.idempotency import BillingMutation, begin_billing_mutation
from apps.billing.models import (
    BatchRunKind,
    BillingDocument,
    FeeSchedule,
    FeeScheduleItem,
    FeeScheduleStatus,
    Invoice,
    InvoiceBatch,
    InvoiceState,
    PublicLinkAccessOutcome,
    PublicPaymentLink,
)
from apps.billing.serializers import (
    BillingDocumentSerializer,
    DeliveryRetrySerializer,
    FeeScheduleCreateSerializer,
    FeeScheduleItemSerializer,
    FeeSchedulePageSerializer,
    FeeSchedulePatchSerializer,
    FeeScheduleSerializer,
    InvoiceAdjustmentCreateSerializer,
    InvoiceAdjustmentSerializer,
    InvoiceBatchCreateSerializer,
    InvoiceBatchPageSerializer,
    InvoiceBatchPreviewSerializer,
    InvoiceBatchRunSerializer,
    InvoiceBatchSerializer,
    InvoiceDeliveryEventSerializer,
    InvoiceDetailSerializer,
    InvoiceListSerializer,
    InvoicePageSerializer,
    InvoiceVoidEventSerializer,
    PublicPaymentLinkCreatedSerializer,
    PublicPaymentLinkCreateSerializer,
    PublicPaymentLinkPageSerializer,
    PublicPaymentLinkSerializer,
    ReasonSerializer,
)
from apps.billing.services import (
    create_fee_schedule_version,
    create_invoice_adjustment,
    create_public_payment_link,
    generate_invoice_document,
    generate_statement_document,
    preview_invoice_batch,
    publish_fee_schedule,
    queue_invoice_batch,
    queue_invoice_delivery_retry,
    resolve_public_payment_link,
    revoke_public_payment_link,
    void_invoice,
)
from apps.billing.tokens import payment_link_token
from apps.core.api_types import AuthenticatedRequest
from apps.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from apps.core.pagination import StableCursorPagination
from apps.core.requests import request_id, source_ip
from apps.core.tenant import set_school_context
from apps.identity.models import Membership, MembershipStatus, School
from apps.rbac.services import activate_school_access, record_audit_event

logger = logging.getLogger(__name__)
AuthenticatedBillingRequest = AuthenticatedRequest


def _paginate(
    request: Request,
    queryset: QuerySet[Any],
    serializer_class: type,
    *,
    serializer_context: dict[str, Any] | None = None,
) -> Response:
    paginator = StableCursorPagination()
    page = cast(list[Any], paginator.paginate_queryset(queryset, request))
    serializer = serializer_class(
        page,
        many=True,
        context=serializer_context or {},
    )
    return paginator.get_paginated_response(serializer.data)


def _authorise_school(
    request: AuthenticatedBillingRequest,
    school_id: UUID,
    permission_codes: tuple[str, ...],
) -> None:
    try:
        activate_school_access(request.user, school_id, permission_codes)
    except PermissionDeniedError as exc:
        set_school_context(school_id)
        is_member = Membership.objects.filter(
            school_id=school_id,
            user=request.user,
            status=MembershipStatus.ACTIVE,
        ).exists()
        if is_member:
            raise
        raise NotFoundError() from exc


def _replay(mutation: BillingMutation) -> Response | None:
    if mutation.is_replay:
        return Response(mutation.replay_body, status=mutation.replay_status)
    return None


def _complete(
    mutation: BillingMutation,
    *,
    serializer: Any,
    status_code: int,
) -> Response:
    body = json.loads(JSONRenderer().render(serializer.data))
    mutation.complete(status_code=status_code, response_body=body)
    return Response(body, status=status_code)


class FeeScheduleListCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        operation_id="school_fee_schedule_list",
        responses=FeeSchedulePageSerializer,
    )
    def get(self, request: AuthenticatedBillingRequest, school_id: UUID) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.fee_schedules.read"),
        )
        queryset = FeeSchedule.objects.filter(school_id=school_id).prefetch_related("items")
        status_filter = request.query_params.get("status")
        scope_filter = request.query_params.get("scope")
        query = request.query_params.get("q", "").strip()
        if status_filter:
            valid = {choice for choice, _ in FeeScheduleStatus.choices}
            if status_filter not in valid:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"status": f"Must be one of: {', '.join(sorted(valid))}."})
            queryset = queryset.filter(status=status_filter)
        if scope_filter:
            queryset = queryset.filter(scope=scope_filter)
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(description__icontains=query))
        return _paginate(request, queryset, FeeScheduleSerializer)

    @extend_schema(
        request=FeeScheduleCreateSerializer,
        responses={201: FeeScheduleSerializer},
    )
    @transaction.atomic
    def post(self, request: AuthenticatedBillingRequest, school_id: UUID) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/fee-schedules",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = FeeScheduleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        values = dict(serializer.validated_data)
        items = values.pop("items")
        schedule = FeeSchedule.objects.create(
            school=school,
            created_by=request.user,
            **values,
        )
        created_items = [
            FeeScheduleItem(
                school=school,
                schedule=schedule,
                **{**item, "code": str(item["code"]).strip().lower()},
            )
            for item in items
        ]
        FeeScheduleItem.objects.bulk_create(created_items)
        record_audit_event(
            actor=request.user,
            school=school,
            action="fee_schedule.created",
            target_type="fee_schedule",
            target_id=str(schedule.id),
            metadata={"version": schedule.version, "item_count": len(items)},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        for item in created_items:
            record_audit_event(
                actor=request.user,
                school=school,
                action="fee_schedule_item.created",
                target_type="fee_schedule_item",
                target_id=str(item.id),
                metadata={
                    "schedule_id": str(schedule.id),
                    "schedule_version": schedule.version,
                    "amount_kobo": item.amount_kobo,
                    "mandatory": item.mandatory,
                    "sort_order": item.sort_order,
                },
                request_id=request_id(request),
                ip_address=source_ip(request),
            )
        schedule = FeeSchedule.objects.prefetch_related("items").get(id=schedule.id)
        return _complete(
            mutation,
            serializer=FeeScheduleSerializer(schedule),
            status_code=status.HTTP_201_CREATED,
        )


class FeeScheduleDetailView(APIView):
    @staticmethod
    def _get(school_id: UUID, schedule_id: UUID) -> FeeSchedule:
        try:
            return FeeSchedule.objects.prefetch_related("items").get(
                id=schedule_id,
                school_id=school_id,
            )
        except FeeSchedule.DoesNotExist as exc:
            raise NotFoundError(message="Fee schedule was not found.") from exc

    @extend_schema(
        operation_id="school_fee_schedule_retrieve",
        responses=FeeScheduleSerializer,
    )
    def get(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.fee_schedules.read"),
        )
        return Response(FeeScheduleSerializer(self._get(school_id, schedule_id)).data)

    @extend_schema(request=FeeSchedulePatchSerializer, responses=FeeScheduleSerializer)
    @transaction.atomic
    def patch(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/fee-schedules/{schedule_id}"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        schedule = self._get(school_id, schedule_id)
        if schedule.status != FeeScheduleStatus.DRAFT:
            raise ConflictError(message="Published fee schedules are immutable.")
        serializer = FeeSchedulePatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        effective_from = serializer.validated_data.get(
            "effective_from",
            schedule.effective_from,
        )
        effective_to = serializer.validated_data.get("effective_to", schedule.effective_to)
        if effective_from and effective_to and effective_to < effective_from:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"effective_to": "Must be on or after effective_from."})
        changed = sorted(serializer.validated_data)
        for field, value in serializer.validated_data.items():
            setattr(schedule, field, value)
        schedule.save()
        record_audit_event(
            actor=request.user,
            school=schedule.school,
            action="fee_schedule.updated",
            target_type="fee_schedule",
            target_id=str(schedule.id),
            metadata={"changed_fields": changed},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=FeeScheduleSerializer(schedule),
            status_code=status.HTTP_200_OK,
        )


class FeeScheduleItemCreateView(APIView):
    @extend_schema(request=FeeScheduleItemSerializer, responses={201: FeeScheduleItemSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/fee-schedules/{schedule_id}/items"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        try:
            schedule = FeeSchedule.objects.get(id=schedule_id, school_id=school_id)
        except FeeSchedule.DoesNotExist as exc:
            raise NotFoundError(message="Fee schedule was not found.") from exc
        if schedule.status != FeeScheduleStatus.DRAFT:
            raise ConflictError(message="Published fee schedule items are immutable.")
        serializer = FeeScheduleItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = serializer.save(school_id=school_id, schedule=schedule)
        except IntegrityError as exc:
            raise ConflictError(message="A fee item with this code already exists.") from exc
        record_audit_event(
            actor=request.user,
            school=schedule.school,
            action="fee_schedule_item.created",
            target_type="fee_schedule_item",
            target_id=str(item.id),
            metadata={
                "schedule_id": str(schedule.id),
                "schedule_version": schedule.version,
                "amount_kobo": item.amount_kobo,
                "mandatory": item.mandatory,
                "sort_order": item.sort_order,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=FeeScheduleItemSerializer(item),
            status_code=status.HTTP_201_CREATED,
        )


class FeeScheduleItemDetailView(APIView):
    @staticmethod
    def _get(school_id: UUID, schedule_id: UUID, item_id: UUID) -> FeeScheduleItem:
        try:
            return FeeScheduleItem.objects.select_related("schedule").get(
                id=item_id,
                schedule_id=schedule_id,
                school_id=school_id,
            )
        except FeeScheduleItem.DoesNotExist as exc:
            raise NotFoundError(message="Fee schedule item was not found.") from exc

    @extend_schema(request=FeeScheduleItemSerializer, responses=FeeScheduleItemSerializer)
    @transaction.atomic
    def patch(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
        item_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=(
                "/api/v1/schools/{school_id}/fee-schedules/{schedule_id}/items/{item_id}"
            ),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        item = self._get(school_id, schedule_id, item_id)
        if item.schedule.status != FeeScheduleStatus.DRAFT:
            raise ConflictError(message="Published fee schedule items are immutable.")
        serializer = FeeScheduleItemSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changed_fields = sorted(serializer.validated_data)
        try:
            item = serializer.save()
        except IntegrityError as exc:
            raise ConflictError(message="A fee item with this code already exists.") from exc
        record_audit_event(
            actor=request.user,
            school=item.schedule.school,
            action="fee_schedule_item.updated",
            target_type="fee_schedule_item",
            target_id=str(item.id),
            metadata={
                "schedule_id": str(item.schedule_id),
                "schedule_version": item.schedule.version,
                "changed_fields": changed_fields,
                "amount_kobo": item.amount_kobo,
                "mandatory": item.mandatory,
                "sort_order": item.sort_order,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=FeeScheduleItemSerializer(item),
            status_code=status.HTTP_200_OK,
        )

    @extend_schema(responses={204: None})
    @transaction.atomic
    def delete(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
        item_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=(
                "/api/v1/schools/{school_id}/fee-schedules/{schedule_id}/items/{item_id}"
            ),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        item = self._get(school_id, schedule_id, item_id)
        if item.schedule.status != FeeScheduleStatus.DRAFT:
            raise ConflictError(message="Published fee schedule items are immutable.")
        audit_metadata = {
            "schedule_id": str(item.schedule_id),
            "schedule_version": item.schedule.version,
            "amount_kobo": item.amount_kobo,
            "mandatory": item.mandatory,
            "sort_order": item.sort_order,
        }
        school = item.schedule.school
        item.delete()
        record_audit_event(
            actor=request.user,
            school=school,
            action="fee_schedule_item.deleted",
            target_type="fee_schedule_item",
            target_id=str(item_id),
            metadata=audit_metadata,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        mutation.complete(status_code=status.HTTP_204_NO_CONTENT, response_body={})
        return Response(status=status.HTTP_204_NO_CONTENT)


class FeeSchedulePublishView(APIView):
    @extend_schema(request=None, responses=FeeScheduleSerializer)
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/fee-schedules/{schedule_id}/publish"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        schedule = publish_fee_schedule(
            school_id=school_id,
            schedule_id=schedule_id,
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=FeeScheduleSerializer(schedule),
            status_code=status.HTTP_200_OK,
        )


class FeeScheduleVersionView(APIView):
    @extend_schema(request=None, responses={201: FeeScheduleSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        schedule_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.fee_schedules.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/fee-schedules/{schedule_id}/versions"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        schedule = create_fee_schedule_version(
            school_id=school_id,
            schedule_id=schedule_id,
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        schedule = FeeSchedule.objects.prefetch_related("items").get(id=schedule.id)
        return _complete(
            mutation,
            serializer=FeeScheduleSerializer(schedule),
            status_code=status.HTTP_201_CREATED,
        )


class InvoiceBatchListCreateView(APIView):
    @extend_schema(
        operation_id="school_invoice_batch_list",
        responses=InvoiceBatchPageSerializer,
    )
    def get(self, request: AuthenticatedBillingRequest, school_id: UUID) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        require_unscoped_finance_access(request.user, school_id)
        queryset = InvoiceBatch.objects.filter(school_id=school_id)
        status_filter = request.query_params.get("status")
        query = request.query_params.get("q", "").strip()
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(notes__icontains=query))
        return _paginate(request, queryset, InvoiceBatchSerializer)

    @extend_schema(request=InvoiceBatchCreateSerializer, responses={201: InvoiceBatchSerializer})
    @transaction.atomic
    def post(self, request: AuthenticatedBillingRequest, school_id: UUID) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/invoice-batches",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = InvoiceBatchCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            schedule = FeeSchedule.objects.get(
                id=serializer.validated_data["fee_schedule_id"],
                school_id=school_id,
                status=FeeScheduleStatus.PUBLISHED,
            )
        except FeeSchedule.DoesNotExist as exc:
            raise NotFoundError(message="Published fee schedule was not found.") from exc
        batch = InvoiceBatch.objects.create(
            school_id=school_id,
            fee_schedule=schedule,
            fee_schedule_version=schedule.version,
            name=serializer.validated_data["name"],
            due_date=serializer.validated_data["due_date"],
            notes=serializer.validated_data.get("notes", ""),
            created_by=request.user,
        )
        record_audit_event(
            actor=request.user,
            school=schedule.school,
            action="invoice_batch.created",
            target_type="invoice_batch",
            target_id=str(batch.id),
            metadata={"fee_schedule_id": str(schedule.id), "due_date": batch.due_date.isoformat()},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=InvoiceBatchSerializer(batch),
            status_code=status.HTTP_201_CREATED,
        )


class InvoiceBatchDetailView(APIView):
    @extend_schema(
        operation_id="school_invoice_batch_retrieve",
        responses=InvoiceBatchSerializer,
    )
    def get(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        batch_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        require_unscoped_finance_access(request.user, school_id)
        try:
            batch = InvoiceBatch.objects.get(id=batch_id, school_id=school_id)
        except InvoiceBatch.DoesNotExist as exc:
            raise NotFoundError(message="Invoice batch was not found.") from exc
        return Response(InvoiceBatchSerializer(batch).data)


class InvoiceBatchPreviewView(APIView):
    @extend_schema(request=InvoiceBatchPreviewSerializer, responses=InvoiceBatchSerializer)
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        batch_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/invoice-batches/{batch_id}/preview"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = InvoiceBatchPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        batch = preview_invoice_batch(
            school_id=school_id,
            batch_id=batch_id,
            student_ids=serializer.validated_data["student_ids"],
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=InvoiceBatchSerializer(batch),
            status_code=status.HTTP_200_OK,
        )


class InvoiceBatchIssueView(APIView):
    @extend_schema(request=None, responses={202: InvoiceBatchRunSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        batch_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.issue"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/invoice-batches/{batch_id}/issue"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        run = queue_invoice_batch(
            school_id=school_id,
            batch_id=batch_id,
            actor=request.user,
            kind=BatchRunKind.ISSUE,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=InvoiceBatchRunSerializer(run),
            status_code=status.HTTP_202_ACCEPTED,
        )


class InvoiceBatchRetryView(APIView):
    @extend_schema(request=ReasonSerializer, responses={202: InvoiceBatchRunSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        batch_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.issue"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/invoice-batches/{batch_id}/retry"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run = queue_invoice_batch(
            school_id=school_id,
            batch_id=batch_id,
            actor=request.user,
            kind=BatchRunKind.RETRY,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=InvoiceBatchRunSerializer(run),
            status_code=status.HTTP_202_ACCEPTED,
        )


def _csv_safe(value: Any) -> str:
    rendered = str(value)
    if rendered.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{rendered}"
    return rendered


class InvoiceBatchFailureExportView(APIView):
    throttle_scope = "exports"

    @extend_schema(responses={(200, "text/csv"): bytes})
    @transaction.atomic
    def get(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        batch_id: UUID,
    ) -> HttpResponse:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        require_unscoped_finance_access(request.user, school_id)
        try:
            batch = InvoiceBatch.objects.select_related("school").get(
                id=batch_id,
                school_id=school_id,
            )
        except InvoiceBatch.DoesNotExist as exc:
            raise NotFoundError(message="Invoice batch was not found.") from exc
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="invoice-batch-{batch.id}-failures.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(
            [
                "student_id",
                "student_number",
                "student_name",
                "attempt_count",
                "error_code",
                "error_message",
            ]
        )
        for recipient in batch.recipients.filter(status="failed").iterator(chunk_size=1000):
            snapshot = recipient.recipient_snapshot
            writer.writerow(
                [
                    recipient.student_id,
                    _csv_safe(snapshot.get("student_number", "")),
                    _csv_safe(snapshot.get("student_name", "")),
                    recipient.attempt_count,
                    recipient.error_code,
                    _csv_safe(recipient.error_message),
                ]
            )
        record_audit_event(
            actor=request.user,
            school=batch.school,
            action="invoice_batch.failures_exported",
            target_type="invoice_batch",
            target_id=str(batch.id),
            metadata={},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return response


class InvoiceListView(APIView):
    @extend_schema(
        operation_id="school_invoice_list",
        responses=InvoicePageSerializer,
    )
    def get(self, request: AuthenticatedBillingRequest, school_id: UUID) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        queryset = visible_invoices(request.user, school_id)
        state_filter = request.query_params.get("state")
        student_id = request.query_params.get("student_id")
        query = request.query_params.get("q", "").strip()
        if state_filter:
            valid = {choice for choice, _ in InvoiceState.choices}
            if state_filter not in valid:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"state": f"Must be one of: {', '.join(sorted(valid))}."})
            queryset = queryset.filter(state=state_filter)
        if student_id:
            try:
                queryset = queryset.filter(student_id=UUID(student_id))
            except ValueError:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"student_id": "Must be a UUID."}) from None
        if query:
            queryset = queryset.filter(
                Q(invoice_number__icontains=query)
                | Q(recipient_snapshot__student_name__icontains=query)
                | Q(recipient_snapshot__student_number__icontains=query)
            )
        return _paginate(request, queryset, InvoiceListSerializer)


class InvoiceDetailView(APIView):
    @extend_schema(
        operation_id="school_invoice_retrieve",
        responses=InvoiceDetailSerializer,
    )
    def get(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        try:
            invoice = visible_invoices(
                request.user,
                school_id,
                Invoice.objects.prefetch_related(
                    "adjustments",
                    "state_history",
                    "delivery_history",
                ).filter(school_id=school_id),
            ).get(id=invoice_id)
        except Invoice.DoesNotExist as exc:
            raise NotFoundError(message="Invoice was not found.") from exc
        return Response(
            InvoiceDetailSerializer(
                invoice,
                context={
                    "family_scoped": (
                        finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
                    )
                },
            ).data
        )


class InvoiceAdjustmentCreateView(APIView):
    @extend_schema(
        request=InvoiceAdjustmentCreateSerializer,
        responses={201: InvoiceAdjustmentSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/invoices/{invoice_id}/adjustments"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = InvoiceAdjustmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        adjustment = create_invoice_adjustment(
            school_id=school_id,
            invoice_id=invoice_id,
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
            **serializer.validated_data,
        )
        return _complete(
            mutation,
            serializer=InvoiceAdjustmentSerializer(adjustment),
            status_code=status.HTTP_201_CREATED,
        )


class InvoiceVoidView(APIView):
    @extend_schema(request=ReasonSerializer, responses={201: InvoiceVoidEventSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/invoices/{invoice_id}/void",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event = void_invoice(
            school_id=school_id,
            invoice_id=invoice_id,
            reason=serializer.validated_data["reason"],
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=InvoiceVoidEventSerializer(event),
            status_code=status.HTTP_201_CREATED,
        )


class InvoiceDeliveryRetryView(APIView):
    @extend_schema(request=DeliveryRetrySerializer, responses={202: InvoiceDeliveryEventSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/invoices/{invoice_id}/delivery-retries"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = DeliveryRetrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event = queue_invoice_delivery_retry(
            school_id=school_id,
            invoice_id=invoice_id,
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
            **serializer.validated_data,
        )
        return _complete(
            mutation,
            serializer=InvoiceDeliveryEventSerializer(event),
            status_code=status.HTTP_202_ACCEPTED,
        )


class InvoiceDocumentGenerateView(APIView):
    @extend_schema(request=None, responses={201: BillingDocumentSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        if not visible_invoices(request.user, school_id).filter(id=invoice_id).exists():
            raise NotFoundError(message="Invoice was not found.")
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/invoices/{invoice_id}/pdf",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        document = generate_invoice_document(
            school_id=school_id,
            invoice_id=invoice_id,
            actor=request.user,
        )
        record_audit_event(
            actor=request.user,
            school=document.school,
            action="billing_document.generated",
            target_type="billing_document",
            target_id=str(document.id),
            metadata={
                "document_type": document.document_type,
                "checksum_sha256": document.checksum_sha256,
                "byte_size": document.byte_size,
                "source_type": "invoice",
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=BillingDocumentSerializer(document),
            status_code=status.HTTP_201_CREATED,
        )


class StatementDocumentGenerateView(APIView):
    @extend_schema(request=None, responses={201: BillingDocumentSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        student_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        if not visible_invoices(request.user, school_id).filter(student_id=student_id).exists():
            raise NotFoundError(message="No invoices were found for this student.")
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/students/{student_id}/statement"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        document = generate_statement_document(
            school_id=school_id,
            student_id=student_id,
            actor=request.user,
        )
        record_audit_event(
            actor=request.user,
            school=document.school,
            action="billing_document.generated",
            target_type="billing_document",
            target_id=str(document.id),
            metadata={
                "document_type": document.document_type,
                "checksum_sha256": document.checksum_sha256,
                "byte_size": document.byte_size,
                "source_type": "student_statement",
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=BillingDocumentSerializer(document),
            status_code=status.HTTP_201_CREATED,
        )


class BillingDocumentDownloadView(APIView):
    @extend_schema(responses={(200, "application/pdf"): bytes})
    def get(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        document_id: UUID,
    ) -> HttpResponse:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        try:
            document = visible_billing_documents(request.user, school_id).get(id=document_id)
        except BillingDocument.DoesNotExist as exc:
            raise NotFoundError(message="Billing document was not found.") from exc
        try:
            with default_storage.open(document.storage_key, "rb") as stored:
                payload = stored.read()
        except Exception as exc:
            logger.exception(
                "billing_document_read_failed",
                extra={"document_id": str(document.id)},
            )
            raise AppError(
                code="document_unavailable",
                message="The document is temporarily unavailable.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            ) from exc
        actual_checksum = hashlib.sha256(payload).hexdigest()
        if not hmac.compare_digest(actual_checksum, document.checksum_sha256):
            logger.error(
                "billing_document_checksum_mismatch",
                extra={"document_id": str(document.id)},
            )
            raise AppError(
                code="document_integrity_failed",
                message="The document failed its integrity check.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        record_audit_event(
            actor=request.user,
            school=document.school,
            action="billing_document.downloaded",
            target_type="billing_document",
            target_id=str(document.id),
            metadata={
                "document_type": document.document_type,
                "checksum_sha256": document.checksum_sha256,
                "byte_size": document.byte_size,
                "content_type": document.content_type,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        response = HttpResponse(payload, content_type=document.content_type)
        response["Content-Disposition"] = (
            f'inline; filename="{document.document_type}-{document.id}.pdf"'
        )
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Content-SHA256"] = document.checksum_sha256
        response["ETag"] = f'"sha256-{document.checksum_sha256}"'
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


class InvoicePaymentLinkListCreateView(APIView):
    @extend_schema(responses=PublicPaymentLinkPageSerializer)
    def get(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.invoices.read"),
        )
        if not visible_invoices(request.user, school_id).filter(id=invoice_id).exists():
            raise NotFoundError(message="Invoice was not found.")
        family_scoped = finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
        queryset = visible_payment_links(
            request.user,
            school_id,
            PublicPaymentLink.objects.filter(
                school_id=school_id,
                invoice_id=invoice_id,
            ),
        )
        return _paginate(
            request,
            queryset,
            PublicPaymentLinkSerializer,
            serializer_context={"family_scoped": family_scoped},
        )

    @extend_schema(
        request=PublicPaymentLinkCreateSerializer,
        responses={201: PublicPaymentLinkCreatedSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        invoice_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/invoices/{invoice_id}/payment-links"),
        )
        if mutation.is_replay:
            link_id = UUID(str(mutation.replay_body["payment_link_id"]))
            try:
                link = PublicPaymentLink.objects.get(
                    id=link_id,
                    invoice_id=invoice_id,
                    school_id=school_id,
                )
            except PublicPaymentLink.DoesNotExist as exc:
                raise ConflictError(
                    code="idempotency_result_missing",
                    message="The original payment-link result is unavailable.",
                ) from exc
            body = dict(PublicPaymentLinkSerializer(link).data)
            body["token"] = payment_link_token(link.id)
            return Response(body, status=mutation.replay_status)
        serializer = PublicPaymentLinkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        link, token = create_public_payment_link(
            school_id=school_id,
            invoice_id=invoice_id,
            expires_at=serializer.validated_data["expires_at"],
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        body = dict(PublicPaymentLinkSerializer(link).data)
        body["token"] = token
        mutation.complete(
            status_code=status.HTTP_201_CREATED,
            response_body={"payment_link_id": str(link.id)},
        )
        return Response(body, status=status.HTTP_201_CREATED)


class PublicPaymentLinkRevokeView(APIView):
    @extend_schema(request=ReasonSerializer, responses=PublicPaymentLinkSerializer)
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedBillingRequest,
        school_id: UUID,
        link_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.invoices.manage"),
        )
        mutation = begin_billing_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/payment-links/{link_id}/revoke"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        link = revoke_public_payment_link(
            school_id=school_id,
            link_id=link_id,
            reason=serializer.validated_data["reason"],
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=PublicPaymentLinkSerializer(link),
            status_code=status.HTTP_200_OK,
        )


class PublicPaymentLinkView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(auth=[], responses={200: dict[str, Any], 404: dict[str, Any]})
    @transaction.atomic
    def get(self, request: Request, token: str) -> Response:
        link, outcome = resolve_public_payment_link(
            token=token,
            request_id=request_id(request),
        )
        if link is None or outcome != PublicLinkAccessOutcome.VIEWED:
            response = Response(
                {
                    "error": {
                        "code": "not_found",
                        "message": "The requested resource was not found.",
                        "details": {},
                        "request_id": request_id(request),
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        else:
            invoice = link.invoice
            response = Response(
                {
                    "invoice": {
                        "id": str(invoice.id),
                        "invoice_number": invoice.invoice_number,
                        "currency": invoice.currency,
                        "amount_due_kobo": invoice.balance_kobo,
                        "due_date": invoice.due_date.isoformat(),
                        "state": invoice.state,
                    },
                    "school": {"name": link.school.name},
                }
            )
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response
