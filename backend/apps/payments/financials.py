from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceState, InvoiceStateEvent
from apps.billing.projections import projected_invoice_state
from apps.core.errors import ConflictError, NotFoundError
from apps.core.tenant import set_school_context
from apps.identity.models import User
from apps.payments.models import (
    AllocationSource,
    Payment,
    PaymentAllocation,
    PaymentAllocationReversal,
    PaymentReversal,
    ReconciliationCase,
    ReconciliationCaseStatus,
    ReconciliationDecision,
    ReconciliationDecisionKind,
)
from apps.rbac.services import record_audit_event


@dataclass(frozen=True)
class PaymentCapacity:
    amount_kobo: int
    reversed_kobo: int
    allocated_kobo: int
    available_kobo: int


def payment_capacity(payment: Payment) -> PaymentCapacity:
    allocated = int(
        PaymentAllocation.objects.filter(payment=payment).aggregate(
            total=Coalesce(Sum("amount_kobo"), 0)
        )["total"]
    )
    allocation_reversals = int(
        PaymentAllocationReversal.objects.filter(
            allocation__payment=payment,
        ).aggregate(total=Coalesce(Sum("amount_kobo"), 0))["total"]
    )
    provider_reversals = int(
        PaymentReversal.objects.filter(payment=payment).aggregate(
            total=Coalesce(Sum("amount_kobo"), 0)
        )["total"]
    )
    active_allocated = allocated - allocation_reversals
    available = payment.amount_kobo - provider_reversals - active_allocated
    return PaymentCapacity(
        amount_kobo=payment.amount_kobo,
        reversed_kobo=provider_reversals,
        allocated_kobo=active_allocated,
        available_kobo=available,
    )


def allocation_active_amount(allocation: PaymentAllocation) -> int:
    reversed_amount = int(
        PaymentAllocationReversal.objects.filter(allocation=allocation).aggregate(
            total=Coalesce(Sum("amount_kobo"), 0)
        )["total"]
    )
    return allocation.amount_kobo - reversed_amount


def _invoice_state(invoice: Invoice) -> str:
    state, _reason = projected_invoice_state(invoice)
    return state


def _save_invoice_projection(
    *,
    invoice: Invoice,
    paid_amount_kobo: int,
    reason: str,
    actor: User | None,
) -> None:
    previous_state = invoice.state
    invoice.paid_amount_kobo = paid_amount_kobo
    invoice.balance_kobo = invoice.total_amount_kobo - paid_amount_kobo
    invoice.state = _invoice_state(invoice)
    invoice.save(
        update_fields=[
            "paid_amount_kobo",
            "balance_kobo",
            "state",
            "updated_at",
        ]
    )
    if previous_state != invoice.state:
        InvoiceStateEvent.objects.create(
            school_id=invoice.school_id,
            invoice=invoice,
            previous_state=previous_state,
            current_state=invoice.state,
            reason=reason,
            actor=actor,
        )


