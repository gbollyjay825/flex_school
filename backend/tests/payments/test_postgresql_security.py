# ruff: noqa: S101
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from django.db import close_old_connections, connection, transaction
from psycopg import sql

from apps.core.tenant import set_platform_context
from apps.payments.financials import allocate_payment
from apps.payments.models import AllocationSource, Payment, PaymentSource
from tests.conftest import create_school, create_user
from tests.payments.factories import issued_invoice_context
from tests.postgresql_roles import apply_runtime_role_grants

pytestmark = pytest.mark.django_db(transaction=True)


def _require_postgresql() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only payments security test")


def test_payment_tables_force_rls_and_install_financial_triggers() -> None:
    _require_postgresql()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname IN (
                'payments_payments',
                'payments_allocations',
                'payments_refund_requests',
                'payments_receipt_uploads',
                'payments_settlement_snapshots'
            )
            ORDER BY relname
            """
        )
        rows = cursor.fetchall()
        cursor.execute(
            """
            SELECT tgname
            FROM pg_trigger
            WHERE NOT tgisinternal
              AND tgname IN (
                'trg_pay_allocation_capacity',
                'trg_pay_allocation_reversal_capacity',
                'trg_pay_payment_reversal_capacity'
              )
            ORDER BY tgname
            """
        )
        triggers = [row[0] for row in cursor.fetchall()]
    assert rows == [
        ("payments_allocations", True, True),
        ("payments_payments", True, True),
        ("payments_receipt_uploads", True, True),
        ("payments_refund_requests", True, True),
        ("payments_settlement_snapshots", True, True),
    ]
    assert triggers == [
        "trg_pay_allocation_capacity",
        "trg_pay_allocation_reversal_capacity",
        "trg_pay_payment_reversal_capacity",
    ]


def test_runtime_role_cannot_read_another_school_payment() -> None:
    role = apply_runtime_role_grants().api
    set_platform_context()
    school_a = create_school(slug=f"pay-rls-a-{uuid4()}")
    school_b = create_school(slug=f"pay-rls-b-{uuid4()}")
    payment = Payment.objects.create(
        school=school_a,
        provider_transaction_id=99001,
        reference=f"FS-{uuid4().hex.upper()}",
        amount_kobo=100_000,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest="9" * 64,
    )
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
            cursor.execute("SELECT set_config('flexschools.platform_access', '', true)")
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school_b.id)],
            )
            cursor.execute(
                "SELECT count(*) FROM payments_payments WHERE id = %s",
                [payment.id],
            )
            assert cursor.fetchone() == (0,)


def test_concurrent_allocations_cannot_exceed_payment() -> None:
    _require_postgresql()
    user = create_user(email="concurrent-pay@example.invalid", subject="auth0|pay-concurrent")
    school = create_school(slug=f"pay-concurrent-{uuid4()}")
    first = issued_invoice_context(
        school=school,
        user=user,
        amount_kobo=1_000_000,
    ).invoice
    second_context = issued_invoice_context(
        school=school,
        user=user,
        amount_kobo=1_000_000,
        invoice_number="INV-000002",
    )
    second = second_context.invoice
    payment = Payment.objects.create(
        school=school,
        provider_transaction_id=99002,
        reference=f"FS-{uuid4().hex.upper()}",
        amount_kobo=1_000_000,
        paid_at=datetime.now(UTC),
        source=PaymentSource.WEBHOOK,
        response_digest="8" * 64,
    )

    def allocate(invoice_id: UUID) -> str:
        close_old_connections()
        try:
            allocate_payment(
                school_id=school.id,
                payment_id=payment.id,
                invoice_id=invoice_id,
                amount_kobo=700_000,
                source=AllocationSource.MANUAL,
            )
            return "allocated"
        except Exception as exc:
            return type(exc).__name__
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = (
            executor.submit(allocate, first.id),
            executor.submit(allocate, second.id),
        )
        outcomes = sorted(job.result(timeout=10) for job in jobs)
    assert outcomes.count("allocated") == 1
    assert Payment.objects.get(id=payment.id).allocations.count() == 1
