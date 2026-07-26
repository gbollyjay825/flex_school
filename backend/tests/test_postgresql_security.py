from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, transaction
from django.test import override_settings
from django.utils import timezone
from psycopg import sql

from apps.academics.imports import CSV_HEADERS, create_import_job, process_import_job
from apps.academics.models import (
    AcademicYear,
    ImportStatus,
    SchoolClass,
    StudentImportRow,
    YearGroup,
)
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.invitation_lifecycle import expire_invitation
from apps.identity.models import (
    Invitation,
    InvitationStatus,
    Membership,
    MembershipStatus,
    School,
    SchoolContact,
    SchoolStatus,
    User,
    UserStatus,
)
from apps.rbac.models import AuditEvent, Role, RoleAssignment, RoleCode
from apps.rbac.services import create_role_assignment, revoke_role_assignment
from tests.postgresql_roles import (
    apply_runtime_role_grants,
    configured_runtime_roles,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _set_local_role(role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))


def _set_local_session_authorization(role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL SESSION AUTHORIZATION {}").format(sql.Identifier(role)))


def _create_temporary_runtime_role(
    role_name: str,
    *,
    unsafe_attribute: str | None = None,
) -> None:
    attributes = {
        "superuser": False,
        "inherit": False,
        "bypassrls": False,
        "createrole": False,
        "createdb": False,
        "replication": False,
    }
    if unsafe_attribute is not None:
        attributes[unsafe_attribute] = True
    clauses = [
        sql.SQL("SUPERUSER" if attributes["superuser"] else "NOSUPERUSER"),
        sql.SQL("INHERIT" if attributes["inherit"] else "NOINHERIT"),
        sql.SQL("BYPASSRLS" if attributes["bypassrls"] else "NOBYPASSRLS"),
        sql.SQL("CREATEROLE" if attributes["createrole"] else "NOCREATEROLE"),
        sql.SQL("CREATEDB" if attributes["createdb"] else "NOCREATEDB"),
        sql.SQL("REPLICATION" if attributes["replication"] else "NOREPLICATION"),
    ]
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE ROLE {} NOLOGIN {}").format(
                sql.Identifier(role_name),
                sql.SQL(" ").join(clauses),
            )
        )


def _drop_temporary_database_roles(*role_names: str) -> None:
    with connection.cursor() as cursor:
        for role_name in role_names:
            cursor.execute(sql.SQL("DROP OWNED BY {} CASCADE").format(sql.Identifier(role_name)))
        for role_name in role_names:
            cursor.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role_name)))


def test_runtime_role_is_forced_through_tenant_rls() -> None:
    role = apply_runtime_role_grants().api
    set_platform_context()
    user = User.objects.create_user(
        email=f"rls-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="RLS User",
        status=UserStatus.ACTIVE,
    )
    school_a = School.objects.create(
        name="RLS School A",
        slug=f"rls-a-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    school_b = School.objects.create(
        name="RLS School B",
        slug=f"rls-b-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    Membership.objects.create(
        user=user,
        school=school_a,
        status=MembershipStatus.ACTIVE,
    )
    Membership.objects.create(
        user=user,
        school=school_b,
        status=MembershipStatus.SUSPENDED,
    )

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolbypassrls, rolinherit FROM pg_roles WHERE rolname = %s",
            [role],
        )
        role_flags = cursor.fetchone()
    assert role_flags == (False, False)

    with transaction.atomic():
        _set_local_role(role)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('flexschools.user_id', %s, true)",
                [str(user.id)],
            )
            cursor.execute("SELECT slug FROM identity_schools ORDER BY slug")
            assert cursor.fetchall() == [(school_a.slug,)]

    with transaction.atomic():
        _set_local_role(role)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM identity_schools")
            assert cursor.fetchone() == (0,)
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school_b.id)],
            )
            cursor.execute("SELECT slug FROM identity_schools ORDER BY slug")
            assert cursor.fetchall() == [(school_b.slug,)]
            cursor.execute(
                "SELECT count(*) FROM identity_schools WHERE id = %s",
                [school_a.id],
            )
            assert cursor.fetchone() == (0,)


