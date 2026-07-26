#!/usr/bin/env python3
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from performance.common import (
    HarnessError,
    nearest_rank_percentile,
    read_json_file,
    require_release_sha,
    write_evidence,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate G3 artifacts and create the signed-UAT performance section.",
    )
    parser.add_argument("--release-sha", required=True)
    parser.add_argument("--api-evidence", required=True)
    parser.add_argument("--api-reference", required=True)
    parser.add_argument("--mobile-evidence", required=True)
    parser.add_argument("--mobile-reference", required=True)
    parser.add_argument("--batch-evidence", required=True)
    parser.add_argument("--batch-reference", required=True)
    parser.add_argument("--output", required=True)
    return parser.parse_args()


def _object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise HarnessError(f"{name} must be a JSON object.")
    return value


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):  # noqa: UP038
        raise HarnessError(f"{name} must be numeric.")
    rendered = float(value)
    if not math.isfinite(rendered) or rendered < 0:
        raise HarnessError(f"{name} must be finite and non-negative.")
    return rendered


def _integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise HarnessError(f"{name} must be a non-negative integer.")
    return int(value)


def _reference(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HarnessError(f"{name} must be a non-empty immutable evidence reference.")
    return value.strip()


def _list(value: Any, name: str) -> list[Any]:
    if not isinstance(value, list):
        raise HarnessError(f"{name} must be an array.")
    return value


def _api_samples(
    value: Any,
    name: str,
    expected_statuses: set[int],
) -> tuple[list[float], int]:
    samples = _list(value, name)
    latencies: list[float] = []
    error_count = 0
    for index, raw_sample in enumerate(samples):
        sample = _object(raw_sample, f"{name}[{index}]")
        latency = _number(sample.get("latency_ms"), f"{name}[{index}].latency_ms")
        status = sample.get("status")
        if status is not None and (isinstance(status, bool) or not isinstance(status, int)):
            raise HarnessError(f"{name}[{index}].status must be an integer or null.")
        succeeded = sample.get("succeeded")
        if not isinstance(succeeded, bool):
            raise HarnessError(f"{name}[{index}].succeeded must be boolean.")
        if succeeded != (status in expected_statuses):
            raise HarnessError(f"{name}[{index}] status and success outcome disagree.")
        if not succeeded:
            error_count += 1
        latencies.append(latency)
    return latencies, error_count


def _artifact(path: str, harness: str, release_sha: str) -> dict[str, Any]:
    document = _object(read_json_file(path, private=True), harness)
    if document.get("harness") != harness:
        raise HarnessError(f"{path} is not {harness} evidence.")
    if document.get("release_sha") != release_sha:
        raise HarnessError(f"{harness} evidence does not match the release SHA.")
    if document.get("passed") is not True:
        raise HarnessError(f"{harness} evidence is not passing.")
    return document


def main() -> int:
    args = parse_args()
    release_sha = require_release_sha(args.release_sha)
    api = _artifact(args.api_evidence, "api_load", release_sha)
    mobile = _artifact(args.mobile_evidence, "mobile_dashboard_lcp", release_sha)
    batch = _artifact(args.batch_evidence, "invoice_batch_5000", release_sha)

    api_workload = _object(api.get("workload"), "api_load.workload")
    api_metrics = _object(api.get("metrics"), "api_load.metrics")
    api_samples = _object(api.get("samples"), "api_load.samples")
    concurrency = _integer(api_workload.get("concurrency"), "api_load.workload.concurrency")
    unique_staff = _integer(
        api_workload.get("unique_staff_credentials"),
        "api_load.workload.unique_staff_credentials",
    )
    iterations = _integer(
        api_workload.get("iterations_per_staff"),
        "api_load.workload.iterations_per_staff",
    )
    read_requests = _integer(
        api_workload.get("read_requests"),
        "api_load.workload.read_requests",
    )
    write_requests = _integer(
        api_workload.get("write_requests"),
        "api_load.workload.write_requests",
    )
    read_p95 = _number(api_metrics.get("read_p95_ms"), "api_load.metrics.read_p95_ms")
    write_p95 = _number(api_metrics.get("write_p95_ms"), "api_load.metrics.write_p95_ms")
    error_rate = _number(
        api_metrics.get("error_rate_percent"),
        "api_load.metrics.error_rate_percent",
    )
    reported_error_count = _integer(
        api_metrics.get("error_count"),
        "api_load.metrics.error_count",
    )
    read_latencies, read_error_count = _api_samples(
        api_samples.get("reads"),
        "api_load.samples.reads",
        {200},
    )
    write_latencies, write_error_count = _api_samples(
        api_samples.get("writes"),
        "api_load.samples.writes",
        {200, 201, 202, 204},
    )
    expected_requests = concurrency * iterations
    if concurrency < 100 or unique_staff != concurrency:
        raise HarnessError("API evidence must cover at least 100 unique concurrent staff.")
    if (
        iterations < 1
        or read_requests != expected_requests
        or write_requests != expected_requests
        or len(read_latencies) != read_requests
        or len(write_latencies) != write_requests
    ):
        raise HarnessError("API evidence request counts do not match its workload.")
    computed_error_count = read_error_count + write_error_count
    computed_error_rate = round(
        (computed_error_count / (read_requests + write_requests)) * 100,
        6,
    )
    computed_read_p95 = round(nearest_rank_percentile(read_latencies, 95), 3)
    computed_write_p95 = round(nearest_rank_percentile(write_latencies, 95), 3)
    if (
        reported_error_count != computed_error_count
        or error_rate != computed_error_rate
        or read_p95 != computed_read_p95
        or write_p95 != computed_write_p95
    ):
        raise HarnessError("API evidence metrics do not match its raw samples.")
    if read_p95 > 500 or write_p95 > 1000 or error_rate >= 1:
        raise HarnessError("API evidence exceeds a G3 threshold.")

    mobile_workload = _object(mobile.get("workload"), "mobile_dashboard_lcp.workload")
    mobile_metrics = _object(mobile.get("metrics"), "mobile_dashboard_lcp.metrics")
    mobile_profile = _object(mobile.get("profile"), "mobile_dashboard_lcp.profile")
    mobile_runner = _object(mobile.get("runner"), "mobile_dashboard_lcp.runner")
    sample_count = _integer(
        mobile_workload.get("measured_samples"),
        "mobile_dashboard_lcp.workload.measured_samples",
    )
    lcp_p75 = _number(
        mobile_metrics.get("lcp_p75_ms"),
        "mobile_dashboard_lcp.metrics.lcp_p75_ms",
    )
    lcp_samples = [
        _number(value, f"mobile_dashboard_lcp.metrics.lcp_samples_ms[{index}]")
        for index, value in enumerate(
            _list(
                mobile_metrics.get("lcp_samples_ms"),
                "mobile_dashboard_lcp.metrics.lcp_samples_ms",
            )
        )
    ]
    if mobile_workload.get("device") != "Pixel 7":
        raise HarnessError("mobile dashboard evidence must use the Pixel 7 profile.")
    browser_version = mobile_runner.get("browser_version")
    if not isinstance(browser_version, str) or not browser_version.strip():
        raise HarnessError("mobile dashboard evidence must record the browser version.")
    if mobile_workload.get("dashboard_path") != "/portal":
        raise HarnessError("mobile dashboard evidence must measure /portal.")
    if mobile_workload.get("readiness_selector") != 'section[aria-label="School summary"]':
        raise HarnessError("mobile dashboard evidence lacks the data-backed readiness check.")
    required_profile = {
        "cpu_slowdown_multiplier": 4,
        "download_bits_per_second": 1_600_000,
        "latency_ms": 150,
        "service_workers": "blocked",
        "upload_bits_per_second": 750_000,
    }
    if any(mobile_profile.get(key) != value for key, value in required_profile.items()):
        raise HarnessError("mobile dashboard evidence has an unexpected throttle profile.")
    if len(lcp_samples) != sample_count:
        raise HarnessError("mobile dashboard sample count does not match its raw samples.")
    if lcp_p75 != round(nearest_rank_percentile(lcp_samples, 75), 3):
        raise HarnessError("mobile dashboard p75 does not match its raw samples.")
    if sample_count < 20 or lcp_p75 > 2500:
        raise HarnessError("mobile dashboard evidence exceeds a G3 threshold.")

    batch_metrics = _object(batch.get("metrics"), "invoice_batch_5000.metrics")
    batch_workload = _object(batch.get("workload"), "invoice_batch_5000.workload")
    invoice_count = _integer(
        batch_metrics.get("invoice_count"),
        "invoice_batch_5000.metrics.invoice_count",
    )
    duplicate_count = _integer(
        batch_metrics.get("duplicate_count"),
        "invoice_batch_5000.metrics.duplicate_count",
    )
    duration_seconds = _number(
        batch_metrics.get("duration_seconds"),
        "invoice_batch_5000.metrics.duration_seconds",
    )
    missing_count = _integer(
        batch_metrics.get("missing_student_count"),
        "invoice_batch_5000.metrics.missing_student_count",
    )
    unexpected_count = _integer(
        batch_metrics.get("unexpected_student_count"),
        "invoice_batch_5000.metrics.unexpected_student_count",
    )
    if batch.get("batch_status") != "completed":
        raise HarnessError("5,000-invoice batch did not complete.")
    if batch_workload.get("dedicated_school_was_empty") is not True:
        raise HarnessError("5,000-invoice evidence lacks the empty-school preflight.")
    if batch_workload.get("requested_recipient_count") != 5000:
        raise HarnessError("5,000-invoice evidence has the wrong requested recipient count.")
    if batch_metrics.get("batch_counters_match") is not True:
        raise HarnessError("5,000-invoice evidence has inconsistent batch counters.")
    for field in (
        "duplicate_invoice_id_count",
        "duplicate_invoice_number_count",
        "duplicate_student_id_count",
    ):
        if _integer(batch_metrics.get(field), f"invoice_batch_5000.metrics.{field}") != 0:
            raise HarnessError("5,000-invoice evidence contains a duplicate.")
    if (
        invoice_count != 5000
        or duplicate_count != 0
        or duration_seconds > 600
        or missing_count != 0
        or unexpected_count != 0
    ):
        raise HarnessError("5,000-invoice evidence exceeds a G3 threshold or invariant.")

    document = {
        "performance": {
            "api_load": {
                "concurrency": concurrency,
                "error_rate_percent": error_rate,
                "evidence_reference": _reference(args.api_reference, "api-reference"),
                "read_p95_ms": read_p95,
                "write_p95_ms": write_p95,
            },
            "mobile_dashboard": {
                "evidence_reference": _reference(
                    args.mobile_reference,
                    "mobile-reference",
                ),
                "lcp_p75_ms": lcp_p75,
                "sample_count": sample_count,
            },
            "invoice_batch": {
                "duplicate_count": duplicate_count,
                "duration_seconds": duration_seconds,
                "evidence_reference": _reference(
                    args.batch_reference,
                    "batch-reference",
                ),
                "invoice_count": invoice_count,
            },
        }
    }
    output = write_evidence(args.output, document)
    print(f"Passing G3 UAT performance section written to {output}.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except HarnessError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(2) from error
