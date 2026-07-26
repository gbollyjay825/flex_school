#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn


def fail(message: str) -> NoReturn:
    raise SystemExit(message)


def require_text(document: dict[str, Any], field: str) -> str:
    value = document.get(field)
    if not isinstance(value, str) or not value.strip():
        fail(f"{field} must be non-empty.")
    normalized = value.strip()
    if normalized.lower() in {"pending", "unknown", "none", "n/a"}:
        fail(f"{field} must contain verified evidence.")
    return normalized


def parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        fail("created_at must be a non-empty RFC 3339 timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        fail("created_at is not a valid RFC 3339 timestamp.")
    if parsed.tzinfo is None:
        fail("created_at must include a UTC offset.")
    return parsed.astimezone(UTC)


def main() -> None:
    if len(sys.argv) != 3:
        fail("Usage: verify-backup-evidence.py <evidence-json> <release-sha>")

    evidence_path = Path(sys.argv[1]).resolve(strict=True)
    release_sha = sys.argv[2]
    if not re.fullmatch(r"[0-9a-f]{40}", release_sha):
        fail("The expected release SHA must contain 40 lowercase hexadecimal characters.")

    file_stat = evidence_path.stat()
    if os.geteuid() == 0 and file_stat.st_uid != 0:
        fail("Production backup evidence must be owned by root.")
    if stat.S_IMODE(file_stat.st_mode) not in {0o400, 0o600}:
        fail("Production backup evidence mode must be 0400 or 0600.")

    try:
        document = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"Cannot read backup evidence: {exc}")
    if not isinstance(document, dict):
        fail("Backup evidence must be a JSON object.")
    if document.get("release_sha") != release_sha:
        fail("Backup evidence does not match the release SHA.")

    require_text(document, "backup_reference")
    require_text(document, "provider")
    require_text(document, "database_cluster")
    require_text(document, "created_by")
    require_text(document, "restore_drill_reference")
    if document.get("pitr_enabled") is not True:
        fail("Point-in-time recovery must be enabled.")

    rpo_minutes = document.get("rpo_minutes")
    if not isinstance(rpo_minutes, int) or isinstance(rpo_minutes, bool):
        fail("rpo_minutes must be an integer.")
    if rpo_minutes < 1 or rpo_minutes > 15:
        fail("rpo_minutes must be between 1 and 15.")

    now = datetime.now(UTC)
    created_at = parse_timestamp(document.get("created_at"))
    if created_at > now + timedelta(minutes=5):
        fail("Backup evidence timestamp is in the future.")
    if now - created_at > timedelta(hours=2):
        fail("The pre-migration backup/PITR point is older than two hours.")

    print("Pre-migration backup evidence validation passed.")


if __name__ == "__main__":
    main()
