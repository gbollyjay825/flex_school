#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

if __package__ in {None, ""}:
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from performance.common import (
    HarnessError,
    nearest_rank_percentile,
    read_json_file,
    render_template,
    request,
    require_disposable_staging,
    require_release_sha,
    utc_now,
    write_evidence,
)

READ_P95_LIMIT_MS = 500.0
WRITE_P95_LIMIT_MS = 1000.0
ERROR_RATE_LIMIT_PERCENT = 1.0
MINIMUM_CONCURRENCY = 100


@dataclass(frozen=True)
class StaffCredential:
    staff_id: str
    school_id: str
    access_token: str


@dataclass(frozen=True)
class Sample:
    latency_ms: float
    status: int | None
    succeeded: bool
    failure: str | None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the G3 API read/write load gate against disposable staging.",
    )
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--release-sha", required=True)
    parser.add_argument("--credentials-file", required=True)
    parser.add_argument("--read-path-template", required=True)
    parser.add_argument("--write-path-template", required=True)
    parser.add_argument("--write-body-template-file", required=True)
    parser.add_argument("--write-method", choices=("POST", "PATCH", "PUT"), default="POST")
    parser.add_argument("--concurrency", type=int, default=100)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    parser.add_argument("--output", required=True)
    return parser.parse_args()


