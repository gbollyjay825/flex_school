from __future__ import annotations

from uuid import UUID

from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.billing.access import (
    FinanceAccessScope,
    family_student_ids,
    finance_access_scope,
)
from apps.identity.models import User
from apps.payments.models import (
    CheckoutSession,
    Payment,
    PaymentAllocation,
    ReceiptReview,
    ReceiptReviewDecision,
    ReceiptUpload,
    ReconciliationCase,
    RefundRequest,
)


def visible_payments(
    user: User,
    school_id: UUID,
    queryset: QuerySet[Payment] | None = None,
) -> QuerySet[Payment]:
    resolved = queryset if queryset is not None else Payment.objects.filter(school_id=school_id)
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope != FinanceAccessScope.FAMILY:
        return resolved.none()

    student_ids = family_student_ids(user, school_id).values("student_id")
    family_checkouts = CheckoutSession.objects.filter(
        school_id=school_id,
        reference=OuterRef("reference"),
        invoice__student_id__in=student_ids,
    )
    family_allocations = PaymentAllocation.objects.filter(
        school_id=school_id,
        payment_id=OuterRef("id"),
        invoice__student_id__in=student_ids,
    )
    other_family_allocations = PaymentAllocation.objects.filter(
        school_id=school_id,
        payment_id=OuterRef("id"),
    ).exclude(invoice__student_id__in=student_ids)
    return (
        resolved.annotate(
            _has_family_checkout=Exists(family_checkouts),
            _has_family_allocation=Exists(family_allocations),
            _has_other_family_allocation=Exists(other_family_allocations),
        )
        .filter(
            _has_other_family_allocation=False,
        )
        .filter(Q(_has_family_checkout=True) | Q(_has_family_allocation=True))
    )


def visible_payment_allocations(
    user: User,
    school_id: UUID,
    queryset: QuerySet[PaymentAllocation] | None = None,
) -> QuerySet[PaymentAllocation]:
    resolved = (
        queryset if queryset is not None else PaymentAllocation.objects.filter(school_id=school_id)
    )
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        return resolved.filter(
            invoice__student_id__in=family_student_ids(user, school_id).values("student_id")
        )
    return resolved.none()


def visible_refund_requests(
    user: User,
    school_id: UUID,
    queryset: QuerySet[RefundRequest] | None = None,
) -> QuerySet[RefundRequest]:
    resolved = (
        queryset if queryset is not None else RefundRequest.objects.filter(school_id=school_id)
    )
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        return resolved.filter(payment_id__in=visible_payments(user, school_id).values("id"))
    return resolved.none()


def visible_receipts(
    user: User,
    school_id: UUID,
    queryset: QuerySet[ReceiptUpload] | None = None,
) -> QuerySet[ReceiptUpload]:
    resolved = (
        queryset if queryset is not None else ReceiptUpload.objects.filter(school_id=school_id)
    )
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        payment_references = visible_payments(user, school_id).values("reference")
        family_reviews = ReceiptReview.objects.filter(
            school_id=school_id,
            receipt_id=OuterRef("id"),
            decision=ReceiptReviewDecision.ACCEPT,
            confirmed_reference__in=payment_references,
        )
        other_family_reviews = ReceiptReview.objects.filter(
            school_id=school_id,
            receipt_id=OuterRef("id"),
            decision=ReceiptReviewDecision.ACCEPT,
        ).exclude(confirmed_reference__in=payment_references)
        return resolved.annotate(
            _has_family_review=Exists(family_reviews),
            _has_other_family_review=Exists(other_family_reviews),
        ).filter(
            _has_family_review=True,
            _has_other_family_review=False,
        )
    return resolved.none()


def visible_reconciliation_cases(
    user: User,
    school_id: UUID,
    queryset: QuerySet[ReconciliationCase] | None = None,
) -> QuerySet[ReconciliationCase]:
    resolved = (
        queryset if queryset is not None else ReconciliationCase.objects.filter(school_id=school_id)
    )
    scope = finance_access_scope(user, school_id)
    if scope == FinanceAccessScope.UNSCOPED:
        return resolved
    if scope == FinanceAccessScope.FAMILY:
        return resolved.filter(payment_id__in=visible_payments(user, school_id).values("id"))
    return resolved.none()
