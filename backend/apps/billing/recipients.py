from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from apps.academics.models import (
    AnnualEnrolment,
    EnrolmentStatus,
    Student,
    StudentGuardianRelationship,
    StudentStatus,
)
from apps.billing.models import FeeSchedule, FeeScheduleScope
from apps.core.errors import UnprocessableEntityError


@dataclass(frozen=True)
class ResolvedRecipient:
    student_id: UUID
    student_number: str
    student_name: str
    guardian_id: UUID | None = None
    guardian_name: str = ""
    guardian_email: str = ""
    guardian_phone: str = ""

    def snapshot(self) -> dict[str, str | None]:
        return {
            "student_id": str(self.student_id),
            "student_number": self.student_number,
            "student_name": self.student_name,
            "guardian_id": str(self.guardian_id) if self.guardian_id else None,
            "guardian_name": self.guardian_name,
            "guardian_email": self.guardian_email,
            "guardian_phone": self.guardian_phone,
        }


def _validate_schedule_audience(
    *,
    school_id: UUID,
    schedule: FeeSchedule,
    student_ids: list[UUID],
) -> None:
    if schedule.scope == FeeScheduleScope.STUDENT:
        if schedule.target_id is None or student_ids != [schedule.target_id]:
            raise UnprocessableEntityError(
                code="recipient_outside_fee_schedule_scope",
                message="The selected students do not match this fee schedule.",
                details={"student_ids": "A student schedule can invoice only its target student."},
            )
    if schedule.scope != FeeScheduleScope.CLASS:
        return
    enrolled_ids = set(
        AnnualEnrolment.objects.filter(
            school_id=school_id,
            student_id__in=student_ids,
            school_class_id=schedule.target_id,
            status=EnrolmentStatus.ENROLLED,
            archived_at__isnull=True,
        ).values_list("student_id", flat=True)
    )
    outside_scope = [
        str(student_id) for student_id in student_ids if student_id not in enrolled_ids
    ]
    if outside_scope:
        raise UnprocessableEntityError(
            code="recipient_outside_fee_schedule_scope",
            message="One or more selected students do not match this fee schedule.",
            details={"student_ids": outside_scope},
        )


def resolve_invoice_recipients(
    *,
    school_id: UUID,
    schedule: FeeSchedule,
    student_ids: list[UUID],
) -> list[ResolvedRecipient]:
    """Resolve authoritative tenant-owned recipient facts for an invoice preview."""
    if not student_ids:
        raise UnprocessableEntityError(details={"student_ids": "At least one student is required."})
    if len(set(student_ids)) != len(student_ids):
        raise UnprocessableEntityError(
            details={"student_ids": "A student can appear only once in a batch."}
        )
    students = {
        student.id: student
        for student in Student.objects.filter(
            school_id=school_id,
            id__in=student_ids,
            status=StudentStatus.ACTIVE,
            archived_at__isnull=True,
        )
    }
    unresolved = [str(student_id) for student_id in student_ids if student_id not in students]
    if unresolved:
        raise UnprocessableEntityError(
            code="invoice_recipients_not_found",
            message="One or more selected students are not active in this school.",
            details={"student_ids": unresolved},
        )
    _validate_schedule_audience(
        school_id=school_id,
        schedule=schedule,
        student_ids=student_ids,
    )
    relationships = (
        StudentGuardianRelationship.objects.filter(
            school_id=school_id,
            student_id__in=student_ids,
            archived_at__isnull=True,
            guardian__archived_at__isnull=True,
        )
        .select_related("guardian")
        .order_by(
            "student_id",
            "-is_billing_contact",
            "-is_primary_contact",
            "created_at",
            "id",
        )
    )
    preferred_guardian: dict[UUID, StudentGuardianRelationship] = {}
    for relationship in relationships:
        preferred_guardian.setdefault(relationship.student_id, relationship)

    resolved: list[ResolvedRecipient] = []
    for student_id in student_ids:
        student = students[student_id]
        guardian_relationship = preferred_guardian.get(student_id)
        guardian = guardian_relationship.guardian if guardian_relationship else None
        resolved.append(
            ResolvedRecipient(
                student_id=student.id,
                student_number=student.student_number,
                student_name=student.full_name,
                guardian_id=guardian.id if guardian else None,
                guardian_name=guardian.full_name if guardian else "",
                guardian_email=guardian.normalized_email if guardian else "",
                guardian_phone=guardian.normalized_phone if guardian else "",
            )
        )
    return resolved
