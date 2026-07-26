from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.models import User
from apps.jobs.errors import JobError
from apps.jobs.providers.paystack import PaystackAdapter, PaystackPage
from apps.jobs.services import enqueue_outbox
from apps.payments.financials import apply_payment_reversal
from apps.payments.models import (
    Payment,
    PaymentReversal,
    RefundRequest,
    RefundStatus,
    RefundStatusEvent,
)
from apps.payments.paystack import canonical_digest, provider_datetime
from apps.payments.topics import REFUND_CREATE_TOPIC, REFUND_VERIFY_TOPIC
from apps.rbac.services import record_audit_event

STATUS_MAP = {
    "pending": RefundStatus.PENDING,
    "processing": RefundStatus.PROCESSING,
    "needs-attention": RefundStatus.NEEDS_ATTENTION,
    "needs_attention": RefundStatus.NEEDS_ATTENTION,
    "failed": RefundStatus.FAILED,
    "processed": RefundStatus.PROCESSED,
}


@dataclass(frozen=True)
class RefundUpdateResult:
    refund_request: RefundRequest
    event: RefundStatusEvent
    created: bool


def _latest_status(refund_request: RefundRequest) -> str:
    event = refund_request.status_history.order_by("-effective_at", "-created_at", "-id").first()
    return event.status if event is not None else RefundStatus.REQUESTED


def _active_requested_amount(payment: Payment) -> int:
    total = 0
    for refund_request in payment.refund_requests.prefetch_related("status_history"):
        if _latest_status(refund_request) not in {
            RefundStatus.FAILED,
            RefundStatus.PROCESSED,
        }:
            total += refund_request.amount_kobo
    return total


