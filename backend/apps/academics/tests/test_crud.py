# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable

import pytest
from rest_framework.test import APIClient

from apps.academics.models import AcademicYear, Student
from apps.academics.tests.conftest import authenticate
from apps.identity.models import School, User
from apps.rbac.models import AuditEvent

pytestmark = pytest.mark.django_db


def test_academic_crud_pagination_search_archive_and_audit(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("crud")
    admin = user_factory("admin@crud.invalid")
    grant_school_role(admin, school, "school_admin")
    authenticate(api_client, admin, school.id)
    created = api_client.post(
        f"/api/v1/schools/{school.id}/academic-years",
        {
            "name": "2025/26",
            "starts_on": "2025-09-01",
            "ends_on": "2026-07-31",
            "status": "active",
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    year_id = created.json()["id"]
    listing = api_client.get(f"/api/v1/schools/{school.id}/academic-years?q=2025&page_size=1")
    assert listing.status_code == 200
    assert set(listing.json()) == {"items", "next_cursor", "has_more"}
    updated = api_client.patch(
        f"/api/v1/schools/{school.id}/academic-years/{year_id}",
        {"name": "2025 / 26"},
        format="json",
    )
    assert updated.status_code == 200
    archived = api_client.post(
        f"/api/v1/schools/{school.id}/academic-years/{year_id}/archive",
        {"reason": "Academic year configured in error"},
        format="json",
    )
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None
    assert api_client.get(f"/api/v1/schools/{school.id}/academic-years").json()["items"] == []
    assert AcademicYear.objects.filter(id=year_id).exists()
    assert list(AuditEvent.objects.filter(school=school).values_list("action", flat=True)) == [
        "academics.academicyear.archived",
        "academics.academicyear.updated",
        "academics.academicyear.created",
    ]


def test_student_duplicate_conflict_and_archived_update_rejected(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("student-crud")
    admin = user_factory("admin@student.invalid")
    grant_school_role(admin, school, "school_admin")
    authenticate(api_client, admin, school.id)
    payload = {
        "student_number": "STU-42",
        "first_name": "Ada",
        "last_name": "Okafor",
    }
    created = api_client.post(
        f"/api/v1/schools/{school.id}/students",
        payload,
        format="json",
    )
    assert created.status_code == 201
    duplicate = api_client.post(
        f"/api/v1/schools/{school.id}/students",
        payload,
        format="json",
    )
    assert duplicate.status_code in {409, 422}
    student_id = created.json()["id"]
    assert (
        api_client.post(
            f"/api/v1/schools/{school.id}/students/{student_id}/archive",
            {"reason": "Student transferred to another school"},
            format="json",
        ).status_code
        == 200
    )
    rejected = api_client.patch(
        f"/api/v1/schools/{school.id}/students/{student_id}",
        {"first_name": "Changed"},
        format="json",
    )
    assert rejected.status_code == 409
    assert Student.objects.get(id=student_id).first_name == "Ada"


def test_cross_tenant_school_is_denied_before_data_access(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    allowed_school = school_factory("allowed")
    denied_school = school_factory("denied")
    admin = user_factory("admin@allowed.invalid")
    grant_school_role(admin, allowed_school, "school_admin")
    authenticate(api_client, admin, denied_school.id)
    response = api_client.get(f"/api/v1/schools/{denied_school.id}/students")
    assert response.status_code == 403
