from __future__ import annotations

from datetime import date

from apps.academics.models import AcademicYear, AnnualEnrolment, SchoolClass, Student, YearGroup
from apps.identity.models import School


def academic_structure(
    school: School,
    *,
    year_name: str = "2025/26",
    class_code: str = "primary-5-a",
) -> tuple[AcademicYear, YearGroup, SchoolClass]:
    year = AcademicYear.objects.create(
        school=school,
        name=year_name,
        starts_on=date(2025, 9, 1),
        ends_on=date(2026, 7, 31),
        status="active",
    )
    group = YearGroup.objects.create(
        school=school,
        name="Primary 5",
        code="primary-5",
        sequence=5,
    )
    school_class = SchoolClass.objects.create(
        school=school,
        academic_year=year,
        year_group=group,
        name="Primary 5 A",
        code=class_code,
    )
    return year, group, school_class


def student_with_enrolment(
    school: School,
    year: AcademicYear,
    school_class: SchoolClass,
    *,
    number: str,
    first_name: str = "Adaeze",
) -> Student:
    student = Student.objects.create(
        school=school,
        student_number=number,
        first_name=first_name,
        last_name="Nwosu",
    )
    AnnualEnrolment.objects.create(
        school=school,
        student=student,
        academic_year=year,
        school_class=school_class,
        enrolled_on=date(2025, 9, 8),
    )
    return student
