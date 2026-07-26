# ruff: noqa: S101
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from apps.core.requests import MAX_WEBHOOK_BODY_BYTES
from apps.jobs.models import OutboxEvent, ProviderWebhookReceipt
from apps.jobs.providers.paystack import PaystackAdapter, PaystackSubaccount
from apps.payments.models import (
    Payment,
    PaymentSource,
    ReceiptOCRSuggestion,
    ReceiptReview,
    ReceiptScanEvent,
    ReceiptStatus,
    ReceiptUpload,
    RefundRequest,
    ScanOutcome,
    SchoolPaymentAccount,
)
from apps.rbac.models import AuditEvent, RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)
from tests.payments.factories import issued_invoice_context

pytestmark = pytest.mark.django_db
PAYSTACK_SECRET = "sk_test_abcdefghijklmnopqrstuvwxyz"


def _ready_subaccount(reference: str) -> PaystackSubaccount:
    return PaystackSubaccount(
        provider_id="991",
        code=reference,
        active=True,
        is_verified=True,
        currency="NGN",
        settlement_schedule="auto",
        raw={
            "id": 991,
            "subaccount_code": reference,
            "active": True,
            "is_verified": True,
            "currency": "NGN",
            "settlement_schedule": "auto",
        },
    )


def _fake_fetch_subaccount(
    self: PaystackAdapter,
    id_or_code: str,
) -> PaystackSubaccount:
    del self
    return _ready_subaccount(id_or_code)


def _bursar(api_client: APIClient, *, slug: str) -> tuple[Any, Any]:
    user = create_user(
        email=f"{slug}@example.invalid",
        subject=f"auth0|{slug}-{uuid4().hex}",
        full_name="Payments Bursar",
    )
    school = create_school(slug=f"{slug}-{uuid4().hex}")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.BURSAR, school=school)
    authenticate(api_client, user)
    return user, school


def _payment(*, school: Any, suffix: str, amount_kobo: int = 1_000_000) -> Payment:
    return Payment.objects.create(
        school=school,
        provider_transaction_id=int(suffix),
        reference=f"FS-API-{suffix}",
        amount_kobo=amount_kobo,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest=hashlib.sha256(suffix.encode()).hexdigest(),
    )


def test_paystack_webhook_rejects_invalid_signature_and_deduplicates_valid_event(
    api_client: APIClient,
) -> None:
    raw = json.dumps(
        {
            "event": "charge.success",
            "data": {
                "id": 771001,
                "reference": "UNMATCHED-771001",
                "amount": 450_000,
                "currency": "NGN",
                "status": "success",
                "paid_at": "2026-07-26T12:00:00+00:00",
                "channel": "bank_transfer",
            },
        },
        separators=(",", ":"),
    ).encode()
    rejected = api_client.generic(
        "POST",
        "/api/v1/webhooks/paystack",
        raw.decode(),
        content_type="application/json",
    )
    assert rejected.status_code == 401
    assert rejected.json()["error"]["code"] == "paystack_invalid_signature"
    assert not ProviderWebhookReceipt.objects.exists()

    signature = hmac.new(PAYSTACK_SECRET.encode(), raw, hashlib.sha512).hexdigest()
    first = api_client.generic(
        "POST",
        "/api/v1/webhooks/paystack",
        raw.decode(),
        content_type="application/json",
        HTTP_X_PAYSTACK_SIGNATURE=signature,
    )
    second = api_client.generic(
        "POST",
        "/api/v1/webhooks/paystack",
        raw.decode(),
        content_type="application/json",
        HTTP_X_PAYSTACK_SIGNATURE=signature,
    )
    assert first.status_code == second.status_code == 200
    assert first.json() == {"received": True, "duplicate": False}
    assert second.json() == {"received": True, "duplicate": True}
    assert ProviderWebhookReceipt.objects.count() == 1
    assert OutboxEvent.objects.filter(topic="webhooks.paystack.charge.success").count() == 1


