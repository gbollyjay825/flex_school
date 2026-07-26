from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEPLOY_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = DEPLOY_ROOT / "scripts"


def substitute_nginx_variables(log_format: str, values: dict[str, str]) -> str:
    def replacement(match: re.Match[str]) -> str:
        return values.get(match.group(0), "safe")

    return re.sub(r"\$[A-Za-z0-9_]+", replacement, log_format)


def load_script_module(filename: str, module_name: str) -> Any:
    specification = importlib.util.spec_from_file_location(
        module_name,
        SCRIPTS / filename,
    )
    if specification is None or specification.loader is None:
        raise RuntimeError(f"Cannot load {filename}")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def valid_uat_approval(release_sha: str, now: datetime) -> dict[str, Any]:
    return {
        "release_sha": release_sha,
        "approved_by": "Release owner",
        "approved_at": now.isoformat(),
        "staging_soak_started_at": (now - timedelta(hours=26)).isoformat(),
        "staging_soak_ended_at": (now - timedelta(hours=1)).isoformat(),
        "backup_reference": "managed-pitr-20260726T080000Z",
        "rollback_target": "static-20260718100126",
        "controlled_production_payment_authorized": True,
        "security_review": {
            "critical_findings": 0,
            "high_findings": 0,
            "review_reference": "security-review-20260726",
        },
        "providers_verified": [
            "auth0",
            "paystack",
            "resend",
            "meta",
            "google_vision",
            "postgresql",
            "redis",
            "object_storage",
            "monitoring",
        ],
        "monitoring": {
            "dashboard_url": "https://monitoring.example/flexschools-production",
            "alert_policy_references": {
                "api_readiness": "alert-policy-api-readiness",
                "http_5xx": "alert-policy-http-5xx",
                "api_latency": "alert-policy-api-latency",
                "queue_lag": "alert-policy-queue-lag",
                "dead_letters": "alert-policy-dead-letters",
                "webhook_lag": "alert-policy-webhook-lag",
                "reconciliation_drift": "alert-policy-reconciliation",
                "database_saturation": "alert-policy-database",
                "disk": "alert-policy-disk",
                "certificates": "alert-policy-certificates",
                "backups": "alert-policy-backups",
            },
            "alert_firing_test_reference": "monitoring-drill-20260725",
            "alert_firing_tested_at": (now - timedelta(days=1)).isoformat(),
        },
        "performance": {
            "api_load": {
                "concurrency": 100,
                "read_p95_ms": 500,
                "write_p95_ms": 1000,
                "error_rate_percent": 0.999,
                "evidence_reference": "s3://release-evidence/api-load.json",
            },
            "mobile_dashboard": {
                "sample_count": 20,
                "lcp_p75_ms": 2500,
                "evidence_reference": "s3://release-evidence/mobile-lcp.json",
            },
            "invoice_batch": {
                "invoice_count": 5000,
                "duration_seconds": 600,
                "duplicate_count": 0,
                "evidence_reference": "s3://release-evidence/invoice-batch.json",
            },
        },
        "scenarios": {
            "school_onboarding": True,
            "csv_import": True,
            "fee_publication": True,
            "invoice_issue": True,
            "payment_link": True,
            "paystack_sandbox_payment": True,
            "paystack_webhook_allocation": True,
            "pdf": True,
            "messaging": True,
            "ocr": True,
            "reconciliation": True,
            "settlement": True,
            "flexfees_handoff": True,
            "restore_drill": True,
        },
    }


