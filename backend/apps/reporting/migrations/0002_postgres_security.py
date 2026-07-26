from __future__ import annotations

from django.db import migrations


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        CREATE OR REPLACE FUNCTION reporting_export_lifecycle_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'report export history cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.id IS DISTINCT FROM NEW.id
                OR OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.report_type IS DISTINCT FROM NEW.report_type
                OR OLD.format IS DISTINCT FROM NEW.format
                OR OLD.filters IS DISTINCT FROM NEW.filters
                OR OLD.snapshot_at IS DISTINCT FROM NEW.snapshot_at
                OR OLD.requested_by_id IS DISTINCT FROM NEW.requested_by_id
                OR OLD.expires_at IS DISTINCT FROM NEW.expires_at
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR (
                    OLD.outbox_event_id IS NOT NULL
                    AND OLD.outbox_event_id IS DISTINCT FROM NEW.outbox_event_id
                )
            THEN
                RAISE EXCEPTION 'report export request facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status = 'queued' AND NEW.status NOT IN (
                'queued', 'running', 'failed', 'expired'
            ) THEN
                RAISE EXCEPTION 'invalid report export transition'
                    USING ERRCODE = '23514';
            ELSIF OLD.status = 'running' AND NEW.status NOT IN (
                'running', 'completed', 'failed', 'expired'
            ) THEN
                RAISE EXCEPTION 'invalid report export transition'
                    USING ERRCODE = '23514';
            ELSIF OLD.status = 'failed' AND NEW.status NOT IN (
                'failed', 'running', 'expired'
            ) THEN
                RAISE EXCEPTION 'invalid report export transition'
                    USING ERRCODE = '23514';
            ELSIF OLD.status = 'completed' AND NEW.status NOT IN (
                'completed', 'expired'
            ) THEN
                RAISE EXCEPTION 'completed report exports are immutable'
                    USING ERRCODE = '55000';
            ELSIF OLD.status = 'expired' AND NEW.status <> 'expired' THEN
                RAISE EXCEPTION 'expired report exports are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status = 'completed'
                AND NEW.status = 'completed'
                AND OLD IS DISTINCT FROM NEW
            THEN
                RAISE EXCEPTION 'completed report exports are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status = 'completed' AND NEW.status = 'expired' AND (
                OLD.object_key IS DISTINCT FROM NEW.object_key
                OR OLD.checksum_sha256 IS DISTINCT FROM NEW.checksum_sha256
                OR OLD.content_type IS DISTINCT FROM NEW.content_type
                OR OLD.size_bytes IS DISTINCT FROM NEW.size_bytes
                OR OLD.row_count IS DISTINCT FROM NEW.row_count
                OR OLD.started_at IS DISTINCT FROM NEW.started_at
                OR OLD.completed_at IS DISTINCT FROM NEW.completed_at
                OR OLD.failure_code IS DISTINCT FROM NEW.failure_code
                OR OLD.failure_message IS DISTINCT FROM NEW.failure_message
            ) THEN
                RAISE EXCEPTION 'completed report export evidence is immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status = 'expired' AND OLD IS DISTINCT FROM NEW THEN
                RAISE EXCEPTION 'expired report exports are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF NEW.status = 'completed' AND (
                NEW.completed_at IS NULL
                OR length(trim(NEW.object_key)) = 0
                OR length(NEW.checksum_sha256) <> 64
                OR length(trim(NEW.content_type)) = 0
            ) THEN
                RAISE EXCEPTION 'completed report export metadata is incomplete'
                    USING ERRCODE = '23514';
            END IF;
            IF NEW.status = 'failed' AND (
                length(trim(NEW.failure_code)) = 0
                OR length(trim(NEW.failure_message)) = 0
            ) THEN
                RAISE EXCEPTION 'failed report export metadata is incomplete'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE TRIGGER trg_reporting_export_lifecycle
        BEFORE UPDATE OR DELETE ON reporting_exports
        FOR EACH ROW EXECUTE FUNCTION reporting_export_lifecycle_guard()
        """,
        """
        ALTER TABLE reporting_exports ENABLE ROW LEVEL SECURITY
        """,
        """
        ALTER TABLE reporting_exports FORCE ROW LEVEL SECURITY
        """,
        """
        CREATE POLICY reporting_export_tenant_policy ON reporting_exports
        USING (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        WITH CHECK (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        REVOKE DELETE ON reporting_exports FROM PUBLIC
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
        DROP POLICY IF EXISTS reporting_export_tenant_policy
        ON reporting_exports
        """,
        "ALTER TABLE reporting_exports DISABLE ROW LEVEL SECURITY",
        """
        DROP TRIGGER IF EXISTS trg_reporting_export_lifecycle
        ON reporting_exports
        """,
        "DROP FUNCTION IF EXISTS reporting_export_lifecycle_guard()",
    ]
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("jobs", "0002_postgres_security"),
        ("reporting", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
