from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from apps.academics.models import AcademicDataRevision, ArchiveableTenantModel
from apps.core.errors import ConflictError
from apps.identity.models import School, User
from apps.rbac.services import record_audit_event


def get_or_create_revision(school_id: UUID) -> AcademicDataRevision:
    try:
        revision, _ = AcademicDataRevision.objects.get_or_create(
            school_id=school_id,
            defaults={"version": 0},
        )
    except IntegrityError:
        revision = AcademicDataRevision.objects.get(school_id=school_id)
    return revision


def locked_revision(school_id: UUID) -> AcademicDataRevision:
    get_or_create_revision(school_id)
    return AcademicDataRevision.objects.select_for_update().get(school_id=school_id)


def bump_revision(school_id: UUID) -> int:
    revision = get_or_create_revision(school_id)
    AcademicDataRevision.objects.filter(id=revision.id).update(version=F("version") + 1)
    revision.refresh_from_db(fields=["version"])
    return revision.version


@transaction.atomic
def archive_record(
    *,
    instance: ArchiveableTenantModel,
    actor: User,
    reason: str,
    request_id: str,
    ip_address: str | None,
) -> ArchiveableTenantModel:
    locked = (
        type(instance)
        ._default_manager.select_for_update()
        .get(
            id=instance.id,
            school_id=instance.school_id,
        )
    )
    if locked.archived_at is not None:
        raise ConflictError(
            code="already_archived",
            message="This record is already archived.",
        )
    locked.archived_at = timezone.now()
    locked.archived_by = actor
    locked.archived_reason = reason
    locked.save(
        update_fields=[
            "archived_at",
            "archived_by",
            "archived_reason",
            "updated_at",
        ]
    )
    bump_revision(locked.school_id)
    school = School.objects.get(id=locked.school_id)
    record_audit_event(
        actor=actor,
        school=school,
        action=f"academics.{locked._meta.model_name}.archived",
        target_type=str(locked._meta.model_name or locked.__class__.__name__.lower()),
        target_id=str(locked.id),
        metadata={"reason": reason},
        request_id=request_id,
        ip_address=ip_address,
    )
    return locked


def audit_mutation(
    *,
    instance: Any,
    actor: User,
    action: str,
    request_id: str,
    ip_address: str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    school = School.objects.get(id=instance.school_id)
    record_audit_event(
        actor=actor,
        school=school,
        action=action,
        target_type=instance._meta.model_name,
        target_id=str(instance.id),
        metadata=metadata or {},
        request_id=request_id,
        ip_address=ip_address,
    )
