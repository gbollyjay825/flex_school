#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, cast
from urllib.parse import quote, urlsplit

MIN_PAYMENT_KOBO = 100
MAX_PAYMENT_KOBO = 10_000
POLL_SECONDS = 10
TIMEOUT_SECONDS = 10 * 60
TERMINAL_FAILURES = {"abandoned", "expired", "failed"}


def fail(message: str) -> NoReturn:
    raise SystemExit(message)


def read_json_response(request: urllib.request.Request) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
            payload = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        fail(f"Production payment smoke request failed with HTTP {exc.code}: {detail}")
    except urllib.error.URLError as exc:
        fail(f"Production payment smoke request failed: {exc.reason}")
    try:
        document = json.loads(payload)
    except json.JSONDecodeError:
        fail("Production payment smoke response was not valid JSON.")
    if not isinstance(document, dict):
        fail("Production payment smoke response must be a JSON object.")
    return cast(dict[str, Any], document)


def payment_token(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        fail("Synthetic payment token must be a regular, non-symlink file.")
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode not in {0o400, 0o600}:
        fail("Synthetic payment token file mode must be 0400 or 0600.")
    token = path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,512}", token):
        fail("Synthetic payment token has an invalid format.")
    return token


def validate_api_url(value: str) -> str:
    parsed = urlsplit(value.rstrip("/"))
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() != "api.flexschools.ng"
        or parsed.query
        or parsed.fragment
    ):
        fail(
            "Production payment smoke API URL must be the clean https://api.flexschools.ng origin."
        )
    return value.rstrip("/")


def validate_checkout(document: dict[str, Any]) -> tuple[str, int, str]:
    reference = document.get("reference")
    amount_kobo = document.get("amount_kobo")
    currency = document.get("currency")
    authorization_url = document.get("authorization_url")
    if not isinstance(reference, str) or not re.fullmatch(
        r"[A-Za-z0-9_.:-]{8,200}",
        reference,
    ):
        fail("Paystack checkout response has an invalid reference.")
    if (
        isinstance(amount_kobo, bool)
        or not isinstance(amount_kobo, int)
        or not MIN_PAYMENT_KOBO <= amount_kobo <= MAX_PAYMENT_KOBO
    ):
        fail(
            "Controlled production payment must be between "
            f"{MIN_PAYMENT_KOBO} and {MAX_PAYMENT_KOBO} kobo."
        )
    if currency != "NGN":
        fail("Controlled production payment currency must be NGN.")
    if not isinstance(authorization_url, str):
        fail("Paystack checkout response is missing the authorization URL.")
    destination = urlsplit(authorization_url)
    hostname = (destination.hostname or "").lower()
    if destination.scheme != "https" or not (
        hostname == "paystack.com"
        or hostname.endswith(".paystack.com")
        or hostname == "paystack.co"
        or hostname.endswith(".paystack.co")
    ):
        fail("Paystack checkout authorization URL is not an approved HTTPS host.")
    return reference, amount_kobo, authorization_url


def write_evidence(
    path: Path,
    *,
    release_sha: str,
    reference: str,
    amount_kobo: int,
    checkout: dict[str, Any],
) -> None:
    if path.exists() or path.is_symlink():
        fail("Controlled-payment evidence already exists; refusing to overwrite it.")
    document = {
        "release_sha": release_sha,
        "verified_at": datetime.now(UTC).isoformat(),
        "provider": "paystack",
        "reference": reference,
        "amount_kobo": amount_kobo,
        "currency": "NGN",
        "status": checkout.get("status"),
        "initialized_at": checkout.get("initialized_at"),
        "succeeded_at": checkout.get("succeeded_at"),
    }
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2)
        handle.write("\n")


def write_temporary_authorization_url(path: Path, authorization_url: str) -> None:
    if path.exists() or path.is_symlink():
        fail("Temporary Paystack authorization file already exists.")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(authorization_url)
        handle.write("\n")


def main() -> None:
    if len(sys.argv) != 5:
        fail(
            "Usage: smoke-controlled-payment.py "
            "<api-base-url> <token-file> <release-sha> <evidence-json>"
        )
    api_url = validate_api_url(sys.argv[1])
    token = payment_token(Path(sys.argv[2]).resolve(strict=True))
    release_sha = sys.argv[3]
    if not re.fullmatch(r"[0-9a-f]{40}", release_sha):
        fail("Release SHA must contain 40 lowercase hexadecimal characters.")
    evidence_path = Path(sys.argv[4]).resolve()

    payment_url = (
        f"{api_url}/api/v1/public/payment-links/{quote(token, safe='')}/paystack-checkouts"
    )
    idempotency_key = f"production-smoke-{release_sha[:12]}-{uuid.uuid4()}"
    checkout = read_json_response(
        urllib.request.Request(  # noqa: S310
            payment_url,
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "Idempotency-Key": idempotency_key,
                "X-Request-ID": idempotency_key,
            },
            method="POST",
        )
    )
    reference, amount_kobo, authorization_url = validate_checkout(checkout)
    authorization_path = evidence_path.with_name(
        f".controlled-payment-authorization-{release_sha[:12]}"
    )
    write_temporary_authorization_url(authorization_path, authorization_url)
    print(
        "Complete the authorized low-value production payment within 10 minutes. "
        f"The root-only authorization URL is in {authorization_path}.",
        flush=True,
    )

    status_url = f"{payment_url}/{quote(reference, safe='')}"
    deadline = time.monotonic() + TIMEOUT_SECONDS
    try:
        while True:
            checkout = read_json_response(
                urllib.request.Request(  # noqa: S310
                    status_url,
                    headers={"X-Request-ID": idempotency_key},
                    method="GET",
                )
            )
            if (
                checkout.get("reference") != reference
                or checkout.get("amount_kobo") != amount_kobo
                or checkout.get("currency") != "NGN"
            ):
                fail("Paystack checkout status changed authoritative payment identity.")
            payment_status = checkout.get("status")
            if payment_status == "succeeded":
                break
            if payment_status in TERMINAL_FAILURES:
                fail(f"Controlled production payment ended with status {payment_status}.")
            if time.monotonic() >= deadline:
                fail("Controlled production payment was not confirmed within 10 minutes.")
            time.sleep(POLL_SECONDS)
    finally:
        authorization_path.unlink(missing_ok=True)

    write_evidence(
        evidence_path,
        release_sha=release_sha,
        reference=reference,
        amount_kobo=amount_kobo,
        checkout=checkout,
    )
    print("Webhook-confirmed low-value production payment passed.")


if __name__ == "__main__":
    main()
