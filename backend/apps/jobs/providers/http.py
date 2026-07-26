from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, cast

from apps.jobs.logging import job_error_fields, job_log_extra
from apps.jobs.providers.base import ProviderRequestError, json_mapping

MAX_PROVIDER_RESPONSE_BYTES = 2 * 1024 * 1024
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HttpRequest:
    provider: str
    method: str
    url: str
    headers: Mapping[str, str]
    body: bytes | None
    timeout_seconds: float


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: Mapping[str, str]
    body: bytes

    def json(self, *, provider: str) -> dict[str, Any]:
        try:
            decoded = json.loads(self.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderRequestError(
                provider,
                code="invalid_json",
                message=f"{provider} returned malformed JSON.",
                status_code=self.status_code,
            ) from exc
        return json_mapping(decoded, provider=provider)


Transport = Callable[[HttpRequest], HttpResponse]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        request: Any,
        file_pointer: Any,
        code: int,
        message: str,
        headers: Any,
        new_url: str,
    ) -> None:
        del request, file_pointer, code, message, headers, new_url
        return None


def _read_bounded(response: Any) -> bytes:
    body = cast(bytes, response.read(MAX_PROVIDER_RESPONSE_BYTES + 1))
    if len(body) > MAX_PROVIDER_RESPONSE_BYTES:
        raise ValueError("Provider response exceeded the configured size limit.")
    return body


def urllib_transport(request: HttpRequest) -> HttpResponse:
    parsed_url = urllib.parse.urlsplit(request.url)
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
    ):
        raise ProviderRequestError(
            request.provider,
            code="invalid_url",
            message=f"{request.provider} endpoint configuration is invalid.",
            retryable=False,
        )
    raw_request = urllib.request.Request(  # noqa: S310 - HTTPS validated above.
        request.url,
        data=request.body,
        headers=dict(request.headers),
        method=request.method,
    )
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(  # noqa: S310 - HTTPS validated above; redirects disabled.
            raw_request,
            timeout=request.timeout_seconds,
        ) as response:
            return HttpResponse(
                status_code=int(response.status),
                headers={str(key).lower(): str(value) for key, value in response.headers.items()},
                body=_read_bounded(response),
            )
    except urllib.error.HTTPError as exc:
        try:
            body = _read_bounded(exc)
        except ValueError:
            body = b""
        return HttpResponse(
            status_code=int(exc.code),
            headers={str(key).lower(): str(value) for key, value in exc.headers.items()},
            body=body,
        )
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise ProviderRequestError(
            request.provider,
            code="network_error",
            message=f"{request.provider} could not be reached.",
            retryable=True,
        ) from exc


class JsonHttpClient:
    def __init__(
        self,
        provider: str,
        *,
        transport: Transport | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        if timeout_seconds <= 0 or timeout_seconds > 60:
            raise ValueError("timeout_seconds must be between 0 and 60.")
        self.provider = provider
        self.transport = transport or urllib_transport
        self.timeout_seconds = timeout_seconds

    def _send_json(
        self,
        request: HttpRequest,
        *,
        expected_statuses: tuple[int, ...],
    ) -> dict[str, Any]:
        try:
            response = self.transport(request)
            if response.status_code not in expected_statuses:
                raise ProviderRequestError(
                    self.provider,
                    code="http_error",
                    message=f"{self.provider} rejected the request.",
                    status_code=response.status_code,
                )
            payload = response.json(provider=self.provider)
        except ProviderRequestError as exc:
            logger.warning(
                "provider_request_failed",
                extra=job_log_extra(
                    method=request.method,
                    **job_error_fields(
                        exc,
                        default_code="provider_request_failed",
                        fallback_provider=self.provider,
                    ),
                ),
            )
            raise
        except Exception as exc:
            logger.error(
                "provider_request_failed",
                extra=job_log_extra(
                    method=request.method,
                    **job_error_fields(
                        exc,
                        default_code="provider_transport_error",
                        fallback_provider=self.provider,
                    ),
                ),
            )
            raise

        logger.info(
            "provider_request_succeeded",
            extra=job_log_extra(
                provider=self.provider,
                method=request.method,
                status_code=response.status_code,
                outcome="accepted",
            ),
        )
        return payload

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
        expected_statuses: tuple[int, ...] = (200,),
    ) -> dict[str, Any]:
        request_headers = {
            "Accept": "application/json",
            "User-Agent": "FlexSchools/1.0",
            **dict(headers or {}),
        }
        body = None
        if payload is not None:
            body = json.dumps(
                dict(payload),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        return self._send_json(
            HttpRequest(
                provider=self.provider,
                method=method.upper(),
                url=url,
                headers=request_headers,
                body=body,
                timeout_seconds=self.timeout_seconds,
            ),
            expected_statuses=expected_statuses,
        )

    def request_form(
        self,
        method: str,
        url: str,
        *,
        form: Mapping[str, str],
        headers: Mapping[str, str] | None = None,
        expected_statuses: tuple[int, ...] = (200,),
    ) -> dict[str, Any]:
        body = urllib.parse.urlencode(dict(form)).encode("ascii")
        request_headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "FlexSchools/1.0",
            **dict(headers or {}),
        }
        return self._send_json(
            HttpRequest(
                provider=self.provider,
                method=method.upper(),
                url=url,
                headers=request_headers,
                body=body,
                timeout_seconds=self.timeout_seconds,
            ),
            expected_statuses=expected_statuses,
        )
