from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.request import Request

from performance.common import (
    CONFIRMATION_ENV,
    CONFIRMATION_VALUE,
    REDIRECT_HANDLER,
    HarnessError,
    RejectRedirectHandler,
    nearest_rank_percentile,
    require_disposable_staging,
)
from performance.invoice_batch_5000 import _duplicates

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
VERIFY_RESULTS = REPOSITORY_ROOT / "performance" / "verify_results.py"


class PerformanceGateTests(unittest.TestCase):
    def test_disposable_staging_guard_rejects_production_and_unknown_hosts(self) -> None:
        with patch.dict(os.environ, {CONFIRMATION_ENV: CONFIRMATION_VALUE}, clear=True):
            with self.assertRaisesRegex(HarnessError, "production host"):
                require_disposable_staging("https://api.flexschools.ng")
            with self.assertRaisesRegex(HarnessError, "not recognizably staging"):
                require_disposable_staging("https://api.example.net")
            self.assertEqual(
                require_disposable_staging("https://api.staging.example.net/"),
                "https://api.staging.example.net",
            )

    def test_disposable_staging_guard_requires_explicit_acknowledgement(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(HarnessError, CONFIRMATION_ENV):
                require_disposable_staging("https://api.staging.example.net")

    def test_percentiles_use_nearest_rank(self) -> None:
        self.assertEqual(nearest_rank_percentile(list(range(1, 101)), 95), 95)
        self.assertEqual(nearest_rank_percentile([100, 200, 300, 400], 75), 300)

    def test_api_request_refuses_redirect_before_reusing_bearer_credentials(self) -> None:
        self.assertIsInstance(REDIRECT_HANDLER, RejectRedirectHandler)
        outgoing = Request(
            "https://api.staging.example.net/start",
            headers={"Authorization": f"Bearer test-token-{'x' * 32}"},
        )
        self.assertIsNone(
            REDIRECT_HANDLER.redirect_request(
                outgoing,
                None,
                302,
                "Found",
                {},
                "https://attacker.example/target",
            )
        )

    def test_duplicate_check_covers_ids_numbers_and_students(self) -> None:
        invoices = [
            {"id": "1", "invoice_number": "INV-1", "student_id": "student-1"},
            {"id": "2", "invoice_number": "INV-2", "student_id": "student-1"},
        ]
        self.assertEqual(
            _duplicates(invoices),
            {"id": 0, "invoice_number": 0, "student_id": 1},
        )

    def test_result_verifier_accepts_boundaries_and_rejects_strict_error_limit(
        self,
    ) -> None:
        release_sha = "a" * 40
        api: dict[str, Any] = {
            "harness": "api_load",
            "release_sha": release_sha,
            "passed": True,
            "workload": {
                "concurrency": 100,
                "iterations_per_staff": 1,
                "read_requests": 100,
                "unique_staff_credentials": 100,
                "write_requests": 100,
            },
            "metrics": {
                "error_count": 0,
                "read_p95_ms": 500,
                "write_p95_ms": 1000,
                "error_rate_percent": 0,
            },
            "samples": {
                "reads": [
                    {
                        "failure": None,
                        "latency_ms": 500,
                        "status": 200,
                        "succeeded": True,
                    }
                    for _ in range(100)
                ],
                "writes": [
                    {
                        "failure": None,
                        "latency_ms": 1000,
                        "status": 201,
                        "succeeded": True,
                    }
                    for _ in range(100)
                ],
            },
        }
        mobile: dict[str, Any] = {
            "harness": "mobile_dashboard_lcp",
            "release_sha": release_sha,
            "passed": True,
            "workload": {
                "dashboard_path": "/portal",
                "device": "Pixel 7",
                "measured_samples": 20,
                "readiness_selector": 'section[aria-label="School summary"]',
            },
            "profile": {
                "cpu_slowdown_multiplier": 4,
                "download_bits_per_second": 1_600_000,
                "latency_ms": 150,
                "service_workers": "blocked",
                "upload_bits_per_second": 750_000,
            },
            "runner": {"browser_version": "Chromium 140.0.0"},
            "metrics": {
                "lcp_p75_ms": 2500,
                "lcp_samples_ms": [2500] * 20,
            },
        }
        batch: dict[str, Any] = {
            "harness": "invoice_batch_5000",
            "release_sha": release_sha,
            "passed": True,
            "batch_status": "completed",
            "workload": {
                "dedicated_school_was_empty": True,
                "requested_recipient_count": 5000,
            },
            "metrics": {
                "batch_counters_match": True,
                "invoice_count": 5000,
                "duplicate_count": 0,
                "duplicate_invoice_id_count": 0,
                "duplicate_invoice_number_count": 0,
                "duplicate_student_id_count": 0,
                "duration_seconds": 600,
                "missing_student_count": 0,
                "unexpected_student_count": 0,
            },
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            paths: dict[str, Path] = {
                "api": directory / "api.json",
                "mobile": directory / "mobile.json",
                "batch": directory / "batch.json",
            }
            for name, document in (("api", api), ("mobile", mobile), ("batch", batch)):
                paths[name].write_text(json.dumps(document), encoding="utf-8")
                paths[name].chmod(0o600)

            command = [
                sys.executable,
                str(VERIFY_RESULTS),
                "--release-sha",
                release_sha,
                "--api-evidence",
                str(paths["api"]),
                "--api-reference",
                "s3://evidence/api.json",
                "--mobile-evidence",
                str(paths["mobile"]),
                "--mobile-reference",
                "s3://evidence/mobile.json",
                "--batch-evidence",
                str(paths["batch"]),
                "--batch-reference",
                "s3://evidence/batch.json",
            ]
            output = directory / "performance-section.json"
            passing = subprocess.run(  # noqa: S603 - command is repository-owned.
                [*command, "--output", str(output)],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(passing.returncode, 0, passing.stderr)
            section = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(section["performance"]["invoice_batch"]["invoice_count"], 5000)

            api["metrics"]["read_p95_ms"] = 499
            paths["api"].write_text(json.dumps(api), encoding="utf-8")
            tampered = subprocess.run(  # noqa: S603 - command is repository-owned.
                [*command, "--output", str(directory / "tampered.json")],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(tampered.returncode, 0)
            self.assertIn("metrics do not match", tampered.stderr)

            api["metrics"]["read_p95_ms"] = 500
            api["samples"]["reads"][0].update(
                {"failure": "http_500", "status": 500, "succeeded": False}
            )
            api["samples"]["reads"][1].update(
                {"failure": "http_500", "status": 500, "succeeded": False}
            )
            api["metrics"]["error_count"] = 2
            api["metrics"]["error_rate_percent"] = 1
            paths["api"].write_text(json.dumps(api), encoding="utf-8")
            failing = subprocess.run(  # noqa: S603 - command is repository-owned.
                [*command, "--output", str(directory / "must-not-exist.json")],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(failing.returncode, 0)
            self.assertIn("API evidence exceeds", failing.stderr)


if __name__ == "__main__":
    unittest.main()
