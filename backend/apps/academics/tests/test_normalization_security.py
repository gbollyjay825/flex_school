# ruff: noqa: S101

from __future__ import annotations

import importlib

import pytest

from apps.academics.migrations import __name__ as migrations_package
from apps.academics.normalization import normalize_email, normalize_phone


def test_guardian_identity_normalization_is_exact_and_deterministic() -> None:
    assert normalize_email(" Parent@Example.COM ") == "parent@example.com"
    assert normalize_phone("0801 234 5678") == "+2348012345678"
    assert normalize_phone("002348012345678") == "+2348012345678"
    with pytest.raises(ValueError, match="E.164"):
        normalize_phone("08012")


def test_postgres_security_migration_covers_every_tenant_table() -> None:
    migration = importlib.import_module(f"{migrations_package}.0002_postgres_tenant_security")
    assert set(migration.TENANT_TABLES) == {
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
    }
    assert set(migration.ARCHIVE_ONLY_TABLES) < set(migration.TENANT_TABLES)
    assert len(migration.COMPOSITE_FOREIGN_KEYS) == 10
