# ruff: noqa: S101,S105,S106
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
from typing import Any

import pytest
from django.core.management import call_command
from django.test import override_settings

from apps.jobs.checks import jobs_provider_checks
from apps.jobs.providers.base import (
    ProviderConfigurationError,
    ProviderReadiness,
    ProviderRequestError,
    ProviderSignatureError,
)
from apps.jobs.providers.google_vision import GoogleVisionAdapter, GoogleVisionConfig
from apps.jobs.providers.http import HttpRequest, HttpResponse, JsonHttpClient
from apps.jobs.providers.meta import MetaCloudAdapter, MetaConfig
from apps.jobs.providers.paystack import PaystackAdapter, PaystackConfig
from apps.jobs.providers.resend import ResendAdapter, ResendConfig
from apps.jobs.providers.storage import SpacesConfig, SpacesStorageAdapter


def _response(payload: dict[str, Any], status: int = 200) -> HttpResponse:
    return HttpResponse(
        status_code=status,
        headers={"content-type": "application/json"},
        body=json.dumps(payload).encode(),
    )


def test_provider_check_command_distinguishes_configuration_from_live_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []

    def readiness(*, probe: bool = False) -> tuple[ProviderReadiness, ...]:
        calls.append(probe)
        return (
            ProviderReadiness(
                provider="paystack",
                configured=True,
                ready=True,
                mode="live",
                reason="configured and reachable" if probe else "configured",
            ),
        )

    monkeypatch.setattr(
        "apps.jobs.management.commands.check_providers.provider_readiness",
        readiness,
    )
    configured_output = io.StringIO()
    call_command("check_providers", stdout=configured_output)
    assert calls == [False]
    assert "paystack: configured (configured)" in configured_output.getvalue()
    assert "reachability was not checked" in configured_output.getvalue()

    probe_output = io.StringIO()
    call_command("check_providers", "--probe", stdout=probe_output)
    assert calls == [False, True]
    assert "paystack: reachable (configured and reachable)" in probe_output.getvalue()
    assert "All provider probes passed" in probe_output.getvalue()


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test")
def test_paystack_initialization_and_webhook_signature() -> None:
    requests: list[HttpRequest] = []

    def transport(request: HttpRequest) -> HttpResponse:
        requests.append(request)
        return _response(
            {
                "status": True,
                "data": {
                    "reference": "invoice-001",
                    "authorization_url": "https://checkout.paystack.com/token",
                },
            }
        )

    config = PaystackConfig(
        secret_key="sk_test_123456789",
        base_url="https://api.paystack.co",
    )
    adapter = PaystackAdapter(config=config, transport=transport)
    result = adapter.initialize_transaction(
        email="PARENT@example.com",
        amount_kobo=50000,
        reference="invoice-001",
        callback_url="https://portal.example.com/payment/return",
        metadata={"invoice_id": "invoice-1"},
    )
    assert result["reference"] == "invoice-001"
    request_payload = json.loads(requests[0].body or b"{}")
    assert request_payload["amount"] == 50000
    assert request_payload["currency"] == "NGN"
    raw = b'{"event":"charge.success"}'
    signature = hmac.new(config.secret_key.encode(), raw, hashlib.sha512).hexdigest()
    assert adapter.verify_webhook(raw, signature)["event"] == "charge.success"
    with pytest.raises(ProviderSignatureError):
        adapter.verify_webhook(raw + b" ", signature)


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test")
def test_paystack_financial_provider_surface_uses_official_shapes() -> None:
    requests: list[HttpRequest] = []

    def page(item: dict[str, Any]) -> HttpResponse:
        return _response(
            {
                "status": True,
                "data": [item],
                "meta": {
                    "page": 2,
                    "perPage": 25,
                    "pageCount": 4,
                    "total": 76,
                },
            }
        )

    def transport(request: HttpRequest) -> HttpResponse:
        requests.append(request)
        if "/subaccount/" in request.url:
            return _response(
                {
                    "status": True,
                    "data": {
                        "id": 1151727,
                        "subaccount_code": "ACCT_6uujpqtzmnufzkw",
                        "active": True,
                        "is_verified": True,
                        "currency": "NGN",
                        "settlement_schedule": "AUTO",
                    },
                }
            )
        if request.method == "POST" and request.url.endswith("/refund"):
            return _response(
                {
                    "status": True,
                    "data": {
                        "id": 3018284,
                        "status": "pending",
                        "amount": 10000,
                        "currency": "NGN",
                    },
                }
            )
        if "/refund/" in request.url:
            return _response(
                {
                    "status": True,
                    "data": {
                        "id": 3018284,
                        "status": "processed",
                        "amount": 10000,
                        "currency": "NGN",
                    },
                }
            )
        if "/settlement/3090024/transactions" in request.url:
            return page(
                {
                    "id": 2067030515,
                    "reference": "payment-1",
                    "amount": 10000,
                    "currency": "NGN",
                }
            )
        if "/settlement?" in request.url:
            return page(
                {
                    "id": 3090024,
                    "status": "success",
                    "total_amount": 995,
                    "currency": "NGN",
                }
            )
        if "/refund?" in request.url:
            return page(
                {
                    "id": 3018284,
                    "status": "processed",
                    "amount": 10000,
                    "currency": "NGN",
                }
            )
        raise AssertionError(f"Unexpected Paystack request: {request.method} {request.url}")

    adapter = PaystackAdapter(
        config=PaystackConfig(
            secret_key="sk_test_123456789",
            base_url="https://api.paystack.co",
        ),
        transport=transport,
    )
    subaccount = adapter.fetch_subaccount("ACCT_6uujpqtzmnufzkw")
    assert subaccount.settlement_ready is True
    refund = adapter.create_refund(
        transaction="payment-1",
        amount_kobo=10000,
        merchant_note="Operator-approved reversal",
    )
    assert refund["status"] == "pending"
    assert adapter.fetch_refund(3018284)["status"] == "processed"
    refunds = adapter.list_refunds(
        page=2,
        per_page=25,
        transaction="payment-1",
    )
    settlements = adapter.list_settlements(
        page=2,
        per_page=25,
        status="success",
        subaccount="ACCT_6uujpqtzmnufzkw",
    )
    transactions = adapter.list_settlement_transactions(
        3090024,
        page=2,
        per_page=25,
    )
    assert refunds.total == 76
    assert settlements.items[0]["total_amount"] == 995
    assert transactions.items[0]["reference"] == "payment-1"
    assert any(request.url.endswith("/subaccount/ACCT_6uujpqtzmnufzkw") for request in requests)
    assert any(
        "status=success" in request.url and "perPage=25" in request.url for request in requests
    )


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test")
def test_paystack_refund_unknown_outcome_requires_reconciliation() -> None:
    def transport(request: HttpRequest) -> HttpResponse:
        del request
        raise ProviderRequestError(
            "paystack",
            code="network_error",
            message="Paystack could not be reached.",
            retryable=True,
        )

    adapter = PaystackAdapter(
        config=PaystackConfig(
            secret_key="sk_test_123456789",
            base_url="https://api.paystack.co",
        ),
        transport=transport,
    )
    with pytest.raises(ProviderRequestError) as captured:
        adapter.create_refund(
            transaction="payment-1",
            amount_kobo=10000,
        )
    assert captured.value.code == "paystack_refund_outcome_unknown"
    assert captured.value.retryable is False


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test")
def test_resend_svix_signature_checks_replay_window() -> None:
    secret = b"0123456789abcdef0123456789abcdef"
    config = ResendConfig(
        api_key="re_test_key",
        webhook_secret="whsec_" + base64.b64encode(secret).decode(),
        from_email="FlexSchools <billing@flexschools.test>",
        base_url="https://api.resend.com",
    )
    requests: list[HttpRequest] = []

    def transport(request: HttpRequest) -> HttpResponse:
        requests.append(request)
        return _response({"id": "email-1"}, status=201)

    adapter = ResendAdapter(
        config=config,
        transport=transport,
        clock=lambda: 1_700_000_000,
    )
    delivery = adapter.send_email(
        recipients=["parent@example.com"],
        subject="Invoice issued",
        text="Your invoice is ready.",
        idempotency_key="delivery-1",
    )
    assert delivery["id"] == "email-1"
    assert requests[0].headers["Idempotency-Key"] == "delivery-1"
    body = b'{"type":"email.delivered","data":{"email_id":"email-1"}}'
    message_id = "msg_1"
    timestamp = "1700000000"
    signed = f"{message_id}.{timestamp}.".encode() + body
    signature = base64.b64encode(hmac.new(secret, signed, hashlib.sha256).digest()).decode()
    payload = adapter.verify_webhook(
        body,
        message_id=message_id,
        timestamp=timestamp,
        signature=f"v1,{signature}",
    )
    assert payload["type"] == "email.delivered"
    with pytest.raises(ProviderSignatureError, match="replay window"):
        adapter.verify_webhook(
            body,
            message_id=message_id,
            timestamp="1699999000",
            signature=f"v1,{signature}",
        )


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test")
def test_meta_signature_subscription_and_template_send() -> None:
    requests: list[HttpRequest] = []

    def transport(request: HttpRequest) -> HttpResponse:
        requests.append(request)
        return _response({"messages": [{"id": "wamid.1"}]})

    config = MetaConfig(
        access_token="meta-system-user-token",
        phone_number_id="1234567890",
        app_secret="a" * 32,
        verify_token="verify-token-long-enough",
        graph_version="v23.0",
        graph_base_url="https://graph.facebook.com",
    )
    adapter = MetaCloudAdapter(config=config, transport=transport)
    response = adapter.send_template(
        recipient_e164="+2348012345678",
        template_name="invoice_issued",
        language_code="en",
    )
    assert response["messages"][0]["id"] == "wamid.1"
    assert "/v23.0/1234567890/messages" in requests[0].url
    raw = b'{"object":"whatsapp_business_account"}'
    signature = (
        "sha256="
        + hmac.new(
            config.app_secret.encode(),
            raw,
            hashlib.sha256,
        ).hexdigest()
    )
    assert adapter.verify_webhook(raw, signature)["object"] == "whatsapp_business_account"
    assert (
        adapter.verify_subscription(
            mode="subscribe",
            verify_token=config.verify_token,
            challenge="challenge-value",
        )
        == "challenge-value"
    )


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test", STORAGE_BACKEND="s3")
def test_spaces_private_upload_validates_checksum_and_never_sets_public_acl() -> None:
    class FakeS3:
        def __init__(self) -> None:
            self.arguments: dict[str, Any] = {}

        def put_object(self, **kwargs: Any) -> dict[str, str]:
            self.arguments = kwargs
            return {"ETag": '"etag-1"', "VersionId": "version-1"}

    fake = FakeS3()
    adapter = SpacesStorageAdapter(
        config=SpacesConfig(
            access_key="access",
            secret_key="secret",
            bucket="flexschools-private",
            endpoint_url="https://fra1.digitaloceanspaces.com",
            region="fra1",
            server_side_encryption="AES256",
        ),
        client=fake,
    )
    content = b"private receipt"
    digest = hashlib.sha256(content).hexdigest()
    result = adapter.put_private_object(
        key="schools/1/receipts/receipt.pdf",
        content=content,
        content_type="application/pdf",
        checksum_sha256=digest,
    )
    assert result["checksum_sha256"] == digest
    assert fake.arguments["ServerSideEncryption"] == "AES256"
    assert "ACL" not in fake.arguments
    with pytest.raises(ValueError, match="checksum"):
        adapter.put_private_object(
            key="schools/1/receipts/receipt.pdf",
            content=content,
            content_type="application/pdf",
            checksum_sha256="0" * 64,
        )


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test", STORAGE_BACKEND="s3")
def test_spaces_probe_requires_bucket_versioning() -> None:
    class FakeS3:
        def __init__(self, status: str) -> None:
            self.status = status

        def head_bucket(self, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["Bucket"] == "flexschools-private"
            return {}

        def get_bucket_versioning(self, **kwargs: Any) -> dict[str, str]:
            assert kwargs["Bucket"] == "flexschools-private"
            return {"Status": self.status}

    config = SpacesConfig(
        access_key="access",
        secret_key="secret",
        bucket="flexschools-private",
        endpoint_url="https://fra1.digitaloceanspaces.com",
        region="fra1",
        server_side_encryption="AES256",
    )
    assert SpacesStorageAdapter(config=config, client=FakeS3("Enabled")).probe()
    with pytest.raises(ProviderRequestError, match="versioning"):
        SpacesStorageAdapter(config=config, client=FakeS3("Suspended")).probe()


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="test")
def test_google_vision_api_key_adapter_sends_base64_image() -> None:
    requests: list[HttpRequest] = []

    def transport(request: HttpRequest) -> HttpResponse:
        requests.append(request)
        return _response({"responses": [{"fullTextAnnotation": {"text": "NGN 50,000"}}]})

    adapter = GoogleVisionAdapter(
        config=GoogleVisionConfig(
            api_key="vision-api-key",
            service_account_json="",
            endpoint_url="https://vision.googleapis.com/v1/images:annotate",
        ),
        transport=transport,
    )
    result = adapter.annotate_image(content=b"image")
    assert result["fullTextAnnotation"]["text"] == "NGN 50,000"
    payload = json.loads(requests[0].body or b"{}")
    assert payload["requests"][0]["image"]["content"] == base64.b64encode(b"image").decode()
    assert requests[0].url.endswith("?key=vision-api-key")


