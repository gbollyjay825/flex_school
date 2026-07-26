from __future__ import annotations

from uuid import UUID

from django.db.models import Q, QuerySet

from apps.academics.models import (
    AcademicYear,
    AnnualEnrolment,
    ClassTeacherAssignment,
    Guardian,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
    Term,
    YearGroup,
)
from apps.identity.models import User
from apps.rbac.models import (
    RoleAssignment,
    RoleCode,
    RoleScope,
    effective_role_assignment_q,
)


def _has_platform_read_access(user: User, permission_code: str) -> bool:
    return RoleAssignment.objects.filter(
        effective_role_assignment_q(),
        user=user,
        revoked_at__isnull=True,
        school__isnull=True,
        role__scope=RoleScope.PLATFORM,
        role__permissions__code=permission_code,
    ).exists()


def _school_role_codes(user: User, school_id: UUID) -> set[str]:
    return set(
        RoleAssignment.objects.filter(
            effective_role_assignment_q(),
            user=user,
            school_id=school_id,
            revoked_at__isnull=True,
            role__scope=RoleScope.SCHOOL,
        ).values_list("role__code", flat=True)
    )


def has_unscoped_student_read(user: User, school_id: UUID) -> bool:
    if _has_platform_read_access(user, "school.students.read"):
        return True
    return bool(
        _school_role_codes(user, school_id)
        & {
            RoleCode.SCHOOL_OWNER,
            RoleCode.SCHOOL_ADMIN,
        }
    )


def visible_students(user: User, school_id: UUID) -> QuerySet[Student]:
    queryset = Student.objects.filter(school_id=school_id)
    if has_unscoped_student_read(user, school_id):
        return queryset
    return queryset.filter(
        Q(
            enrolments__school_class__teacher_assignments__teacher=user,
            enrolments__school_class__teacher_assignments__archived_at__isnull=True,
            enrolments__archived_at__isnull=True,
        )
        | Q(
            guardian_relationships__guardian__user=user,
            guardian_relationships__archived_at__isnull=True,
            guardian_relationships__guardian__archived_at__isnull=True,
        )
    ).distinct()


def visible_guardians(user: User, school_id: UUID) -> QuerySet[Guardian]:
    queryset = Guardian.objects.filter(school_id=school_id)
    if has_unscoped_student_read(user, school_id):
        return queryset
    role_codes = _school_role_codes(user, school_id)
    if RoleCode.PARENT in role_codes and RoleCode.TEACHER not in role_codes:
        return queryset.filter(user=user)
    student_ids = visible_students(user, school_id).values("id")
    return queryset.filter(
        student_relationships__student_id__in=student_ids,
        student_relationships__archived_at__isnull=True,
    ).distinct()


def visible_relationships(
    user: User,
    school_id: UUID,
) -> QuerySet[StudentGuardianRelationship]:
    queryset = StudentGuardianRelationship.objects.filter(school_id=school_id)
    if has_unscoped_student_read(user, school_id):
        return queryset
    role_codes = _school_role_codes(user, school_id)
    if RoleCode.PARENT in role_codes and RoleCode.TEACHER not in role_codes:
        return queryset.filter(
            guardian__user=user,
            student_id__in=visible_students(user, school_id).values("id"),
        )
    return queryset.filter(student_id__in=visible_students(user, school_id).values("id"))


def visible_enrolments(user: User, school_id: UUID) -> QuerySet[AnnualEnrolment]:
    queryset = AnnualEnrolment.objects.filter(school_id=school_id)
    if has_unscoped_student_read(user, school_id):
        return queryset
    return queryset.filter(student_id__in=visible_students(user, school_id).values("id"))


def visible_classes(user: User, school_id: UUID) -> QuerySet[SchoolClass]:
    queryset = SchoolClass.objects.filter(school_id=school_id)
    if _has_platform_read_access(user, "school.academics.read"):
        return queryset
    role_codes = _school_role_codes(user, school_id)
    if role_codes & {RoleCode.SCHOOL_OWNER, RoleCode.SCHOOL_ADMIN}:
        return queryset
    filters = Q(pk__in=[])
    if RoleCode.TEACHER in role_codes:
        filters |= Q(
            teacher_assignments__teacher=user,
            teacher_assignments__archived_at__isnull=True,
        )
    if RoleCode.PARENT in role_codes:
        filters |= Q(
            enrolments__student__guardian_relationships__guardian__user=user,
            enrolments__student__guardian_relationships__archived_at__isnull=True,
            enrolments__archived_at__isnull=True,
        )
    return queryset.filter(filters).distinct()


def visible_academic_years(user: User, school_id: UUID) -> QuerySet[AcademicYear]:
    queryset = AcademicYear.objects.filter(school_id=school_id)
    if _has_platform_read_access(user, "school.academics.read"):
        return queryset
    role_codes = _school_role_codes(user, school_id)
    if role_codes & {RoleCode.SCHOOL_OWNER, RoleCode.SCHOOL_ADMIN}:
        return queryset
    return queryset.filter(
        id__in=visible_classes(user, school_id).values("academic_year_id")
    ).distinct()


def visible_terms(user: User, school_id: UUID) -> QuerySet[Term]:
    return Term.objects.filter(
        school_id=school_id,
        academic_year_id__in=visible_academic_years(user, school_id).values("id"),
    )


def visible_year_groups(user: User, school_id: UUID) -> QuerySet[YearGroup]:
    queryset = YearGroup.objects.filter(school_id=school_id)
    if _has_platform_read_access(user, "school.academics.read"):
        return queryset
    role_codes = _school_role_codes(user, school_id)
    if role_codes & {RoleCode.SCHOOL_OWNER, RoleCode.SCHOOL_ADMIN}:
        return queryset
    return queryset.filter(
        id__in=visible_classes(user, school_id).values("year_group_id")
    ).distinct()


def visible_teacher_assignments(
    user: User,
    school_id: UUID,
) -> QuerySet[ClassTeacherAssignment]:
    queryset = ClassTeacherAssignment.objects.filter(school_id=school_id)
    if _has_platform_read_access(user, "school.academics.read"):
        return queryset
    role_codes = _school_role_codes(user, school_id)
    if role_codes & {RoleCode.SCHOOL_OWNER, RoleCode.SCHOOL_ADMIN}:
        return queryset
    return queryset.filter(school_class_id__in=visible_classes(user, school_id).values("id"))
