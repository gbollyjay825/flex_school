#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

REQUIRED_CHECKS = {
    "Portal",
    "Platform admin",
    "Release evidence tooling",
    "Django API",
    "Dependency audit",
    "Secrets and SAST",
    "Trivy and SBOM",
}


def fail(message: str) -> NoReturn:
    raise SystemExit(message)


def validate_repository(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
        fail("GitHub repository must use the owner/name format.")
    return value


def validate_release_sha(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        fail("Release SHA must contain 40 lowercase hexadecimal characters.")
    return value


def fetch_check_runs(repository: str, release_sha: str) -> dict[str, Any]:
    endpoint = f"repos/{repository}/commits/{release_sha}/check-runs?filter=latest&per_page=100"
    gh_executable = shutil.which("gh")
    if gh_executable is None:
        fail("GitHub CLI is required to verify release checks.")
    # The executable is resolved to an absolute path and all arguments are validated.
    result = subprocess.run(  # noqa: S603
        [
            gh_executable,
            "api",
            "--method",
            "GET",
            "-H",
            "Accept: application/vnd.github+json",
            "-H",
            "X-GitHub-Api-Version: 2022-11-28",
            endpoint,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or "GitHub API returned an unknown error."
        fail(f"Unable to read GitHub check runs: {detail}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        fail("GitHub check-runs response was not valid JSON.")
    if not isinstance(payload, dict):
        fail("GitHub check-runs response must be an object.")
    return payload


def verify_check_runs(
    payload: dict[str, Any],
    release_sha: str,
) -> list[dict[str, Any]]:
    raw_runs = payload.get("check_runs")
    if not isinstance(raw_runs, list):
        fail("GitHub check-runs response is missing check_runs.")

    matching: dict[str, dict[str, Any]] = {}
    for raw_run in raw_runs:
        if not isinstance(raw_run, dict):
            continue
        name = raw_run.get("name")
        if name not in REQUIRED_CHECKS:
            continue
        if raw_run.get("head_sha") != release_sha:
            continue
        matching[str(name)] = raw_run

    missing = sorted(REQUIRED_CHECKS - set(matching))
    if missing:
        fail("Release is missing required successful GitHub checks: " + ", ".join(missing))

    failures: list[str] = []
    evidence: list[dict[str, Any]] = []
    for name in sorted(REQUIRED_CHECKS):
        run = matching[name]
        status = run.get("status")
        conclusion = run.get("conclusion")
        if status != "completed" or conclusion != "success":
            failures.append(f"{name} ({status}/{conclusion})")
        evidence.append(
            {
                "name": name,
                "status": status,
                "conclusion": conclusion,
                "head_sha": run.get("head_sha"),
                "started_at": run.get("started_at"),
                "completed_at": run.get("completed_at"),
                "details_url": run.get("details_url"),
            }
        )
    if failures:
        fail(
            "Required GitHub checks are not successful for the release SHA: " + ", ".join(failures)
        )
    return evidence


def write_evidence(
    output_path: Path,
    repository: str,
    release_sha: str,
    checks: list[dict[str, Any]],
) -> None:
    if output_path.exists() and output_path.is_symlink():
        fail("GitHub gate evidence path must not be a symlink.")
    output_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    document = {
        "repository": repository,
        "release_sha": release_sha,
        "verified_at": datetime.now(UTC).isoformat(),
        "verified_by_uid": os.geteuid(),
        "required_checks": checks,
    }
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        descriptor = os.open(output_path, flags, 0o600)
    except FileExistsError:
        fail("GitHub gate evidence already exists; refusing to overwrite it.")
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2)
        handle.write("\n")
    os.chmod(output_path, stat.S_IRUSR | stat.S_IWUSR)


def main() -> None:
    if len(sys.argv) != 4:
        fail(
            "Usage: verify-github-release-gates.py <owner/repository> <release-sha> <evidence-json>"
        )
    repository = validate_repository(sys.argv[1])
    release_sha = validate_release_sha(sys.argv[2])
    output_path = Path(sys.argv[3]).resolve()
    checks = verify_check_runs(
        fetch_check_runs(repository, release_sha),
        release_sha,
    )
    write_evidence(output_path, repository, release_sha, checks)
    print("Exact-SHA GitHub CI and security gates passed.")


if __name__ == "__main__":
    main()
