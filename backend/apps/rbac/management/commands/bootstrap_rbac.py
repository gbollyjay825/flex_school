from __future__ import annotations

import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.tenant import set_platform_context
from apps.identity.models import User, UserStatus
from apps.rbac.models import Role, RoleAssignment, RoleCode
from apps.rbac.services import bootstrap_catalog, record_audit_event


class Command(BaseCommand):
    help = "Idempotently bootstrap system roles, permissions, and an optional first admin."

    def add_arguments(self, parser: object) -> None:
        parser.add_argument("--with-admin", action="store_true")  # type: ignore[attr-defined]

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        set_platform_context()
        bootstrap_catalog()
        if not options["with_admin"]:
            self.stdout.write(self.style.SUCCESS("RBAC catalog is current."))
            return
        email = os.getenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
        subject = os.getenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT", "").strip()
        full_name = os.getenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME", "").strip()
        if not email or not subject or not full_name:
            raise CommandError(
                "FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL, "
                "FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT, and "
                "FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME are required."
            )
        subject_owner = User.objects.filter(auth0_subject=subject).first()
        if subject_owner is not None and subject_owner.email != email:
            raise CommandError("The bootstrap Auth0 subject is already linked to another user.")
        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "auth0_subject": subject,
                "full_name": full_name,
                "status": UserStatus.ACTIVE,
            },
        )
        if not created and (user.auth0_subject != subject or user.status != UserStatus.ACTIVE):
            raise CommandError(
                "The bootstrap email already exists with a different identity or status."
            )
        if not created and user.full_name != full_name:
            user.full_name = full_name
            user.save(update_fields=["full_name", "updated_at"])
        role = Role.objects.get(code=RoleCode.PLATFORM_SUPER_ADMIN)
        assignment = RoleAssignment.objects.filter(
            user=user,
            role=role,
            school__isnull=True,
            revoked_at__isnull=True,
        ).first()
        if assignment is None:
            assignment = RoleAssignment.objects.create(
                user=user,
                role=role,
                assigned_by=user,
                assignment_reason="Initial platform bootstrap",
            )
            record_audit_event(
                actor=user,
                school=None,
                action="platform.bootstrap.completed",
                target_type="role_assignment",
                target_id=str(assignment.id),
                metadata={
                    "role_code": RoleCode.PLATFORM_SUPER_ADMIN,
                    "created_user": created,
                },
                request_id="bootstrap-rbac",
                ip_address=None,
            )
        self.stdout.write(self.style.SUCCESS("RBAC catalog and initial admin are current."))
