from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Any, cast
from uuid import UUID

from django.db import transaction
from django.db.models import Prefetch, Q, QuerySet
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.access import FinanceAccessScope, finance_access_scope
from apps.core.api_types import AuthenticatedRequest
from apps.core.errors import AppError, ConflictError, NotFoundError, PermissionDeniedError
from apps.core.pagination import StableCursorPagination
from apps.core.requests import read_limited_body, request_id, source_ip
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.models import Membership, MembershipStatus
from apps.jobs.errors import JobError
from apps.jobs.providers.base import ProviderSignatureError
from apps.jobs.providers.paystack import PaystackAdapter
from apps.jobs.services import ingest_verified_webhook
from apps.payments.access import (
    visible_payment_allocations,
    visible_payments,
    visible_receipts,
    visible_reconciliation_cases,
    visible_refund_requests,
)
from apps.payments.clamav import ClamAVAdapter
from apps.payments.config import payments_config
from apps.payments.financials import (
    close_reconciliation_case,
    manually_match_case,
    reverse_allocation,
)
from apps.payments.idempotency import PaymentMutation, begin_payment_mutation
from apps.payments.models import (
    AllocationSource,
    Payment,
    ReceiptUpload,
    ReconciliationCase,
    ReconciliationCaseStatus,
    ReconciliationDecisionKind,
    RefundRequest,
    ScanOutcome,
    SettlementSnapshot,
    SubaccountReadinessSnapshot,
)
from apps.payments.paystack import (
    begin_public_checkout,
    check_subaccount_readiness,
    link_school_subaccount,
    public_checkout_status,
    school_id_for_transaction,
)
from apps.payments.receipts import (
    create_receipt_upload,
    read_receipt_content,
    review_receipt,
)
from apps.payments.refunds import refund_request_for_webhook, request_refund
from apps.payments.serializers import (
    AllocationReversalCreateSerializer,
    AllocationReversalSerializer,
    PaymentAccountStatusSerializer,
    PaymentDetailSerializer,
    PaymentPageSerializer,
    PaymentSerializer,
    ProviderReadinessSerializer,
    PublicCheckoutSerializer,
    ReceiptPageSerializer,
    ReceiptReviewCreateSerializer,
    ReceiptReviewSerializer,
    ReceiptUploadSerializer,
    ReconciliationCasePageSerializer,
    ReconciliationCaseSerializer,
    ReconciliationDecisionCreateSerializer,
    ReconciliationDecisionSerializer,
    RefundRequestCreateSerializer,
    RefundRequestPageSerializer,
    RefundRequestSerializer,
    SchoolPaymentAccountLinkSerializer,
    SettlementPageSerializer,
    SettlementSnapshotSerializer,
    SubaccountReadinessSerializer,
)
from apps.rbac.services import (
    activate_platform_access,
    activate_school_access,
    record_audit_event,
)

AuthenticatedPaymentsRequest = AuthenticatedRequest
logger = logging.getLogger(__name__)
SUPPORTED_PAYSTACK_EVENTS = {
    "charge.success",
    "refund.pending",
    "refund.processing",
    "refund.needs-attention",
    "refund.failed",
    "refund.processed",
}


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
    request: AuthenticatedPaymentsRequest,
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


def _provider_failure(exc: JobError) -> AppError:
    if isinstance(exc, ProviderSignatureError):
        return AppError(
            code=exc.code,
            message="The Paystack webhook signature is invalid.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return AppError(
        code=exc.code,
        message=exc.safe_message,
        status_code=(
            status.HTTP_503_SERVICE_UNAVAILABLE if exc.retryable else status.HTTP_502_BAD_GATEWAY
        ),
    )


def _replay(mutation: PaymentMutation) -> Response | None:
    if mutation.is_replay:
        return Response(mutation.replay_body, status=mutation.replay_status)
    return None


def _complete(
    mutation: PaymentMutation,
    *,
    serializer: Any,
    status_code: int,
) -> Response:
    body = cast(dict[str, Any], json.loads(JSONRenderer().render(serializer.data)))
    mutation.complete(status_code=status_code, response_body=body)
    return Response(body, status=status_code)


