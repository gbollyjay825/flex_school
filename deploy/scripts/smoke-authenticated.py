#!/usr/bin/env python3
from __future__ import annotations

import hashlib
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
from uuid import UUID

API_ROOT = "https://api.flexschools.ng/api/v1"
PORTAL_URL = "https://flexschools.ng/portal"
ADMIN_URL = "https://admin.flexschools.ng/"
RECEIPT_TIMEOUT_SECONDS = 5 * 60
RECEIPT_POLL_SECONDS = 5


def fail(message: str) -> NoReturn:
    raise RuntimeError(message)


def secure_regular_file(path: Path, label: str) -> None:
    if os.geteuid() != 0:
        fail(f"{label} validation must run as root.")
    if not path.is_file() or path.is_symlink():
        fail(f"{label} must be a regular, non-symlink file.")
    if stat.S_IMODE(path.stat().st_mode) not in {0o400, 0o600}:
        fail(f"{label} mode must be 0400 or 0600.")
    if path.stat().st_uid != 0:
        fail(f"{label} must be owned by root.")


def require_text(
    document: dict[str, Any],
    field: str,
    *,
    minimum: int = 1,
) -> str:
    value = document.get(field)
    if not isinstance(value, str) or len(value.strip()) < minimum:
        fail(f"Authenticated smoke configuration field {field} is invalid.")
    if "\r" in value or "\n" in value:
        fail(f"Authenticated smoke configuration field {field} contains a newline.")
    return value.strip()


def require_uuid(document: dict[str, Any], field: str) -> str:
    value = require_text(document, field)
    try:
        parsed = UUID(value)
    except ValueError as exc:
        fail(f"Authenticated smoke configuration field {field} must be a UUID.")
        raise AssertionError from exc
    if parsed.int == 0:
        fail(f"Authenticated smoke configuration field {field} cannot be nil.")
    return str(parsed)


def load_configuration(path: Path, release_sha: str) -> dict[str, Any]:
    secure_regular_file(path, "Authenticated smoke configuration")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"Authenticated smoke configuration is invalid JSON: {exc}")
    if not isinstance(document, dict):
        fail("Authenticated smoke configuration must be a JSON object.")
    if document.get("release_sha") != release_sha:
        fail("Authenticated smoke configuration does not match the release SHA.")
    for field in (
        "school_admin_bearer_token",
        "support_admin_bearer_token",
        "parent_bearer_token",
        "portal_cookie_header",
        "admin_cookie_header",
        "school_admin_email",
        "school_admin_auth0_subject",
        "school_admin_full_name",
        "support_admin_email",
        "support_admin_auth0_subject",
        "support_admin_full_name",
        "parent_email",
        "parent_auth0_subject",
        "parent_full_name",
        "paystack_subaccount_code",
        "paystack_subaccount_purpose",
    ):
        minimum = 16 if field.endswith(("token", "cookie_header")) else 3
        require_text(document, field, minimum=minimum)
    if document["paystack_subaccount_purpose"] != "release_verification":
        fail(
            "Authenticated smoke requires an explicitly dedicated verification Paystack subaccount."
        )
    for field in (
        "school_id",
        "other_school_id",
        "parent_invoice_id",
        "unrelated_invoice_id",
        "billing_document_id",
        "message_template_id",
        "payment_link_id",
    ):
        document[field] = require_uuid(document, field)
    if document["school_id"] == document["other_school_id"]:
        fail("Authenticated smoke schools must be distinct.")
    if document["parent_invoice_id"] == document["unrelated_invoice_id"]:
        fail("Authenticated smoke invoices must be distinct.")
    fixture_candidate = Path(require_text(document, "receipt_fixture_path"))
    if not fixture_candidate.is_absolute():
        fail("Synthetic receipt fixture path must be absolute.")
    secure_regular_file(fixture_candidate, "Synthetic receipt fixture")
    fixture = fixture_candidate.resolve(strict=True)
    if fixture.stat().st_size < 16 or fixture.stat().st_size > 10 * 1024 * 1024:
        fail("Synthetic receipt fixture size is invalid.")
    document["receipt_fixture_path"] = str(fixture)
    return cast(dict[str, Any], document)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        del req, fp, code, msg, headers, newurl
        return None


