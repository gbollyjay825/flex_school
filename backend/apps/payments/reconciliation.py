from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_school_context
from apps.identity.models import School, SettlementReadiness
from apps.jobs.errors import JobError
from apps.jobs.providers.paystack import PaystackAdapter, PaystackPage
from apps.payments.models import PaymentSource, ProviderReconciliationCursor
from apps.payments.paystack import process_verified_transaction

MAX_RECONCILIATION_PAGES = 20
RECONCILIATION_OVERLAP = timedelta(minutes=10)
INITIAL_LOOKBACK = timedelta(hours=24)
PROVIDER_SETTLING_DELAY = timedelta(minutes=2)


class PaystackTransactionAdapter(PaystackAdapter):
    def list_transactions(
        self,
        *,
        subaccount: str,
        from_at: datetime,
        to_at: datetime,
        page: int = 1,
        per_page: int = 100,
    ) -> PaystackPage:
        self.validate_configuration()
        self._validate_page(page, per_page)
        if not subaccount:
            raise ValueError("subaccount is required.")
        response = self.http.request_json(
            "GET",
            self._query_url(
                "/transaction",
                {
                    "page": page,
                    "perPage": per_page,
                    "status": "success",
                    "subaccount": subaccount,
                    "from": self._date_value(from_at),
                    "to": self._date_value(to_at),
                },
            ),
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        return self._page_data(response, operation="transaction list")


def reconcile_school_transactions(
    *,
    school_id: UUID,
    adapter: PaystackTransactionAdapter | None = None,
    now: datetime | None = None,
) -> int:
    effective_now = now or timezone.now()
    window_end = effective_now - PROVIDER_SETTLING_DELAY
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
            message="The school Paystack account is not reconciliation-ready.",
        )
    cursor = ProviderReconciliationCursor.objects.filter(school=school).first()
    window_start = (
        cursor.reconciled_through - RECONCILIATION_OVERLAP
        if cursor is not None
        else window_end - INITIAL_LOOKBACK
    )
    if window_start >= window_end:
        return 0
    provider = adapter or PaystackTransactionAdapter()
    processed = 0
    page_number = 1
    last_provider_id: int | None = None
    while page_number <= MAX_RECONCILIATION_PAGES:
        page = provider.list_transactions(
            subaccount=school.payment_subaccount_reference,
            from_at=window_start,
            to_at=window_end,
            page=page_number,
            per_page=100,
        )
        for item in page.items:
            reference = item.get("reference")
            if not isinstance(reference, str) or not reference.strip():
                raise JobError(
                    code="paystack_invalid_transaction",
                    message="Paystack transaction list returned an invalid reference.",
                    retryable=False,
                )
            verified = provider.verify_transaction(reference.strip())
            if not verified.get("subaccount"):
                verified = {
                    **verified,
                    "subaccount": school.payment_subaccount_reference,
                }
            result = process_verified_transaction(
                data=verified,
                source=PaymentSource.RECONCILIATION,
                provider_event_id=f"reconcile:{verified.get('id', reference)}",
            )
            if result is not None:
                processed += int(result.created)
                provider_id = result.payment.provider_transaction_id
                last_provider_id = max(last_provider_id or provider_id, provider_id)
        if page.page >= page.page_count:
            break
        page_number += 1
    if page_number > MAX_RECONCILIATION_PAGES:
        raise JobError(
            code="paystack_reconciliation_page_limit",
            message="Paystack transaction reconciliation exceeded its bounded page limit.",
            retryable=True,
        )
    completed_at = timezone.now()
    with transaction.atomic():
        set_school_context(school_id)
        ProviderReconciliationCursor.objects.update_or_create(
            school=school,
            defaults={
                "reconciled_through": window_end,
                "last_provider_transaction_id": last_provider_id,
                "last_run_started_at": effective_now,
                "last_run_completed_at": completed_at,
                "last_processed_count": processed,
            },
        )
    return processed


def reconciliation_lag_seconds(*, school_id: UUID, now: datetime | None = None) -> int | None:
    set_school_context(school_id)
    cursor = ProviderReconciliationCursor.objects.filter(school_id=school_id).first()
    if cursor is None:
        return None
    return max(0, int(((now or timezone.now()) - cursor.reconciled_through).total_seconds()))