class PublicPaystackCheckoutView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_scope = "mutations"

    @extend_schema(request=None, responses={201: PublicCheckoutSerializer})
    def post(self, request: Request, token: str) -> Response:
        if request.data not in ({}, None):
            raise ValidationError(
                {"body": "Public checkout initialization does not accept request fields."}
            )
        try:
            result = begin_public_checkout(
                token=token,
                idempotency_key=request.headers.get("Idempotency-Key", ""),
                request_id=request_id(request),
            )
        except JobError as exc:
            raise _provider_failure(exc) from exc
        return Response(
            PublicCheckoutSerializer(result.checkout).data,
            status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        )


class PublicPaystackCheckoutStatusView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(responses=PublicCheckoutSerializer)
    def get(self, request: Request, token: str, reference: str) -> Response:
        checkout = public_checkout_status(
            token=token,
            reference=reference,
            request_id=request_id(request),
        )
        return Response(PublicCheckoutSerializer(checkout).data)


class PaystackWebhookView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]
    throttle_scope = "webhooks"

    @extend_schema(request=None, responses={200: dict})
    def post(self, request: Request) -> Response:
        raw_body = read_limited_body(request)
        try:
            payload = PaystackAdapter().verify_webhook(
                raw_body,
                request.headers.get("x-paystack-signature", ""),
            )
        except JobError as exc:
            raise _provider_failure(exc) from exc
        event_type = payload.get("event")
        data = payload.get("data")
        if not isinstance(event_type, str) or not isinstance(data, dict):
            raise AppError(
                code="invalid_paystack_webhook",
                message="The Paystack webhook payload is invalid.",
            )
        if event_type not in SUPPORTED_PAYSTACK_EVENTS:
            return Response({"received": True, "ignored": True})
        provider_identity = data.get("id") or data.get("reference")
        identity = (
            str(provider_identity)
            if isinstance(provider_identity, int | str) and not isinstance(provider_identity, bool)
            else hashlib.sha256(raw_body).hexdigest()
        )
        provider_event_id = f"{event_type}:{identity}"[:255]
        if event_type == "charge.success":
            school_id = school_id_for_transaction(data)
        else:
            refund_request = refund_request_for_webhook(data)
            school_id = refund_request.school_id if refund_request is not None else None
        _, _, created = ingest_verified_webhook(
            provider="paystack",
            event_id=provider_event_id,
            event_type=event_type,
            payload=payload,
            school_id=school_id,
            queue="webhooks",
        )
        return Response({"received": True, "duplicate": not created})


