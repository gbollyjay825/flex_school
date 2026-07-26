# ruff: noqa: S101
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import Guardian, Student, StudentGuardianRelationship
from apps.payments.models import (
    AllocationSource,
    Payment,
    PaymentAllocation,
    PaymentSource,
    ReceiptOCRSuggestion,
    ReceiptReview,
    ReceiptReviewDecision,
    ReceiptScanEvent,
    ReceiptStatus,
    ReceiptUpload,
    ReconciliationCase,
    RefundRequest,
    RefundStatus,
    RefundStatusEvent,
    ScanOutcome,
)
from apps.rbac.models import RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)
from tests.payments.factories import issued_invoice_context

pytestmark = pytest.mark.django_db


def _payment(*, school: object, suffix: int, amount_kobo: int = 1_000_000) -> Payment:
    return Payment.objects.create(
        school=school,
        provider_transaction_id=suffix,
        reference=f"FS-FAMILY-{suffix}",
        amount_kobo=amount_kobo,
        paid_at=datetime.now(UTC),
        channel="bank_transfer",
        source=PaymentSource.WEBHOOK,
        response_digest=hashlib.sha256(str(suffix).encode()).hexdigest(),
    )


def test_parent_payment_receipt_refund_and_reconciliation_scope(
    api_client: APIClient,
) -> None:
    bursar = create_user(
        email="family-payments-bursar@example.invalid",
        subject=f"auth0|family-payments-bursar-{uuid4().hex}",
    )
    parent = create_user(
        email="family-payments-parent@example.invalid",
        subject=f"auth0|family-payments-parent-{uuid4().hex}",
    )
    school = create_school(slug=f"family-payments-{uuid4().hex}")
    for user, role in ((bursar, RoleCode.BURSAR), (parent, RoleCode.PARENT)):
        create_membership(user=user, school=school)
        assign_role(user=user, role_code=role, school=school)

    own_student = Student.objects.create(
        school=school,
        student_number="PAY-FAMILY-OWN",
        first_name="Own",
        last_name="Child",
    )
    own_guardian = Guardian.objects.create(
        school=school,
        user=parent,
        full_name="Family Payments Parent",
        email=parent.email,
        normalized_email=parent.email,
    )
    StudentGuardianRelationship.objects.create(
        school=school,
        student=own_student,
        guardian=own_guardian,
        is_billing_contact=True,
    )
    other_student = Student.objects.create(
        school=school,
        student_number="PAY-FAMILY-OTHER",
        first_name="Other",
        last_name="Child",
    )
    other_guardian = Guardian.objects.create(
        school=school,
        full_name="Other Payments Guardian",
        email="other-payments-guardian@example.invalid",
        normalized_email="other-payments-guardian@example.invalid",
    )
    StudentGuardianRelationship.objects.create(
        school=school,
        student=other_student,
        guardian=other_guardian,
        is_billing_contact=True,
    )

    own_invoice = issued_invoice_context(
        school=school,
        user=bursar,
        invoice_number="INV-FAMILY-OWN",
        student_id=own_student.id,
        guardian_id=own_guardian.id,
        guardian_name=own_guardian.full_name,
        guardian_email=own_guardian.normalized_email,
    ).invoice
    other_invoice = issued_invoice_context(
        school=school,
        user=bursar,
        invoice_number="INV-FAMILY-OTHER",
        student_id=other_student.id,
        guardian_id=other_guardian.id,
        guardian_name=other_guardian.full_name,
        guardian_email=other_guardian.normalized_email,
    ).invoice

    own_payment = _payment(school=school, suffix=881001)
    other_payment = _payment(school=school, suffix=881002)
    mixed_payment = _payment(school=school, suffix=881003, amount_kobo=2_000_000)
    own_allocation = PaymentAllocation.objects.create(
        school=school,
        payment=own_payment,
        invoice=own_invoice,
        amount_kobo=own_payment.amount_kobo,
        source=AllocationSource.CHECKOUT,
        created_by=bursar,
    )
    PaymentAllocation.objects.create(
        school=school,
        payment=other_payment,
        invoice=other_invoice,
        amount_kobo=other_payment.amount_kobo,
        source=AllocationSource.CHECKOUT,
        created_by=bursar,
    )
    PaymentAllocation.objects.create(
        school=school,
        payment=mixed_payment,
        invoice=own_invoice,
        amount_kobo=1_000_000,
        source=AllocationSource.MANUAL,
        created_by=bursar,
    )
    PaymentAllocation.objects.create(
        school=school,
        payment=mixed_payment,
        invoice=other_invoice,
        amount_kobo=1_000_000,
        source=AllocationSource.MANUAL,
        created_by=bursar,
    )

    own_refund = RefundRequest.objects.create(
        school=school,
        payment=own_payment,
        amount_kobo=100_000,
        reason="Verified duplicate transfer",
        operation_reference=f"refund-{uuid4().hex}",
        idempotency_key_digest=hashlib.sha256(b"own-refund").hexdigest(),
        requested_by=bursar,
    )
    RefundStatusEvent.objects.create(
        school=school,
        refund_request=own_refund,
        status=RefundStatus.PROCESSED,
        provider_refund_id=991001,
        provider_event_id="refund.processed:991001",
        effective_at=timezone.now(),
    )
    other_refund = RefundRequest.objects.create(
        school=school,
        payment=other_payment,
        amount_kobo=100_000,
        reason="Other family's refund",
        operation_reference=f"refund-{uuid4().hex}",
        idempotency_key_digest=hashlib.sha256(b"other-refund").hexdigest(),
        requested_by=bursar,
    )

    own_receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=bursar,
        storage_key=f"receipts/{school.id}/{uuid4()}/own.png",
        filename_digest="a" * 64,
        checksum_sha256="b" * 64,
        byte_size=256,
        content_type="image/png",
        status=ReceiptStatus.REVIEWED,
    )
    ReceiptScanEvent.objects.create(
        school=school,
        receipt=own_receipt,
        outcome=ScanOutcome.CLEAN,
        scanner="clamav-instream",
    )
    own_suggestion = ReceiptOCRSuggestion.objects.create(
        school=school,
        receipt=own_receipt,
        amount_kobo=own_payment.amount_kobo,
        transaction_reference=own_payment.reference,
        confidence=0.99,
        extracted_fields={
            "transaction_reference": own_payment.reference,
            "bank_account_number": "0123456789",
        },
        raw_text_digest="c" * 64,
        response_digest="d" * 64,
    )
    ReceiptReview.objects.create(
        school=school,
        receipt=own_receipt,
        suggestion=own_suggestion,
        decision=ReceiptReviewDecision.ACCEPT,
        confirmed_amount_kobo=own_payment.amount_kobo,
        confirmed_reference=own_payment.reference,
        notes="Internal bank review notes",
        reviewed_by=bursar,
    )
    other_receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=bursar,
        storage_key=f"receipts/{school.id}/{uuid4()}/other.png",
        filename_digest="e" * 64,
        checksum_sha256="f" * 64,
        byte_size=256,
        content_type="image/png",
        status=ReceiptStatus.REVIEWED,
    )
    ReceiptReview.objects.create(
        school=school,
        receipt=other_receipt,
        decision=ReceiptReviewDecision.ACCEPT,
        confirmed_amount_kobo=other_payment.amount_kobo,
        confirmed_reference=other_payment.reference,
        reviewed_by=bursar,
    )
    mixed_receipt = ReceiptUpload.objects.create(
        school=school,
        uploaded_by=bursar,
        storage_key=f"receipts/{school.id}/{uuid4()}/mixed.png",
        filename_digest="1" * 64,
        checksum_sha256="2" * 64,
        byte_size=256,
        content_type="image/png",
        status=ReceiptStatus.REVIEWED,
    )
    for reference in (own_payment.reference, other_payment.reference):
        ReceiptReview.objects.create(
            school=school,
            receipt=mixed_receipt,
            decision=ReceiptReviewDecision.ACCEPT,
            confirmed_amount_kobo=100_000,
            confirmed_reference=reference,
            reviewed_by=bursar,
        )

    own_case = ReconciliationCase.objects.create(
        school=school,
        payment=own_payment,
        reason_code="manual_review",
        amount_kobo=own_payment.amount_kobo,
        detail="Internal provider reconciliation detail",
    )
    other_case = ReconciliationCase.objects.create(
        school=school,
        payment=other_payment,
        reason_code="manual_review",
        amount_kobo=other_payment.amount_kobo,
        detail="Other family detail",
    )

    authenticate(api_client, parent)
    base = f"/api/v1/schools/{school.id}"

    payments = api_client.get(f"{base}/payments")
    assert payments.status_code == 200
    assert [item["id"] for item in payments.json()["items"]] == [str(own_payment.id)]
    own_detail = api_client.get(f"{base}/payments/{own_payment.id}")
    assert own_detail.status_code == 200
    assert [item["id"] for item in own_detail.json()["allocations"]] == [str(own_allocation.id)]
    assert own_detail.json()["allocations"][0]["created_by_id"] is None
    assert api_client.get(f"{base}/payments/{other_payment.id}").status_code == 404
    assert api_client.get(f"{base}/payments/{mixed_payment.id}").status_code == 404

    refunds = api_client.get(f"{base}/payments/{own_payment.id}/refunds")
    assert refunds.status_code == 200
    assert set(refunds.json()) == {"items", "next_cursor", "has_more"}
    assert [item["id"] for item in refunds.json()["items"]] == [str(own_refund.id)]
    assert refunds.json()["items"][0]["operation_reference"] == ""
    assert refunds.json()["items"][0]["requested_by_id"] is None
    assert refunds.json()["items"][0]["provider_refund_id"] is None
    assert api_client.get(f"{base}/payments/{other_payment.id}/refunds").status_code == 404

    receipts = api_client.get(f"{base}/receipts")
    assert receipts.status_code == 200
    assert [item["id"] for item in receipts.json()["items"]] == [str(own_receipt.id)]
    receipt_detail = api_client.get(f"{base}/receipts/{own_receipt.id}")
    assert receipt_detail.status_code == 200
    family_ocr = receipt_detail.json()["ocr_suggestions"][0]
    assert family_ocr["amount_kobo"] is None
    assert family_ocr["transaction_reference"] == ""
    assert family_ocr["transaction_date"] is None
    assert family_ocr["confidence"] is None
    assert family_ocr["extracted_fields"] == {}
    family_review = receipt_detail.json()["reviews"][0]
    assert family_review["confirmed_reference"] == ""
    assert family_review["notes"] == ""
    assert family_review["reviewed_by_id"] is None
    assert api_client.get(f"{base}/receipts/{other_receipt.id}").status_code == 404
    assert api_client.get(f"{base}/receipts/{mixed_receipt.id}").status_code == 404

    cases = api_client.get(f"{base}/reconciliation-cases")
    assert cases.status_code == 200
    assert [item["id"] for item in cases.json()["items"]] == [str(own_case.id)]
    assert cases.json()["items"][0]["detail"] == ""
    assert cases.json()["items"][0]["decisions"] == []
    assert str(other_case.id) not in str(cases.json())

    denied_refund = api_client.post(
        f"{base}/payments/{own_payment.id}/refunds",
        {"amount_kobo": 100, "reason": "Parents cannot request refunds"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"parent-refund-{uuid4()}",
    )
    assert denied_refund.status_code == 403
    denied_reversal = api_client.post(
        f"{base}/payment-allocations/{own_allocation.id}/reversals",
        {"amount_kobo": 100, "reason": "Parents cannot reverse allocations"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"parent-reversal-{uuid4()}",
    )
    assert denied_reversal.status_code == 403
    denied_upload = api_client.post(
        f"{base}/receipts",
        {},
        format="multipart",
        HTTP_IDEMPOTENCY_KEY=f"parent-receipt-{uuid4()}",
    )
    assert denied_upload.status_code == 403
    denied_review = api_client.post(
        f"{base}/receipts/{own_receipt.id}/reviews",
        {"decision": "reject", "notes": "Parents cannot review receipts"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"parent-review-{uuid4()}",
    )
    assert denied_review.status_code == 403
    denied_decision = api_client.post(
        f"{base}/reconciliation-cases/{own_case.id}/decisions",
        {"kind": "close", "reason": "Parents cannot reconcile"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"parent-reconcile-{uuid4()}",
    )
    assert denied_decision.status_code == 403

    authenticate(api_client, bursar)
    bursar_payments = api_client.get(f"{base}/payments")
    assert {item["id"] for item in bursar_payments.json()["items"]} == {
        str(own_payment.id),
        str(other_payment.id),
        str(mixed_payment.id),
    }
    bursar_receipt = api_client.get(f"{base}/receipts/{own_receipt.id}")
    assert (
        bursar_receipt.json()["ocr_suggestions"][0]["extracted_fields"]["bank_account_number"]
        == "0123456789"
    )
    assert bursar_receipt.json()["reviews"][0]["notes"] == "Internal bank review notes"
    bursar_refunds = api_client.get(f"{base}/payments/{own_payment.id}/refunds")
    assert bursar_refunds.json()["items"][0]["operation_reference"] == (
        own_refund.operation_reference
    )
    assert bursar_refunds.json()["items"][0]["requested_by_id"] == str(bursar.id)
    assert bursar_refunds.json()["items"][0]["provider_refund_id"] == 991001
    assert RefundRequest.objects.filter(id=other_refund.id).exists()


def test_teacher_cannot_use_payment_read_permissions(
    api_client: APIClient,
) -> None:
    teacher = create_user(
        email="payments-teacher@example.invalid",
        subject=f"auth0|payments-teacher-{uuid4().hex}",
    )
    school = create_school(slug=f"payments-teacher-{uuid4().hex}")
    create_membership(user=teacher, school=school)
    assign_role(user=teacher, role_code=RoleCode.TEACHER, school=school)
    authenticate(api_client, teacher)
    base = f"/api/v1/schools/{school.id}"

    assert api_client.get(f"{base}/payments").status_code == 403
    assert api_client.get(f"{base}/receipts").status_code == 403
    assert api_client.get(f"{base}/reconciliation-cases").status_code == 403
