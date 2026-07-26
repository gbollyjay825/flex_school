# ruff: noqa: S101
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.jobs.providers.base import ProviderRequestError
from apps.payments.models import (
    ReceiptScanEvent,
    ReceiptStatus,
    ReceiptUpload,
    ScanOutcome,
)
from apps.payments.storage import ReceiptObjectStore
from apps.rbac.models import AuditEvent, RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)

pytestmark = pytest.mark.django_db
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"trusted-private-receipt"


def _finance_user_and_school(*, slug: str) -> tuple[Any, Any]:
    user = create_user(
        email=f"{slug}@example.invalid",
        subject=f"auth0|{slug}-{uuid4().hex}",
    )
    school = create_school(slug=f"{slug}-{uuid4().hex}")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.BURSAR, school=school)
    return user, school


def _clean_receipt(*, school: Any, uploaded_by: Any, content: bytes = PNG_BYTES) -> ReceiptUpload:
    receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=uploaded_by,
        storage_key=f"receipts/{school.id}/{uuid4()}/private-source.png",
        storage_version_id=f"private-version-{uuid4().hex}",
        filename_digest=hashlib.sha256(b"private-original-name.png").hexdigest(),
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        byte_size=len(content),
        content_type="image/png",
        status=ReceiptStatus.OCR_READY,
    )
    ReceiptScanEvent.objects.create(
        school=school,
        receipt=receipt,
        outcome=ScanOutcome.CLEAN,
        scanner="clamav-instream",
    )
    return receipt


