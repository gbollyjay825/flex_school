# ruff: noqa: S101
from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from psycopg import sql

from apps.core.tenant import set_platform_context
from apps.rbac.models import RoleCode
from apps.reporting.models import ReportExport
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
        pytest.skip("PostgreSQL-only reporting security test")


def _create_export(*, slug_prefix: str = "report-security") -> ReportExport:
    user = create_user(
        email=f"{slug_prefix}-{uuid4()}@example.invalid",
        subject=f"auth0|{uuid4()}",
    )
    school = create_school(slug=f"{slug_prefix}-{uuid4()}")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.SCHOOL_ADMIN, school=school)
    return ReportExport.objects.create(
        school=school,
        report_type="students",
        format="csv",
        filters={},
        snapshot_at=timezone.now(),
        requested_by=user,
        expires_at=timezone.now() + timedelta(days=7),
    )


def test_reporting_table_forces_rls_and_installs_lifecycle_trigger() -> None:
    _require_postgresql()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname = 'reporting_exports'
            """
        )
        assert cursor.fetchone() == (True, True)
        cursor.execute(
            """
            SELECT tgname
            FROM pg_trigger
            WHERE tgrelid = 'reporting_exports'::regclass
              AND NOT tgisinternal
            """
        )
        assert "trg_reporting_export_lifecycle" in {row[0] for row in cursor.fetchall()}


def test_postgresql_rejects_report_request_mutation_and_deletion() -> None:
    _require_postgresql()
    export = _create_export()
    with pytest.raises(DatabaseError, match="request facts are immutable"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reporting_exports SET filters = %s WHERE id = %s",
                ['{"date_from":"2000-01-01"}', export.id],
            )
    with pytest.raises(DatabaseError, match="cannot be deleted"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM reporting_exports WHERE id = %s", [export.id])


def test_postgresql_allows_one_way_purge_evidence_on_expired_export() -> None:
    _require_postgresql()
    export = _create_export()
    expired_at = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE reporting_exports SET status = 'expired' WHERE id = %s",
            [export.id],
        )
        cursor.execute(
            "UPDATE reporting_exports SET purged_at = %s WHERE id = %s",
            [expired_at, export.id],
        )
    export.refresh_from_db()
    assert export.status == "expired"
    assert export.purged_at == expired_at

    with pytest.raises(DatabaseError, match="purge evidence is immutable"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reporting_exports SET purged_at = %s WHERE id = %s",
                [expired_at + timedelta(seconds=1), export.id],
            )


def test_runtime_role_cannot_read_another_schools_report_exports() -> None:
    role = apply_runtime_role_grants().api
    first = _create_export(slug_prefix="report-first")
    second = _create_export(slug_prefix="report-second")
    set_platform_context()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        cursor.execute(
            "SELECT set_config('flexschools.school_id', %s, true)",
            [str(first.school_id)],
        )
        cursor.execute("SELECT id FROM reporting_exports ORDER BY id")
        assert cursor.fetchall() == [(first.id,)]
        cursor.execute(
            "SELECT count(*) FROM reporting_exports WHERE id = %s",
            [second.id],
        )
        assert cursor.fetchone() == (0,)
