from __future__ import annotations

from django.db import migrations, models


def install_purge_aware_guard(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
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
                IF OLD.purged_at IS DISTINCT FROM NEW.purged_at AND NOT (
                    OLD.purged_at IS NULL
                    AND NEW.purged_at IS NOT NULL
                    AND NEW.status = 'expired'
                ) THEN
                    RAISE EXCEPTION 'report export purge evidence is immutable'
                        USING ERRCODE = '55000';
                END IF;
                IF NEW.purged_at IS NOT NULL AND NEW.status <> 'expired' THEN
                    RAISE EXCEPTION 'only expired report exports can be purged'
                        USING ERRCODE = '23514';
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
                IF OLD.status = 'expired' AND OLD IS DISTINCT FROM NEW AND NOT (
                    OLD.purged_at IS NULL
                    AND NEW.purged_at IS NOT NULL
                    AND (to_jsonb(OLD) - 'purged_at') =
                        (to_jsonb(NEW) - 'purged_at')
                ) THEN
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
            """
        )


def restore_original_guard(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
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
            """
        )


class Migration(migrations.Migration):
    dependencies = [
        ("reporting", "0002_postgres_security"),
    ]

    operations = [
        migrations.AddField(
            model_name="reportexport",
            name="purged_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(
            install_purge_aware_guard,
            reverse_code=restore_original_guard,
        ),
    ]
