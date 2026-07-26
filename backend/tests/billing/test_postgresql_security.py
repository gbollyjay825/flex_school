# ruff: noqa: S101
from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from django.db import DatabaseError, connection, transaction
from psycopg import sql
from rest_framework.test import APIClient

from apps.billing.models import FeeSchedule, FeeScheduleItem, InvoiceBatch, InvoiceBatchRecipient
from apps.billing.services import preview_invoice_batch, process_invoice_batch, queue_invoice_batch
from apps.core.tenant import set_platform_context
from apps.rbac.models import RoleCode
from tests.billing.conftest import (
    BillingContext,
    create_previewed_batch,
    create_published_schedule,
)
from tests.conftest import (
    assign_role,
    create_membership,
    create_school,
    create_user,
)
from tests.postgresql_roles import apply_runtime_role_grants

pytestmark = pytest.mark.django_db(transaction=True)


def _require_postgresql() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only billing security test")


def _set_local_role(role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))


def test_billing_tables_force_rls_and_install_integrity_triggers() -> None:
    _require_postgresql()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname LIKE 'billing_%'
              AND relkind = 'r'
            ORDER BY relname
            """
        )
        rows = cursor.fetchall()
        cursor.execute(
            """
            SELECT tgname
            FROM pg_trigger
            WHERE NOT tgisinternal
              AND tgname LIKE 'trg_bill_%'
            ORDER BY tgname
            """
        )
        triggers = {row[0] for row in cursor.fetchall()}
    assert rows
    assert all(row[1:] == (True, True) for row in rows)
    assert {
        "trg_bill_adjustment_append_only",
        "trg_bill_batch_guard",
        "trg_bill_delivery_append_only",
        "trg_bill_document_append_only",
        "trg_bill_fee_item_guard",
        "trg_bill_fee_schedule_guard",
        "trg_bill_invoice_guard",
        "trg_bill_link_access_append_only",
        "trg_bill_payment_link_guard",
        "trg_bill_recipient_guard",
        "trg_bill_state_append_only",
        "trg_bill_void_append_only",
    } <= triggers


def test_postgresql_rejects_published_fee_and_issued_invoice_fact_mutation(
    billing_context: BillingContext,
) -> None:
    _require_postgresql()
    schedule = create_published_schedule(billing_context)
    batch = create_previewed_batch(billing_context, schedule=schedule)
    run = queue_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        actor=billing_context.user,
        kind="issue",
        request_id=str(uuid4()),
        ip_address=None,
    )
    process_invoice_batch(
        school_id=billing_context.school.id,
        batch_id=batch.id,
        run_id=run.id,
    )
    invoice = batch.invoices.get()
    with pytest.raises(DatabaseError, match="published fee schedules are immutable"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE billing_fee_schedules SET name = %s WHERE id = %s",
                ["Tampered", schedule.id],
            )
    with pytest.raises(DatabaseError, match="facts and snapshots are immutable"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE billing_invoices SET fee_snapshot = %s WHERE id = %s",
                ['[{"amount_kobo":1}]', invoice.id],
            )
    with pytest.raises(DatabaseError, match="cannot be deleted"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM billing_invoices WHERE id = %s", [invoice.id])


def test_composite_foreign_keys_reject_cross_tenant_parentage(
    billing_context: BillingContext,
) -> None:
    _require_postgresql()
    schedule = FeeSchedule.objects.create(
        school=billing_context.school,
        name="Draft tenant constraint",
        scope="school",
        created_by=billing_context.user,
    )
    item = FeeScheduleItem.objects.create(
        school=billing_context.school,
        schedule=schedule,
        code="tenant-check",
        name="Tenant check",
        amount_kobo=100,
    )
    other_school = create_school(slug=f"billing-fk-{uuid4()}")
    with pytest.raises(DatabaseError):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE billing_fee_schedule_items SET school_id = %s WHERE id = %s",
                [other_school.id, item.id],
            )
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_runtime_role_cannot_read_another_schools_billing_rows(
    billing_context: BillingContext,
) -> None:
    role = apply_runtime_role_grants().api
    first = create_published_schedule(billing_context)
    other_user = create_user(
        email=f"rls-billing-{uuid4()}@example.invalid",
        subject=f"auth0|{uuid4()}",
    )
    other_school = create_school(slug=f"billing-rls-{uuid4()}")
    create_membership(user=other_user, school=other_school)
    assign_role(user=other_user, role_code=RoleCode.BURSAR, school=other_school)
    other = FeeSchedule.objects.create(
        school=other_school,
        name="Other tenant",
        scope="school",
        created_by=other_user,
    )
    set_platform_context()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        cursor.execute(
            "SELECT set_config('flexschools.school_id', %s, true)",
            [str(billing_context.school.id)],
        )
        cursor.execute(
            "SELECT id FROM billing_fee_schedules ORDER BY id",
        )
        assert cursor.fetchall() == [(first.id,)]
        cursor.execute(
            "SELECT count(*) FROM billing_fee_schedules WHERE id = %s",
            [other.id],
        )
        assert cursor.fetchone() == (0,)


def test_runtime_api_can_preview_first_batch_and_delete_draft_fee_item(
    api_client: APIClient,
    billing_context: BillingContext,
) -> None:
    role = apply_runtime_role_grants().api
    published_schedule = create_published_schedule(billing_context)
    batch = InvoiceBatch.objects.create(
        school=billing_context.school,
        fee_schedule=published_schedule,
        fee_schedule_version=published_schedule.version,
        name="Runtime role preview",
        due_date=date(2026, 10, 15),
        created_by=billing_context.user,
    )

    with transaction.atomic():
        _set_local_role(role)
        previewed = preview_invoice_batch(
            school_id=billing_context.school.id,
            batch_id=batch.id,
            student_ids=[billing_context.student.id],
            actor=billing_context.user,
            request_id=str(uuid4()),
            ip_address=None,
        )
        assert previewed.total_recipients == 1
        assert InvoiceBatchRecipient.objects.filter(batch=batch).count() == 1

    draft_schedule = FeeSchedule.objects.create(
        school=billing_context.school,
        name="Runtime draft schedule",
        scope="school",
        created_by=billing_context.user,
    )
    draft_item = FeeScheduleItem.objects.create(
        school=billing_context.school,
        schedule=draft_schedule,
        code="runtime-item",
        name="Runtime item",
        amount_kobo=10_000,
    )
    with transaction.atomic():
        _set_local_role(role)
        response = api_client.delete(
            (
                f"/api/v1/schools/{billing_context.school.id}/fee-schedules/"
                f"{draft_schedule.id}/items/{draft_item.id}"
            ),
            HTTP_IDEMPOTENCY_KEY=f"runtime-delete-{uuid4()}",
        )
        assert response.status_code == 204, response.content

    assert not FeeScheduleItem.objects.filter(id=draft_item.id).exists()
