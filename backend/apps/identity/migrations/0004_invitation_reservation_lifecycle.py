from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import uuid4

import django.db.models.deletion
from django.db import migrations, models
from django.db.models.functions import Lower
from django.utils import timezone


def link_and_retire_legacy_reservations(
    apps: Any,
    schema_editor: Any,
) -> None:
    del schema_editor
    Invitation = apps.get_model("identity", "Invitation")
    RoleAssignment = apps.get_model("rbac", "RoleAssignment")
    AuditEvent = apps.get_model("rbac", "AuditEvent")

    for invitation in Invitation.objects.filter(
        reservation_assignment_id__isnull=True
    ).iterator():
        assignment = (
            RoleAssignment.objects.filter(
                school_id=invitation.school_id,
                role__code=invitation.requested_role_code,
                user__email__iexact=invitation.email,
                assignment_reason=f"Reserved by invitation {invitation.id}",
            )
            .order_by("-created_at", "-id")
            .first()
        )
        if assignment is not None:
            Invitation.objects.filter(id=invitation.id).update(
                reservation_assignment_id=assignment.id
            )
            invitation.reservation_assignment_id = assignment.id

    pending = list(
        Invitation.objects.filter(status="pending")
        .annotate(normalized_email=Lower("email"))
        .order_by("school_id", "normalized_email", "-created_at", "-id")
    )
    groups: dict[tuple[object, str], list[Any]] = defaultdict(list)
    for invitation in pending:
        groups[(invitation.school_id, invitation.normalized_email)].append(
            invitation
        )

    now = timezone.now()
    for invitations in groups.values():
        live = [item for item in invitations if item.expires_at > now]
        keep_id = live[0].id if live else None
        for invitation in invitations:
            if invitation.id == keep_id:
                continue
            reason = "Invitation reservation retired during lifecycle migration."
            Invitation.objects.filter(id=invitation.id, status="pending").update(
                status="expired",
                updated_at=now,
            )
            assignment_id = invitation.reservation_assignment_id
            if assignment_id is not None:
                RoleAssignment.objects.filter(
                    id=assignment_id,
                    revoked_at__isnull=True,
                ).update(
                    revoked_at=now,
                    revoked_by_id=invitation.invited_by_id,
                    revocation_reason=reason,
                    updated_at=now,
                )
            AuditEvent.objects.create(
                id=uuid4(),
                actor_user_id=None,
                school_id=invitation.school_id,
                action="invitation.expired",
                target_type="invitation",
                target_id=str(invitation.id),
                outcome="success",
                event_metadata={
                    "reason": reason,
                    "reservation_assignment_id": (
                        str(assignment_id) if assignment_id else ""
                    ),
                    "source": "lifecycle_migration",
                },
                request_id="",
                ip_address=None,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0003_invitationdeliveryrequest_last_error_detail"),
        ("rbac", "0002_postgres_security"),
    ]

    operations = [
        migrations.AddField(
            model_name="invitation",
            name="reservation_assignment",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reservation_invitation",
                to="rbac.roleassignment",
            ),
        ),
        migrations.RunPython(
            link_and_retire_legacy_reservations,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.UniqueConstraint(
                Lower("email"),
                models.F("school"),
                condition=models.Q(("status", "pending")),
                name="uq_pending_invite_school_email",
            ),
        ),
    ]
