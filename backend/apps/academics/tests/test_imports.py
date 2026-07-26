# ruff: noqa: S101

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics import imports
from apps.academics.models import (
    AnnualEnrolment,
    Guardian,
    ImportStatus,
    Student,
    StudentGuardianRelationship,
    StudentImportJob,
)
from apps.academics.tests.conftest import authenticate
from apps.academics.tests.factories import academic_structure
from apps.identity.models import School, User
from apps.jobs.models import OutboxEvent, OutboxStatus
from apps.jobs.services import process_outbox_event

pytestmark = pytest.mark.django_db


def _csv_bytes(*rows: str) -> bytes:
    header = ",".join(imports.CSV_HEADERS)
    return (f"{header}\n" + "\n".join(rows) + "\n").encode()


VALID_ROW = (
    "STU-0001,Adaeze,,Nwosu,2015-04-18,female,2025/26,primary-5-a,"
    "2025-09-08,Chiamaka Nwosu,chiamaka@example.com,+2348012345678,"
    "mother,true,true,true"
)


def _upload(
    client: APIClient,
    school: School,
    content: bytes,
    *,
    filename: str = "students.csv",
) -> Any:
    response = client.post(
        f"/api/v1/schools/{school.id}/student-imports",
        {
            "file": SimpleUploadedFile(
                filename,
                content,
                content_type="text/csv",
            )
        },
        format="multipart",
    )
    if response.status_code != 202:
        return response
    import_id = response.json()["id"]
    event = OutboxEvent.objects.get(
        topic="academics.student_import.preview",
        aggregate_id=import_id,
    )
    processed = process_outbox_event(event.id)
    assert processed.state == OutboxStatus.DISPATCHED
    return client.get(f"/api/v1/schools/{school.id}/student-imports/{import_id}")


