from __future__ import annotations

from django.db import migrations


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        ALTER TABLE lending_flexfees_handoff_events
        ADD CONSTRAINT fk_flexfees_handoff_invoice_school
        FOREIGN KEY (invoice_id, school_id)
        REFERENCES billing_invoices (id, school_id)
        DEFERRABLE INITIALLY DEFERRED
        """,
        """
        ALTER TABLE lending_flexfees_handoff_events
        ADD CONSTRAINT fk_flexfees_handoff_link_school
        FOREIGN KEY (payment_link_id, school_id)
        REFERENCES billing_public_payment_links (id, school_id)
        DEFERRABLE INITIALLY DEFERRED
        """,
        """
        CREATE OR REPLACE FUNCTION lending_handoff_append_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'FlexFees handoff events are append-only'
                USING ERRCODE = '55000';
        END;
        $$
        """,
        """
        CREATE TRIGGER trg_lending_handoff_append_only
        BEFORE UPDATE OR DELETE ON lending_flexfees_handoff_events
        FOR EACH ROW EXECUTE FUNCTION lending_handoff_append_only()
        """,
        """
        ALTER TABLE lending_flexfees_handoff_events ENABLE ROW LEVEL SECURITY
        """,
        """
        ALTER TABLE lending_flexfees_handoff_events FORCE ROW LEVEL SECURITY
        """,
        """
        CREATE POLICY lending_handoff_tenant_policy
        ON lending_flexfees_handoff_events
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        REVOKE UPDATE, DELETE ON lending_flexfees_handoff_events FROM PUBLIC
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
        """
        DROP POLICY IF EXISTS lending_handoff_tenant_policy
        ON lending_flexfees_handoff_events
        """,
        """
        ALTER TABLE lending_flexfees_handoff_events DISABLE ROW LEVEL SECURITY
        """,
        """
        DROP TRIGGER IF EXISTS trg_lending_handoff_append_only
        ON lending_flexfees_handoff_events
        """,
        "DROP FUNCTION IF EXISTS lending_handoff_append_only()",
        """
        ALTER TABLE lending_flexfees_handoff_events
        DROP CONSTRAINT IF EXISTS fk_flexfees_handoff_link_school
        """,
        """
        ALTER TABLE lending_flexfees_handoff_events
        DROP CONSTRAINT IF EXISTS fk_flexfees_handoff_invoice_school
        """,
    ]
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("lending", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
