from __future__ import annotations

from django.db import migrations


TENANT_TABLES = (
    ("billing_school_invoice_sequences", "billing_sequence_tenant_policy"),
    ("billing_fee_schedules", "billing_fee_schedule_tenant_policy"),
    ("billing_fee_schedule_items", "billing_fee_item_tenant_policy"),
    ("billing_invoice_batches", "billing_batch_tenant_policy"),
    ("billing_invoice_batch_runs", "billing_batch_run_tenant_policy"),
    ("billing_invoice_batch_recipients", "billing_recipient_tenant_policy"),
    ("billing_invoices", "billing_invoice_tenant_policy"),
    ("billing_invoice_adjustments", "billing_adjustment_tenant_policy"),
    ("billing_invoice_void_events", "billing_void_tenant_policy"),
    ("billing_invoice_state_events", "billing_state_event_tenant_policy"),
    ("billing_invoice_delivery_events", "billing_delivery_tenant_policy"),
    ("billing_documents", "billing_document_tenant_policy"),
    ("billing_public_payment_link_accesses", "billing_link_access_tenant_policy"),
)

COMPOSITE_FOREIGN_KEYS = (
    (
        "billing_fee_schedule_items",
        "fk_bill_item_schedule_school",
        "schedule_id",
        "billing_fee_schedules",
    ),
    (
        "billing_invoice_batches",
        "fk_bill_batch_schedule_school",
        "fee_schedule_id",
        "billing_fee_schedules",
    ),
    (
        "billing_invoice_batch_recipients",
        "fk_bill_recipient_batch_school",
        "batch_id",
        "billing_invoice_batches",
    ),
    (
        "billing_invoice_batch_runs",
        "fk_bill_run_batch_school",
        "batch_id",
        "billing_invoice_batches",
    ),
    (
        "billing_invoices",
        "fk_bill_invoice_batch_school",
        "batch_id",
        "billing_invoice_batches",
    ),
    (
        "billing_invoices",
        "fk_bill_invoice_recipient_school",
        "batch_recipient_id",
        "billing_invoice_batch_recipients",
    ),
    (
        "billing_invoice_adjustments",
        "fk_bill_adjustment_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "billing_invoice_void_events",
        "fk_bill_void_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "billing_invoice_state_events",
        "fk_bill_state_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "billing_invoice_delivery_events",
        "fk_bill_delivery_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "billing_documents",
        "fk_bill_document_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "billing_public_payment_links",
        "fk_bill_link_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "billing_public_payment_link_accesses",
        "fk_bill_access_link_school",
        "payment_link_id",
        "billing_public_payment_links",
    ),
)

