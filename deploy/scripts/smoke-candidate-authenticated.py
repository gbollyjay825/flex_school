#!/usr/bin/env python3
from __future__ import annotations

import html
import json
import os
import re
import stat
import sys
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, cast
from uuid import UUID

API_HOST = "api.flexschools.ng"
PORTAL_HOST = "flexschools.ng"
ADMIN_HOST = "admin.flexschools.ng"


def fail(message: str) -> NoReturn:
    raise RuntimeError(message)


def secure_root_file(path: Path, label: str) -> None:
    if os.geteuid() != 0:
        fail(f"{label} validation must run as root.")
    if not path.is_file() or path.is_symlink():
        fail(f"{label} must be a regular, non-symlink file.")
    file_stat = path.stat()
    if stat.S_IMODE(file_stat.st_mode) not in {0o400, 0o600}:
        fail(f"{label} mode must be 0400 or 0600.")
    if file_stat.st_uid != 0:
        fail(f"{label} must be owned by root.")


def require_text(
    document: dict[str, Any],
    field: str,
    *,
    minimum: int = 1,
) -> str:
    value = document.get(field)
    if not isinstance(value, str) or len(value.strip()) < minimum:
        fail(f"Candidate smoke configuration field {field} is invalid.")
    if "\r" in value or "\n" in value:
        fail(f"Candidate smoke configuration field {field} contains a newline.")
    return value.strip()


def require_uuid(document: dict[str, Any], field: str) -> str:
    value = require_text(document, field)
    try:
        parsed = UUID(value)
    except ValueError as exc:
        fail(f"Candidate smoke configuration field {field} must be a UUID.")
        raise AssertionError from exc
    if parsed.int == 0:
        fail(f"Candidate smoke configuration field {field} cannot be nil.")
    return str(parsed)