class DeploymentScriptTests(unittest.TestCase):
    def test_operational_shell_scripts_have_valid_bash_syntax(self) -> None:
        scripts = [
            SCRIPTS / "capture-migration-plan.sh",
            SCRIPTS / "deploy-release.sh",
            SCRIPTS / "monitor-release.py",
            SCRIPTS / "preflight-vm.sh",
            SCRIPTS / "rollback-release.sh",
            SCRIPTS / "smoke-authenticated.py",
            SCRIPTS / "smoke-candidate-authenticated.py",
            SCRIPTS / "smoke-controlled-payment.py",
            SCRIPTS / "smoke-flexfees.sh",
            SCRIPTS / "smoke-public.sh",
            SCRIPTS / "validate-database-url.py",
            SCRIPTS / "validate-release-env.sh",
            SCRIPTS / "validate-trusted-proxies.py",
            SCRIPTS / "verify-github-release-gates.py",
        ]
        result = subprocess.run(
            ["bash", "-n", *scripts],
            check=False,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for script in scripts:
            self.assertTrue(script.stat().st_mode & 0o100, f"{script} is not executable")

    def test_vm_preflight_requires_python_312_or_newer(self) -> None:
        preflight = (SCRIPTS / "preflight-vm.sh").read_text(encoding="utf-8")
        self.assertIn("sys.version_info >= (3, 12)", preflight)
        self.assertIn("Python 3.12 or newer is required for deployment tooling", preflight)

    def test_release_attestation_occurs_only_after_immutable_image_scan(self) -> None:
        workflow = (DEPLOY_ROOT.parent / ".github" / "workflows" / "release-images.yml").read_text(
            encoding="utf-8"
        )
        scan = workflow.index("- name: Scan immutable image")
        attest = workflow.index("- name: Attest only the scanned immutable image")
        self.assertLess(scan, attest)

    def test_exact_sha_github_gate_requires_every_ci_and_security_check(self) -> None:
        module = load_script_module(
            "verify-github-release-gates.py",
            "verify_github_release_gates",
        )
        release_sha = "f" * 40
        required = sorted(module.REQUIRED_CHECKS)
        valid_payload = {
            "check_runs": [
                {
                    "name": name,
                    "head_sha": release_sha,
                    "status": "completed",
                    "conclusion": "success",
                    "started_at": "2026-07-26T08:00:00Z",
                    "completed_at": "2026-07-26T08:10:00Z",
                    "details_url": f"https://github.example/checks/{index}",
                }
                for index, name in enumerate(required)
            ]
        }
        evidence = module.verify_check_runs(valid_payload, release_sha)
        self.assertEqual([item["name"] for item in evidence], required)

        missing_payload = {"check_runs": valid_payload["check_runs"][:-1]}
        with self.assertRaisesRegex(SystemExit, "missing required successful"):
            module.verify_check_runs(missing_payload, release_sha)

        failed_payload = json.loads(json.dumps(valid_payload))
        failed_payload["check_runs"][0]["conclusion"] = "failure"
        with self.assertRaisesRegex(SystemExit, "not successful"):
            module.verify_check_runs(failed_payload, release_sha)

        stale_payload = json.loads(json.dumps(valid_payload))
        stale_payload["check_runs"][0]["head_sha"] = "e" * 40
        with self.assertRaisesRegex(SystemExit, "missing required successful"):
            module.verify_check_runs(stale_payload, release_sha)

    def test_deployment_verifies_exact_sha_gates_before_pulling_images(self) -> None:
        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        gate = deploy_script.index("verify-github-release-gates.py")
        pull = deploy_script.index("docker pull")
        self.assertLess(gate, pull)
        self.assertIn("github-release-gates.json", deploy_script)

    def test_nginx_renderer_replaces_only_valid_ports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = Path(temporary_directory) / "flexschools.conf"
            subprocess.run(
                [SCRIPTS / "render-nginx.sh", "3120", "3121", "3122", output],
                check=True,
                text=True,
                capture_output=True,
            )
            rendered = output.read_text(encoding="utf-8")
            self.assertIn("127.0.0.1:3120", rendered)
            self.assertIn("127.0.0.1:3121", rendered)
            self.assertIn("127.0.0.1:3122", rendered)
            self.assertNotIn("__PORTAL_PORT__", rendered)

    def test_nginx_renderer_rejects_duplicate_ports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            result = subprocess.run(
                [
                    SCRIPTS / "render-nginx.sh",
                    "3120",
                    "3120",
                    "3122",
                    Path(temporary_directory) / "flexschools.conf",
                ],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must be distinct", result.stderr)

    def test_nginx_routes_actual_webhook_paths_to_the_webhook_limit(self) -> None:
        template = (DEPLOY_ROOT / "nginx" / "flexschools-runtime.conf.template").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "location ~ ^/api/v1/webhooks/(paystack|resend|meta)/?$",
            template,
        )
        self.assertIn(
            "zone=flexschools_webhook_limit:10m rate=20r/s",
            template,
        )
        webhook_location = template.split(
            "location ~ ^/api/v1/webhooks/(paystack|resend|meta)/?$",
            maxsplit=1,
        )[1].split("location /", maxsplit=1)[0]
        self.assertIn("client_max_body_size 256k", webhook_location)
        self.assertIn(
            "limit_req zone=flexschools_webhook_limit burst=40 nodelay",
            webhook_location,
        )
        self.assertNotIn("/api/v1/providers/(paystack|resend|meta)/webhooks", template)

    def test_access_logs_never_emit_request_targets_or_query_secrets(self) -> None:
        template = (DEPLOY_ROOT / "nginx" / "flexschools-runtime.conf.template").read_text(
            encoding="utf-8"
        )
        log_format = template.split("log_format flexschools_json", maxsplit=1)[1].split(
            "limit_req_zone",
            maxsplit=1,
        )[0]
        self.assertNotIn("$request_uri", log_format)
        self.assertNotIn("$uri", log_format)
        self.assertNotIn("$args", log_format)
        self.assertNotRegex(log_format, r"\$request(?![A-Za-z0-9_])")

        canary = "FLEXSCHOOLS-LOG-CANARY-DO-NOT-DISCLOSE"
        sensitive_targets = (
            f"/pay/{canary}",
            f"/api/v1/public/payment-links/{canary}/paystack-checkouts",
            f"/api/v1/webhooks/meta?hub.verify_token={canary}",
        )
        for target in sensitive_targets:
            uri, _, args = target.partition("?")
            dangerous_values = {
                "$request": f"GET {target} HTTP/1.1",
                "$request_uri": target,
                "$uri": uri,
                "$args": args,
            }
            rendered_log_shape = substitute_nginx_variables(
                log_format,
                dangerous_values,
            )
            self.assertNotIn(canary, rendered_log_shape)

        for location_marker in (
            "location ~ ^/pay/[^/]+(?:/.*)?$",
            "location ~ ^/api/v1/public/payment-links/[^/]+(?:/.*)?$",
            "location ~ ^/api/v1/webhooks/meta/?$",
        ):
            location = template.split(location_marker, maxsplit=1)[1].split(
                "\n    }",
                maxsplit=1,
            )[0]
            self.assertIn("error_log /dev/null crit;", location)
            self.assertNotIn("access_log off", location)

        gunicorn_config = (
            DEPLOY_ROOT.parent / "backend" / "flexschools" / "gunicorn.py"
        ).read_text(encoding="utf-8")
        self.assertIn("accesslog = None", gunicorn_config)
        self.assertNotIn('accesslog = "-"', gunicorn_config)

    def test_edge_overwrites_forwarded_identity_and_api_is_loopback_only(self) -> None:
        template = (DEPLOY_ROOT / "nginx" / "flexschools-runtime.conf.template").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("$proxy_add_x_forwarded_for", template)
        forwarded_lines = [
            line.strip()
            for line in template.splitlines()
            if "proxy_set_header X-Forwarded-For" in line
        ]
        self.assertGreater(len(forwarded_lines), 0)
        self.assertTrue(
            all(
                line == "proxy_set_header X-Forwarded-For $remote_addr;" for line in forwarded_lines
            )
        )
        self.assertIn("server 127.0.0.1:__API_PORT__;", template)

        compose = (DEPLOY_ROOT / "compose.production.yml").read_text(encoding="utf-8")
        api_section = compose.split("  api:", maxsplit=1)[1].split(
            "  worker:",
            maxsplit=1,
        )[0]
        self.assertIn(
            "127.0.0.1:${FLEXSCHOOLS_API_PORT:?Set the API loopback port}:8000",
            api_section,
        )
        self.assertNotIn(
            "0.0.0.0:${FLEXSCHOOLS_API_PORT",
            api_section,
        )

    def test_database_url_validator_requires_identity_verified_tls(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root_cert = Path(temporary_directory) / "managed-postgres-root-ca.crt"
            default_cafile = ssl.get_default_verify_paths().cafile
            self.assertIsNotNone(default_cafile)
            shutil.copyfile(str(default_cafile), root_cert)
            malformed_cert = Path(temporary_directory) / "not-a-ca.crt"
            malformed_cert.write_text("not a CA certificate", encoding="utf-8")
            base = "postgresql://flexschools_api:strong-password@db.vendor.net/flexschools"
            valid = f"{base}?sslmode=verify-full&sslrootcert={root_cert}"
            result = subprocess.run(
                [
                    SCRIPTS / "validate-database-url.py",
                    "flexschools_api",
                    "API",
                ],
                input=valid,
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            rejected = {
                f"{base}?sslmode=require&sslrootcert={root_cert}": (
                    "exactly one sslmode=verify-full"
                ),
                f"{base}?sslmode=disable&sslrootcert={root_cert}": (
                    "exactly one sslmode=verify-full"
                ),
                f"{base}?SSLMode=verify-full&sslrootcert={root_cert}": (
                    "exactly one sslmode=verify-full"
                ),
                (
                    f"{base}?application_name=sslmode%3Dverify-full&sslrootcert={root_cert}"
                ): "exactly one sslmode=verify-full",
                (
                    f"{base}?sslmode=require&sslmode=verify-full&sslrootcert={root_cert}"
                ): "exactly one sslmode=verify-full",
                (
                    f"{base}?sslmode=verify-full&sslmode=verify-full&sslrootcert={root_cert}"
                ): "exactly one sslmode=verify-full",
                f"{base}?sslmode=verify-full": "exactly one sslrootcert",
                (
                    f"{base}?sslmode=verify-full&sslrootcert={root_cert}&sslrootcert={root_cert}"
                ): "exactly one sslrootcert",
                f"{base}?sslmode=verify-full&sslrootcert=relative.crt": (
                    "existing, readable absolute CA file"
                ),
                (
                    f"{base}?sslmode=verify-full&sslrootcert={root_cert}.missing"
                ): "existing, readable absolute CA file",
                f"{base}?sslmode=verify-full&sslrootcert={malformed_cert}": (
                    "valid trusted CA certificates"
                ),
            }
            for database_url, expected_error in rejected.items():
                with self.subTest(database_url=database_url):
                    invalid = subprocess.run(
                        [
                            SCRIPTS / "validate-database-url.py",
                            "flexschools_api",
                            "API",
                        ],
                        input=database_url,
                        check=False,
                        text=True,
                        capture_output=True,
                    )
                    self.assertNotEqual(invalid.returncode, 0)
                    self.assertIn(expected_error, invalid.stderr)
                    self.assertNotIn("strong-password", invalid.stderr)
                    self.assertNotIn(database_url, invalid.stderr)

    def test_trusted_proxy_validator_rejects_public_or_ambiguous_ranges(self) -> None:
        validator = SCRIPTS / "validate-trusted-proxies.py"
        accepted = subprocess.run(
            [validator],
            input="127.0.0.0/8,172.16.0.0/12,::1/128",
            check=False,
            text=True,
            capture_output=True,
        )
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

        for value in ("", "0.0.0.0/0", "8.8.8.0/24", "172.18.0.1/24"):
            with self.subTest(value=value):
                rejected = subprocess.run(
                    [validator],
                    input=value,
                    check=False,
                    text=True,
                    capture_output=True,
                )
                self.assertNotEqual(rejected.returncode, 0)

    def test_all_emitted_domain_queues_have_a_production_consumer(self) -> None:
        compose = (DEPLOY_ROOT / "compose.production.yml").read_text(encoding="utf-8")
        for queue in (
            "default",
            "operations",
            "webhooks",
            "communications",
            "imports",
            "billing",
            "exports",
            "payments",
            "receipts",
        ):
            self.assertIn(queue, compose)

    def test_overdue_projection_runs_on_the_deployed_operations_worker(self) -> None:
        settings_source = (
            DEPLOY_ROOT.parent / "backend" / "flexschools" / "settings" / "base.py"
        ).read_text(encoding="utf-8")
        self.assertIn(
            '"billing.project_overdue_invoices": {"queue": "operations"}',
            settings_source,
        )
        self.assertIn('"task": "billing.project_overdue_invoices"', settings_source)
        self.assertIn('"schedule": 900.0', settings_source)

        compose = (DEPLOY_ROOT / "compose.production.yml").read_text(encoding="utf-8")
        worker_section = compose.split("  worker:", maxsplit=1)[1].split(
            "  beat:",
            maxsplit=1,
        )[0]
        self.assertIn("operations", worker_section)
        beat_section = compose.split("  beat:", maxsplit=1)[1].split(
            "  portal:",
            maxsplit=1,
        )[0]
        self.assertIn("celery", beat_section)
        self.assertIn("beat", beat_section)

    def test_release_environment_accepts_complete_live_configuration(self) -> None:
        release_sha = "a" * 40
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            root_cert = directory / "managed-postgres-root-ca.crt"
            default_cafile = ssl.get_default_verify_paths().cafile
            self.assertIsNotNone(default_cafile)
            shutil.copyfile(str(default_cafile), root_cert)
            backend_env = directory / "backend.env"
            backend_env.write_text(
                "\n".join(
                    [
                        "FLEXSCHOOLS_ENVIRONMENT=production",
                        "DJANGO_SETTINGS_MODULE=flexschools.settings.production",
                        "FLEXSCHOOLS_DEBUG=false",
                        f"FLEXSCHOOLS_SECRET_KEY={'S3cure-' * 10}",
                        "FLEXSCHOOLS_ALLOWED_HOSTS=api.flexschools.ng",
                        (
                            "FLEXSCHOOLS_CSRF_TRUSTED_ORIGINS="
                            "https://flexschools.ng,https://admin.flexschools.ng"
                        ),
                        (
                            "FLEXSCHOOLS_CORS_ALLOWED_ORIGINS="
                            "https://flexschools.ng,https://admin.flexschools.ng"
                        ),
                        ("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS=127.0.0.0/8,172.16.0.0/12,::1/128"),
                        "FLEXSCHOOLS_REDIS_URL=rediss://cache.vendor.net:6380/0",
                        "FLEXSCHOOLS_AUTH0_ISSUER=https://tenant.auth0.com/",
                        "FLEXSCHOOLS_AUTH0_AUDIENCE=https://api.flexschools.ng",
                        "FLEXSCHOOLS_AUTH0_JWKS_URL=https://tenant.auth0.com/.well-known/jwks.json",
                        "FLEXSCHOOLS_AUTH_TEST_BYPASS_ENABLED=false",
                        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL=release-owner@flexschools.ng",
                        ("FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT='auth0|production-owner'"),
                        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME='Production Release Owner'",
                        f"FLEXSCHOOLS_METRICS_TOKEN={'m' * 48}",
                        "FLEXSCHOOLS_STORAGE_BACKEND=s3",
                        "FLEXSCHOOLS_STORAGE_ACCESS_KEY=ABCDEFGHIJKLMNOPQRST",
                        f"FLEXSCHOOLS_STORAGE_SECRET_KEY={'z' * 48}",
                        "FLEXSCHOOLS_STORAGE_BUCKET=flexschools-private-prod",
                        "FLEXSCHOOLS_STORAGE_ENDPOINT_URL=https://nyc3.digitaloceanspaces.com",
                        "FLEXSCHOOLS_STORAGE_REGION=nyc3",
                        "FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION=AES256",
                        f"FLEXSCHOOLS_PAYSTACK_SECRET_KEY={'sk_' + 'live_'}{'t' * 48}",
                        (
                            "FLEXSCHOOLS_PAYSTACK_CALLBACK_URL="
                            "https://flexschools.ng/payments/callback"
                        ),
                        "FLEXSCHOOLS_PORTAL_BASE_URL=https://flexschools.ng",
                        "FLEXSCHOOLS_CLAMAV_HOST=scanner.vendor.net",
                        "FLEXSCHOOLS_CLAMAV_PORT=3310",
                        "FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS=20",
                        "FLEXSCHOOLS_RECEIPT_MAX_BYTES=10485760",
                        f"FLEXSCHOOLS_RESEND_API_KEY=re_{'v' * 48}",
                        f"FLEXSCHOOLS_RESEND_WEBHOOK_SECRET={'w' * 48}",
                        "FLEXSCHOOLS_RESEND_FROM_EMAIL=billing@flexschools.ng",
                        f"FLEXSCHOOLS_META_ACCESS_TOKEN={'x' * 80}",
                        "FLEXSCHOOLS_META_PHONE_NUMBER_ID=123456789012345",
                        f"FLEXSCHOOLS_META_APP_SECRET={'y' * 48}",
                        f"FLEXSCHOOLS_META_VERIFY_TOKEN={'q' * 48}",
                        (
                            "FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON="
                            '\'{"type":"service_account","project_id":"flexschools-prod"}\''
                        ),
                        "FLEXSCHOOLS_SUPPORT_EMAIL=support@flexschools.ng",
                        "FLEXSCHOOLS_PROVIDER_MODE=live",
                        "FLEXSCHOOLS_FLEXFEES_URL=https://flexfees.lsq.app/",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            backend_env.chmod(0o600)

            api_env = directory / "api.env"
            api_env.write_text(
                (
                    "FLEXSCHOOLS_RUNTIME_ROLE=api\n"
                    "FLEXSCHOOLS_DATABASE_URL="
                    "'postgresql://flexschools_api:api-password@db.vendor.net/"
                    f"flexschools?sslmode=verify-full&sslrootcert={root_cert}'\n"
                ),
                encoding="utf-8",
            )
            api_env.chmod(0o600)

            worker_env = directory / "worker.env"
            worker_env.write_text(
                (
                    "FLEXSCHOOLS_RUNTIME_ROLE=worker\n"
                    "FLEXSCHOOLS_DATABASE_URL="
                    "'postgresql://flexschools_worker:worker-password@db.vendor.net/"
                    f"flexschools?sslmode=verify-full&sslrootcert={root_cert}'\n"
                ),
                encoding="utf-8",
            )
            worker_env.chmod(0o600)

            migration_env = directory / "migration.env"
            migration_env.write_text(
                (
                    "FLEXSCHOOLS_RUNTIME_ROLE=migration\n"
                    "FLEXSCHOOLS_DATABASE_URL="
                    "'postgresql://flexschools_owner:owner-password@db.vendor.net/"
                    f"flexschools?sslmode=verify-full&sslrootcert={root_cert}'\n"
                ),
                encoding="utf-8",
            )
            migration_env.chmod(0o600)

            portal_env = directory / "portal.env"
            portal_env.write_text(
                "\n".join(
                    [
                        "APP_BASE_URL=https://flexschools.ng",
                        "DJANGO_API_BASE_URL=https://api.flexschools.ng",
                        "AUTH0_DOMAIN=tenant.auth0.com",
                        "AUTH0_AUDIENCE=https://api.flexschools.ng",
                        "AUTH0_CLIENT_ID=client_portal_1234567890",
                        f"AUTH0_CLIENT_SECRET={'p' * 48}",
                        f"AUTH0_SECRET={'1a' * 32}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            portal_env.chmod(0o600)

            admin_env = directory / "admin.env"
            admin_env.write_text(
                "\n".join(
                    [
                        "FLEXSCHOOLS_DEPLOYMENT_ENV=production",
                        "APP_BASE_URL=https://admin.flexschools.ng",
                        "FLEXSCHOOLS_API_BASE_URL=https://api.flexschools.ng/api/v1",
                        "AUTH0_DOMAIN=tenant.auth0.com",
                        "AUTH0_AUDIENCE=https://api.flexschools.ng",
                        "AUTH0_CLIENT_ID=client_admin_1234567890",
                        f"AUTH0_CLIENT_SECRET={'r' * 48}",
                        f"AUTH0_SECRET={'2b' * 32}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            admin_env.chmod(0o600)

            release_env = directory / "release.env"
            release_env.write_text(
                "\n".join(
                    [
                        "FLEXSCHOOLS_STACK_NAME=flexschools-green",
                        f"FLEXSCHOOLS_RELEASE_SHA={release_sha}",
                        (
                            "FLEXSCHOOLS_API_IMAGE="
                            f"ghcr.io/gbollyjay825/flexschools-api@sha256:{'1' * 64}"
                        ),
                        (
                            "FLEXSCHOOLS_PORTAL_IMAGE="
                            f"ghcr.io/gbollyjay825/flexschools-portal@sha256:{'2' * 64}"
                        ),
                        (
                            "FLEXSCHOOLS_ADMIN_IMAGE="
                            f"ghcr.io/gbollyjay825/flexschools-admin@sha256:{'3' * 64}"
                        ),
                        f"FLEXSCHOOLS_BACKEND_ENV={backend_env}",
                        f"FLEXSCHOOLS_API_ENV={api_env}",
                        f"FLEXSCHOOLS_WORKER_ENV={worker_env}",
                        f"FLEXSCHOOLS_MIGRATION_ENV={migration_env}",
                        f"FLEXSCHOOLS_PORTAL_ENV={portal_env}",
                        f"FLEXSCHOOLS_ADMIN_ENV={admin_env}",
                        "FLEXSCHOOLS_PORTAL_PORT=3120",
                        "FLEXSCHOOLS_ADMIN_PORT=3121",
                        "FLEXSCHOOLS_API_PORT=3122",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            release_env.chmod(0o600)

            result = subprocess.run(
                [SCRIPTS / "validate-release-env.sh", release_env],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("validation passed", result.stdout)

            valid_backend_configuration = backend_env.read_text(encoding="utf-8")
            backend_env.write_text(
                valid_backend_configuration.replace(
                    "DJANGO_SETTINGS_MODULE=flexschools.settings.production",
                    "DJANGO_SETTINGS_MODULE=flexschools.settings.test",
                ),
                encoding="utf-8",
            )
            wrong_settings = subprocess.run(
                [SCRIPTS / "validate-release-env.sh", release_env],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(wrong_settings.returncode, 0)
            self.assertIn("DJANGO_SETTINGS_MODULE", wrong_settings.stderr)
            backend_env.write_text(valid_backend_configuration, encoding="utf-8")

            valid_admin_configuration = admin_env.read_text(encoding="utf-8")
            admin_env.write_text(
                valid_admin_configuration + "FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS=1\n",
                encoding="utf-8",
            )
            unsafe_admin_bypass = subprocess.run(
                [SCRIPTS / "validate-release-env.sh", release_env],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(unsafe_admin_bypass.returncode, 0)
            self.assertIn(
                "FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS",
                unsafe_admin_bypass.stderr,
            )
            admin_env.write_text(valid_admin_configuration, encoding="utf-8")

            backend_env.write_text(
                valid_backend_configuration.replace(
                    ("FLEXSCHOOLS_AUTH0_JWKS_URL=https://tenant.auth0.com/.well-known/jwks.json"),
                    "FLEXSCHOOLS_AUTH0_JWKS_URL=file:///etc/passwd",
                ),
                encoding="utf-8",
            )
            unsafe_jwks = subprocess.run(
                [SCRIPTS / "validate-release-env.sh", release_env],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(unsafe_jwks.returncode, 0)
            self.assertIn("Auth0 JWKS URL", unsafe_jwks.stderr)
            backend_env.write_text(valid_backend_configuration, encoding="utf-8")

            digest_pinned_release = release_env.read_text(encoding="utf-8")
            release_env.write_text(
                digest_pinned_release.replace(
                    f"flexschools-api@sha256:{'1' * 64}",
                    f"flexschools-api:sha-{release_sha[:12]}",
                ),
                encoding="utf-8",
            )
            mutable_tag = subprocess.run(
                [SCRIPTS / "validate-release-env.sh", release_env],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(mutable_tag.returncode, 0)
            self.assertIn("exact lowercase GHCR digest", mutable_tag.stderr)
            release_env.write_text(digest_pinned_release, encoding="utf-8")

            worker_env.write_text(
                (
                    "FLEXSCHOOLS_RUNTIME_ROLE=worker\n"
                    "FLEXSCHOOLS_DATABASE_URL="
                    "'postgresql://flexschools_api:wrong-role@db.vendor.net/"
                    f"flexschools?sslmode=verify-full&sslrootcert={root_cert}'\n"
                ),
                encoding="utf-8",
            )
            wrong_role = subprocess.run(
                [SCRIPTS / "validate-release-env.sh", release_env],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(wrong_role.returncode, 0)
            self.assertIn("flexschools_worker login", wrong_role.stderr)

    def test_compose_never_mounts_schema_owner_credentials_into_runtime(self) -> None:
        compose = (DEPLOY_ROOT / "compose.production.yml").read_text(encoding="utf-8")
        api_section, worker_section = compose.split("  worker:", maxsplit=1)
        worker_section, beat_section = worker_section.split("  beat:", maxsplit=1)
        beat_section, portal_section = beat_section.split("  portal:", maxsplit=1)
        _, migrate_section = portal_section.split("  migrate:", maxsplit=1)
        migrate_section, deploy_check_section = migrate_section.split(
            "  deploy-check:",
            maxsplit=1,
        )

        self.assertIn("${FLEXSCHOOLS_API_ENV:", api_section)
        self.assertNotIn("FLEXSCHOOLS_MIGRATION_ENV", api_section)
        self.assertIn("${FLEXSCHOOLS_WORKER_ENV:", worker_section)
        self.assertNotIn("FLEXSCHOOLS_MIGRATION_ENV", worker_section)
        self.assertIn("${FLEXSCHOOLS_WORKER_ENV:", beat_section)
        self.assertNotIn("FLEXSCHOOLS_MIGRATION_ENV", beat_section)
        self.assertIn("apps.jobs.beat:HeartbeatPersistentScheduler", beat_section)
        self.assertIn("apps.jobs.beat", beat_section)
        self.assertIn("--max-age-seconds", beat_section)
        self.assertIn("${FLEXSCHOOLS_MIGRATION_ENV:", migrate_section)
        self.assertIn("${FLEXSCHOOLS_API_ENV:", deploy_check_section)
        self.assertNotIn("FLEXSCHOOLS_MIGRATION_ENV", deploy_check_section)
        self.assertIn("--settings=flexschools.settings.production", deploy_check_section)
        self.assertIn("--fail-level=WARNING", deploy_check_section)

    def test_backend_runtime_and_release_validation_pin_production_settings(self) -> None:
        compose = (DEPLOY_ROOT / "compose.production.yml").read_text(encoding="utf-8")
        validator = (SCRIPTS / "validate-release-env.sh").read_text(encoding="utf-8")

        self.assertIn(
            "DJANGO_SETTINGS_MODULE: flexschools.settings.production",
            compose,
        )
        self.assertGreaterEqual(compose.count("NODE_ENV: production"), 2)
        self.assertIn("DJANGO_SETTINGS_MODULE", validator)
        self.assertIn(
            'DJANGO_SETTINGS_MODULE}" != "flexschools.settings.production"',
            validator,
        )
        self.assertIn(
            "FLEXSCHOOLS_ADMIN_E2E_AUTH_BYPASS must not be defined in production",
            validator,
        )

    def test_deployment_applies_distinct_runtime_grants_as_schema_owner(self) -> None:
        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        migration = deploy_script.index("\n  migrate\n")
        runtime_grants = deploy_script.index("configure_database_roles")
        bootstrap = deploy_script.index("bootstrap_rbac")
        configuration_block = deploy_script[
            deploy_script.rfind("docker compose", 0, runtime_grants) : bootstrap
        ]

        self.assertLess(migration, runtime_grants)
        self.assertLess(runtime_grants, bootstrap)
        self.assertIn("\n  migrate \\", configuration_block)
        self.assertNotIn("\n  deploy-check \\", configuration_block)
        self.assertIn("--api-role \\\n  flexschools_api", configuration_block)
        self.assertIn("--worker-role \\\n  flexschools_worker", configuration_block)

    def test_deployment_probes_live_providers_before_starting_candidate_stack(
        self,
    ) -> None:
        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        provider_probe = deploy_script.index("check_providers")
        provision = deploy_script.index("provision_release_smoke")
        candidate_start = deploy_script.index("up \\\n  --detach")

        self.assertLess(provider_probe, candidate_start)
        self.assertLess(provider_probe, provision)
        self.assertLess(provision, candidate_start)
        self.assertIn("check_providers \\\n  --probe", deploy_script)
        self.assertIn("bootstrap_rbac \\\n  --with-admin", deploy_script)
        self.assertIn("--user 0:0", deploy_script)
        provisioning_block = deploy_script[
            deploy_script.rfind("docker compose", 0, provision) : provision
        ]
        self.assertIn("\n  migrate \\", provisioning_block)
        self.assertNotIn("\n  deploy-check \\", provisioning_block)
        self.assertIn(
            '--payment-token-output "${container_release_directory}/synthetic-payment-token"',
            deploy_script,
        )
        self.assertNotIn("<synthetic-payment-token-file>", deploy_script)

    def test_monitoring_rules_cover_every_operational_release_signal(self) -> None:
        rules = (DEPLOY_ROOT / "monitoring" / "flexschools-alerts.yml").read_text(encoding="utf-8")
        required_metrics = (
            "flexschools_readiness_dependency",
            "flexschools_http_requests_total",
            "flexschools_http_request_duration_seconds_bucket",
            "flexschools_outbox_oldest_ready_seconds",
            "flexschools_jobs_dead_letters",
            "flexschools_provider_webhook_lag_seconds",
            "flexschools_payments_reconciliation_lag_seconds",
            "pg_stat_activity_count",
            "node_filesystem_avail_bytes",
            "probe_ssl_earliest_cert_expiry",
            "flexschools_backup_last_success_timestamp_seconds",
        )
        for metric in required_metrics:
            self.assertIn(metric, rules)

    def test_flexfees_smoke_compares_the_complete_public_invoice_response(self) -> None:
        smoke_script = (SCRIPTS / "smoke-flexfees.sh").read_text(encoding="utf-8")
        self.assertIn("if before != after:", smoke_script)
        self.assertIn('{"url": "https://flexfees.lsq.app/"}', smoke_script)
        self.assertNotIn('financial_fields = ("status"', smoke_script)
        self.assertIn("curl --config -", smoke_script)
        self.assertIn("root-owned with mode 0400 or 0600", smoke_script)
        self.assertNotIn("<synthetic-public-payment-token>", smoke_script)

        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        self.assertNotIn('payment_token="$(tr', deploy_script)
        self.assertIn(
            '"${script_dir}/smoke-flexfees.sh" \\\n'
            '  "https://api.flexschools.ng" \\\n'
            '  "${payment_token_file}"',
            deploy_script,
        )

    def test_flexfees_token_never_appears_in_curl_process_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            token = "A" * 48
            token_file = root / "payment-token"
            token_file.write_text(token + "\n", encoding="utf-8")
            token_file.chmod(0o600)
            argv_log = root / "curl-argv.jsonl"

            (fake_bin / "id").write_text(
                "#!/usr/bin/env bash\n"
                'if [[ "${1:-}" == "-u" ]]; then echo 0; else /usr/bin/id "$@"; fi\n',
                encoding="utf-8",
            )
            (fake_bin / "stat").write_text(
                "#!/usr/bin/env bash\n"
                'if [[ "$2" == "%a" || "$1" == "-c" && "$2" == "%a" ]]; then '
                "echo 600; else echo 0; fi\n",
                encoding="utf-8",
            )
            (fake_bin / "curl").write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, re, sys\n"
                "from pathlib import Path\n"
                "config = sys.stdin.read()\n"
                "with Path(os.environ['FLEX_TEST_ARGV_LOG']).open('a') as log:\n"
                "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                'url = re.search(r\'^url = "([^"]+)"$\', config, re.M).group(1)\n'
                'output = Path(re.search(r\'^output = "([^"]+)"$\', config, re.M).group(1))\n'
                "if url.endswith('/flexfees-handoffs'):\n"
                "    output.write_text(json.dumps({'url': 'https://flexfees.lsq.app/'}))\n"
                "    sys.stdout.write('201')\n"
                "else:\n"
                "    output.write_text(json.dumps({'invoice': {'id': 'invoice', "
                "'currency': 'NGN', 'amount_due_kobo': 10000, 'state': 'issued'}}))\n"
                "    sys.stdout.write('200')\n",
                encoding="utf-8",
            )
            for executable in fake_bin.iterdir():
                executable.chmod(0o755)

            environment = os.environ.copy()
            environment["PATH"] = f"{fake_bin}:{environment['PATH']}"
            environment["FLEX_TEST_ARGV_LOG"] = str(argv_log)
            result = subprocess.run(
                [
                    SCRIPTS / "smoke-flexfees.sh",
                    "https://api.flexschools.ng",
                    token_file,
                ],
                check=False,
                text=True,
                capture_output=True,
                env=environment,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            invocations = [
                json.loads(line) for line in argv_log.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(invocations, [["--config", "-"]] * 3)
            self.assertNotIn(token, argv_log.read_text(encoding="utf-8"))

    def test_candidate_auth_smoke_precedes_nginx_cutover_and_is_read_only(self) -> None:
        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        candidate_start = deploy_script.index("up \\\n  --detach")
        candidate_smoke = deploy_script.index(
            "smoke-candidate-authenticated.py",
            candidate_start,
        )
        cutover = deploy_script.index('ln -s "${candidate_site}"', candidate_smoke)
        full_smoke = deploy_script.index("smoke-authenticated.py", cutover)
        self.assertLess(candidate_start, candidate_smoke)
        self.assertLess(candidate_smoke, cutover)
        self.assertLess(cutover, full_smoke)
        self.assertIn("candidate-authenticated-smoke.json", deploy_script)

        script = (SCRIPTS / "smoke-candidate-authenticated.py").read_text(encoding="utf-8")
        self.assertNotIn('http_request("POST"', script)
        self.assertNotIn('http_request("PATCH"', script)
        for required_probe in (
            '"Host": host',
            '"X-Forwarded-Proto": "https"',
            '"/version"',
            '"/health/ready"',
            '"/auth/me"',
            '"/admin/dashboard"',
            "cross_tenant_school_denied",
            "unrelated_invoice_denied",
            '"portal": "authenticated"',
            '"admin": "authenticated"',
        ):
            self.assertIn(required_probe, script)

    def test_cutover_requires_webhook_confirmed_low_value_payment(self) -> None:
        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        controlled_payment = deploy_script.index("smoke-controlled-payment.py")
        disarm_rollback = deploy_script.index('cutover_started="false"', controlled_payment)
        self.assertLess(controlled_payment, disarm_rollback)
        self.assertIn("controlled-production-payment.json", deploy_script)

        payment_script = (SCRIPTS / "smoke-controlled-payment.py").read_text(encoding="utf-8")
        self.assertIn("MAX_PAYMENT_KOBO = 10_000", payment_script)
        self.assertIn('payment_status == "succeeded"', payment_script)
        self.assertIn("authorization_url", payment_script)

    def test_authenticated_smoke_covers_release_critical_private_journeys(self) -> None:
        script = (SCRIPTS / "smoke-authenticated.py").read_text(encoding="utf-8")
        for required_probe in (
            '"/auth/me"',
            "cross_tenant_school_denied",
            "school_mutation_denied",
            "unrelated_invoice_denied",
            "billing-documents",
            "receipts/{receipt_id}/file",
            "Downloaded synthetic receipt does not match the uploaded file.",
            "scan_history",
            "ocr_suggestions",
            "delivery-attempts",
            '"/admin/providers/readiness"',
            '"/admin/jobs/metrics"',
            "path.stat().st_uid != 0",
            '"paystack_subaccount_purpose"',
            '"release_verification"',
            '"google_vision"',
            '"clamav"',
            '"configuration_ready"',
            '"probe_performed"',
            '"reachable"',
        ):
            self.assertIn(required_probe, script)
        self.assertNotIn("Live provider readiness", script)
        smoke_schema = (DEPLOY_ROOT / "authenticated-smoke.example.json").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            '"paystack_subaccount_purpose": "release_verification"',
            smoke_schema,
        )

        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        authenticated_smoke = deploy_script.index("smoke-authenticated.py")
        controlled_payment = deploy_script.index(
            "smoke-controlled-payment.py",
            authenticated_smoke,
        )
        self.assertLess(authenticated_smoke, controlled_payment)
        self.assertIn("authenticated-smoke.json", deploy_script)

    def test_rollback_stays_armed_through_full_production_monitoring_window(
        self,
    ) -> None:
        deploy_script = (SCRIPTS / "deploy-release.sh").read_text(encoding="utf-8")
        controlled_payment = deploy_script.index("smoke-controlled-payment.py")
        monitor = deploy_script.index("monitor-release.py", controlled_payment)
        disarm_rollback = deploy_script.index('cutover_started="false"', monitor)
        self.assertLess(controlled_payment, monitor)
        self.assertLess(monitor, disarm_rollback)
        self.assertIn("monitoring-window.json", deploy_script)

        monitor_script = (SCRIPTS / "monitor-release.py").read_text(encoding="utf-8")
        self.assertIn("MONITOR_SECONDS = 60 * 60", monitor_script)
        self.assertIn("flexschools_jobs_dead_letters", monitor_script)
        self.assertIn("flexschools_provider_webhook_lag_seconds", monitor_script)
        self.assertIn("flexschools_payments_reconciliation_lag_seconds", monitor_script)

    def test_release_monitor_fails_closed_on_operational_thresholds(self) -> None:
        module = load_script_module("monitor-release.py", "monitor_release")
        healthy = "\n".join(
            [
                'flexschools_readiness_dependency{dependency="database"} 1',
                'flexschools_readiness_dependency{dependency="redis"} 1',
                'flexschools_readiness_dependency{dependency="storage"} 1',
                "flexschools_jobs_dead_letters 0",
                "flexschools_outbox_oldest_ready_seconds 10",
                'flexschools_provider_webhook_lag_seconds{provider="paystack"} 0',
                'flexschools_provider_webhook_lag_seconds{provider="resend"} 5',
                'flexschools_provider_webhook_lag_seconds{provider="meta"} 0',
                "flexschools_payments_reconciliation_lag_seconds 20",
                "flexschools_task_oldest_running_seconds 0",
            ]
        )
        metrics = module.validate_metrics(healthy)
        self.assertEqual(metrics["dead_letters"], 0)
        self.assertEqual(metrics["webhook_lag_seconds"], 5)

        unhealthy = healthy.replace(
            "flexschools_jobs_dead_letters 0",
            "flexschools_jobs_dead_letters 1",
        )
        with self.assertRaisesRegex(RuntimeError, "dead letter"):
            module.validate_metrics(unhealthy)

        previous = {
            "total_requests": 100,
            "server_errors": 0,
            "buckets": {
                "read": {"0.5": 90, "1.0": 100, "+Inf": 100},
                "write": {"1.0": 10, "+Inf": 10},
            },
        }
        current = {
            "total_requests": 200,
            "server_errors": 0,
            "buckets": {
                "read": {"0.5": 190, "1.0": 200, "+Inf": 200},
                "write": {"1.0": 20, "+Inf": 20},
            },
        }
        http_window = module.validate_http_window(previous, current)
        self.assertEqual(http_window["error_rate_percent"], 0)
        self.assertEqual(http_window["read_p95_seconds"], 0.5)

        current["server_errors"] = 1
        with self.assertRaisesRegex(RuntimeError, "5xx rate"):
            module.validate_http_window(previous, current)

    def test_uat_approval_enforces_complete_24_hour_soak(self) -> None:
        now = datetime.now(UTC)
        release_sha = "b" * 40
        approval = valid_uat_approval(release_sha, now)

        with tempfile.TemporaryDirectory() as temporary_directory:
            approval_path = Path(temporary_directory) / "approval.json"
            approval_path.write_text(json.dumps(approval), encoding="utf-8")
            approval_path.chmod(0o600)
            result = subprocess.run(
                [SCRIPTS / "verify-uat-approval.py", approval_path, release_sha],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            approval["scenarios"]["restore_drill"] = False
            approval_path.write_text(json.dumps(approval), encoding="utf-8")
            failed = subprocess.run(
                [SCRIPTS / "verify-uat-approval.py", approval_path, release_sha],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("restore_drill", failed.stderr)

    def test_uat_approval_rejects_every_performance_gate_violation(self) -> None:
        now = datetime.now(UTC)
        release_sha = "e" * 40
        invalid_cases = [
            (("performance", "api_load", "concurrency"), 99, "concurrency"),
            (("performance", "api_load", "concurrency"), True, "concurrency"),
            (("performance", "api_load", "read_p95_ms"), 500.001, "read_p95_ms"),
            (("performance", "api_load", "read_p95_ms"), "500", "read_p95_ms"),
            (("performance", "api_load", "write_p95_ms"), 1000.001, "write_p95_ms"),
            (
                ("performance", "api_load", "error_rate_percent"),
                1,
                "error_rate_percent",
            ),
            (
                ("performance", "api_load", "evidence_reference"),
                "",
                "evidence_reference",
            ),
            (
                ("performance", "mobile_dashboard", "sample_count"),
                19,
                "sample_count",
            ),
            (
                ("performance", "mobile_dashboard", "lcp_p75_ms"),
                2500.001,
                "lcp_p75_ms",
            ),
            (
                ("performance", "mobile_dashboard", "evidence_reference"),
                "",
                "evidence_reference",
            ),
            (
                ("performance", "invoice_batch", "invoice_count"),
                4999,
                "invoice_count",
            ),
            (
                ("performance", "invoice_batch", "duration_seconds"),
                600.001,
                "duration_seconds",
            ),
            (
                ("performance", "invoice_batch", "duplicate_count"),
                1,
                "duplicate_count",
            ),
            (
                ("performance", "invoice_batch", "evidence_reference"),
                "",
                "evidence_reference",
            ),
        ]

        with tempfile.TemporaryDirectory() as temporary_directory:
            approval_path = Path(temporary_directory) / "approval.json"
            for field_path, invalid_value, expected_error in invalid_cases:
                with self.subTest(field=".".join(field_path)):
                    approval = valid_uat_approval(release_sha, now)
                    target: dict[str, Any] = approval
                    for field in field_path[:-1]:
                        target = target[field]
                    target[field_path[-1]] = invalid_value
                    approval_path.write_text(json.dumps(approval), encoding="utf-8")
                    approval_path.chmod(0o600)
                    result = subprocess.run(
                        [
                            SCRIPTS / "verify-uat-approval.py",
                            approval_path,
                            release_sha,
                        ],
                        check=False,
                        text=True,
                        capture_output=True,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(expected_error, result.stderr)

    def test_uat_approval_requires_tested_monitoring_alert_policies(self) -> None:
        now = datetime.now(UTC)
        release_sha = "9" * 40
        with tempfile.TemporaryDirectory() as temporary_directory:
            approval_path = Path(temporary_directory) / "approval.json"
            approval = valid_uat_approval(release_sha, now)
            approval["monitoring"]["alert_policy_references"]["dead_letters"] = ""
            approval_path.write_text(json.dumps(approval), encoding="utf-8")
            approval_path.chmod(0o600)
            missing_policy = subprocess.run(
                [SCRIPTS / "verify-uat-approval.py", approval_path, release_sha],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(missing_policy.returncode, 0)
            self.assertIn("dead_letters", missing_policy.stderr)

            approval = valid_uat_approval(release_sha, now)
            approval["monitoring"]["alert_firing_tested_at"] = (
                now - timedelta(days=31)
            ).isoformat()
            approval_path.write_text(json.dumps(approval), encoding="utf-8")
            stale_drill = subprocess.run(
                [SCRIPTS / "verify-uat-approval.py", approval_path, release_sha],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(stale_drill.returncode, 0)
            self.assertIn("less than 30 days", stale_drill.stderr)

    def test_backup_evidence_is_release_bound_recent_and_pitr_capable(self) -> None:
        release_sha = "d" * 40
        evidence = {
            "release_sha": release_sha,
            "backup_reference": "managed-pitr-20260726T080000Z",
            "provider": "managed-postgresql",
            "database_cluster": "flexschools-production",
            "created_at": datetime.now(UTC).isoformat(),
            "created_by": "release-owner@example.com",
            "pitr_enabled": True,
            "rpo_minutes": 15,
            "restore_drill_reference": "restore-drill-20260720",
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            evidence_path = Path(temporary_directory) / "backup-evidence.json"
            evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
            evidence_path.chmod(0o600)

            result = subprocess.run(
                [SCRIPTS / "verify-backup-evidence.py", evidence_path, release_sha],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            evidence["created_at"] = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
            evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
            stale = subprocess.run(
                [SCRIPTS / "verify-backup-evidence.py", evidence_path, release_sha],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("older than two hours", stale.stderr)

    @unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen is required")
    def test_uat_signature_binds_approval_content_and_signer(self) -> None:
        now = datetime.now(UTC)
        release_sha = "c" * 40
        approval = valid_uat_approval(release_sha, now)

        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            key = directory / "uat_signer"
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key],
                check=True,
                text=True,
                capture_output=True,
            )
            approval_path = directory / "approval.json"
            approval_path.write_text(json.dumps(approval, sort_keys=True), encoding="utf-8")
            approval_path.chmod(0o600)
            subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "sign",
                    "-q",
                    "-f",
                    key,
                    "-n",
                    "flexschools-uat",
                    approval_path,
                ],
                check=True,
                text=True,
                capture_output=True,
            )
            signature = Path(f"{approval_path}.sig")
            allowed_signers = directory / "allowed_signers"
            public_key = Path(f"{key}.pub").read_text(encoding="utf-8").strip()
            allowed_signers.write_text(
                f"release-owner@example.com {public_key}\n",
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    SCRIPTS / "verify-uat-signature.sh",
                    approval_path,
                    signature,
                    "release-owner@example.com",
                    allowed_signers,
                    release_sha,
                ],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            approval["backup_reference"] = "tampered"
            approval_path.write_text(json.dumps(approval, sort_keys=True), encoding="utf-8")
            tampered = subprocess.run(
                [
                    SCRIPTS / "verify-uat-signature.sh",
                    approval_path,
                    signature,
                    "release-owner@example.com",
                    allowed_signers,
                    release_sha,
                ],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(tampered.returncode, 0)
            self.assertIn("signature verification failed", tampered.stderr.lower())


if __name__ == "__main__":
    unittest.main()
