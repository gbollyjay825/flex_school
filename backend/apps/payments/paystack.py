from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceState, PublicLinkAccessOutcome, PublicPaymentLink
from apps.billing.services import resolve_public_payment_link
from apps.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.models import School, SettlementReadiness
from apps.jobs.errors import JobError
from apps.jobs.providers.paystack import PaystackAdapter, PaystackSubaccount
from apps.jobs.services import enqueue_outbox
from apps.payments.config import validate_checkout_configuration
from apps.payments.financials import (
    allocate_payment,
    create_reconciliation_case,
    payment_capacity,
)
from apps.payments.idempotency import key_digest
from apps.payments.models import (
    AllocationSource,
    CheckoutSession,
    CheckoutStatus,
    CheckoutStatusEvent,
    Payment,
    PaymentSource,
    ReconciliationCase,
    SchoolPaymentAccount,
    SubaccountReadinessSnapshot,
)
from apps.payments.topics import CHECKOUT_VERIFY_TOPIC, PAYMENT_RECEIPT_GENERATE_TOPIC

PAYSTACK_CHECKOUT_HOSTS = frozenset({"checkout.paystack.com"})


@dataclass(frozen=True)
class CheckoutResult:
    checkout: CheckoutSession
    created: bool


@dataclass(frozen=True)
class PaymentProcessingResult:
    payment: Payment
    created: bool
    allocated_kobo: int
    reconciliation_case_created: bool


