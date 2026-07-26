from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from apps.jobs.errors import JobError
from apps.jobs.providers.paystack import PaystackSubaccount
from apps.payments.models import (
    CheckoutStatus,
    Payment,
    SchoolPaymentAccount,
)
from apps.payments.paystack import (
    _valid_authorization_url,
    begin_public_checkout,
    link_school_subaccount,
    process_verified_transaction,
)
from apps.payments.tasks import expire_stale_checkouts
from tests.conftest import create_school, create_user
from tests.payments.factories import issued_invoice_context


class FakePaystack:
    def __init__(self) -> None:
        self.initialized: dict[str, Any] = {}

    def fetch_subaccount(self, reference: str) -> PaystackSubaccount:
        return PaystackSubaccount(
            provider_id="88",
            code=reference,
            active=True,
            is_verified=True,
            currency="NGN",
            settlement_schedule="auto",
            raw={
                "id": 88,
                "subaccount_code": reference,
                "active": True,
                "is_verified": True,
                "currency": "NGN",
                "settlement_schedule": "auto",
            },
        )

    def initialize_transaction(self, **values: Any) -> dict[str, Any]:
        self.initialized = values
        return {
            "authorization_url": "https://checkout.paystack.com/access-value",
            "access_code": "access-value",
            "reference": values["reference"],
        }


@pytest.mark.django_db
def test_checkout_uses_only_persisted_invoice_and_recipient_facts() -> None:
    user = create_user(email="checkout@example.invalid", subject="auth0|checkout")
    school = create_school(slug="checkout")
    context = issued_invoice_context(school=school, user=user, amount_kobo=4_250_000)
    provider = FakePaystack()

    result = begin_public_checkout(
        token=context.token,
        idempotency_key="checkout-key",
        request_id="checkout-request",
        adapter=provider,  # type: ignore[arg-type]
    )

    assert result.checkout.amount_kobo == 4_250_000
    assert provider.initialized["amount_kobo"] == 4_250_000
    assert provider.initialized["email"] == "guardian@example.invalid"
    assert provider.initialized["subaccount"] == "ACCT_TESTSCHOOL"
    assert provider.initialized["metadata"] == {"checkout_id": str(result.checkout.id)}
    assert result.checkout.status == CheckoutStatus.INITIALIZED

    replay = begin_public_checkout(
        token=context.token,
        idempotency_key="checkout-key",
        request_id="checkout-replay",
        adapter=provider,  # type: ignore[arg-type]
    )
    assert replay.checkout.id == result.checkout.id
    assert replay.created is False


@pytest.mark.django_db
def test_only_paystack_checkout_host_is_accepted() -> None:
    assert (
        _valid_authorization_url("https://checkout.paystack.com/abc")
        == "https://checkout.paystack.com/abc"
    )
    with pytest.raises(JobError, match="invalid checkout URL"):
        _valid_authorization_url("https://evil.example/redirect")
    with pytest.raises(JobError, match="invalid checkout URL"):
        _valid_authorization_url("https://checkout.paystack.com.evil.example/redirect")


@pytest.mark.django_db
def test_expired_checkout_can_still_accept_late_verified_webhook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = create_user(email="late@example.invalid", subject="auth0|late")
    school = create_school(slug="late")
    context = issued_invoice_context(school=school, user=user, amount_kobo=900_000)
    provider = FakePaystack()
    checkout = begin_public_checkout(
        token=context.token,
        idempotency_key="late-key",
        request_id="late-request",
        adapter=provider,  # type: ignore[arg-type]
    ).checkout
    simulated_expiry_time = checkout.created_at + timedelta(hours=49)
    monkeypatch.setattr(
        "apps.payments.tasks.timezone",
        SimpleNamespace(now=lambda: simulated_expiry_time),
    )

    assert expire_stale_checkouts.run() == 1
    checkout.refresh_from_db()
    assert checkout.status == CheckoutStatus.EXPIRED

    result = process_verified_transaction(
        data={
            "id": 22001,
            "reference": checkout.reference,
            "amount": checkout.amount_kobo,
            "currency": "NGN",
            "status": "success",
            "paid_at": datetime.now(UTC).isoformat(),
            "channel": "card",
            "subaccount": {"subaccount_code": "ACCT_TESTSCHOOL"},
            "customer": {"customer_code": "CUS_private"},
        },
        source="webhook",
        provider_event_id="charge.success:22001",
    )
    assert result is not None
    assert result.created is True
    checkout.refresh_from_db()
    assert checkout.status == CheckoutStatus.SUCCEEDED
    assert Payment.objects.filter(reference=checkout.reference).count() == 1
    duplicate = process_verified_transaction(
        data={
            "id": 22001,
            "reference": checkout.reference,
            "amount": checkout.amount_kobo,
            "currency": "NGN",
            "status": "success",
            "paid_at": result.payment.paid_at.isoformat(),
            "channel": "card",
            "subaccount": {"subaccount_code": "ACCT_TESTSCHOOL"},
            "customer": {"customer_code": "CUS_private"},
        },
        source="verification",
        provider_event_id="verify:late",
    )
    assert duplicate is not None
    assert duplicate.created is False
    assert Payment.objects.filter(reference=checkout.reference).count() == 1


@pytest.mark.django_db
def test_platform_link_verifies_and_stores_account_without_api_exposure() -> None:
    user = create_user(email="linker@example.invalid", subject="auth0|linker")
    school = create_school(slug="linker")
    provider = FakePaystack()
    account, readiness = link_school_subaccount(
        school_id=school.id,
        subaccount_code="ACCT_LINKED",
        reason="Verified during platform onboarding",
        actor=user,
        request_id="link-request",
        ip_address=None,
        adapter=provider,  # type: ignore[arg-type]
    )
    school.refresh_from_db()
    assert account.provider_reference == "ACCT_LINKED"
    assert readiness.settlement_ready is True
    assert school.payment_subaccount_reference == "ACCT_LINKED"
    assert SchoolPaymentAccount.objects.filter(provider_reference="ACCT_LINKED").count() == 1
