from __future__ import annotations

from django.urls import path

from apps.core.views import LiveView, ReadyView, VersionView

urlpatterns = [
    path("health/live", LiveView.as_view(), name="health-live"),
    path("health/ready", ReadyView.as_view(), name="health-ready"),
    path("version", VersionView.as_view(), name="version"),
]