def load_configuration(path: Path, release_sha: str) -> dict[str, Any]:
    secure_root_file(path, "Candidate authenticated-smoke configuration")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"Candidate smoke configuration is invalid JSON: {exc}")
    if not isinstance(document, dict):
        fail("Candidate smoke configuration must be a JSON object.")
    if document.get("release_sha") != release_sha:
        fail("Candidate smoke configuration does not match the release SHA.")
    for field in (
        "school_admin_bearer_token",
        "support_admin_bearer_token",
        "parent_bearer_token",
        "portal_cookie_header",
        "admin_cookie_header",
        "school_admin_email",
        "school_admin_full_name",
        "support_admin_email",
        "support_admin_full_name",
        "parent_email",
    ):
        minimum = 16 if field.endswith(("token", "cookie_header")) else 3
        document[field] = require_text(document, field, minimum=minimum)
    for field in (
        "school_id",
        "other_school_id",
        "parent_invoice_id",
        "unrelated_invoice_id",
    ):
        document[field] = require_uuid(document, field)
    if document["school_id"] == document["other_school_id"]:
        fail("Candidate smoke schools must be distinct.")
    if document["parent_invoice_id"] == document["unrelated_invoice_id"]:
        fail("Candidate smoke invoices must be distinct.")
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
    host: str,
    bearer_token: str | None = None,
    cookie_header: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = {
        "Host": host,
        "X-Forwarded-Host": host,
        "X-Forwarded-Proto": "https",
        "User-Agent": "flexschools-candidate-authenticated-smoke/1",
        "X-Request-ID": f"candidate-smoke-{uuid.uuid4()}",
    }
    if bearer_token is not None:
        headers["Authorization"] = f"Bearer {bearer_token}"
    if cookie_header is not None:
        headers["Cookie"] = cookie_header
    # The candidate URL is built from validated loopback ports by this script.
    request = urllib.request.Request(  # noqa: S310
        url,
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
        fail(f"Candidate smoke request failed for {host}: {exc.reason}")


def json_document(payload: bytes, label: str) -> dict[str, Any]:
    try:
        document = json.loads(payload)
    except json.JSONDecodeError:
        fail(f"{label} response was not valid JSON.")
    if not isinstance(document, dict):
        fail(f"{label} response must be a JSON object.")
    return cast(dict[str, Any], document)


def api_json(
    api_root: str,
    path: str,
    *,
    bearer_token: str | None = None,
    expected_status: int | set[int] = 200,
) -> dict[str, Any]:
    status, headers, payload = http_request(
        "GET",
        f"{api_root}{path}",
        host=API_HOST,
        bearer_token=bearer_token,
    )
    accepted = {expected_status} if isinstance(expected_status, int) else expected_status
    if status not in accepted:
        detail = payload.decode("utf-8", errors="replace")[:500]
        fail(f"GET {path} returned HTTP {status}; expected {accepted}: {detail}")
    request_id = headers.get("x-request-id", "")
    if not request_id:
        fail(f"GET {path} did not return an X-Request-ID.")
    return json_document(payload, f"GET {path}")


def active_memberships(me: dict[str, Any]) -> list[dict[str, Any]]:
    memberships = me.get("memberships")
    if not isinstance(memberships, list):
        fail("Auth0 identity response is missing memberships.")
    return [
        membership
        for membership in memberships
        if isinstance(membership, dict) and membership.get("status") == "active"
    ]


def platform_roles(me: dict[str, Any]) -> list[str]:
    platform = me.get("platform")
    if not isinstance(platform, dict) or not isinstance(platform.get("role_codes"), list):
        fail("Auth0 identity response is missing platform roles.")
    return [str(role) for role in platform["role_codes"]]


def assert_user(me: dict[str, Any], email: str, label: str) -> dict[str, Any]:
    user = me.get("user")
    if (
        not isinstance(user, dict)
        or user.get("email") != email.lower()
        or user.get("status") != "active"
    ):
        fail(f"{label} bearer token does not match the active configured identity.")
    return cast(dict[str, Any], user)


def assert_school_membership(
    me: dict[str, Any],
    *,
    school_id: str,
    exact_role: str,
    label: str,
) -> None:
    memberships = active_memberships(me)
    if len(memberships) != 1:
        fail(f"{label} must have exactly one active school membership.")
    membership = memberships[0]
    school = membership.get("school")
    roles = membership.get("role_codes")
    if not isinstance(school, dict) or school.get("id") != school_id or roles != [exact_role]:
        fail(f"{label} does not have the exact configured school role.")


def verify_browser_session(
    url: str,
    *,
    host: str,
    cookie_header: str,
    label: str,
    expected_identity: str,
) -> None:
    status, headers, body = http_request(
        "GET",
        url,
        host=host,
        cookie_header=cookie_header,
    )
    if status != 200:
        fail(f"Candidate {label} authenticated route returned HTTP {status}.")
    if "location" in headers:
        fail(f"Candidate {label} authenticated route redirected unexpectedly.")
    lowered = body[:250_000].lower()
    if b"sign in" in lowered and b"session" in lowered:
        fail(f"Candidate {label} rendered a session-expired page.")
    encoded_identity = html.escape(expected_identity).encode("utf-8")
    if encoded_identity not in body[:500_000]:
        fail(f"Candidate {label} session does not match its configured identity.")


def write_evidence(path: Path, document: dict[str, Any]) -> None:
    if not path.is_absolute():
        fail("Candidate smoke evidence path must be absolute.")
    if not path.parent.is_dir() or path.parent.is_symlink():
        fail("Candidate smoke evidence parent must be a regular directory.")
    parent_stat = path.parent.stat()
    if parent_stat.st_uid != 0 or stat.S_IMODE(parent_stat.st_mode) & 0o077:
        fail(
            "Candidate smoke evidence parent must be root-owned and inaccessible "
            "to group and other users."
        )
    if path.exists() or path.is_symlink():
        fail("Candidate smoke evidence already exists; refusing to overwrite it.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2)
        handle.write("\n")


def parse_port(value: str, label: str) -> int:
    if not value.isdigit():
        fail(f"{label} must be a numeric loopback port.")
    port = int(value)
    if port < 1024 or port > 65535:
        fail(f"{label} is outside the permitted port range.")
    return port


def main() -> None:
    if len(sys.argv) != 7:
        raise SystemExit(
            "Usage: smoke-candidate-authenticated.py "
            "<secure-config-json> <release-sha> <api-port> <portal-port> "
            "<admin-port> <evidence-json>"
        )
    config_path = Path(sys.argv[1])
    release_sha = sys.argv[2]
    api_port = parse_port(sys.argv[3], "API port")
    portal_port = parse_port(sys.argv[4], "Portal port")
    admin_port = parse_port(sys.argv[5], "Admin port")
    evidence_path = Path(sys.argv[6])
    if not config_path.is_absolute():
        raise SystemExit("Candidate smoke configuration path must be absolute.")
    if not re.fullmatch(r"[0-9a-f]{40}", release_sha):
        raise SystemExit("Release SHA must contain 40 lowercase hexadecimal characters.")
    config = load_configuration(config_path, release_sha)
    api_root = f"http://127.0.0.1:{api_port}/api/v1"

    version = api_json(api_root, "/version")
    if version.get("release_sha") != release_sha:
        fail("Candidate API version does not match the immutable release SHA.")
    readiness = api_json(api_root, "/health/ready")
    if readiness.get("status") != "ok":
        fail("Candidate API readiness is not healthy.")

    school_admin_token = require_text(config, "school_admin_bearer_token")
    support_admin_token = require_text(config, "support_admin_bearer_token")
    parent_token = require_text(config, "parent_bearer_token")
    school_id = str(config["school_id"])
    other_school_id = str(config["other_school_id"])

    school_admin_me = api_json(
        api_root,
        "/auth/me",
        bearer_token=school_admin_token,
    )
    school_admin_user = assert_user(
        school_admin_me,
        require_text(config, "school_admin_email"),
        "School admin",
    )
    if platform_roles(school_admin_me):
        fail("Candidate school-admin identity has unexpected platform roles.")
    assert_school_membership(
        school_admin_me,
        school_id=school_id,
        exact_role="school_admin",
        label="School admin",
    )

    support_me = api_json(
        api_root,
        "/auth/me",
        bearer_token=support_admin_token,
    )
    support_user = assert_user(
        support_me,
        require_text(config, "support_admin_email"),
        "Support admin",
    )
    if platform_roles(support_me) != ["support_admin"]:
        fail("Candidate support identity does not have the exact read-only platform role.")
    if active_memberships(support_me):
        fail("Candidate support identity has an unexpected active school membership.")

    parent_me = api_json(api_root, "/auth/me", bearer_token=parent_token)
    parent_user = assert_user(
        parent_me,
        require_text(config, "parent_email"),
        "Parent",
    )
    if platform_roles(parent_me):
        fail("Candidate parent identity has unexpected platform roles.")
    assert_school_membership(
        parent_me,
        school_id=school_id,
        exact_role="parent",
        label="Parent",
    )

    own_school = api_json(
        api_root,
        f"/schools/{school_id}",
        bearer_token=school_admin_token,
    )
    if own_school.get("id") != school_id or own_school.get("status") != "active":
        fail("Candidate school-admin own-school response is invalid.")
    api_json(
        api_root,
        f"/schools/{other_school_id}",
        bearer_token=school_admin_token,
        expected_status={403, 404},
    )
    api_json(api_root, "/admin/dashboard", bearer_token=support_admin_token)

    own_invoice = api_json(
        api_root,
        f"/schools/{school_id}/invoices/{config['parent_invoice_id']}",
        bearer_token=parent_token,
    )
    if (
        own_invoice.get("id") != config["parent_invoice_id"]
        or own_invoice.get("currency") != "NGN"
        or own_invoice.get("balance_kobo") != 10_000
        or own_invoice.get("state") != "issued"
    ):
        fail("Candidate parent invoice does not match the controlled release fixture.")
    api_json(
        api_root,
        f"/schools/{school_id}/invoices/{config['unrelated_invoice_id']}",
        bearer_token=parent_token,
        expected_status={403, 404},
    )

    verify_browser_session(
        f"http://127.0.0.1:{portal_port}/portal",
        host=PORTAL_HOST,
        cookie_header=require_text(config, "portal_cookie_header"),
        label="portal",
        expected_identity=require_text(config, "school_admin_full_name"),
    )
    verify_browser_session(
        f"http://127.0.0.1:{admin_port}/",
        host=ADMIN_HOST,
        cookie_header=require_text(config, "admin_cookie_header"),
        label="platform admin",
        expected_identity=require_text(config, "support_admin_full_name"),
    )

    write_evidence(
        evidence_path,
        {
            "release_sha": release_sha,
            "verified_at": datetime.now(UTC).isoformat(),
            "candidate_loopback": {
                "api_port": api_port,
                "portal_port": portal_port,
                "admin_port": admin_port,
                "forwarded_proto": "https",
            },
            "api": {
                "host": API_HOST,
                "release_sha": version["release_sha"],
                "readiness": "ok",
            },
            "school_admin": {
                "user_id": school_admin_user.get("id"),
                "role": "school_admin",
                "own_school_authorized": True,
                "cross_tenant_school_denied": True,
            },
            "support_admin": {
                "user_id": support_user.get("id"),
                "role": "support_admin",
                "dashboard_read": True,
                "active_school_memberships": 0,
            },
            "parent": {
                "user_id": parent_user.get("id"),
                "role": "parent",
                "own_invoice_id": own_invoice["id"],
                "unrelated_invoice_denied": True,
            },
            "browser_sessions": {
                "portal": "authenticated",
                "admin": "authenticated",
            },
        },
    )
    print("Read-only candidate Auth0, RBAC, tenant, and session smoke passed.")


if __name__ == "__main__":
    main()