@transaction.atomic
def allocate_payment(
    *,
    school_id: UUID,
    payment_id: UUID,
    invoice_id: UUID,
    amount_kobo: int,
    source: str,
    actor: User | None = None,
    reconciliation_case_id: UUID | None = None,
    idempotency_key_digest: str = "",
    audit_request_id: str = "",
    audit_ip_address: str | None = None,
) -> PaymentAllocation:
    if amount_kobo <= 0:
        raise ConflictError(
            code="invalid_allocation_amount",
            message="Allocation amount must be positive.",
        )
    set_school_context(school_id)
    try:
        payment = (
            Payment.objects.select_for_update()
            .select_related("school")
            .get(
                id=payment_id,
                school_id=school_id,
            )
        )
    except Payment.DoesNotExist as exc:
        raise NotFoundError(message="Payment was not found.") from exc
    try:
        invoice = Invoice.objects.select_for_update().get(
            id=invoice_id,
            school_id=school_id,
        )
    except Invoice.DoesNotExist as exc:
        raise NotFoundError(message="Invoice was not found.") from exc
    if invoice.state in {InvoiceState.DRAFT, InvoiceState.VOID}:
        raise ConflictError(message="The invoice cannot receive payments.")
    reconciliation_case: ReconciliationCase | None = None
    if reconciliation_case_id is not None:
        try:
            reconciliation_case = ReconciliationCase.objects.select_for_update().get(
                id=reconciliation_case_id,
                school_id=school_id,
                payment=payment,
            )
        except ReconciliationCase.DoesNotExist as exc:
            raise NotFoundError(message="Reconciliation case was not found.") from exc
        if reconciliation_case.status == ReconciliationCaseStatus.RESOLVED:
            raise ConflictError(message="The reconciliation case is already resolved.")
    capacity = payment_capacity(payment)
    if capacity.available_kobo < amount_kobo:
        raise ConflictError(
            code="payment_allocation_exceeded",
            message="The allocation exceeds the unallocated payment amount.",
            details={"available_kobo": capacity.available_kobo},
        )
    if invoice.balance_kobo < amount_kobo:
        raise ConflictError(
            code="invoice_overpayment",
            message="The allocation exceeds the invoice balance.",
            details={"balance_kobo": invoice.balance_kobo},
        )
    allocation = PaymentAllocation.objects.create(
        school_id=school_id,
        payment=payment,
        invoice=invoice,
        reconciliation_case=reconciliation_case,
        amount_kobo=amount_kobo,
        source=source,
        created_by=actor,
        idempotency_key_digest=idempotency_key_digest,
    )
    _save_invoice_projection(
        invoice=invoice,
        paid_amount_kobo=invoice.paid_amount_kobo + amount_kobo,
        reason="Payment allocation changed the invoice balance",
        actor=actor,
    )
    if actor is not None:
        record_audit_event(
            actor=actor,
            school=payment.school,
            action="payment.allocated",
            target_type="payment_allocation",
            target_id=str(allocation.id),
            metadata={
                "payment_id": str(payment.id),
                "invoice_id": str(invoice.id),
                "amount_kobo": amount_kobo,
                "source": source,
            },
            request_id=audit_request_id,
            ip_address=audit_ip_address,
        )
    return allocation


@transaction.atomic
def reverse_allocation(
    *,
    school_id: UUID,
    allocation_id: UUID,
    amount_kobo: int,
    reason: str,
    source: str,
    actor: User | None = None,
    provider_event_id: str = "",
    audit_request_id: str = "",
    audit_ip_address: str | None = None,
) -> PaymentAllocationReversal:
    if amount_kobo <= 0:
        raise ConflictError(
            code="invalid_reversal_amount",
            message="Reversal amount must be positive.",
        )
    clean_reason = reason.strip()
    if len(clean_reason) < 5:
        raise ConflictError(
            code="reversal_reason_required",
            message="A reversal reason of at least five characters is required.",
        )
    set_school_context(school_id)
    try:
        allocation = (
            PaymentAllocation.objects.select_for_update()
            .select_related("payment__school")
            .get(id=allocation_id, school_id=school_id)
        )
    except PaymentAllocation.DoesNotExist as exc:
        raise NotFoundError(message="Payment allocation was not found.") from exc
    Payment.objects.select_for_update().get(id=allocation.payment_id)
    invoice = Invoice.objects.select_for_update().get(
        id=allocation.invoice_id,
        school_id=school_id,
    )
    active_amount = allocation_active_amount(allocation)
    if amount_kobo > active_amount:
        raise ConflictError(
            code="allocation_reversal_exceeded",
            message="The reversal exceeds the active allocation.",
            details={"available_kobo": active_amount},
        )
    reversal = PaymentAllocationReversal.objects.create(
        school_id=school_id,
        allocation=allocation,
        amount_kobo=amount_kobo,
        reason=clean_reason,
        source=source,
        created_by=actor,
        provider_event_id=provider_event_id,
    )
    _save_invoice_projection(
        invoice=invoice,
        paid_amount_kobo=invoice.paid_amount_kobo - amount_kobo,
        reason=clean_reason,
        actor=actor,
    )
    if actor is not None:
        record_audit_event(
            actor=actor,
            school=allocation.payment.school,
            action="payment.allocation_reversed",
            target_type="payment_allocation_reversal",
            target_id=str(reversal.id),
            metadata={
                "allocation_id": str(allocation.id),
                "invoice_id": str(invoice.id),
                "amount_kobo": amount_kobo,
                "reason": clean_reason,
            },
            request_id=audit_request_id,
            ip_address=audit_ip_address,
        )
    return reversal


