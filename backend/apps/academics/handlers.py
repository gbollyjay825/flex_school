from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from apps.academics.imports import process_import_job
from apps.jobs.registry import job_handler

STUDENT_IMPORT_PREVIEW_TOPIC = "academics.student_import.preview"


@job_handler(STUDENT_IMPORT_PREVIEW_TOPIC)
def preview_student_import(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    import_id = UUID(str(payload["import_id"]))
    school_id = UUID(str(payload["school_id"]))
    job = process_import_job(import_id, school_id=school_id)
    return {
        "status": job.status,
        "processed_count": job.processed_rows,
        "failed_count": job.error_rows,
    }
