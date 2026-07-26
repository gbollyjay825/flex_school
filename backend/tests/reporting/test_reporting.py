from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from django.core.files.storage import default_storage
from django.test import override_settings
from rest_framework.test import APIClient

from apps.academics.models import AcademicYear, SchoolClass, Student, YearGroup
from apps.jobs.models import OutboxEvent, OutboxStatus
from apps.jobs.services import process_outbox_event
from apps.rbac.models import RoleCode
from apps.reporting.models import ReportExport, ReportStatus, ReportType
from apps.reporting.services import (
    _delete_report_object_versions,
    expire_report_exports,
    generate_report_export,
)
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)

pytestmark = pytest.mark.django_db


def _school_admin_context(api_client: APIClient) -> tuple[object, object, Student]:
    user = create_user(
        email=f"school-admin-{uuid4()}@example.invalid",
        subject=f"auth0|school-admin-{uuid4()}",
        full_name="School Administrator",
    )
    school = create_school(slug=f"reporting-{uuid4()}")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.SCHOOL_ADMIN, school=school)
    authenticate(api_client, user)
    academic_year = AcademicYear.objects.create(
        school=school,
        name="2026/27",
        starts_on=date(2026, 9, 1),
        ends_on=date(2027, 7, 31),
        status="active",
    )
    year_group = YearGroup.objects.create(
        school=school,
        name="Primary 5",
        code="primary-5",
        sequence=5,
    )
    SchoolClass.objects.create(
        school=school,
        academic_year=academic_year,
        year_group=year_group,
        name="Primary 5 A",
        code="primary-5-a",
    )
    student = Student.objects.create(
        school=school,
        student_number="REPORT-1001",
        first_name='=HYPERLINK("https://attacker.invalid")',
        last_name="Nwosu",
    )
    return user, school, student


def test_school_dashboard_is_server_calculated_and_tenant_scoped(
    api_client: APIClient,
) -> None:
    _user, school, _student = _school_admin_context(api_client)
    other_school = create_school(slug=f"other-reporting-{uuid4()}")

    dashboard = api_client.get(f"/api/v1/schools/{school.id}/dashboard")
    forbidden = api_client.get(f"/api/v1/schools/{other_school.id}/dashboard")

    assert dashboard.status_code == 200
    assert dashboard.json()["school_id"] == str(school.id)
    assert dashboard.json()["student_count"] == 1
    assert dashboard.json()["class_count"] == 1
    assert dashboard.json()["amount_billed_kobo"] == 0
    assert dashboard.json()["amount_collected_kobo"] == 0
    assert dashboard.json()["currency"] == "NGN"
    assert forbidden.status_code == 403


def test_export_is_outbox_backed_formula_safe_and_downloadable(
    api_client: APIClient,
    tmp_path: Path,
) -> None:
    _user, school, student = _school_admin_context(api_client)
    create_response = api_client.post(
        f"/api/v1/schools/{school.id}/reports/exports",
        {"report_type": "students", "format": "csv"},
        format="json",
    )
    assert create_response.status_code == 202
    export = ReportExport.objects.get(id=create_response.json()["id"])
    assert export.status == ReportStatus.QUEUED
    event = OutboxEvent.objects.get(
        id=export.outbox_event_id,
        topic="reporting.generate_export",
        school_id=school.id,
    )

    with override_settings(MEDIA_ROOT=str(tmp_path)):
        result = process_outbox_event(event.id)
        export.refresh_from_db()
        event.refresh_from_db()
        assert export.status == ReportStatus.COMPLETED
        assert event.status == OutboxStatus.DISPATCHED
        assert result.state == OutboxStatus.DISPATCHED
        assert result.result_metadata == {
            "checksum_sha256": export.checksum_sha256,
            "row_count": 1,
            "size_bytes": export.size_bytes,
        }

        with default_storage.open(export.object_key, "rb") as stored:
            rows = list(csv.reader(io.StringIO(stored.read().decode("utf-8-sig"))))
        assert rows[0][0] == "student_id"
        first_name_index = rows[0].index("first_name")
        assert rows[1][0] == str(student.id)
        assert rows[1][first_name_index].startswith("'=")

        download = api_client.get(
            f"/api/v1/schools/{school.id}/reports/exports/{export.id}/download"
        )
        body = b"".join(download.streaming_content)
        assert download.status_code == 200
        assert download["Cache-Control"] == "private, no-store"
        assert download["X-Content-SHA256"] == export.checksum_sha256
        assert body.startswith(b"\xef\xbb\xbf")