def test_runtime_role_cannot_read_or_write_cross_tenant_school_contacts() -> None:
    role = apply_runtime_role_grants().api
    set_platform_context()
    school_a = School.objects.create(
        name="Contact RLS School A",
        slug=f"contact-rls-a-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    school_b = School.objects.create(
        name="Contact RLS School B",
        slug=f"contact-rls-b-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    contact_a = SchoolContact.objects.create(
        school=school_a,
        name="Visible Contact",
        email="visible@example.invalid",
        is_primary=True,
    )
    contact_b = SchoolContact.objects.create(
        school=school_b,
        name="Hidden Contact",
        email="hidden@example.invalid",
        is_primary=True,
    )

    with transaction.atomic():
        _set_local_role(role)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school_a.id)],
            )
            cursor.execute(
                "SELECT id FROM identity_school_contacts ORDER BY id",
            )
            assert cursor.fetchall() == [(contact_a.id,)]
            cursor.execute(
                """
                UPDATE identity_school_contacts
                SET job_title = 'Cross-tenant edit'
                WHERE id = %s
                """,
                [contact_b.id],
            )
            assert cursor.rowcount == 0

    with pytest.raises(DatabaseError, match="row-level security"):
        with transaction.atomic():
            _set_local_role(role)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('flexschools.school_id', %s, true)",
                    [str(school_a.id)],
                )
                cursor.execute(
                    """
                    INSERT INTO identity_school_contacts
                        (id, created_at, updated_at, school_id, name, email, phone,
                         job_title, is_primary, archived_at, archive_reason)
                    VALUES (%s, NOW(), NOW(), %s, %s, %s, '', '', FALSE, NULL, '')
                    """,
                    [
                        uuid4(),
                        school_b.id,
                        "Cross-tenant insert",
                        "blocked@example.invalid",
                    ],
                )


def test_postgresql_enforces_one_active_primary_contact_per_school() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only primary-contact constraint test")
    set_platform_context()
    school = School.objects.create(
        name="Primary Contact Constraint School",
        slug=f"primary-contact-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    first = SchoolContact.objects.create(
        school=school,
        name="First Primary",
        email="first-primary@example.invalid",
        is_primary=True,
    )

    with pytest.raises(DatabaseError, match="uq_school_contact_primary_active"):
        with transaction.atomic():
            SchoolContact.objects.create(
                school=school,
                name="Conflicting Primary",
                email="conflicting-primary@example.invalid",
                is_primary=True,
            )

    SchoolContact.objects.filter(id=first.id).update(archived_at=timezone.now())
    replacement = SchoolContact.objects.create(
        school=school,
        name="Replacement Primary",
        email="replacement-primary@example.invalid",
        is_primary=True,
    )
    assert replacement.is_primary is True


def test_runtime_role_cannot_mutate_append_only_audit_events() -> None:
    role = apply_runtime_role_grants().api
    set_platform_context()
    school = School.objects.create(
        name="Audit RLS School",
        slug=f"audit-rls-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    event = AuditEvent.objects.create(
        school=school,
        action="security.tested",
        target_type="school",
        target_id=str(school.id),
        event_metadata={},
    )

    with pytest.raises(
        DatabaseError,
        match="append-only|permission denied|authorised write service",
    ):
        with transaction.atomic():
            _set_local_role(role)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('flexschools.school_id', %s, true)",
                    [str(school.id)],
                )
                cursor.execute(
                    "UPDATE rbac_audit_events SET action = %s WHERE id = %s",
                    ["security.tampered", event.id],
                )