def test_http_client_classifies_retryable_and_permanent_statuses() -> None:
    retryable = JsonHttpClient(
        "provider",
        transport=lambda request: _response({"error": "busy"}, status=503),
    )
    with pytest.raises(ProviderRequestError) as retry_error:
        retryable.request_json("GET", "https://provider.example/status")
    assert retry_error.value.retryable is True
    permanent = JsonHttpClient(
        "provider",
        transport=lambda request: _response({"error": "bad"}, status=400),
    )
    with pytest.raises(ProviderRequestError) as permanent_error:
        permanent.request_json("GET", "https://provider.example/status")
    assert permanent_error.value.retryable is False


def test_http_transport_rejects_non_https_before_network_access() -> None:
    client = JsonHttpClient("provider")
    with pytest.raises(ProviderRequestError) as captured:
        client.request_json("GET", "file:///etc/passwd")
    assert captured.value.retryable is False


@override_settings(PROVIDER_MODE="live", ENVIRONMENT="production")
def test_production_rejects_non_live_paystack_key_without_exposing_it() -> None:
    secret = "sk_test_sensitive_value"
    adapter = PaystackAdapter(
        config=PaystackConfig(
            secret_key=secret,
            base_url="https://api.paystack.co",
        )
    )
    with pytest.raises(ProviderConfigurationError) as captured:
        adapter.validate_configuration()
    assert secret not in str(captured.value)
    assert adapter.readiness().ready is False