def http_request(
    method: str,
    url: str,
    *,
    bearer_token: str | None = None,
    cookie_header: str | None = None,
    body: bytes | None = None,
    content_type: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = {
        "User-Agent": "flexschools-authenticated-release-smoke/1",
        "X-Request-ID": f"authenticated-smoke-{uuid.uuid4()}",
    }
    if bearer_token is not None:
        headers["Authorization"] = f"Bearer {bearer_token}"
    if cookie_header is not None:
        headers["Cookie"] = cookie_header
    if content_type is not None:
        headers["Content-Type"] = content_type
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    # All callers use fixed FlexSchools HTTPS origins.
    request = urllib.request.Request(  # noqa: S310
        url,
        data=body,
        headers=headers,
        method=method,
    )
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {key.lower(): value for key, value in exc.headers.items()},
            exc.read(),
        )
    except urllib.error.URLError as exc:
        fail(f"Authenticated smoke request failed for {url}: {exc.reason}")


def json_document(payload: bytes, label: str) -> dict[str, Any]:
    try:
        document = json.loads(payload)
    except json.JSONDecodeError:
        fail(f"{label} response was not valid JSON.")
    if not isinstance(document, dict):
        fail(f"{label} response must be a JSON object.")
    return cast(dict[str, Any], document)


