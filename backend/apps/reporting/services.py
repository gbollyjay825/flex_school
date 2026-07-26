from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any, cast
from uuid import UUID

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from apps.academics.models import Student
from apps.billing.models import Invoice
from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.models import User
from apps.jobs.services import enqueue_outbox
from apps.rbac.models import AuditEvent
from apps.rbac.services import record_audit_event
from apps.reporting.models import ReportExport, ReportStatus, ReportType

REPORT_TOPIC = "reporting.generate_export"
logger = logging.getLogger(__name__)


def _csv_safe(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict | list | tuple):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    else:
        text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def _csv_bytes(headers: Iterable[str], rows: Iterable[Iterable[Any]]) -> tuple[bytes, int]:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(list(headers))
    count = 0
    for row in rows:
        writer.writerow([_csv_safe(value) for value in row])
        count += 1
    return buffer.getvalue().encode("utf-8-sig"), count


def _date_filter(filters: dict[str, Any], field: str) -> dict[str, Any]:
    query: dict[str, Any] = {}
    if filters.get("date_from"):
        query[f"{field}__date__gte"] = filters["date_from"]
    if filters.get("date_to"):
        query[f"{field}__date__lte"] = filters["date_to"]
    return query


def _render_students(export: ReportExport) -> tuple[bytes, int]:
    students = Student.objects.filter(
        school_id=export.school_id,
        created_at__lte=export.snapshot_at,
        **_date_filter(export.filters, "created_at"),
    ).order_by("last_name", "first_name", "id")
    return _csv_bytes(
        (
            "student_id",
            "student_number",
            "first_name",
            "middle_name",
            "last_name",
            "status",
            "archived_at",
            "created_at",
        ),
        (
            (
                student.id,
                student.student_number,
                student.first_name,
                student.middle_name,
                student.last_name,
                student.status,
                student.archived_at,
                student.created_at,
            )
            for student in students.iterator(chunk_size=500)
        ),
    )


def _render_invoices(export: ReportExport) -> tuple[bytes, int]:
    invoices = (
        Invoice.objects.filter(
            school_id=export.school_id,
            created_at__lte=export.snapshot_at,
            **_date_filter(export.filters, "issued_at"),
        )
        .order_by("-issued_at", "-created_at", "-id")
        .iterator(chunk_size=500)
    )
    return _csv_bytes(
        (
            "invoice_id",
            "invoice_number",
            "student_id",
            "student_name",
            "state",
            "currency",
            "original_amount_kobo",
            "adjustment_total_kobo",
            "total_amount_kobo",
            "paid_amount_kobo",
            "balance_amount_kobo",
            "due_date",
            "issued_at",
        ),
        (
            (
                invoice.id,
                invoice.invoice_number,
                invoice.student_id,
                invoice.recipient_snapshot.get("student_name", ""),
                invoice.state,
                invoice.currency,
                invoice.original_amount_kobo,
                invoice.adjustment_total_kobo,
                invoice.total_amount_kobo,
                invoice.paid_amount_kobo,
                invoice.balance_kobo,
                invoice.due_date,
                invoice.issued_at,
            )
            for invoice in invoices
        ),
    )


def _render_audit(export: ReportExport) -> tuple[bytes, int]:
    events = (
        AuditEvent.objects.filter(
            school_id=export.school_id,
            created_at__lte=export.snapshot_at,
            **_date_filter(export.filters, "created_at"),
        )
        .order_by("-created_at", "-id")
        .iterator(chunk_size=500)
    )
    return _csv_bytes(
        (
            "event_id",
            "created_at",
            "actor_user_id",
            "action",
            "target_type",
            "target_id",
            "outcome",
            "request_id",
            "event_metadata",
        ),
        (
            (
                event.id,
                event.created_at,
                event.actor_user_id,
                event.action,
                event.target_type,
                event.target_id,
                event.outcome,
                event.request_id,
                event.event_metadata,
            )
            for event in events
        ),
    )


RENDERERS = {
    ReportType.STUDENTS: _render_students,
    ReportType.INVOICES: _render_invoices,
    ReportType.AUDIT: _render_audit,
}


def _delete_report_object_versions(
    object_key: str,
    *,
    storage: Any = default_storage,
) -> bool:
    """Delete the current object and every version when the backend is S3."""

    bucket_name = str(getattr(storage, "bucket_name", "") or "")
    connection = getattr(storage, "connection", None)
    client = getattr(getattr(connection, "meta", None), "client", None)
    if bucket_name and client is not None:
        paginator = client.get_paginator("list_object_versions")
        identifiers: list[dict[str, str]] = []
        for page in paginator.paginate(Bucket=bucket_name, Prefix=object_key):
            for collection in ("Versions", "DeleteMarkers"):
                for item in page.get(collection, []):
                    if item.get("Key") == object_key and item.get("VersionId"):
                        identifiers.append(
                            {
                                "Key": object_key,
                                "VersionId": str(item["VersionId"]),
                            }
                        )
        for offset in range(0, len(identifiers), 1000):
            response = client.delete_objects(
                Bucket=bucket_name,
                Delete={
                    "Objects": identifiers[offset : offset + 1000],
                    "Quiet": True,
                },
            )
            if response.get("Errors"):
                raise RuntimeError("Object storage rejected report version deletion.")
        return bool(identifiers)

    if not storage.exists(object_key):
        return False
    storage.delete(object_key)
    return True


