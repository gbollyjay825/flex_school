from __future__ import annotations

from django.urls import path

from apps.rbac.views import (
    AuditEventListView,
    AuditExportView,
    PermissionListView,
    RoleAssignmentListCreateView,
    RoleAssignmentRevokeView,
    RoleListView,
)

urlpatterns = [
    path("admin/roles", RoleListView.as_view(), name="role-list"),
    path("admin/permissions", PermissionListView.as_view(), name="permission-list"),
    path(
        "admin/role-assignments",
        RoleAssignmentListCreateView.as_view(),
        name="role-assignment-list",
    ),
    path(
        "admin/role-assignments/<uuid:assignment_id>/revoke",
        RoleAssignmentRevokeView.as_view(),
        name="role-assignment-revoke",
    ),
    path("admin/audit-logs", AuditEventListView.as_view(), name="audit-list"),
    path("admin/audit-logs/export", AuditExportView.as_view(), name="audit-export"),
]
