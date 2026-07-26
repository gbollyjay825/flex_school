# ruff: noqa: S101
from __future__ import annotations

from uuid import uuid4

import pytest
from django.db import DatabaseError, connection, transaction
from psycopg import sql
from rest_framework.test import APIClient

from apps.core.tenant import set_platform_context, set_school_context
from apps.lending.models import FLEXFEES_DESTINATION, FlexFeesHandoffEvent
from tests.conftest import create_school
from tests.lending.test_flexfees_handoff import _create_live_payment_link, _handoff_url
from tests.postgresql_roles import apply_runtime_role_grants

pytestmark = pytest.mark.django_db(transaction=True)


def _require_postgresql() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only lending security test")


def _set_local_role(role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))


def _create_handoff() -> FlexFeesHandoffEvent:
    _invoice, token, link, _user = _create_live_payment_link()
    response = APIClient().post(
        _handoff_url(token),
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"postgres-{uuid4()}",
    )
    assert response.status_code == 201
    return FlexFeesHandoffEvent.objects.get(payment_link=link)


def test_lending_table_forces_rls_and_installs_append_only_trigger() -> None:
    _require_postgresql()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname = 'lending_flexfees_handoff_events'
            """
        )
        assert cursor.fetchone() == (True, True)
        cursor.execute(
            """
            SELECT tgname
            FROM pg_trigger
            WHERE tgrelid = 'lending_flexfees_handoff_events'::regclass
              AND NOT tgisinternal
            """
        )
        assert "trg_lending_handoff_append_only" in {row[0] for row in cursor.fetchall()}


def test_postgresql_rejects_handoff_mutation_deletion_and_cross_tenant_parentage() -> None:
    _require_postgresql()
    event = _create_handoff()
    with pytest.raises(DatabaseError, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE lending_flexfees_handoff_events
                SET request_id = %s
                WHERE id = %s
                """,
                ["tampered", event.id],
            )
    with pytest.raises(DatabaseError, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM lending_flexfees_handoff_events WHERE id = %s",
                [event.id],
            )

    other_school = create_school(slug=f"lending-fk-{uuid4()}")
    with pytest.raises(DatabaseError):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO lending_flexfees_handoff_events (
                    id,
                    school_id,
                    invoice_id,
                    payment_link_id,
                    destination_url,
                    actor_context,
                    idempotency_key_digest,
                    request_id,
                    created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                """,
                [
                    uuid4(),
                    other_school.id,
                    event.invoice_id,
                    event.payment_link_id,
                    "https://flexfees.lsq.app/",
                    "public_payment_link",
                    "a" * 64,
                    "cross-tenant",
                ],
            )
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_runtime_role_cannot_read_another_schools_handoff_events() -> None:
    role = apply_runtime_role_grants().api
    first = _create_handoff()
    second = _create_handoff()
    set_platform_context()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        cursor.execute(
            "SELECT set_config('flexschools.school_id', %s, true)",
            [str(first.school_id)],
        )
        cursor.execute(
            "SELECT id FROM lending_flexfees_handoff_events ORDER BY id",
        )
        assert cursor.fetchall() == [(first.id,)]
        cursor.execute(
            """
            SELECT count(*)
            FROM lending_flexfees_handoff_events
            WHERE id = %s
            """,
            [second.id],
        )
        assert cursor.fetchone() == (0,)
    set_school_context(first.school_id)


def test_runtime_role_can_get_public_link_and_create_flexfees_handoff(
    api_client: APIClient,
) -> None:
    role = apply_runtime_role_grants().api
    invoice, token, link, _user = _create_live_payment_link()

    with transaction.atomic():
        _set_local_role(role)
        public_response = api_client.get(f"/api/v1/public/payment-links/{token}")
        assert public_response.status_code == 200, public_response.content
        assert public_response.json()["invoice"]["id"] == str(invoice.id)
        assert public_response.json()["school"]["name"] == link.school.name

    with transaction.atomic():
        _set_local_role(role)
        handoff_response = api_client.post(
            _handoff_url(token),
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"runtime-handoff-{uuid4()}",
        )
        assert handoff_response.status_code == 201, handoff_response.content
        assert handoff_response.json() == {"url": FLEXFEES_DESTINATION}

    event = FlexFeesHandoffEvent.objects.get(payment_link=link)
    assert event.invoice_id == invoice.id
    assert event.school_id == invoice.school_id