@transaction.atomic
def request_refund(
    *,
    school_id: UUID,
    payment_id: UUID,
    amount_kobo: int,
    reason: str,
    actor: User,
    idempotency_key_digest: str,
    request_id: str,
    ip_address: str | None,
) -> RefundRequest:
    set_school_context(school_id)
    clean_reason = reason.strip()
    if amount_kobo <= 0:
        raise ConflictError(
            code="invalid_refund_amount",
            message="Refund amount must be positive.",
        )
    if len(clean_reason) < 5:
        raise ConflictError(
            code="refund_reason_required",
            message="A refund reason of at least five characters is required.",
        )
    existing = RefundRequest.objects.filter(
        school_id=school_id,
        idempotency_key_digest=idempotency_key_digest,
    ).first()
    if existing is not None:
        if existing.payment_id != payment_id or existing.amount_kobo != amount_kobo:
            raise ConflictError(
                code="idempotency_key_reused",
                message="This Idempotency-Key was already used for another refund.",
            )
        return existing
    try:
        payment = (
            Payment.objects.select_for_update()
            .select_related("school")
            .get(
                id=payment_id,
                school_id=school_id,
            )
        )
    except Payment.DoesNotExist as exc:
        raise NotFoundError(message="Payment was not found.") from exc
    reversed_amount = int(
        PaymentReversal.objects.filter(payment=payment).aggregate(
            total=Coalesce(Sum("amount_kobo"), 0)
        )["total"]
    )
    available = payment.amount_kobo - reversed_amount - _active_requested_amount(payment)
    if amount_kobo > available:
        raise ConflictError(
            code="refund_amount_exceeded",
            message="The refund exceeds the unrefunded payment amount.",
            details={"available_kobo": available},
        )
    refund_request = RefundRequest.objects.create(
        school_id=school_id,
        payment=payment,
        amount_kobo=amount_kobo,
        reason=clean_reason,
        operation_reference=f"RF-{uuid.uuid4().hex.upper()}",
        idempotency_key_digest=idempotency_key_digest,
        requested_by=actor,
    )
    RefundStatusEvent.objects.create(
        school_id=school_id,
        refund_request=refund_request,
        status=RefundStatus.REQUESTED,
        provider_event_id=f"request:{refund_request.id}",
        effective_at=timezone.now(),
    )
    enqueue_outbox(
        topic=REFUND_CREATE_TOPIC,
        deduplication_key=str(refund_request.id),
        payload={
            "refund_request_id": str(refund_request.id),
            "school_id": str(school_id),
        },
        queue="payments",
        school_id=school_id,
        aggregate_type="refund_request",
        aggregate_id=refund_request.id,
        max_attempts=30,
    )
    record_audit_event(
        actor=actor,
        school=payment.school,
        action="refund.requested",
        target_type="refund_request",
        target_id=str(refund_request.id),
        metadata={
            "payment_id": str(payment.id),
            "amount_kobo": amount_kobo,
            "reason": clean_reason,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return refund_request


def _provider_refund_id(data: Mapping[str, Any]) -> int:
    value = data.get("id")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise JobError(
            code="paystack_invalid_refund",
            message="Paystack refund ID is invalid.",
            retryable=False,
        )
    return value


def _status(data: Mapping[str, Any]) -> str:
    value = data.get("status")
    if not isinstance(value, str) or value.strip().lower() not in STATUS_MAP:
        raise JobError(
            code="paystack_invalid_refund",
            message="Paystack refund status is invalid.",
            retryable=False,
        )
    return STATUS_MAP[value.strip().lower()]


def _refund_amount(data: Mapping[str, Any], default: int) -> int:
    value = data.get("amount", default)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise JobError(
            code="paystack_invalid_refund",
            message="Paystack refund amount is invalid.",
            retryable=False,
        )
    return value


def _effective_at(data: Mapping[str, Any]) -> datetime:
    for name in ("refunded_at", "processed_at", "updated_at", "created_at"):
        if data.get(name):
            return provider_datetime(data[name], field=name)
    return timezone.now()


@transaction.atomic
def record_refund_update(
    *,
    refund_request: RefundRequest,
    data: Mapping[str, Any],
    provider_event_id: str,
) -> RefundUpdateResult:
    set_school_context(refund_request.school_id)
    locked = (
        RefundRequest.objects.select_for_update()
        .select_related("payment")
        .get(id=refund_request.id)
    )
    provider_id = _provider_refund_id(data)
    status = _status(data)
    amount = _refund_amount(data, locked.amount_kobo)
    if amount != locked.amount_kobo:
        raise JobError(
            code="paystack_refund_amount_mismatch",
            message="Paystack refund amount conflicts with the approved request.",
            retryable=False,
        )
    event, created = RefundStatusEvent.objects.get_or_create(
        refund_request=locked,
        status=status,
        provider_event_id=provider_event_id[:255],
        defaults={
            "school_id": locked.school_id,
            "provider_refund_id": provider_id,
            "response_digest": canonical_digest(data),
            "failure_code": (
                str(data.get("failure_reason", ""))[:80] if status == RefundStatus.FAILED else ""
            ),
            "effective_at": _effective_at(data),
        },
    )
    if not created and event.provider_refund_id != provider_id:
        raise JobError(
            code="paystack_refund_conflict",
            message="Paystack refund facts conflict with existing history.",
            retryable=False,
        )
    if status == RefundStatus.PROCESSED:
        apply_payment_reversal(
            school_id=locked.school_id,
            payment_id=locked.payment_id,
            amount_kobo=locked.amount_kobo,
            reason=f"Paystack refund {provider_id} processed",
            provider_event_id=f"refund:{provider_id}:processed",
            effective_at=event.effective_at,
        )
    return RefundUpdateResult(locked, event, created)


def create_provider_refund(
    *,
    school_id: UUID,
    refund_request_id: UUID,
    adapter: PaystackAdapter | None = None,
) -> RefundUpdateResult:
    set_school_context(school_id)
    try:
        refund_request = RefundRequest.objects.select_related("payment").get(
            id=refund_request_id,
            school_id=school_id,
        )
    except RefundRequest.DoesNotExist as exc:
        raise JobError(
            code="refund_request_not_found",
            message="The refund request no longer exists.",
            retryable=False,
        ) from exc
    existing = (
        refund_request.status_history.exclude(provider_refund_id__isnull=True)
        .order_by("-effective_at", "-created_at", "-id")
        .first()
    )
    if existing is not None:
        return RefundUpdateResult(refund_request, existing, False)
    provider = adapter or PaystackAdapter()
    latest = refund_request.status_history.order_by(
        "-effective_at",
        "-created_at",
        "-id",
    ).first()
    if latest is not None and latest.status == RefundStatus.NEEDS_ATTENTION:
        data = _find_provider_refund(
            refund_request=refund_request,
            adapter=provider,
        )
        if data is None:
            raise JobError(
                code="paystack_refund_outcome_pending",
                message="The unknown Paystack refund outcome still requires reconciliation.",
                retryable=True,
            )
    else:
        try:
            data = provider.create_refund(
                transaction=str(refund_request.payment.provider_transaction_id),
                amount_kobo=refund_request.amount_kobo,
                customer_note="Refund initiated by the school.",
                merchant_note=refund_request.operation_reference,
            )
        except JobError as exc:
            if exc.code != "paystack_refund_outcome_unknown":
                raise
            with transaction.atomic():
                set_school_context(school_id)
                RefundStatusEvent.objects.get_or_create(
                    refund_request=refund_request,
                    status=RefundStatus.NEEDS_ATTENTION,
                    provider_event_id=f"outcome-unknown:{refund_request.id}",
                    defaults={
                        "school_id": school_id,
                        "failure_code": exc.code,
                        "effective_at": timezone.now(),
                    },
                )
            data = _find_provider_refund(
                refund_request=refund_request,
                adapter=provider,
            )
            if data is None:
                raise JobError(
                    code="paystack_refund_outcome_pending",
                    message="Paystack refund outcome is unknown and is being reconciled.",
                    retryable=True,
                ) from exc
    result = record_refund_update(
        refund_request=refund_request,
        data=data,
        provider_event_id=f"create:{_provider_refund_id(data)}:{_status(data)}",
    )
    if result.event.status not in {RefundStatus.PROCESSED, RefundStatus.FAILED}:
        with transaction.atomic():
            set_school_context(school_id)
            enqueue_outbox(
                topic=REFUND_VERIFY_TOPIC,
                deduplication_key=str(refund_request.id),
                payload={
                    "refund_request_id": str(refund_request.id),
                    "school_id": str(school_id),
                },
                queue="payments",
                school_id=school_id,
                aggregate_type="refund_request",
                aggregate_id=refund_request.id,
                max_attempts=30,
                available_at=timezone.now() + timedelta(minutes=5),
            )
    return result


def _find_provider_refund(
    *,
    refund_request: RefundRequest,
    adapter: PaystackAdapter,
) -> dict[str, Any] | None:
    matches: list[dict[str, Any]] = []
    page_number = 1
    while page_number <= 100:
        page: PaystackPage = adapter.list_refunds(
            page=page_number,
            per_page=100,
            transaction=str(refund_request.payment.provider_transaction_id),
        )
        for item in page.items:
            merchant_note = item.get("merchant_note")
            if (
                isinstance(merchant_note, str)
                and merchant_note.strip() == refund_request.operation_reference
            ):
                matches.append(dict(item))
        if page.page >= page.page_count:
            break
        page_number += 1
    if page_number > 100:
        raise JobError(
            code="paystack_refund_pagination_limit",
            message="Paystack refund reconciliation exceeded its safety limit.",
            retryable=False,
        )
    if len(matches) > 1:
        raise JobError(
            code="paystack_refund_ambiguous",
            message="Multiple Paystack refunds matched one operation reference.",
            retryable=False,
        )
    return matches[0] if matches else None


def verify_provider_refund(
    *,
    school_id: UUID,
    refund_request_id: UUID,
    adapter: PaystackAdapter | None = None,
) -> RefundUpdateResult:
    set_school_context(school_id)
    try:
        refund_request = RefundRequest.objects.get(
            id=refund_request_id,
            school_id=school_id,
        )
    except RefundRequest.DoesNotExist as exc:
        raise JobError(
            code="refund_request_not_found",
            message="The refund request no longer exists.",
            retryable=False,
        ) from exc
    latest = (
        refund_request.status_history.exclude(provider_refund_id__isnull=True)
        .order_by("-effective_at", "-created_at", "-id")
        .first()
    )
    if latest is None or latest.provider_refund_id is None:
        raise JobError(
            code="refund_provider_id_missing",
            message="The refund has no provider identifier.",
            retryable=True,
        )
    if latest.status in {RefundStatus.PROCESSED, RefundStatus.FAILED}:
        return RefundUpdateResult(refund_request, latest, False)
    data = (adapter or PaystackAdapter()).fetch_refund(latest.provider_refund_id)
    status = _status(data)
    result = record_refund_update(
        refund_request=refund_request,
        data=data,
        provider_event_id=f"verify:{latest.provider_refund_id}:{status}",
    )
    if status not in {RefundStatus.PROCESSED, RefundStatus.FAILED}:
        raise JobError(
            code="paystack_refund_pending",
            message="Paystack has not completed the refund.",
            retryable=True,
        )
    return result


def refund_request_for_webhook(data: Mapping[str, Any]) -> RefundRequest | None:
    set_platform_context()
    provider_id = data.get("id")
    if isinstance(provider_id, int) and not isinstance(provider_id, bool):
        event = (
            RefundStatusEvent.objects.select_related("refund_request")
            .filter(provider_refund_id=provider_id)
            .order_by("-created_at")
            .first()
        )
        if event is not None:
            return event.refund_request
    merchant_note = data.get("merchant_note")
    if isinstance(merchant_note, str):
        return RefundRequest.objects.filter(operation_reference=merchant_note.strip()).first()
    transaction = data.get("transaction")
    transaction_id: int | None = None
    if isinstance(transaction, int) and not isinstance(transaction, bool):
        transaction_id = transaction
    elif isinstance(transaction, dict):
        value = transaction.get("id")
        if isinstance(value, int) and not isinstance(value, bool):
            transaction_id = value
    if transaction_id is None:
        return None
    requests = RefundRequest.objects.filter(
        payment__provider_transaction_id=transaction_id
    ).order_by("-created_at")
    return requests.first() if requests.count() == 1 else None
