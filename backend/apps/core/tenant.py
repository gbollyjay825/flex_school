from __future__ import annotations

import uuid

from django.db import connection


def _set_context(name: str, value: str) -> None:
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config(%s, %s, true)", [name, value])


def set_user_context(user_id: uuid.UUID) -> None:
    _set_context("flexschools.user_id", str(user_id))


def set_school_context(school_id: uuid.UUID) -> None:
    _set_context("flexschools.school_id", str(school_id))


def set_platform_context() -> None:
    _set_context("flexschools.platform_access", "on")
