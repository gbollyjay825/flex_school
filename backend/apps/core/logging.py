from __future__ import annotations

import json
import logging
import math
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from django.conf import settings

from apps.core.middleware import get_request_id

_EVENT_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{2,100}$")
_LOGGER_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,160}$")
_REQUEST_ID_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,100}$")
_SAFE_TEXT_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,255}$")
_RELEASE_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_ALLOWED_EXTRA_FIELDS = frozenset(
    {
        "attempt",
        "batch_id",
        "delivery_count",
        "document_id",
        "error_code",
        "error_type",
        "max_attempts",
        "method",
        "outbox_event_id",
        "outcome",
        "provider",
        "queue",
        "receipt_id",
        "recipient_id",
        "recovered",
        "release_sha",
        "report_export_id",
        "request_id",
        "retry_in_seconds",
        "run_id",
        "scheduled",
        "school_id",
        "service",
        "state",
        "status_code",
        "task_id",
        "task_name",
        "topic",
    }
)


def _safe_text(value: object) -> str:
    candidate = str(value).strip()
    return candidate if _SAFE_TEXT_PATTERN.fullmatch(candidate) else ""


def _safe_request_id(value: object) -> str:
    return value if isinstance(value, str) and _REQUEST_ID_PATTERN.fullmatch(value) else ""


def _service_name() -> str:
    role = str(getattr(settings, "RUNTIME_ROLE", "")).strip().lower()
    return {
        "api": "flexschools-api",
        "migration": "flexschools-migration",
        "worker": "flexschools-worker",
    }.get(role, "flexschools-backend")


def _safe_extra(value: object) -> bool | int | float | str | None:
    if isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, UUID):
        return str(value)
    candidate = _safe_text(value)
    return candidate or None


class JsonFormatter(logging.Formatter):
    """Emit allowlisted operational facts without interpolated log content.

    Django and web-server records can contain request paths in ``record.args``.
    Public payment tokens, query strings, provider payloads and exception
    messages must therefore never be rendered into production logs.
    """

    RESERVED = frozenset(logging.makeLogRecord({}).__dict__)

    def format(self, record: logging.LogRecord) -> str:
        raw_event = record.msg if isinstance(record.msg, str) else ""
        event = raw_event if _EVENT_PATTERN.fullmatch(raw_event) else "framework_log_event"
        logger_name = record.name if _LOGGER_PATTERN.fullmatch(record.name) else "unknown_logger"
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "service": _service_name(),
            "logger": logger_name,
            "event": event,
        }

        release_sha = str(getattr(settings, "RELEASE_SHA", "")).strip()
        if _RELEASE_SHA_PATTERN.fullmatch(release_sha):
            payload["release_sha"] = release_sha

        request_id = _safe_request_id(getattr(record, "request_id", None) or get_request_id())
        if request_id:
            payload["request_id"] = request_id

        for key in _ALLOWED_EXTRA_FIELDS:
            if key in self.RESERVED or key in {"request_id", "release_sha", "service"}:
                continue
            value = _safe_extra(getattr(record, key, None))
            if value is not None:
                payload[key] = value

        if record.exc_info and record.exc_info[0] is not None:
            error_type = _safe_text(record.exc_info[0].__name__)
            if error_type:
                payload["error_type"] = error_type

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
