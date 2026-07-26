from __future__ import annotations

from django.db import migrations


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        CREATE OR REPLACE FUNCTION jobs_webhook_lifecycle_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'provider webhook receipts cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.id IS DISTINCT FROM NEW.id
                OR OLD.provider IS DISTINCT FROM NEW.provider
                OR OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.event_id IS DISTINCT FROM NEW.event_id
                OR OLD.event_type IS DISTINCT FROM NEW.event_type
                OR OLD.payload IS DISTINCT FROM NEW.payload
                OR OLD.payload_digest IS DISTINCT FROM NEW.payload_digest
                OR OLD.verified_at IS DISTINCT FROM NEW.verified_at
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR OLD.processed_at IS NOT NULL
                OR NEW.status NOT IN ('failed', 'processed')
                OR (NEW.status = 'processed' AND (
                    NEW.processed_at IS NULL
                    OR NEW.last_error_code <> ''
                    OR NEW.last_error_message <> ''
                ))
                OR (NEW.status = 'failed' AND (
                    NEW.processed_at IS NOT NULL
                    OR length(trim(NEW.last_error_code)) = 0
                    OR length(trim(NEW.last_error_message)) = 0
                ))
            THEN
                RAISE EXCEPTION 'provider webhook source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION jobs_dead_letter_requeue_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'dead-letter occurrences cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.id IS DISTINCT FROM NEW.id
                OR OLD.outbox_event_id IS DISTINCT FROM NEW.outbox_event_id
                OR OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.occurrence IS DISTINCT FROM NEW.occurrence
                OR OLD.topic IS DISTINCT FROM NEW.topic
                OR OLD.queue IS DISTINCT FROM NEW.queue
                OR OLD.payload_digest IS DISTINCT FROM NEW.payload_digest
                OR OLD.attempts IS DISTINCT FROM NEW.attempts
                OR OLD.reason_code IS DISTINCT FROM NEW.reason_code
                OR OLD.reason_message IS DISTINCT FROM NEW.reason_message
                OR OLD.first_failed_at IS DISTINCT FROM NEW.first_failed_at
                OR OLD.last_failed_at IS DISTINCT FROM NEW.last_failed_at
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR OLD.requeued_at IS NOT NULL
                OR NEW.requeued_at IS NULL
                OR length(trim(NEW.requeued_by)) = 0
                OR length(trim(NEW.requeue_reason)) < 5
            THEN
                RAISE EXCEPTION 'dead-letter facts permit only one audited requeue'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION jobs_outbox_source_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'outbox events cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.id IS DISTINCT FROM NEW.id
                OR OLD.topic IS DISTINCT FROM NEW.topic
                OR OLD.queue IS DISTINCT FROM NEW.queue
                OR OLD.deduplication_key IS DISTINCT FROM NEW.deduplication_key
                OR OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.aggregate_type IS DISTINCT FROM NEW.aggregate_type
                OR OLD.aggregate_id IS DISTINCT FROM NEW.aggregate_id
                OR OLD.payload IS DISTINCT FROM NEW.payload
                OR OLD.payload_digest IS DISTINCT FROM NEW.payload_digest
                OR OLD.headers IS DISTINCT FROM NEW.headers
                OR OLD.max_attempts IS DISTINCT FROM NEW.max_attempts
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'outbox source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION jobs_task_run_source_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'task runs cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.id IS DISTINCT FROM NEW.id
                OR OLD.task_id IS DISTINCT FROM NEW.task_id
                OR OLD.task_name IS DISTINCT FROM NEW.task_name
                OR OLD.outbox_event_id IS DISTINCT FROM NEW.outbox_event_id
                OR OLD.queue IS DISTINCT FROM NEW.queue
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'task-run source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        DROP TRIGGER IF EXISTS trg_jobs_webhook_lifecycle
            ON jobs_provider_webhooks;
        CREATE TRIGGER trg_jobs_webhook_lifecycle
        BEFORE UPDATE OR DELETE ON jobs_provider_webhooks
        FOR EACH ROW EXECUTE FUNCTION jobs_webhook_lifecycle_only()
        """,
        """
        DROP TRIGGER IF EXISTS trg_jobs_dead_requeue
            ON jobs_dead_letters;
        CREATE TRIGGER trg_jobs_dead_requeue
        BEFORE UPDATE OR DELETE ON jobs_dead_letters
        FOR EACH ROW EXECUTE FUNCTION jobs_dead_letter_requeue_only()
        """,
        """
        DROP TRIGGER IF EXISTS trg_jobs_outbox_immutable
            ON jobs_outbox_events;
        CREATE TRIGGER trg_jobs_outbox_immutable
        BEFORE UPDATE OR DELETE ON jobs_outbox_events
        FOR EACH ROW EXECUTE FUNCTION jobs_outbox_source_immutable()
        """,
        """
        DROP TRIGGER IF EXISTS trg_jobs_task_run_immutable
            ON jobs_task_runs;
        CREATE TRIGGER trg_jobs_task_run_immutable
        BEFORE UPDATE OR DELETE ON jobs_task_runs
        FOR EACH ROW EXECUTE FUNCTION jobs_task_run_source_immutable()
        """,
        """
        ALTER TABLE jobs_outbox_events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE jobs_outbox_events FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS jobs_outbox_tenant_policy ON jobs_outbox_events;
        CREATE POLICY jobs_outbox_tenant_policy ON jobs_outbox_events
        USING (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id =
                NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id =
                NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE jobs_provider_webhooks ENABLE ROW LEVEL SECURITY;
        ALTER TABLE jobs_provider_webhooks FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS jobs_webhook_tenant_policy ON jobs_provider_webhooks;
        CREATE POLICY jobs_webhook_tenant_policy ON jobs_provider_webhooks
        USING (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id =
                NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id =
                NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE jobs_dead_letters ENABLE ROW LEVEL SECURITY;
        ALTER TABLE jobs_dead_letters FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS jobs_dead_letter_tenant_policy ON jobs_dead_letters;
        CREATE POLICY jobs_dead_letter_tenant_policy ON jobs_dead_letters
        USING (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id =
                NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        WITH CHECK (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
            OR school_id =
                NULLIF(current_setting('flexschools.school_id', true), '')::uuid
        )
        """,
        """
        ALTER TABLE jobs_task_runs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE jobs_task_runs FORCE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS jobs_task_run_operator_policy ON jobs_task_runs;
        CREATE POLICY jobs_task_run_operator_policy ON jobs_task_runs
        USING (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
        )
        WITH CHECK (
            current_user = 'flexschools_worker'
            OR current_setting('flexschools.platform_access', true) = 'on'
        )
        """,
        """
        REVOKE DELETE ON jobs_outbox_events FROM PUBLIC;
        REVOKE DELETE ON jobs_provider_webhooks FROM PUBLIC;
        REVOKE DELETE ON jobs_dead_letters FROM PUBLIC;
        REVOKE DELETE ON jobs_task_runs FROM PUBLIC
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
        "DROP TRIGGER IF EXISTS trg_jobs_webhook_lifecycle ON jobs_provider_webhooks",
        "DROP TRIGGER IF EXISTS trg_jobs_dead_requeue ON jobs_dead_letters",
        "DROP TRIGGER IF EXISTS trg_jobs_outbox_immutable ON jobs_outbox_events",
        "DROP TRIGGER IF EXISTS trg_jobs_task_run_immutable ON jobs_task_runs",
        "DROP FUNCTION IF EXISTS jobs_webhook_lifecycle_only()",
        "DROP FUNCTION IF EXISTS jobs_dead_letter_requeue_only()",
        "DROP FUNCTION IF EXISTS jobs_outbox_source_immutable()",
        "DROP FUNCTION IF EXISTS jobs_task_run_source_immutable()",
        "DROP POLICY IF EXISTS jobs_outbox_tenant_policy ON jobs_outbox_events",
        "DROP POLICY IF EXISTS jobs_webhook_tenant_policy ON jobs_provider_webhooks",
        "DROP POLICY IF EXISTS jobs_dead_letter_tenant_policy ON jobs_dead_letters",
        "DROP POLICY IF EXISTS jobs_task_run_operator_policy ON jobs_task_runs",
        "ALTER TABLE jobs_outbox_events DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE jobs_provider_webhooks DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE jobs_dead_letters DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE jobs_task_runs DISABLE ROW LEVEL SECURITY",
    ]
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):

    dependencies = [("jobs", "0001_initial")]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
