from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from django.db.models import Q, QuerySet

from apps.academics.models import StudentGuardianRelationship
from apps.billing.models import BillingDocument, Invoice, PublicPaymentLink
from apps.core.errors import PermissionDeniedError
from apps.identity.models import User
from apps.rbac.models import (
    RoleAssignment,
    RoleCode,
    RoleScope,
    effective_role_assignment_q,
)


class FinanceAccessScope(StrEnum):
    UNSCOPED = "unscoped"
    FAMILY = "family"
    NONE = "none"


UNSCOPED_SCHOOL_FINANCE_ROLES = frozenset(
    {
        RoleCode.SCHOOL_OWNER,
        RoleCode.SCHOOL_ADMIN,
        RoleCode.BURSAR,
        RoleCode.ACCOUNTANT,
    }
)


def _active_assignments(user: User) -> QuerySet[RoleAssignment]:
    return RoleAssignment.objects.filter(
        effective_role_assignment_q(),
        user=user,
        revoked_at__isnull=True,
    )


def finance_access_scope(user: User, school_id: UUID) -> FinanceAccessScope:
    assignments = _active_assignments(user)
    if assignments.filter(
        school__isnull=True,
        role__scope=RoleScope.PLATFORM,
        role__permissions__code="platform.schools.read",
    ).exists():
        return FinanceAccessScope.UNSCOPED
    school_role_codes = set(
        assignments.filter(
            school_id=school_id,
            role__scope=RoleScope.SCHOOL,
        ).values_list("role__code", flat=True)
    )
    if school_role_codes & UNSCOPED_SCHOOL_FINANCE_ROLES:
        return FinanceAccessScope.UNSCOPED
    if RoleCode.PARENT in school_role_codes:
        return FinanceAccessScope.FAMILY
    return FinanceAccessScope.NONE


def require_unscoped_finance_access(user: User, school_id: UUID) -> None:
    if finance_access_scope(user, school_id) == FinanceAccessScope.UNSCOPED:
        return
    raise PermissionDeniedError(
        message="This finance operation requires an unscoped school finance role.",
        details={"required_access_scope": FinanceAccessScope.UNSCOPED},
    )


def family_student_ids(user: User, school_id: UUID) -> QuerySet[StudentGuardianRelationship]:
    return StudentGuardianRelationship.objects.filter(
        school_id=school_id,
        guardian__user=user,
        guardian__archived_at__isnull=True,
        archived_at__isnull=True,
    )


def visible_invoices(
    user: User,
    school_id: UUID,
    queryset: QuerySet[Invoice] | None = None,
) -> QuerySet[Invoice]:
    resolved = queryset if queryset is not None else Invoice.objects.filter(school_id=school_id)
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        return resolved.filter(
            student_id__in=family_student_ids(user, school_id).values("student_id")
        )
    return resolved.none()


def visible_billing_documents(
    user: User,
    school_id: UUID,
    queryset: QuerySet[BillingDocument] | None = None,
) -> QuerySet[BillingDocument]:
    resolved = (
        queryset if queryset is not None else BillingDocument.objects.filter(school_id=school_id)
    )
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        student_ids = family_student_ids(user, school_id).values("student_id")
        return resolved.filter(
            Q(student_id__in=student_ids) | Q(invoice__student_id__in=student_ids)
        ).distinct()
    return resolved.none()


def visible_payment_links(
    user: User,
    school_id: UUID,
    queryset: QuerySet[PublicPaymentLink] | None = None,
) -> QuerySet[PublicPaymentLink]:
    resolved = (
        queryset if queryset is not None else PublicPaymentLink.objects.filter(school_id=school_id)
    )
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        return resolved.filter(
            invoice__student_id__in=family_student_ids(user, school_id).values("student_id")
        )
    return resolved.none()
