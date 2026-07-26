from __future__ import annotations

from django.db.models import Min
from django.utils import timezone
from prometheus_client import Counter, Gauge

from apps.payments.models import ProviderReconciliationCursor

RECONCILIATION_LAG = Gauge(
    "flexschools_payments_reconciliation_lag_seconds",
    "Age of the oldest successful Paystack transaction reconciliation checkpoint.",
    multiprocess_mode="livemostrecent",
)
RECONCILED_PAYMENTS = Counter(
    "flexschools_payments_reconciled_total",
    "Provider transactions newly recovered through scheduled reconciliation.",
)


def refresh_reconciliation_metrics(processed_count: int) -> None:
    oldest = ProviderReconciliationCursor.objects.aggregate(value=Min("reconciled_through"))[
        "value"
    ]
    lag = 0.0 if oldest is None else max(0.0, (timezone.now() - oldest).total_seconds())
    RECONCILIATION_LAG.set(lag)
    if processed_count > 0:
        RECONCILED_PAYMENTS.inc(processed_count)