def expect_json(
    method: str,
    path: str,
    *,
    bearer_token: str,
    expected_status: int | set[int] = 200,
    data: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    body = None
    content_type = None
    if data is not None:
        body = json.dumps(data, separators=(",", ":")).encode("utf-8")
        content_type = "application/json"
    status, _headers, payload = http_request(
        method,
        f"{API_ROOT}{path}",
        bearer_token=bearer_token,
        body=body,
        content_type=content_type,
        idempotency_key=idempotency_key,
    )
    accepted = {expected_status} if isinstance(expected_status, int) else expected_status
    if status not in accepted:
        detail = payload.decode("utf-8", errors="replace")[:500]
        fail(f"{method} {path} returned HTTP {status}; expected {accepted}: {detail}")
    return json_document(payload, f"{method} {path}")


def verify_browser_session(url: str, cookie_header: str, label: str) -> None:
    status, headers, body = http_request(
        "GET",
        url,
        cookie_header=cookie_header,
    )
    if status != 200:
        fail(f"{label} authenticated route returned HTTP {status}.")
    if "location" in headers:
        fail(f"{label} authenticated route redirected unexpectedly.")
    lowered = body[:250_000].lower()
    if b"sign in" in lowered and b"session" in lowered:
        fail(f"{label} authenticated route rendered a session-expired page.")


def verify_pdf(token: str, school_id: str, document_id: str) -> dict[str, Any]:
    status, headers, body = http_request(
        "GET",
        f"{API_ROOT}/schools/{school_id}/billing-documents/{document_id}",
        bearer_token=token,
    )
    if status != 200:
        fail(f"Billing PDF download returned HTTP {status}.")
    if not headers.get("content-type", "").lower().startswith("application/pdf"):
        fail("Billing document response is not a PDF.")
    if not body.startswith(b"%PDF") or len(body) < 500:
        fail("Billing document response is not a complete PDF.")
    checksum = headers.get("x-content-sha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):
        fail("Billing PDF response is missing its immutable checksum.")
    if hashlib.sha256(body).hexdigest() != checksum:
        fail("Billing PDF body does not match its immutable checksum.")
    return {"size_bytes": len(body), "checksum_sha256": checksum}


def multipart_fixture(path: Path) -> tuple[bytes, str]:
    boundary = f"flexschools-smoke-{uuid.uuid4().hex}"
    content = path.read_bytes()
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        content_type = "image/png"
        filename = "synthetic-receipt.png"
    elif content.startswith(b"\xff\xd8\xff"):
        content_type = "image/jpeg"
        filename = "synthetic-receipt.jpg"
    else:
        fail("Synthetic receipt fixture must be a genuine PNG or JPEG image.")
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; '
        f'filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    body = prefix + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def verify_receipt_pipeline(token: str, school_id: str, fixture: Path) -> dict[str, Any]:
    body, content_type = multipart_fixture(fixture)
    idempotency_key = f"production-receipt-smoke-{uuid.uuid4()}"
    status, _headers, payload = http_request(
        "POST",
        f"{API_ROOT}/schools/{school_id}/receipts",
        bearer_token=token,
        body=body,
        content_type=content_type,
        idempotency_key=idempotency_key,
    )
    if status not in {200, 202}:
        detail = payload.decode("utf-8", errors="replace")[:500]
        fail(f"Synthetic receipt upload returned HTTP {status}: {detail}")
    receipt = json_document(payload, "Synthetic receipt upload")
    receipt_id = receipt.get("id")
    if not isinstance(receipt_id, str):
        fail("Synthetic receipt upload response is missing its ID.")
    deadline = time.monotonic() + RECEIPT_TIMEOUT_SECONDS
    while True:
        receipt = expect_json(
            "GET",
            f"/schools/{school_id}/receipts/{receipt_id}",
            bearer_token=token,
        )
        receipt_status = receipt.get("status")
        if receipt_status in {"ocr_ready", "reviewed"}:
            break
        if receipt_status in {"infected", "scan_failed", "ocr_failed", "rejected"}:
            fail(f"Synthetic receipt pipeline ended with status {receipt_status}.")
        if time.monotonic() >= deadline:
            fail("Synthetic receipt did not complete malware scan and OCR within five minutes.")
        time.sleep(RECEIPT_POLL_SECONDS)
    scan_history = receipt.get("scan_history")
    suggestions = receipt.get("ocr_suggestions")
    if not isinstance(scan_history, list) or not any(
        isinstance(item, dict) and item.get("outcome") == "clean" for item in scan_history
    ):
        fail("Synthetic receipt does not have an immutable clean scan event.")
    if not isinstance(suggestions, list) or not suggestions:
        fail("Synthetic receipt does not have a Google Vision OCR suggestion.")
    status, headers, downloaded = http_request(
        "GET",
        f"{API_ROOT}/schools/{school_id}/receipts/{receipt_id}/file",
        bearer_token=token,
    )
    if status != 200:
        fail(f"Clean synthetic receipt download returned HTTP {status}.")
    fixture_content = fixture.read_bytes()
    expected_checksum = hashlib.sha256(fixture_content).hexdigest()
    if downloaded != fixture_content:
        fail("Downloaded synthetic receipt does not match the uploaded file.")
    if headers.get("x-content-sha256") != expected_checksum:
        fail("Downloaded synthetic receipt is missing its verified checksum.")
    if receipt.get("checksum_sha256") != expected_checksum:
        fail("Synthetic receipt metadata checksum does not match the uploaded file.")
    if headers.get("cache-control") != "private, no-store, max-age=0":
        fail("Downloaded synthetic receipt is not protected by private no-store caching.")
    return {
        "receipt_id": receipt_id,
        "status": receipt["status"],
        "checksum_sha256": receipt.get("checksum_sha256"),
        "scan_outcome": "clean",
        "ocr_suggestion_count": len(suggestions),
    }


def verify_messaging(
    token: str,
    school_id: str,
    message_template_id: str,
    invoice_id: str,
    release_sha: str,
) -> dict[str, Any]:
    job = expect_json(
        "POST",
        f"/schools/{school_id}/message-jobs",
        bearer_token=token,
        expected_status={200, 201},
        data={
            "template_id": message_template_id,
            "name": f"Production release smoke {release_sha[:12]}",
            "audience_kind": "invoice_guardian",
            "target_id": invoice_id,
        },
        idempotency_key=f"production-message-smoke-create-{uuid.uuid4()}",
    )
    message_job_id = job.get("id")
    if not isinstance(message_job_id, str):
        fail("Synthetic production message response is missing its ID.")
    preview = expect_json(
        "GET",
        f"/schools/{school_id}/message-jobs/{message_job_id}/preview",
        bearer_token=token,
    )
    if preview.get("total_recipients") != 1:
        fail("Synthetic production message must have one snapshotted recipient.")
    expect_json(
        "POST",
        f"/schools/{school_id}/message-jobs/{message_job_id}/dispatch",
        bearer_token=token,
        data={},
        idempotency_key=f"production-message-smoke-dispatch-{uuid.uuid4()}",
    )
    deadline = time.monotonic() + 5 * 60
    confirmed_attempts = 0
    while True:
        job = expect_json(
            "GET",
            f"/schools/{school_id}/message-jobs/{message_job_id}",
            bearer_token=token,
        )
        if job.get("status") in {"failed", "partial_failure", "cancelled"}:
            fail(f"Synthetic production message ended with status {job.get('status')}.")
        attempts = expect_json(
            "GET",
            f"/schools/{school_id}/delivery-attempts?message_job_id={message_job_id}",
            bearer_token=token,
        )
        items = attempts.get("items")
        accepted_statuses = {"delivered", "read"}
        if isinstance(items, list):
            confirmed_attempts = sum(
                1
                for item in items
                if isinstance(item, dict) and item.get("status") in accepted_statuses
            )
        if job.get("status") == "completed" and confirmed_attempts > 0:
            break
        if time.monotonic() >= deadline:
            fail(
                "Synthetic message did not receive a signed provider delivery "
                "webhook within five minutes."
            )
        time.sleep(5)
    return {
        "message_job_id": message_job_id,
        "status": job["status"],
        "provider_confirmed_attempts": confirmed_attempts,
    }


def verify_provider_configuration_and_queue_readiness(token: str) -> dict[str, Any]:
    readiness = expect_json(
        "GET",
        "/admin/providers/readiness",
        bearer_token=token,
    )
    providers = readiness.get("providers")
    if (
        readiness.get("configuration_ready") is not True
        or readiness.get("probe_performed") is not False
        or readiness.get("probe_checked_at") is not None
        or not isinstance(providers, list)
    ):
        fail("Provider configuration inventory is not valid.")
    if not providers or not all(
        isinstance(provider, dict)
        and provider.get("configured") is True
        and provider.get("configuration_ready") is True
        and provider.get("reachable") is None
        and provider.get("mode") == "live"
        for provider in providers
    ):
        fail("One or more live provider configurations are invalid.")
    provider_names = {
        str(provider.get("provider")) for provider in providers if isinstance(provider, dict)
    }
    expected_providers = {
        "paystack",
        "resend",
        "meta",
        "spaces",
        "google_vision",
        "clamav",
    }
    if len(providers) != len(expected_providers) or provider_names != expected_providers:
        fail("Provider configuration did not return the complete provider inventory.")
    queue = expect_json("GET", "/admin/jobs/metrics", bearer_token=token)
    unresolved_dead_letters = queue.get("unresolved_dead_letters")
    if (
        isinstance(unresolved_dead_letters, bool)
        or not isinstance(unresolved_dead_letters, int)
        or unresolved_dead_letters != 0
    ):
        fail("Queue readiness contains unresolved dead letters.")
    for field, maximum in (
        ("oldest_ready_age_seconds", 300),
        ("oldest_unprocessed_webhook_age_seconds", 300),
        ("oldest_running_task_age_seconds", 900),
    ):
        value = queue.get(field)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int | float) or value > maximum
        ):
            fail(f"Queue readiness field {field} exceeds the release threshold.")
    return {
        "providers": sorted(provider_names),
        "unresolved_dead_letters": 0,
        "oldest_ready_age_seconds": queue.get("oldest_ready_age_seconds"),
        "oldest_unprocessed_webhook_age_seconds": queue.get(
            "oldest_unprocessed_webhook_age_seconds"
        ),
    }


