#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, cast

MONITOR_SECONDS = 60 * 60
SAMPLE_INTERVAL_SECONDS = 60
SERVICES = ("api", "worker", "beat", "portal", "admin")
REQUIRED_READINESS_DEPENDENCIES = {"database", "redis", "storage"}


def fail(message: str) -> NoReturn:
    raise RuntimeError(message)


def secure_regular_file(path: Path, label: str) -> None:
    if not path.is_file() or path.is_symlink():
        fail(f"{label} must be a regular, non-symlink file.")
    if stat.S_IMODE(path.stat().st_mode) not in {0o400, 0o600}:
        fail(f"{label} mode must be 0400 or 0600.")


def dotenv_value(path: Path, key: str) -> str:
    secure_regular_file(path, "Backend environment file")
    matches: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        candidate, value = stripped.split("=", 1)
        if candidate.strip() == key:
            cleaned = value.strip()
            if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
                cleaned = cleaned[1:-1]
            matches.append(cleaned)
    if len(matches) != 1 or not matches[0]:
        fail(f"Backend environment must define {key} exactly once.")
    return matches[0]


def release_env_path(path: Path, key: str) -> Path:
    value = dotenv_value(path, key)
    resolved = Path(value).resolve(strict=True)
    secure_regular_file(resolved, f"{key} target")
    return resolved


def command_output(arguments: list[str]) -> str:
    # Callers construct fixed docker argument vectors; no shell or user input is used.
    result = subprocess.run(  # noqa: S603
        arguments,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "unknown error"
        fail(f"Command failed ({arguments[0]}): {detail[:500]}")
    return result.stdout.strip()


def container_health(
    release_env: Path,
    compose_file: Path,
) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = {}
    for service in SERVICES:
        container_id = command_output(
            [
                "docker",
                "compose",
                "--env-file",
                str(release_env),
                "--file",
                str(compose_file),
                "ps",
                "--quiet",
                service,
            ]
        )
        if not container_id:
            fail(f"Candidate service has no running container: {service}")
        state = command_output(
            [
                "docker",
                "inspect",
                "--format",
                "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}",
                container_id,
            ]
        )
        if state not in {"healthy", "running"}:
            fail(f"Candidate service is not healthy: {service} ({state})")
        restart_count_text = command_output(
            [
                "docker",
                "inspect",
                "--format",
                "{{.RestartCount}}",
                container_id,
            ]
        )
        try:
            restart_count = int(restart_count_text)
        except ValueError:
            fail(f"Candidate service restart count is invalid: {service}")
        if restart_count != 0:
            fail(f"Candidate service restarted during release validation: {service}")
        states[service] = {
            "state": state,
            "restart_count": restart_count,
        }
    return states


def http_get_json(url: str, *, authorization: str | None = None) -> dict[str, Any]:
    headers = {"User-Agent": "flexschools-release-monitor/1"}
    if authorization is not None:
        headers["Authorization"] = authorization
    try:
        with urllib.request.urlopen(  # noqa: S310
            urllib.request.Request(url, headers=headers),  # noqa: S310
            timeout=20,
        ) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        fail(f"HTTP monitor request failed for {url}: {exc.code} {detail}")
    except urllib.error.URLError as exc:
        fail(f"HTTP monitor request failed for {url}: {exc.reason}")
    try:
        document = json.loads(payload)
    except json.JSONDecodeError:
        fail(f"HTTP monitor response was not JSON: {url}")
    if not isinstance(document, dict):
        fail(f"HTTP monitor response must be an object: {url}")
    return cast(dict[str, Any], document)


def require_public_http_200(url: str, label: str) -> None:
    try:
        with urllib.request.urlopen(  # noqa: S310
            urllib.request.Request(  # noqa: S310
                url,
                headers={"User-Agent": "flexschools-release-monitor/1"},
            ),
            timeout=20,
        ) as response:
            response.read(1)
            if response.status != 200:
                fail(f"{label} returned HTTP {response.status}.")
    except urllib.error.HTTPError as exc:
        fail(f"{label} returned HTTP {exc.code}.")
    except urllib.error.URLError as exc:
        fail(f"{label} monitor request failed: {exc.reason}")


def metrics_text(metrics_token: str) -> str:
    request = urllib.request.Request(
        "https://api.flexschools.ng/metrics",
        headers={
            "Authorization": f"Bearer {metrics_token}",
            "User-Agent": "flexschools-release-monitor/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
            return cast(bytes, response.read()).decode("utf-8")
    except urllib.error.HTTPError as exc:
        fail(f"Metrics scrape failed with HTTP {exc.code}.")
    except urllib.error.URLError as exc:
        fail(f"Metrics scrape failed: {exc.reason}")


def metric_samples(body: str, metric_name: str) -> list[tuple[str, float]]:
    pattern = re.compile(
        rf"^(?P<labels>{re.escape(metric_name)}(?:\{{[^}}]*\}})?)"
        r"\s+(?P<value>-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$"
    )
    samples: list[tuple[str, float]] = []
    for line in body.splitlines():
        match = pattern.fullmatch(line.strip())
        if match:
            samples.append((match.group("labels"), float(match.group("value"))))
    return samples


def metric_samples_with_labels(
    body: str,
    metric_name: str,
) -> list[tuple[dict[str, str], float]]:
    labelled = re.compile(
        rf"^{re.escape(metric_name)}\{{(?P<labels>.*)\}}"
        r"\s+(?P<value>-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$"
    )
    label_pattern = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)="((?:\\.|[^"])*)"')
    samples: list[tuple[dict[str, str], float]] = []
    for line in body.splitlines():
        match = labelled.fullmatch(line.strip())
        if not match:
            continue
        labels = {
            key: bytes(value, "utf-8").decode("unicode_escape")
            for key, value in label_pattern.findall(match.group("labels"))
        }
        samples.append((labels, float(match.group("value"))))
    return samples