@transaction.atomic
def apply_payment_reversal(
    *,
    school_id: UUID,
    payment_id: UUID,
    amount_kobo: int,
    reason: str,
    provider_event_id: str,
    effective_at: Any,
) -> tuple[PaymentReversal, bool]:
    set_school_context(school_id)
    existing = PaymentReversal.objects.filter(provider_event_id=provider_event_id).first()
    if existing is not None:
        if (
            existing.school_id != school_id
            or existing.payment_id != payment_id
            or existing.amount_kobo != amount_kobo
        ):
            raise ConflictError(
                code="provider_event_conflict",
                message="The provider reversal event conflicts with existing history.",
            )
        return existing, False
    try:
        payment = Payment.objects.select_for_update().get(
            id=payment_id,
            school_id=school_id,
        )
    except Payment.DoesNotExist as exc:
        raise NotFoundError(message="Payment was not found.") from exc
    capacity = payment_capacity(payment)
    if amount_kobo <= 0 or amount_kobo > payment.amount_kobo - capacity.reversed_kobo:
        raise ConflictError(
            code="payment_reversal_exceeded",
            message="The provider reversal exceeds the remaining payment.",
        )
    reversal = PaymentReversal.objects.create(
        school_id=school_id,
        payment=payment,
        amount_kobo=amount_kobo,
        reason=reason[:500],
        provider_event_id=provider_event_id,
        effective_at=effective_at,
    )
    remaining_to_unallocate = max(0, amount_kobo - capacity.available_kobo)
    if remaining_to_unallocate:
        allocations = list(
            PaymentAllocation.objects.select_for_update()
            .filter(payment=payment)
            .order_by("-created_at", "-id")
        )
        for allocation in allocations:
            if remaining_to_unallocate <= 0:
                break
            active_amount = allocation_active_amount(allocation)
            if active_amount <= 0:
                continue
            reversal_amount = min(active_amount, remaining_to_unallocate)
            reverse_allocation(
                school_id=school_id,
                allocation_id=allocation.id,
                amount_kobo=reversal_amount,
                reason=reason,
                source=AllocationSource.REVERSAL,
                provider_event_id=provider_event_id,
            )
            remaining_to_unallocate -= reversal_amount
    return reversal, True


@transaction.atomic
def create_reconciliation_case(
    *,
    school_id: UUID,
    payment: Payment,
    reason_code: str,
    amount_kobo: int,
    detail: str,
) -> ReconciliationCase:
    set_school_context(school_id)
    Payment.objects.select_for_update().get(id=payment.id, school_id=school_id)
    existing = ReconciliationCase.objects.filter(
        payment=payment,
        reason_code=reason_code,
        status__in=(
            ReconciliationCaseStatus.OPEN,
            ReconciliationCaseStatus.PARTIALLY_RESOLVED,
            ReconciliationCaseStatus.ESCALATED,
        ),
    ).first()
    if existing is not None:
        return existing
    return ReconciliationCase.objects.create(
        school_id=school_id,
        payment=payment,
        reason_code=reason_code,
        amount_kobo=amount_kobo,
        detail=detail[:500],
    )


