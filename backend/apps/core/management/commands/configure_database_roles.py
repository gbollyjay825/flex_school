from __future__ import annotations

import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from psycopg import sql

ROLE_NAME = re.compile(r"^[a-z][a-z0-9_]{2,62}$")

APPLICATION_TABLE_PREFIXES = (
    "academics_",
    "billing_",
    "communications_",
    "core_",
    "identity_",
    "jobs_",
    "lending_",
    "payments_",
    "reporting_",
)
WORKER_WRITE_PREFIXES = (
    "academics_",
    "billing_",
    "communications_",
    "jobs_",
    "payments_",
    "reporting_",
)
WORKER_UPDATE_TABLES = frozenset(
    {
        "identity_invitation_delivery_requests",
        "identity_invitations",
        "identity_schools",
    }
)
PROTECTED_TABLES = frozenset(
    {
        "django_migrations",
        "rbac_audit_events",
        "rbac_database_runtime_roles",
        "rbac_permissions",
        "rbac_role_assignments",
        "rbac_role_permissions",
        "rbac_roles",
    }
)
API_DELETE_TABLES = frozenset(
    {
        "billing_fee_schedule_items",
        "billing_invoice_batch_recipients",
    }
)
WORKER_DELETE_TABLES = frozenset({"academics_student_import_rows"})
API_WRITE_FUNCTIONS = frozenset(
    {
        (
            "flexschools_create_role_assignment",
            "uuid, uuid, uuid, uuid, uuid, text, boolean",
        ),
        (
            "flexschools_insert_audit_event",
            "uuid, uuid, uuid, text, text, text, text, jsonb, text, inet",
        ),
        (
            "flexschools_revoke_invitation_reservation",
            "uuid, uuid, text, timestamptz",
        ),
        (
            "flexschools_revoke_role_assignment",
            "uuid, uuid, text, timestamptz",
        ),
    }
)
WORKER_WRITE_FUNCTIONS = frozenset(
    {
        (
            "flexschools_insert_audit_event",
            "uuid, uuid, uuid, text, text, text, text, jsonb, text, inet",
        ),
        (
            "flexschools_revoke_invitation_reservation",
            "uuid, uuid, text, timestamptz",
        ),
    }
)


