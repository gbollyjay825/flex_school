#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
import time
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from performance.common import (
    HarnessError,
    read_json_file,
    request,
    require_disposable_staging,
    require_json_object,
    require_release_sha,
    utc_now,
    write_evidence,
)

REQUIRED_INVOICE_COUNT = 5000
DURATION_LIMIT_SECONDS = 600.0
TERMINAL_BATCH_STATUSES = {"completed", "partial_failure", "failed", "cancelled"}


@dataclass(frozen=True)
class BatchCredential:
    access_token: str
    fee_schedule_id: str
    school_id: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Issue and verify one real 5,000-invoice batch on disposable staging.",
    )
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--release-sha", required=True)
    parser.add_argument("--credentials-file", required=True)
    parser.add_argument("--student-ids-file", required=True)
    parser.add_argument("--due-date", required=True)
    parser.add_argument("--poll-interval-seconds", type=float, default=2.0)
    parser.add_argument("--poll-timeout-seconds", type=float, default=600.0)
    parser.add_argument("--request-timeout-seconds", type=float, default=30.0)
    parser.add_argument("--output", required=True)
    return parser.parse_args()


def _uuid(value: Any, field: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError) as exc:
        raise HarnessError(f"{field} must be a UUID.") from exc


def _credential(value: Any) -> BatchCredential:
    if not isinstance(value, dict):
        raise HarnessError("credentials file must contain a JSON object.")
    token = value.get("access_token")
    if not isinstance(token, str) or len(token.strip()) < 20:
        raise HarnessError("credentials file has an invalid access_token.")
    return BatchCredential(
        access_token=token.strip(),
        fee_schedule_id=_uuid(value.get("fee_schedule_id"), "fee_schedule_id"),
        school_id=_uuid(value.get("school_id"), "school_id"),
    )


def _student_ids(value: Any) -> list[str]:
    raw = value.get("student_ids") if isinstance(value, dict) else value
    if not isinstance(raw, list):
        raise HarnessError("student IDs file must be an array or an object with student_ids.")
    identifiers = [_uuid(item, f"student_ids[{index}]") for index, item in enumerate(raw)]
    if len(identifiers) != REQUIRED_INVOICE_COUNT:
        raise HarnessError(
            f"student IDs file must contain exactly {REQUIRED_INVOICE_COUNT} identifiers."
        )
    if len(set(identifiers)) != REQUIRED_INVOICE_COUNT:
        raise HarnessError("student IDs must be unique.")
    return identifiers


def _api_object(
    *,
    base_url: str,
    credential: BatchCredential,
    path: str,
    method: str = "GET",
    body: Any | None = None,
    idempotency_key: str | None = None,
    expected_statuses: Collection[int] = frozenset({200}),
    timeout_seconds: float,
) -> dict[str, Any]:
    headers = {
        "X-Request-ID": str(uuid.uuid4()),
        "X-School-ID": credential.school_id,
    }
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    result = request(
        base_url=base_url,
        path=path,
        token=credential.access_token,
        method=method,
        body=body,
        headers=headers,
        timeout_seconds=timeout_seconds,
    )
    return require_json_object(result, set(expected_statuses))


def _invoice_page(
    *,
    base_url: str,
    credential: BatchCredential,
    cursor: str | None,
    timeout_seconds: float,
) -> dict[str, Any]:
    query = {"page_size": "100"}
    if cursor:
        query["cursor"] = cursor
    path = f"/api/v1/schools/{credential.school_id}/invoices?{urlencode(query)}"
    page = _api_object(
        base_url=base_url,
        credential=credential,
        path=path,
        timeout_seconds=timeout_seconds,
    )
    if not isinstance(page.get("items"), list):
        raise HarnessError("invoice collection response is missing items.")
    if not isinstance(page.get("has_more"), bool):
        raise HarnessError("invoice collection response is missing has_more.")
    next_cursor = page.get("next_cursor")
    if next_cursor is not None and not isinstance(next_cursor, str):
        raise HarnessError("invoice collection next_cursor must be a string or null.")
    if page["has_more"] != (next_cursor is not None):
        raise HarnessError("invoice collection cursor envelope is inconsistent.")
    return page


