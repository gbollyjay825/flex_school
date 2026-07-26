from __future__ import annotations

import json
import logging

from django.test import override_settings

from apps.core.logging import JsonFormatter


def _record(
    *,
    message: str,
    args: tuple[object, ...] = (),
    exc_info: tuple[type[BaseException], BaseException, object] | None = None,
    **extra: object,
) -> logging.LogRecord:
    record = logging.LogRecord(
        name="apps.core.tests",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=args,
        exc_info=exc_info,  # type: ignore[arg-type]
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


@override_settings(RUNTIME_ROLE="api", RELEASE_SHA="a" * 40)
def test_json_formatter_emits_only_allowlisted_operational_fields() -> None:
    secret = "opaque-payment-token-and-private-storage-key"
    try:
        raise ValueError(f"provider failed for {secret}")
    except ValueError as error:
        record = _record(
            message="billing_document_read_failed",
            exc_info=(ValueError, error, error.__traceback__),
            request_id="nginx-request-123",
            document_id="07f87ca7-b543-4b6d-92c1-12148586235c",
            storage_key=secret,
        )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["event"] == "billing_document_read_failed"
    assert payload["service"] == "flexschools-api"
    assert payload["release_sha"] == "a" * 40
    assert payload["request_id"] == "nginx-request-123"
    assert payload["document_id"] == "07f87ca7-b543-4b6d-92c1-12148586235c"
    assert payload["error_type"] == "ValueError"
    assert "storage_key" not in payload
    assert secret not in json.dumps(payload)


def test_json_formatter_never_interpolates_framework_paths_or_arguments() -> None:
    secret = "opaque-public-payment-token"
    record = _record(
        message="Not Found: %s",
        args=(f"/api/v1/public/payment-links/{secret}",),
    )

    encoded = JsonFormatter().format(record)
    payload = json.loads(encoded)

    assert payload["event"] == "framework_log_event"
    assert secret not in encoded
    assert "/api/v1/public/payment-links/" not in encoded


def test_json_formatter_omits_invalid_request_ids_and_free_form_extras() -> None:
    payload = json.loads(
        JsonFormatter().format(
            _record(
                message="provider_request_failed",
                request_id="line-one\nline-two",
                error_code="network_error",
                arbitrary_payload={"token": "must-not-render"},
            )
        )
    )

    assert payload["error_code"] == "network_error"
    assert "request_id" not in payload
    assert "arbitrary_payload" not in payload
