# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import pytest
from rest_framework.test import APIClient

from apps.academics.tests.conftest import authenticate
from apps.identity.models import School, User

pytestmark = pytest.mark.django_db


def _create(
    client: APIClient,
    url: str,
    payload: dict[str, object],
) -> dict[str, object]:
    response = client.post(url, payload, format="json")
    assert response.status_code == 201, response.content
    return cast(dict[str, object], response.json())


def test_complete_academic_graph_crud_and_teacher_assignment(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("domain-api")
    admin = user_factory("admin@domain.invalid")
    teacher = user_factory("teacher@domain.invalid")
    grant_school_role(admin, school, "school_admin")
    grant_school_role(teacher, school, "teacher")
    authenticate(api_client, admin, school.id)
    base = f"/api/v1/schools/{school.id}"
    year = _create(
        api_client,
        f"{base}/academic-years",
        {
            "name": "2025/26",
            "starts_on": "2025-09-01",
            "ends_on": "2026-07-31",
            "status": "active",
        },
    )
    term = _create(
        api_client,
        f"{base}/terms",
        {
            "academic_year_id": year["id"],
            "name": "First Term",
            "code": "first-term",
            "sequence": 1,
            "starts_on": "2025-09-01",
            "ends_on": "2025-12-19",
        },
    )
    group = _create(
        api_client,
        f"{base}/year-groups",
        {"name": "Primary 5", "code": "primary-5", "sequence": 5},
    )
    school_class = _create(
        api_client,
        f"{base}/classes",
        {
            "academic_year_id": year["id"],
            "year_group_id": group["id"],
            "name": "Primary 5 A",
            "code": "primary-5-a",
            "capacity": 35,
        },
    )
    student = _create(
        api_client,
        f"{base}/students",
        {
            "student_number": "STU-GRAPH",
            "first_name": "Ada",
            "last_name": "Okafor",
            "gender": "female",
        },
    )
    guardian = _create(
        api_client,
        f"{base}/guardians",
        {
            "full_name": "Parent Okafor",
            "email": " Parent@Example.COM ",
            "phone": "0801 234 5678",
        },
    )
    assert guardian["normalized_email"] == "parent@example.com"
    assert guardian["normalized_phone"] == "+2348012345678"
    relationship = _create(
        api_client,
        f"{base}/student-guardian-relationships",
        {
            "student_id": student["id"],
            "guardian_id": guardian["id"],
            "relationship_type": "mother",
            "is_primary_contact": True,
            "is_billing_contact": True,
        },
    )
    enrolment = _create(
        api_client,
        f"{base}/enrolments",
        {
            "student_id": student["id"],
            "academic_year_id": year["id"],
            "school_class_id": school_class["id"],
            "status": "enrolled",
            "enrolled_on": "2025-09-08",
        },
    )
    assignment = _create(
        api_client,
        f"{base}/class-teacher-assignments",
        {
            "school_class_id": school_class["id"],
            "teacher_id": str(teacher.id),
        },
    )
    assert assignment["teacher_id"] == str(teacher.id)
    assert assignment["teacher_name"] == teacher.full_name
    assert assignment["school_class_name"] == school_class["name"]
    assert relationship["student_name"] == student["full_name"]
    assert relationship["guardian_name"] == guardian["full_name"]
    assert term["academic_year_id"] == year["id"]
    assert enrolment["school_class_id"] == school_class["id"]
    assert enrolment["student_name"] == student["full_name"]
    assert enrolment["academic_year_name"] == year["name"]
    assert enrolment["school_class_name"] == school_class["name"]

    filtered_classes = api_client.get(f"{base}/classes?academic_year_id={year['id']}")
    assert filtered_classes.status_code == 200
    assert [item["id"] for item in filtered_classes.json()["items"]] == [school_class["id"]]
    filtered_students = api_client.get(f"{base}/students?class_id={school_class['id']}")
    assert filtered_students.status_code == 200
    assert [item["id"] for item in filtered_students.json()["items"]] == [student["id"]]

    authenticate(api_client, teacher, school.id)
    teacher_students = api_client.get(f"{base}/students")
    assert teacher_students.status_code == 200
    assert [item["id"] for item in teacher_students.json()["items"]] == [student["id"]]

    authenticate(api_client, admin, school.id)
    archived = api_client.post(
        f"{base}/student-guardian-relationships/{relationship['id']}/archive",
        {"reason": "Relationship entered in error"},
        format="json",
    )
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None


def test_invalid_uuid_filter_has_stable_validation_envelope(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("filter-validation")
    admin = user_factory("admin@filter.invalid")
    grant_school_role(admin, school, "school_admin")
    authenticate(api_client, admin, school.id)
    response = api_client.get(f"/api/v1/schools/{school.id}/classes?academic_year_id=not-a-uuid")
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["request_id"]
