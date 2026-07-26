from __future__ import annotations

import json
import math
import os
import re
import stat
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

CONFIRMATION_ENV = "FLEXSCHOOLS_PERF_CONFIRM_DISPOSABLE_STAGING"
CONFIRMATION_VALUE = "I_ACKNOWLEDGE_THIS_IS_DISPOSABLE_STAGING"
STAGING_ALLOWLIST_ENV = "FLEXSCHOOLS_PERF_STAGING_HOST_ALLOWLIST"
PRODUCTION_HOSTS = {
    "flexschools.ng",
    "www.flexschools.ng",
    "admin.flexschools.ng",
    "api.flexschools.ng",
}
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")


class HarnessError(RuntimeError):
    """A safe operator-facing harness failure."""


class RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Reject redirects so bearer credentials never cross origins."""

        return None


REDIRECT_HANDLER = RejectRedirectHandler()
HTTP_OPENER = urllib.request.build_opener(REDIRECT_HANDLER)


@dataclass(frozen=True)
class HttpResult:
    status: int
    body: bytes
    final_url: str

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except json.JSONDecodeError as exc:
            raise HarnessError(f"HTTP {self.status} response was not valid JSON.") from exc


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: UP017


def require_release_sha(value: str) -> str:
    if SHA_PATTERN.fullmatch(value) is None:
        raise HarnessError("release SHA must contain 40 lowercase hexadecimal characters.")
    return value


def require_disposable_staging(base_url: str) -> str:
    parsed = urlsplit(base_url)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if (
        not hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise HarnessError(
            "base URL must be an origin without credentials, path, query, or fragment."
        )
    if hostname in PRODUCTION_HOSTS:
        raise HarnessError(f"production host {hostname!r} is forbidden.")

    explicit_hosts = {
        value.strip().lower().rstrip(".")
        for value in os.getenv(STAGING_ALLOWLIST_ENV, "").split(",")
        if value.strip()
    }
    labels = set(re.split(r"[.-]", hostname))
    looks_like_staging = bool(labels.intersection({"stage", "staging", "stg"}))
    local = hostname in {"localhost", "127.0.0.1", "::1"}
    if not (looks_like_staging or local or hostname in explicit_hosts):
        raise HarnessError(
            f"host is not recognizably staging; add its exact hostname to {STAGING_ALLOWLIST_ENV}."
        )
    if parsed.scheme != "https" and not local:
        raise HarnessError("remote staging URLs must use HTTPS.")
    if parsed.scheme not in {"http", "https"}:
        raise HarnessError("base URL must use HTTP or HTTPS.")
    if os.getenv(CONFIRMATION_ENV) != CONFIRMATION_VALUE:
        raise HarnessError(
            f"set {CONFIRMATION_ENV}={CONFIRMATION_VALUE} after confirming the "
            "tenant and database are disposable."
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def _validate_regular_owned_file(path: Path, *, private: bool) -> Path:
    if path.is_symlink():
        raise HarnessError(f"{path} must not be a symlink.")
    try:
        file_stat = path.stat()
    except OSError as exc:
        raise HarnessError(f"cannot access {path}: {exc}") from exc
    if not stat.S_ISREG(file_stat.st_mode):
        raise HarnessError(f"{path} must be a regular file.")
    if file_stat.st_uid != os.geteuid():
        raise HarnessError(f"{path} must be owned by the current operator.")
    if private and stat.S_IMODE(file_stat.st_mode) not in {0o400, 0o600}:
        raise HarnessError(
            f"{path} contains credentials or identifiers and must be mode 0400 or 0600."
        )
    return path


def read_json_file(path_value: str | Path, *, private: bool = False) -> Any:
    path = _validate_regular_owned_file(Path(path_value), private=private)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"cannot read JSON from {path}: {exc}") from exc


def read_private_text(path_value: str | Path) -> str:
    path = _validate_regular_owned_file(Path(path_value), private=True)
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise HarnessError(f"cannot read {path}: {exc}") from exc
    if not value:
        raise HarnessError(f"{path} must not be empty.")
    return value


def write_evidence(path_value: str | Path, document: dict[str, Any]) -> Path:
    path = Path(path_value)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise HarnessError(f"refusing to overwrite existing evidence file {path}.") from exc
    except OSError as exc:
        raise HarnessError(f"cannot write evidence to {path}: {exc}") from exc
    return path


def nearest_rank_percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise HarnessError("cannot calculate a percentile without samples.")
    if not 0 < percentile <= 100:
        raise HarnessError("percentile must be greater than zero and at most 100.")
    ordered = sorted(values)
    index = max(0, math.ceil((percentile / 100) * len(ordered)) - 1)
    return ordered[index]


def render_template(value: Any, replacements: dict[str, str]) -> Any:
    if isinstance(value, str):
        rendered = value
        for key, replacement in replacements.items():
            rendered = rendered.replace(f"${{{key}}}", replacement)
        unresolved = re.findall(r"\$\{[a-z_][a-z0-9_]*\}", rendered)
        if unresolved:
            raise HarnessError(f"unresolved template variable: {unresolved[0]}")
        return rendered
    if isinstance(value, list):
        return [render_template(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: render_template(item, replacements) for key, item in value.items()}
    return value


def request(
    *,
    base_url: str,
    path: str,
    token: str,
    method: str = "GET",
    body: Any | None = None,
    headers: dict[str, str] | None = None,
    timeout_seconds: float = 20.0,
) -> HttpResult:
    parsed_path = urlsplit(path)
    if parsed_path.scheme or parsed_path.netloc or not path.startswith("/"):
        raise HarnessError("request paths must be absolute paths on the staging origin.")
    url = urljoin(f"{base_url}/", path.lstrip("/"))
    parsed_url = urlsplit(url)
    if parsed_url.scheme not in {"http", "https"}:
        raise HarnessError("request URL must use HTTP or HTTPS.")
    encoded_body = None
    request_headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "FlexSchools-G3-Performance-Gate/1.0",
    }
    if body is not None:
        encoded_body = json.dumps(body, separators=(",", ":")).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    outgoing = urllib.request.Request(  # noqa: S310 - URL scheme and origin are validated above.
        url,
        data=encoded_body,
        headers=request_headers,
        method=method,
    )
    try:
        with HTTP_OPENER.open(  # noqa: S310 - URL scheme and origin are validated above.
            outgoing,
            timeout=timeout_seconds,
        ) as response:
            result = HttpResult(
                status=response.status,
                body=response.read(2_000_000),
                final_url=response.geturl(),
            )
    except urllib.error.HTTPError as exc:
        result = HttpResult(
            status=exc.code,
            body=exc.read(2_000_000),
            final_url=exc.geturl(),
        )
    except (OSError, urllib.error.URLError) as exc:
        raise HarnessError(
            f"request failed before receiving an HTTP response: {type(exc).__name__}"
        ) from exc

    expected_origin = urlsplit(base_url)
    final_origin = urlsplit(result.final_url)
    if (final_origin.scheme, final_origin.netloc) != (
        expected_origin.scheme,
        expected_origin.netloc,
    ):
        raise HarnessError("request redirected away from the staging origin.")
    return result


def require_json_object(result: HttpResult, expected_statuses: set[int]) -> dict[str, Any]:
    if result.status not in expected_statuses:
        raise HarnessError(f"API returned HTTP {result.status}.")
    value = result.json()
    if not isinstance(value, dict):
        raise HarnessError("API response must be a JSON object.")
    return value
