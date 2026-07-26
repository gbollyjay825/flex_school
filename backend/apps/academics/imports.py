from __future__ import annotations

import csv
import hashlib
import io
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.academics.models import (
    AcademicYear,
    AnnualEnrolment,
    EnrolmentStatus,
    Gender,
    Guardian,
    ImportRowStatus,
    ImportStatus,
    RelationshipType,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
    StudentImportJob,
    StudentImportRow,
    StudentStatus,
)
from apps.academics.normalization import (
    normalize_email,
    normalize_phone,
    normalize_spaces,
    parse_boolean,
    parse_iso_date,
)
from apps.academics.services import locked_revision
from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_school_context
from apps.identity.models import School, User
from apps.jobs.services import enqueue_outbox
from apps.rbac.services import record_audit_event

CSV_HEADERS = (
    "student_number",
    "first_name",
    "middle_name",
    "last_name",
    "date_of_birth",
    "gender",
    "academic_year",
    "class_code",
    "enrolled_on",
    "guardian_name",
    "guardian_email",
    "guardian_phone",
    "relationship",
    "is_primary_contact",
    "is_billing_contact",
    "is_pickup_authorized",
)
MAX_IMPORT_ROWS = 10_000
PREVIEW_TTL = timedelta(hours=24)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NormalizedRow:
    data: dict[str, Any]
    errors: list[dict[str, str]]
    proposed_action: str


def csv_template() -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(CSV_HEADERS)
    writer.writerow(
        [
            "STU-0001",
            "Adaeze",
            "",
            "Nwosu",
            "2015-04-18",
            "female",
            "2025/26",
            "primary-5-a",
            "2025-09-08",
            "Chiamaka Nwosu",
            "chiamaka@example.com",
            "+2348012345678",
            "mother",
            "true",
            "true",
            "true",
        ]
    )
    return output.getvalue()


def _read_upload(upload: Any) -> bytes:
    upload.seek(0)
    content = upload.read()
    upload.seek(0)
    if not isinstance(content, bytes):
        content = bytes(content)
    return content


def create_import_job(
    *,
    school_id: UUID,
    actor: User,
    upload: Any,
    request_id: str,
    ip_address: str | None,
) -> StudentImportJob:
    content = _read_upload(upload)
    digest = hashlib.sha256(content).hexdigest()
    job: StudentImportJob | None = None
    try:
        with transaction.atomic():
            job = StudentImportJob(
                school_id=school_id,
                created_by=actor,
                source_file=upload,
                source_filename=upload.name,
                source_content_type=getattr(upload, "content_type", "text/csv"),
                source_size_bytes=len(content),
                source_sha256=digest,
            )
            job.save(force_insert=True)
            school = School.objects.get(id=school_id)
            record_audit_event(
                actor=actor,
                school=school,
                action="academics.student_import.uploaded",
                target_type="student_import_job",
                target_id=str(job.id),
                metadata={
                    "filename": job.source_filename,
                    "size_bytes": job.source_size_bytes,
                    "sha256": job.source_sha256,
                },
                request_id=request_id,
                ip_address=ip_address,
            )
            enqueue_outbox(
                topic="academics.student_import.preview",
                deduplication_key=f"student-import-preview:{job.id}",
                payload={
                    "import_id": str(job.id),
                    "school_id": str(job.school_id),
                },
                queue="imports",
                school_id=school_id,
                aggregate_type="student_import_job",
                aggregate_id=job.id,
                headers={"request_id": request_id},
                max_attempts=8,
            )
    except IntegrityError as exc:
        if job is not None and job.source_file.name:
            try:
                job.source_file.storage.delete(job.source_file.name)
            except OSError:
                logger.exception(
                    "academic_import_orphan_cleanup_failed",
                    extra={"storage_key": job.source_file.name},
                )
        existing = StudentImportJob.objects.filter(
            school_id=school_id,
            source_sha256=digest,
            status__in=[
                ImportStatus.QUEUED,
                ImportStatus.PROCESSING,
                ImportStatus.PREVIEW_READY,
            ],
        ).first()
        raise ConflictError(
            code="duplicate_import",
            message="This CSV already has an active preview.",
            details={"import_id": str(existing.id) if existing else None},
        ) from exc
    if job is None:
        raise RuntimeError("Import job creation did not return a record")
    return job


