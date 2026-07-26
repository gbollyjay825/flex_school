from __future__ import annotations

from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

urlpatterns = [
    path("api/v1/", include("apps.communications.urls")),
    path("api/v1/openapi.json", SpectacularAPIView.as_view(), name="openapi"),
]