def _credentials(value: Any, concurrency: int) -> list[StaffCredential]:
    if not isinstance(value, list):
        raise HarnessError("credentials file must contain a JSON array.")
    credentials: list[StaffCredential] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise HarnessError(f"credential {index} must be an object.")
        staff_id = item.get("staff_id")
        school_id = item.get("school_id")
        token = item.get("access_token")
        if (
            not isinstance(staff_id, str)
            or re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", staff_id) is None
        ):
            raise HarnessError(f"credential {index} has an invalid opaque staff_id.")
        try:
            parsed_school_id = str(uuid.UUID(str(school_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise HarnessError(f"credential {index} has an invalid school_id.") from exc
        if not isinstance(token, str) or len(token.strip()) < 20:
            raise HarnessError(f"credential {index} has an invalid access token.")
        credentials.append(
            StaffCredential(
                staff_id=staff_id,
                school_id=parsed_school_id,
                access_token=token.strip(),
            )
        )
    if len(credentials) < concurrency:
        raise HarnessError(
            f"credentials file has {len(credentials)} staff identities; {concurrency} are required."
        )
    selected = credentials[:concurrency]
    if len({item.staff_id for item in selected}) != concurrency:
        raise HarnessError("staff_id values must be unique for every concurrent staff identity.")
    if len({item.access_token for item in selected}) != concurrency:
        raise HarnessError("access tokens must be unique for every concurrent staff identity.")
    if len({item.school_id for item in selected}) != 1:
        raise HarnessError(
            "all concurrent staff identities must belong to the same staging school."
        )
    return selected


def _one_request(
    *,
    base_url: str,
    credential: StaffCredential,
    path_template: str,
    method: str,
    body_template: Any | None,
    iteration: int,
    expected_statuses: set[int],
    timeout_seconds: float,
    start_barrier: threading.Barrier,
) -> Sample:
    request_id = str(uuid.uuid4())
    idempotency_key = str(uuid.uuid4())
    replacements = {
        "idempotency_key": idempotency_key,
        "iteration": str(iteration),
        "request_id": request_id,
        "school_id": credential.school_id,
        "staff_id": credential.staff_id,
    }
    path = render_template(path_template, replacements)
    body = render_template(body_template, replacements) if body_template is not None else None
    try:
        start_barrier.wait(timeout=60)
    except threading.BrokenBarrierError:
        return Sample(
            latency_ms=0,
            status=None,
            succeeded=False,
            failure="concurrency_barrier_failed",
        )
    started = time.perf_counter()
    try:
        response = request(
            base_url=base_url,
            path=path,
            token=credential.access_token,
            method=method,
            body=body,
            headers={
                "Idempotency-Key": idempotency_key,
                "X-Request-ID": request_id,
                "X-School-ID": credential.school_id,
            },
            timeout_seconds=timeout_seconds,
        )
        latency_ms = (time.perf_counter() - started) * 1000
        succeeded = response.status in expected_statuses
        return Sample(
            latency_ms=latency_ms,
            status=response.status,
            succeeded=succeeded,
            failure=None if succeeded else f"http_{response.status}",
        )
    except HarnessError as exc:
        return Sample(
            latency_ms=(time.perf_counter() - started) * 1000,
            status=None,
            succeeded=False,
            failure=str(exc),
        )


def _wave(
    *,
    executor: ThreadPoolExecutor,
    base_url: str,
    credentials: list[StaffCredential],
    path_template: str,
    method: str,
    body_template: Any | None,
    iteration: int,
    expected_statuses: set[int],
    timeout_seconds: float,
) -> list[Sample]:
    start_barrier = threading.Barrier(len(credentials))
    futures = [
        executor.submit(
            _one_request,
            base_url=base_url,
            credential=credential,
            path_template=path_template,
            method=method,
            body_template=body_template,
            iteration=iteration,
            expected_statuses=expected_statuses,
            timeout_seconds=timeout_seconds,
            start_barrier=start_barrier,
        )
        for credential in credentials
    ]
    return [future.result() for future in futures]


def _sample_evidence(sample: Sample) -> dict[str, object]:
    return {
        "failure": sample.failure,
        "latency_ms": round(sample.latency_ms, 3),
        "status": sample.status,
        "succeeded": sample.succeeded,
    }


def main() -> int:
    args = parse_args()
    if args.concurrency < MINIMUM_CONCURRENCY:
        raise HarnessError(f"concurrency must be at least {MINIMUM_CONCURRENCY}.")
    if args.iterations < 1:
        raise HarnessError("iterations must be at least 1.")
    if args.timeout_seconds <= 0:
        raise HarnessError("timeout-seconds must be positive.")
    if not args.read_path_template.startswith("/api/v1/"):
        raise HarnessError("read-path-template must target /api/v1/.")
    if not args.write_path_template.startswith("/api/v1/"):
        raise HarnessError("write-path-template must target /api/v1/.")

    base_url = require_disposable_staging(args.base_url)
    release_sha = require_release_sha(args.release_sha)
    credential_data = read_json_file(args.credentials_file, private=True)
    credentials = _credentials(credential_data, args.concurrency)
    write_body = read_json_file(args.write_body_template_file)

    read_samples: list[Sample] = []
    write_samples: list[Sample] = []
    started_at = utc_now()
    started = time.perf_counter()
    with ThreadPoolExecutor(
        max_workers=args.concurrency,
        thread_name_prefix="g3-staff",
    ) as executor:
        for iteration in range(args.iterations):
            read_samples.extend(
                _wave(
                    executor=executor,
                    base_url=base_url,
                    credentials=credentials,
                    path_template=args.read_path_template,
                    method="GET",
                    body_template=None,
                    iteration=iteration,
                    expected_statuses={200},
                    timeout_seconds=args.timeout_seconds,
                )
            )
            write_samples.extend(
                _wave(
                    executor=executor,
                    base_url=base_url,
                    credentials=credentials,
                    path_template=args.write_path_template,
                    method=args.write_method,
                    body_template=write_body,
                    iteration=iteration,
                    expected_statuses={200, 201, 202, 204},
                    timeout_seconds=args.timeout_seconds,
                )
            )

    all_samples = read_samples + write_samples
    errors = [sample for sample in all_samples if not sample.succeeded]
    read_p95_ms = nearest_rank_percentile(
        [sample.latency_ms for sample in read_samples],
        95,
    )
    write_p95_ms = nearest_rank_percentile(
        [sample.latency_ms for sample in write_samples],
        95,
    )
    error_rate_percent = (len(errors) / len(all_samples)) * 100
    passed = (
        read_p95_ms <= READ_P95_LIMIT_MS
        and write_p95_ms <= WRITE_P95_LIMIT_MS
        and error_rate_percent < ERROR_RATE_LIMIT_PERCENT
    )
    failure_counts = Counter(sample.failure or "unknown" for sample in errors)
    evidence = {
        "schema_version": 1,
        "harness": "api_load",
        "release_sha": release_sha,
        "staging_base_url": base_url,
        "started_at": started_at,
        "completed_at": utc_now(),
        "duration_seconds": round(time.perf_counter() - started, 3),
        "workload": {
            "concurrency": args.concurrency,
            "iterations_per_staff": args.iterations,
            "read_requests": len(read_samples),
            "unique_staff_credentials": len(credentials),
            "write_requests": len(write_samples),
        },
        "metrics": {
            "error_count": len(errors),
            "error_rate_percent": round(error_rate_percent, 6),
            "read_p95_ms": round(read_p95_ms, 3),
            "write_p95_ms": round(write_p95_ms, 3),
        },
        "samples": {
            "reads": [_sample_evidence(sample) for sample in read_samples],
            "writes": [_sample_evidence(sample) for sample in write_samples],
        },
        "failures": dict(sorted(failure_counts.items())),
        "thresholds": {
            "error_rate_percent_strictly_less_than": ERROR_RATE_LIMIT_PERCENT,
            "minimum_concurrency": MINIMUM_CONCURRENCY,
            "read_p95_ms_max": READ_P95_LIMIT_MS,
            "write_p95_ms_max": WRITE_P95_LIMIT_MS,
        },
        "passed": passed,
    }
    output = write_evidence(args.output, evidence)
    print(f"API load evidence written to {output}.")
    if not passed:
        print("G3 API load thresholds failed.", file=sys.stderr)
        return 1
    print("G3 API load thresholds passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except HarnessError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(2) from error
