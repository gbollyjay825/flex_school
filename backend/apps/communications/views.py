from __future__ import annotations

import hashlib
import json
from typing import Any, cast
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.communications.idempotency import (
    CommunicationMutation,
    begin_communication_mutation,
)
from apps.communications.models import (
    MessageDeliveryAttempt,
    MessageJob,
    MessageRecipient,
    MessageTemplate,
    SuppressionEvent,
    SuppressionSource,
)
from apps.communications.serializers import (
    CommunicationReasonSerializer,
    MessageDeliveryAttemptPageSerializer,
    MessageDeliveryAttemptSerializer,
    MessageJobCreateSerializer,
    MessageJobPageSerializer,
    MessageJobPreviewSerializer,
    MessageJobScheduleSerializer,
    MessageJobSerializer,
    MessageRecipientPageSerializer,
    MessageRecipientSerializer,
    MessageTemplateCreateSerializer,
    MessageTemplatePageSerializer,
    MessageTemplatePatchSerializer,
    MessageTemplateSerializer,
    SuppressionEventPageSerializer,
    SuppressionEventSerializer,
    SuppressionMutationSerializer,
    WebhookAcceptedSerializer,
)
from apps.communications.services import (
    approve_template,
    cancel_message_job,
    create_message_job,
    create_suppression_event,
    create_template,
    create_template_version,
    queue_message_job,
    retire_template,
    retry_delivery,
    update_template,
)
from apps.communications.templates import render_preview
from apps.core.api_types import AuthenticatedRequest
from apps.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    UnprocessableEntityError,
)
from apps.core.pagination import StableCursorPagination
from apps.core.requests import read_limited_body, request_id, source_ip
from apps.core.tenant import set_platform_context
from apps.jobs.errors import JobError, OutboxPayloadConflictError
from apps.jobs.providers.base import ProviderSignatureError
from apps.jobs.providers.meta import MetaCloudAdapter
from apps.jobs.providers.resend import ResendAdapter
from apps.jobs.services import ingest_verified_webhook
from apps.rbac.services import activate_school_access


def _authorise_read(request: AuthenticatedRequest, school_id: UUID) -> None:
    activate_school_access(
        request.user,
        school_id,
        ("platform.schools.read", "school.messaging.read"),
    )


