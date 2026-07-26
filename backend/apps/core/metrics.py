from __future__ import annotations

import hmac
import time
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from drf_spectacular.utils import extend_schema
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.prometheus import scrape_registry
from apps.core.tenant import set_platform_context

REQUEST_COUNT = Counter(
    "flexschools_http_requests_total",
    "HTTP requests handled by Django.",
    ("method", "route", "status"),
)
REQUEST_LATENCY = Histogram(
    "flexschools_http_request_duration_seconds",
    "Django HTTP request latency.",
    ("method", "route"),
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
READINESS = Gauge(
    "flexschools_readiness_dependency",
    "Dependency readiness, where 1 is ready and 0 is unavailable.",
    ("dependency",),
    multiprocess_mode="livemostrecent",
)


def set_readiness(dependency: str, ready: bool) -> None:
    READINESS.labels(dependency=dependency).set(1 if ready else 0)


class RequestMetricsMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        started = time.monotonic()
        response = self.get_response(request)
        route = "unmatched"
        if request.resolver_match is not None:
            # URL names are bounded identifiers. Route templates can contain
            # tenant/user parameter names and do not belong in metric labels.
            route = request.resolver_match.view_name or "unnamed"
        method = (request.method or "UNKNOWN").upper()
        status_code = str(response.status_code)
        REQUEST_COUNT.labels(method=method, route=route, status=status_code).inc()
        REQUEST_LATENCY.labels(method=method, route=route).observe(time.monotonic() - started)
        return response


class MetricsView(APIView):
    authentication_classes: list[type] = []
    permission_classes = [AllowAny]

    @extend_schema(exclude=True)
    def get(self, request: Request) -> HttpResponse | Response:
        provided = request.headers.get("Authorization", "")
        expected = f"Bearer {settings.METRICS_TOKEN}"
        if not hmac.compare_digest(provided, expected):
            return Response(
                {
                    "error": {
                        "code": "authentication_required",
                        "message": "Valid metrics authentication is required.",
                        "details": {},
                        "request_id": getattr(request, "request_id", ""),
                    }
                },
                status=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        set_platform_context()
        from apps.jobs.metrics import refresh_prometheus_metrics
        from apps.payments.metrics import refresh_reconciliation_metrics

        refresh_prometheus_metrics()
        refresh_reconciliation_metrics(0)
        return HttpResponse(
            generate_latest(scrape_registry()),
            content_type=CONTENT_TYPE_LATEST,
        )