def _job_bytes(job: StudentImportJob) -> bytes:
    with job.source_file.open("rb") as source:
        content = cast(bytes, source.read(5 * 1024 * 1024 + 1))
    if len(content) > 5 * 1024 * 1024:
        raise ValueError("CSV file exceeds 5 MiB.")
    if hashlib.sha256(content).hexdigest() != job.source_sha256:
        raise ValueError("CSV checksum no longer matches the uploaded file.")
    return content


def _error(field: str, code: str, message: str) -> dict[str, str]:
    return {"field": field, "code": code, "message": message}


def _normalize_choice(
    raw: str,
    *,
    field: str,
    allowed: set[str],
    default: str,
    errors: list[dict[str, str]],
) -> str:
    value = raw.strip().lower() or default
    if value not in allowed:
        errors.append(_error(field, "invalid_choice", f"Unsupported {field}."))
    return value


def _guardians_by_identity(
    school_id: UUID,
) -> tuple[dict[str, Guardian], dict[str, Guardian]]:
    guardians = Guardian.objects.filter(school_id=school_id)
    by_email = {
        guardian.normalized_email: guardian for guardian in guardians if guardian.normalized_email
    }
    by_phone = {
        guardian.normalized_phone: guardian for guardian in guardians if guardian.normalized_phone
    }
    return by_email, by_phone


def _normalize_row(
    *,
    raw: dict[str, str],
    school_id: UUID,
    years_by_name: dict[str, AcademicYear],
    classes_by_key: dict[tuple[UUID, str], SchoolClass],
    students_by_number: dict[str, Student],
    guardians_by_email: dict[str, Guardian],
    guardians_by_phone: dict[str, Guardian],
) -> NormalizedRow:
    del school_id
    errors: list[dict[str, str]] = []
    required_text = {
        field: normalize_spaces(raw.get(field, ""))
        for field in (
            "student_number",
            "first_name",
            "last_name",
            "academic_year",
            "class_code",
            "guardian_name",
        )
    }
    for field, value in required_text.items():
        if not value:
            errors.append(_error(field, "required", "This field is required."))
    try:
        date_of_birth = parse_iso_date(raw.get("date_of_birth", ""))
    except ValueError as exc:
        date_of_birth = None
        errors.append(_error("date_of_birth", "invalid_date", str(exc)))
    try:
        enrolled_on = parse_iso_date(raw.get("enrolled_on", ""), required=True)
    except ValueError as exc:
        enrolled_on = None
        errors.append(_error("enrolled_on", "invalid_date", str(exc)))
    try:
        guardian_email = normalize_email(raw.get("guardian_email", ""))
    except ValueError as exc:
        guardian_email = ""
        errors.append(_error("guardian_email", "invalid_email", str(exc)))
    try:
        guardian_phone = normalize_phone(raw.get("guardian_phone", ""))
    except ValueError as exc:
        guardian_phone = ""
        errors.append(_error("guardian_phone", "invalid_phone", str(exc)))
    if not guardian_email and not guardian_phone:
        errors.append(
            _error(
                "guardian_contact",
                "required",
                "Provide a guardian email or E.164 phone.",
            )
        )
    booleans: dict[str, bool] = {}
    for field in (
        "is_primary_contact",
        "is_billing_contact",
        "is_pickup_authorized",
    ):
        try:
            booleans[field] = parse_boolean(raw.get(field, ""))
        except ValueError as exc:
            booleans[field] = False
            errors.append(_error(field, "invalid_boolean", str(exc)))
    gender = _normalize_choice(
        raw.get("gender", ""),
        field="gender",
        allowed=set(Gender.values),
        default=Gender.NOT_SPECIFIED,
        errors=errors,
    )
    relationship = _normalize_choice(
        raw.get("relationship", ""),
        field="relationship",
        allowed=set(RelationshipType.values),
        default=RelationshipType.GUARDIAN,
        errors=errors,
    )
    academic_year = years_by_name.get(required_text["academic_year"])
    if required_text["academic_year"] and academic_year is None:
        errors.append(_error("academic_year", "not_found", "Academic year was not found."))
    class_code = required_text["class_code"].lower()
    school_class = classes_by_key.get((academic_year.id, class_code)) if academic_year else None
    if class_code and academic_year and school_class is None:
        errors.append(
            _error("class_code", "not_found", "Class was not found in the academic year.")
        )
    existing_email = guardians_by_email.get(guardian_email) if guardian_email else None
    existing_phone = guardians_by_phone.get(guardian_phone) if guardian_phone else None
    if existing_email and existing_phone and existing_email.id != existing_phone.id:
        errors.append(
            _error(
                "guardian_contact",
                "identity_conflict",
                "Email and phone match different guardians.",
            )
        )
    guardian = existing_email or existing_phone
    student = students_by_number.get(required_text["student_number"])
    actions = [
        "update_student" if student else "create_student",
        "match_guardian" if guardian else "create_guardian",
        "upsert_relationship",
        "upsert_enrolment",
    ]
    data = {
        "student_number": required_text["student_number"],
        "first_name": required_text["first_name"],
        "middle_name": normalize_spaces(raw.get("middle_name", "")),
        "last_name": required_text["last_name"],
        "date_of_birth": date_of_birth.isoformat() if date_of_birth else None,
        "gender": gender,
        "academic_year_id": str(academic_year.id) if academic_year else None,
        "academic_year": required_text["academic_year"],
        "school_class_id": str(school_class.id) if school_class else None,
        "class_code": class_code,
        "enrolled_on": enrolled_on.isoformat() if enrolled_on else None,
        "guardian_id": str(guardian.id) if guardian else None,
        "guardian_name": required_text["guardian_name"],
        "guardian_email": guardian_email,
        "guardian_phone": guardian_phone,
        "relationship": relationship,
        **booleans,
    }
    return NormalizedRow(data, errors, "|".join(actions))