APPEND_ONLY_TABLES = (
    ("billing_invoice_adjustments", "trg_bill_adjustment_append_only"),
    ("billing_invoice_void_events", "trg_bill_void_append_only"),
    ("billing_invoice_state_events", "trg_bill_state_append_only"),
    ("billing_invoice_delivery_events", "trg_bill_delivery_append_only"),
    ("billing_documents", "trg_bill_document_append_only"),
    ("billing_public_payment_link_accesses", "trg_bill_link_access_append_only"),
)


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        CREATE OR REPLACE FUNCTION billing_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = '55000';
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION billing_fee_schedule_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status <> 'draft' THEN
                    RAISE EXCEPTION 'published fee schedules are immutable'
                        USING ERRCODE = '55000';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status <> 'draft' THEN
                RAISE EXCEPTION 'published fee schedules are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF NEW.status = 'published'
                AND (NEW.published_at IS NULL OR NEW.published_by_id IS NULL)
            THEN
                RAISE EXCEPTION 'published fee schedules require publication evidence'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION billing_fee_item_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            schedule_status text;
        BEGIN
            SELECT status INTO schedule_status
            FROM billing_fee_schedules
            WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.schedule_id ELSE NEW.schedule_id END;
            IF schedule_status IS DISTINCT FROM 'draft' THEN
                RAISE EXCEPTION 'published fee schedule items are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION billing_batch_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status NOT IN ('draft', 'previewed') THEN
                    RAISE EXCEPTION 'queued or completed invoice batches cannot be deleted'
                        USING ERRCODE = '55000';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status NOT IN ('draft', 'previewed')
                AND (
                    OLD.school_id IS DISTINCT FROM NEW.school_id
                    OR OLD.fee_schedule_id IS DISTINCT FROM NEW.fee_schedule_id
                    OR OLD.due_date IS DISTINCT FROM NEW.due_date
                    OR OLD.currency IS DISTINCT FROM NEW.currency
                    OR OLD.fee_schedule_version IS DISTINCT FROM NEW.fee_schedule_version
                    OR OLD.fee_snapshot IS DISTINCT FROM NEW.fee_snapshot
                    OR OLD.fee_snapshot_checksum IS DISTINCT FROM NEW.fee_snapshot_checksum
                    OR OLD.subtotal_kobo IS DISTINCT FROM NEW.subtotal_kobo
                    OR OLD.recipient_snapshot_checksum
                        IS DISTINCT FROM NEW.recipient_snapshot_checksum
                    OR OLD.total_recipients IS DISTINCT FROM NEW.total_recipients
                    OR OLD.previewed_at IS DISTINCT FROM NEW.previewed_at
                    OR OLD.created_by_id IS DISTINCT FROM NEW.created_by_id
                    OR OLD.created_at IS DISTINCT FROM NEW.created_at
                )
            THEN
                RAISE EXCEPTION 'issued invoice batch facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION billing_recipient_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            parent_status text;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT status INTO parent_status
                FROM billing_invoice_batches
                WHERE id = OLD.batch_id;
                IF parent_status NOT IN ('draft', 'previewed')
                    OR EXISTS (
                        SELECT 1 FROM billing_invoices
                        WHERE batch_recipient_id = OLD.id
                    )
                THEN
                    RAISE EXCEPTION 'issued invoice recipient snapshots cannot be deleted'
                        USING ERRCODE = '55000';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.batch_id IS DISTINCT FROM NEW.batch_id
                OR OLD.student_id IS DISTINCT FROM NEW.student_id
                OR OLD.recipient_snapshot IS DISTINCT FROM NEW.recipient_snapshot
                OR OLD.recipient_snapshot_checksum
                    IS DISTINCT FROM NEW.recipient_snapshot_checksum
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'invoice recipient identity and snapshots are immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION billing_invoice_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            expected_balance bigint;
            total_amount bigint;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.issued_at IS NOT NULL THEN
                    RAISE EXCEPTION 'issued invoices cannot be deleted'
                        USING ERRCODE = '55000';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.issued_at IS NULL THEN
                RETURN NEW;
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.batch_id IS DISTINCT FROM NEW.batch_id
                OR OLD.batch_recipient_id IS DISTINCT FROM NEW.batch_recipient_id
                OR OLD.invoice_number IS DISTINCT FROM NEW.invoice_number
                OR OLD.student_id IS DISTINCT FROM NEW.student_id
                OR OLD.recipient_snapshot IS DISTINCT FROM NEW.recipient_snapshot
                OR OLD.recipient_snapshot_checksum
                    IS DISTINCT FROM NEW.recipient_snapshot_checksum
                OR OLD.fee_schedule_id_snapshot
                    IS DISTINCT FROM NEW.fee_schedule_id_snapshot
                OR OLD.fee_schedule_version IS DISTINCT FROM NEW.fee_schedule_version
                OR OLD.fee_snapshot IS DISTINCT FROM NEW.fee_snapshot
                OR OLD.fee_snapshot_checksum IS DISTINCT FROM NEW.fee_snapshot_checksum
                OR OLD.currency IS DISTINCT FROM NEW.currency
                OR OLD.original_amount_kobo IS DISTINCT FROM NEW.original_amount_kobo
                OR OLD.due_date IS DISTINCT FROM NEW.due_date
                OR OLD.notes_snapshot IS DISTINCT FROM NEW.notes_snapshot
                OR OLD.issued_at IS DISTINCT FROM NEW.issued_at
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'issued invoice facts and snapshots are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.state = 'void' AND OLD IS DISTINCT FROM NEW THEN
                RAISE EXCEPTION 'void invoices are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF NEW.state = 'draft' THEN
                RAISE EXCEPTION 'issued invoices cannot return to draft'
                    USING ERRCODE = '23514';
            END IF;
            total_amount := NEW.original_amount_kobo + NEW.adjustment_total_kobo;
            IF total_amount < 0 OR NEW.paid_amount_kobo > total_amount THEN
                RAISE EXCEPTION 'invoice financial projection is invalid'
                    USING ERRCODE = '23514';
            END IF;
            IF NEW.state = 'void' THEN
                IF NEW.paid_amount_kobo <> 0
                    OR NEW.balance_kobo <> 0
                    OR NEW.voided_at IS NULL
                THEN
                    RAISE EXCEPTION 'void invoice projection is invalid'
                        USING ERRCODE = '23514';
                END IF;
            ELSE
                expected_balance := total_amount - NEW.paid_amount_kobo;
                IF NEW.balance_kobo <> expected_balance
                    OR NEW.voided_at IS NOT NULL
                THEN
                    RAISE EXCEPTION 'invoice balance projection is invalid'
                        USING ERRCODE = '23514';
                END IF;
                IF NEW.state = 'paid' AND NEW.balance_kobo <> 0 THEN
                    RAISE EXCEPTION 'paid invoices must have zero balance'
                        USING ERRCODE = '23514';
                END IF;
                IF NEW.state = 'part_paid'
                    AND (NEW.paid_amount_kobo = 0 OR NEW.balance_kobo = 0)
                THEN
                    RAISE EXCEPTION 'part-paid invoice projection is invalid'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION billing_payment_link_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'public payment links cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.invoice_id IS DISTINCT FROM NEW.invoice_id
                OR OLD.token_digest IS DISTINCT FROM NEW.token_digest
                OR OLD.expires_at IS DISTINCT FROM NEW.expires_at
                OR OLD.created_by_id IS DISTINCT FROM NEW.created_by_id
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR OLD.revoked_at IS NOT NULL
                OR NEW.revoked_at IS NULL
                OR NEW.revoked_by_id IS NULL
                OR length(trim(NEW.revocation_reason)) < 5
            THEN
                RAISE EXCEPTION 'public payment links permit only a one-time revocation'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE TRIGGER trg_bill_fee_schedule_guard
        BEFORE UPDATE OR DELETE ON billing_fee_schedules
        FOR EACH ROW EXECUTE FUNCTION billing_fee_schedule_guard()
        """,
        """
        CREATE TRIGGER trg_bill_fee_item_guard
        BEFORE INSERT OR UPDATE OR DELETE ON billing_fee_schedule_items
        FOR EACH ROW EXECUTE FUNCTION billing_fee_item_guard()
        """,
        """
        CREATE TRIGGER trg_bill_batch_guard
        BEFORE UPDATE OR DELETE ON billing_invoice_batches
        FOR EACH ROW EXECUTE FUNCTION billing_batch_guard()
        """,
        """
        CREATE TRIGGER trg_bill_recipient_guard
        BEFORE UPDATE OR DELETE ON billing_invoice_batch_recipients
        FOR EACH ROW EXECUTE FUNCTION billing_recipient_guard()
        """,
        """
        CREATE TRIGGER trg_bill_invoice_guard
        BEFORE UPDATE OR DELETE ON billing_invoices
        FOR EACH ROW EXECUTE FUNCTION billing_invoice_guard()
        """,
        """
        CREATE TRIGGER trg_bill_payment_link_guard
        BEFORE UPDATE OR DELETE ON billing_public_payment_links
        FOR EACH ROW EXECUTE FUNCTION billing_payment_link_guard()
        """,
    ]
    for table, trigger in APPEND_ONLY_TABLES:
        statements.append(
            f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION billing_reject_mutation()
            """
        )
    for table, constraint, field, target in COMPOSITE_FOREIGN_KEYS:
        statements.append(
            f"""
            ALTER TABLE {table}
            ADD CONSTRAINT {constraint}
            FOREIGN KEY ({field}, school_id)
            REFERENCES {target} (id, school_id)
            DEFERRABLE INITIALLY DEFERRED
            """
        )
    tenant_expression = """
        current_setting('flexschools.platform_access', true) = 'on'
        OR school_id = NULLIF(
            current_setting('flexschools.school_id', true), ''
        )::uuid
    """
    for table, policy in TENANT_TABLES:
        statements.extend(
            [
                f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
                f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
                f"""
                CREATE POLICY {policy} ON {table}
                USING ({tenant_expression})
                WITH CHECK ({tenant_expression})
                """,
            ]
        )
    statements.extend(
        [
            """
            ALTER TABLE billing_public_payment_links ENABLE ROW LEVEL SECURITY
            """,
            """
            ALTER TABLE billing_public_payment_links FORCE ROW LEVEL SECURITY
            """,
            """
            CREATE POLICY billing_payment_link_tenant_policy
            ON billing_public_payment_links
            USING (
                current_setting('flexschools.platform_access', true) = 'on'
                OR school_id = NULLIF(
                    current_setting('flexschools.school_id', true), ''
                )::uuid
                OR token_digest = current_setting(
                    'flexschools.public_payment_token_digest', true
                )
            )
            WITH CHECK (
                current_setting('flexschools.platform_access', true) = 'on'
                OR school_id = NULLIF(
                    current_setting('flexschools.school_id', true), ''
                )::uuid
            )
            """,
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
    for table, policy in TENANT_TABLES:
        statements.extend(
            [
                f"DROP POLICY IF EXISTS {policy} ON {table}",
                f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
            ]
        )
    statements.extend(
        [
            """
            DROP POLICY IF EXISTS billing_payment_link_tenant_policy
            ON billing_public_payment_links
            """,
            """
            ALTER TABLE billing_public_payment_links DISABLE ROW LEVEL SECURITY
            """,
        ]
    )
    for table, constraint, _field, _target in reversed(COMPOSITE_FOREIGN_KEYS):
        statements.append(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
    for table, trigger in APPEND_ONLY_TABLES:
        statements.append(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    statements.extend(
        [
            """
            DROP TRIGGER IF EXISTS trg_bill_fee_schedule_guard
            ON billing_fee_schedules
            """,
            """
            DROP TRIGGER IF EXISTS trg_bill_fee_item_guard
            ON billing_fee_schedule_items
            """,
            """
            DROP TRIGGER IF EXISTS trg_bill_batch_guard
            ON billing_invoice_batches
            """,
            """
            DROP TRIGGER IF EXISTS trg_bill_recipient_guard
            ON billing_invoice_batch_recipients
            """,
            """
            DROP TRIGGER IF EXISTS trg_bill_invoice_guard
            ON billing_invoices
            """,
            """
            DROP TRIGGER IF EXISTS trg_bill_payment_link_guard
            ON billing_public_payment_links
            """,
            "DROP FUNCTION IF EXISTS billing_reject_mutation()",
            "DROP FUNCTION IF EXISTS billing_fee_schedule_guard()",
            "DROP FUNCTION IF EXISTS billing_fee_item_guard()",
            "DROP FUNCTION IF EXISTS billing_batch_guard()",
            "DROP FUNCTION IF EXISTS billing_recipient_guard()",
            "DROP FUNCTION IF EXISTS billing_invoice_guard()",
            "DROP FUNCTION IF EXISTS billing_payment_link_guard()",
        ]
    )
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("academics", "0002_postgres_tenant_security"),
        ("billing", "0002_remove_invoicedeliveryevent_uq_invoice_delivery_attempt_and_more"),
        ("jobs", "0002_postgres_security"),
    ]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
