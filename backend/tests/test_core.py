from __future__ import annotations

import os
import ssl
import subprocess
import sys
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from apps.core.errors import ConflictError, PayloadTooLargeError
from apps.core.idempotency import acquire, complete
from apps.core.prometheus import prepare_multiprocess_directory
from apps.core.requests import MAX_WEBHOOK_BODY_BYTES, read_limited_body, source_ip
from apps.rbac.models import AuditEvent
from flexschools.settings.base import validate_production_database_url

pytestmark = pytest.mark.django_db


def test_health_request_ids_and_version(api_client: APIClient) -> None:
    live = api_client.get("/api/v1/health/live", HTTP_X_REQUEST_ID="release-smoke-1")
    assert live.status_code == 200
    assert live.json() == {"status": "ok"}
    assert live["X-Request-ID"] == "release-smoke-1"

    invalid = api_client.get("/api/v1/health/live", HTTP_X_REQUEST_ID="bad\nvalue")
    assert invalid.status_code == 200
    assert invalid["X-Request-ID"] != "bad\nvalue"

    ready = api_client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] == "ok"

    version = api_client.get("/api/v1/version")
    assert version.status_code == 200
    assert set(version.json()) == {"version", "release_sha", "build_time"}


def test_metrics_require_dedicated_token_and_have_bounded_labels(api_client: APIClient) -> None:
    denied = api_client.get("/metrics")
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "authentication_required"

    response = api_client.get(
        "/metrics",
        HTTP_AUTHORIZATION="Bearer test-metrics-token",
    )
    assert response.status_code == 200
    body = response.content.decode()
    assert "flexschools_http_requests_total" in body
    assert "flexschools_outbox_events" in body
    assert "flexschools_jobs_dead_letters" in body
    assert "flexschools_provider_webhook_lag_seconds" in body
    assert "flexschools_task_runs" in body
    assert "school_id" not in body
    assert "user_id" not in body


def test_prometheus_multiprocess_directory_is_safely_initialized(tmp_path: Path) -> None:
    directory = tmp_path / "prometheus"
    directory.mkdir()
    stale = directory / "counter_123.db"
    unrelated = directory / "operator-note.txt"
    stale.write_bytes(b"stale")
    unrelated.write_text("preserve", encoding="utf-8")

    prepared = prepare_multiprocess_directory(str(directory))

    assert prepared == directory.resolve()
    assert not stale.exists()
    assert unrelated.read_text(encoding="utf-8") == "preserve"
    with pytest.raises(ImproperlyConfigured, match="too broad"):
        prepare_multiprocess_directory("/")


def test_prometheus_multiprocess_registry_aggregates_worker_files(tmp_path: Path) -> None:
    directory = tmp_path / "multiprocess"
    directory.mkdir()
    script = """
import django
django.setup()
from prometheus_client import generate_latest
from apps.core.metrics import REQUEST_COUNT
from apps.core.prometheus import scrape_registry
REQUEST_COUNT.labels(method="GET", route="api/v1/health/live", status="200").inc()
print(generate_latest(scrape_registry()).decode("utf-8"))
"""
    environment = os.environ.copy()
    environment["DJANGO_SETTINGS_MODULE"] = "flexschools.settings.test"
    environment["PROMETHEUS_MULTIPROC_DIR"] = str(directory)
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )

    assert 'method="GET"' in result.stdout
    assert 'route="api/v1/health/live"' in result.stdout
    assert "flexschools_http_requests_total" in result.stdout


def test_errors_use_frozen_envelope(api_client: APIClient) -> None:
    response = api_client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response["X-Request-ID"]
    assert response.json() == {
        "error": {
            "code": "authentication_required",
            "message": "Valid authentication is required.",
            "details": {},
            "request_id": response["X-Request-ID"],
        }
    }


def test_unmatched_api_routes_use_frozen_error_envelope(api_client: APIClient) -> None:
    response = api_client.post(
        "/api/v1/does-not-exist",
        {},
        format="json",
        HTTP_X_REQUEST_ID="unknown-route-1",
    )
    assert response.status_code == 404
    assert response["X-Request-ID"] == "unknown-route-1"
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "The requested resource was not found.",
            "details": {},
            "request_id": "unknown-route-1",
        }
    }


def test_openapi_declares_request_ids_and_error_envelope() -> None:
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert schema is not None
    assert schema["components"]["schemas"]["ErrorEnvelope"]["required"] == ["error"]

    me_operation = schema["paths"]["/api/v1/auth/me"]["get"]
    assert me_operation["responses"]["401"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }
    for response in me_operation["responses"].values():
        assert "X-Request-ID" in response["headers"]

    public_operation = schema["paths"]["/api/v1/health/live"]["get"]
    assert "401" not in public_operation["responses"]
    assert "X-Request-ID" in public_operation["responses"]["200"]["headers"]
    webhook_operation = schema["paths"]["/api/v1/webhooks/paystack"]["post"]
    assert webhook_operation["responses"]["413"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }


def test_webhook_body_reader_rejects_declared_and_streamed_oversize_payloads() -> None:
    factory = APIRequestFactory()
    accepted_body = b'{"event":"accepted"}'
    accepted = Request(
        factory.generic(
            "POST",
            "/api/v1/webhooks/paystack",
            accepted_body,
            content_type="application/json",
        )
    )
    assert read_limited_body(accepted) == accepted_body

    declared_oversize = Request(
        factory.generic(
            "POST",
            "/api/v1/webhooks/paystack",
            b"{}",
            content_type="application/json",
            CONTENT_LENGTH=str(MAX_WEBHOOK_BODY_BYTES + 1),
        )
    )
    with pytest.raises(PayloadTooLargeError):
        read_limited_body(declared_oversize)

    streamed_oversize = Request(
        factory.generic(
            "POST",
            "/api/v1/webhooks/paystack",
            b"",
            content_type="application/json",
            CONTENT_LENGTH="",
        )
    )
    streamed_oversize._stream = BytesIO(  # noqa: SLF001
        b"x" * (MAX_WEBHOOK_BODY_BYTES + 1)
    )
    with pytest.raises(PayloadTooLargeError):
        read_limited_body(streamed_oversize)