def write_evidence(path: Path, document: dict[str, Any]) -> None:
    if not path.is_absolute():
        fail("Authenticated smoke evidence path must be absolute.")
    if not path.parent.is_dir() or path.parent.is_symlink():
        fail("Authenticated smoke evidence parent must be a regular directory.")
    parent_stat = path.parent.stat()
    if parent_stat.st_uid != 0 or stat.S_IMODE(parent_stat.st_mode) & 0o077:
        fail(
            "Authenticated smoke evidence parent must be root-owned and inaccessible "
            "to group and other users."
        )
    if path.exists() or path.is_symlink():
        fail("Authenticated smoke evidence already exists; refusing to overwrite it.")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2)
        handle.write("\n")


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(
            "Usage: smoke-authenticated.py <secure-config-json> <release-sha> <evidence-json>"
        )
    config_path = Path(sys.argv[1])
    if not config_path.is_absolute():
        raise SystemExit("Authenticated smoke configuration path must be absolute.")
    release_sha = sys.argv[2]
    evidence_path = Path(sys.argv[3])
    if not re.fullmatch(r"[0-9a-f]{40}", release_sha):
        raise SystemExit("Release SHA must contain 40 lowercase hexadecimal characters.")
    config = load_configuration(config_path, release_sha)
    school_admin = require_text(config, "school_admin_bearer_token")
    support_admin = require_text(config, "support_admin_bearer_token")
    parent = require_text(config, "parent_bearer_token")
    school_id = str(config["school_id"])
    other_school_id = str(config["other_school_id"])

    staff_me = expect_json("GET", "/auth/me", bearer_token=school_admin)
    staff_user = staff_me.get("user")
    memberships = staff_me.get("memberships")
    if (
        not isinstance(staff_user, dict)
        or staff_user.get("status") != "active"
        or not isinstance(memberships, list)
        or not any(
            isinstance(membership, dict)
            and membership.get("status") == "active"
            and isinstance(membership.get("school"), dict)
            and membership["school"].get("id") == school_id
            for membership in memberships
        )
    ):
        fail("School-admin Auth0 identity is not an active member of the smoke school.")
    staff_user = cast(dict[str, Any], staff_user)
    if staff_user.get("email") != require_text(config, "school_admin_email").lower():
        fail("School-admin bearer token does not match the configured Auth0 identity.")
    staff_membership = next(
        (
            membership
            for membership in memberships
            if isinstance(membership, dict)
            and isinstance(membership.get("school"), dict)
            and membership["school"].get("id") == school_id
        ),
        None,
    )
    if not isinstance(staff_membership, dict) or "school_admin" not in staff_membership.get(
        "role_codes", []
    ):
        fail("School-admin bearer token does not have the configured school role.")
    support_me = expect_json("GET", "/auth/me", bearer_token=support_admin)
    support_user = support_me.get("user")
    support_platform = support_me.get("platform")
    if (
        not isinstance(support_user, dict)
        or support_user.get("email") != require_text(config, "support_admin_email").lower()
        or not isinstance(support_platform, dict)
        or "support_admin" not in support_platform.get("role_codes", [])
    ):
        fail("Support-admin bearer token does not match the configured read-only role.")
    parent_me = expect_json("GET", "/auth/me", bearer_token=parent)
    parent_user = parent_me.get("user")
    parent_memberships = parent_me.get("memberships")
    if (
        not isinstance(parent_user, dict)
        or parent_user.get("email") != require_text(config, "parent_email").lower()
        or not isinstance(parent_memberships, list)
        or not any(
            isinstance(membership, dict)
            and isinstance(membership.get("school"), dict)
            and membership["school"].get("id") == school_id
            and "parent" in membership.get("role_codes", [])
            for membership in parent_memberships
        )
    ):
        fail("Parent bearer token does not match the configured family-scoped identity.")
    expect_json("GET", f"/schools/{school_id}", bearer_token=school_admin)
    expect_json(
        "GET",
        f"/schools/{other_school_id}",
        bearer_token=school_admin,
        expected_status={403, 404},
    )
    expect_json("GET", "/admin/dashboard", bearer_token=support_admin)
    expect_json(
        "PATCH",
        f"/schools/{school_id}",
        bearer_token=support_admin,
        expected_status=403,
        data={},
    )
    own_invoice = expect_json(
        "GET",
        f"/schools/{school_id}/invoices/{config['parent_invoice_id']}",
        bearer_token=parent,
    )
    expect_json(
        "GET",
        f"/schools/{school_id}/invoices/{config['unrelated_invoice_id']}",
        bearer_token=parent,
        expected_status={403, 404},
    )
    verify_browser_session(
        PORTAL_URL,
        require_text(config, "portal_cookie_header"),
        "Portal",
    )
    verify_browser_session(
        ADMIN_URL,
        require_text(config, "admin_cookie_header"),
        "Platform admin",
    )

    evidence = {
        "release_sha": release_sha,
        "verified_at": datetime.now(UTC).isoformat(),
        "staff_auth": {
            "user_id": staff_user.get("id"),
            "own_school_authorized": True,
            "cross_tenant_school_denied": True,
        },
        "support_admin": {
            "dashboard_read": True,
            "school_mutation_denied": True,
        },
        "parent_scope": {
            "own_invoice_id": own_invoice.get("id"),
            "unrelated_invoice_denied": True,
        },
        "browser_sessions": {"portal": "authenticated", "admin": "authenticated"},
        "billing_pdf": verify_pdf(
            school_admin,
            school_id,
            str(config["billing_document_id"]),
        ),
        "receipt_pipeline": verify_receipt_pipeline(
            school_admin,
            school_id,
            Path(str(config["receipt_fixture_path"])),
        ),
        "messaging": verify_messaging(
            school_admin,
            school_id,
            str(config["message_template_id"]),
            str(config["parent_invoice_id"]),
            release_sha,
        ),
        "operations": verify_provider_configuration_and_queue_readiness(support_admin),
    }
    write_evidence(evidence_path, evidence)
    print("Authenticated production RBAC, PDF, receipt, messaging, and operations smoke passed.")


if __name__ == "__main__":
    main()