def expire_report_exports(*, limit: int = 500) -> dict[str, int]:
    if limit < 1 or limit > 5000:
        raise ValueError("limit must be between 1 and 5000.")
    now = timezone.now()
    set_platform_context()
    candidates = list(
        ReportExport.objects.filter(expires_at__lte=now, purged_at__isnull=True)
        .exclude(status=ReportStatus.RUNNING)
        .order_by("expires_at", "id")
        .values("id", "school_id", "object_key", "status")[:limit]
    )
    expired = 0
    objects_deleted = 0
    deletion_failures = 0
    for candidate in candidates:
        try:
            with transaction.atomic():
                set_school_context(candidate["school_id"])
                export = ReportExport.objects.select_for_update().get(id=candidate["id"])
                if (
                    export.expires_at > now
                    or export.status == ReportStatus.RUNNING
                    or export.purged_at is not None
                ):
                    continue
                object_deleted = bool(
                    export.object_key and _delete_report_object_versions(export.object_key)
                )
                if export.status == ReportStatus.EXPIRED:
                    ReportExport.objects.filter(id=export.id).update(
                        purged_at=now,
                    )
                else:
                    ReportExport.objects.filter(id=export.id).update(
                        status=ReportStatus.EXPIRED,
                        purged_at=now,
                        updated_at=now,
                    )
                    expired += 1
                objects_deleted += int(object_deleted)
        except Exception:
            deletion_failures += 1
            logger.exception(
                "report_export_object_deletion_failed",
                extra={"report_export_id": str(candidate["id"])},
            )
    return {
        "expired": expired,
        "objects_deleted": objects_deleted,
        "deletion_failures": deletion_failures,
    }


@transaction.atomic
def request_report_export(
    *,
    school_id: UUID,
    report_type: str,
    report_format: str,
    date_from: date | None,
    date_to: date | None,
    actor: User,
    request_id: str,
    ip_address: str | None,
) -> ReportExport:
    set_school_context(school_id)
    snapshot_at = timezone.now()
    filters = {
        key: value.isoformat()
        for key, value in {"date_from": date_from, "date_to": date_to}.items()
        if value is not None
    }
    export = ReportExport.objects.create(
        school_id=school_id,
        report_type=report_type,
        format=report_format,
        filters=filters,
        snapshot_at=snapshot_at,
        requested_by=actor,
        expires_at=snapshot_at + timedelta(days=7),
    )
    event = enqueue_outbox(
        topic=REPORT_TOPIC,
        deduplication_key=str(export.id),
        payload={"export_id": str(export.id), "school_id": str(school_id)},
        queue="exports",
        school_id=school_id,
        aggregate_type="report_export",
        aggregate_id=export.id,
    )
    ReportExport.objects.filter(id=export.id).update(outbox_event_id=event.id)
    export.outbox_event_id = event.id
    record_audit_event(
        actor=actor,
        school=export.school,
        action="report_export.requested",
        target_type="report_export",
        target_id=str(export.id),
        metadata={"report_type": report_type, "format": report_format, "filters": filters},
        request_id=request_id,
        ip_address=ip_address,
    )
    return export


def _complete_from_existing(export: ReportExport, object_key: str) -> dict[str, Any]:
    with default_storage.open(object_key, "rb") as source:
        content = source.read()
    row_count = max(0, content.count(b"\n") - 1)
    checksum = hashlib.sha256(content).hexdigest()
    completed_at = timezone.now()
    ReportExport.objects.filter(id=export.id).update(
        status=ReportStatus.COMPLETED,
        object_key=object_key,
        checksum_sha256=checksum,
        content_type="text/csv; charset=utf-8",
        size_bytes=len(content),
        row_count=row_count,
        completed_at=completed_at,
        failure_code="",
        failure_message="",
        updated_at=completed_at,
    )
    return {"checksum_sha256": checksum, "row_count": row_count, "size_bytes": len(content)}


def generate_report_export(*, export_id: UUID, school_id: UUID) -> dict[str, Any]:
    set_school_context(school_id)
    object_key = f"reports/{school_id}/{export_id}.csv"
    with transaction.atomic():
        try:
            export = ReportExport.objects.select_for_update().get(
                id=export_id,
                school_id=school_id,
            )
        except ReportExport.DoesNotExist as exc:
            raise NotFoundError(message="Report export was not found.") from exc
        if export.status == ReportStatus.COMPLETED:
            return {
                "checksum_sha256": export.checksum_sha256,
                "row_count": export.row_count,
                "size_bytes": export.size_bytes,
            }
        if export.expires_at <= timezone.now():
            ReportExport.objects.filter(id=export.id).update(
                status=ReportStatus.EXPIRED,
                updated_at=timezone.now(),
            )
            raise ConflictError(message="Report export has expired.")
        ReportExport.objects.filter(id=export.id).update(
            status=ReportStatus.RUNNING,
            started_at=timezone.now(),
            failure_code="",
            failure_message="",
            updated_at=timezone.now(),
        )

    if default_storage.exists(object_key):
        return _complete_from_existing(export, object_key)
    renderer = RENDERERS[cast(ReportType, export.report_type)]
    try:
        content, row_count = renderer(export)
        stored_key = default_storage.save(object_key, ContentFile(content))
        if stored_key != object_key:
            raise RuntimeError("Object storage did not preserve the immutable report key.")
    except Exception:
        failed_at = timezone.now()
        ReportExport.objects.filter(id=export.id).update(
            status=ReportStatus.FAILED,
            failure_code="export_generation_failed",
            failure_message="The report could not be generated.",
            updated_at=failed_at,
        )
        raise

    checksum = hashlib.sha256(content).hexdigest()
    completed_at = timezone.now()
    ReportExport.objects.filter(id=export.id).update(
        status=ReportStatus.COMPLETED,
        object_key=object_key,
        checksum_sha256=checksum,
        content_type="text/csv; charset=utf-8",
        size_bytes=len(content),
        row_count=row_count,
        completed_at=completed_at,
        updated_at=completed_at,
    )
    return {"checksum_sha256": checksum, "row_count": row_count, "size_bytes": len(content)}