def _decoded_rows(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV must be UTF-8 encoded.") from exc
    reader = csv.DictReader(io.StringIO(decoded, newline=""))
    headers = [header.strip() for header in (reader.fieldnames or [])]
    missing = [header for header in CSV_HEADERS if header not in headers]
    unexpected = [header for header in headers if header not in CSV_HEADERS]
    if missing or unexpected:
        detail = []
        if missing:
            detail.append(f"missing headers: {', '.join(missing)}")
        if unexpected:
            detail.append(f"unexpected headers: {', '.join(unexpected)}")
        raise ValueError("; ".join(detail))
    rows = [{key.strip(): value or "" for key, value in row.items()} for row in reader]
    if not rows:
        raise ValueError("CSV contains no data rows.")
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValueError(f"CSV contains more than {MAX_IMPORT_ROWS} rows.")
    return headers, rows


def process_import_job(
    import_id: UUID,
    *,
    school_id: UUID | None = None,
) -> StudentImportJob:
    with transaction.atomic():
        if school_id is not None:
            set_school_context(school_id)
        try:
            job = StudentImportJob.objects.select_related("school").get(
                id=import_id,
                **({"school_id": school_id} if school_id is not None else {}),
            )
        except StudentImportJob.DoesNotExist as exc:
            raise NotFoundError(message="Import job was not found.") from exc
        if job.status in {ImportStatus.PREVIEW_READY, ImportStatus.COMPLETED}:
            return job
    try:
        content = _job_bytes(job)
        _, raw_rows = _decoded_rows(content)
    except ValueError as exc:
        with transaction.atomic():
            if school_id is not None:
                set_school_context(school_id)
            StudentImportJob.objects.filter(id=job.id).update(
                status=ImportStatus.FAILED,
                error_code="invalid_csv",
                error_detail=str(exc),
                processed_rows=0,
                total_rows=0,
            )
            job.refresh_from_db()
        return job

    with transaction.atomic():
        if school_id is not None:
            set_school_context(school_id)
        job = StudentImportJob.objects.select_for_update().get(id=job.id)
        if job.status in {ImportStatus.PREVIEW_READY, ImportStatus.COMPLETED}:
            return job
        job.status = ImportStatus.PROCESSING
        job.error_code = ""
        job.error_detail = ""
        job.total_rows = len(raw_rows)
        job.processed_rows = 0
        job.save(
            update_fields=[
                "status",
                "error_code",
                "error_detail",
                "total_rows",
                "processed_rows",
                "updated_at",
            ]
        )
        StudentImportRow.objects.filter(import_job=job).delete()
    with transaction.atomic():
        if school_id is not None:
            set_school_context(school_id)
        job = StudentImportJob.objects.select_for_update().get(id=job.id)
        if job.status in {ImportStatus.PREVIEW_READY, ImportStatus.COMPLETED}:
            return job
        revision = locked_revision(job.school_id)
        years = AcademicYear.objects.filter(
            school_id=job.school_id,
            archived_at__isnull=True,
        )
        years_by_name = {year.name: year for year in years}
        classes_by_key = {
            (school_class.academic_year_id, school_class.code): school_class
            for school_class in SchoolClass.objects.filter(
                school_id=job.school_id,
                archived_at__isnull=True,
            )
        }
        students_by_number = {
            student.student_number: student
            for student in Student.objects.filter(school_id=job.school_id)
        }
        guardians_by_email, guardians_by_phone = _guardians_by_identity(job.school_id)
        seen_student_numbers: set[str] = set()
        preview_rows: list[StudentImportRow] = []
        valid_rows = 0
        error_rows = 0
        for row_number, raw in enumerate(raw_rows, start=2):
            normalized = _normalize_row(
                raw=raw,
                school_id=job.school_id,
                years_by_name=years_by_name,
                classes_by_key=classes_by_key,
                students_by_number=students_by_number,
                guardians_by_email=guardians_by_email,
                guardians_by_phone=guardians_by_phone,
            )
            errors = list(normalized.errors)
            student_number = normalized.data["student_number"]
            if student_number and student_number in seen_student_numbers:
                errors.append(
                    _error(
                        "student_number",
                        "duplicate_in_file",
                        "Student number appears more than once in this CSV.",
                    )
                )
            seen_student_numbers.add(student_number)
            row_status = ImportRowStatus.ERROR if errors else ImportRowStatus.VALID
            valid_rows += int(row_status == ImportRowStatus.VALID)
            error_rows += int(row_status == ImportRowStatus.ERROR)
            preview_rows.append(
                StudentImportRow(
                    school_id=job.school_id,
                    import_job=job,
                    row_number=row_number,
                    status=row_status,
                    normalized_data=normalized.data,
                    errors=errors,
                    proposed_action=normalized.proposed_action,
                )
            )
        StudentImportRow.objects.bulk_create(preview_rows, batch_size=500)
        now = timezone.now()
        job.status = ImportStatus.PREVIEW_READY
        job.preview_revision = revision.version
        job.previewed_at = now
        job.stale_after = now + PREVIEW_TTL
        job.processed_rows = len(preview_rows)
        job.valid_rows = valid_rows
        job.error_rows = error_rows
        job.save(
            update_fields=[
                "status",
                "preview_revision",
                "previewed_at",
                "stale_after",
                "processed_rows",
                "valid_rows",
                "error_rows",
                "updated_at",
            ]
        )
    return job


def _matching_guardian(school_id: UUID, data: dict[str, Any]) -> Guardian | None:
    query = Q(pk__in=[])
    if data["guardian_email"]:
        query |= Q(normalized_email=data["guardian_email"])
    if data["guardian_phone"]:
        query |= Q(normalized_phone=data["guardian_phone"])
    matches = list(Guardian.objects.select_for_update().filter(school_id=school_id).filter(query))
    unique = {guardian.id: guardian for guardian in matches}
    if len(unique) > 1:
        raise ConflictError(
            code="guardian_identity_conflict",
            message="Guardian email and phone now match different records.",
        )
    return next(iter(unique.values()), None)


def _apply_row(
    *,
    school_id: UUID,
    data: dict[str, Any],
) -> tuple[Student, Guardian, bool]:
    student, student_created = Student.objects.select_for_update().get_or_create(
        school_id=school_id,
        student_number=data["student_number"],
        defaults={
            "first_name": data["first_name"],
            "middle_name": data["middle_name"],
            "last_name": data["last_name"],
            "date_of_birth": parse_iso_date(data["date_of_birth"] or ""),
            "gender": data["gender"],
            "status": StudentStatus.ACTIVE,
        },
    )
    if not student_created:
        student.first_name = data["first_name"]
        student.middle_name = data["middle_name"]
        student.last_name = data["last_name"]
        student.date_of_birth = parse_iso_date(data["date_of_birth"] or "")
        student.gender = data["gender"]
        student.save(
            update_fields=[
                "first_name",
                "middle_name",
                "last_name",
                "date_of_birth",
                "gender",
                "updated_at",
            ]
        )
    guardian = _matching_guardian(school_id, data)
    guardian_created = guardian is None
    if guardian is None:
        guardian = Guardian.objects.create(
            school_id=school_id,
            full_name=data["guardian_name"],
            email=data["guardian_email"],
            normalized_email=data["guardian_email"],
            phone=data["guardian_phone"],
            normalized_phone=data["guardian_phone"],
        )
    elif guardian.archived_at is not None:
        guardian.archived_at = None
        guardian.archived_by = None
        guardian.archived_reason = ""
        guardian.save(
            update_fields=[
                "archived_at",
                "archived_by",
                "archived_reason",
                "updated_at",
            ]
        )
    relationship, _ = StudentGuardianRelationship.objects.select_for_update().get_or_create(
        school_id=school_id,
        student=student,
        guardian=guardian,
        defaults={
            "relationship_type": data["relationship"],
            "is_primary_contact": data["is_primary_contact"],
            "is_billing_contact": data["is_billing_contact"],
            "is_pickup_authorized": data["is_pickup_authorized"],
        },
    )
    relationship.relationship_type = data["relationship"]
    relationship.is_primary_contact = data["is_primary_contact"]
    relationship.is_billing_contact = data["is_billing_contact"]
    relationship.is_pickup_authorized = data["is_pickup_authorized"]
    relationship.archived_at = None
    relationship.archived_by = None
    relationship.archived_reason = ""
    relationship.full_clean()
    relationship.save()
    academic_year = AcademicYear.objects.get(
        id=UUID(data["academic_year_id"]),
        school_id=school_id,
        archived_at__isnull=True,
    )
    school_class = SchoolClass.objects.get(
        id=UUID(data["school_class_id"]),
        school_id=school_id,
        academic_year=academic_year,
        archived_at__isnull=True,
    )
    enrolment, _ = AnnualEnrolment.objects.select_for_update().get_or_create(
        school_id=school_id,
        student=student,
        academic_year=academic_year,
        defaults={
            "school_class": school_class,
            "status": EnrolmentStatus.ENROLLED,
            "enrolled_on": parse_iso_date(data["enrolled_on"], required=True),
        },
    )
    enrolment.school_class = school_class
    enrolment.status = EnrolmentStatus.ENROLLED
    enrolled_on = parse_iso_date(data["enrolled_on"], required=True)
    if enrolled_on is None:
        raise RuntimeError("Validated import row is missing enrolled_on")
    enrolment.enrolled_on = enrolled_on
    enrolment.left_on = None
    enrolment.archived_at = None
    enrolment.archived_by = None
    enrolment.archived_reason = ""
    enrolment.full_clean()
    enrolment.save()
    return student, guardian, student_created or guardian_created


def confirm_import(
    *,
    import_id: UUID,
    school_id: UUID,
    actor: User,
    preview_version: UUID,
    idempotency_key: str,
    request_id: str,
    ip_address: str | None,
) -> dict[str, Any]:
    invalid_character = any(
        ord(character) < 33 or ord(character) > 126 for character in idempotency_key
    )
    if not idempotency_key or len(idempotency_key) > 200 or invalid_character:
        raise ConflictError(
            code="idempotency_key_required",
            message="A valid Idempotency-Key header is required.",
        )
    key_digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
    request_digest = hashlib.sha256(str(preview_version).encode()).hexdigest()
    stale_error: ConflictError | None = None
    result: dict[str, Any] | None = None
    with transaction.atomic():
        try:
            job = StudentImportJob.objects.select_for_update().get(
                id=import_id,
                school_id=school_id,
            )
        except StudentImportJob.DoesNotExist as exc:
            raise NotFoundError(message="Import job was not found.") from exc
        if job.status == ImportStatus.COMPLETED:
            if job.preview_version != preview_version:
                raise ConflictError(
                    code="stale_import_preview",
                    message="The supplied preview version is stale.",
                )
            if (
                job.confirmation_key_digest == key_digest
                and job.confirmation_request_digest != request_digest
            ):
                raise ConflictError(
                    code="idempotency_key_reused",
                    message="This Idempotency-Key was used for another confirmation.",
                )
            return dict(job.confirmation_result)
        revision = locked_revision(school_id)
        stale = (
            job.status != ImportStatus.PREVIEW_READY
            or job.preview_version != preview_version
            or job.stale_after is None
            or job.stale_after <= timezone.now()
            or job.preview_revision != revision.version
        )
        if stale:
            job.status = ImportStatus.STALE
            job.save(update_fields=["status", "updated_at"])
            stale_error = ConflictError(
                code="stale_import_preview",
                message="The import preview is stale. Upload and preview the CSV again.",
            )
        elif job.error_rows:
            raise ConflictError(
                code="import_has_errors",
                message="Resolve every row error before confirming this import.",
                details={"error_rows": job.error_rows},
            )
        else:
            job.status = ImportStatus.CONFIRMING
            job.confirmation_key_digest = key_digest
            job.confirmation_request_digest = request_digest
            job.save(
                update_fields=[
                    "status",
                    "confirmation_key_digest",
                    "confirmation_request_digest",
                    "updated_at",
                ]
            )
            created_or_matched_students: set[str] = set()
            guardians: set[str] = set()
            changed_rows = 0
            rows: Iterable[StudentImportRow] = job.rows.filter(
                status=ImportRowStatus.VALID
            ).order_by("row_number")
            for row in rows:
                student, guardian, changed = _apply_row(
                    school_id=school_id,
                    data=row.normalized_data,
                )
                created_or_matched_students.add(str(student.id))
                guardians.add(str(guardian.id))
                changed_rows += int(changed)
            revision.version += 1
            revision.save(update_fields=["version", "updated_at"])
            result = {
                "import_id": str(job.id),
                "preview_version": str(job.preview_version),
                "processed_rows": job.valid_rows,
                "students": len(created_or_matched_students),
                "guardians": len(guardians),
                "created_or_changed_rows": changed_rows,
                "status": ImportStatus.COMPLETED,
            }
            job.status = ImportStatus.COMPLETED
            job.confirmation_result = result
            job.confirmed_at = timezone.now()
            job.save(
                update_fields=[
                    "status",
                    "confirmation_result",
                    "confirmed_at",
                    "updated_at",
                ]
            )
            school = School.objects.get(id=school_id)
            record_audit_event(
                actor=actor,
                school=school,
                action="academics.student_import.confirmed",
                target_type="student_import_job",
                target_id=str(job.id),
                metadata=result,
                request_id=request_id,
                ip_address=ip_address,
            )
    if stale_error is not None:
        raise stale_error
    if result is None:
        raise RuntimeError("Import confirmation did not produce a result")
    return result
