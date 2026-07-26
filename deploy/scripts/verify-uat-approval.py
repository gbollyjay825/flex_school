#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import os
import re
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn

REQUIRED_PROVIDERS = {
    "auth0",
    "paystack",
    "resend",
    "meta",
    "google_vision",
    "postgresql",
    "redis",
    "object_storage",
    "monitoring",
}

REQUIRED_SCENARIOS = {
    "school_onboarding",
    "csv_import",
    "fee_publication",
    "invoice_issue",
    "payment_link",
    "paystack_sandbox_payment",
    "paystack_webhook_allocation",
    "pdf",
    "messaging",
    "ocr",
    "reconciliation",
    "settlement",
    "flexfees_handoff",
    "restore_drill",
}
REQUIRED_ALERT_POLICIES = {
    "api_readiness",
    "http_5xx",
    "api_latency",
    "queue_lag",
    "dead_letters",
    "webhook_lag",
    "reconciliation_drift",
    "database_saturation",
    "disk",
    "certificates",
    "backups",
}


def fail(message: str) -> NoReturn:
    raise SystemExit(message)


def parse_timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        fail(f"{field} must be a non-empty RFC 3339 timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        fail(f"{field} is not a valid RFC 3339 timestamp.")
    if parsed.tzinfo is None:
        fail(f"{field} must include a UTC offset.")
    return parsed.astimezone(UTC)


def require_text(
    document: dict[str, Any],
    field: str,
    qualified_field: str | None = None,
) -> str:
    value = document.get(field)
    if not isinstance(value, str) or not value.strip():
        fail(f"{qualified_field or field} must be non-empty.")
    return value.strip()


def require_object(document: dict[str, Any], field: str) -> dict[str, Any]:
    value = document.get(field)
    if not isinstance(value, dict):
        fail(f"{field} must be an object.")
    return value


def require_number(document: dict[str, Any], field: str, qualified_field: str) -> float:
    value = document.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):  # noqa: UP038
        fail(f"{qualified_field} must be numeric.")
    rendered = float(value)
    if not math.isfinite(rendered) or rendered < 0:
        fail(f"{qualified_field} must be finite and non-negative.")
    return rendered


def require_integer(document: dict[str, Any], field: str, qualified_field: str) -> int:
    value = document.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        fail(f"{qualified_field} must be a non-negative integer.")
    return value


