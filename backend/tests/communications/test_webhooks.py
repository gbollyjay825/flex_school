# ruff: noqa: S101,S105,S106

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.jobs.models import OutboxEvent, ProviderWebhookReceipt
from apps.jobs.services import canonical_payload

pytestmark = pytest.mark.django_db


def _resend_environment(monkeypatch: pytest.MonkeyPatch, secret: bytes) -> None:
    monkeypatch.setenv("FLEXSCHOOLS_RESEND_API_KEY", "re_test_key")
    monkeypatch.setenv(
        "FLEXSCHOOLS_RESEND_WEBHOOK_SECRET",
        f"whsec_{base64.b64encode(secret).decode()}",
    )
    monkeypatch.setenv("FLEXSCHOOLS_RESEND_FROM_EMAIL", "billing@flexschools.invalid")


def _meta_environment(monkeypatch: pytest.MonkeyPatch) -> str:
    secret = "a" * 40
    monkeypatch.setenv("FLEXSCHOOLS_META_ACCESS_TOKEN", "test-access-token")
    monkeypatch.setenv("FLEXSCHOOLS_META_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("FLEXSCHOOLS_META_APP_SECRET", secret)
    monkeypatch.setenv("FLEXSCHOOLS_META_VERIFY_TOKEN", "verify-token-123456")
    monkeypatch.setenv("FLEXSCHOOLS_META_GRAPH_VERSION", "v23.0")
    return secret


@override_settings(PROVIDER_MODE="live")
def test_resend_webhook_verifies_exact_raw_body_and_durably_acks_duplicates(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = b"resend-secret-material-32-bytes!"
    _resend_environment(monkeypatch, secret)
    raw = json.dumps(
        {
            "type": "email.delivered",
            "created_at": "2026-07-26T10:00:00Z",
            "data": {"email_id": "email-provider-id"},
        },
        separators=(",", ":"),
    ).encode()
    message_id = "msg_webhook_001"
    timestamp = str(int(time.time()))
    signed = message_id.encode() + b"." + timestamp.encode() + b"." + raw
    signature = base64.b64encode(hmac.new(secret, signed, hashlib.sha256).digest()).decode()
    headers: dict[str, Any] = {
        "HTTP_SVIX_ID": message_id,
        "HTTP_SVIX_TIMESTAMP": timestamp,
        "HTTP_SVIX_SIGNATURE": f"v1,{signature}",
    }
    first = api_client.generic(
        "POST",
        "/api/v1/webhooks/resend",
        raw.decode(),
        content_type="application/json",
        **headers,
    )
    second = api_client.generic(
        "POST",
        "/api/v1/webhooks/resend",
        raw.decode(),
        content_type="application/json",
        **headers,
    )
    assert first.status_code == second.status_code == 202
    assert first.json() == {"accepted": True, "duplicate": False}
    assert second.json() == {"accepted": True, "duplicate": True}
    receipt = ProviderWebhookReceipt.objects.get()
    assert receipt.payload["data"]["email_id"] == "email-provider-id"
    _, expected_digest = canonical_payload(json.loads(raw))
    assert receipt.payload_digest == expected_digest
    event = OutboxEvent.objects.get()
    assert set(event.payload) == {
        "webhook_receipt_id",
        "provider",
        "event_id",
        "event_type",
    }
    assert "email-provider-id" not in str(event.payload)


@override_settings(PROVIDER_MODE="live")
def test_resend_webhook_rejects_body_changed_after_signing(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = b"resend-secret-material-32-bytes!"
    _resend_environment(monkeypatch, secret)
    original = b'{"type":"email.sent","data":{"email_id":"one"}}'
    changed = b'{"type":"email.sent","data":{"email_id":"two"}}'
    message_id = "msg_webhook_invalid"
    timestamp = str(int(time.time()))
    signed = message_id.encode() + b"." + timestamp.encode() + b"." + original
    signature = base64.b64encode(hmac.new(secret, signed, hashlib.sha256).digest()).decode()
    response = api_client.generic(
        "POST",
        "/api/v1/webhooks/resend",
        changed.decode(),
        content_type="application/json",
        HTTP_SVIX_ID=message_id,
        HTTP_SVIX_TIMESTAMP=timestamp,
        HTTP_SVIX_SIGNATURE=f"v1,{signature}",
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_webhook_signature"
    assert not ProviderWebhookReceipt.objects.exists()


@override_settings(PROVIDER_MODE="live")
def test_meta_hmac_webhook_and_subscription_verification(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _meta_environment(monkeypatch)
    challenge = api_client.get(
        "/api/v1/webhooks/meta",
        {
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-token-123456",
            "hub.challenge": "challenge-value",
        },
    )
    assert challenge.status_code == 200
    assert challenge.content == b"challenge-value"
    raw = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "statuses": [
                                    {
                                        "id": "wamid.001",
                                        "status": "delivered",
                                        "timestamp": "1785056400",
                                    }
                                ]
                            }
                        }
                    ]
                }
            ],
        },
        separators=(",", ":"),
    ).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    accepted = api_client.generic(
        "POST",
        "/api/v1/webhooks/meta",
        raw.decode(),
        content_type="application/json",
        HTTP_X_HUB_SIGNATURE_256=f"sha256={signature}",
    )
    assert accepted.status_code == 202
    receipt = ProviderWebhookReceipt.objects.get(provider="meta")
    assert receipt.payload == json.loads(raw)
    event = OutboxEvent.objects.get(topic="webhooks.meta.delivery")
    assert "wamid.001" not in str(event.payload)
