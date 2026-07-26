from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction

from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_school_context
from apps.identity.models import School, User
from apps.jobs.errors import JobError
from apps.jobs.providers.google_vision import GoogleVisionAdapter
from apps.jobs.services import enqueue_outbox
from apps.payments.clamav import ClamAVAdapter
from apps.payments.config import payments_config
from apps.payments.models import (
    ReceiptOCRSuggestion,
    ReceiptReview,
    ReceiptReviewDecision,
    ReceiptScanEvent,
    ReceiptStatus,
    ReceiptUpload,
    ScanOutcome,
)
from apps.payments.ocr import extract_receipt_fields
from apps.payments.receipt_validation import validate_receipt_upload
from apps.payments.storage import ReceiptObjectStore
from apps.payments.topics import RECEIPT_OCR_TOPIC, RECEIPT_SCAN_TOPIC
from apps.rbac.services import record_audit_event


def create_receipt_upload(
    *,
    school_id: UUID,
    actor: User,
    content: bytes,
    content_type: str,
    original_filename: str,
    request_id: str,
    ip_address: str | None,
    store: ReceiptObjectStore | None = None,
) -> tuple[ReceiptUpload, bool]:
    config = payments_config()
    validated = validate_receipt_upload(
        content=content,
        declared_content_type=content_type,
        original_filename=original_filename,
        maximum_bytes=config.max_receipt_bytes,
    )
    set_school_context(school_id)
    existing = ReceiptUpload.objects.filter(
        school_id=school_id,
        checksum_sha256=validated.checksum_sha256,
    ).first()
    if existing is not None:
        return existing, False
    try:
        school = School.objects.get(id=school_id)
    except School.DoesNotExist as exc:
        raise NotFoundError(message="School was not found.") from exc
    receipt_id = uuid.uuid4()
    object_key = (
        f"receipts/{school_id}/{receipt_id}/{validated.checksum_sha256[:24]}.{validated.extension}"
    )
    object_store = store or ReceiptObjectStore()
    stored = object_store.put(
        key=object_key,
        content=validated.content,
        content_type=validated.content_type,
        checksum_sha256=validated.checksum_sha256,
    )
    try:
        with transaction.atomic():
            set_school_context(school_id)
            receipt = ReceiptUpload.objects.create(
                id=receipt_id,
                school=school,
                uploaded_by=actor,
                storage_key=stored.key,
                storage_version_id=stored.version_id,
                filename_digest=validated.filename_digest,
                checksum_sha256=stored.checksum_sha256,
                byte_size=len(validated.content),
                content_type=validated.content_type,
            )
            enqueue_outbox(
                topic=RECEIPT_SCAN_TOPIC,
                deduplication_key=str(receipt.id),
                payload={
                    "receipt_id": str(receipt.id),
                    "school_id": str(school_id),
                },
                queue="receipts",
                school_id=school_id,
                aggregate_type="receipt_upload",
                aggregate_id=receipt.id,
                max_attempts=12,
            )
            record_audit_event(
                actor=actor,
                school=school,
                action="receipt.uploaded",
                target_type="receipt_upload",
                target_id=str(receipt.id),
                metadata={
                    "checksum_sha256": receipt.checksum_sha256,
                    "byte_size": receipt.byte_size,
                    "content_type": receipt.content_type,
                },
                request_id=request_id,
                ip_address=ip_address,
            )
    except IntegrityError:
        object_store.delete(stored.key)
        set_school_context(school_id)
        receipt = ReceiptUpload.objects.get(
            school_id=school_id,
            checksum_sha256=validated.checksum_sha256,
        )
        return receipt, False
    except Exception:
        object_store.delete(stored.key)
        raise
    return receipt, True


def read_receipt_content(
    receipt: ReceiptUpload,
    *,
    store: ReceiptObjectStore | None = None,
) -> bytes:
    return (store or ReceiptObjectStore()).read(
        key=receipt.storage_key,
        version_id=receipt.storage_version_id,
        expected_checksum=receipt.checksum_sha256,
        maximum_bytes=payments_config().max_receipt_bytes,
    )


