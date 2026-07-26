from __future__ import annotations

from ipaddress import ip_address, ip_network
from typing import cast

from django.conf import settings
from rest_framework.request import Request

from apps.core.errors import AppError, PayloadTooLargeError

MAX_WEBHOOK_BODY_BYTES = 256 * 1024


def request_id(request: Request) -> str:
    return getattr(request, "request_id", "")


def source_ip(request: Request) -> str | None:
    direct_value = request.META.get("REMOTE_ADDR")
    if not direct_value:
        return None
    try:
        direct_ip = ip_address(str(direct_value).strip())
    except ValueError:
        return None

    if settings.REST_FRAMEWORK.get("NUM_PROXIES") != 1:
        return direct_ip.compressed

    trusted_proxy = False
    for cidr in settings.TRUSTED_PROXY_CIDRS:
        try:
            if direct_ip in ip_network(cidr, strict=True):
                trusted_proxy = True
                break
        except ValueError:
            continue
    if not trusted_proxy:
        return direct_ip.compressed

    forwarded_value = request.META.get("HTTP_X_FORWARDED_FOR")
    if not forwarded_value:
        return direct_ip.compressed
    forwarded_addresses = str(forwarded_value).split(",")
    # The edge overwrites X-Forwarded-For, so a chain indicates a bypass or
    # a configuration regression and is not accepted as an audit identity.
    if len(forwarded_addresses) != 1:
        return direct_ip.compressed
    try:
        return ip_address(forwarded_addresses[0].strip()).compressed
    except ValueError:
        return direct_ip.compressed


def read_limited_body(
    request: Request,
    *,
    max_bytes: int = MAX_WEBHOOK_BODY_BYTES,
) -> bytes:
    """Read at most ``max_bytes`` without first materialising the full body."""
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive.")
    raw_content_length = request.META.get("CONTENT_LENGTH")
    if raw_content_length not in (None, ""):
        try:
            content_length = int(str(raw_content_length), 10)
        except ValueError as exc:
            raise AppError(
                code="invalid_content_length",
                message="The Content-Length header is invalid.",
            ) from exc
        if content_length < 0:
            raise AppError(
                code="invalid_content_length",
                message="The Content-Length header is invalid.",
            )
        if content_length > max_bytes:
            raise PayloadTooLargeError(
                code="webhook_payload_too_large",
                message="Webhook payloads cannot exceed 256 KiB.",
                details={"max_bytes": max_bytes},
            )

    stream = request.stream
    if stream is None:
        return b""
    body = cast(bytes, stream.read(max_bytes + 1))
    if len(body) > max_bytes:
        raise PayloadTooLargeError(
            code="webhook_payload_too_large",
            message="Webhook payloads cannot exceed 256 KiB.",
            details={"max_bytes": max_bytes},
        )
    return body