def test_runtime_role_cannot_directly_self_assign_or_forge_audit() -> None:
    role_name = apply_runtime_role_grants().api
    set_platform_context()
    actor = User.objects.create_user(
        email=f"runtime-attacker-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Runtime Attacker",
        status=UserStatus.ACTIVE,
    )
    school = School.objects.create(
        name="Runtime Boundary School",
        slug=f"runtime-boundary-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    Membership.objects.create(
        user=actor,
        school=school,
        status=MembershipStatus.ACTIVE,
    )
    target_role = Role.objects.get(code=RoleCode.SCHOOL_ADMIN)
    existing_assignment = RoleAssignment.objects.create(
        user=actor,
        role=Role.objects.get(code=RoleCode.BURSAR),
        school=school,
        assigned_by=actor,
        assignment_reason="Existing assignment fixture",
    )

    with pytest.raises(
        DatabaseError,
        match="permission denied|authorised write service",
    ):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))
            cursor.execute(
                "SELECT set_config('flexschools.user_id', %s, true)",
                [str(actor.id)],
            )
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school.id)],
            )
            cursor.execute("SELECT set_config('flexschools.platform_access', 'on', true)")
            cursor.execute(
                """
                INSERT INTO rbac_role_assignments (
                    id,
                    created_at,
                    updated_at,
                    user_id,
                    role_id,
                    school_id,
                    assigned_by_id,
                    assignment_reason,
                    revoked_at,
                    revoked_by_id,
                    revocation_reason
                )
                VALUES (%s, NOW(), NOW(), %s, %s, %s, %s, %s, NULL, NULL, '')
                """,
                [
                    uuid4(),
                    actor.id,
                    target_role.id,
                    school.id,
                    actor.id,
                    "Forged self-assignment",
                ],
            )

    with pytest.raises(
        DatabaseError,
        match="permission denied|authorised write service",
    ):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))
            cursor.execute(
                "SELECT set_config('flexschools.user_id', %s, true)",
                [str(actor.id)],
            )
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school.id)],
            )
            cursor.execute(
                """
                UPDATE rbac_role_assignments
                SET revoked_at = NOW(),
                    revoked_by_id = %s,
                    revocation_reason = 'Forged direct revocation',
                    updated_at = NOW()
                WHERE id = %s
                """,
                [actor.id, existing_assignment.id],
            )

    with pytest.raises(
        DatabaseError,
        match="permission denied|authorised write service",
    ):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))
            cursor.execute(
                "SELECT set_config('flexschools.user_id', %s, true)",
                [str(actor.id)],
            )
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school.id)],
            )
            cursor.execute(
                """
                INSERT INTO rbac_audit_events (
                    id,
                    actor_user_id,
                    school_id,
                    action,
                    target_type,
                    target_id,
                    outcome,
                    event_metadata,
                    request_id,
                    ip_address,
                    created_at
                )
                VALUES (%s, %s, %s, %s, 'role_assignment', %s, 'success',
                        '{}'::jsonb, 'forged-audit', NULL, NOW())
                """,
                [
                    uuid4(),
                    actor.id,
                    school.id,
                    "role_assignment.created",
                    str(actor.id),
                ],
            )

    set_school_context(school.id)
    assert not RoleAssignment.objects.filter(
        user=actor,
        role=target_role,
        school=school,
    ).exists()
    existing_assignment.refresh_from_db()
    assert existing_assignment.revoked_at is None
    assert not AuditEvent.objects.filter(request_id="forged-audit").exists()


def test_runtime_role_catalog_and_protected_tables_are_read_only() -> None:
    roles = apply_runtime_role_grants()
    apply_runtime_role_grants()
    protected_tables = {
        "rbac_audit_events",
        "rbac_database_runtime_roles",
        "rbac_permissions",
        "rbac_role_assignments",
        "rbac_role_permissions",
        "rbac_roles",
    }

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT role_name, role_kind
            FROM rbac_database_runtime_roles
            WHERE role_name = ANY(%s)
            ORDER BY role_name, role_kind
            """,
            [[roles.api, roles.worker]],
        )
        assert cursor.fetchall() == sorted([(roles.api, "api"), (roles.worker, "worker")])
        for role_name in (roles.api, roles.worker):
            for table_name in protected_tables:
                cursor.execute(
                    """
                    SELECT
                        has_table_privilege(%s, %s, 'SELECT'),
                        has_table_privilege(%s, %s, 'INSERT'),
                        has_table_privilege(%s, %s, 'UPDATE'),
                        has_table_privilege(%s, %s, 'DELETE')
                    """,
                    [
                        role_name,
                        table_name,
                        role_name,
                        table_name,
                        role_name,
                        table_name,
                        role_name,
                        table_name,
                    ],
                )
                assert cursor.fetchone() == (True, False, False, False)


def test_database_role_configuration_rejects_a_combined_runtime_identity() -> None:
    role_name = configured_runtime_roles().api
    with pytest.raises(
        CommandError,
        match="must be distinct database identities",
    ):
        call_command(
            "configure_database_roles",
            api_role=role_name,
            worker_role=role_name,
            verbosity=0,
        )


@pytest.mark.parametrize(
    "unsafe_attribute",
    [
        "superuser",
        "inherit",
        "bypassrls",
        "createrole",
        "createdb",
        "replication",
    ],
)
def test_database_role_configuration_rejects_privileged_runtime_attributes(
    unsafe_attribute: str,
) -> None:
    roles = configured_runtime_roles()
    role_name = f"fs_unsafe_{unsafe_attribute}_{uuid4().hex[:8]}"
    _create_temporary_runtime_role(
        role_name,
        unsafe_attribute=unsafe_attribute,
    )
    try:
        with pytest.raises(CommandError, match="Runtime roles must be"):
            call_command(
                "configure_database_roles",
                api_role=role_name,
                worker_role=roles.worker,
                verbosity=0,
            )
    finally:
        _drop_temporary_database_roles(role_name)


@pytest.mark.parametrize("runtime_is_member", [True, False])
def test_database_role_configuration_rejects_set_role_membership_paths(
    runtime_is_member: bool,
) -> None:
    roles = configured_runtime_roles()
    role_name = f"fs_member_{uuid4().hex[:12]}"
    granted_role_name = f"fs_granted_{uuid4().hex[:12]}"
    _create_temporary_runtime_role(role_name)
    _create_temporary_runtime_role(granted_role_name)
    granted, member = (
        (granted_role_name, role_name) if runtime_is_member else (role_name, granted_role_name)
    )
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(granted),
                sql.Identifier(member),
            )
        )
    try:
        with pytest.raises(CommandError, match="SET ROLE paths"):
            call_command(
                "configure_database_roles",
                api_role=role_name,
                worker_role=roles.worker,
                verbosity=0,
            )
    finally:
        _drop_temporary_database_roles(role_name, granted_role_name)


def test_database_role_configuration_revokes_public_schema_create() -> None:
    roles = apply_runtime_role_grants()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                has_schema_privilege(%s, 'public', 'USAGE'),
                has_schema_privilege(%s, 'public', 'CREATE'),
                has_schema_privilege(%s, 'public', 'USAGE'),
                has_schema_privilege(%s, 'public', 'CREATE')
            """,
            [roles.api, roles.api, roles.worker, roles.worker],
        )
        assert cursor.fetchone() == (True, False, True, False)