def http_counter_snapshot(body: str) -> dict[str, Any]:
    total_requests = 0.0
    server_errors = 0.0
    for labels, value in metric_samples_with_labels(
        body,
        "flexschools_http_requests_total",
    ):
        total_requests += value
        if labels.get("status", "").startswith("5"):
            server_errors += value

    buckets: dict[str, dict[str, float]] = {"read": {}, "write": {}}
    for labels, value in metric_samples_with_labels(
        body,
        "flexschools_http_request_duration_seconds_bucket",
    ):
        method = labels.get("method", "")
        category = "read" if method in {"GET", "HEAD"} else "write"
        boundary = labels.get("le")
        if boundary is None:
            continue
        buckets[category][boundary] = buckets[category].get(boundary, 0.0) + value
    return {
        "total_requests": total_requests,
        "server_errors": server_errors,
        "buckets": buckets,
    }


def _histogram_p95(
    previous: dict[str, float],
    current: dict[str, float],
) -> float | None:
    infinity = current.get("+Inf", 0.0) - previous.get("+Inf", 0.0)
    if infinity < 0:
        fail("HTTP latency histogram reset during the release window.")
    if infinity == 0:
        return None
    target = infinity * 0.95
    boundaries: list[tuple[float, float]] = []
    for raw_boundary, current_count in current.items():
        if raw_boundary == "+Inf":
            continue
        try:
            boundary = float(raw_boundary)
        except ValueError:
            fail("HTTP latency histogram contains an invalid boundary.")
        delta = current_count - previous.get(raw_boundary, 0.0)
        if delta < 0:
            fail("HTTP latency histogram reset during the release window.")
        boundaries.append((boundary, delta))
    for boundary, cumulative_count in sorted(boundaries):
        if cumulative_count >= target:
            return boundary
    return float("inf")


def validate_http_window(
    previous: dict[str, Any],
    current: dict[str, Any],
) -> dict[str, Any]:
    total_delta = float(current["total_requests"]) - float(previous["total_requests"])
    error_delta = float(current["server_errors"]) - float(previous["server_errors"])
    if total_delta < 0 or error_delta < 0:
        fail("HTTP request counters reset during the release window.")
    error_rate_percent = 0.0 if total_delta == 0 else (error_delta / total_delta) * 100
    if error_rate_percent >= 1:
        fail("Observed production HTTP 5xx rate reached or exceeded 1%.")
    previous_buckets = cast(dict[str, dict[str, float]], previous["buckets"])
    current_buckets = cast(dict[str, dict[str, float]], current["buckets"])
    read_p95 = _histogram_p95(previous_buckets["read"], current_buckets["read"])
    write_p95 = _histogram_p95(previous_buckets["write"], current_buckets["write"])
    if read_p95 is not None and read_p95 > 0.5:
        fail("Observed production API read p95 latency exceeded 500 ms.")
    if write_p95 is not None and write_p95 > 1:
        fail("Observed production API write p95 latency exceeded one second.")
    return {
        "request_count": total_delta,
        "server_error_count": error_delta,
        "error_rate_percent": error_rate_percent,
        "read_p95_seconds": read_p95,
        "write_p95_seconds": write_p95,
    }


def single_metric(body: str, metric_name: str) -> float:
    samples = metric_samples(body, metric_name)
    if len(samples) != 1:
        fail(f"Metrics scrape must contain exactly one {metric_name} sample.")
    return samples[0][1]


