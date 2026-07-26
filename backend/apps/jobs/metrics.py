from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from django.utils import timezone
from prometheus_client import Gauge

from apps.jobs.models import OutboxStatus, TaskRunState
from apps.jobs.services import (
    oldest_running_task_at,
    queue_snapshot,
    task_state_counts,
    webhook_lag_by_provider,
)

OUTBOX_EVENTS = Gauge(
    "flexschools_outbox_events",
    "Durable outbox events by state.",
    ("state",),
    multiprocess_mode="livemostrecent",
)
OUTBOX_OLDEST_READY = Gauge(
    "flexschools_outbox_oldest_ready_seconds",
    "Age in seconds of the oldest outbox event ready for dispatch.",
    multiprocess_mode="livemostrecent",
)
OUTBOX_RETRIES = Gauge(
    "flexschools_outbox_retries",
    "Current cumulative retry deliveries recorded by durable outbox events.",
    multiprocess_mode="livemostrecent",
)
UNRESOLVED_DEAD_LETTERS = Gauge(
    "flexschools_jobs_dead_letters",
    "Unresolved dead-letter occurrences.",
    multiprocess_mode="livemostrecent",
)
UNPROCESSED_WEBHOOKS = Gauge(
    "flexschools_provider_webhooks_unprocessed",
    "Provider webhook receipts that have not reached processed state.",
    multiprocess_mode="livemostrecent",
)
OLDEST_UNPROCESSED_WEBHOOK = Gauge(
    "flexschools_provider_webhook_oldest_seconds",
    "Age in seconds of the oldest unprocessed provider webhook.",
    multiprocess_mode="livemostrecent",
)
WEBHOOK_LAG = Gauge(
    "flexschools_provider_webhook_lag_seconds",
    "Age in seconds of the oldest unprocessed webhook by provider.",
    ("provider",),
    multiprocess_mode="livemostrecent",
)
TASK_RUNS = Gauge(
    "flexschools_task_runs",
    "Durable Celery task runs by state.",
    ("state",),
    multiprocess_mode="livemostrecent",
)
OLDEST_RUNNING_TASK = Gauge(
    "flexschools_task_oldest_running_seconds",
    "Age in seconds of the oldest currently running durable task.",
    multiprocess_mode="livemostrecent",
)
OUTBOX_STATES = tuple(value for value, _label in OutboxStatus.choices)
TASK_STATES = tuple(value for value, _label in TaskRunState.choices)
WEBHOOK_PROVIDERS = ("meta", "paystack", "resend")


def _age_seconds(value: object | None) -> float | None:
    if not isinstance(value, datetime):
        return None
    return max(0.0, (timezone.now() - value).total_seconds())


def queue_metrics() -> dict[str, Any]:
    snapshot = queue_snapshot()
    result = asdict(snapshot)
    result["oldest_ready_age_seconds"] = _age_seconds(snapshot.oldest_ready_at)
    result["oldest_unprocessed_webhook_age_seconds"] = _age_seconds(
        snapshot.oldest_unprocessed_webhook_at
    )
    result.pop("oldest_ready_at", None)
    result.pop("oldest_unprocessed_webhook_at", None)
    result["task_states"] = task_state_counts()
    result["oldest_running_task_age_seconds"] = _age_seconds(oldest_running_task_at())
    result["webhook_lag_seconds"] = {
        provider: _age_seconds(oldest) for provider, oldest in webhook_lag_by_provider().items()
    }
    return result


def refresh_prometheus_metrics() -> dict[str, Any]:
    values = queue_metrics()
    for state in OUTBOX_STATES:
        OUTBOX_EVENTS.labels(state=state).set(int(values.get(state, 0)))
    OUTBOX_OLDEST_READY.set(float(values["oldest_ready_age_seconds"] or 0))
    OUTBOX_RETRIES.set(int(values["total_retries"]))
    UNRESOLVED_DEAD_LETTERS.set(int(values["unresolved_dead_letters"]))
    UNPROCESSED_WEBHOOKS.set(int(values["unprocessed_webhooks"]))
    OLDEST_UNPROCESSED_WEBHOOK.set(float(values["oldest_unprocessed_webhook_age_seconds"] or 0))
    task_states = values["task_states"]
    for state in TASK_STATES:
        TASK_RUNS.labels(state=state).set(int(task_states.get(state, 0)))
    OLDEST_RUNNING_TASK.set(float(values["oldest_running_task_age_seconds"] or 0))
    provider_lag = values["webhook_lag_seconds"]
    for provider in WEBHOOK_PROVIDERS:
        WEBHOOK_LAG.labels(provider=provider).set(float(provider_lag.get(provider) or 0))
    return values