@pytest.mark.parametrize("object_kind", ["schema", "relation", "function"])
def test_database_role_configuration_rejects_runtime_owned_objects(
    object_kind: str,
) -> None:
    roles = configured_runtime_roles()
    role_name = f"fs_owner_{object_kind}_{uuid4().hex[:8]}"
    object_name = f"fs_owned_{object_kind}_{uuid4().hex[:8]}"
    _create_temporary_runtime_role(role_name)
    with connection.cursor() as cursor:
        if object_kind == "schema":
            cursor.execute(
                sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(
                    sql.Identifier(object_name),
                    sql.Identifier(role_name),
                )
            )
        elif object_kind == "relation":
            cursor.execute(
                sql.SQL("CREATE TABLE public.{} (id integer)").format(sql.Identifier(object_name))
            )
            cursor.execute(
                sql.SQL("ALTER TABLE public.{} OWNER TO {}").format(
                    sql.Identifier(object_name),
                    sql.Identifier(role_name),
                )
            )
        else:
            cursor.execute(
                sql.SQL(
                    "CREATE FUNCTION public.{}() RETURNS integer LANGUAGE sql AS 'SELECT 1'"
                ).format(sql.Identifier(object_name))
            )
            cursor.execute(
                sql.SQL("ALTER FUNCTION public.{}() OWNER TO {}").format(
                    sql.Identifier(object_name),
                    sql.Identifier(role_name),
                )
            )
    try:
        with pytest.raises(CommandError, match="must not own"):
            call_command(
                "configure_database_roles",
                api_role=role_name,
                worker_role=roles.worker,
                verbosity=0,
            )
    finally:
        _drop_temporary_database_roles(role_name)


def test_api_database_identity_cannot_forge_an_audit_actor() -> None:
    role_name = apply_runtime_role_grants().api
    set_platform_context()
    authenticated_actor = User.objects.create_user(
        email=f"audit-actor-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Authenticated Audit Actor",
        status=UserStatus.ACTIVE,
    )
    forged_actor = User.objects.create_user(
        email=f"audit-forgery-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Forged Audit Actor",
        status=UserStatus.ACTIVE,
    )
    school = School.objects.create(
        name="Audit Actor Boundary School",
        slug=f"audit-actor-boundary-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )

    with pytest.raises(DatabaseError, match="actor does not match"):
        with transaction.atomic(), connection.cursor() as cursor:
            _set_local_session_authorization(role_name)
            cursor.execute(
                "SELECT set_config('flexschools.user_id', %s, true)",
                [str(authenticated_actor.id)],
            )
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school.id)],
            )
            cursor.execute(
                """
                SELECT flexschools_insert_audit_event(
                    %s,
                    %s,
                    %s,
                    'role_assignment.created',
                    'role_assignment',
                    %s,
                    'success',
                    '{}'::jsonb,
                    'forged-api-actor',
                    NULL
                )
                """,
                [
                    uuid4(),
                    forged_actor.id,
                    school.id,
                    str(forged_actor.id),
                ],
            )

    set_school_context(school.id)
    assert not AuditEvent.objects.filter(request_id="forged-api-actor").exists()