def test_completed_export_and_request_facts_are_immutable(
    api_client: APIClient,
    tmp_path: Path,
) -> None:
    _user, school, _student = _school_admin_context(api_client)
    response = api_client.post(
        f"/api/v1/schools/{school.id}/reports/exports",
        {"report_type": "students", "format": "csv"},
        format="json",
    )
    export = ReportExport.objects.get(id=response.json()["id"])
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        generate_report_export(export_id=export.id, school_id=school.id)
    export.refresh_from_db()
    export.filters = {"date_from": "2000-01-01"}
    with pytest.raises(RuntimeError, match="request facts are immutable"):
        export.save()
    with pytest.raises(RuntimeError, match="cannot be deleted"):
        export.delete()


def test_report_exports_are_filtered_and_reauthorised_by_report_type(
    api_client: APIClient,
) -> None:
    _admin, school, _student = _school_admin_context(api_client)
    exports: dict[str, ReportExport] = {}
    for report_type in ReportType.values:
        response = api_client.post(
            f"/api/v1/schools/{school.id}/reports/exports",
            {"report_type": report_type, "format": "csv"},
            format="json",
        )
        assert response.status_code == 202, response.content
        exports[report_type] = ReportExport.objects.get(id=response.json()["id"])

    bursar = create_user(
        email=f"bursar-{uuid4()}@example.invalid",
        subject=f"auth0|bursar-{uuid4()}",
    )
    create_membership(user=bursar, school=school)
    assign_role(user=bursar, role_code=RoleCode.BURSAR, school=school)
    authenticate(api_client, bursar)

    listing = api_client.get(f"/api/v1/schools/{school.id}/reports/exports")
    assert listing.status_code == 200
    assert {item["report_type"] for item in listing.json()["items"]} == {ReportType.INVOICES}
    denied_detail = api_client.get(
        f"/api/v1/schools/{school.id}/reports/exports/{exports[ReportType.STUDENTS].id}"
    )
    denied_download = api_client.get(
        f"/api/v1/schools/{school.id}/reports/exports/{exports[ReportType.AUDIT].id}/download"
    )
    denied_create = api_client.post(
        f"/api/v1/schools/{school.id}/reports/exports",
        {"report_type": ReportType.STUDENTS, "format": "csv"},
        format="json",
    )
    assert denied_detail.status_code == 403
    assert denied_download.status_code == 403
    assert denied_create.status_code == 403

    accountant = create_user(
        email=f"accountant-{uuid4()}@example.invalid",
        subject=f"auth0|accountant-{uuid4()}",
    )
    create_membership(user=accountant, school=school)
    assign_role(user=accountant, role_code=RoleCode.ACCOUNTANT, school=school)
    authenticate(api_client, accountant)
    accountant_listing = api_client.get(f"/api/v1/schools/{school.id}/reports/exports")
    assert accountant_listing.status_code == 200
    assert {item["report_type"] for item in accountant_listing.json()["items"]} == {
        ReportType.INVOICES,
        ReportType.AUDIT,
    }
    assert (
        api_client.get(
            f"/api/v1/schools/{school.id}/reports/exports/{exports[ReportType.STUDENTS].id}"
        ).status_code
        == 403
    )

    support = create_user(
        email=f"support-{uuid4()}@example.invalid",
        subject=f"auth0|support-{uuid4()}",
    )
    assign_role(user=support, role_code=RoleCode.SUPPORT_ADMIN)
    authenticate(api_client, support)
    support_listing = api_client.get(f"/api/v1/schools/{school.id}/reports/exports")
    assert support_listing.status_code == 200
    assert {item["report_type"] for item in support_listing.json()["items"]} == {
        ReportType.STUDENTS,
        ReportType.INVOICES,
    }
    assert (
        api_client.get(
            f"/api/v1/schools/{school.id}/reports/exports/{exports[ReportType.AUDIT].id}"
        ).status_code
        == 403
    )


