from __future__ import annotations

from dataclasses import dataclass

from apps.rbac.models import RoleCode, RoleScope

PERMISSIONS: dict[str, str] = {
    "platform.dashboard.read": "View platform operational metrics",
    "platform.schools.read": "View every school on the platform",
    "platform.schools.manage": "Create and manage schools",
    "platform.users.read": "View platform users",
    "platform.users.manage": "Invite and manage platform users",
    "platform.roles.assign": "Assign and revoke protected roles",
    "platform.audit.read": "View platform-wide audit history",
    "platform.audit.export": "Export platform-wide audit history",
    "platform.providers.read": "View provider configuration status without credential values",
    "platform.jobs.manage": "Requeue failed background work after operational review",
    "school.profile.read": "View a school profile",
    "school.profile.manage": "Update a school profile",
    "school.memberships.read": "View school memberships",
    "school.memberships.manage": "Invite and manage school memberships",
    "school.roles.assign": "Assign and revoke non-owner school roles",
    "school.permissions.read": "View the school role and permission catalog",
    "school.audit.read": "View school audit history",
    "school.audit.export": "Export school audit history",
    "school.academics.read": "View academic periods and classes",
    "school.academics.manage": "Manage academic periods and classes",
    "school.students.read": "View relationship-scoped student records",
    "school.students.manage": "Manage student and guardian records",
    "school.imports.manage": "Run school data imports",
    "school.fee_schedules.read": "View fee schedules",
    "school.fee_schedules.manage": "Manage and publish fee schedules",
    "school.invoices.read": "View invoices and statements",
    "school.invoices.manage": "Draft and adjust invoices",
    "school.invoices.issue": "Issue invoice batches",
    "school.payments.read": "View payments and receipts",
    "school.payments.manage": "Manage payment reconciliation",
    "school.settlements.read": "View provider-derived settlements",
    "school.messaging.read": "View messaging jobs and delivery history",
    "school.messaging.manage": "Create and schedule approved messages",
    "school.reporting.read": "View and export school reports",
}

ALL_PERMISSIONS = frozenset(PERMISSIONS)
SCHOOL_PERMISSIONS = frozenset(code for code in PERMISSIONS if code.startswith("school."))


@dataclass(frozen=True)
class RoleDefinition:
    name: str
    description: str
    scope: str
    permissions: frozenset[str]


ROLE_DEFINITIONS: dict[str, RoleDefinition] = {
    RoleCode.PLATFORM_SUPER_ADMIN: RoleDefinition(
        "Platform Super Admin",
        "Full FlexSchools platform administration",
        RoleScope.PLATFORM,
        ALL_PERMISSIONS,
    ),
    RoleCode.SUPPORT_ADMIN: RoleDefinition(
        "Support Admin",
        "Read-only platform and tenant support access",
        RoleScope.PLATFORM,
        frozenset(
            code
            for code in ALL_PERMISSIONS
            if code.endswith(".read") or code in {"platform.dashboard.read"}
        ),
    ),
    RoleCode.SCHOOL_OWNER: RoleDefinition(
        "School Owner",
        "Full administration of one school",
        RoleScope.SCHOOL,
        SCHOOL_PERMISSIONS,
    ),
    RoleCode.SCHOOL_ADMIN: RoleDefinition(
        "School Admin",
        "Day-to-day school administration",
        RoleScope.SCHOOL,
        SCHOOL_PERMISSIONS - {"school.profile.manage"},
    ),
    RoleCode.BURSAR: RoleDefinition(
        "Bursar",
        "Fee collection and school finance operations",
        RoleScope.SCHOOL,
        frozenset(
            {
                "school.profile.read",
                "school.memberships.read",
                "school.fee_schedules.read",
                "school.fee_schedules.manage",
                "school.invoices.read",
                "school.invoices.manage",
                "school.invoices.issue",
                "school.payments.read",
                "school.payments.manage",
                "school.settlements.read",
                "school.reporting.read",
                "school.messaging.read",
                "school.messaging.manage",
            }
        ),
    ),
    RoleCode.ACCOUNTANT: RoleDefinition(
        "Accountant",
        "Accounting, reconciliation, and audit",
        RoleScope.SCHOOL,
        frozenset(
            {
                "school.profile.read",
                "school.memberships.read",
                "school.audit.read",
                "school.audit.export",
                "school.fee_schedules.read",
                "school.invoices.read",
                "school.payments.read",
                "school.payments.manage",
                "school.settlements.read",
                "school.reporting.read",
            }
        ),
    ),
    RoleCode.TEACHER: RoleDefinition(
        "Teacher",
        "Teaching and relationship-scoped academic access",
        RoleScope.SCHOOL,
        frozenset(
            {
                "school.profile.read",
                "school.academics.read",
                "school.students.read",
            }
        ),
    ),
    RoleCode.PARENT: RoleDefinition(
        "Parent",
        "Linked-child and finance access",
        RoleScope.SCHOOL,
        frozenset(
            {
                "school.profile.read",
                "school.students.read",
                "school.invoices.read",
                "school.payments.read",
            }
        ),
    ),
}