def test_worker_database_identity_cannot_call_rbac_writers_or_forge_audit() -> None:
    worker_role = apply_runtime_role_grants().worker
    try:
        set_platform_context()
        actor = User.objects.create_user(
            email=f"worker-audit-actor-{uuid4()}@example.invalid",
            auth0_subject=f"auth0|{uuid4()}",
            full_name="Worker Audit Actor",
            status=UserStatus.ACTIVE,
        )
        target = User.objects.create_user(
            email=f"worker-role-target-{uuid4()}@example.invalid",
            auth0_subject=f"auth0|{uuid4()}",
            full_name="Worker Role Target",
            status=UserStatus.ACTIVE,
        )
        school = School.objects.create(
            name="Worker Boundary School",
            slug=f"worker-boundary-{uuid4()}",
            status=SchoolStatus.ACTIVE,
        )
        Membership.objects.create(
            user=target,
            school=school,
            status=MembershipStatus.ACTIVE,
        )
        target_role = Role.objects.get(code=RoleCode.SCHOOL_ADMIN)
        reservation = RoleAssignment.objects.create(
            user=target,
            role=Role.objects.get(code=RoleCode.BURSAR),
            school=school,
            assigned_by=actor,
            assignment_reason="Invitation reservation fixture",
        )
        invitation = Invitation.objects.create(
            school=school,
            reservation_assignment=reservation,
            email=target.email,
            full_name=target.full_name,
            requested_role_code=RoleCode.BURSAR,
            token_digest=uuid4().hex + uuid4().hex,
            invited_by=actor,
            expires_at=timezone.now() - timedelta(minutes=1),
        )

        with pytest.raises(DatabaseError, match="permission denied for function"):
            with transaction.atomic(), connection.cursor() as cursor:
                _set_local_session_authorization(worker_role)
                cursor.execute(
                    """
                    SELECT flexschools_create_role_assignment(
                        %s, %s, %s, %s, %s, %s, false
                    )
                    """,
                    [
                        uuid4(),
                        target.id,
                        target_role.id,
                        school.id,
                        actor.id,
                        "Worker must not assign roles",
                    ],
                )

        with pytest.raises(DatabaseError, match="permission denied for function"):
            with transaction.atomic(), connection.cursor() as cursor:
                _set_local_session_authorization(worker_role)
                cursor.execute(
                    """
                    SELECT flexschools_revoke_role_assignment(
                        %s, %s, %s, NOW()
                    )
                    """,
                    [
                        uuid4(),
                        actor.id,
                        "Worker must not revoke roles",
                    ],
                )

        with pytest.raises(DatabaseError, match="limited to system lifecycle events"):
            with transaction.atomic(), connection.cursor() as cursor:
                _set_local_session_authorization(worker_role)
                cursor.execute(
                    "SELECT set_config('flexschools.school_id', %s, true)",
                    [str(school.id)],
                )
                cursor.execute(
                    """
                    SELECT flexschools_insert_audit_event(
                        %s,
                        %s,
                        %s,
                        'role_assignment.created',
                        'role_assignment',
                        %s,
                        'success',
                        '{}'::jsonb,
                        'forged-worker-audit',
                        NULL
                    )
                    """,
                    [
                        uuid4(),
                        actor.id,
                        school.id,
                        str(target.id),
                    ],
                )

        with pytest.raises(DatabaseError, match="source state does not match"):
            with transaction.atomic(), connection.cursor() as cursor:
                _set_local_session_authorization(worker_role)
                cursor.execute(
                    "SELECT set_config('flexschools.school_id', %s, true)",
                    [str(school.id)],
                )
                cursor.execute(
                    """
                    SELECT flexschools_insert_audit_event(
                        %s,
                        NULL,
                        %s,
                        'checkout.expired',
                        'checkout',
                        %s,
                        'success',
                        '{"previous_status":"initialized","forged":true}'::jsonb,
                        'forged-worker-lifecycle-audit',
                        NULL
                    )
                    """,
                    [
                        uuid4(),
                        school.id,
                        str(uuid4()),
                    ],
                )

        with transaction.atomic(), connection.cursor() as cursor:
            _set_local_session_authorization(worker_role)
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school.id)],
            )
            expire_invitation(
                invitation=invitation,
                actor=None,
                reason="Invitation expired during worker delivery.",
                request_id="system:invitation-expiry-test",
                ip_address=None,
            )

        set_school_context(school.id)
        invitation.refresh_from_db()
        reservation.refresh_from_db()
        assert invitation.status == InvitationStatus.EXPIRED
        assert reservation.revoked_at is not None
        assert not AuditEvent.objects.filter(request_id="forged-worker-lifecycle-audit").exists()
        assert set(
            AuditEvent.objects.filter(
                target_id__in=[str(invitation.id), str(reservation.id)]
            ).values_list("action", flat=True)
        ) == {
            "invitation.expired",
            "role_assignment.reservation_revoked",
        }
    finally:
        set_platform_context()


