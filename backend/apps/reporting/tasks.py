from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from celery import shared_task

from apps.jobs.registry import job_handler
from apps.reporting.services import (
    REPORT_TOPIC,
    expire_report_exports,
    generate_report_export,
)


@job_handler(REPORT_TOPIC)
def generate_report_export_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    return generate_report_export(
        export_id=UUID(str(payload["export_id"])),
        school_id=UUID(str(payload["school_id"])),
    )


@shared_task(name="reporting.expire_exports", ignore_result=True)  # type: ignore[misc]
def expire_exports() -> dict[str, int]:
    return expire_report_exports()