@override_settings(
    ENVIRONMENT="production",
    PROVIDER_MODE="live",
    STORAGE_BACKEND="s3",
    FLEXSCHOOLS_PAYSTACK_SECRET_KEY=("sk_" + "live_" + "12345678901234567890123456789012"),
    FLEXSCHOOLS_RESEND_API_KEY="re_12345678901234567890",
    FLEXSCHOOLS_RESEND_WEBHOOK_SECRET=("whsec_" + "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="),
    FLEXSCHOOLS_RESEND_FROM_EMAIL="billing@flexschools.ng",
    FLEXSCHOOLS_META_ACCESS_TOKEN="meta-access-token-1234567890",
    FLEXSCHOOLS_META_PHONE_NUMBER_ID="123456789",
    FLEXSCHOOLS_META_APP_SECRET="a" * 32,
    FLEXSCHOOLS_META_VERIFY_TOKEN="verify-token-secure",
    FLEXSCHOOLS_META_GRAPH_VERSION="v23.0",
    FLEXSCHOOLS_CLAMAV_HOST="clamav.internal",
    FLEXSCHOOLS_CLAMAV_PORT="3310",
    FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS="5",
    FLEXSCHOOLS_RECEIPT_MAX_BYTES=str(10 * 1024 * 1024),
    AWS_ACCESS_KEY_ID="spaces-access",
    AWS_SECRET_ACCESS_KEY="spaces-secret-1234567890",
    AWS_STORAGE_BUCKET_NAME="flexschools-private",
    AWS_S3_ENDPOINT_URL="https://fra1.digitaloceanspaces.com",
    AWS_S3_REGION_NAME="fra1",
    FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON=json.dumps(
        {
            "type": "service_account",
            "client_email": "vision@project.iam.gserviceaccount.com",
            "private_key": (
                "-----BEGIN PRIVATE KEY-----\n" + ("A" * 120) + "\n-----END PRIVATE KEY-----"
            ),
            "token_uri": "https://oauth2.googleapis.com/token",
            "project_id": "flexschools",
        }
    ),
)
def test_deploy_check_accepts_complete_live_provider_configuration() -> None:
    assert jobs_provider_checks(None) == []