@pytest.mark.parametrize(
    "terminal_status",
    [InvitationStatus.ACCEPTED, InvitationStatus.REVOKED],
)
def test_worker_cannot_revoke_accepted_or_revoked_invitation_reservations(
    terminal_status: str,
) -> None:
    worker_role = apply_runtime_role_grants().worker
    set_platform_context()
    actor = User.objects.create_user(
        email=f"terminal-inviter-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Terminal Invitation Inviter",
        status=UserStatus.ACTIVE,
    )
    target = User.objects.create_user(
        email=f"terminal-invitation-target-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Terminal Invitation Target",
        status=UserStatus.ACTIVE,
    )
    school = School.objects.create(
        name="Terminal Invitation School",
        slug=f"terminal-invitation-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    Membership.objects.create(
        user=target,
        school=school,
        status=MembershipStatus.ACTIVE,
    )
    reservation = RoleAssignment.objects.create(
        user=target,
        role=Role.objects.get(code=RoleCode.BURSAR),
        school=school,
        assigned_by=actor,
        assignment_reason="Terminal invitation reservation fixture",
    )
    terminal_at = timezone.now() - timedelta(days=2)
    invitation = Invitation.objects.create(
        school=school,
        reservation_assignment=reservation,
        email=target.email,
        full_name=target.full_name,
        requested_role_code=RoleCode.BURSAR,
        token_digest=uuid4().hex + uuid4().hex,
        status=terminal_status,
        invited_by=actor,
        accepted_by=target if terminal_status == InvitationStatus.ACCEPTED else None,
        accepted_at=terminal_at if terminal_status == InvitationStatus.ACCEPTED else None,
        revoked_at=terminal_at if terminal_status == InvitationStatus.REVOKED else None,
        expires_at=timezone.now() - timedelta(days=1),
    )

    with pytest.raises(
        DatabaseError,
        match="only pending-expired or expired invitations",
    ):
        with transaction.atomic(), connection.cursor() as cursor:
            _set_local_session_authorization(worker_role)
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(school.id)],
            )
            cursor.execute(
                """
                SELECT flexschools_revoke_invitation_reservation(
                    %s, NULL, %s, NOW()
                )
                """,
                [
                    invitation.id,
                    f"A system worker must not revoke {terminal_status} access.",
                ],
            )

    set_school_context(school.id)
    reservation.refresh_from_db()
    assert reservation.revoked_at is None