def process_receipt_scan(
    *,
    school_id: UUID,
    receipt_id: UUID,
    store: ReceiptObjectStore | None = None,
    scanner: ClamAVAdapter | None = None,
) -> ReceiptScanEvent:
    set_school_context(school_id)
    try:
        receipt = ReceiptUpload.objects.get(id=receipt_id, school_id=school_id)
    except ReceiptUpload.DoesNotExist as exc:
        raise JobError(
            code="receipt_not_found",
            message="The receipt upload no longer exists.",
            retryable=False,
        ) from exc
    terminal = (
        receipt.scan_history.filter(outcome__in=(ScanOutcome.CLEAN, ScanOutcome.INFECTED))
        .order_by("-created_at")
        .first()
    )
    if terminal is not None:
        return terminal
    with transaction.atomic():
        set_school_context(school_id)
        current = ReceiptUpload.objects.select_for_update().get(id=receipt.id)
        current.status = ReceiptStatus.SCANNING
        current.last_error_code = ""
        current.save(update_fields=["status", "last_error_code", "updated_at"])
    content = read_receipt_content(receipt, store=store)
    try:
        result = (scanner or ClamAVAdapter()).scan(content)
    except Exception as exc:
        with transaction.atomic():
            set_school_context(school_id)
            current = ReceiptUpload.objects.select_for_update().get(id=receipt.id)
            event = ReceiptScanEvent.objects.create(
                school_id=school_id,
                receipt=current,
                outcome=ScanOutcome.ERROR,
                scanner="clamav-instream",
                detail_code=(exc.code[:80] if isinstance(exc, JobError) else "scanner_error"),
            )
            current.status = ReceiptStatus.SCAN_FAILED
            current.last_error_code = event.detail_code
            current.save(update_fields=["status", "last_error_code", "updated_at"])
        raise
    with transaction.atomic():
        set_school_context(school_id)
        current = ReceiptUpload.objects.select_for_update().get(id=receipt.id)
        existing = current.scan_history.filter(
            outcome__in=(ScanOutcome.CLEAN, ScanOutcome.INFECTED)
        ).first()
        if existing is not None:
            return existing
        event = ReceiptScanEvent.objects.create(
            school_id=school_id,
            receipt=current,
            outcome=ScanOutcome.CLEAN if result.clean else ScanOutcome.INFECTED,
            scanner="clamav-instream",
            signature_version=result.signature if not result.clean else "",
            detail_code="malware_detected" if not result.clean else "",
        )
        if result.clean:
            current.status = ReceiptStatus.OCR_PENDING
            current.last_error_code = ""
            enqueue_outbox(
                topic=RECEIPT_OCR_TOPIC,
                deduplication_key=str(current.id),
                payload={
                    "receipt_id": str(current.id),
                    "school_id": str(school_id),
                },
                queue="receipts",
                school_id=school_id,
                aggregate_type="receipt_upload",
                aggregate_id=current.id,
                max_attempts=12,
            )
        else:
            current.status = ReceiptStatus.INFECTED
            current.last_error_code = "malware_detected"
        current.save(update_fields=["status", "last_error_code", "updated_at"])
    return event


def process_receipt_ocr(
    *,
    school_id: UUID,
    receipt_id: UUID,
    store: ReceiptObjectStore | None = None,
    adapter: GoogleVisionAdapter | None = None,
) -> ReceiptOCRSuggestion | None:
    set_school_context(school_id)
    try:
        receipt = ReceiptUpload.objects.get(id=receipt_id, school_id=school_id)
    except ReceiptUpload.DoesNotExist as exc:
        raise JobError(
            code="receipt_not_found",
            message="The receipt upload no longer exists.",
            retryable=False,
        ) from exc
    if not receipt.scan_history.filter(outcome=ScanOutcome.CLEAN).exists():
        raise JobError(
            code="receipt_not_clean",
            message="OCR requires a clean malware scan.",
            retryable=False,
        )
    existing = receipt.ocr_suggestions.order_by("-created_at").first()
    if existing is not None:
        return existing
    content = read_receipt_content(receipt, store=store)
    try:
        annotation = (adapter or GoogleVisionAdapter()).annotate_image(
            content=content,
            features=("DOCUMENT_TEXT_DETECTION",),
            language_hints=("en",),
        )
        extracted = extract_receipt_fields(annotation)
    except Exception as exc:
        with transaction.atomic():
            set_school_context(school_id)
            current = ReceiptUpload.objects.select_for_update().get(id=receipt.id)
            current.status = ReceiptStatus.OCR_FAILED
            current.last_error_code = exc.code[:80] if isinstance(exc, JobError) else "ocr_failed"
            current.save(update_fields=["status", "last_error_code", "updated_at"])
        raise
    with transaction.atomic():
        set_school_context(school_id)
        current = ReceiptUpload.objects.select_for_update().get(id=receipt.id)
        suggestion, _ = ReceiptOCRSuggestion.objects.get_or_create(
            receipt=current,
            response_digest=extracted.response_digest,
            defaults={
                "school_id": school_id,
                "amount_kobo": extracted.amount_kobo,
                "transaction_reference": extracted.transaction_reference,
                "transaction_date": extracted.transaction_date,
                "confidence": extracted.confidence,
                "extracted_fields": extracted.extracted_fields,
                "raw_text_digest": extracted.raw_text_digest,
            },
        )
        current.status = ReceiptStatus.OCR_READY
        current.last_error_code = ""
        current.save(update_fields=["status", "last_error_code", "updated_at"])
    return suggestion


