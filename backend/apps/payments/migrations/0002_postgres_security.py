from __future__ import annotations

from django.db import migrations

TENANT_TABLES = (
    "payments_checkout_sessions",
    "payments_checkout_status_events",
    "payments_subaccount_snapshots",
    "payments_school_accounts",
    "payments_payments",
    "payments_reconciliation_cases",
    "payments_allocations",
    "payments_allocation_reversals",
    "payments_payment_reversals",
    "payments_refund_requests",
    "payments_refund_status_events",
    "payments_receipt_uploads",
    "payments_receipt_scan_events",
    "payments_receipt_ocr_suggestions",
    "payments_receipt_reviews",
    "payments_reconciliation_decisions",
    "payments_settlement_snapshots",
    "payments_settlement_transactions",
    "payments_reconciliation_cursors",
)

APPEND_ONLY_TABLES = (
    "payments_checkout_status_events",
    "payments_subaccount_snapshots",
    "payments_payments",
    "payments_allocations",
    "payments_allocation_reversals",
    "payments_payment_reversals",
    "payments_refund_requests",
    "payments_refund_status_events",
    "payments_receipt_scan_events",
    "payments_receipt_ocr_suggestions",
    "payments_receipt_reviews",
    "payments_reconciliation_decisions",
    "payments_settlement_snapshots",
    "payments_settlement_transactions",
)

COMPOSITE_FOREIGN_KEYS = (
    (
        "payments_checkout_sessions",
        "fk_pay_checkout_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "payments_checkout_sessions",
        "fk_pay_checkout_link_school",
        "payment_link_id",
        "billing_public_payment_links",
    ),
    (
        "payments_checkout_status_events",
        "fk_pay_checkout_event_school",
        "checkout_id",
        "payments_checkout_sessions",
    ),
    (
        "payments_reconciliation_cases",
        "fk_pay_recon_payment_school",
        "payment_id",
        "payments_payments",
    ),
    (
        "payments_allocations",
        "fk_pay_alloc_payment_school",
        "payment_id",
        "payments_payments",
    ),
    (
        "payments_allocations",
        "fk_pay_alloc_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "payments_allocations",
        "fk_pay_alloc_case_school",
        "reconciliation_case_id",
        "payments_reconciliation_cases",
    ),
    (
        "payments_allocation_reversals",
        "fk_pay_alloc_rev_school",
        "allocation_id",
        "payments_allocations",
    ),
    (
        "payments_payment_reversals",
        "fk_pay_payment_rev_school",
        "payment_id",
        "payments_payments",
    ),
    (
        "payments_refund_requests",
        "fk_pay_refund_payment_school",
        "payment_id",
        "payments_payments",
    ),
    (
        "payments_refund_status_events",
        "fk_pay_refund_event_school",
        "refund_request_id",
        "payments_refund_requests",
    ),
    (
        "payments_receipt_scan_events",
        "fk_pay_scan_receipt_school",
        "receipt_id",
        "payments_receipt_uploads",
    ),
    (
        "payments_receipt_ocr_suggestions",
        "fk_pay_ocr_receipt_school",
        "receipt_id",
        "payments_receipt_uploads",
    ),
    (
        "payments_receipt_reviews",
        "fk_pay_review_receipt_school",
        "receipt_id",
        "payments_receipt_uploads",
    ),
    (
        "payments_receipt_reviews",
        "fk_pay_review_suggestion_school",
        "suggestion_id",
        "payments_receipt_ocr_suggestions",
    ),
    (
        "payments_reconciliation_decisions",
        "fk_pay_decision_case_school",
        "reconciliation_case_id",
        "payments_reconciliation_cases",
    ),
    (
        "payments_reconciliation_decisions",
        "fk_pay_decision_invoice_school",
        "invoice_id",
        "billing_invoices",
    ),
    (
        "payments_reconciliation_decisions",
        "fk_pay_decision_alloc_school",
        "allocation_id",
        "payments_allocations",
    ),
    (
        "payments_settlement_transactions",
        "fk_pay_settle_tx_school",
        "settlement_id",
        "payments_settlement_snapshots",
    ),
)


