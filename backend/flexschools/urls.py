from __future__ import annotations

from django.urls import include, path, re_path
from django.urls.resolvers import URLPattern, URLResolver
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.metrics import MetricsView
from apps.core.views import api_not_found

api_patterns: list[URLPattern | URLResolver] = [
    path("", include("apps.core.urls")),
    path("", include("apps.identity.urls")),
    path("", include("apps.rbac.urls")),
    path("", include("apps.jobs.urls")),
    path("", include("apps.academics.urls")),
    path("", include("apps.billing.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.communications.urls")),
    path("", include("apps.lending.urls")),
    path("", include("apps.reporting.urls")),
    path("openapi.json", SpectacularAPIView.as_view(), name="openapi"),
    path(
        "docs",
        SpectacularSwaggerView.as_view(url_name="openapi"),
        name="api-docs",
    ),
    re_path(r"^(?P<unmatched>.*)$", api_not_found, name="api-not-found"),
]

urlpatterns = [
    path("api/v1/", include(api_patterns)),
    path("metrics", MetricsView.as_view(), name="legacy-metrics"),
]