def main() -> None:
    if len(sys.argv) != 3:
        fail("Usage: verify-uat-approval.py <approval-json> <release-sha>")

    approval_path = Path(sys.argv[1]).resolve(strict=True)
    release_sha = sys.argv[2]
    if not re.fullmatch(r"[0-9a-f]{40}", release_sha):
        fail("The expected release SHA must contain 40 lowercase hexadecimal characters.")

    file_stat = approval_path.stat()
    if file_stat.st_uid != 0 and os.geteuid() == 0:
        fail("The production UAT approval must be owned by root.")
    if stat.S_IMODE(file_stat.st_mode) not in {0o400, 0o600}:
        fail("The production UAT approval mode must be 0400 or 0600.")

    try:
        document = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"Cannot read the UAT approval: {exc}")
    if not isinstance(document, dict):
        fail("The UAT approval must be a JSON object.")

    if document.get("release_sha") != release_sha:
        fail("The UAT approval does not match the release SHA.")

    require_text(document, "approved_by")
    require_text(document, "backup_reference")
    require_text(document, "rollback_target")

    soak_started = parse_timestamp(
        document.get("staging_soak_started_at"), "staging_soak_started_at"
    )
    soak_ended = parse_timestamp(document.get("staging_soak_ended_at"), "staging_soak_ended_at")
    approved_at = parse_timestamp(document.get("approved_at"), "approved_at")
    if soak_ended - soak_started < timedelta(hours=24):
        fail("Staging soak must be at least 24 hours.")
    if approved_at < soak_ended:
        fail("UAT approval must occur after the staging soak.")
    if approved_at > datetime.now(UTC) + timedelta(minutes=5):
        fail("UAT approval timestamp is in the future.")

    security_review = document.get("security_review")
    if not isinstance(security_review, dict):
        fail("security_review must be an object.")
    if security_review.get("critical_findings") != 0 or security_review.get("high_findings") != 0:
        fail("Critical and high security findings must both be zero.")
    require_text(security_review, "review_reference")

    providers = document.get("providers_verified")
    if not isinstance(providers, list) or not all(isinstance(value, str) for value in providers):
        fail("providers_verified must be a list of provider names.")
    missing_providers = sorted(REQUIRED_PROVIDERS - set(providers))
    if missing_providers:
        fail(f"UAT approval is missing provider verification: {', '.join(missing_providers)}")

    monitoring = require_object(document, "monitoring")
    dashboard_url = require_text(monitoring, "dashboard_url", "monitoring.dashboard_url")
    if not dashboard_url.startswith("https://"):
        fail("monitoring.dashboard_url must use HTTPS.")
    alert_policies = require_object(monitoring, "alert_policy_references")
    missing_alerts = sorted(REQUIRED_ALERT_POLICIES - set(alert_policies))
    if missing_alerts:
        fail("monitoring.alert_policy_references is missing: " + ", ".join(missing_alerts))
    for policy_name in sorted(REQUIRED_ALERT_POLICIES):
        require_text(
            alert_policies,
            policy_name,
            f"monitoring.alert_policy_references.{policy_name}",
        )
    require_text(
        monitoring,
        "alert_firing_test_reference",
        "monitoring.alert_firing_test_reference",
    )
    firing_tested_at = parse_timestamp(
        monitoring.get("alert_firing_tested_at"),
        "monitoring.alert_firing_tested_at",
    )
    if firing_tested_at > approved_at:
        fail("Monitoring alert firing test must complete before UAT approval.")
    if approved_at - firing_tested_at > timedelta(days=30):
        fail("Monitoring alert firing test must be less than 30 days old.")

    scenarios = document.get("scenarios")
    if not isinstance(scenarios, dict):
        fail("scenarios must be an object.")
    failed_scenarios = sorted(
        name for name in REQUIRED_SCENARIOS if scenarios.get(name) is not True
    )
    if failed_scenarios:
        fail(f"UAT scenarios are incomplete: {', '.join(failed_scenarios)}")

    performance = require_object(document, "performance")
    api_load = require_object(performance, "api_load")
    concurrency = require_integer(api_load, "concurrency", "performance.api_load.concurrency")
    read_p95_ms = require_number(api_load, "read_p95_ms", "performance.api_load.read_p95_ms")
    write_p95_ms = require_number(
        api_load,
        "write_p95_ms",
        "performance.api_load.write_p95_ms",
    )
    error_rate_percent = require_number(
        api_load,
        "error_rate_percent",
        "performance.api_load.error_rate_percent",
    )
    require_text(
        api_load,
        "evidence_reference",
        "performance.api_load.evidence_reference",
    )
    if concurrency < 100:
        fail("performance.api_load.concurrency must be at least 100.")
    if read_p95_ms > 500:
        fail("performance.api_load.read_p95_ms must be at most 500.")
    if write_p95_ms > 1000:
        fail("performance.api_load.write_p95_ms must be at most 1000.")
    if error_rate_percent >= 1:
        fail("performance.api_load.error_rate_percent must be less than 1.")

    mobile_dashboard = require_object(performance, "mobile_dashboard")
    sample_count = require_integer(
        mobile_dashboard,
        "sample_count",
        "performance.mobile_dashboard.sample_count",
    )
    lcp_p75_ms = require_number(
        mobile_dashboard,
        "lcp_p75_ms",
        "performance.mobile_dashboard.lcp_p75_ms",
    )
    require_text(
        mobile_dashboard,
        "evidence_reference",
        "performance.mobile_dashboard.evidence_reference",
    )
    if sample_count < 20:
        fail("performance.mobile_dashboard.sample_count must be at least 20.")
    if lcp_p75_ms > 2500:
        fail("performance.mobile_dashboard.lcp_p75_ms must be at most 2500.")

    invoice_batch = require_object(performance, "invoice_batch")
    invoice_count = require_integer(
        invoice_batch,
        "invoice_count",
        "performance.invoice_batch.invoice_count",
    )
    duration_seconds = require_number(
        invoice_batch,
        "duration_seconds",
        "performance.invoice_batch.duration_seconds",
    )
    duplicate_count = require_integer(
        invoice_batch,
        "duplicate_count",
        "performance.invoice_batch.duplicate_count",
    )
    require_text(
        invoice_batch,
        "evidence_reference",
        "performance.invoice_batch.evidence_reference",
    )
    if invoice_count != 5000:
        fail("performance.invoice_batch.invoice_count must be exactly 5000.")
    if duration_seconds > 600:
        fail("performance.invoice_batch.duration_seconds must be at most 600.")
    if duplicate_count != 0:
        fail("performance.invoice_batch.duplicate_count must be zero.")

    if document.get("controlled_production_payment_authorized") is not True:
        fail("The controlled low-value production payment has not been authorized.")

    print("UAT approval validation passed.")


if __name__ == "__main__":
    main()