def test_worker_audit_is_derived_from_terminal_same_school_source_state() -> None:
    worker_role = apply_runtime_role_grants().worker
    set_platform_context()
    actor = User.objects.create_user(
        email=f"worker-source-inviter-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Worker Source Inviter",
        status=UserStatus.ACTIVE,
    )
    target = User.objects.create_user(
        email=f"worker-source-target-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Worker Source Target",
        status=UserStatus.ACTIVE,
    )
    school = School.objects.create(
        name="Worker Audit Source School",
        slug=f"worker-audit-source-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    other_school = School.objects.create(
        name="Worker Audit Wrong School",
        slug=f"worker-audit-wrong-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    Membership.objects.create(
        user=target,
        school=school,
        status=MembershipStatus.ACTIVE,
    )
    reservation = RoleAssignment.objects.create(
        user=target,
        role=Role.objects.get(code=RoleCode.BURSAR),
        school=school,
        assigned_by=actor,
        assignment_reason="Worker audit source reservation",
    )
    invitation = Invitation.objects.create(
        school=school,
        reservation_assignment=reservation,
        email=target.email,
        full_name=target.full_name,
        requested_role_code=RoleCode.BURSAR,
        token_digest=uuid4().hex + uuid4().hex,
        invited_by=actor,
        expires_at=timezone.now() - timedelta(minutes=1),
    )

    def insert_worker_audit(
        *,
        event_school_id: object,
        target_type: str,
        target_id: str,
        metadata: str,
        request_id: str,
    ) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            _set_local_session_authorization(worker_role)
            cursor.execute(
                "SELECT set_config('flexschools.school_id', %s, true)",
                [str(event_school_id)],
            )
            cursor.execute(
                """
                SELECT flexschools_insert_audit_event(
                    %s,
                    NULL,
                    %s,
                    'invitation.expired',
                    %s,
                    %s,
                    'success',
                    %s::jsonb,
                    %s,
                    NULL
                )
                """,
                [
                    uuid4(),
                    event_school_id,
                    target_type,
                    target_id,
                    metadata,
                    request_id,
                ],
            )

    with pytest.raises(DatabaseError, match="source state does not match"):
        insert_worker_audit(
            event_school_id=school.id,
            target_type="invitation",
            target_id=str(invitation.id),
            metadata='{"forged":true}',
            request_id="worker-audit-non-terminal",
        )

    expired_at = timezone.now()
    Invitation.objects.filter(id=invitation.id).update(
        status=InvitationStatus.EXPIRED,
        updated_at=expired_at,
    )
    RoleAssignment.objects.filter(id=reservation.id).update(
        revoked_at=expired_at,
        revoked_by=actor,
        revocation_reason="Source-backed invitation expiration",
        updated_at=expired_at,
    )

    with pytest.raises(DatabaseError, match="target type does not match"):
        insert_worker_audit(
            event_school_id=school.id,
            target_type="checkout",
            target_id=str(invitation.id),
            metadata='{"forged":true}',
            request_id="worker-audit-wrong-target-type",
        )
    with pytest.raises(DatabaseError, match="source state does not match"):
        insert_worker_audit(
            event_school_id=other_school.id,
            target_type="invitation",
            target_id=str(invitation.id),
            metadata='{"forged":true}',
            request_id="worker-audit-wrong-school",
        )

    insert_worker_audit(
        event_school_id=school.id,
        target_type="invitation",
        target_id=str(invitation.id).upper(),
        metadata='{"forged":true,"reason":"attacker controlled"}',
        request_id="worker-audit-canonical",
    )

    set_school_context(school.id)
    event = AuditEvent.objects.get(request_id="worker-audit-canonical")
    assert event.school_id == school.id
    assert event.target_type == "invitation"
    assert event.target_id == str(invitation.id)
    assert event.event_metadata == {
        "reason": "Source-backed invitation expiration",
        "reservation_assignment_id": str(reservation.id),
    }
    assert not AuditEvent.objects.filter(
        request_id__in=[
            "worker-audit-non-terminal",
            "worker-audit-wrong-target-type",
            "worker-audit-wrong-school",
        ]
    ).exists()


def test_authorised_role_assignment_workflow_uses_protected_write_functions() -> None:
    role_name = apply_runtime_role_grants().api
    set_platform_context()
    actor = User.objects.create_user(
        email=f"role-manager-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Role Manager",
        status=UserStatus.ACTIVE,
    )
    target = User.objects.create_user(
        email=f"role-target-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Role Target",
        status=UserStatus.ACTIVE,
    )
    school = School.objects.create(
        name="Authorised Role School",
        slug=f"authorised-role-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    Membership.objects.bulk_create(
        [
            Membership(
                user=actor,
                school=school,
                status=MembershipStatus.ACTIVE,
            ),
            Membership(
                user=target,
                school=school,
                status=MembershipStatus.ACTIVE,
            ),
        ]
    )
    RoleAssignment.objects.create(
        user=actor,
        role=Role.objects.get(code=RoleCode.SCHOOL_ADMIN),
        school=school,
        assigned_by=actor,
        assignment_reason="Authorised role-manager fixture",
    )

    with transaction.atomic():
        _set_local_session_authorization(role_name)
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('flexschools.platform_access', '', true)")
            cursor.execute(
                "SELECT set_config('flexschools.user_id', %s, true)",
                [str(actor.id)],
            )
        assignment = create_role_assignment(
            actor=actor,
            user_id=target.id,
            role_code=RoleCode.BURSAR,
            school_id=school.id,
            reason="Approved by the school administrator",
            request_id=str(uuid4()),
            ip_address=None,
        )
        assert assignment.revoked_at is None
        revoked = revoke_role_assignment(
            actor=actor,
            assignment_id=assignment.id,
            reason="Access is no longer required",
            request_id=str(uuid4()),
            ip_address=None,
        )
        assert revoked.revoked_at is not None

    set_school_context(school.id)
    assert list(
        AuditEvent.objects.filter(
            target_id=str(assignment.id),
        ).values_list("action", flat=True)
    ) == ["role_assignment.revoked", "role_assignment.created"]


