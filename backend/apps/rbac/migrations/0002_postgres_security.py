from __future__ import annotations

from django.db import migrations


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        CREATE OR REPLACE FUNCTION flexschools_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = '55000';
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_role_assignment_revoke_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'role assignments cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.id IS DISTINCT FROM NEW.id
                OR OLD.user_id IS DISTINCT FROM NEW.user_id
                OR OLD.role_id IS DISTINCT FROM NEW.role_id
                OR OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.assigned_by_id IS DISTINCT FROM NEW.assigned_by_id
                OR OLD.assignment_reason IS DISTINCT FROM NEW.assignment_reason
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR OLD.revoked_at IS NOT NULL
                OR NEW.revoked_at IS NULL
                OR NEW.revoked_by_id IS NULL
                OR length(trim(NEW.revocation_reason)) < 5
            THEN
                RAISE EXCEPTION 'role assignments permit only a one-time revocation'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        DROP TRIGGER IF EXISTS trg_audit_append_only ON rbac_audit_events;
        CREATE TRIGGER trg_audit_append_only
        BEFORE UPDATE OR DELETE ON rbac_audit_events
        FOR EACH ROW EXECUTE FUNCTION flexschools_reject_mutation()
        """,
        """
        DROP TRIGGER IF EXISTS trg_role_assignment_revoke_only ON rbac_role_assignments;
        CREATE TRIGGER trg_role_assignment_revoke_only
        BEFORE UPDATE OR DELETE ON rbac_role_assignments
        FOR EACH ROW EXECUTE FUNCTION flexschools_role_assignment_revoke_only()
        """,
        """
        ALTER TABLE core_idempotency_records ENABLE ROW LEVEL SECURITY;
        ALTER TABLE core_idempotency_records FORCE ROW LEVEL SECURITY;
        CREATE POLICY core_idempotency_tenant_policy ON core_idempotency_records
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR principal_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR principal_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE identity_schools ENABLE ROW LEVEL SECURITY;
        ALTER TABLE identity_schools FORCE ROW LEVEL SECURITY;
        CREATE POLICY identity_schools_tenant_policy ON identity_schools
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
            OR id IN (
                SELECT school_id
                FROM identity_memberships
                WHERE user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
                  AND status = 'active'
            )
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE identity_memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE identity_memberships FORCE ROW LEVEL SECURITY;
        CREATE POLICY identity_memberships_tenant_policy ON identity_memberships
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE identity_school_contacts ENABLE ROW LEVEL SECURITY;
        ALTER TABLE identity_school_contacts FORCE ROW LEVEL SECURITY;
        CREATE POLICY identity_school_contacts_tenant_policy ON identity_school_contacts
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE identity_invitations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE identity_invitations FORCE ROW LEVEL SECURITY;
        CREATE POLICY identity_invitations_tenant_policy ON identity_invitations
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
            OR email = (
                SELECT email
                FROM identity_users
                WHERE id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            )
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE identity_invitation_delivery_requests ENABLE ROW LEVEL SECURITY;
        ALTER TABLE identity_invitation_delivery_requests FORCE ROW LEVEL SECURITY;
        CREATE POLICY identity_invitation_deliveries_tenant_policy
        ON identity_invitation_delivery_requests
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE rbac_role_assignments ENABLE ROW LEVEL SECURITY;
        ALTER TABLE rbac_role_assignments FORCE ROW LEVEL SECURITY;
        CREATE POLICY rbac_role_assignments_tenant_policy ON rbac_role_assignments
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE rbac_audit_events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE rbac_audit_events FORCE ROW LEVEL SECURITY;
        CREATE POLICY rbac_audit_events_tenant_policy ON rbac_audit_events
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR actor_user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR actor_user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid
            OR school_id = NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
    ]
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def disable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        "DROP TRIGGER IF EXISTS trg_audit_append_only ON rbac_audit_events",
        "DROP TRIGGER IF EXISTS trg_role_assignment_revoke_only ON rbac_role_assignments",
        "DROP FUNCTION IF EXISTS flexschools_reject_mutation()",
        "DROP FUNCTION IF EXISTS flexschools_role_assignment_revoke_only()",
    ]
    for table, policy in [
        ("core_idempotency_records", "core_idempotency_tenant_policy"),
        ("identity_schools", "identity_schools_tenant_policy"),
        ("identity_memberships", "identity_memberships_tenant_policy"),
        ("identity_school_contacts", "identity_school_contacts_tenant_policy"),
        ("identity_invitations", "identity_invitations_tenant_policy"),
        (
            "identity_invitation_delivery_requests",
            "identity_invitation_deliveries_tenant_policy",
        ),
        ("rbac_role_assignments", "rbac_role_assignments_tenant_policy"),
        ("rbac_audit_events", "rbac_audit_events_tenant_policy"),
    ]:
        statements.append(f"DROP POLICY IF EXISTS {policy} ON {table}")
        statements.append(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
        (
            "identity",
            "0002_rename_last_sent_at_invitation_last_delivery_requested_at_and_more",
        ),
        ("rbac", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