class PaymentListView(APIView):
    @extend_schema(
        operation_id="schools_payments_list",
        responses=PaymentPageSerializer,
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        queryset = visible_payments(request.user, school_id)
        query = request.query_params.get("q", "").strip()
        channel = request.query_params.get("channel", "").strip()
        if query:
            queryset = queryset.filter(Q(reference__icontains=query))
        if channel:
            queryset = queryset.filter(channel=channel)
        return _paginate(request, queryset, PaymentSerializer)


class PaymentDetailView(APIView):
    @extend_schema(
        operation_id="schools_payments_retrieve",
        responses=PaymentDetailSerializer,
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        payment_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        try:
            allocations = visible_payment_allocations(
                request.user,
                school_id,
            ).prefetch_related("reversals")
            payment = visible_payments(
                request.user,
                school_id,
                Payment.objects.filter(school_id=school_id).prefetch_related(
                    Prefetch("allocations", queryset=allocations)
                ),
            ).get(id=payment_id)
        except Payment.DoesNotExist as exc:
            raise NotFoundError(message="Payment was not found.") from exc
        return Response(
            PaymentDetailSerializer(
                payment,
                context={
                    "family_scoped": (
                        finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
                    )
                },
            ).data
        )


class PaymentRefundListCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(responses=RefundRequestPageSerializer)
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        payment_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        if not visible_payments(request.user, school_id).filter(id=payment_id).exists():
            raise NotFoundError(message="Payment was not found.")
        queryset = visible_refund_requests(
            request.user,
            school_id,
            RefundRequest.objects.filter(
                school_id=school_id,
                payment_id=payment_id,
            ).prefetch_related("status_history"),
        )
        return _paginate(
            request,
            queryset,
            RefundRequestSerializer,
            serializer_context={
                "family_scoped": (
                    finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
                )
            },
        )

    @extend_schema(
        request=RefundRequestCreateSerializer,
        responses={202: RefundRequestSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        payment_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.payments.manage"),
        )
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/payments/{payment_id}/refunds",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = RefundRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        refund = request_refund(
            school_id=school_id,
            payment_id=payment_id,
            amount_kobo=serializer.validated_data["amount_kobo"],
            reason=serializer.validated_data["reason"],
            actor=request.user,
            idempotency_key_digest=mutation.key_digest,
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=RefundRequestSerializer(refund),
            status_code=status.HTTP_202_ACCEPTED,
        )


class AllocationReversalCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        request=AllocationReversalCreateSerializer,
        responses={201: AllocationReversalSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        allocation_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.payments.manage"),
        )
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route=(
                "/api/v1/schools/{school_id}/payment-allocations/{allocation_id}/reversals"
            ),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = AllocationReversalCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reversal = reverse_allocation(
            school_id=school_id,
            allocation_id=allocation_id,
            amount_kobo=serializer.validated_data["amount_kobo"],
            reason=serializer.validated_data["reason"],
            source=AllocationSource.MANUAL,
            actor=request.user,
            audit_request_id=request_id(request),
            audit_ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=AllocationReversalSerializer(reversal),
            status_code=status.HTTP_201_CREATED,
        )


class ReceiptListCreateView(APIView):
    parser_classes = [MultiPartParser]
    throttle_scope = "mutations"

    @extend_schema(
        operation_id="schools_receipts_list",
        responses=ReceiptPageSerializer,
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        family_scoped = finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
        queryset = visible_receipts(request.user, school_id)
        status_filter = request.query_params.get("status", "").strip()
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return _paginate(
            request,
            queryset,
            ReceiptUploadSerializer,
            serializer_context={"family_scoped": family_scoped},
        )

    @extend_schema(
        operation_id="schools_receipts_create",
        request={"multipart/form-data": dict},
        responses={202: ReceiptUploadSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.payments.manage"),
        )
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/receipts",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        upload = request.FILES.get("file")
        if upload is None:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"file": "A receipt file is required."})
        maximum = payments_config().max_receipt_bytes
        content = upload.read(maximum + 1)
        receipt, created = create_receipt_upload(
            school_id=school_id,
            actor=request.user,
            content=content,
            content_type=str(upload.content_type or ""),
            original_filename=str(upload.name),
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=ReceiptUploadSerializer(receipt),
            status_code=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )


class ReceiptDetailView(APIView):
    @extend_schema(
        operation_id="schools_receipts_retrieve",
        responses=ReceiptUploadSerializer,
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        receipt_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        try:
            receipt = visible_receipts(
                request.user,
                school_id,
                ReceiptUpload.objects.filter(school_id=school_id).prefetch_related(
                    "scan_history",
                    "ocr_suggestions",
                    "reviews",
                ),
            ).get(id=receipt_id)
        except ReceiptUpload.DoesNotExist as exc:
            raise NotFoundError(message="Receipt upload was not found.") from exc
        return Response(
            ReceiptUploadSerializer(
                receipt,
                context={
                    "family_scoped": (
                        finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
                    )
                },
            ).data
        )


class ReceiptFileView(APIView):
    @extend_schema(
        operation_id="schools_receipts_file_retrieve",
        responses={
            (200, "image/png"): bytes,
            (200, "image/jpeg"): bytes,
        },
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        receipt_id: UUID,
    ) -> HttpResponse:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        try:
            receipt = visible_receipts(
                request.user,
                school_id,
                ReceiptUpload.objects.filter(school_id=school_id)
                .select_related("school")
                .prefetch_related("scan_history"),
            ).get(id=receipt_id)
        except ReceiptUpload.DoesNotExist as exc:
            raise NotFoundError(message="Receipt upload was not found.") from exc
        latest_scan = receipt.scan_history.order_by("-created_at", "-id").first()
        if latest_scan is None or latest_scan.outcome != ScanOutcome.CLEAN:
            raise ConflictError(
                code="receipt_not_safe_for_review",
                message="The original receipt is unavailable until its malware scan is clean.",
            )
        try:
            payload = read_receipt_content(receipt)
        except JobError as exc:
            logger.warning(
                "receipt_file_read_failed",
                extra={
                    "receipt_id": str(receipt.id),
                    "error_code": exc.code,
                },
            )
            integrity_failure = exc.code.endswith("checksum_mismatch")
            raise AppError(
                code=(
                    "receipt_integrity_failed" if integrity_failure else "receipt_file_unavailable"
                ),
                message=(
                    "The receipt failed its integrity check."
                    if integrity_failure
                    else "The receipt file is temporarily unavailable."
                ),
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            ) from exc
        actual_checksum = hashlib.sha256(payload).hexdigest()
        if len(payload) != receipt.byte_size or not hmac.compare_digest(
            actual_checksum,
            receipt.checksum_sha256,
        ):
            logger.error(
                "receipt_file_integrity_mismatch",
                extra={"receipt_id": str(receipt.id)},
            )
            raise AppError(
                code="receipt_integrity_failed",
                message="The receipt failed its integrity check.",
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        record_audit_event(
            actor=request.user,
            school=receipt.school,
            action="receipt.file_accessed",
            target_type="receipt_upload",
            target_id=str(receipt.id),
            metadata={
                "checksum_sha256": receipt.checksum_sha256,
                "byte_size": receipt.byte_size,
                "content_type": receipt.content_type,
                "scan_outcome": latest_scan.outcome,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        extension = "png" if receipt.content_type == "image/png" else "jpg"
        response = HttpResponse(payload, content_type=receipt.content_type)
        response["Content-Disposition"] = f'inline; filename="receipt-{receipt.id}.{extension}"'
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Content-SHA256"] = receipt.checksum_sha256
        response["ETag"] = f'"sha256-{receipt.checksum_sha256}"'
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response


class ReceiptReviewCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        request=ReceiptReviewCreateSerializer,
        responses={201: ReceiptReviewSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        receipt_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.payments.manage"),
        )
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/receipts/{receipt_id}/reviews",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = ReceiptReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        review = review_receipt(
            school_id=school_id,
            receipt_id=receipt_id,
            decision=values["decision"],
            actor=request.user,
            suggestion_id=values.get("suggestion_id"),
            confirmed_amount_kobo=values.get("confirmed_amount_kobo"),
            confirmed_reference=values.get("confirmed_reference", ""),
            confirmed_date=values.get("confirmed_date"),
            notes=values.get("notes", ""),
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return _complete(
            mutation,
            serializer=ReceiptReviewSerializer(review),
            status_code=status.HTTP_201_CREATED,
        )


class ReconciliationCaseListView(APIView):
    @extend_schema(responses=ReconciliationCasePageSerializer)
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.payments.read"),
        )
        family_scoped = finance_access_scope(request.user, school_id) == FinanceAccessScope.FAMILY
        queryset = visible_reconciliation_cases(
            request.user,
            school_id,
            ReconciliationCase.objects.filter(school_id=school_id).select_related("payment"),
        )
        status_filter = request.query_params.get("status", "").strip()
        reason = request.query_params.get("reason_code", "").strip()
        if status_filter:
            valid = {choice for choice, _ in ReconciliationCaseStatus.choices}
            if status_filter not in valid:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"status": "Unsupported reconciliation status."})
            queryset = queryset.filter(status=status_filter)
        if reason:
            queryset = queryset.filter(reason_code=reason)
        return _paginate(
            request,
            queryset,
            ReconciliationCaseSerializer,
            serializer_context={"family_scoped": family_scoped},
        )


class ReconciliationDecisionCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        request=ReconciliationDecisionCreateSerializer,
        responses={201: ReconciliationDecisionSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        case_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.payments.manage"),
        )
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route=(
                "/api/v1/schools/{school_id}/reconciliation-cases/{case_id}/decisions"
            ),
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = ReconciliationDecisionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if values["kind"] == ReconciliationDecisionKind.MATCH:
            decision = manually_match_case(
                school_id=school_id,
                case_id=case_id,
                invoice_id=values["invoice_id"],
                amount_kobo=values["amount_kobo"],
                reason=values["reason"],
                actor=request.user,
                idempotency_key_digest=mutation.key_digest,
                request_id=request_id(request),
                ip_address=source_ip(request),
            )
        else:
            decision = close_reconciliation_case(
                school_id=school_id,
                case_id=case_id,
                kind=values["kind"],
                reason=values["reason"],
                actor=request.user,
                idempotency_key_digest=mutation.key_digest,
                request_id=request_id(request),
                ip_address=source_ip(request),
            )
        return _complete(
            mutation,
            serializer=ReconciliationDecisionSerializer(decision),
            status_code=status.HTTP_201_CREATED,
        )


class SettlementListView(APIView):
    @extend_schema(
        operation_id="schools_settlements_list",
        responses=SettlementPageSerializer,
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.settlements.read"),
        )
        queryset = SettlementSnapshot.objects.filter(school_id=school_id)
        provider_status = request.query_params.get("status", "").strip()
        if provider_status:
            queryset = queryset.filter(status=provider_status)
        return _paginate(request, queryset, SettlementSnapshotSerializer)


class SettlementDetailView(APIView):
    @extend_schema(
        operation_id="schools_settlements_retrieve",
        responses=SettlementSnapshotSerializer,
    )
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
        settlement_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.settlements.read"),
        )
        try:
            settlement = SettlementSnapshot.objects.prefetch_related("transactions").get(
                id=settlement_id,
                school_id=school_id,
            )
        except SettlementSnapshot.DoesNotExist as exc:
            raise NotFoundError(message="Settlement snapshot was not found.") from exc
        return Response(SettlementSnapshotSerializer(settlement).data)


class SubaccountReadinessView(APIView):
    throttle_scope = "mutations"

    @extend_schema(responses=SubaccountReadinessSerializer)
    def get(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.read", "school.settlements.read"),
        )
        readiness = (
            SubaccountReadinessSnapshot.objects.filter(school_id=school_id)
            .order_by("-checked_at", "-id")
            .first()
        )
        if readiness is None:
            raise NotFoundError(message="Payment-account readiness has not been checked.")
        return Response(SubaccountReadinessSerializer(readiness).data)

    @extend_schema(request=None, responses={200: SubaccountReadinessSerializer})
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        _authorise_school(
            request,
            school_id,
            ("platform.schools.manage", "school.payments.manage"),
        )
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/schools/{school_id}/payment-account/readiness",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        try:
            _, readiness = check_subaccount_readiness(school_id=school_id)
        except JobError as exc:
            raise _provider_failure(exc) from exc
        return _complete(
            mutation,
            serializer=SubaccountReadinessSerializer(readiness),
            status_code=status.HTTP_200_OK,
        )


class PlatformSchoolPaymentAccountLinkView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        request=SchoolPaymentAccountLinkSerializer,
        responses={200: PaymentAccountStatusSerializer},
    )
    @transaction.atomic
    def post(
        self,
        request: AuthenticatedPaymentsRequest,
        school_id: UUID,
    ) -> Response:
        activate_platform_access(request.user, "platform.schools.manage")
        mutation = begin_payment_mutation(
            request=request,
            school_id=school_id,
            canonical_route="/api/v1/platform/schools/{school_id}/payment-account",
        )
        replay = _replay(mutation)
        if replay is not None:
            return replay
        serializer = SchoolPaymentAccountLinkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            _, readiness = link_school_subaccount(
                school_id=school_id,
                subaccount_code=serializer.validated_data["subaccount_code"],
                reason=serializer.validated_data["reason"],
                actor=request.user,
                request_id=request_id(request),
                ip_address=source_ip(request),
            )
        except JobError as exc:
            raise _provider_failure(exc) from exc
        body = {
            "payment_account_ready": readiness.settlement_ready,
            "active": readiness.active,
            "is_verified": readiness.is_verified,
            "currency": readiness.currency,
            "settlement_schedule": readiness.settlement_schedule,
            "checked_at": readiness.checked_at,
        }
        return _complete(
            mutation,
            serializer=PaymentAccountStatusSerializer(body),
            status_code=status.HTTP_200_OK,
        )


class PaymentProviderReadinessView(APIView):
    @extend_schema(responses=ProviderReadinessSerializer(many=True))
    def get(self, request: AuthenticatedPaymentsRequest) -> Response:
        activate_platform_access(request.user, "platform.providers.read")
        set_platform_context()
        values = [ClamAVAdapter().readiness(probe=True).as_dict()]
        return Response(ProviderReadinessSerializer(values, many=True).data)
