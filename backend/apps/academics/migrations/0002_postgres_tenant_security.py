from __future__ import annotations

from django.db import migrations

TENANT_TABLES = (
    "academics_academic_years",
    "academics_terms",
    "academics_year_groups",
    "academics_classes",
    "academics_students",
    "academics_guardians",
    "academics_student_guardians",
    "academics_enrolments",
    "academics_class_teachers",
    "academics_data_revisions",
    "academics_student_import_jobs",
    "academics_student_import_rows",
)

ARCHIVE_ONLY_TABLES = (
    "academics_academic_years",
    "academics_terms",
    "academics_year_groups",
    "academics_classes",
    "academics_students",
    "academics_guardians",
    "academics_student_guardians",
    "academics_enrolments",
    "academics_class_teachers",
)

COMPOSITE_FOREIGN_KEYS = (
    (
        "fk_term_year_school",
        "academics_terms",
        "academic_year_id",
        "academics_academic_years",
    ),
    (
        "fk_class_year_school",
        "academics_classes",
        "academic_year_id",
        "academics_academic_years",
    ),
    (
        "fk_class_group_school",
        "academics_classes",
        "year_group_id",
        "academics_year_groups",
    ),
    (
        "fk_class_teacher_class_school",
        "academics_class_teachers",
        "school_class_id",
        "academics_classes",
    ),
    (
        "fk_relation_student_school",
        "academics_student_guardians",
        "student_id",
        "academics_students",
    ),
    (
        "fk_relation_guardian_school",
        "academics_student_guardians",
        "guardian_id",
        "academics_guardians",
    ),
    (
        "fk_enrolment_student_school",
        "academics_enrolments",
        "student_id",
        "academics_students",
    ),
    (
        "fk_enrolment_year_school",
        "academics_enrolments",
        "academic_year_id",
        "academics_academic_years",
    ),
    (
        "fk_enrolment_class_school",
        "academics_enrolments",
        "school_class_id",
        "academics_classes",
    ),
    (
        "fk_import_row_job_school",
        "academics_student_import_rows",
        "import_job_id",
        "academics_student_import_jobs",
    ),
)


def enable_postgres_tenant_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for name, table, column, referenced_table in COMPOSITE_FOREIGN_KEYS:
            cursor.execute(
                f"""
                ALTER TABLE {table}
                ADD CONSTRAINT {name}
                FOREIGN KEY ({column}, school_id)
                REFERENCES {referenced_table} (id, school_id)
                DEFERRABLE INITIALLY DEFERRED
                """
            )
        cursor.execute(
            """
            CREATE OR REPLACE FUNCTION flexschools_academics_reject_delete()
            RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'academic records must be archived rather than deleted'
                    USING ERRCODE = '55000';
            END;
            $$
            """
        )
        for table in ARCHIVE_ONLY_TABLES:
            cursor.execute(
                f"""
                CREATE TRIGGER trg_{table}_reject_delete
                BEFORE DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION flexschools_academics_reject_delete()
                """
            )
        for table in TENANT_TABLES:
            policy = f"{table}_tenant_policy"
            cursor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            cursor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            cursor.execute(
                f"""
                CREATE POLICY {policy} ON {table}
                USING (
                    current_setting('flexschools.platform_access', true) = 'on'
                    OR school_id =
                        NULLIF(current_setting('flexschools.school_id', true), '')::uuid
                )
                WITH CHECK (
                    current_setting('flexschools.platform_access', true) = 'on'
                    OR school_id =
                        NULLIF(current_setting('flexschools.school_id', true), '')::uuid
                )
                """
            )


def disable_postgres_tenant_security(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in TENANT_TABLES:
            policy = f"{table}_tenant_policy"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        for table in ARCHIVE_ONLY_TABLES:
            cursor.execute(f"DROP TRIGGER IF EXISTS trg_{table}_reject_delete ON {table}")
        cursor.execute("DROP FUNCTION IF EXISTS flexschools_academics_reject_delete()")
        for name, table, _, _ in reversed(COMPOSITE_FOREIGN_KEYS):
            cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")


class Migration(migrations.Migration):
    dependencies = [
        ("academics", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            enable_postgres_tenant_security,
            reverse_code=disable_postgres_tenant_security,
        )
    ]
