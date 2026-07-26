from __future__ import annotations

from django.db import migrations

TENANT_TABLES = (
    "communications_templates",
    "communications_message_jobs",
    "communications_recipients",
    "communications_delivery_attempts",
    "communications_delivery_events",
    "communications_suppressions",
)

COMPOSITE_FOREIGN_KEYS = (
    (
        "communications_templates",
        "fk_comm_template_previous_school",
        "previous_version_id",
        "communications_templates",
    ),
    (
        "communications_message_jobs",
        "fk_comm_job_template_school",
        "template_id",
        "communications_templates",
    ),
    (
        "communications_recipients",
        "fk_comm_recipient_job_school",
        "message_job_id",
        "communications_message_jobs",
    ),
    (
        "communications_delivery_attempts",
        "fk_comm_attempt_recipient_school",
        "recipient_id",
        "communications_recipients",
    ),
    (
        "communications_delivery_events",
        "fk_comm_event_attempt_school",
        "attempt_id",
        "communications_delivery_attempts",
    ),
)

APPEND_ONLY_TABLES = (
    ("communications_recipients", "trg_comm_recipient_append_only"),
    ("communications_delivery_events", "trg_comm_delivery_event_append_only"),
    ("communications_suppressions", "trg_comm_suppression_append_only"),
)


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        CREATE OR REPLACE FUNCTION communications_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = '55000';
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION communications_template_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status <> 'draft' THEN
                    RAISE EXCEPTION 'approved communication templates cannot be deleted'
                        USING ERRCODE = '55000';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.family_id IS DISTINCT FROM NEW.family_id
                OR OLD.version IS DISTINCT FROM NEW.version
                OR OLD.previous_version_id IS DISTINCT FROM NEW.previous_version_id
                OR OLD.code IS DISTINCT FROM NEW.code
                OR OLD.channel IS DISTINCT FROM NEW.channel
                OR OLD.purpose IS DISTINCT FROM NEW.purpose
                OR OLD.created_by_id IS DISTINCT FROM NEW.created_by_id
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'communication template identity is immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status <> 'draft' THEN
                IF OLD.school_id IS DISTINCT FROM NEW.school_id
                    OR OLD.family_id IS DISTINCT FROM NEW.family_id
                    OR OLD.version IS DISTINCT FROM NEW.version
                    OR OLD.previous_version_id IS DISTINCT FROM NEW.previous_version_id
                    OR OLD.code IS DISTINCT FROM NEW.code
                    OR OLD.name IS DISTINCT FROM NEW.name
                    OR OLD.channel IS DISTINCT FROM NEW.channel
                    OR OLD.purpose IS DISTINCT FROM NEW.purpose
                    OR OLD.subject IS DISTINCT FROM NEW.subject
                    OR OLD.body_text IS DISTINCT FROM NEW.body_text
                    OR OLD.body_html IS DISTINCT FROM NEW.body_html
                    OR OLD.provider_template_name IS DISTINCT FROM NEW.provider_template_name
                    OR OLD.provider_language_code IS DISTINCT FROM NEW.provider_language_code
                    OR OLD.variable_names IS DISTINCT FROM NEW.variable_names
                    OR OLD.created_by_id IS DISTINCT FROM NEW.created_by_id
                    OR OLD.approved_by_id IS DISTINCT FROM NEW.approved_by_id
                    OR OLD.approved_at IS DISTINCT FROM NEW.approved_at
                    OR OLD.created_at IS DISTINCT FROM NEW.created_at
                    OR OLD.status <> 'approved'
                    OR NEW.status <> 'retired'
                    OR NEW.retired_at IS NULL
                    OR NEW.retired_by_id IS NULL
                THEN
                    RAISE EXCEPTION 'approved communication template content is immutable'
                        USING ERRCODE = '55000';
                END IF;
            END IF;
            IF NEW.status = 'approved'
                AND (NEW.approved_at IS NULL OR NEW.approved_by_id IS NULL)
            THEN
                RAISE EXCEPTION 'approved templates require approval evidence'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION communications_job_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'message jobs cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.template_id IS DISTINCT FROM NEW.template_id
                OR OLD.name IS DISTINCT FROM NEW.name
                OR OLD.audience_kind IS DISTINCT FROM NEW.audience_kind
                OR OLD.target_id IS DISTINCT FROM NEW.target_id
                OR OLD.source IS DISTINCT FROM NEW.source
                OR OLD.source_id IS DISTINCT FROM NEW.source_id
                OR OLD.snapshot_at IS DISTINCT FROM NEW.snapshot_at
                OR OLD.snapshot_checksum IS DISTINCT FROM NEW.snapshot_checksum
                OR OLD.total_recipients IS DISTINCT FROM NEW.total_recipients
                OR OLD.created_by_id IS DISTINCT FROM NEW.created_by_id
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'message audience and snapshot facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION communications_attempt_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'delivery attempts cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.recipient_id IS DISTINCT FROM NEW.recipient_id
                OR OLD.attempt_number IS DISTINCT FROM NEW.attempt_number
                OR OLD.provider IS DISTINCT FROM NEW.provider
                OR OLD.requested_by_id IS DISTINCT FROM NEW.requested_by_id
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR (
                    OLD.provider_message_id <> ''
                    AND OLD.provider_message_id IS DISTINCT FROM NEW.provider_message_id
                )
            THEN
                RAISE EXCEPTION 'delivery attempt source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        DROP TRIGGER IF EXISTS trg_comm_template_guard
            ON communications_templates;
        CREATE TRIGGER trg_comm_template_guard
        BEFORE UPDATE OR DELETE ON communications_templates
        FOR EACH ROW EXECUTE FUNCTION communications_template_guard()
        """,
        """
        DROP TRIGGER IF EXISTS trg_comm_job_guard
            ON communications_message_jobs;
        CREATE TRIGGER trg_comm_job_guard
        BEFORE UPDATE OR DELETE ON communications_message_jobs
        FOR EACH ROW EXECUTE FUNCTION communications_job_guard()
        """,
        """
        DROP TRIGGER IF EXISTS trg_comm_attempt_guard
            ON communications_delivery_attempts;
        CREATE TRIGGER trg_comm_attempt_guard
        BEFORE UPDATE OR DELETE ON communications_delivery_attempts
        FOR EACH ROW EXECUTE FUNCTION communications_attempt_guard()
        """,
    ]
    for table, trigger in APPEND_ONLY_TABLES:
        statements.append(
            f"""
            DROP TRIGGER IF EXISTS {trigger} ON {table};
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION communications_reject_mutation()
            """
        )
    for table, constraint, column, referenced_table in COMPOSITE_FOREIGN_KEYS:
        statements.append(
            f"""
            ALTER TABLE {table}
            ADD CONSTRAINT {constraint}
            FOREIGN KEY ({column}, school_id)
            REFERENCES {referenced_table} (id, school_id)
            DEFERRABLE INITIALLY DEFERRED
            """
        )
    for table in TENANT_TABLES:
        policy = f"{table}_tenant_policy"
        statements.extend(
            [
                f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
                f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
                f"DROP POLICY IF EXISTS {policy} ON {table}",
                f"""
                CREATE POLICY {policy} ON {table}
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
                f"REVOKE DELETE ON {table} FROM PUBLIC",
            ]
        )
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def disable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements: list[str] = []
    for table in TENANT_TABLES:
        policy = f"{table}_tenant_policy"
        statements.extend(
            [
                f"DROP POLICY IF EXISTS {policy} ON {table}",
                f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
            ]
        )
    for table, constraint, _, _ in reversed(COMPOSITE_FOREIGN_KEYS):
        statements.append(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
    for table, trigger in APPEND_ONLY_TABLES:
        statements.append(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    statements.extend(
        [
            "DROP TRIGGER IF EXISTS trg_comm_template_guard ON communications_templates",
            "DROP TRIGGER IF EXISTS trg_comm_job_guard ON communications_message_jobs",
            (
                "DROP TRIGGER IF EXISTS trg_comm_attempt_guard "
                "ON communications_delivery_attempts"
            ),
            "DROP FUNCTION IF EXISTS communications_reject_mutation()",
            "DROP FUNCTION IF EXISTS communications_template_guard()",
            "DROP FUNCTION IF EXISTS communications_job_guard()",
            "DROP FUNCTION IF EXISTS communications_attempt_guard()",
        ]
    )
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("communications", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
