from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from django.db import IntegrityError, connection, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.models import (
    Membership,
    MembershipStatus,
    School,
    SchoolStatus,
    User,
    UserStatus,
)
from apps.rbac.catalog import PERMISSIONS, ROLE_DEFINITIONS
from apps.rbac.models import (
    AuditEvent,
    Permission,
    Role,
    RoleAssignment,
    RoleCode,
    RoleScope,
    effective_role_assignment_q,
)


def record_audit_event(
    *,
    actor: User | None,
    school: School | None,
    action: str,
    target_type: str,
    target_id: str,
    metadata: dict[str, Any],
    request_id: str,
    ip_address: str | None,
    outcome: str = "success",
) -> AuditEvent:
    if connection.vendor != "postgresql":
        return AuditEvent.objects.create(
            actor_user=actor,
            school=school,
            action=action,
            target_type=target_type,
            target_id=target_id,
            outcome=outcome,
            event_metadata=metadata,
            request_id=request_id,
            ip_address=ip_address,
        )
    event_id = uuid4()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT flexschools_insert_audit_event(
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s::jsonb,
                %s,
                %s::inet
            )
            """,
            [
                event_id,
                actor.id if actor is not None else None,
                school.id if school is not None else None,
                action,
                target_type,
                target_id,
                outcome,
                json.dumps(metadata, separators=(",", ":"), sort_keys=True),
                request_id,
                ip_address,
            ],
        )
    return AuditEvent.objects.get(id=event_id)


def _create_role_assignment_row(
    *,
    target: User,
    role: Role,
    school: School | None,
    actor: User,
    reason: str,
    allow_invited: bool,
) -> RoleAssignment:
    if connection.vendor != "postgresql":
        return RoleAssignment.objects.create(
            user=target,
            role=role,
            school=school,
            assigned_by=actor,
            assignment_reason=reason,
        )
    assignment_id = uuid4()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT flexschools_create_role_assignment(
                %s, %s, %s, %s, %s, %s, %s
            )
            """,
            [
                assignment_id,
                target.id,
                role.id,
                school.id if school is not None else None,
                actor.id,
                reason,
                allow_invited,
            ],
        )
    return RoleAssignment.objects.get(id=assignment_id)


def _revoke_role_assignment_row(
    *,
    assignment: RoleAssignment,
    actor: User,
    reason: str,
    revoked_at: datetime,
) -> bool:
    if connection.vendor != "postgresql":
        return (
            RoleAssignment.objects.filter(
                id=assignment.id,
                revoked_at__isnull=True,
            ).update(
                revoked_at=revoked_at,
                revoked_by=actor,
                revocation_reason=reason,
                updated_at=revoked_at,
            )
            == 1
        )
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT flexschools_revoke_role_assignment(%s, %s, %s, %s)
            """,
            [assignment.id, actor.id, reason, revoked_at],
        )
        row = cursor.fetchone()
    return row is not None and row[0] is True


def revoke_invitation_reservation_row(
    *,
    invitation_id: UUID,
    actor: User | None,
    authorizer: User,
    reason: str,
    revoked_at: datetime,
    assignment_id: UUID,
) -> bool:
    if connection.vendor != "postgresql":
        return (
            RoleAssignment.objects.filter(
                id=assignment_id,
                revoked_at__isnull=True,
            ).update(
                revoked_at=revoked_at,
                revoked_by=authorizer,
                revocation_reason=reason,
                updated_at=revoked_at,
            )
            == 1
        )
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT flexschools_revoke_invitation_reservation(%s, %s, %s, %s)
            """,
            [
                invitation_id,
                actor.id if actor is not None else None,
                reason,
                revoked_at,
            ],
        )
        row = cursor.fetchone()
    return row is not None and row[0] is True


@transaction.atomic
def bootstrap_catalog() -> None:
    permissions: dict[str, Permission] = {}
    for code, description in PERMISSIONS.items():
        permission, _ = Permission.objects.update_or_create(
            code=code,
            defaults={"description": description},
        )
        permissions[code] = permission
    for code, definition in ROLE_DEFINITIONS.items():
        role, _ = Role.objects.update_or_create(
            code=code,
            defaults={
                "name": definition.name,
                "description": definition.description,
                "scope": definition.scope,
                "is_system": True,
            },
        )
        role.permissions.set(permissions[item] for item in sorted(definition.permissions))


