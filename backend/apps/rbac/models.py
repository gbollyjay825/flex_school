from __future__ import annotations

from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel, UUIDModel
from apps.identity.models import School


def effective_role_assignment_q(prefix: str = "") -> Q:
    return Q(**{f"{prefix}reservation_invitation__isnull": True}) | Q(
        **{f"{prefix}reservation_invitation__status": "accepted"}
    )


class RoleScope(models.TextChoices):
    PLATFORM = "platform", "Platform"
    SCHOOL = "school", "School"


class RoleCode(models.TextChoices):
    PLATFORM_SUPER_ADMIN = "platform_super_admin", "Platform Super Admin"
    SUPPORT_ADMIN = "support_admin", "Support Admin"
    SCHOOL_OWNER = "school_owner", "School Owner"
    SCHOOL_ADMIN = "school_admin", "School Admin"
    BURSAR = "bursar", "Bursar"
    ACCOUNTANT = "accountant", "Accountant"
    TEACHER = "teacher", "Teacher"
    PARENT = "parent", "Parent"


class Permission(TimeStampedUUIDModel):
    code = models.CharField(max_length=120, unique=True)
    description = models.TextField()

    class Meta:
        db_table = "rbac_permissions"
        ordering = ("code",)


class Role(TimeStampedUUIDModel):
    code = models.CharField(max_length=64, choices=RoleCode.choices, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField()
    scope = models.CharField(max_length=20, choices=RoleScope.choices)
    is_system = models.BooleanField(default=True)
    permissions: models.ManyToManyField[Permission, RolePermission] = models.ManyToManyField(
        Permission,
        through="RolePermission",
        related_name="roles",
    )

    class Meta:
        db_table = "rbac_roles"
        ordering = ("scope", "code")


class RolePermission(models.Model):
    role = models.ForeignKey(Role, on_delete=models.PROTECT)
    permission = models.ForeignKey(Permission, on_delete=models.PROTECT)

    class Meta:
        db_table = "rbac_role_permissions"
        constraints = [
            models.UniqueConstraint(
                fields=["role", "permission"],
                name="uq_role_permission",
            )
        ]

    def __str__(self) -> str:
        return f"{self.role.code}:{self.permission.code}"


class RoleAssignment(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="assignments")
    school = models.ForeignKey(
        School,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="role_assignments_made",
    )
    assignment_reason = models.TextField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="role_assignments_revoked",
    )
    revocation_reason = models.TextField(blank=True)

    class Meta:
        db_table = "rbac_role_assignments"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "role"],
                condition=Q(school__isnull=True, revoked_at__isnull=True),
                name="uq_active_platform_role_assignment",
            ),
            models.UniqueConstraint(
                fields=["user", "role", "school"],
                condition=Q(school__isnull=False, revoked_at__isnull=True),
                name="uq_active_school_role_assignment",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="idx_assignment_user_active"),
            models.Index(fields=["school", "revoked_at"], name="idx_assignment_school_active"),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Role assignments are append-only; use the revocation service")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Role assignments cannot be deleted")


class AuditEvent(UUIDModel):
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    school = models.ForeignKey(
        School,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    action = models.CharField(max_length=120)
    target_type = models.CharField(max_length=80)
    target_id = models.CharField(max_length=100)
    outcome = models.CharField(max_length=20, default="success")
    event_metadata = models.JSONField(default=dict)
    request_id = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "rbac_audit_events"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["school", "created_at"], name="idx_audit_school_created"),
            models.Index(fields=["actor_user", "created_at"], name="idx_audit_actor_created"),
            models.Index(fields=["target_type", "target_id"], name="idx_audit_target"),
            models.Index(fields=["action", "created_at"], name="idx_audit_action_created"),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("Audit events are append-only")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("Audit events cannot be deleted")