class Command(BaseCommand):
    help = (
        "Grant least-privileged table access to pre-created API and worker roles. "
        "Run only as the schema owner."
    )

    def add_arguments(self, parser: object) -> None:
        parser.add_argument("--api-role", required=True)  # type: ignore[attr-defined]
        parser.add_argument("--worker-role", required=True)  # type: ignore[attr-defined]

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        if connection.vendor != "postgresql":
            raise CommandError("Database role configuration requires PostgreSQL.")
        api_role = str(options["api_role"])
        worker_role = str(options["worker_role"])
        if api_role == worker_role:
            raise CommandError("API and worker roles must be distinct database identities.")
        role_names = {api_role, worker_role}
        if any(not ROLE_NAME.fullmatch(role) for role in role_names):
            raise CommandError("Role names must match [a-z][a-z0-9_]{2,62}.")
        delete_tables_by_role = {
            api_role: set(API_DELETE_TABLES),
            worker_role: set(WORKER_DELETE_TABLES),
        }
        functions_by_role = {
            api_role: set(API_WRITE_FUNCTIONS),
            worker_role: set(WORKER_WRITE_FUNCTIONS),
        }
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    oid,
                    rolname,
                    rolsuper,
                    rolinherit,
                    rolbypassrls,
                    rolcreaterole,
                    rolcreatedb,
                    rolreplication
                FROM pg_roles
                WHERE rolname = ANY(%s)
                """,
                [list(role_names)],
            )
            role_properties = {
                row[1]: {
                    "oid": row[0],
                    "superuser": row[2],
                    "inherit": row[3],
                    "bypass_rls": row[4],
                    "create_role": row[5],
                    "create_db": row[6],
                    "replication": row[7],
                }
                for row in cursor.fetchall()
            }
            existing = set(role_properties)
            missing = sorted(role_names - existing)
            if missing:
                raise CommandError(
                    "Create the NOINHERIT login roles through the managed database first: "
                    + ", ".join(missing)
                )
            unsafe = sorted(
                role
                for role, properties in role_properties.items()
                if any(
                    properties[attribute]
                    for attribute in (
                        "superuser",
                        "inherit",
                        "bypass_rls",
                        "create_role",
                        "create_db",
                        "replication",
                    )
                )
            )
            if unsafe:
                raise CommandError(
                    "Runtime roles must be NOSUPERUSER, NOINHERIT, NOBYPASSRLS, "
                    "NOCREATEROLE, NOCREATEDB, and NOREPLICATION: " + ", ".join(unsafe)
                )
            role_oids = [properties["oid"] for properties in role_properties.values()]
            cursor.execute(
                """
                SELECT member_role.rolname, granted_role.rolname
                FROM pg_auth_members AS membership
                JOIN pg_roles AS member_role
                  ON member_role.oid = membership.member
                JOIN pg_roles AS granted_role
                  ON granted_role.oid = membership.roleid
                WHERE membership.member = ANY(%s)
                   OR membership.roleid = ANY(%s)
                ORDER BY member_role.rolname, granted_role.rolname
                """,
                [role_oids, role_oids],
            )
            memberships = [
                f"{member_role}->{granted_role}" for member_role, granted_role in cursor.fetchall()
            ]
            if memberships:
                raise CommandError(
                    "Runtime roles must not hold database role memberships "
                    "(including SET ROLE paths): " + ", ".join(memberships)
                )
            cursor.execute(
                """
                WITH scoped_ownership AS (
                    SELECT
                        database.datdba AS owner_oid,
                        'database'::text AS object_kind,
                        quote_ident(database.datname) AS object_identity
                    FROM pg_database AS database
                    WHERE database.datname = current_database()

                    UNION ALL

                    SELECT
                        namespace.nspowner,
                        'schema',
                        quote_ident(namespace.nspname)
                    FROM pg_namespace AS namespace
                    WHERE namespace.nspname <> 'information_schema'
                      AND namespace.nspname NOT LIKE 'pg\\_%%' ESCAPE '\\'

                    UNION ALL

                    SELECT
                        relation.relowner,
                        'relation',
                        quote_ident(namespace.nspname)
                        || '.'
                        || quote_ident(relation.relname)
                    FROM pg_class AS relation
                    JOIN pg_namespace AS namespace
                      ON namespace.oid = relation.relnamespace
                    WHERE namespace.nspname <> 'information_schema'
                      AND namespace.nspname NOT LIKE 'pg\\_%%' ESCAPE '\\'

                    UNION ALL

                    SELECT
                        procedure.proowner,
                        'function',
                        quote_ident(namespace.nspname)
                        || '.'
                        || quote_ident(procedure.proname)
                        || '('
                        || pg_get_function_identity_arguments(procedure.oid)
                        || ')'
                    FROM pg_proc AS procedure
                    JOIN pg_namespace AS namespace
                      ON namespace.oid = procedure.pronamespace
                    WHERE namespace.nspname <> 'information_schema'
                      AND namespace.nspname NOT LIKE 'pg\\_%%' ESCAPE '\\'
                )
                SELECT
                    runtime_role.rolname,
                    scoped_ownership.object_kind,
                    scoped_ownership.object_identity
                FROM scoped_ownership
                JOIN pg_roles AS runtime_role
                  ON runtime_role.oid = scoped_ownership.owner_oid
                WHERE runtime_role.oid = ANY(%s)
                ORDER BY
                    runtime_role.rolname,
                    scoped_ownership.object_kind,
                    scoped_ownership.object_identity
                """,
                [role_oids],
            )
            owned_objects = [
                f"{role}:{object_kind}:{object_identity}"
                for role, object_kind, object_identity in cursor.fetchall()
            ]
            if owned_objects:
                raise CommandError(
                    "Runtime roles must not own the database or any non-system "
                    "schema, relation, or function: " + ", ".join(owned_objects)
                )
            cursor.execute("SELECT to_regclass('public.rbac_database_runtime_roles')")
            if cursor.fetchone()[0] is None:
                raise CommandError(
                    "Apply the RBAC runtime write-boundary migration before configuring roles."
                )
            cursor.execute(
                """
                SELECT relation.relname
                FROM pg_class AS relation
                JOIN pg_namespace AS namespace
                  ON namespace.oid = relation.relnamespace
                WHERE namespace.nspname = 'public'
                  AND relation.relkind IN ('r', 'p')
                ORDER BY relation.relname
                """
            )
            tables = [str(row[0]) for row in cursor.fetchall()]
            missing_delete_tables = sorted(
                set().union(*delete_tables_by_role.values()) - set(tables)
            )
            if missing_delete_tables:
                raise CommandError(
                    "Expected transient-row tables are missing: " + ", ".join(missing_delete_tables)
                )

            cursor.execute(
                """
                INSERT INTO rbac_database_runtime_roles (
                    role_name,
                    role_kind,
                    configured_at
                )
                VALUES (%s, 'api', statement_timestamp())
                ON CONFLICT (role_name)
                DO UPDATE SET
                    role_kind = EXCLUDED.role_kind,
                    configured_at = EXCLUDED.configured_at
                """,
                [api_role],
            )
            cursor.execute(
                """
                INSERT INTO rbac_database_runtime_roles (
                    role_name,
                    role_kind,
                    configured_at
                )
                VALUES (%s, 'worker', statement_timestamp())
                ON CONFLICT (role_name)
                DO UPDATE SET
                    role_kind = EXCLUDED.role_kind,
                    configured_at = EXCLUDED.configured_at
                """,
                [worker_role],
            )
            cursor.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            for role_name in sorted(role_names):
                identifier = sql.Identifier(role_name)
                cursor.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(identifier))
                cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(identifier))
                cursor.execute(
                    sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(identifier)
                )
                cursor.execute(
                    sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(
                        identifier
                    )
                )
                cursor.execute(
                    sql.SQL(
                        "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {}"
                    ).format(identifier)
                )
                cursor.execute(
                    sql.SQL(
                        "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {}"
                    ).format(identifier)
                )
                for table_name in tables:
                    table_identifier = sql.Identifier(table_name)
                    cursor.execute(
                        sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(
                            table_identifier,
                            identifier,
                        )
                    )
                    privileges = _mutation_privileges(
                        table_name=table_name,
                        role_name=role_name,
                        api_role=api_role,
                        worker_role=worker_role,
                        delete_tables=delete_tables_by_role[role_name],
                    )
                    if privileges:
                        cursor.execute(
                            sql.SQL("GRANT {} ON TABLE {} TO {}").format(
                                sql.SQL(", ").join(sql.SQL(privilege) for privilege in privileges),
                                table_identifier,
                                identifier,
                            )
                        )
                cursor.execute(
                    sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
                        identifier
                    )
                )
                # SELECT ... FOR UPDATE requires an UPDATE privilege. The runtime
                # guard trigger still rejects direct SQL; authorised revocations
                # execute as the schema owner through the reviewed functions.
                cursor.execute(
                    sql.SQL(
                        "GRANT UPDATE (revoked_at) ON TABLE rbac_role_assignments TO {}"
                    ).format(identifier)
                )
                for function_name, signature in sorted(
                    API_WRITE_FUNCTIONS | WORKER_WRITE_FUNCTIONS
                ):
                    cursor.execute(
                        sql.SQL("REVOKE EXECUTE ON FUNCTION {}({}) FROM {}").format(
                            sql.Identifier(function_name),
                            sql.SQL(signature),
                            identifier,
                        )
                    )
                for function_name, signature in sorted(functions_by_role[role_name]):
                    cursor.execute(
                        sql.SQL("GRANT EXECUTE ON FUNCTION {}({}) TO {}").format(
                            sql.Identifier(function_name),
                            sql.SQL(signature),
                            identifier,
                        )
                    )
        self.stdout.write(
            self.style.SUCCESS(
                "Runtime grants and protected-write functions applied. "
                "Catalog, assignment, and audit tables are runtime read-only; "
                "no role passwords or role attributes were changed."
            )
        )


def _mutation_privileges(
    *,
    table_name: str,
    role_name: str,
    api_role: str,
    worker_role: str,
    delete_tables: set[str],
) -> tuple[str, ...]:
    privileges: list[str] = []
    if table_name not in PROTECTED_TABLES:
        api_can_write = role_name == api_role and table_name.startswith(APPLICATION_TABLE_PREFIXES)
        worker_can_insert = role_name == worker_role and table_name.startswith(
            WORKER_WRITE_PREFIXES
        )
        worker_can_update = worker_can_insert or (
            role_name == worker_role and table_name in WORKER_UPDATE_TABLES
        )
        if api_can_write or worker_can_insert:
            privileges.append("INSERT")
        if api_can_write or worker_can_update:
            privileges.append("UPDATE")
    if table_name in delete_tables:
        privileges.append("DELETE")
    return tuple(privileges)