def test_authorized_receipt_file_is_private_integrity_checked_and_audited(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, school = _finance_user_and_school(slug="receipt-file-bursar")
    receipt = _clean_receipt(school=school, uploaded_by=user)
    seen_receipts: list[ReceiptUpload] = []

    def read_file(value: ReceiptUpload) -> bytes:
        seen_receipts.append(value)
        return PNG_BYTES

    monkeypatch.setattr("apps.payments.views.read_receipt_content", read_file)
    authenticate(api_client, user)
    response = api_client.get(
        f"/api/v1/schools/{school.id}/receipts/{receipt.id}/file",
        HTTP_X_REQUEST_ID="receipt-file-access-request",
        REMOTE_ADDR="203.0.113.30",
    )

    assert response.status_code == 200
    assert response.content == PNG_BYTES
    assert seen_receipts == [receipt]
    assert response["Content-Type"] == "image/png"
    assert response["Content-Disposition"] == (f'inline; filename="receipt-{receipt.id}.png"')
    assert response["Cache-Control"] == "private, no-store, max-age=0"
    assert response["Pragma"] == "no-cache"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["X-Content-SHA256"] == receipt.checksum_sha256
    assert response["ETag"] == f'"sha256-{receipt.checksum_sha256}"'
    assert response["Content-Security-Policy"] == "default-src 'none'; sandbox"
    response_headers = json.dumps(dict(response.headers))
    assert receipt.storage_key not in response_headers
    assert receipt.storage_version_id not in response_headers

    event = AuditEvent.objects.get(
        action="receipt.file_accessed",
        target_id=str(receipt.id),
    )
    assert event.actor_user_id == user.id
    assert event.school_id == school.id
    assert event.request_id == "receipt-file-access-request"
    assert event.ip_address == "203.0.113.30"
    assert event.event_metadata == {
        "checksum_sha256": receipt.checksum_sha256,
        "byte_size": len(PNG_BYTES),
        "content_type": "image/png",
        "scan_outcome": "clean",
    }
    serialized_metadata = json.dumps(event.event_metadata)
    assert receipt.storage_key not in serialized_metadata
    assert receipt.storage_version_id not in serialized_metadata


def test_receipt_file_hides_unrelated_family_and_cross_tenant_objects(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bursar, school = _finance_user_and_school(slug="receipt-file-scope")
    receipt = _clean_receipt(school=school, uploaded_by=bursar)
    reader_calls = 0

    def read_file(value: ReceiptUpload) -> bytes:
        nonlocal reader_calls
        del value
        reader_calls += 1
        return PNG_BYTES

    monkeypatch.setattr("apps.payments.views.read_receipt_content", read_file)
    parent = create_user(
        email="unrelated-receipt-parent@example.invalid",
        subject=f"auth0|unrelated-receipt-parent-{uuid4().hex}",
    )
    create_membership(user=parent, school=school)
    assign_role(user=parent, role_code=RoleCode.PARENT, school=school)
    authenticate(api_client, parent)
    path = f"/api/v1/schools/{school.id}/receipts/{receipt.id}/file"
    family_hidden = api_client.get(path)
    assert family_hidden.status_code == 404
    assert family_hidden.json()["error"]["code"] == "not_found"

    outsider, outsider_school = _finance_user_and_school(slug="receipt-file-outsider")
    assert outsider_school.id != school.id
    authenticate(api_client, outsider)
    cross_tenant_hidden = api_client.get(path)
    assert cross_tenant_hidden.status_code == 404
    assert cross_tenant_hidden.json()["error"]["code"] == "not_found"

    api_client.credentials()
    unauthenticated = api_client.get(path)
    assert unauthenticated.status_code == 401
    assert reader_calls == 0
    assert not AuditEvent.objects.filter(
        action="receipt.file_accessed",
        target_id=str(receipt.id),
    ).exists()


def test_receipt_file_rejects_unscanned_and_checksum_mismatched_content(
    api_client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, school = _finance_user_and_school(slug="receipt-file-integrity")
    unscanned_content = b"\x89PNG\r\n\x1a\n" + b"unscanned-private-receipt"
    unscanned = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=user,
        storage_key=f"receipts/{school.id}/{uuid4()}/unscanned.png",
        storage_version_id=f"private-version-{uuid4().hex}",
        filename_digest="a" * 64,
        checksum_sha256=hashlib.sha256(unscanned_content).hexdigest(),
        byte_size=len(unscanned_content),
        content_type="image/png",
        status=ReceiptStatus.SCANNING,
    )
    clean = _clean_receipt(school=school, uploaded_by=user)
    reader_calls = 0

    def tampered_file(value: ReceiptUpload) -> bytes:
        nonlocal reader_calls
        del value
        reader_calls += 1
        return b"\x89PNG\r\n\x1a\n" + b"tampered-private-content"

    monkeypatch.setattr("apps.payments.views.read_receipt_content", tampered_file)
    authenticate(api_client, user)
    unscanned_response = api_client.get(f"/api/v1/schools/{school.id}/receipts/{unscanned.id}/file")
    assert unscanned_response.status_code == 409
    assert unscanned_response.json()["error"]["code"] == "receipt_not_safe_for_review"
    assert reader_calls == 0

    mismatched_response = api_client.get(f"/api/v1/schools/{school.id}/receipts/{clean.id}/file")
    assert mismatched_response.status_code == 503
    assert mismatched_response.json()["error"]["code"] == "receipt_integrity_failed"
    assert reader_calls == 1
    assert not AuditEvent.objects.filter(
        action="receipt.file_accessed",
        target_id=str(clean.id),
    ).exists()


def test_receipt_store_reads_the_persisted_immutable_object_version() -> None:
    calls: list[dict[str, Any]] = []

    class Body:
        def read(self, limit: int) -> bytes:
            assert limit == len(PNG_BYTES) + 1
            return PNG_BYTES

    class Client:
        def get_object(self, **kwargs: Any) -> dict[str, Any]:
            calls.append(kwargs)
            return {"Body": Body()}

    class Adapter:
        config = SimpleNamespace(bucket="private-receipts")

        @staticmethod
        def _s3() -> Client:
            return Client()

    store = ReceiptObjectStore(adapter=Adapter())  # type: ignore[arg-type]
    result = store.read(
        key="receipts/school/receipt/source.png",
        version_id="immutable-version-42",
        expected_checksum=hashlib.sha256(PNG_BYTES).hexdigest(),
        maximum_bytes=len(PNG_BYTES),
    )
    assert result == PNG_BYTES
    assert calls == [
        {
            "Bucket": "private-receipts",
            "Key": "receipts/school/receipt/source.png",
            "VersionId": "immutable-version-42",
        }
    ]

    with pytest.raises(ProviderRequestError, match="checksum"):
        store.read(
            key="receipts/school/receipt/source.png",
            version_id="immutable-version-42",
            expected_checksum="0" * 64,
            maximum_bytes=len(PNG_BYTES),
        )


def test_receipt_file_openapi_exposes_only_authenticated_binary_media() -> None:
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert schema is not None
    operation = schema["paths"]["/api/v1/schools/{school_id}/receipts/{receipt_id}/file"]["get"]
    assert operation["operationId"] == "schools_receipts_file_retrieve"
    assert set(operation["responses"]["200"]["content"]) == {
        "image/jpeg",
        "image/png",
    }
    assert "401" in operation["responses"]
    assert "X-Request-ID" in operation["responses"]["200"]["headers"]