def validate_metrics(body: str) -> dict[str, Any]:
    readiness_samples = metric_samples(body, "flexschools_readiness_dependency")
    readiness: dict[str, float] = {}
    for label_set, value in readiness_samples:
        match = re.search(r'dependency="([^"]+)"', label_set)
        if match:
            readiness[match.group(1)] = value
    missing_dependencies = REQUIRED_READINESS_DEPENDENCIES - set(readiness)
    if missing_dependencies:
        fail(
            "Metrics scrape is missing readiness dependencies: "
            + ", ".join(sorted(missing_dependencies))
        )
    unavailable = sorted(name for name, value in readiness.items() if value < 1)
    if unavailable:
        fail("Readiness metrics are unavailable: " + ", ".join(unavailable))

    dead_letters = single_metric(body, "flexschools_jobs_dead_letters")
    queue_lag = single_metric(body, "flexschools_outbox_oldest_ready_seconds")
    webhook_lag_values = [
        value
        for _labels, value in metric_samples(
            body,
            "flexschools_provider_webhook_lag_seconds",
        )
    ]
    if not webhook_lag_values:
        fail("Metrics scrape is missing provider webhook lag samples.")
    webhook_lag = max(webhook_lag_values)
    reconciliation_lag = single_metric(
        body,
        "flexschools_payments_reconciliation_lag_seconds",
    )
    task_age = single_metric(body, "flexschools_task_oldest_running_seconds")
    if dead_letters > 0:
        fail("Release monitor found an unresolved dead letter.")
    if queue_lag > 300:
        fail("Release monitor found outbox queue lag above five minutes.")
    if webhook_lag > 300:
        fail("Release monitor found webhook lag above five minutes.")
    if reconciliation_lag > 900:
        fail("Release monitor found reconciliation lag above 15 minutes.")
    if task_age > 900:
        fail("Release monitor found a task running longer than 15 minutes.")
    return {
        "readiness": readiness,
        "dead_letters": dead_letters,
        "queue_lag_seconds": queue_lag,
        "webhook_lag_seconds": webhook_lag,
        "reconciliation_lag_seconds": reconciliation_lag,
        "oldest_running_task_seconds": task_age,
    }


def sample(
    release_env: Path,
    compose_file: Path,
    release_sha: str,
    metrics_token: str,
) -> dict[str, Any]:
    require_public_http_200("https://flexschools.ng/", "Portal")
    require_public_http_200("https://admin.flexschools.ng/login", "Platform admin")
    live = http_get_json("https://api.flexschools.ng/api/v1/health/live")
    ready = http_get_json("https://api.flexschools.ng/api/v1/health/ready")
    version = http_get_json("https://api.flexschools.ng/api/v1/version")
    if live.get("status") != "ok" or ready.get("status") != "ok":
        fail("Public API health endpoints are not healthy.")
    if version.get("release_sha") != release_sha:
        fail("Public API release SHA changed during monitoring.")
    body = metrics_text(metrics_token)
    return {
        "observed_at": datetime.now(UTC).isoformat(),
        "containers": container_health(release_env, compose_file),
        "metrics": validate_metrics(body),
        "http_counters": http_counter_snapshot(body),
    }


def write_evidence(path: Path, document: dict[str, Any]) -> None:
    if path.exists() or path.is_symlink():
        fail("Release-monitor evidence already exists; refusing to overwrite it.")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2)
        handle.write("\n")


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit(
            "Usage: monitor-release.py <release-env> <compose-file> <release-sha> <evidence-json>"
        )
    release_env = Path(sys.argv[1]).resolve(strict=True)
    compose_file = Path(sys.argv[2]).resolve(strict=True)
    release_sha = sys.argv[3]
    evidence_path = Path(sys.argv[4]).resolve()
    secure_regular_file(release_env, "Release environment")
    if not compose_file.is_file() or compose_file.is_symlink():
        raise SystemExit("Compose file must be a regular, non-symlink file.")
    if not re.fullmatch(r"[0-9a-f]{40}", release_sha):
        raise SystemExit("Release SHA must contain 40 lowercase hexadecimal characters.")
    backend_env = release_env_path(release_env, "FLEXSCHOOLS_BACKEND_ENV")
    metrics_token = dotenv_value(backend_env, "FLEXSCHOOLS_METRICS_TOKEN")

    started = time.monotonic()
    document: dict[str, Any] = {
        "release_sha": release_sha,
        "started_at": datetime.now(UTC).isoformat(),
        "required_duration_seconds": MONITOR_SECONDS,
        "sample_interval_seconds": SAMPLE_INTERVAL_SECONDS,
        "status": "running",
        "samples": [],
    }
    try:
        previous_http: dict[str, Any] | None = None
        while True:
            current_sample = sample(
                release_env,
                compose_file,
                release_sha,
                metrics_token,
            )
            current_http = cast(dict[str, Any], current_sample.pop("http_counters"))
            if previous_http is not None:
                current_sample["http_window"] = validate_http_window(
                    previous_http,
                    current_http,
                )
            else:
                current_sample["http_window"] = None
            previous_http = current_http
            document["samples"].append(current_sample)
            elapsed = time.monotonic() - started
            if elapsed >= MONITOR_SECONDS:
                break
            time.sleep(min(SAMPLE_INTERVAL_SECONDS, MONITOR_SECONDS - elapsed))
    except Exception as exc:
        document["status"] = "failed"
        document["failure"] = str(exc)[:500]
        document["completed_at"] = datetime.now(UTC).isoformat()
        document["duration_seconds"] = time.monotonic() - started
        write_evidence(evidence_path, document)
        raise SystemExit(str(exc)) from exc

    document["status"] = "passed"
    document["completed_at"] = datetime.now(UTC).isoformat()
    document["duration_seconds"] = time.monotonic() - started
    write_evidence(evidence_path, document)
    print("Required 60-minute elevated production monitoring window passed.")


if __name__ == "__main__":
    main()
