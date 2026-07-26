from __future__ import annotations

from django.urls import path

from apps.jobs.views import (
    DeadLetterListView,
    DeadLetterRequeueView,
    OutboxEventListView,
    ProviderReadinessView,
    QueueMetricsView,
    TaskRunListView,
)

urlpatterns = [
    path(
        "admin/providers/readiness",
        ProviderReadinessView.as_view(),
        name="provider-readiness",
    ),
    path("admin/jobs/metrics", QueueMetricsView.as_view(), name="jobs-metrics"),
    path("admin/jobs/outbox", OutboxEventListView.as_view(), name="jobs-outbox"),
    path("admin/jobs/task-runs", TaskRunListView.as_view(), name="jobs-task-runs"),
    path(
        "admin/jobs/dead-letters",
        DeadLetterListView.as_view(),
        name="jobs-dead-letters",
    ),
    path(
        "admin/jobs/dead-letters/<uuid:record_id>/requeue",
        DeadLetterRequeueView.as_view(),
        name="jobs-dead-letter-requeue",
    ),
]
