from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.core.errors import ConflictError
from apps.payments.financials import (
    allocate_payment,
    apply_payment_reversal,
    payment_capacity,
    reverse_allocation,
)
from apps.payments.models import AllocationSource, Payment, PaymentSource, RefundStatus
from apps.payments.refunds import record_refund_update, request_refund
from tests.conftest import create_school, create_user
from tests.payments.factories import issued_invoice_context


@pytest.mark.django_db
def test_allocation_and_reversal_preserve_both_capacities() -> None:
    user = create_user(email="finance@example.invalid", subject="auth0|finance")
    school = create_school(slug="finance")
    context = issued_invoice_context(school=school, user=user, amount_kobo=1_000_000)
    payment = Payment.objects.create(
        school=school,
        provider_transaction_id=1001,
        reference="FS-PAYMENT-1001",
        amount_kobo=800_000,
        paid_at=datetime.now(UTC),
        channel="card",
        source=PaymentSource.WEBHOOK,
        response_digest="a" * 64,
    )

    allocation = allocate_payment(
        school_id=school.id,
        payment_id=payment.id,
        invoice_id=context.invoice.id,
        amount_kobo=800_000,
        source=AllocationSource.MANUAL,
        actor=user,
    )
    context.invoice.refresh_from_db()
    assert context.invoice.paid_amount_kobo == 800_000
    assert context.invoice.balance_kobo == 200_000
    assert payment_capacity(payment).available_kobo == 0

    with pytest.raises(ConflictError, match="unallocated payment"):
        allocate_payment(
            school_id=school.id,
            payment_id=payment.id,
            invoice_id=context.invoice.id,
            amount_kobo=1,
            source=AllocationSource.MANUAL,
        )

    reverse_allocation(
        school_id=school.id,
        allocation_id=allocation.id,
        amount_kobo=300_000,
        reason="Bank confirmed a partial chargeback",
        source=AllocationSource.MANUAL,
        actor=user,
    )
    context.invoice.refresh_from_db()
    assert context.invoice.paid_amount_kobo == 500_000
    assert context.invoice.balance_kobo == 500_000
    assert payment_capacity(payment).available_kobo == 300_000


@pytest.mark.django_db
def test_provider_reversal_reopens_invoice_without_over_reversing() -> None:
    user = create_user(email="reversal@example.invalid", subject="auth0|reversal")
    school = create_school(slug="reversal")
    context = issued_invoice_context(school=school, user=user, amount_kobo=1_000_000)
    payment = Payment.objects.create(
        school=school,
        provider_transaction_id=1002,
        reference="FS-PAYMENT-1002",
        amount_kobo=1_000_000,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest="b" * 64,
    )
    allocate_payment(
        school_id=school.id,
        payment_id=payment.id,
        invoice_id=context.invoice.id,
        amount_kobo=1_000_000,
        source=AllocationSource.CHECKOUT,
    )

    apply_payment_reversal(
        school_id=school.id,
        payment_id=payment.id,
        amount_kobo=400_000,
        reason="Paystack refund processed",
        provider_event_id="refund:400:processed",
        effective_at=datetime.now(UTC),
    )
    context.invoice.refresh_from_db()
    assert context.invoice.paid_amount_kobo == 600_000
    assert context.invoice.balance_kobo == 400_000
    assert payment_capacity(payment).reversed_kobo == 400_000
    assert payment_capacity(payment).available_kobo == 0

    with pytest.raises(ConflictError, match="remaining payment"):
        apply_payment_reversal(
            school_id=school.id,
            payment_id=payment.id,
            amount_kobo=700_000,
            reason="Invalid duplicate reversal",
            provider_event_id="refund:700:processed",
            effective_at=datetime.now(UTC),
        )


@pytest.mark.django_db
def test_processed_refund_is_not_double_counted_for_next_partial_refund() -> None:
    user = create_user(email="refund@example.invalid", subject="auth0|refund")
    school = create_school(slug="refund")
    payment = Payment.objects.create(
        school=school,
        provider_transaction_id=1003,
        reference="FS-PAYMENT-1003",
        amount_kobo=1_000_000,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest="c" * 64,
    )
    first = request_refund(
        school_id=school.id,
        payment_id=payment.id,
        amount_kobo=400_000,
        reason="Parent requested a partial refund",
        actor=user,
        idempotency_key_digest="d" * 64,
        request_id="refund-one",
        ip_address=None,
    )
    result = record_refund_update(
        refund_request=first,
        data={
            "id": 901,
            "status": "processed",
            "amount": 400_000,
            "processed_at": datetime.now(UTC).isoformat(),
        },
        provider_event_id="refund.processed:901",
    )
    assert result.event.status == RefundStatus.PROCESSED

    second = request_refund(
        school_id=school.id,
        payment_id=payment.id,
        amount_kobo=600_000,
        reason="Refund the remaining provider balance",
        actor=user,
        idempotency_key_digest="e" * 64,
        request_id="refund-two",
        ip_address=None,
    )
    assert second.amount_kobo == 600_000