def test_paystack_webhook_rejects_oversize_body_before_signature_work(
    api_client: APIClient,
) -> None:
    response = api_client.generic(
        "POST",
        "/api/v1/webhooks/paystack",
        b"x" * (MAX_WEBHOOK_BODY_BYTES + 1),
        content_type="application/json",
        HTTP_X_PAYSTACK_SIGNATURE="not-evaluated",
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "webhook_payload_too_large"
    assert response.json()["error"]["details"] == {"max_bytes": MAX_WEBHOOK_BODY_BYTES}
    assert not ProviderWebhookReceipt.objects.exists()


def test_public_checkout_rejects_browser_financial_fields_and_is_idempotent(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = create_user(
        email="checkout-api@example.invalid",
        subject="auth0|checkout-api",
    )
    school = create_school(slug=f"checkout-api-{uuid4().hex}")
    context = issued_invoice_context(
        school=school,
        user=user,
        amount_kobo=4_250_000,
    )
    initialized: list[dict[str, Any]] = []

    def initialize(
        self: PaystackAdapter,
        **values: Any,
    ) -> dict[str, Any]:
        del self
        initialized.append(values)
        return {
            "authorization_url": "https://checkout.paystack.com/api-access",
            "access_code": "api-access",
            "reference": values["reference"],
        }

    monkeypatch.setattr(PaystackAdapter, "fetch_subaccount", _fake_fetch_subaccount)
    monkeypatch.setattr(PaystackAdapter, "initialize_transaction", initialize)
    path = f"/api/v1/public/payment-links/{context.token}/paystack-checkouts"
    rejected = api_client.post(
        path,
        {"amount_kobo": 1, "invoice_id": str(uuid4())},
        format="json",
        HTTP_IDEMPOTENCY_KEY="checkout-tamper-key",
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "validation_error"

    first = api_client.post(
        path,
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="checkout-api-key",
    )
    second = api_client.post(
        path,
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="checkout-api-key",
    )
    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["reference"] == second.json()["reference"]
    assert first.json()["amount_kobo"] == context.invoice.balance_kobo == 4_250_000
    assert initialized[0]["amount_kobo"] == 4_250_000
    assert initialized[0]["email"] == "guardian@example.invalid"
    assert len(initialized) == 1


def test_payment_directory_enforces_permission_and_cross_tenant_hiding(
    api_client: APIClient,
) -> None:
    user, school = _bursar(api_client, slug="directory-bursar")
    payment = _payment(school=school, suffix="771002")
    allowed = api_client.get(f"/api/v1/schools/{school.id}/payments")
    assert allowed.status_code == 200
    assert allowed.json()["items"][0]["id"] == str(payment.id)

    no_role = create_user(
        email="payment-member@example.invalid",
        subject="auth0|payment-member",
    )
    create_membership(user=no_role, school=school)
    authenticate(api_client, no_role)
    forbidden = api_client.get(f"/api/v1/schools/{school.id}/payments")
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "permission_denied"

    authenticate(api_client, user)
    another_school = create_school(slug=f"other-payments-{uuid4().hex}")
    hidden = api_client.get(f"/api/v1/schools/{another_school.id}/payments")
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "not_found"


def test_platform_payment_account_link_requires_reason_and_returns_safe_shape(
    api_client: APIClient,
    platform_admin: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    school = create_school(slug=f"account-link-{uuid4().hex}")
    authenticate(api_client, platform_admin)
    monkeypatch.setattr(PaystackAdapter, "fetch_subaccount", _fake_fetch_subaccount)
    path = f"/api/v1/platform/schools/{school.id}/payment-account"

    missing_reason = api_client.post(
        path,
        {"subaccount_code": "ACCT_APILINK"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="account-link-invalid",
    )
    assert missing_reason.status_code == 422

    linked = api_client.post(
        path,
        {
            "subaccount_code": "ACCT_APILINK",
            "reason": "Verified during production onboarding",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="account-link-valid",
    )
    assert linked.status_code == 200
    assert set(linked.json()) == {
        "payment_account_ready",
        "active",
        "is_verified",
        "currency",
        "settlement_schedule",
        "checked_at",
    }
    assert linked.json()["payment_account_ready"] is True
    assert "subaccount_code" not in linked.json()
    assert "provider_id" not in linked.json()
    assert SchoolPaymentAccount.objects.filter(
        school=school,
        provider_reference="ACCT_APILINK",
    ).exists()
    audit = AuditEvent.objects.get(action="payment_account.linked", school=school)
    assert audit.event_metadata["reason"] == "Verified during production onboarding"


def test_receipt_review_api_enforces_explicit_human_confirmation(
    api_client: APIClient,
) -> None:
    user, school = _bursar(api_client, slug="receipt-review")
    receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=user,
        storage_key=f"receipts/{school.id}/{uuid4()}/receipt.png",
        filename_digest="a" * 64,
        checksum_sha256="b" * 64,
        byte_size=128,
        content_type="image/png",
        status=ReceiptStatus.OCR_READY,
    )
    ReceiptScanEvent.objects.create(
        school=school,
        receipt=receipt,
        outcome=ScanOutcome.CLEAN,
        scanner="clamav-instream",
    )
    suggestion = ReceiptOCRSuggestion.objects.create(
        school=school,
        receipt=receipt,
        amount_kobo=725_000,
        transaction_reference="BANK-REF-725",
        confidence=1.0,
        extracted_fields={
            "amount_kobo": 725_000,
            "transaction_reference": "BANK-REF-725",
        },
        raw_text_digest="c" * 64,
        response_digest="d" * 64,
    )
    path = f"/api/v1/schools/{school.id}/receipts/{receipt.id}/reviews"
    incomplete = api_client.post(
        path,
        {"decision": "accept", "notes": "Checked against bank statement"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="receipt-review-incomplete",
    )
    assert incomplete.status_code == 422
    assert not ReceiptReview.objects.exists()

    accepted = api_client.post(
        path,
        {
            "decision": "accept",
            "suggestion_id": str(suggestion.id),
            "confirmed_amount_kobo": 725_000,
            "confirmed_reference": "BANK-REF-725",
            "notes": "Checked against bank statement",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="receipt-review-accepted",
    )
    assert accepted.status_code == 201
    assert accepted.json()["decision"] == "accept"
    assert accepted.json()["confirmed_amount_kobo"] == 725_000
    assert Payment.objects.filter(school=school).count() == 0


def test_refund_api_replays_identical_mutation_and_rejects_key_reuse(
    api_client: APIClient,
) -> None:
    _, school = _bursar(api_client, slug="refund-idempotency")
    payment = _payment(school=school, suffix="771003", amount_kobo=1_000_000)
    path = f"/api/v1/schools/{school.id}/payments/{payment.id}/refunds"
    body = {
        "amount_kobo": 250_000,
        "reason": "Duplicate bank transfer confirmed",
    }
    first = api_client.post(
        path,
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY="refund-api-idempotency",
    )
    replay = api_client.post(
        path,
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY="refund-api-idempotency",
    )
    conflict = api_client.post(
        path,
        {**body, "amount_kobo": 300_000},
        format="json",
        HTTP_IDEMPOTENCY_KEY="refund-api-idempotency",
    )
    assert first.status_code == replay.status_code == 202
    assert replay.json() == first.json()
    assert RefundRequest.objects.filter(payment=payment).count() == 1
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_key_reused"
