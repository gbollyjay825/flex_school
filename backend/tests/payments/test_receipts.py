from __future__ import annotations

import uuid
from datetime import date

import pytest

from apps.core.errors import ConflictError, UnprocessableEntityError
from apps.payments.models import (
    ReceiptOCRSuggestion,
    ReceiptReviewDecision,
    ReceiptScanEvent,
    ReceiptStatus,
    ReceiptUpload,
    ScanOutcome,
)
from apps.payments.ocr import extract_receipt_fields
from apps.payments.receipt_validation import validate_receipt_upload
from apps.payments.receipts import review_receipt
from tests.conftest import create_school, create_user
from tests.payments.factories import issued_invoice_context

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"receipt-image"


def test_ocr_parses_ungrouped_amount_without_truncation() -> None:
    extracted = extract_receipt_fields(
        {
            "fullTextAnnotation": {
                "text": (
                    "Payment receipt\nAmount: NGN 50000.00\nReference: TXN-ABC-123\nDate 26/07/2026"
                )
            }
        }
    )
    assert extracted.amount_kobo == 5_000_000
    assert extracted.transaction_reference == "TXN-ABC-123"
    assert extracted.transaction_date == date(2026, 7, 26)


def test_upload_validation_rejects_pdf_and_mismatched_magic() -> None:
    with pytest.raises(UnprocessableEntityError, match="not supported"):
        validate_receipt_upload(
            content=b"%PDF-1.7\n%%EOF",
            declared_content_type="application/pdf",
            original_filename="receipt.pdf",
            maximum_bytes=10_000,
        )
    with pytest.raises(UnprocessableEntityError, match="does not match"):
        validate_receipt_upload(
            content=PNG_BYTES,
            declared_content_type="image/jpeg",
            original_filename="receipt.jpg",
            maximum_bytes=10_000,
        )


@pytest.mark.django_db
def test_receipt_accept_requires_suggestion_and_never_changes_invoice_balance() -> None:
    user = create_user(email="reviewer@example.invalid", subject="auth0|reviewer")
    school = create_school(slug="review")
    context = issued_invoice_context(school=school, user=user, amount_kobo=2_000_000)
    receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=user,
        storage_key=f"receipts/{school.id}/{uuid.uuid4()}/receipt.png",
        filename_digest="a" * 64,
        checksum_sha256="b" * 64,
        byte_size=len(PNG_BYTES),
        content_type="image/png",
        status=ReceiptStatus.OCR_READY,
    )
    ReceiptScanEvent.objects.create(
        school=school,
        receipt=receipt,
        outcome=ScanOutcome.CLEAN,
        scanner="clamav-instream",
    )
    suggestion = ReceiptOCRSuggestion.objects.create(
        school=school,
        receipt=receipt,
        amount_kobo=2_000_000,
        transaction_reference="BANK-REF-001",
        transaction_date=date(2026, 7, 26),
        confidence=1.0,
        extracted_fields={"amount_kobo": 2_000_000},
        raw_text_digest="c" * 64,
        response_digest="d" * 64,
    )

    with pytest.raises(ConflictError, match="requires its OCR suggestion"):
        review_receipt(
            school_id=school.id,
            receipt_id=receipt.id,
            decision=ReceiptReviewDecision.ACCEPT,
            actor=user,
            suggestion_id=None,
            confirmed_amount_kobo=None,
            confirmed_reference="",
            confirmed_date=None,
            notes="Checked",
            request_id="review-missing",
            ip_address=None,
        )

    review = review_receipt(
        school_id=school.id,
        receipt_id=receipt.id,
        decision=ReceiptReviewDecision.ACCEPT,
        actor=user,
        suggestion_id=suggestion.id,
        confirmed_amount_kobo=2_000_000,
        confirmed_reference="BANK-REF-001",
        confirmed_date=date(2026, 7, 26),
        notes="Matched the uploaded bank receipt",
        request_id="review-accepted",
        ip_address=None,
    )
    assert review.decision == ReceiptReviewDecision.ACCEPT
    context.invoice.refresh_from_db()
    assert context.invoice.paid_amount_kobo == 0
    assert context.invoice.balance_kobo == 2_000_000


@pytest.mark.django_db
def test_reject_refuses_confirmed_financial_fields() -> None:
    user = create_user(email="reject@example.invalid", subject="auth0|reject")
    school = create_school(slug="reject")
    receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=user,
        storage_key=f"receipts/{school.id}/{uuid.uuid4()}/receipt.png",
        filename_digest="e" * 64,
        checksum_sha256="f" * 64,
        byte_size=len(PNG_BYTES),
        content_type="image/png",
        status=ReceiptStatus.OCR_FAILED,
    )
    with pytest.raises(ConflictError, match="cannot include confirmed"):
        review_receipt(
            school_id=school.id,
            receipt_id=receipt.id,
            decision=ReceiptReviewDecision.REJECT,
            actor=user,
            suggestion_id=None,
            confirmed_amount_kobo=1,
            confirmed_reference="BANK",
            confirmed_date=None,
            notes="Invalid",
            request_id="review-reject",
            ip_address=None,
        )
