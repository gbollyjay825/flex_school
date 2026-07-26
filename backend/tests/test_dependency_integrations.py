from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import override_settings
from rest_framework import exceptions
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.billing.documents import (
    render_invoice_pdf,
    render_receipt_pdf,
    render_statement_pdf,
)
from apps.identity import authentication
from apps.identity.authentication import Auth0JWTAuthentication
from apps.identity.models import User, UserStatus


def _token(
    *,
    private_key: rsa.RSAPrivateKey,
    audience: str,
    subject: str,
) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": subject,
            "aud": audience,
            "iss": "https://tenant.auth0.test/",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "dependency-regression-key"},
    )


@pytest.mark.django_db
@override_settings(
    AUTH_TEST_BYPASS_ENABLED=False,
    AUTH0_ALGORITHMS=("RS256",),
    AUTH0_AUDIENCE="https://api.flexschools.test",
    AUTH0_ISSUER="https://tenant.auth0.test/",
    AUTH0_LEEWAY_SECONDS=0,
)
def test_pyjwt_verifies_auth0_access_token_and_rejects_wrong_audience(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject = "auth0|dependency-regression"
    expected_user = User.objects.create_user(
        email="jwt-regression@example.invalid",
        auth0_subject=subject,
        full_name="JWT Regression",
        status=UserStatus.ACTIVE,
    )
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    valid_token = _token(
        private_key=private_key,
        audience="https://api.flexschools.test",
        subject=subject,
    )

    class FakeJwksClient:
        def get_signing_key_from_jwt(self, candidate: str) -> SimpleNamespace:
            assert candidate == valid_token
            return SimpleNamespace(key=public_key)

    monkeypatch.setattr(authentication, "_jwks_client", FakeJwksClient)
    raw_request = APIRequestFactory().get(
        "/api/v1/auth/me",
        HTTP_AUTHORIZATION=f"Bearer {valid_token}",
    )

    authenticated = Auth0JWTAuthentication().authenticate(Request(raw_request))

    assert authenticated is not None
    user, claims = authenticated
    assert user == expected_user
    assert claims["sub"] == subject

    invalid_token = _token(
        private_key=private_key,
        audience="https://wrong-audience.flexschools.test",
        subject=subject,
    )
    monkeypatch.setattr(
        authentication,
        "_jwks_client",
        lambda: SimpleNamespace(
            get_signing_key_from_jwt=lambda candidate: SimpleNamespace(key=public_key)
        ),
    )
    invalid_request = APIRequestFactory().get(
        "/api/v1/auth/me",
        HTTP_AUTHORIZATION=f"Bearer {invalid_token}",
    )

    with pytest.raises(exceptions.AuthenticationFailed, match="Invalid or expired"):
        Auth0JWTAuthentication().authenticate(Request(invalid_request))


def test_weasyprint_renders_all_supported_financial_documents() -> None:
    invoice_pdf = render_invoice_pdf(
        {
            "invoice_number": "INV-2026-0001",
            "school_name": "Flex Test School",
            "recipient": {
                "student_name": "Ada Nwosu",
                "student_number": "STU-001",
            },
            "due_date": "2026-09-30",
            "fee_items": [
                {
                    "code": "tuition",
                    "name": "Tuition",
                    "amount_kobo": 2_500_000,
                }
            ],
            "original_amount_kobo": 2_500_000,
            "adjustment_total_kobo": 0,
            "paid_amount_kobo": 500_000,
            "balance_kobo": 2_000_000,
        }
    )
    statement_pdf = render_statement_pdf(
        {
            "school_name": "Flex Test School",
            "student_name": "Ada Nwosu",
            "generated_at": "2026-07-26T12:00:00Z",
            "invoices": [
                {
                    "invoice_number": "INV-2026-0001",
                    "issued_at": "2026-07-01T12:00:00Z",
                    "state": "part_paid",
                    "balance_kobo": 2_000_000,
                }
            ],
            "outstanding_kobo": 2_000_000,
        }
    )
    receipt_pdf = render_receipt_pdf(
        {
            "school_name": "Flex Test School",
            "receipt_reference": "RCP-2026-0001",
            "invoice_number": "INV-2026-0001",
            "received_at": "2026-07-26T12:00:00Z",
            "amount_kobo": 500_000,
        }
    )

    for document in (invoice_pdf, statement_pdf, receipt_pdf):
        assert document.startswith(b"%PDF-")
        assert len(document) > 1_000
        assert b"%%EOF" in document[-64:]