def test_import_preview_confirmation_and_replay_are_atomic_and_idempotent(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-happy")
    admin = user_factory("admin@imports.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    existing_guardian = Guardian.objects.create(
        school=school,
        full_name="Existing Guardian",
        email="chiamaka@example.com",
        normalized_email="chiamaka@example.com",
    )
    authenticate(api_client, admin, school.id)

    response = _upload(api_client, school, _csv_bytes(VALID_ROW))
    assert response.status_code == 200, response.content
    preview = response.json()
    assert preview["status"] == "preview_ready"
    assert preview["valid_rows"] == 1
    assert preview["error_rows"] == 0
    assert preview["source_file"] is None
    confirm_url = f"/api/v1/schools/{school.id}/student-imports/{preview['id']}/confirm"
    first = api_client.post(
        confirm_url,
        {"preview_version": preview["preview_version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="confirm-import-1",
    )
    assert first.status_code == 200, first.content
    replay = api_client.post(
        confirm_url,
        {"preview_version": preview["preview_version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="confirm-import-1",
    )
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert Student.objects.filter(school=school).count() == 1
    assert Guardian.objects.filter(school=school).count() == 1
    assert Guardian.objects.get(school=school) == existing_guardian
    assert StudentGuardianRelationship.objects.filter(school=school).count() == 1
    assert AnnualEnrolment.objects.filter(school=school).count() == 1


def test_invalid_import_never_partially_persists_and_exports_row_errors(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-errors")
    admin = user_factory("admin@errors.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    duplicate = VALID_ROW.replace("Adaeze", "Duplicate")
    preview_response = _upload(
        api_client,
        school,
        _csv_bytes(VALID_ROW, duplicate),
    )
    assert preview_response.status_code == 200
    preview = preview_response.json()
    assert preview["valid_rows"] == 1
    assert preview["error_rows"] == 1
    confirm = api_client.post(
        f"/api/v1/schools/{school.id}/student-imports/{preview['id']}/confirm",
        {"preview_version": preview["preview_version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="invalid-import",
    )
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "import_has_errors"
    assert not Student.objects.filter(school=school).exists()
    errors = api_client.get(
        f"/api/v1/schools/{school.id}/student-imports/{preview['id']}/errors.csv"
    )
    assert errors.status_code == 200
    assert b"duplicate_in_file" in errors.content


def test_data_revision_change_makes_preview_stale(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-stale")
    admin = user_factory("admin@stale.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    preview = _upload(api_client, school, _csv_bytes(VALID_ROW)).json()
    created = api_client.post(
        f"/api/v1/schools/{school.id}/students",
        {
            "student_number": "STU-OTHER",
            "first_name": "Other",
            "last_name": "Student",
        },
        format="json",
    )
    assert created.status_code == 201
    confirm = api_client.post(
        f"/api/v1/schools/{school.id}/student-imports/{preview['id']}/confirm",
        {"preview_version": preview["preview_version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="stale-import",
    )
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "stale_import_preview"
    assert not Student.objects.filter(
        school=school,
        student_number="STU-0001",
    ).exists()
    assert StudentImportJob.objects.get(id=preview["id"]).status == ImportStatus.STALE


def test_expired_preview_returns_conflict(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-expired")
    admin = user_factory("admin@expired.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    preview = _upload(api_client, school, _csv_bytes(VALID_ROW)).json()
    StudentImportJob.objects.filter(id=preview["id"]).update(
        stale_after=timezone.now() - timedelta(seconds=1)
    )
    response = api_client.post(
        f"/api/v1/schools/{school.id}/student-imports/{preview['id']}/confirm",
        {"preview_version": preview["preview_version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="expired-import",
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stale_import_preview"


def test_confirmation_rolls_back_every_domain_row_on_failure(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-atomic")
    admin = user_factory("admin@atomic.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    second = VALID_ROW.replace("STU-0001", "STU-0002").replace(
        "chiamaka@example.com",
        "second@example.com",
    )
    preview = _upload(api_client, school, _csv_bytes(VALID_ROW, second)).json()
    original = imports._apply_row
    calls = 0

    def fail_second(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise IntegrityError("forced failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(imports, "_apply_row", fail_second)
    with pytest.raises(IntegrityError):
        imports.confirm_import(
            import_id=UUID(preview["id"]),
            school_id=school.id,
            actor=admin,
            preview_version=UUID(preview["preview_version"]),
            idempotency_key="atomic-import",
            request_id="test-request",
            ip_address=None,
        )
    assert not Student.objects.filter(school=school).exists()
    job = StudentImportJob.objects.get(id=preview["id"])
    assert job.status == ImportStatus.PREVIEW_READY
    assert job.confirmed_at is None


def test_duplicate_active_upload_is_a_conflict(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-duplicate")
    admin = user_factory("admin@duplicate.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    assert _upload(api_client, school, _csv_bytes(VALID_ROW)).status_code == 200
    duplicate = _upload(api_client, school, _csv_bytes(VALID_ROW))
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_import"


def test_upload_is_a_privacy_safe_durable_outbox_job(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-outbox")
    admin = user_factory("admin@outbox.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    response = api_client.post(
        f"/api/v1/schools/{school.id}/student-imports",
        {
            "file": SimpleUploadedFile(
                "students.csv",
                _csv_bytes(VALID_ROW),
                content_type="text/csv",
            )
        },
        format="multipart",
    )
    assert response.status_code == 202
    job = StudentImportJob.objects.get(id=response.json()["id"])
    assert job.status == ImportStatus.QUEUED
    event = OutboxEvent.objects.get(
        topic="academics.student_import.preview",
        aggregate_id=job.id,
    )
    assert event.status == OutboxStatus.PENDING
    assert event.queue == "imports"
    assert event.payload == {
        "import_id": str(job.id),
        "school_id": str(school.id),
    }
    assert "student" not in str(event.payload).lower()
    first = process_outbox_event(event.id)
    second = process_outbox_event(event.id)
    assert first.state == OutboxStatus.DISPATCHED
    assert second.state == OutboxStatus.DISPATCHED
    job.refresh_from_db()
    assert job.status == ImportStatus.PREVIEW_READY
    assert job.rows.count() == 1


def test_confirmation_requires_idempotency_key(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-key")
    admin = user_factory("admin@key.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    preview = _upload(api_client, school, _csv_bytes(VALID_ROW)).json()
    response = api_client.post(
        f"/api/v1/schools/{school.id}/student-imports/{preview['id']}/confirm",
        {"preview_version": preview["preview_version"]},
        format="json",
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "idempotency_key_required"
    assert not Student.objects.filter(school=school).exists()


def test_malformed_csv_fails_safely_without_domain_writes(
    api_client: APIClient,
    school_factory: Callable[[str], School],
    user_factory: Callable[..., User],
    grant_school_role: Callable[[User, School, str], None],
) -> None:
    school = school_factory("import-malformed")
    admin = user_factory("admin@malformed.invalid")
    grant_school_role(admin, school, "school_admin")
    academic_structure(school)
    authenticate(api_client, admin, school.id)
    response = _upload(
        api_client,
        school,
        b"student_number,first_name\nSTU-1,Ada\n",
    )
    assert response.status_code == 200
    assert response.json()["status"] == ImportStatus.FAILED
    assert response.json()["error_code"] == "invalid_csv"
    assert not Student.objects.filter(school=school).exists()