def _active_assignments(user: User) -> QuerySet[RoleAssignment]:
    if user.status != UserStatus.ACTIVE:
        return RoleAssignment.objects.none()
    return RoleAssignment.objects.filter(
        effective_role_assignment_q(),
        user=user,
        revoked_at__isnull=True,
    )


def has_permission(user: User, permission_code: str, school_id: UUID | None = None) -> bool:
    assignments = _active_assignments(user).filter(role__permissions__code=permission_code)
    if school_id is None:
        return assignments.filter(
            role__scope=RoleScope.PLATFORM,
            school__isnull=True,
        ).exists()
    school_is_active = School.objects.filter(
        id=school_id,
        status=SchoolStatus.ACTIVE,
    ).exists()
    school_scope = Q(pk__in=[])
    if school_is_active:
        active_member = Membership.objects.filter(
            user=user,
            school_id=school_id,
            status=MembershipStatus.ACTIVE,
        ).exists()
        if active_member:
            school_scope = Q(role__scope=RoleScope.SCHOOL, school_id=school_id)
    return assignments.filter(
        Q(role__scope=RoleScope.PLATFORM, school__isnull=True) | school_scope
    ).exists()


def require_permission(user: User, permission_code: str, school_id: UUID | None = None) -> None:
    if not has_permission(user, permission_code, school_id):
        raise PermissionDeniedError(details={"required_permission": permission_code})


def require_any_permission(
    user: User,
    permission_codes: Iterable[str],
    school_id: UUID | None = None,
) -> None:
    codes = tuple(permission_codes)
    if any(has_permission(user, code, school_id) for code in codes):
        return
    raise PermissionDeniedError(details={"required_permissions": list(codes)})


def activate_platform_access(user: User, permission_code: str) -> None:
    require_permission(user, permission_code)
    set_platform_context()


def activate_school_access(
    user: User,
    school_id: UUID,
    permission_codes: Iterable[str],
) -> None:
    set_school_context(school_id)
    require_any_permission(user, permission_codes, school_id)


def effective_platform_access(user: User) -> tuple[list[str], list[str]]:
    assignments = _active_assignments(user).filter(
        role__scope=RoleScope.PLATFORM,
        school__isnull=True,
    )
    roles = list(assignments.order_by("role__code").values_list("role__code", flat=True))
    permissions = list(
        Permission.objects.filter(roles__assignments__in=assignments)
        .order_by("code")
        .values_list("code", flat=True)
        .distinct()
    )
    return roles, permissions


def effective_membership_access(membership: Membership) -> tuple[list[str], list[str]]:
    if (
        membership.status != MembershipStatus.ACTIVE
        or membership.school.status != SchoolStatus.ACTIVE
        or membership.user.status != UserStatus.ACTIVE
    ):
        return [], []
    assignments = _active_assignments(membership.user).filter(
        role__scope=RoleScope.SCHOOL,
        school=membership.school,
    )
    roles = list(assignments.order_by("role__code").values_list("role__code", flat=True))
    permissions = list(
        Permission.objects.filter(roles__assignments__in=assignments)
        .order_by("code")
        .values_list("code", flat=True)
        .distinct()
    )
    return roles, permissions


def _authorise_role_change(
    actor: User,
    role: Role,
    school_id: UUID | None,
) -> None:
    if role.scope == RoleScope.PLATFORM or role.code == RoleCode.SCHOOL_OWNER:
        activate_platform_access(actor, "platform.roles.assign")
        return
    if school_id is None:
        raise ConflictError(message="School-scoped roles require school_id.")
    activate_school_access(
        actor,
        school_id,
        ("platform.roles.assign", "school.roles.assign"),
    )


