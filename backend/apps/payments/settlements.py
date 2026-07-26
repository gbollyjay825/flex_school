from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_school_context
from apps.identity.models import School, SettlementReadiness
from apps.jobs.errors import JobError
from apps.jobs.providers.paystack import PaystackAdapter, PaystackPage
from apps.payments.models import SettlementSnapshot, SettlementTransaction
from apps.payments.paystack import canonical_digest, provider_datetime

MAX_PROVIDER_PAGES = 100


def _integer(
    data: Mapping[str, Any],
    names: tuple[str, ...],
    *,
    minimum: int | None = None,
    default: int | None = None,
) -> int:
    value: Any = None
    for name in names:
        if name in data:
            value = data[name]
            break
    if value is None and default is not None:
        return default
    if not isinstance(value, int) or isinstance(value, bool):
        raise JobError(
            code="paystack_invalid_settlement",
            message=f"Paystack settlement field {names[0]} is invalid.",
            retryable=False,
        )
    if minimum is not None and value < minimum:
        raise JobError(
            code="paystack_invalid_settlement",
            message=f"Paystack settlement field {names[0]} is invalid.",
            retryable=False,
        )
    return value


def _text(
    data: Mapping[str, Any],
    names: tuple[str, ...],
    *,
    maximum: int,
    default: str = "",
) -> str:
    value: Any = None
    for name in names:
        if name in data:
            value = data[name]
            break
    if value is None:
        return default
    if not isinstance(value, str) or len(value.strip()) > maximum:
        raise JobError(
            code="paystack_invalid_settlement",
            message=f"Paystack settlement field {names[0]} is invalid.",
            retryable=False,
        )
    return value.strip()


def _optional_datetime(data: Mapping[str, Any], names: tuple[str, ...]) -> datetime | None:
    for name in names:
        value = data.get(name)
        if value:
            return provider_datetime(value, field=name)
    return None


def _all_pages(fetch: Any) -> tuple[dict[str, Any], ...]:
    items: list[dict[str, Any]] = []
    page_number = 1
    while True:
        page: PaystackPage = fetch(page_number)
        items.extend(page.items)
        if page.page >= page.page_count:
            return tuple(items)
        page_number += 1
        if page_number > MAX_PROVIDER_PAGES:
            raise JobError(
                code="paystack_pagination_limit",
                message="Paystack settlement pagination exceeded the safety limit.",
                retryable=False,
            )


def _settlement_transactions(
    adapter: PaystackAdapter,
    settlement_id: int,
) -> tuple[dict[str, Any], ...]:
    return _all_pages(
        lambda page: adapter.list_settlement_transactions(
            settlement_id,
            page=page,
            per_page=100,
        )
    )


def _persist_settlement(
    *,
    school: School,
    data: Mapping[str, Any],
    transactions: tuple[dict[str, Any], ...],
) -> tuple[SettlementSnapshot, bool]:
    settlement_id = _integer(data, ("id",), minimum=1)
    provider_subaccount = _text(
        data,
        ("subaccount", "subaccount_code"),
        maximum=120,
        default=school.payment_subaccount_reference,
    )
    if provider_subaccount and provider_subaccount != school.payment_subaccount_reference:
        raise JobError(
            code="paystack_settlement_tenant_mismatch",
            message="Paystack settlement belongs to another subaccount.",
            retryable=False,
        )
    currency = _text(data, ("currency",), maximum=3, default="NGN")
    if currency != "NGN":
        raise JobError(
            code="paystack_settlement_currency_mismatch",
            message="Paystack settlement currency is not NGN.",
            retryable=False,
        )
    digest = canonical_digest(data)
    with transaction.atomic():
        set_school_context(school.id)
        snapshot, created = SettlementSnapshot.objects.get_or_create(
            provider="paystack",
            provider_settlement_id=settlement_id,
            response_digest=digest,
            defaults={
                "school": school,
                "provider_subaccount": school.payment_subaccount_reference,
                "status": _text(data, ("status",), maximum=32),
                "currency": currency,
                "amount_kobo": _integer(
                    data,
                    ("total_amount", "amount", "effective_amount"),
                    default=0,
                ),
                "fees_kobo": _integer(data, ("total_fees", "fees"), default=0),
                "transaction_count": len(transactions),
                "settlement_date": _optional_datetime(
                    data,
                    ("settlement_date", "settled_at", "paid_at"),
                ),
                "captured_at": timezone.now(),
            },
        )
        if snapshot.school_id != school.id:
            raise JobError(
                code="paystack_settlement_conflict",
                message="Paystack settlement history conflicts with another school.",
                retryable=False,
            )
        for item in transactions:
            provider_transaction_id = _integer(item, ("id",), minimum=1)
            gross = _integer(item, ("amount",), default=0)
            fees = _integer(item, ("fees",), default=0)
            reference = _text(item, ("reference",), maximum=100)
            tx, tx_created = SettlementTransaction.objects.get_or_create(
                settlement=snapshot,
                provider_transaction_id=provider_transaction_id,
                defaults={
                    "school": school,
                    "reference": reference,
                    "gross_amount_kobo": gross,
                    "fees_kobo": fees,
                    "net_amount_kobo": gross - fees,
                    "paid_at": _optional_datetime(item, ("paid_at", "paidAt")),
                    "response_digest": canonical_digest(item),
                },
            )
            if not tx_created and (
                tx.school_id != school.id
                or tx.reference != reference
                or tx.gross_amount_kobo != gross
                or tx.fees_kobo != fees
            ):
                raise JobError(
                    code="paystack_settlement_transaction_conflict",
                    message="Paystack settlement transaction facts conflict with history.",
                    retryable=False,
                )
    return snapshot, created


def sync_school_settlements(
    *,
    school_id: UUID,
    adapter: PaystackAdapter | None = None,
) -> int:
    set_school_context(school_id)
    try:
        school = School.objects.get(id=school_id)
    except School.DoesNotExist as exc:
        raise NotFoundError(message="School was not found.") from exc
    if (
        school.settlement_readiness != SettlementReadiness.READY
        or not school.payment_subaccount_reference
    ):
        raise ConflictError(
            code="payment_account_not_ready",
            message="The school Paystack account is not settlement-ready.",
        )
    provider = adapter or PaystackAdapter()
    settlements = _all_pages(
        lambda page: provider.list_settlements(
            page=page,
            per_page=100,
            subaccount=school.payment_subaccount_reference,
        )
    )
    created_count = 0
    for item in settlements:
        settlement_id = _integer(item, ("id",), minimum=1)
        transactions = _settlement_transactions(provider, settlement_id)
        _, created = _persist_settlement(
            school=school,
            data=item,
            transactions=transactions,
        )
        created_count += int(created)
    return created_count