def _all_invoices(
    *,
    base_url: str,
    credential: BatchCredential,
    timeout_seconds: float,
) -> list[dict[str, Any]]:
    invoices: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    for _ in range(100):
        page = _invoice_page(
            base_url=base_url,
            credential=credential,
            cursor=cursor,
            timeout_seconds=timeout_seconds,
        )
        for item in page["items"]:
            if not isinstance(item, dict):
                raise HarnessError("invoice collection contains a non-object item.")
            invoices.append(item)
        cursor = page["next_cursor"]
        if cursor is None:
            return invoices
        if cursor in seen_cursors:
            raise HarnessError("invoice collection repeated a cursor.")
        seen_cursors.add(cursor)
    raise HarnessError("invoice collection exceeded 100 pages.")


def _duplicates(invoices: list[dict[str, Any]]) -> dict[str, int]:
    fields = ("id", "invoice_number", "student_id")
    counts: dict[str, int] = {}
    for field in fields:
        values = [item.get(field) for item in invoices]
        if any(not isinstance(value, str) or not value for value in values):
            raise HarnessError(f"invoice collection has a missing {field}.")
        counts[field] = len(values) - len(set(values))
    return counts


def main() -> int:
    args = parse_args()
    base_url = require_disposable_staging(args.base_url)
    release_sha = require_release_sha(args.release_sha)
    if not 0 < args.poll_interval_seconds <= 30:
        raise HarnessError("poll-interval-seconds must be greater than zero and at most 30.")
    if not 0 < args.poll_timeout_seconds <= DURATION_LIMIT_SECONDS:
        raise HarnessError(
            f"poll-timeout-seconds must be greater than zero and at most "
            f"{DURATION_LIMIT_SECONDS:.0f}."
        )
    if args.request_timeout_seconds <= 0:
        raise HarnessError("request-timeout-seconds must be positive.")
    try:
        due_date = date.fromisoformat(args.due_date).isoformat()
    except ValueError as exc:
        raise HarnessError("due-date must use YYYY-MM-DD.") from exc

    credential = _credential(read_json_file(args.credentials_file, private=True))
    student_ids = _student_ids(read_json_file(args.student_ids_file, private=True))
    initial_page = _invoice_page(
        base_url=base_url,
        credential=credential,
        cursor=None,
        timeout_seconds=args.request_timeout_seconds,
    )
    if initial_page["items"] or initial_page["has_more"]:
        raise HarnessError(
            "the staging school already has invoices; use an empty dedicated school so "
            "batch ownership and duplicates can be proven."
        )

    batch_path = f"/api/v1/schools/{credential.school_id}/invoice-batches"
    run_nonce = str(uuid.uuid4())
    batch = _api_object(
        base_url=base_url,
        credential=credential,
        path=batch_path,
        method="POST",
        body={
            "fee_schedule_id": credential.fee_schedule_id,
            "name": f"G3 5000 {release_sha[:12]} {run_nonce[:8]}",
            "due_date": due_date,
            "notes": "Disposable staging G3 performance evidence.",
        },
        idempotency_key=f"g3-create-{run_nonce}",
        expected_statuses={201},
        timeout_seconds=args.request_timeout_seconds,
    )
    batch_id = _uuid(batch.get("id"), "created batch id")
    batch_detail_path = f"{batch_path}/{batch_id}"
    preview = _api_object(
        base_url=base_url,
        credential=credential,
        path=f"{batch_detail_path}/preview",
        method="POST",
        body={"student_ids": student_ids},
        idempotency_key=f"g3-preview-{run_nonce}",
        expected_statuses={200},
        timeout_seconds=max(args.request_timeout_seconds, 120),
    )
    if preview.get("status") != "previewed":
        raise HarnessError("batch preview did not enter previewed status.")
    if preview.get("total_recipients") != REQUIRED_INVOICE_COUNT:
        raise HarnessError("batch preview did not resolve exactly 5,000 recipients.")

    started_at = utc_now()
    issue_started = time.perf_counter()
    _api_object(
        base_url=base_url,
        credential=credential,
        path=f"{batch_detail_path}/issue",
        method="POST",
        idempotency_key=f"g3-issue-{run_nonce}",
        expected_statuses={202},
        timeout_seconds=args.request_timeout_seconds,
    )
    deadline = issue_started + args.poll_timeout_seconds
    next_progress = issue_started
    final_batch: dict[str, Any] | None = None
    timed_out = False
    while True:
        now = time.perf_counter()
        if now > deadline:
            timed_out = True
            break
        final_batch = _api_object(
            base_url=base_url,
            credential=credential,
            path=batch_detail_path,
            timeout_seconds=args.request_timeout_seconds,
        )
        status = final_batch.get("status")
        if status in TERMINAL_BATCH_STATUSES:
            break
        if now >= next_progress:
            processed = final_batch.get("processed_recipients", 0)
            print(
                f"Batch {batch_id}: status={status}, processed={processed}/5000, "
                f"elapsed={now - issue_started:.1f}s",
                flush=True,
            )
            next_progress = now + 30
        remaining = deadline - time.perf_counter()
        if remaining > 0:
            time.sleep(min(args.poll_interval_seconds, remaining))

    duration_seconds_raw = time.perf_counter() - issue_started
    invoices: list[dict[str, Any]] = []
    duplicate_fields = {"id": 0, "invoice_number": 0, "student_id": 0}
    missing_student_count: int | None = None
    unexpected_student_count: int | None = None
    if not timed_out:
        invoices = _all_invoices(
            base_url=base_url,
            credential=credential,
            timeout_seconds=args.request_timeout_seconds,
        )
        duplicate_fields = _duplicates(invoices)
        actual_student_ids = {str(item["student_id"]) for item in invoices}
        expected_student_ids = set(student_ids)
        missing_student_count = len(expected_student_ids - actual_student_ids)
        unexpected_student_count = len(actual_student_ids - expected_student_ids)

    duplicate_count = max(duplicate_fields.values())
    final_status = "timeout" if timed_out else str((final_batch or {}).get("status"))
    invoice_count = len(invoices)
    counters_match = bool(
        final_batch
        and final_batch.get("total_recipients") == REQUIRED_INVOICE_COUNT
        and final_batch.get("processed_recipients") == REQUIRED_INVOICE_COUNT
        and final_batch.get("issued_recipients") == REQUIRED_INVOICE_COUNT
        and final_batch.get("failed_recipients") == 0
    )
    passed = (
        not timed_out
        and final_status == "completed"
        and duration_seconds_raw <= DURATION_LIMIT_SECONDS
        and counters_match
        and invoice_count == REQUIRED_INVOICE_COUNT
        and duplicate_count == 0
        and missing_student_count == 0
        and unexpected_student_count == 0
    )
    evidence = {
        "schema_version": 1,
        "harness": "invoice_batch_5000",
        "release_sha": release_sha,
        "staging_base_url": base_url,
        "started_at": started_at,
        "completed_at": utc_now(),
        "batch_id": batch_id,
        "batch_status": final_status,
        "workload": {
            "dedicated_school_was_empty": True,
            "requested_recipient_count": REQUIRED_INVOICE_COUNT,
        },
        "metrics": {
            "batch_counters_match": counters_match,
            "duplicate_count": duplicate_count,
            "duplicate_invoice_id_count": duplicate_fields["id"],
            "duplicate_invoice_number_count": duplicate_fields["invoice_number"],
            "duplicate_student_id_count": duplicate_fields["student_id"],
            "duration_seconds": round(duration_seconds_raw, 3),
            "invoice_count": invoice_count,
            "missing_student_count": missing_student_count,
            "unexpected_student_count": unexpected_student_count,
        },
        "thresholds": {
            "duplicate_count": 0,
            "duration_seconds_max": DURATION_LIMIT_SECONDS,
            "invoice_count": REQUIRED_INVOICE_COUNT,
        },
        "passed": passed,
    }
    output = write_evidence(args.output, evidence)
    print(f"5,000-invoice batch evidence written to {output}.")
    if not passed:
        print("G3 5,000-invoice batch threshold or invariant failed.", file=sys.stderr)
        return 1
    print("G3 5,000-invoice batch threshold and duplicate checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except HarnessError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(2) from error
