from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from apps.billing.services import generate_receipt_document
from apps.core.tenant import set_platform_context, set_school_context
from apps.jobs.errors import JobError
from apps.jobs.models import ProviderWebhookReceipt
from apps.jobs.registry import job_handler
from apps.jobs.services import mark_webhook_failed, mark_webhook_processed
from apps.payments.metrics import refresh_reconciliation_metrics
from apps.payments.models import Payment, PaymentAllocation
from apps.payments.paystack import process_verified_transaction, verify_checkout
from apps.payments.receipts import process_receipt_ocr, process_receipt_scan
from apps.payments.reconciliation import reconcile_school_transactions
from apps.payments.refunds import (
    create_provider_refund,
    record_refund_update,
    refund_request_for_webhook,
    verify_provider_refund,
)
from apps.payments.settlements import sync_school_settlements
from apps.payments.topics import (
    CHECKOUT_VERIFY_TOPIC,
    PAYMENT_RECEIPT_GENERATE_TOPIC,
    PAYSTACK_CHARGE_SUCCESS_TOPIC,
    PAYSTACK_REFUND_TOPICS,
    RECEIPT_OCR_TOPIC,
    RECEIPT_SCAN_TOPIC,
    REFUND_CREATE_TOPIC,
    REFUND_VERIFY_TOPIC,
    SETTLEMENT_SYNC_TOPIC,
    TRANSACTION_RECONCILE_TOPIC,
)


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    try:
        return UUID(str(payload[key]))
    except (KeyError, TypeError, ValueError) as exc:
        raise JobError(
            code="invalid_job_payload",
            message=f"The job payload field {key} is invalid.",
            retryable=False,
        ) from exc


def _webhook(payload: Mapping[str, Any]) -> tuple[ProviderWebhookReceipt, dict[str, Any]]:
    receipt_id = _uuid(payload, "webhook_receipt_id")
    set_platform_context()
    try:
        receipt = ProviderWebhookReceipt.objects.get(id=receipt_id, provider="paystack")
    except ProviderWebhookReceipt.DoesNotExist as exc:
        raise JobError(
            code="webhook_receipt_not_found",
            message="The verified webhook receipt no longer exists.",
            retryable=False,
        ) from exc
    data = receipt.payload.get("data")
    if not isinstance(data, dict):
        raise JobError(
            code="paystack_invalid_webhook",
            message="Paystack webhook data is invalid.",
            retryable=False,
        )
    return receipt, {str(key): value for key, value in data.items()}


