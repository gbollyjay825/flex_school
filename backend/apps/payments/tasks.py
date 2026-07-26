from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.models import School, SchoolStatus, SettlementReadiness
from apps.jobs.providers.base import setting
from apps.jobs.services import enqueue_outbox
from apps.payments.models import (
    CheckoutSession,
    CheckoutStatus,
    CheckoutStatusEvent,
    Payment,
)
from apps.payments.topics import (
    CHECKOUT_VERIFY_TOPIC,
    SETTLEMENT_SYNC_TOPIC,
    TRANSACTION_RECONCILE_TOPIC,
)
from apps.rbac.services import record_audit_event


@shared_task(  # type: ignore[misc]
    name="payments.schedule_pending_verifications",
    ignore_result=True,
)
def schedule_pending_verifications() -> int:
    try:
        expiry_hours = int(setting("FLEXSCHOOLS_CHECKOUT_EXPIRY_HOURS", "48"))
    except ValueError:
        expiry_hours = 48
    expiry_hours = min(max(expiry_hours, 1), 168)
    set_platform_context()
    cutoff = timezone.now() - timedelta(hours=expiry_hours)
    checkouts = list(
        CheckoutSession.objects.filter(
            status__in=(CheckoutStatus.PENDING, CheckoutStatus.INITIALIZED),
            created_at__gte=cutoff,
        )
        .order_by("initialized_at", "id")
        .values("id", "school_id", "reference")[:1000]
    )
    slot = timezone.now().strftime("%Y%m%d%H%M")
    count = 0
    for item in checkouts:
        if Payment.objects.filter(
            reference=item["reference"],
            school_id=item["school_id"],
        ).exists():
            continue
        with transaction.atomic():
            set_school_context(item["school_id"])
            enqueue_outbox(
                topic=CHECKOUT_VERIFY_TOPIC,
                deduplication_key=f"{item['id']}:{slot}",
                payload={
                    "checkout_id": str(item["id"]),
                    "school_id": str(item["school_id"]),
                },
                queue="payments",
                school_id=item["school_id"],
                aggregate_type="checkout",
                aggregate_id=item["id"],
                max_attempts=8,
            )
        count += 1
    return count


@shared_task(name="payments.expire_stale_checkouts", ignore_result=True)  # type: ignore[misc]
def expire_stale_checkouts() -> int:
    try:
        expiry_hours = int(setting("FLEXSCHOOLS_CHECKOUT_EXPIRY_HOURS", "48"))
    except ValueError:
        expiry_hours = 48
    expiry_hours = min(max(expiry_hours, 1), 168)
    cutoff = timezone.now() - timedelta(hours=expiry_hours)
    set_platform_context()
    checkout_ids = list(
        CheckoutSession.objects.filter(
            status__in=(CheckoutStatus.PENDING, CheckoutStatus.INITIALIZED),
            created_at__lt=cutoff,
        )
        .order_by("created_at", "id")
        .values_list("id", flat=True)[:5000]
    )
    expired = 0
    for checkout_id in checkout_ids:
        with transaction.atomic():
            set_platform_context()
            checkout = (
                CheckoutSession.objects.select_for_update()
                .select_related("school")
                .get(id=checkout_id)
            )
            if checkout.status not in {
                CheckoutStatus.PENDING,
                CheckoutStatus.INITIALIZED,
            }:
                continue
            previous_status = checkout.status
            checkout.status = CheckoutStatus.EXPIRED
            checkout.expired_at = timezone.now()
            checkout.last_error_code = "checkout_expired"
            checkout.save(
                update_fields=[
                    "status",
                    "expired_at",
                    "last_error_code",
                    "updated_at",
                ]
            )
            CheckoutStatusEvent.objects.create(
                school_id=checkout.school_id,
                checkout=checkout,
                previous_status=previous_status,
                current_status=CheckoutStatus.EXPIRED,
                reason="Checkout exceeded the configured verification window",
            )
            record_audit_event(
                actor=None,
                school=checkout.school,
                action="checkout.expired",
                target_type="checkout",
                target_id=str(checkout.id),
                metadata={"previous_status": previous_status},
                request_id="system:checkout-expiry",
                ip_address=None,
            )
        expired += 1
    return expired


@shared_task(name="payments.schedule_settlement_sync", ignore_result=True)  # type: ignore[misc]
def schedule_settlement_sync() -> int:
    set_platform_context()
    schools = list(
        School.objects.filter(
            status=SchoolStatus.ACTIVE,
            settlement_readiness=SettlementReadiness.READY,
        )
        .exclude(payment_subaccount_reference="")
        .values_list("id", flat=True)[:5000]
    )
    slot = timezone.now().strftime("%Y%m%d%H")
    for school_id in schools:
        with transaction.atomic():
            set_school_context(school_id)
            enqueue_outbox(
                topic=SETTLEMENT_SYNC_TOPIC,
                deduplication_key=f"{school_id}:{slot}",
                payload={"school_id": str(school_id)},
                queue="payments",
                school_id=school_id,
                aggregate_type="school",
                aggregate_id=school_id,
                max_attempts=12,
            )
    return len(schools)


@shared_task(  # type: ignore[misc]
    name="payments.schedule_transaction_reconciliation",
    ignore_result=True,
)
def schedule_transaction_reconciliation() -> int:
    set_platform_context()
    schools = list(
        School.objects.filter(
            status=SchoolStatus.ACTIVE,
            settlement_readiness=SettlementReadiness.READY,
        )
        .exclude(payment_subaccount_reference="")
        .values_list("id", flat=True)[:5000]
    )
    slot = timezone.now().strftime("%Y%m%d%H%M")
    for school_id in schools:
        with transaction.atomic():
            set_school_context(school_id)
            enqueue_outbox(
                topic=TRANSACTION_RECONCILE_TOPIC,
                deduplication_key=f"{school_id}:{slot}",
                payload={"school_id": str(school_id)},
                queue="payments",
                school_id=school_id,
                aggregate_type="school",
                aggregate_id=school_id,
                max_attempts=12,
            )
    return len(schools)
