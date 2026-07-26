from __future__ import annotations

from django.urls import path

from apps.reporting.views import (
    PlatformDashboardView,
    ReportExportDetailView,
    ReportExportDownloadView,
    ReportExportListCreateView,
    SchoolDashboardView,
)

urlpatterns = [
    path("admin/dashboard", PlatformDashboardView.as_view(), name="reporting-platform-dashboard"),
    path(
        "schools/<uuid:school_id>/dashboard",
        SchoolDashboardView.as_view(),
        name="reporting-school-dashboard",
    ),
    path(
        "schools/<uuid:school_id>/reports/exports",
        ReportExportListCreateView.as_view(),
        name="reporting-export-list",
    ),
    path(
        "schools/<uuid:school_id>/reports/exports/<uuid:export_id>",
        ReportExportDetailView.as_view(),
        name="reporting-export-detail",
    ),
    path(
        "schools/<uuid:school_id>/reports/exports/<uuid:export_id>/download",
        ReportExportDownloadView.as_view(),
        name="reporting-export-download",
    ),
]