@transaction.atomic
def manually_match_case(
    *,
    school_id: UUID,
    case_id: UUID,
    invoice_id: UUID,
    amount_kobo: int,
    reason: str,
    actor: User,
    idempotency_key_digest: str,
    request_id: str,
    ip_address: str | None,
) -> ReconciliationDecision:
    set_school_context(school_id)
    try:
        case = (
            ReconciliationCase.objects.select_for_update()
            .select_related("payment__school")
            .get(id=case_id, school_id=school_id)
        )
    except ReconciliationCase.DoesNotExist as exc:
        raise NotFoundError(message="Reconciliation case was not found.") from exc
    existing = ReconciliationDecision.objects.filter(
        reconciliation_case=case,
        idempotency_key_digest=idempotency_key_digest,
    ).first()
    if existing is not None:
        return existing
    allocation = allocate_payment(
        school_id=school_id,
        payment_id=case.payment_id,
        invoice_id=invoice_id,
        amount_kobo=amount_kobo,
        source=AllocationSource.MANUAL,
        actor=actor,
        reconciliation_case_id=case.id,
        idempotency_key_digest=idempotency_key_digest,
        audit_request_id=request_id,
        audit_ip_address=ip_address,
    )
    remaining = payment_capacity(case.payment).available_kobo
    case.status = (
        ReconciliationCaseStatus.RESOLVED
        if remaining == 0
        else ReconciliationCaseStatus.PARTIALLY_RESOLVED
    )
    case.resolved_at = timezone.now() if remaining == 0 else None
    case.save(update_fields=["status", "resolved_at", "updated_at"])
    decision = ReconciliationDecision.objects.create(
        school_id=school_id,
        reconciliation_case=case,
        kind=ReconciliationDecisionKind.MATCH,
        invoice_id=invoice_id,
        allocation=allocation,
        amount_kobo=amount_kobo,
        reason=reason.strip(),
        decided_by=actor,
        idempotency_key_digest=idempotency_key_digest,
    )
    record_audit_event(
        actor=actor,
        school=case.payment.school,
        action="reconciliation_case.matched",
        target_type="reconciliation_decision",
        target_id=str(decision.id),
        metadata={
            "case_id": str(case.id),
            "payment_id": str(case.payment_id),
            "invoice_id": str(invoice_id),
            "amount_kobo": amount_kobo,
            "reason": reason.strip(),
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    return decision


@transaction.atomic
def close_reconciliation_case(
    *,
    school_id: UUID,
    case_id: UUID,
    kind: str,
    reason: str,
    actor: User,
    idempotency_key_digest: str,
    request_id: str,
    ip_address: str | None,
) -> ReconciliationDecision:
    set_school_context(school_id)
    try:
        case = (
            ReconciliationCase.objects.select_for_update()
            .select_related("payment__school")
            .get(id=case_id, school_id=school_id)
        )
    except ReconciliationCase.DoesNotExist as exc:
        raise NotFoundError(message="Reconciliation case was not found.") from exc
    existing = ReconciliationDecision.objects.filter(
        reconciliation_case=case,
        idempotency_key_digest=idempotency_key_digest,
    ).first()
    if existing is not None:
        return existing
    if kind not in {
        ReconciliationDecisionKind.CLOSE,
        ReconciliationDecisionKind.ESCALATE,
    }:
        raise ConflictError(message="Unsupported reconciliation decision.")
    case.status = (
        ReconciliationCaseStatus.RESOLVED
        if kind == ReconciliationDecisionKind.CLOSE
        else ReconciliationCaseStatus.ESCALATED
    )
    case.resolved_at = timezone.now() if kind == ReconciliationDecisionKind.CLOSE else None
    case.save(update_fields=["status", "resolved_at", "updated_at"])
    decision = ReconciliationDecision.objects.create(
        school_id=school_id,
        reconciliation_case=case,
        kind=kind,
        reason=reason.strip(),
        decided_by=actor,
        idempotency_key_digest=idempotency_key_digest,
    )
    record_audit_event(
        actor=actor,
        school=case.payment.school,
        action=f"reconciliation_case.{kind}",
        target_type="reconciliation_decision",
        target_id=str(decision.id),
        metadata={"case_id": str(case.id), "reason": reason.strip()},
        request_id=request_id,
        ip_address=ip_address,
    )
    return decision