def canonical_digest(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        dict(value),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _string(value: Any, *, field: str, maximum: int = 255, required: bool = True) -> str:
    if not isinstance(value, str):
        if required:
            raise JobError(
                code="paystack_invalid_transaction",
                message=f"Paystack transaction {field} is invalid.",
                retryable=False,
            )
        return ""
    clean = value.strip()
    if (required and not clean) or len(clean) > maximum:
        raise JobError(
            code="paystack_invalid_transaction",
            message=f"Paystack transaction {field} is invalid.",
            retryable=False,
        )
    return clean


def _integer(value: Any, *, field: str, minimum: int = 1) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise JobError(
            code="paystack_invalid_transaction",
            message=f"Paystack transaction {field} is invalid.",
            retryable=False,
        )
    return value


def provider_datetime(value: Any, *, field: str) -> datetime:
    text = _string(value, field=field, maximum=80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise JobError(
            code="paystack_invalid_timestamp",
            message=f"Paystack {field} is invalid.",
            retryable=False,
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise JobError(
            code="paystack_invalid_timestamp",
            message=f"Paystack {field} must include a timezone.",
            retryable=False,
        )
    return parsed


def _subaccount_code(data: Mapping[str, Any]) -> str:
    value = data.get("subaccount")
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        code = value.get("subaccount_code")
        return code.strip() if isinstance(code, str) else ""
    return ""


def _customer_digest(data: Mapping[str, Any]) -> str:
    customer = data.get("customer")
    if not isinstance(customer, dict):
        return ""
    value = customer.get("customer_code")
    if not isinstance(value, str) or not value.strip():
        return ""
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def _recipient_email(invoice: Invoice) -> str:
    value = invoice.recipient_snapshot.get("guardian_email")
    if not isinstance(value, str) or "@" not in value:
        raise UnprocessableEntityError(
            code="invoice_recipient_email_missing",
            message="The invoice requires a billing-contact email before checkout.",
        )
    return value.strip().lower()


def _checkout_reference() -> str:
    return f"FS-{uuid.uuid4().hex.upper()}"


def _valid_authorization_url(value: Any) -> str:
    url = _string(value, field="authorization_url", maximum=1000)
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in PAYSTACK_CHECKOUT_HOSTS
        or parsed.port not in {None, 443}
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise JobError(
            code="paystack_invalid_checkout",
            message="Paystack returned an invalid checkout URL.",
            retryable=True,
        )
    return url


def check_subaccount_readiness(
    *,
    school_id: UUID,
    adapter: PaystackAdapter | None = None,
) -> tuple[School, SubaccountReadinessSnapshot]:
    set_school_context(school_id)
    try:
        school = School.objects.get(id=school_id)
    except School.DoesNotExist as exc:
        raise NotFoundError(message="School was not found.") from exc
    account = SchoolPaymentAccount.objects.filter(school=school).first()
    reference = (
        account.provider_reference.strip()
        if account is not None
        else school.payment_subaccount_reference.strip()
    )
    if not reference:
        raise ConflictError(
            code="payment_account_not_configured",
            message="The school does not have a Paystack subaccount.",
        )
    provider = adapter or PaystackAdapter()
    provider_value: PaystackSubaccount = provider.fetch_subaccount(reference)
    digest = canonical_digest(provider_value.raw)
    now = timezone.now()
    with transaction.atomic():
        set_school_context(school_id)
        school = School.objects.select_for_update().get(id=school_id)
        snapshot, _ = SubaccountReadinessSnapshot.objects.get_or_create(
            school=school,
            provider_reference=reference,
            response_digest=digest,
            defaults={
                "provider_id": provider_value.provider_id,
                "active": provider_value.active,
                "is_verified": provider_value.is_verified,
                "currency": provider_value.currency,
                "settlement_schedule": provider_value.settlement_schedule,
                "settlement_ready": provider_value.settlement_ready,
                "checked_at": now,
            },
        )
        expected = (
            SettlementReadiness.READY
            if provider_value.settlement_ready
            else SettlementReadiness.RESTRICTED
        )
        if account is not None:
            locked_account = SchoolPaymentAccount.objects.select_for_update().get(id=account.id)
            locked_account.active = provider_value.active
            locked_account.is_verified = provider_value.is_verified
            locked_account.currency = provider_value.currency
            locked_account.settlement_schedule = provider_value.settlement_schedule
            locked_account.response_digest = digest
            locked_account.save(
                update_fields=[
                    "active",
                    "is_verified",
                    "currency",
                    "settlement_schedule",
                    "response_digest",
                    "updated_at",
                ]
            )
        if school.payment_subaccount_reference != reference:
            school.payment_subaccount_reference = reference
        if school.settlement_readiness != expected:
            school.settlement_readiness = expected
        school.save(
            update_fields=[
                "payment_subaccount_reference",
                "settlement_readiness",
                "updated_at",
            ]
        )
    if not provider_value.settlement_ready:
        raise ConflictError(
            code="payment_account_not_ready",
            message="The school Paystack subaccount is not ready to receive payments.",
        )
    return school, snapshot


def link_school_subaccount(
    *,
    school_id: UUID,
    subaccount_code: str,
    reason: str,
    actor: Any,
    request_id: str,
    ip_address: str | None,
    adapter: PaystackAdapter | None = None,
) -> tuple[SchoolPaymentAccount, SubaccountReadinessSnapshot]:
    from apps.rbac.services import record_audit_event

    clean_code = subaccount_code.strip()
    provider_value = (adapter or PaystackAdapter()).fetch_subaccount(clean_code)
    if provider_value.code != clean_code:
        raise JobError(
            code="paystack_subaccount_mismatch",
            message="Paystack returned a different subaccount code.",
            retryable=False,
        )
    digest = canonical_digest(provider_value.raw)
    now = timezone.now()
    with transaction.atomic():
        set_platform_context()
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError(message="School was not found.") from exc
        account = SchoolPaymentAccount.objects.select_for_update().filter(school=school).first()
        if account is not None and account.provider_reference != clean_code:
            raise ConflictError(
                code="payment_account_already_linked",
                message="The school already has a different verified payment account.",
            )
        try:
            linked, created = SchoolPaymentAccount.objects.get_or_create(
                school=school,
                defaults={
                    "provider_reference": clean_code,
                    "provider_id": provider_value.provider_id,
                    "active": provider_value.active,
                    "is_verified": provider_value.is_verified,
                    "currency": provider_value.currency,
                    "settlement_schedule": provider_value.settlement_schedule,
                    "response_digest": digest,
                    "linked_by": actor,
                },
            )
        except IntegrityError as exc:
            if (
                SchoolPaymentAccount.objects.filter(provider_reference=clean_code)
                .exclude(school=school)
                .exists()
            ):
                raise ConflictError(
                    code="payment_account_in_use",
                    message="This Paystack subaccount is already linked to another school.",
                ) from exc
            raise
        if not created:
            linked.active = provider_value.active
            linked.is_verified = provider_value.is_verified
            linked.currency = provider_value.currency
            linked.settlement_schedule = provider_value.settlement_schedule
            linked.response_digest = digest
            linked.save(
                update_fields=[
                    "active",
                    "is_verified",
                    "currency",
                    "settlement_schedule",
                    "response_digest",
                    "updated_at",
                ]
            )
        expected = (
            SettlementReadiness.READY
            if provider_value.settlement_ready
            else SettlementReadiness.RESTRICTED
        )
        School.objects.filter(id=school.id).update(
            payment_subaccount_reference=clean_code,
            settlement_readiness=expected,
            updated_at=now,
        )
        snapshot, _ = SubaccountReadinessSnapshot.objects.get_or_create(
            school=school,
            provider_reference=clean_code,
            response_digest=digest,
            defaults={
                "provider_id": provider_value.provider_id,
                "active": provider_value.active,
                "is_verified": provider_value.is_verified,
                "currency": provider_value.currency,
                "settlement_schedule": provider_value.settlement_schedule,
                "settlement_ready": provider_value.settlement_ready,
                "checked_at": now,
            },
        )
        record_audit_event(
            actor=actor,
            school=school,
            action="payment_account.linked",
            target_type="school_payment_account",
            target_id=str(linked.id),
            metadata={
                "provider": "paystack",
                "settlement_ready": provider_value.settlement_ready,
                "reason": reason.strip(),
            },
            request_id=request_id,
            ip_address=ip_address,
        )
    return linked, snapshot


def begin_public_checkout(
    *,
    token: str,
    idempotency_key: str,
    request_id: str,
    adapter: PaystackAdapter | None = None,
) -> CheckoutResult:
    if not idempotency_key.strip() or len(idempotency_key) > 200:
        raise ConflictError(
            code="idempotency_key_required",
            message="A valid Idempotency-Key header is required.",
        )
    link, outcome = resolve_public_payment_link(token=token, request_id=request_id)
    if link is None:
        raise NotFoundError(message="Payment link was not found.")
    if outcome != PublicLinkAccessOutcome.VIEWED:
        raise ConflictError(
            code=f"payment_link_{outcome or 'invalid'}",
            message="The payment link is not currently payable.",
        )
    provider = adapter or PaystackAdapter()
    config = validate_checkout_configuration()
    school, readiness = check_subaccount_readiness(
        school_id=link.school_id,
        adapter=provider,
    )
    digest = key_digest(idempotency_key.strip())
    with transaction.atomic():
        set_school_context(link.school_id)
        locked_link = (
            PublicPaymentLink.objects.select_for_update()
            .select_related("invoice")
            .get(id=link.id, school_id=link.school_id)
        )
        invoice = Invoice.objects.select_for_update().get(
            id=locked_link.invoice_id,
            school_id=link.school_id,
        )
        if (
            locked_link.revoked_at is not None
            or locked_link.expires_at <= timezone.now()
            or invoice.state in {InvoiceState.DRAFT, InvoiceState.PAID, InvoiceState.VOID}
            or invoice.balance_kobo < 100
        ):
            raise ConflictError(
                code="payment_link_not_payable",
                message="The payment link is no longer payable.",
            )
        existing = CheckoutSession.objects.filter(
            payment_link=locked_link,
            idempotency_key_digest=digest,
        ).first()
        if existing is not None and existing.status in {
            CheckoutStatus.INITIALIZED,
            CheckoutStatus.SUCCEEDED,
        }:
            return CheckoutResult(existing, False)
        if existing is None:
            email = _recipient_email(invoice)
            checkout = CheckoutSession.objects.create(
                school=school,
                invoice=invoice,
                payment_link=locked_link,
                reference=_checkout_reference(),
                idempotency_key_digest=digest,
                amount_kobo=invoice.balance_kobo,
                recipient_email_digest=hashlib.sha256(email.encode("utf-8")).hexdigest(),
            )
        else:
            checkout = existing
            email = _recipient_email(invoice)
    try:
        response = provider.initialize_transaction(
            email=email,
            amount_kobo=checkout.amount_kobo,
            reference=checkout.reference,
            callback_url=config.callback_url,
            metadata={"checkout_id": str(checkout.id)},
            subaccount=readiness.provider_reference,
        )
        authorization_url = _valid_authorization_url(response.get("authorization_url"))
        access_code = _string(response.get("access_code"), field="access_code")
        returned_reference = response.get("reference")
        if returned_reference is not None and returned_reference != checkout.reference:
            raise JobError(
                code="paystack_reference_mismatch",
                message="Paystack returned a conflicting checkout reference.",
                retryable=False,
            )
    except Exception as exc:
        error_code = exc.code if isinstance(exc, JobError) else "checkout_initialization_failed"
        with transaction.atomic():
            set_school_context(checkout.school_id)
            current = CheckoutSession.objects.select_for_update().get(id=checkout.id)
            if current.status == CheckoutStatus.PENDING:
                current.last_error_code = str(error_code)[:80]
                current.save(update_fields=["last_error_code", "updated_at"])
        raise
    with transaction.atomic():
        set_school_context(checkout.school_id)
        current = CheckoutSession.objects.select_for_update().get(id=checkout.id)
        if current.status == CheckoutStatus.PENDING:
            current.status = CheckoutStatus.INITIALIZED
            current.authorization_url = authorization_url
            current.access_code = access_code
            current.initialized_at = timezone.now()
            current.last_error_code = ""
            current.save(
                update_fields=[
                    "status",
                    "authorization_url",
                    "access_code",
                    "initialized_at",
                    "last_error_code",
                    "updated_at",
                ]
            )
            CheckoutStatusEvent.objects.create(
                school_id=current.school_id,
                checkout=current,
                previous_status=CheckoutStatus.PENDING,
                current_status=CheckoutStatus.INITIALIZED,
                reason="Paystack checkout initialized",
            )
            enqueue_outbox(
                topic=CHECKOUT_VERIFY_TOPIC,
                deduplication_key=str(current.id),
                payload={
                    "checkout_id": str(current.id),
                    "school_id": str(current.school_id),
                },
                queue="payments",
                school_id=current.school_id,
                aggregate_type="checkout",
                aggregate_id=current.id,
                max_attempts=20,
                available_at=timezone.now() + timedelta(minutes=2),
            )
        checkout = current
    return CheckoutResult(checkout, existing is None)


def public_checkout_status(
    *,
    token: str,
    reference: str,
    request_id: str,
) -> CheckoutSession:
    link, outcome = resolve_public_payment_link(token=token, request_id=request_id)
    if link is None:
        raise NotFoundError(message="Payment link was not found.")
    if outcome in {PublicLinkAccessOutcome.EXPIRED, PublicLinkAccessOutcome.REVOKED}:
        raise ConflictError(
            code=f"payment_link_{outcome}",
            message="The payment link is no longer available.",
        )
    set_school_context(link.school_id)
    try:
        return CheckoutSession.objects.get(
            payment_link=link,
            reference=reference,
            school_id=link.school_id,
        )
    except CheckoutSession.DoesNotExist as exc:
        raise NotFoundError(message="Checkout was not found.") from exc


def _school_for_transaction(
    data: Mapping[str, Any],
) -> tuple[School | None, CheckoutSession | None]:
    reference = data.get("reference")
    if not isinstance(reference, str):
        return None, None
    set_platform_context()
    checkout = (
        CheckoutSession.objects.select_related("school", "invoice")
        .filter(reference=reference)
        .first()
    )
    if checkout is not None:
        return checkout.school, checkout
    subaccount = _subaccount_code(data)
    if not subaccount:
        return None, None
    school = School.objects.filter(payment_subaccount_reference=subaccount).first()
    return school, None


def school_id_for_transaction(data: Mapping[str, Any]) -> UUID | None:
    school, _ = _school_for_transaction(data)
    return school.id if school else None


@transaction.atomic
def process_verified_transaction(
    *,
    data: Mapping[str, Any],
    source: str,
    provider_event_id: str,
) -> PaymentProcessingResult | None:
    if data.get("status") != "success":
        raise JobError(
            code="paystack_transaction_not_successful",
            message="Paystack has not confirmed the transaction as successful.",
            retryable=True,
        )
    provider_id = _integer(data.get("id"), field="id")
    reference = _string(data.get("reference"), field="reference", maximum=100)
    amount_kobo = _integer(data.get("amount"), field="amount")
    currency = _string(data.get("currency"), field="currency", maximum=3)
    if currency != "NGN":
        raise JobError(
            code="paystack_currency_mismatch",
            message="Paystack returned a non-NGN transaction.",
            retryable=False,
        )
    paid_at = provider_datetime(data.get("paid_at") or data.get("paidAt"), field="paid_at")
    school, checkout = _school_for_transaction(data)
    if school is None:
        return None
    set_school_context(school.id)
    if checkout is not None and checkout.school_id != school.id:
        raise JobError(
            code="paystack_tenant_mismatch",
            message="Paystack transaction tenant identity is inconsistent.",
            retryable=False,
        )
    returned_subaccount = _subaccount_code(data)
    if (
        returned_subaccount
        and school.payment_subaccount_reference
        and returned_subaccount != school.payment_subaccount_reference
    ):
        raise JobError(
            code="paystack_subaccount_mismatch",
            message="Paystack transaction subaccount does not match the school.",
            retryable=False,
        )
    payment, created = Payment.objects.get_or_create(
        provider="paystack",
        provider_transaction_id=provider_id,
        defaults={
            "school": school,
            "reference": reference,
            "amount_kobo": amount_kobo,
            "currency": currency,
            "paid_at": paid_at,
            "channel": (
                str(data.get("channel", "")).strip()[:40]
                if isinstance(data.get("channel"), str)
                else ""
            ),
            "customer_code_digest": _customer_digest(data),
            "source": source,
            "provider_event_id": provider_event_id[:255],
            "response_digest": canonical_digest(data),
        },
    )
    if not created and (
        payment.school_id != school.id
        or payment.reference != reference
        or payment.amount_kobo != amount_kobo
        or payment.currency != currency
    ):
        raise JobError(
            code="paystack_transaction_conflict",
            message="Paystack transaction facts conflict with existing payment history.",
            retryable=False,
        )
    allocated_kobo = 0
    case_created = False
    if checkout is None:
        before = ReconciliationCase.objects.filter(
            payment=payment,
            reason_code="unmatched_provider_transaction",
        ).exists()
        create_reconciliation_case(
            school_id=school.id,
            payment=payment,
            reason_code="unmatched_provider_transaction",
            amount_kobo=payment_capacity(payment).available_kobo,
            detail="The provider reference did not match a FlexSchools checkout.",
        )
        case_created = not before
    else:
        locked_checkout = CheckoutSession.objects.select_for_update().get(id=checkout.id)
        if locked_checkout.status != CheckoutStatus.SUCCEEDED:
            previous_status = locked_checkout.status
            locked_checkout.status = CheckoutStatus.SUCCEEDED
            locked_checkout.succeeded_at = timezone.now()
            locked_checkout.expired_at = None
            locked_checkout.last_error_code = ""
            locked_checkout.save(
                update_fields=[
                    "status",
                    "succeeded_at",
                    "expired_at",
                    "last_error_code",
                    "updated_at",
                ]
            )
            CheckoutStatusEvent.objects.create(
                school_id=locked_checkout.school_id,
                checkout=locked_checkout,
                previous_status=previous_status,
                current_status=CheckoutStatus.SUCCEEDED,
                reason="Paystack transaction verified",
            )
        invoice = Invoice.objects.select_for_update().get(
            id=locked_checkout.invoice_id,
            school_id=school.id,
        )
        if amount_kobo != locked_checkout.amount_kobo:
            create_reconciliation_case(
                school_id=school.id,
                payment=payment,
                reason_code="checkout_amount_mismatch",
                amount_kobo=payment_capacity(payment).available_kobo,
                detail="The verified amount differs from the server-created checkout snapshot.",
            )
            case_created = True
        elif invoice.state in {InvoiceState.DRAFT, InvoiceState.VOID}:
            create_reconciliation_case(
                school_id=school.id,
                payment=payment,
                reason_code="invoice_not_payable",
                amount_kobo=payment_capacity(payment).available_kobo,
                detail="The invoice was no longer payable when payment was confirmed.",
            )
            case_created = True
        else:
            amount_to_allocate = min(
                payment_capacity(payment).available_kobo,
                invoice.balance_kobo,
            )
            if amount_to_allocate > 0:
                allocation = allocate_payment(
                    school_id=school.id,
                    payment_id=payment.id,
                    invoice_id=invoice.id,
                    amount_kobo=amount_to_allocate,
                    source=AllocationSource.CHECKOUT,
                )
                allocated_kobo = allocation.amount_kobo
                enqueue_outbox(
                    topic=PAYMENT_RECEIPT_GENERATE_TOPIC,
                    deduplication_key=str(payment.id),
                    payload={
                        "payment_id": str(payment.id),
                        "invoice_id": str(invoice.id),
                        "school_id": str(school.id),
                    },
                    queue="billing",
                    school_id=school.id,
                    aggregate_type="payment",
                    aggregate_id=payment.id,
                )
            remaining = payment_capacity(payment).available_kobo
            if remaining > 0:
                create_reconciliation_case(
                    school_id=school.id,
                    payment=payment,
                    reason_code="payment_exceeds_invoice_balance",
                    amount_kobo=remaining,
                    detail="Part of the payment remains unallocated.",
                )
                case_created = True
    return PaymentProcessingResult(
        payment=payment,
        created=created,
        allocated_kobo=allocated_kobo,
        reconciliation_case_created=case_created,
    )


def verify_checkout(
    *,
    school_id: UUID,
    checkout_id: UUID,
    adapter: PaystackAdapter | None = None,
) -> PaymentProcessingResult | None:
    set_school_context(school_id)
    try:
        checkout = CheckoutSession.objects.get(id=checkout_id, school_id=school_id)
    except CheckoutSession.DoesNotExist as exc:
        raise JobError(
            code="checkout_not_found",
            message="The checkout no longer exists.",
            retryable=False,
        ) from exc
    existing = Payment.objects.filter(
        school_id=school_id,
        reference=checkout.reference,
    ).first()
    if existing is not None:
        return PaymentProcessingResult(existing, False, 0, False)
    data = (adapter or PaystackAdapter()).verify_transaction(checkout.reference)
    return process_verified_transaction(
        data=data,
        source=PaymentSource.VERIFICATION,
        provider_event_id=f"verify:{checkout.reference}",
    )