def test_database_guard_prevents_raw_suspension_of_final_super_admin() -> None:
    role_name = apply_runtime_role_grants().api
    set_platform_context()
    final_admin = User.objects.create_user(
        email=f"final-admin-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Final Admin",
        status=UserStatus.ACTIVE,
    )
    RoleAssignment.objects.create(
        user=final_admin,
        role=Role.objects.get(code=RoleCode.PLATFORM_SUPER_ADMIN),
        assigned_by=final_admin,
        assignment_reason="Final administrator fixture",
    )

    with pytest.raises(DatabaseError, match="final active platform super administrator"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))
            cursor.execute("SELECT set_config('flexschools.platform_access', 'on', true)")
            cursor.execute(
                """
                UPDATE identity_users
                SET status = 'suspended',
                    suspended_at = NOW(),
                    suspension_reason = 'Raw SQL suspension',
                    updated_at = NOW()
                WHERE id = %s
                """,
                [final_admin.id],
            )

    set_platform_context()
    final_admin.refresh_from_db()
    assert final_admin.status == UserStatus.ACTIVE


def test_runtime_role_has_only_explicit_delete_grants() -> None:
    roles = apply_runtime_role_grants()

    with connection.cursor() as cursor:
        delete_tables: dict[str, set[str]] = {}
        for role in (roles.api, roles.worker):
            cursor.execute(
                """
                SELECT relation.relname
                FROM pg_class AS relation
                JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
                WHERE namespace.nspname = 'public'
                  AND relation.relkind IN ('r', 'p')
                  AND has_table_privilege(%s, relation.oid, 'DELETE')
                ORDER BY relation.relname
                """,
                [role],
            )
            delete_tables[role] = {row[0] for row in cursor.fetchall()}

    assert delete_tables[roles.api] == {
        "billing_fee_schedule_items",
        "billing_invoice_batch_recipients",
    }
    assert delete_tables[roles.worker] == {"academics_student_import_rows"}


def test_runtime_worker_can_replace_student_import_staging_rows(tmp_path: Path) -> None:
    role = apply_runtime_role_grants().worker
    user = User.objects.create_user(
        email=f"import-runtime-{uuid4()}@example.invalid",
        auth0_subject=f"auth0|{uuid4()}",
        full_name="Import Runtime",
        status=UserStatus.ACTIVE,
    )
    school = School.objects.create(
        name="Runtime Import School",
        slug=f"runtime-import-{uuid4()}",
        status=SchoolStatus.ACTIVE,
    )
    year = AcademicYear.objects.create(
        school=school,
        name="2025/26",
        starts_on=date(2025, 9, 1),
        ends_on=date(2026, 7, 31),
        status="active",
    )
    year_group = YearGroup.objects.create(
        school=school,
        name="Primary 5",
        code="primary-5",
        sequence=5,
    )
    SchoolClass.objects.create(
        school=school,
        academic_year=year,
        year_group=year_group,
        name="Primary 5 A",
        code="primary-5-a",
    )
    row = (
        "STU-RUNTIME,Adaeze,,Nwosu,2015-04-18,female,2025/26,primary-5-a,"
        "2025-09-08,Chiamaka Nwosu,chiamaka@example.com,+2348012345678,"
        "mother,true,true,true"
    )
    content = (",".join(CSV_HEADERS) + "\n" + row + "\n").encode()
    upload = SimpleUploadedFile("runtime-import.csv", content, content_type="text/csv")

    with override_settings(MEDIA_ROOT=str(tmp_path)), transaction.atomic():
        set_school_context(school.id)
        job = create_import_job(
            school_id=school.id,
            actor=user,
            upload=upload,
            request_id=str(uuid4()),
            ip_address=None,
        )
        StudentImportRow.objects.create(
            school=school,
            import_job=job,
            row_number=99,
            status="error",
            normalized_data={},
            errors=[{"field": "file", "code": "stale", "message": "Stale row"}],
        )
        _set_local_role(role)
        processed = process_import_job(job.id, school_id=school.id)

        assert processed.status == ImportStatus.PREVIEW_READY
        assert list(
            StudentImportRow.objects.filter(import_job=job).values_list("row_number", flat=True)
        ) == [2]
