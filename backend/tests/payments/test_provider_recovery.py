from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from apps.identity.models import SettlementReadiness
from apps.jobs.errors import JobError
from apps.jobs.providers.base import ProviderRequestError
from apps.jobs.providers.paystack import PaystackPage
from apps.payments.models import (
    Payment,
    PaymentReversal,
    PaymentSource,
    ProviderReconciliationCursor,
    ReconciliationCase,
    RefundStatus,
)
from apps.payments.reconciliation import reconcile_school_transactions
from apps.payments.refunds import create_provider_refund, request_refund
from tests.conftest import create_school, create_user


class UnknownRefundAdapter:
    def __init__(self, *, found: bool) -> None:
        self.found = found
        self.create_calls = 0
        self.list_calls = 0

    def create_refund(self, **values: Any) -> dict[str, Any]:
        del values
        self.create_calls += 1
        raise ProviderRequestError(
            "paystack",
            code="refund_outcome_unknown",
            message="Unknown outcome.",
            retryable=False,
        )

    def list_refunds(self, **values: Any) -> PaystackPage:
        del values
        self.list_calls += 1
        items = (
            (
                {
                    "id": 701,
                    "status": "processed",
                    "amount": 250_000,
                    "merchant_note": "RF-PLACEHOLDER",
                    "processed_at": datetime.now(UTC).isoformat(),
                },
            )
            if self.found
            else ()
        )
        return PaystackPage(
            items=items,
            page=1,
            per_page=100,
            page_count=1,
            total=len(items),
        )


@pytest.mark.django_db
def test_unknown_refund_outcome_is_reconciled_before_any_retry() -> None:
    user = create_user(email="unknown-refund@example.invalid", subject="auth0|unknown")
    school = create_school(slug="unknown-refund")
    payment = Payment.objects.create(
        school=school,
        provider_transaction_id=7010,
        reference="FS-UNKNOWN-REFUND",
        amount_kobo=500_000,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest="1" * 64,
    )
    refund = request_refund(
        school_id=school.id,
        payment_id=payment.id,
        amount_kobo=250_000,
        reason="Recover an unknown provider response safely",
        actor=user,
        idempotency_key_digest="2" * 64,
        request_id="unknown-refund",
        ip_address=None,
    )
    adapter = UnknownRefundAdapter(found=True)

    original_list = adapter.list_refunds

    def list_with_reference(**values: Any) -> PaystackPage:
        page = original_list(**values)
        item = dict(page.items[0])
        item["merchant_note"] = refund.operation_reference
        return PaystackPage(
            items=(item,),
            page=1,
            per_page=100,
            page_count=1,
            total=1,
        )

    adapter.list_refunds = list_with_reference  # type: ignore[method-assign]
    result = create_provider_refund(
        school_id=school.id,
        refund_request_id=refund.id,
        adapter=adapter,  # type: ignore[arg-type]
    )
    assert adapter.create_calls == 1
    assert adapter.list_calls == 1
    assert result.event.status == RefundStatus.PROCESSED
    assert PaymentReversal.objects.get(payment=payment).amount_kobo == 250_000


@pytest.mark.django_db
def test_unknown_refund_is_never_blindly_retried_when_not_found() -> None:
    user = create_user(email="pending-refund@example.invalid", subject="auth0|pending")
    school = create_school(slug="pending-refund")
    payment = Payment.objects.create(
        school=school,
        provider_transaction_id=7020,
        reference="FS-PENDING-REFUND",
        amount_kobo=500_000,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest="3" * 64,
    )
    refund = request_refund(
        school_id=school.id,
        payment_id=payment.id,
        amount_kobo=250_000,
        reason="Do not duplicate an unknown refund",
        actor=user,
        idempotency_key_digest="4" * 64,
        request_id="pending-refund",
        ip_address=None,
    )
    adapter = UnknownRefundAdapter(found=False)
    with pytest.raises(JobError, match="being reconciled"):
        create_provider_refund(
            school_id=school.id,
            refund_request_id=refund.id,
            adapter=adapter,  # type: ignore[arg-type]
        )
    with pytest.raises(JobError, match="requires reconciliation"):
        create_provider_refund(
            school_id=school.id,
            refund_request_id=refund.id,
            adapter=adapter,  # type: ignore[arg-type]
        )
    assert adapter.create_calls == 1
    assert adapter.list_calls == 2


class ReconciliationAdapter:
    def __init__(self) -> None:
        self.reference = "DIRECT-SUBACCOUNT-1"

    def list_transactions(self, **values: Any) -> PaystackPage:
        del values
        return PaystackPage(
            items=({"id": 8801, "reference": self.reference},),
            page=1,
            per_page=100,
            page_count=1,
            total=1,
        )

    def verify_transaction(self, reference: str) -> dict[str, Any]:
        assert reference == self.reference
        return {
            "id": 8801,
            "reference": reference,
            "amount": 750_000,
            "currency": "NGN",
            "status": "success",
            "paid_at": datetime.now(UTC).isoformat(),
            "channel": "bank_transfer",
        }


@pytest.mark.django_db
def test_scheduled_reconciliation_recovers_off_session_transaction() -> None:
    school = create_school(slug="provider-reconcile")
    school.payment_subaccount_reference = "ACCT_RECONCILE"
    school.settlement_readiness = SettlementReadiness.READY
    school.save(
        update_fields=[
            "payment_subaccount_reference",
            "settlement_readiness",
            "updated_at",
        ]
    )
    processed = reconcile_school_transactions(
        school_id=school.id,
        adapter=ReconciliationAdapter(),  # type: ignore[arg-type]
        now=datetime.now(UTC),
    )
    payment = Payment.objects.get(provider_transaction_id=8801)
    assert processed == 1
    assert payment.school_id == school.id
    assert payment.source == PaymentSource.RECONCILIATION
    assert ReconciliationCase.objects.filter(
        payment=payment,
        reason_code="unmatched_provider_transaction",
    ).exists()
    cursor = ProviderReconciliationCursor.objects.get(school=school)
    assert cursor.last_provider_transaction_id == 8801