def _authorise_manage(request: AuthenticatedRequest, school_id: UUID) -> None:
    activate_school_access(
        request.user,
        school_id,
        ("platform.schools.manage", "school.messaging.manage"),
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


def _replay(mutation: CommunicationMutation) -> Response | None:
    if not mutation.is_replay:
        return None
    return Response(mutation.replay_body, status=mutation.replay_status)


def _complete(
    mutation: CommunicationMutation,
    *,
    serializer: Any,
    status_code: int,
) -> Response:
    body = json.loads(JSONRenderer().render(serializer.data))
    mutation.complete(status_code=status_code, response_body=body)
    return Response(body, status=status_code)


class MessageTemplateListCreateView(APIView):
    @extend_schema(
        operation_id="communications_template_list",
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("channel", str, required=False),
            OpenApiParameter("purpose", str, required=False),
            OpenApiParameter("code", str, required=False),
        ],
        responses=MessageTemplatePageSerializer,
    )
    def get(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_read(request, school_id)
        queryset = MessageTemplate.objects.filter(school_id=school_id)
        for key in ("status", "channel", "purpose", "code"):
            if value := request.query_params.get(key, "").strip():
                queryset = queryset.filter(**{key: value})
        return _paginate(request, queryset, MessageTemplateSerializer)

    @extend_schema(
        operation_id="communications_template_create",
        request=MessageTemplateCreateSerializer,
        responses={201: MessageTemplateSerializer},
    )
    @transaction.atomic
    def post(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/message-templates",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = MessageTemplateCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            template = create_template(
                school_id=school_id,
                actor=request.user,
                values=dict(serializer.validated_data),
                request_id=request_id(request),
                ip_address=source_ip(request),
            )
        except IntegrityError as exc:
            raise ConflictError(message="This template code and version already exist.") from exc
        return _complete(
            mutation,
            serializer=MessageTemplateSerializer(template),
            status_code=status.HTTP_201_CREATED,
        )


class MessageTemplateDetailView(APIView):
    @staticmethod
    def _get(school_id: UUID, template_id: UUID) -> MessageTemplate:
        try:
            return MessageTemplate.objects.get(id=template_id, school_id=school_id)
        except MessageTemplate.DoesNotExist as exc:
            raise NotFoundError(message="Message template was not found.") from exc

    @extend_schema(
        operation_id="communications_template_retrieve",
        responses=MessageTemplateSerializer,
    )
    def get(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        template_id: UUID,
    ) -> Response:
        _authorise_read(request, school_id)
        return Response(MessageTemplateSerializer(self._get(school_id, template_id)).data)

    @extend_schema(
        operation_id="communications_template_update",
        request=MessageTemplatePatchSerializer,
        responses=MessageTemplateSerializer,
    )
    @transaction.atomic
    def patch(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        template_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/message-templates/{template_id}"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = MessageTemplatePatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        template = update_template(
            school_id=school_id,
            template_id=template_id,
            actor=request.user,
            values=dict(serializer.validated_data),
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageTemplateSerializer(template),
            status_code=status.HTTP_200_OK,
        )


class MessageTemplateVersionView(APIView):
    @extend_schema(
        operation_id="communications_template_create_version",
        request=None,
        responses={201: MessageTemplateSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        template_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route=(
                "/api/v1/schools/{school_id}/message-templates/{template_id}/versions"
            ),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        template = create_template_version(
            school_id=school_id,
            template_id=template_id,
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageTemplateSerializer(template),
            status_code=status.HTTP_201_CREATED,
        )


class MessageTemplateApproveView(APIView):
    @extend_schema(
        operation_id="communications_template_approve",
        request=None,
        responses=MessageTemplateSerializer,
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        template_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/message-templates/{template_id}/approve"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        try:
            template = approve_template(
                school_id=school_id,
                template_id=template_id,
                actor=request.user,
                request_id=request_id(request),
                ip_address=source_ip(request),
            )
        except IntegrityError as exc:
            raise ConflictError(
                code="invoice_template_already_approved",
                message=(
                    "Retire the active invoice template for this channel before approving another."
                ),
            ) from exc
        return _complete(
            mutation,
            serializer=MessageTemplateSerializer(template),
            status_code=status.HTTP_200_OK,
        )


class MessageTemplateRetireView(APIView):
    @extend_schema(
        operation_id="communications_template_retire",
        request=CommunicationReasonSerializer,
        responses=MessageTemplateSerializer,
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        template_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/message-templates/{template_id}/retire"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = CommunicationReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        template = retire_template(
            school_id=school_id,
            template_id=template_id,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageTemplateSerializer(template),
            status_code=status.HTTP_200_OK,
        )


class MessageJobListCreateView(APIView):
    @extend_schema(
        operation_id="communications_message_job_list",
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("channel", str, required=False),
            OpenApiParameter("audience_kind", str, required=False),
        ],
        responses=MessageJobPageSerializer,
    )
    def get(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_read(request, school_id)
        queryset = MessageJob.objects.filter(school_id=school_id).select_related("template")
        if value := request.query_params.get("status", "").strip():
            queryset = queryset.filter(status=value)
        if value := request.query_params.get("channel", "").strip():
            queryset = queryset.filter(template__channel=value)
        if value := request.query_params.get("audience_kind", "").strip():
            queryset = queryset.filter(audience_kind=value)
        return _paginate(request, queryset, MessageJobSerializer)

    @extend_schema(
        operation_id="communications_message_job_create",
        request=MessageJobCreateSerializer,
        responses={201: MessageJobSerializer},
    )
    @transaction.atomic
    def post(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/message-jobs",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = MessageJobCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        job = create_message_job(
            school_id=school_id,
            template_id=values["template_id"],
            name=values["name"],
            audience_kind=values["audience_kind"],
            target_id=values.get("target_id"),
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageJobSerializer(job),
            status_code=status.HTTP_201_CREATED,
        )


class MessageJobDetailView(APIView):
    @extend_schema(
        operation_id="communications_message_job_retrieve",
        responses=MessageJobSerializer,
    )
    def get(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        job_id: UUID,
    ) -> Response:
        _authorise_read(request, school_id)
        try:
            job = MessageJob.objects.select_related("template").get(
                id=job_id,
                school_id=school_id,
            )
        except MessageJob.DoesNotExist as exc:
            raise NotFoundError(message="Message job was not found.") from exc
        return Response(MessageJobSerializer(job).data)


class MessageJobRecipientListView(APIView):
    @extend_schema(
        operation_id="communications_message_job_recipient_list",
        responses=MessageRecipientPageSerializer,
    )
    def get(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        job_id: UUID,
    ) -> Response:
        _authorise_read(request, school_id)
        if not MessageJob.objects.filter(id=job_id, school_id=school_id).exists():
            raise NotFoundError(message="Message job was not found.")
        queryset = MessageRecipient.objects.filter(
            school_id=school_id,
            message_job_id=job_id,
        ).prefetch_related("delivery_attempts")
        return _paginate(request, queryset, MessageRecipientSerializer)


class MessageJobPreviewView(APIView):
    @extend_schema(
        operation_id="communications_message_job_preview",
        responses=MessageJobPreviewSerializer,
    )
    def get(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        job_id: UUID,
    ) -> Response:
        _authorise_read(request, school_id)
        try:
            job = MessageJob.objects.select_related("template").get(
                id=job_id,
                school_id=school_id,
            )
            recipient = MessageRecipient.objects.filter(message_job=job).order_by("id").first()
        except MessageJob.DoesNotExist as exc:
            raise NotFoundError(message="Message job was not found.") from exc
        if recipient is None:
            raise ConflictError(message="The message job has no recipient snapshot.")
        rendered = render_preview(job.template, recipient.template_context)
        return Response(
            {
                "message_job_id": job.id,
                "channel": job.template.channel,
                "sample_recipient_name": recipient.recipient_name,
                "total_recipients": job.total_recipients,
                **rendered,
            }
        )


class MessageJobDispatchView(APIView):
    @extend_schema(
        operation_id="communications_message_job_dispatch",
        request=MessageJobScheduleSerializer,
        responses=MessageJobSerializer,
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        job_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/message-jobs/{job_id}/dispatch",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = MessageJobScheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = queue_message_job(
            school_id=school_id,
            job_id=job_id,
            actor=request.user,
            scheduled_for=serializer.validated_data.get("scheduled_for"),
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageJobSerializer(job),
            status_code=status.HTTP_200_OK,
        )


class MessageJobCancelView(APIView):
    @extend_schema(
        operation_id="communications_message_job_cancel",
        request=CommunicationReasonSerializer,
        responses=MessageJobSerializer,
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        job_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/message-jobs/{job_id}/cancel",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = CommunicationReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = cancel_message_job(
            school_id=school_id,
            job_id=job_id,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageJobSerializer(job),
            status_code=status.HTTP_200_OK,
        )


class DeliveryAttemptListView(APIView):
    @extend_schema(
        operation_id="communications_delivery_attempt_list",
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("channel", str, required=False),
            OpenApiParameter("message_job_id", OpenApiTypes.UUID, required=False),
        ],
        responses=MessageDeliveryAttemptPageSerializer,
    )
    def get(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_read(request, school_id)
        queryset = (
            MessageDeliveryAttempt.objects.filter(school_id=school_id)
            .select_related("recipient", "recipient__message_job")
            .prefetch_related("events")
        )
        if value := request.query_params.get("status", "").strip():
            queryset = queryset.filter(status=value)
        if value := request.query_params.get("channel", "").strip():
            queryset = queryset.filter(recipient__channel=value)
        if value := request.query_params.get("message_job_id", "").strip():
            try:
                message_job_id = UUID(value)
            except ValueError as exc:
                raise UnprocessableEntityError(
                    details={"message_job_id": "Must be a valid UUID."}
                ) from exc
            queryset = queryset.filter(recipient__message_job_id=message_job_id)
        return _paginate(request, queryset, MessageDeliveryAttemptSerializer)


class DeliveryRetryView(APIView):
    @extend_schema(
        operation_id="communications_delivery_retry",
        request=CommunicationReasonSerializer,
        responses={201: MessageDeliveryAttemptSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedRequest,
        school_id: UUID,
        attempt_id: UUID,
    ) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route=("/api/v1/schools/{school_id}/delivery-attempts/{attempt_id}/retry"),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = CommunicationReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        attempt = retry_delivery(
            school_id=school_id,
            attempt_id=attempt_id,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=MessageDeliveryAttemptSerializer(attempt),
            status_code=status.HTTP_201_CREATED,
        )


class SuppressionListCreateView(APIView):
    @extend_schema(
        operation_id="communications_suppression_event_list",
        parameters=[
            OpenApiParameter("channel", str, required=False),
            OpenApiParameter("action", str, required=False),
        ],
        responses=SuppressionEventPageSerializer,
    )
    def get(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_read(request, school_id)
        queryset = SuppressionEvent.objects.filter(school_id=school_id)
        if value := request.query_params.get("channel", "").strip():
            queryset = queryset.filter(channel=value)
        if value := request.query_params.get("action", "").strip():
            queryset = queryset.filter(action=value)
        return _paginate(request, queryset, SuppressionEventSerializer)

    @extend_schema(
        operation_id="communications_suppression_event_create",
        request=SuppressionMutationSerializer,
        responses={201: SuppressionEventSerializer},
    )
    @transaction.atomic
    def post(self, request: AuthenticatedRequest, school_id: UUID) -> Response:
        _authorise_manage(request, school_id)
        mutation = begin_communication_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/message-suppressions",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = SuppressionMutationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        event = create_suppression_event(
            school_id=school_id,
            channel=values["channel"],
            destination=values["destination"],
            action=values["action"],
            source=SuppressionSource.MANUAL,
            reason=values["reason"],
            actor=request.user,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=SuppressionEventSerializer(event),
            status_code=status.HTTP_201_CREATED,
        )


def _webhook_error(error: JobError) -> AppError:
    if isinstance(error, ProviderSignatureError):
        return AppError(
            code="invalid_webhook_signature",
            message="The webhook signature is invalid.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return AppError(
        code="provider_unavailable",
        message="The webhook provider is not configured or available.",
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class ResendWebhookView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "webhooks"

    @extend_schema(
        operation_id="communications_resend_webhook",
        auth=[],
        request=OpenApiTypes.OBJECT,
        responses={202: WebhookAcceptedSerializer},
    )
    def post(self, request: Request) -> Response:
        raw_body = read_limited_body(request)
        try:
            payload = ResendAdapter().verify_webhook(
                raw_body,
                message_id=request.headers.get("svix-id", ""),
                timestamp=request.headers.get("svix-timestamp", ""),
                signature=request.headers.get("svix-signature", ""),
            )
        except JobError as exc:
            raise _webhook_error(exc) from exc
        set_platform_context()
        data = payload.get("data")
        provider_message_id = (
            str(data.get("email_id") or data.get("id") or "") if isinstance(data, dict) else ""
        )
        row = (
            MessageDeliveryAttempt.objects.filter(
                provider="resend",
                provider_message_id=provider_message_id,
            )
            .values("school_id")
            .first()
        )
        try:
            _, _, created = ingest_verified_webhook(
                provider="resend",
                event_id=request.headers.get("svix-id", ""),
                event_type="delivery",
                payload=payload,
                school_id=row["school_id"] if row else None,
                queue="webhooks",
            )
        except OutboxPayloadConflictError as exc:
            raise ConflictError(
                code="webhook_event_conflict",
                message="This webhook identifier was already used for different content.",
            ) from exc
        except ValueError as exc:
            raise UnprocessableEntityError(
                code="invalid_webhook_payload",
                message="The verified webhook payload is invalid or too large.",
            ) from exc
        return Response(
            {"accepted": True, "duplicate": not created},
            status=status.HTTP_202_ACCEPTED,
        )


class MetaWebhookView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "webhooks"

    @extend_schema(
        operation_id="communications_meta_webhook_verify",
        auth=[],
        parameters=[
            OpenApiParameter("hub.mode", str, required=True),
            OpenApiParameter("hub.verify_token", str, required=True),
            OpenApiParameter("hub.challenge", str, required=True),
        ],
        responses={200: OpenApiTypes.STR},
    )
    def get(self, request: Request) -> HttpResponse:
        try:
            challenge = MetaCloudAdapter().verify_subscription(
                mode=request.query_params.get("hub.mode", ""),
                verify_token=request.query_params.get("hub.verify_token", ""),
                challenge=request.query_params.get("hub.challenge", ""),
            )
        except JobError as exc:
            raise _webhook_error(exc) from exc
        return HttpResponse(challenge, content_type="text/plain", status=200)

    @extend_schema(
        operation_id="communications_meta_webhook",
        auth=[],
        request=OpenApiTypes.OBJECT,
        responses={202: WebhookAcceptedSerializer},
    )
    def post(self, request: Request) -> Response:
        raw_body = read_limited_body(request)
        try:
            payload = MetaCloudAdapter().verify_webhook(
                raw_body,
                request.headers.get("X-Hub-Signature-256", ""),
            )
        except JobError as exc:
            raise _webhook_error(exc) from exc
        set_platform_context()
        event_id = "meta:" + hashlib.sha256(raw_body).hexdigest()
        try:
            _, _, created = ingest_verified_webhook(
                provider="meta",
                event_id=event_id,
                event_type="delivery",
                payload=payload,
                school_id=None,
                queue="webhooks",
            )
        except OutboxPayloadConflictError as exc:
            raise ConflictError(
                code="webhook_event_conflict",
                message="This webhook identifier was already used for different content.",
            ) from exc
        except ValueError as exc:
            raise UnprocessableEntityError(
                code="invalid_webhook_payload",
                message="The verified webhook payload is invalid or too large.",
            ) from exc
        return Response(
            {"accepted": True, "duplicate": not created},
            status=status.HTTP_202_ACCEPTED,
        )
