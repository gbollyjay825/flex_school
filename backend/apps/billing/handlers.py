from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from apps.billing.services import process_invoice_batch
from apps.billing.topics import BATCH_ISSUE_TOPIC
from apps.jobs.registry import job_handler


@job_handler(BATCH_ISSUE_TOPIC)
def issue_invoice_batch(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    del headers
    run = process_invoice_batch(
        school_id=UUID(str(payload["school_id"])),
        batch_id=UUID(str(payload["batch_id"])),
        run_id=UUID(str(payload["run_id"])),
    )
    batch = run.batch
    return {
        "external_id": str(run.id),
        "status": str(run.status),
        "processed_count": batch.processed_recipients,
        "failed_count": batch.failed_recipients,
    }
