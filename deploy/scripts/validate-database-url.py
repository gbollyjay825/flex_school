#!/usr/bin/env python3
"""Validate one production database URL without exposing it in process arguments."""

from __future__ import annotations

import os
import ssl
import sys
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit


def fail(message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(65)


def main() -> None:
    if len(sys.argv) != 3:
        fail("Usage: validate-database-url.py <expected-role> <label>")
    expected_role, label = sys.argv[1:]
    value = sys.stdin.read()
    normalized_value = value.lower()
    if (
        not value
        or "required" in normalized_value
        or "placeholder" in normalized_value
        or "example.invalid" in normalized_value
        or "localhost" in normalized_value
    ):
        fail(f"{label} database URL is missing or a placeholder.")

    try:
        parsed = urlsplit(value)
        _parsed_port = parsed.port
        parameters = parse_qsl(
            parsed.query,
            keep_blank_values=True,
            strict_parsing=True,
        )
    except (TypeError, ValueError):
        fail(f"{label} database URL must be structurally valid.")

    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not parsed.hostname
        or not parsed.username
        or not parsed.password
        or not parsed.path.lstrip("/")
        or parsed.fragment
    ):
        fail(f"{label} database URL must be a complete PostgreSQL URL.")
    if unquote(parsed.username or "") != expected_role:
        fail(f"{label} database URL must use the {expected_role} login.")

    sslmode_values = [value for name, value in parameters if name == "sslmode"]
    if sslmode_values != ["verify-full"]:
        fail(f"{label} database URL must contain exactly one sslmode=verify-full parameter.")
    sslrootcert_values = [value for name, value in parameters if name == "sslrootcert"]
    if len(sslrootcert_values) != 1:
        fail(f"{label} database URL must contain exactly one sslrootcert parameter.")

    root_cert = Path(sslrootcert_values[0])
    if not root_cert.is_absolute() or not root_cert.is_file() or not os.access(root_cert, os.R_OK):
        fail(f"{label} database sslrootcert must be an existing, readable absolute CA file.")
    try:
        ssl.create_default_context(cafile=str(root_cert))
    except (OSError, ssl.SSLError):
        fail(f"{label} database sslrootcert must contain valid trusted CA certificates.")


if __name__ == "__main__":
    main()