def enable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    statements = [
        """
        CREATE OR REPLACE FUNCTION payments_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = '55000';
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_checkout_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'checkout sessions cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.invoice_id IS DISTINCT FROM NEW.invoice_id
                OR OLD.payment_link_id IS DISTINCT FROM NEW.payment_link_id
                OR OLD.reference IS DISTINCT FROM NEW.reference
                OR OLD.idempotency_key_digest IS DISTINCT FROM NEW.idempotency_key_digest
                OR OLD.amount_kobo IS DISTINCT FROM NEW.amount_kobo
                OR OLD.currency IS DISTINCT FROM NEW.currency
                OR OLD.recipient_email_digest IS DISTINCT FROM NEW.recipient_email_digest
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'checkout source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status = 'succeeded' AND OLD IS DISTINCT FROM NEW THEN
                RAISE EXCEPTION 'successful checkouts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status IN ('expired', 'failed') AND NEW.status <> 'succeeded' THEN
                RAISE EXCEPTION 'terminal checkout may only accept late provider success'
                    USING ERRCODE = '55000';
            END IF;
            IF NEW.status = 'initialized'
                AND (
                    NEW.initialized_at IS NULL
                    OR NEW.authorization_url = ''
                    OR NEW.access_code = ''
                )
            THEN
                RAISE EXCEPTION 'initialized checkout requires provider evidence'
                    USING ERRCODE = '23514';
            END IF;
            IF NEW.status = 'succeeded' AND NEW.succeeded_at IS NULL THEN
                RAISE EXCEPTION 'successful checkout requires verification evidence'
                    USING ERRCODE = '23514';
            END IF;
            IF NEW.status = 'expired' AND NEW.expired_at IS NULL THEN
                RAISE EXCEPTION 'expired checkout requires expiry evidence'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_account_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'linked payment accounts cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.provider IS DISTINCT FROM NEW.provider
                OR OLD.provider_reference IS DISTINCT FROM NEW.provider_reference
                OR OLD.provider_id IS DISTINCT FROM NEW.provider_id
                OR OLD.linked_by_id IS DISTINCT FROM NEW.linked_by_id
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'linked payment-account identity is immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_receipt_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'receipt uploads cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.uploaded_by_id IS DISTINCT FROM NEW.uploaded_by_id
                OR OLD.storage_key IS DISTINCT FROM NEW.storage_key
                OR OLD.storage_version_id IS DISTINCT FROM NEW.storage_version_id
                OR OLD.filename_digest IS DISTINCT FROM NEW.filename_digest
                OR OLD.checksum_sha256 IS DISTINCT FROM NEW.checksum_sha256
                OR OLD.byte_size IS DISTINCT FROM NEW.byte_size
                OR OLD.content_type IS DISTINCT FROM NEW.content_type
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'receipt source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status IN ('reviewed', 'rejected', 'infected')
                AND OLD IS DISTINCT FROM NEW
            THEN
                RAISE EXCEPTION 'terminal receipt is immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_reconciliation_case_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'reconciliation cases cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.payment_id IS DISTINCT FROM NEW.payment_id
                OR OLD.reason_code IS DISTINCT FROM NEW.reason_code
                OR OLD.amount_kobo IS DISTINCT FROM NEW.amount_kobo
                OR OLD.detail IS DISTINCT FROM NEW.detail
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
            THEN
                RAISE EXCEPTION 'reconciliation source facts are immutable'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.status = 'resolved' AND OLD IS DISTINCT FROM NEW THEN
                RAISE EXCEPTION 'resolved reconciliation case is immutable'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_cursor_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'reconciliation cursors cannot be deleted'
                    USING ERRCODE = '55000';
            END IF;
            IF OLD.school_id IS DISTINCT FROM NEW.school_id
                OR OLD.provider IS DISTINCT FROM NEW.provider
                OR OLD.created_at IS DISTINCT FROM NEW.created_at
                OR NEW.reconciled_through < OLD.reconciled_through
            THEN
                RAISE EXCEPTION 'reconciliation cursor cannot move backwards'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_allocation_capacity_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            payment_amount bigint;
            payment_reversed bigint;
            allocated bigint;
            allocation_reversed bigint;
            invoice_balance bigint;
            invoice_state text;
        BEGIN
            PERFORM 1 FROM payments_payments WHERE id = NEW.payment_id FOR UPDATE;
            PERFORM 1 FROM billing_invoices WHERE id = NEW.invoice_id FOR UPDATE;
            SELECT amount_kobo INTO payment_amount
            FROM payments_payments
            WHERE id = NEW.payment_id AND school_id = NEW.school_id;
            SELECT balance_kobo, state INTO invoice_balance, invoice_state
            FROM billing_invoices
            WHERE id = NEW.invoice_id AND school_id = NEW.school_id;
            IF payment_amount IS NULL OR invoice_balance IS NULL THEN
                RAISE EXCEPTION 'allocation tenant identity is inconsistent'
                    USING ERRCODE = '23503';
            END IF;
            SELECT COALESCE(SUM(amount_kobo), 0) INTO payment_reversed
            FROM payments_payment_reversals
            WHERE payment_id = NEW.payment_id;
            SELECT COALESCE(SUM(amount_kobo), 0) INTO allocated
            FROM payments_allocations
            WHERE payment_id = NEW.payment_id;
            SELECT COALESCE(SUM(r.amount_kobo), 0) INTO allocation_reversed
            FROM payments_allocation_reversals r
            JOIN payments_allocations a ON a.id = r.allocation_id
            WHERE a.payment_id = NEW.payment_id;
            IF NEW.amount_kobo > (
                payment_amount - payment_reversed - allocated + allocation_reversed
            ) THEN
                RAISE EXCEPTION 'allocation exceeds available payment'
                    USING ERRCODE = '23514';
            END IF;
            IF invoice_state IN ('draft', 'void') OR NEW.amount_kobo > invoice_balance THEN
                RAISE EXCEPTION 'allocation exceeds payable invoice balance'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_allocation_reversal_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            allocation_amount bigint;
            already_reversed bigint;
            allocation_school uuid;
        BEGIN
            PERFORM 1 FROM payments_allocations WHERE id = NEW.allocation_id FOR UPDATE;
            SELECT amount_kobo, school_id INTO allocation_amount, allocation_school
            FROM payments_allocations WHERE id = NEW.allocation_id;
            SELECT COALESCE(SUM(amount_kobo), 0) INTO already_reversed
            FROM payments_allocation_reversals
            WHERE allocation_id = NEW.allocation_id;
            IF allocation_school IS DISTINCT FROM NEW.school_id THEN
                RAISE EXCEPTION 'allocation reversal tenant identity is inconsistent'
                    USING ERRCODE = '23503';
            END IF;
            IF NEW.amount_kobo > allocation_amount - already_reversed THEN
                RAISE EXCEPTION 'allocation reversal exceeds active allocation'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION payments_payment_reversal_guard()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            payment_amount bigint;
            already_reversed bigint;
            payment_school uuid;
        BEGIN
            PERFORM 1 FROM payments_payments WHERE id = NEW.payment_id FOR UPDATE;
            SELECT amount_kobo, school_id INTO payment_amount, payment_school
            FROM payments_payments WHERE id = NEW.payment_id;
            SELECT COALESCE(SUM(amount_kobo), 0) INTO already_reversed
            FROM payments_payment_reversals
            WHERE payment_id = NEW.payment_id;
            IF payment_school IS DISTINCT FROM NEW.school_id THEN
                RAISE EXCEPTION 'payment reversal tenant identity is inconsistent'
                    USING ERRCODE = '23503';
            END IF;
            IF NEW.amount_kobo > payment_amount - already_reversed THEN
                RAISE EXCEPTION 'payment reversal exceeds payment amount'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE TRIGGER trg_pay_checkout_guard
        BEFORE UPDATE OR DELETE ON payments_checkout_sessions
        FOR EACH ROW EXECUTE FUNCTION payments_checkout_guard()
        """,
        """
        CREATE TRIGGER trg_pay_account_guard
        BEFORE UPDATE OR DELETE ON payments_school_accounts
        FOR EACH ROW EXECUTE FUNCTION payments_account_guard()
        """,
        """
        CREATE TRIGGER trg_pay_receipt_guard
        BEFORE UPDATE OR DELETE ON payments_receipt_uploads
        FOR EACH ROW EXECUTE FUNCTION payments_receipt_guard()
        """,
        """
        CREATE TRIGGER trg_pay_recon_case_guard
        BEFORE UPDATE OR DELETE ON payments_reconciliation_cases
        FOR EACH ROW EXECUTE FUNCTION payments_reconciliation_case_guard()
        """,
        """
        CREATE TRIGGER trg_pay_cursor_guard
        BEFORE UPDATE OR DELETE ON payments_reconciliation_cursors
        FOR EACH ROW EXECUTE FUNCTION payments_cursor_guard()
        """,
        """
        CREATE TRIGGER trg_pay_allocation_capacity
        BEFORE INSERT ON payments_allocations
        FOR EACH ROW EXECUTE FUNCTION payments_allocation_capacity_guard()
        """,
        """
        CREATE TRIGGER trg_pay_allocation_reversal_capacity
        BEFORE INSERT ON payments_allocation_reversals
        FOR EACH ROW EXECUTE FUNCTION payments_allocation_reversal_guard()
        """,
        """
        CREATE TRIGGER trg_pay_payment_reversal_capacity
        BEFORE INSERT ON payments_payment_reversals
        FOR EACH ROW EXECUTE FUNCTION payments_payment_reversal_guard()
        """,
    ]
    for table in APPEND_ONLY_TABLES:
        trigger = f"trg_{table[:48]}_append"
        statements.append(
            f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION payments_reject_mutation()
            """
        )
    for table, constraint, column, parent in COMPOSITE_FOREIGN_KEYS:
        statements.append(
            f"""
            ALTER TABLE {table}
            ADD CONSTRAINT {constraint}
            FOREIGN KEY ({column}, school_id)
            REFERENCES {parent} (id, school_id)
            DEFERRABLE INITIALLY IMMEDIATE
            """
        )
    for table in TENANT_TABLES:
        policy = f"{table[:48]}_tenant_policy"
        statements.extend(
            (
                f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
                f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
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
            )
        )
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def disable_postgres_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in TENANT_TABLES:
            policy = f"{table[:48]}_tenant_policy"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        for table, constraint, _, _ in COMPOSITE_FOREIGN_KEYS:
            cursor.execute(
                f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}"
            )
        for table in APPEND_ONLY_TABLES:
            trigger = f"trg_{table[:48]}_append"
            cursor.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_checkout_guard "
            "ON payments_checkout_sessions"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_account_guard ON payments_school_accounts"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_receipt_guard ON payments_receipt_uploads"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_recon_case_guard "
            "ON payments_reconciliation_cases"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_cursor_guard "
            "ON payments_reconciliation_cursors"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_allocation_capacity "
            "ON payments_allocations"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_allocation_reversal_capacity "
            "ON payments_allocation_reversals"
        )
        cursor.execute(
            "DROP TRIGGER IF EXISTS trg_pay_payment_reversal_capacity "
            "ON payments_payment_reversals"
        )
        for function in (
            "payments_reject_mutation",
            "payments_checkout_guard",
            "payments_account_guard",
            "payments_receipt_guard",
            "payments_reconciliation_case_guard",
            "payments_cursor_guard",
            "payments_allocation_capacity_guard",
            "payments_allocation_reversal_guard",
            "payments_payment_reversal_guard",
        ):
            cursor.execute(f"DROP FUNCTION IF EXISTS {function}()")


class Migration(migrations.Migration):
    dependencies = [("payments", "0001_initial")]

    operations = [
        migrations.RunPython(
            enable_postgres_security,
            reverse_code=disable_postgres_security,
        )
    ]