@job_handler(PAYSTACK_CHARGE_SUCCESS_TOPIC)
def process_paystack_charge_webhook(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    receipt, data = _webhook(payload)
    try:
        result = process_verified_transaction(
            data=data,
            source="webhook",
            provider_event_id=receipt.event_id,
        )
        mark_webhook_processed(receipt.id)
    except Exception as exc:
        mark_webhook_failed(receipt.id, exc)
        raise
    if result is None:
        return {
            "webhook_receipt_id": str(receipt.id),
            "outcome": "unmatched_tenant_ignored",
            "status": "processed",
        }
    return {
        "webhook_receipt_id": str(receipt.id),
        "provider_reference": result.payment.reference,
        "duplicate": not result.created,
        "status": "processed",
    }


def _process_paystack_refund_webhook(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    receipt, data = _webhook(payload)
    try:
        refund_request = refund_request_for_webhook(data)
        if refund_request is None:
            mark_webhook_processed(receipt.id)
            return {
                "webhook_receipt_id": str(receipt.id),
                "outcome": "unmatched_refund_ignored",
                "status": "processed",
            }
        result = record_refund_update(
            refund_request=refund_request,
            data=data,
            provider_event_id=receipt.event_id,
        )
        mark_webhook_processed(receipt.id)
    except Exception as exc:
        mark_webhook_failed(receipt.id, exc)
        raise
    return {
        "webhook_receipt_id": str(receipt.id),
        "provider_id": result.event.provider_refund_id,
        "duplicate": not result.created,
        "status": result.event.status,
    }


for _refund_topic in PAYSTACK_REFUND_TOPICS:
    job_handler(_refund_topic)(_process_paystack_refund_webhook)


@job_handler(CHECKOUT_VERIFY_TOPIC)
def process_checkout_verification(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    result = verify_checkout(
        school_id=_uuid(payload, "school_id"),
        checkout_id=_uuid(payload, "checkout_id"),
    )
    if result is None:
        return {"outcome": "unmatched_tenant", "status": "processed"}
    return {
        "provider_reference": result.payment.reference,
        "duplicate": not result.created,
        "status": "verified",
    }


@job_handler(REFUND_CREATE_TOPIC)
def process_refund_creation(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    result = create_provider_refund(
        school_id=_uuid(payload, "school_id"),
        refund_request_id=_uuid(payload, "refund_request_id"),
    )
    return {
        "provider_id": result.event.provider_refund_id,
        "duplicate": not result.created,
        "status": result.event.status,
    }


@job_handler(REFUND_VERIFY_TOPIC)
def process_refund_verification(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    result = verify_provider_refund(
        school_id=_uuid(payload, "school_id"),
        refund_request_id=_uuid(payload, "refund_request_id"),
    )
    return {
        "provider_id": result.event.provider_refund_id,
        "duplicate": not result.created,
        "status": result.event.status,
    }


@job_handler(RECEIPT_SCAN_TOPIC)
def process_uploaded_receipt_scan(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    event = process_receipt_scan(
        school_id=_uuid(payload, "school_id"),
        receipt_id=_uuid(payload, "receipt_id"),
    )
    return {"outcome": event.outcome, "status": "processed"}


@job_handler(RECEIPT_OCR_TOPIC)
def process_uploaded_receipt_ocr(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    suggestion = process_receipt_ocr(
        school_id=_uuid(payload, "school_id"),
        receipt_id=_uuid(payload, "receipt_id"),
    )
    return {
        "outcome": "manual_review_required" if suggestion is None else "suggestion_created",
        "status": "processed",
    }


@job_handler(PAYMENT_RECEIPT_GENERATE_TOPIC)
def process_payment_receipt_generation(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    school_id = _uuid(payload, "school_id")
    payment_id = _uuid(payload, "payment_id")
    invoice_id = _uuid(payload, "invoice_id")
    set_school_context(school_id)
    try:
        payment = Payment.objects.get(id=payment_id, school_id=school_id)
        allocation = PaymentAllocation.objects.get(
            payment=payment,
            invoice_id=invoice_id,
            school_id=school_id,
        )
    except (Payment.DoesNotExist, PaymentAllocation.DoesNotExist) as exc:
        raise JobError(
            code="receipt_source_not_found",
            message="The confirmed payment allocation no longer exists.",
            retryable=False,
        ) from exc
    document = generate_receipt_document(
        school_id=school_id,
        invoice_id=invoice_id,
        payment_id=payment.id,
        receipt_reference=payment.reference,
        amount_kobo=allocation.amount_kobo,
        received_at=payment.paid_at,
        generated_by=None,
    )
    return {
        "object_key": document.storage_key,
        "checksum_sha256": document.checksum_sha256,
        "status": "generated",
    }


@job_handler(SETTLEMENT_SYNC_TOPIC)
def process_settlement_sync(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    count = sync_school_settlements(school_id=_uuid(payload, "school_id"))
    return {"processed_count": count, "status": "synchronised"}


@job_handler(TRANSACTION_RECONCILE_TOPIC)
def process_transaction_reconciliation(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    count = reconcile_school_transactions(school_id=_uuid(payload, "school_id"))
    refresh_reconciliation_metrics(count)
    return {"processed_count": count, "status": "reconciled"}
