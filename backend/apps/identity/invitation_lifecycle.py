from __future__ import annotations

from uuid import UUID

from django.db import connection
from django.utils import timezone

from apps.core.errors import ConflictError
from apps.identity.models import Invitation, InvitationStatus, User
from apps.rbac.models import RoleAssignment
from apps.rbac.services import (
    record_audit_event,
    revoke_invitation_reservation_row,
)


def _require_source_transaction() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("Invitation lifecycle changes require transaction.atomic().")


def _locked_reservation(invitation: Invitation) -> RoleAssignment:
    if invitation.reservation_assignment_id is None:
        raise ConflictError(
            code="invitation_reservation_missing",
            message="The invitation no longer has a valid access reservation.",
        )
    try:
        assignment = (
            RoleAssignment.objects.select_for_update(of=("self",))
            .select_related("role", "user")
            .get(id=invitation.reservation_assignment_id)
        )
    except RoleAssignment.DoesNotExist as exc:
        raise ConflictError(
            code="invitation_reservation_missing",
            message="The invitation no longer has a valid access reservation.",
        ) from exc
    if (
        assignment.school_id != invitation.school_id
        or assignment.role.code != invitation.requested_role_code
        or assignment.user.email != invitation.email
    ):
        raise ConflictError(
            code="invitation_reservation_invalid",
            message="The invitation access reservation is inconsistent.",
        )
    return assignment


def active_invitation_reservation(invitation: Invitation) -> RoleAssignment:
    _require_source_transaction()
    assignment = _locked_reservation(invitation)
    if assignment.revoked_at is not None:
        raise ConflictError(
            code="invitation_reservation_revoked",
            message="The invitation access reservation has been revoked.",
        )
    return assignment


def revoke_invitation_reservation(
    *,
    invitation: Invitation,
    actor: User | None,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> RoleAssignment:
    _require_source_transaction()
    assignment = _locked_reservation(invitation)
    if assignment.revoked_at is not None:
        return assignment
    clean_reason = reason.strip()[:1000]
    if len(clean_reason) < 5:
        raise ValueError("Invitation reservation revocation reasons need 5 characters.")

    now = timezone.now()
    authorizer = actor or invitation.invited_by
    updated = revoke_invitation_reservation_row(
        invitation_id=invitation.id,
        actor=actor,
        authorizer=authorizer,
        reason=clean_reason,
        revoked_at=now,
        assignment_id=assignment.id,
    )
    if not updated:
        assignment.refresh_from_db()
        if assignment.revoked_at is not None:
            return assignment
        raise ConflictError(message="The invitation reservation changed concurrently.")
    assignment.refresh_from_db()
    record_audit_event(
        actor=actor,
        school=invitation.school,
        action="role_assignment.reservation_revoked",
        target_type="role_assignment",
        target_id=str(assignment.id),
        metadata={
            "authorized_by_user_id": str(authorizer.id),
            "invitation_id": str(invitation.id),
            "reason": clean_reason,
            "role_code": assignment.role.code,
            "target_user_id": str(assignment.user_id),
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return assignment


def expire_invitation(
    *,
    invitation: Invitation,
    actor: User | None,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> None:
    _require_source_transaction()
    if invitation.status == InvitationStatus.ACCEPTED:
        raise ConflictError(message="An accepted invitation cannot be expired.")
    if invitation.status == InvitationStatus.REVOKED:
        return
    transitioned = invitation.status != InvitationStatus.EXPIRED
    if transitioned:
        invitation.status = InvitationStatus.EXPIRED
        invitation.save(update_fields=["status", "updated_at"])
    revoke_invitation_reservation(
        invitation=invitation,
        actor=actor,
        reason=reason,
        request_id=request_id,
        ip_address=ip_address,
    )
    if transitioned:
        record_audit_event(
            actor=actor,
            school=invitation.school,
            action="invitation.expired",
            target_type="invitation",
            target_id=str(invitation.id),
            metadata={
                "reason": reason[:1000],
                "reservation_assignment_id": str(invitation.reservation_assignment_id),
            },
            request_id=request_id,
            ip_address=ip_address,
        )


def retire_expired_invitations(
    *,
    school_id: UUID,
    email: str,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> int:
    _require_source_transaction()
    invitations = list(
        Invitation.objects.select_for_update()
        .select_related("school", "invited_by")
        .filter(
            school_id=school_id,
            email__iexact=email,
            status=InvitationStatus.PENDING,
            expires_at__lte=timezone.now(),
        )
        .order_by("created_at", "id")
    )
    for invitation in invitations:
        expire_invitation(
            invitation=invitation,
            actor=actor,
            reason="Expired reservation retired before issuing a replacement invitation.",
            request_id=request_id,
            ip_address=ip_address,
        )
    return len(invitations)