@transaction.atomic
def review_receipt(
    *,
    school_id: UUID,
    receipt_id: UUID,
    decision: str,
    actor: User,
    suggestion_id: UUID | None,
    confirmed_amount_kobo: int | None,
    confirmed_reference: str,
    confirmed_date: Any,
    notes: str,
    request_id: str,
    ip_address: str | None,
) -> ReceiptReview:
    set_school_context(school_id)
    try:
        receipt = (
            ReceiptUpload.objects.select_for_update()
            .select_related("school")
            .get(id=receipt_id, school_id=school_id)
        )
    except ReceiptUpload.DoesNotExist as exc:
        raise NotFoundError(message="Receipt upload was not found.") from exc
    if receipt.status in {ReceiptStatus.REVIEWED, ReceiptStatus.REJECTED}:
        raise ConflictError(message="The receipt has already been reviewed.")
    if decision == ReceiptReviewDecision.ACCEPT:
        if not receipt.scan_history.filter(outcome=ScanOutcome.CLEAN).exists():
            raise ConflictError(
                code="receipt_not_clean",
                message="Only a malware-clean receipt can be accepted.",
            )
        if confirmed_amount_kobo is not None and confirmed_amount_kobo <= 0:
            raise ConflictError(message="Confirmed amount must be positive.")
        if suggestion_id is None or confirmed_amount_kobo is None:
            raise ConflictError(
                code="receipt_confirmation_required",
                message="Accepting a receipt requires its OCR suggestion and confirmed amount.",
            )
    elif any(
        (
            confirmed_amount_kobo is not None,
            bool(confirmed_reference.strip()),
            confirmed_date is not None,
        )
    ):
        raise ConflictError(
            code="rejected_receipt_financial_fields",
            message="A rejected receipt cannot include confirmed financial fields.",
        )
    suggestion: ReceiptOCRSuggestion | None = None
    if suggestion_id is not None:
        try:
            suggestion = ReceiptOCRSuggestion.objects.get(
                id=suggestion_id,
                receipt=receipt,
                school_id=school_id,
            )
        except ReceiptOCRSuggestion.DoesNotExist as exc:
            raise NotFoundError(message="OCR suggestion was not found.") from exc
    review = ReceiptReview.objects.create(
        school_id=school_id,
        receipt=receipt,
        suggestion=suggestion,
        decision=decision,
        confirmed_amount_kobo=confirmed_amount_kobo,
        confirmed_reference=confirmed_reference.strip(),
        confirmed_date=confirmed_date,
        notes=notes.strip(),
        reviewed_by=actor,
    )
    receipt.status = (
        ReceiptStatus.REVIEWED
        if decision == ReceiptReviewDecision.ACCEPT
        else ReceiptStatus.REJECTED
    )
    receipt.last_error_code = ""
    receipt.save(update_fields=["status", "last_error_code", "updated_at"])
    record_audit_event(
        actor=actor,
        school=receipt.school,
        action=f"receipt.{decision}",
        target_type="receipt_review",
        target_id=str(review.id),
        metadata={
            "receipt_id": str(receipt.id),
            "suggestion_id": str(suggestion.id) if suggestion else None,
            "confirmed_amount_kobo": confirmed_amount_kobo,
            "has_confirmed_reference": bool(confirmed_reference.strip()),
            "has_review_notes": bool(notes.strip()),
            "financial_state_changed": False,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return review
