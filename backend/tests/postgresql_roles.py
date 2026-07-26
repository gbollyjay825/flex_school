from __future__ import annotations

import os
from dataclasses import dataclass

import pytest
from django.core.management import call_command
from django.db import connection


@dataclass(frozen=True)
class RuntimeRoles:
    api: str
    worker: str


def configured_runtime_roles() -> RuntimeRoles:
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL-only database security test")
    api_role = os.getenv(
        "FLEXSCHOOLS_TEST_API_ROLE",
        os.getenv("FLEXSCHOOLS_TEST_RUNTIME_ROLE", ""),
    )
    worker_role = os.getenv("FLEXSCHOOLS_TEST_WORKER_ROLE", "")
    if not api_role or not worker_role:
        pytest.skip("FLEXSCHOOLS_TEST_API_ROLE and FLEXSCHOOLS_TEST_WORKER_ROLE must be configured")
    for variable, role in (
        ("FLEXSCHOOLS_TEST_API_ROLE", api_role),
        ("FLEXSCHOOLS_TEST_WORKER_ROLE", worker_role),
    ):
        if not role.replace("_", "").isalnum() or not role[0].isalpha():
            pytest.fail(f"{variable} has an invalid identifier")
    if api_role == worker_role:
        pytest.fail("PostgreSQL API and worker test roles must be distinct")
    return RuntimeRoles(api=api_role, worker=worker_role)


def apply_runtime_role_grants() -> RuntimeRoles:
    roles = configured_runtime_roles()
    call_command(
        "configure_database_roles",
        api_role=roles.api,
        worker_role=roles.worker,
        verbosity=0,
    )
    return roles