@pytest.mark.parametrize("role_code", [RoleCode.PARENT, RoleCode.TEACHER])
def test_relationship_scoped_roles_cannot_export_tenant_wide_data(
    api_client: APIClient,
    role_code: str,
) -> None:
    _admin, school, _student = _school_admin_context(api_client)
    exports: dict[str, ReportExport] = {}
    for report_type in (ReportType.STUDENTS, ReportType.INVOICES):
        response = api_client.post(
            f"/api/v1/schools/{school.id}/reports/exports",
            {"report_type": report_type, "format": "csv"},
            format="json",
        )
        assert response.status_code == 202
        exports[report_type] = ReportExport.objects.get(id=response.json()["id"])

    relationship_user = create_user(
        email=f"{role_code}-{uuid4()}@example.invalid",
        subject=f"auth0|{role_code}-{uuid4()}",
    )
    create_membership(user=relationship_user, school=school)
    assign_role(user=relationship_user, role_code=role_code, school=school)
    authenticate(api_client, relationship_user)

    listing = api_client.get(f"/api/v1/schools/{school.id}/reports/exports")
    assert listing.status_code == 403
    for report_type, export in exports.items():
        create = api_client.post(
            f"/api/v1/schools/{school.id}/reports/exports",
            {"report_type": report_type, "format": "csv"},
            format="json",
        )
        detail = api_client.get(f"/api/v1/schools/{school.id}/reports/exports/{export.id}")
        download = api_client.get(
            f"/api/v1/schools/{school.id}/reports/exports/{export.id}/download"
        )
        assert create.status_code == 403
        assert detail.status_code == 403
        assert download.status_code == 403


def test_expired_report_objects_are_deleted_but_audit_evidence_is_retained(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _user, school, _student = _school_admin_context(api_client)
    response = api_client.post(
        f"/api/v1/schools/{school.id}/reports/exports",
        {"report_type": ReportType.STUDENTS, "format": "csv"},
        format="json",
    )
    export = ReportExport.objects.get(id=response.json()["id"])
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        generate_report_export(export_id=export.id, school_id=school.id)
        export.refresh_from_db()
        assert default_storage.exists(export.object_key)
        monkeypatch.setattr(
            "apps.reporting.services.timezone",
            SimpleNamespace(now=lambda: export.expires_at + timedelta(seconds=1)),
        )

        with monkeypatch.context() as scoped:
            scoped.setattr(
                "apps.reporting.services._delete_report_object_versions",
                lambda object_key: (_ for _ in ()).throw(
                    RuntimeError(f"cannot purge {object_key}")
                ),
            )
            assert expire_report_exports() == {
                "expired": 0,
                "objects_deleted": 0,
                "deletion_failures": 1,
            }
        export.refresh_from_db()
        assert export.status == ReportStatus.COMPLETED
        assert export.purged_at is None
        assert default_storage.exists(export.object_key)

        result = expire_report_exports()
        export.refresh_from_db()
        assert result == {
            "expired": 1,
            "objects_deleted": 1,
            "deletion_failures": 0,
        }
        assert export.status == ReportStatus.EXPIRED
        assert export.purged_at is not None
        assert export.object_key
        assert export.checksum_sha256
        assert not default_storage.exists(export.object_key)
        assert expire_report_exports() == {
            "expired": 0,
            "objects_deleted": 0,
            "deletion_failures": 0,
        }


def test_versioned_report_cleanup_removes_every_exact_object_version() -> None:
    class FakePaginator:
        def paginate(self, **kwargs: str) -> list[dict[str, Any]]:
            assert kwargs == {
                "Bucket": "private-reports",
                "Prefix": "reports/school/export.csv",
            }
            return [
                {
                    "Versions": [
                        {
                            "Key": "reports/school/export.csv",
                            "VersionId": "version-2",
                        },
                        {
                            "Key": "reports/school/export.csv.backup",
                            "VersionId": "not-this-object",
                        },
                    ],
                    "DeleteMarkers": [
                        {
                            "Key": "reports/school/export.csv",
                            "VersionId": "delete-marker-1",
                        }
                    ],
                }
            ]

    class FakeClient:
        def __init__(self) -> None:
            self.deleted: list[dict[str, Any]] = []

        def get_paginator(self, name: str) -> FakePaginator:
            assert name == "list_object_versions"
            return FakePaginator()

        def delete_objects(self, **kwargs: Any) -> dict[str, list[object]]:
            self.deleted.append(kwargs)
            return {"Errors": []}

    client = FakeClient()
    storage = type(
        "FakeVersionedStorage",
        (),
        {
            "bucket_name": "private-reports",
            "connection": type(
                "Connection",
                (),
                {"meta": type("Meta", (), {"client": client})()},
            )(),
        },
    )()
    assert _delete_report_object_versions(
        "reports/school/export.csv",
        storage=storage,
    )
    assert client.deleted == [
        {
            "Bucket": "private-reports",
            "Delete": {
                "Objects": [
                    {
                        "Key": "reports/school/export.csv",
                        "VersionId": "version-2",
                    },
                    {
                        "Key": "reports/school/export.csv",
                        "VersionId": "delete-marker-1",
                    },
                ],
                "Quiet": True,
            },
        }
    ]