@transaction.atomic
def create_role_assignment(
    *,
    actor: User,
    user_id: UUID,
    role_code: str,
    school_id: UUID | None,
    reason: str,
    request_id: str,
    ip_address: str | None,
    allow_invited: bool = False,
) -> RoleAssignment:
    try:
        role = Role.objects.get(code=role_code)
    except Role.DoesNotExist as exc:
        raise NotFoundError(message="Role was not found.") from exc
    _authorise_role_change(actor, role, school_id)
    try:
        allowed_user_statuses = (
            (UserStatus.ACTIVE, UserStatus.INVITED) if allow_invited else (UserStatus.ACTIVE,)
        )
        target = User.objects.get(id=user_id, status__in=allowed_user_statuses)
    except User.DoesNotExist as exc:
        raise NotFoundError(message="Active user was not found.") from exc
    school: School | None = None
    if role.scope == RoleScope.PLATFORM:
        if school_id is not None:
            raise ConflictError(message="Platform roles cannot have school_id.")
    else:
        if school_id is None:
            raise ConflictError(message="School-scoped roles require school_id.")
        try:
            school = School.objects.exclude(status=SchoolStatus.SUSPENDED).get(id=school_id)
        except School.DoesNotExist as exc:
            raise ConflictError(message="The school must be active.") from exc
        allowed_membership_statuses = (
            (MembershipStatus.ACTIVE, MembershipStatus.INVITED)
            if allow_invited
            else (MembershipStatus.ACTIVE,)
        )
        if not Membership.objects.filter(
            school=school,
            user=target,
            status__in=allowed_membership_statuses,
        ).exists():
            raise ConflictError(message="The target membership is not eligible for this role.")
    RoleAssignment.objects.select_for_update().filter(
        user=target,
        role=role,
        school=school,
        revoked_at__isnull=True,
    ).exists()
    if RoleAssignment.objects.filter(
        user=target,
        role=role,
        school=school,
        revoked_at__isnull=True,
    ).exists():
        raise ConflictError(message="This role is already active in the requested scope.")
    try:
        assignment = _create_role_assignment_row(
            target=target,
            role=role,
            school=school,
            actor=actor,
            reason=reason,
            allow_invited=allow_invited,
        )
    except IntegrityError as exc:
        raise ConflictError(message="This role is already active in the requested scope.") from exc
    record_audit_event(
        actor=actor,
        school=school,
        action="role_assignment.created",
        target_type="role_assignment",
        target_id=str(assignment.id),
        metadata={
            "target_user_id": str(target.id),
            "role_code": role.code,
            "reason": reason,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return assignment


def assert_user_can_be_suspended(user: User) -> None:
    if not RoleAssignment.objects.filter(
        user=user,
        role__code=RoleCode.PLATFORM_SUPER_ADMIN,
        revoked_at__isnull=True,
    ).exists():
        return
    _lock_super_admin_revoke()
    active_count = (
        RoleAssignment.objects.select_for_update()
        .filter(
            role__code=RoleCode.PLATFORM_SUPER_ADMIN,
            revoked_at__isnull=True,
            user__status=UserStatus.ACTIVE,
        )
        .count()
    )
    if active_count <= 1:
        raise ConflictError(
            code="final_super_admin",
            message="The final active platform super administrator cannot be suspended.",
        )


def _lock_super_admin_revoke() -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ["flexschools.final_super_admin"],
            )


@transaction.atomic
def revoke_role_assignment(
    *,
    actor: User,
    assignment_id: UUID,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> RoleAssignment:
    try:
        assignment = (
            RoleAssignment.objects.select_for_update(of=("self",))
            .select_related("role", "school", "user")
            .get(id=assignment_id)
        )
    except RoleAssignment.DoesNotExist as exc:
        raise NotFoundError(message="Role assignment was not found.") from exc
    if assignment.revoked_at is not None:
        raise ConflictError(message="The role assignment is already revoked.")
    _authorise_role_change(actor, assignment.role, assignment.school_id)
    if assignment.role.code == RoleCode.PLATFORM_SUPER_ADMIN:
        _lock_super_admin_revoke()
        active_count = (
            RoleAssignment.objects.select_for_update()
            .filter(
                role__code=RoleCode.PLATFORM_SUPER_ADMIN,
                revoked_at__isnull=True,
                user__status=UserStatus.ACTIVE,
            )
            .count()
        )
        if active_count <= 1:
            raise ConflictError(
                code="final_super_admin",
                message="The final active platform super administrator cannot be revoked.",
            )
    revoked_at = timezone.now()
    updated = _revoke_role_assignment_row(
        assignment=assignment,
        actor=actor,
        reason=reason,
        revoked_at=revoked_at,
    )
    if not updated:
        raise ConflictError(message="The role assignment was revoked concurrently.")
    assignment.refresh_from_db()
    record_audit_event(
        actor=actor,
        school=assignment.school,
        action="role_assignment.revoked",
        target_type="role_assignment",
        target_id=str(assignment.id),
        metadata={
            "target_user_id": str(assignment.user_id),
            "role_code": assignment.role.code,
            "reason": reason,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return assignment
