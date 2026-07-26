from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, NotRequired, TypedDict
from uuid import UUID

from django.conf import settings

from apps.jobs.models import OutboxEvent

_REQUEST_ID_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,100}$")
_SAFE_TEXT_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,255}$")
_RELEASE_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_LOG_CONTEXT: ContextVar[dict[str, bool | int | float | str] | None] = ContextVar(
    "jobs_log_context",
    default=None,
)
_ALLOWED_FIELDS = frozenset(
    {
        "attempt",
        "delivery_count",
        "error_code",
        "error_type",
        "max_attempts",
        "method",
        "outbox_event_id",
        "outcome",
        "provider",
        "queue",
        "recovered",
        "request_id",
        "retry_in_seconds",
        "scheduled",
        "school_id",
        "state",
        "status_code",
        "task_id",
        "task_name",
        "topic",
    }
)


class JobErrorLogFields(TypedDict):
    error_code: str
    error_type: str
    provider: NotRequired[str]
    status_code: NotRequired[int]


def safe_request_id(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value if _REQUEST_ID_PATTERN.fullmatch(value) else ""


def _safe_text(value: object) -> str:
    candidate = str(value).strip()
    return candidate if _SAFE_TEXT_PATTERN.fullmatch(candidate) else ""


def outbox_request_id(event: OutboxEvent) -> str:
    for source in (event.headers, event.payload):
        if not isinstance(source, Mapping):
            continue
        request_id = safe_request_id(source.get("request_id"))
        if request_id:
            return request_id
    return ""


def _service_name() -> str:
    role = str(getattr(settings, "RUNTIME_ROLE", "")).strip().lower()
    return {
        "api": "flexschools-api",
        "migration": "flexschools-migration",
        "worker": "flexschools-worker",
    }.get(role, "flexschools-jobs")


def _event_fields(event: OutboxEvent) -> dict[str, bool | int | float | str]:
    fields: dict[str, bool | int | float | str] = {
        "outbox_event_id": str(event.id),
        "queue": event.queue,
        "topic": event.topic,
        "attempt": event.attempt_count,
        "max_attempts": event.max_attempts,
    }
    request_id = outbox_request_id(event)
    if request_id:
        fields["request_id"] = request_id
    if event.school_id:
        fields["school_id"] = str(event.school_id)
    return fields


@contextmanager
def bind_outbox_log_context(
    event: OutboxEvent | None,
    *,
    event_id: UUID | None = None,
) -> Iterator[None]:
    context = _event_fields(event) if event is not None else {}
    if event is None and event_id is not None:
        context["outbox_event_id"] = str(event_id)
    token = _LOG_CONTEXT.set(context)
    try:
        yield
    finally:
        _LOG_CONTEXT.reset(token)


def job_log_extra(
    *,
    event: OutboxEvent | None = None,
    request_id: object = "",
    **fields: Any,
) -> dict[str, bool | int | float | str]:
    payload = dict(_LOG_CONTEXT.get() or {})
    if event is not None:
        payload.update(_event_fields(event))

    explicit_request_id = safe_request_id(request_id)
    if explicit_request_id:
        payload["request_id"] = explicit_request_id

    for key, value in fields.items():
        if key not in _ALLOWED_FIELDS or value is None:
            continue
        if isinstance(value, bool | int):
            payload[key] = value
        elif isinstance(value, float):
            if math.isfinite(value):
                payload[key] = value
        elif isinstance(value, UUID):
            payload[key] = str(value)
        else:
            safe_value = _safe_text(value)
            if safe_value:
                payload[key] = safe_value

    payload["service"] = _service_name()
    release_sha = str(getattr(settings, "RELEASE_SHA", "")).strip()
    if _RELEASE_SHA_PATTERN.fullmatch(release_sha):
        payload["release_sha"] = release_sha
    return payload


def job_error_fields(
    error: BaseException,
    *,
    default_code: str,
    fallback_provider: str = "",
) -> JobErrorLogFields:
    fields: JobErrorLogFields = {
        "error_code": _safe_text(getattr(error, "code", default_code)) or default_code,
        "error_type": _safe_text(type(error).__name__) or "Exception",
    }
    provider = _safe_text(getattr(error, "provider", "")) or _safe_text(fallback_provider)
    if provider:
        fields["provider"] = provider
    status_code = getattr(error, "status_code", None)
    if isinstance(status_code, int):
        fields["status_code"] = status_code
    return fields
