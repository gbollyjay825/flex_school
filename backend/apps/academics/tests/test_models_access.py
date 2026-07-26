# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable

import pytest
from django.db import IntegrityError
from rest_framework.test import APIClient

from apps.academics.models import (
    ClassTeacherAssignment,
    Guardian,
    Student,
    StudentGuardianRelationship,
)
from apps.academics.tests.conftest import authenticate
from apps.academics.tests.factories import academic_structure, student_with_enrolment
from apps.identity.models import School, User

pytestmark = pytest.mark.django_db


def test_student_number_is_unique_per_school_and_delete_is_forbidden(
    school_factory: Callable[[str], School],
) -> None:
    school_a = school_factory("alpha")
    school_b = school_factory("beta")
    first = Student.objects.create(
        school=school_a,
        student_number="STU-1",
        first_name="Ada",
        last_name="Okafor",
    )
    Student.objects.create(
        school=school_b,
        student_number="STU-1",
        first_name="Bola",
        last_name="Adeleke",
    )
    with pytest.raises(IntegrityError):
        Student.objects.create(
            school=school_a,
            student_number="STU-1",
            first_name="Duplicate",
            last_name="Student",
        )
    with pytest.raises(RuntimeError, match="archived"):
        first.delete()


def test_parent_sees_only_exactly_linked_children(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("parent-scope")
    owner = user_factory("owner@parent.invalid")
    parent = user_factory("parent@parent.invalid")
    grant_school_role(owner, school, "school_admin")
    grant_school_role(parent, school, "parent")
    year, _, school_class = academic_structure(school)
    linked = student_with_enrolment(
        school,
        year,
        school_class,
        number="STU-LINKED",
    )
    unrelated = student_with_enrolment(
        school,
        year,
        school_class,
        number="STU-OTHER",
        first_name="Other",
    )
    guardian = Guardian.objects.create(
        school=school,
        user=parent,
        full_name="Linked Parent",
        email=parent.email,
        normalized_email=parent.email,
    )
    StudentGuardianRelationship.objects.create(
        school=school,
        student=linked,
        guardian=guardian,
        relationship_type="mother",
    )
    other_guardian = Guardian.objects.create(
        school=school,
        full_name="Other Guardian",
        email="other-guardian@parent.invalid",
        normalized_email="other-guardian@parent.invalid",
    )
    StudentGuardianRelationship.objects.create(
        school=school,
        student=linked,
        guardian=other_guardian,
        relationship_type="father",
    )
    authenticate(api_client, parent, school.id)

    response = api_client.get(f"/api/v1/schools/{school.id}/students")
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [str(linked.id)]
    guardians = api_client.get(f"/api/v1/schools/{school.id}/guardians")
    assert guardians.status_code == 200
    assert [item["id"] for item in guardians.json()["items"]] == [str(guardian.id)]
    relationships = api_client.get(f"/api/v1/schools/{school.id}/student-guardian-relationships")
    assert relationships.status_code == 200
    assert [item["guardian_id"] for item in relationships.json()["items"]] == [str(guardian.id)]
    assert api_client.get(f"/api/v1/schools/{school.id}/students/{unrelated.id}").status_code == 404
    mutation = api_client.patch(
        f"/api/v1/schools/{school.id}/students/{linked.id}",
        {"first_name": "Changed"},
        format="json",
    )
    assert mutation.status_code == 403


def test_teacher_sees_only_students_in_assigned_classes(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("teacher-scope")
    teacher = user_factory("teacher@scope.invalid")
    grant_school_role(teacher, school, "teacher")
    year, group, assigned_class = academic_structure(school)
    from apps.academics.models import SchoolClass

    other_class = SchoolClass.objects.create(
        school=school,
        academic_year=year,
        year_group=group,
        name="Primary 5 B",
        code="primary-5-b",
    )
    assigned_student = student_with_enrolment(
        school,
        year,
        assigned_class,
        number="STU-ASSIGNED",
    )
    student_with_enrolment(
        school,
        year,
        other_class,
        number="STU-UNASSIGNED",
    )
    ClassTeacherAssignment.objects.create(
        school=school,
        school_class=assigned_class,
        teacher=teacher,
    )
    authenticate(api_client, teacher, school.id)

    students = api_client.get(f"/api/v1/schools/{school.id}/students")
    assert students.status_code == 200
    assert [item["id"] for item in students.json()["items"]] == [str(assigned_student.id)]


def test_cross_tenant_foreign_key_is_rejected_by_api(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school_a = school_factory("scope-a")
    school_b = school_factory("scope-b")
    admin = user_factory("admin@scope.invalid")
    grant_school_role(admin, school_a, "school_admin")
    year_b, group_b, _ = academic_structure(school_b)
    authenticate(api_client, admin, school_a.id)

    response = api_client.post(
        f"/api/v1/schools/{school_a.id}/classes",
        {
            "academic_year_id": str(year_b.id),
            "year_group_id": str(group_b.id),
            "name": "Injected class",
            "code": "injected",
        },
        format="json",
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_header_tenant_must_match_path(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school_a = school_factory("header-a")
    school_b = school_factory("header-b")
    admin = user_factory("admin@header.invalid")
    grant_school_role(admin, school_a, "school_admin")
    authenticate(api_client, admin, school_b.id)
    response = api_client.get(f"/api/v1/schools/{school_a.id}/students")
    assert response.status_code == 422
    assert response.json()["error"]["details"]["school_id"]