@override_settings(
    TRUSTED_PROXY_CIDRS=["127.0.0.0/8", "172.16.0.0/12", "::1/128"],
    REST_FRAMEWORK={
        "NUM_PROXIES": 1,
    },
)
def test_source_ip_accepts_one_overwritten_header_only_from_trusted_proxy() -> None:
    factory = APIRequestFactory()
    trusted_request = Request(
        factory.get(
            "/api/v1/health/live",
            REMOTE_ADDR="172.18.0.1",
            HTTP_X_FORWARDED_FOR="198.51.100.21",
        )
    )
    assert source_ip(trusted_request) == "198.51.100.21"

    untrusted_request = Request(
        factory.get(
            "/api/v1/health/live",
            REMOTE_ADDR="8.8.8.8",
            HTTP_X_FORWARDED_FOR="198.51.100.22",
        )
    )
    assert source_ip(untrusted_request) == "8.8.8.8"


def test_rest_framework_has_exactly_one_trusted_proxy_hop() -> None:
    assert settings.REST_FRAMEWORK["NUM_PROXIES"] == 1


@override_settings(
    TRUSTED_PROXY_CIDRS=["172.16.0.0/12"],
    REST_FRAMEWORK={
        "NUM_PROXIES": 1,
    },
)
@pytest.mark.parametrize(
    "forwarded_value",
    [
        "198.51.100.31, 198.51.100.32",
        "not-an-ip-address",
        "",
    ],
)
def test_source_ip_rejects_forwarded_chains_and_invalid_values(
    forwarded_value: str,
) -> None:
    factory = APIRequestFactory()
    request = Request(
        factory.get(
            "/api/v1/health/live",
            REMOTE_ADDR="172.18.0.1",
            HTTP_X_FORWARDED_FOR=forwarded_value,
        )
    )
    assert source_ip(request) == "172.18.0.1"


def test_production_database_url_requires_one_verify_full_mode_and_ca(
    tmp_path: Path,
) -> None:
    default_cafile = ssl.get_default_verify_paths().cafile
    assert default_cafile is not None
    root_cert = Path(default_cafile)
    malformed_cert = tmp_path / "not-a-ca.crt"
    malformed_cert.write_text("not a CA certificate", encoding="utf-8")
    base = "postgresql://flexschools_api:strong-password@db.vendor.net:5432/flexschools"
    validate_production_database_url(f"{base}?sslmode=verify-full&sslrootcert={root_cert}")

    rejected = (
        f"{base}?sslmode=require&sslrootcert={root_cert}",
        f"{base}?sslmode=disable&sslrootcert={root_cert}",
        f"{base}?SSLMode=verify-full&sslrootcert={root_cert}",
        (f"{base}?application_name=sslmode%3Dverify-full&sslrootcert={root_cert}"),
        (f"{base}?sslmode=require&sslmode=verify-full&sslrootcert={root_cert}"),
        (f"{base}?sslmode=verify-full&sslmode=verify-full&sslrootcert={root_cert}"),
        f"{base}?sslmode=verify-full",
        (f"{base}?sslmode=verify-full&sslrootcert={root_cert}&sslrootcert={root_cert}"),
        f"{base}?sslmode=verify-full&sslrootcert=relative.crt",
        f"{base}?sslmode=verify-full&sslrootcert={root_cert}.missing",
        f"{base}?sslmode=verify-full&sslrootcert={malformed_cert}",
    )
    for database_url in rejected:
        with pytest.raises(ImproperlyConfigured):
            validate_production_database_url(database_url)


def test_idempotency_replays_and_rejects_digest_reuse(platform_admin: object) -> None:
    principal_id = platform_admin.id
    result = acquire(
        principal_id=principal_id,
        school_id=None,
        key="billing-operation-001",
        request_body=b'{"amount_kobo":1000}',
        method="POST",
        canonical_route="/api/v1/example",
        ttl=timedelta(hours=1),
    )
    assert not result.is_replay
    complete(result.record, status_code=201, response_body={"id": "immutable-result"})

    replay = acquire(
        principal_id=principal_id,
        school_id=None,
        key="billing-operation-001",
        request_body=b'{"amount_kobo":1000}',
        method="POST",
        canonical_route="/api/v1/example",
    )
    assert replay.is_replay
    assert replay.replay_status == 201
    assert replay.replay_body == {"id": "immutable-result"}

    with pytest.raises(ConflictError) as raised:
        acquire(
            principal_id=principal_id,
            school_id=None,
            key="billing-operation-001",
            request_body=b'{"amount_kobo":9999}',
            method="POST",
            canonical_route="/api/v1/example",
        )
    assert raised.value.app_code == "idempotency_key_reused"


def test_audit_events_are_model_immutable(platform_admin: object) -> None:
    event = AuditEvent.objects.create(
        actor_user=platform_admin,
        action="test.created",
        target_type="test",
        target_id="one",
        event_metadata={},
        created_at=timezone.now(),
    )
    event.action = "test.changed"
    with pytest.raises(RuntimeError, match="append-only"):
        event.save()
    with pytest.raises(RuntimeError, match="cannot be deleted"):
        event.delete()
