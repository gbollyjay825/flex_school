from __future__ import annotations

import os
import ssl
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[2]


def env(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.getenv(name, default)
    if required and (value is None or not value.strip()):
        raise ImproperlyConfigured(f"{name} must be configured")
    return value or ""


def env_bool(name: str, default: bool = False) -> bool:
    raw = env(name, "true" if default else "false").lower().strip()
    if raw not in {"true", "false", "1", "0", "yes", "no"}:
        raise ImproperlyConfigured(f"{name} must be a boolean")
    return raw in {"true", "1", "yes"}


def env_list(name: str, default: str = "") -> list[str]:
    return [part.strip() for part in env(name, default).split(",") if part.strip()]


def database_config(url: str) -> dict[str, Any]:
    parsed = urlparse(url)
    if parsed.scheme in {"postgres", "postgresql"}:
        options = dict(parse_qsl(parsed.query, keep_blank_values=True))
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "",
            "PORT": parsed.port or 5432,
            "CONN_MAX_AGE": int(env("FLEXSCHOOLS_DB_CONN_MAX_AGE", "60")),
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": options,
            "ATOMIC_REQUESTS": True,
        }
    if parsed.scheme == "sqlite":
        if parsed.path in {"/:memory:", ":memory:"}:
            name = ":memory:"
        elif parsed.path.startswith("/"):
            name = f"/{unquote(parsed.path).lstrip('/')}"
        else:
            name = unquote(parsed.path) or ":memory:"
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": name,
            "ATOMIC_REQUESTS": True,
        }
    raise ImproperlyConfigured("FLEXSCHOOLS_DATABASE_URL must use postgresql://")


def validate_production_database_url(url: str) -> None:
    """Reject ambiguous or identity-unverified PostgreSQL TLS configuration."""
    try:
        parsed = urlparse(url)
        _parsed_port = parsed.port
        parameters = parse_qsl(
            parsed.query,
            keep_blank_values=True,
            strict_parsing=True,
        )
    except (TypeError, ValueError) as exc:
        raise ImproperlyConfigured(
            "FLEXSCHOOLS_DATABASE_URL must be a structurally valid PostgreSQL URL"
        ) from exc

    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not parsed.hostname
        or not parsed.username
        or not parsed.password
        or not parsed.path.lstrip("/")
        or parsed.fragment
    ):
        raise ImproperlyConfigured(
            "FLEXSCHOOLS_DATABASE_URL must be a complete PostgreSQL URL without a fragment"
        )

    sslmode_values = [value for name, value in parameters if name == "sslmode"]
    if sslmode_values != ["verify-full"]:
        raise ImproperlyConfigured(
            "FLEXSCHOOLS_DATABASE_URL must contain exactly one sslmode=verify-full parameter"
        )

    sslrootcert_values = [value for name, value in parameters if name == "sslrootcert"]
    if len(sslrootcert_values) != 1:
        raise ImproperlyConfigured(
            "FLEXSCHOOLS_DATABASE_URL must contain exactly one sslrootcert parameter"
        )

    root_cert = Path(sslrootcert_values[0])
    if not root_cert.is_absolute() or not root_cert.is_file() or not os.access(root_cert, os.R_OK):
        raise ImproperlyConfigured(
            "FLEXSCHOOLS_DATABASE_URL sslrootcert must be an existing, readable absolute CA file"
        )
    try:
        ssl.create_default_context(cafile=str(root_cert))
    except (OSError, ssl.SSLError) as exc:
        raise ImproperlyConfigured(
            "FLEXSCHOOLS_DATABASE_URL sslrootcert must contain valid trusted CA certificates"
        ) from exc


ENVIRONMENT = env("FLEXSCHOOLS_ENVIRONMENT", "local")
DEBUG = env_bool("FLEXSCHOOLS_DEBUG", ENVIRONMENT == "local")
SECRET_KEY = env(
    "FLEXSCHOOLS_SECRET_KEY",
    "local-only-secret-key-that-must-never-be-used-in-production",
)
ALLOWED_HOSTS = env_list("FLEXSCHOOLS_ALLOWED_HOSTS", "localhost,127.0.0.1")
APP_VERSION = env("FLEXSCHOOLS_VERSION", "development")
RELEASE_SHA = env("FLEXSCHOOLS_RELEASE_SHA", "development")
BUILD_TIME = env("FLEXSCHOOLS_BUILD_TIME", "unknown")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "rest_framework",
    "apps.core",
    "apps.identity",
    "apps.rbac",
    "apps.jobs",
    "apps.academics",
    "apps.billing",
    "apps.payments",
    "apps.communications",
    "apps.lending",
    "apps.reporting",
]

MIDDLEWARE = [
    "apps.core.middleware.RequestIDMiddleware",
    "apps.core.metrics.RequestMetricsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "flexschools.urls"
WSGI_APPLICATION = "flexschools.wsgi.application"
ASGI_APPLICATION = "flexschools.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

DATABASE_URL = env(
    "FLEXSCHOOLS_DATABASE_URL",
    f"sqlite:///{BASE_DIR / 'local.sqlite3'}",
)
RUNTIME_ROLE = env("FLEXSCHOOLS_RUNTIME_ROLE", "development")
DATABASES = {"default": database_config(DATABASE_URL)}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "identity.User"

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = BASE_DIR / "private" / "media"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

AUTH_PASSWORD_VALIDATORS: list[dict[str, str]] = []
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"

CORS_ALLOWED_ORIGINS = env_list(
    "FLEXSCHOOLS_CORS_ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:3001",
)
CORS_ALLOW_CREDENTIALS = False
CSRF_TRUSTED_ORIGINS = env_list("FLEXSCHOOLS_CSRF_TRUSTED_ORIGINS")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.identity.authentication.Auth0JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StableCursorPagination",
    "PAGE_SIZE": 50,
    "EXCEPTION_HANDLER": "apps.core.errors.exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("FLEXSCHOOLS_RATE_ANON", "60/min"),
        "user": env("FLEXSCHOOLS_RATE_USER", "600/min"),
        "auth": env("FLEXSCHOOLS_RATE_AUTH", "30/min"),
        "mutations": env("FLEXSCHOOLS_RATE_MUTATIONS", "120/min"),
        "exports": env("FLEXSCHOOLS_RATE_EXPORTS", "10/hour"),
        "webhooks": env("FLEXSCHOOLS_RATE_WEBHOOKS", "6000/min"),
    },
    "COERCE_DECIMAL_TO_STRING": False,
    "DATETIME_FORMAT": "%Y-%m-%dT%H:%M:%S.%fZ",
    # The API is reachable only through the single Nginx hop in production.
    # Nginx overwrites (rather than appends) X-Forwarded-For.
    "NUM_PROXIES": 1,
}

TRUSTED_PROXY_CIDRS = env_list(
    "FLEXSCHOOLS_TRUSTED_PROXY_CIDRS",
    "127.0.0.0/8,::1/128",
)

SPECTACULAR_SETTINGS = {
    "TITLE": "FlexSchools API",
    "DESCRIPTION": "Tenant-isolated API for FlexSchools.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "UserStatus": "apps.identity.models.UserStatus",
        "SchoolStatus": "apps.identity.models.SchoolStatus",
        "MembershipStatus": "apps.identity.models.MembershipStatus",
        "RoleCode": "apps.rbac.models.RoleCode",
        "RoleScope": "apps.rbac.models.RoleScope",
    },
    "POSTPROCESSING_HOOKS": [
        "apps.core.schema.enforce_contract_schema",
    ],
}

AUTH0_ISSUER = env("FLEXSCHOOLS_AUTH0_ISSUER")
AUTH0_AUDIENCE = env("FLEXSCHOOLS_AUTH0_AUDIENCE")
AUTH0_JWKS_URL = env(
    "FLEXSCHOOLS_AUTH0_JWKS_URL",
    f"{AUTH0_ISSUER.rstrip('/')}/.well-known/jwks.json" if AUTH0_ISSUER else "",
)
AUTH0_ALGORITHMS = ("RS256",)
AUTH0_LEEWAY_SECONDS = int(env("FLEXSCHOOLS_AUTH0_LEEWAY_SECONDS", "30"))
AUTH_TEST_BYPASS_ENABLED = env_bool("FLEXSCHOOLS_AUTH_TEST_BYPASS_ENABLED", False)
METRICS_TOKEN = env("FLEXSCHOOLS_METRICS_TOKEN", "local-metrics-token")
PROMETHEUS_MULTIPROC_DIR = env("PROMETHEUS_MULTIPROC_DIR")

REDIS_URL = env("FLEXSCHOOLS_REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_TASK_ROUTES = {
    "billing.project_overdue_invoices": {"queue": "operations"},
    "jobs.sweep_outbox": {"queue": "operations"},
    "jobs.recover_stale_outbox": {"queue": "operations"},
    "jobs.dispatch_outbox_event": {"queue": "default"},
    "payments.schedule_pending_verifications": {"queue": "operations"},
    "payments.expire_stale_checkouts": {"queue": "operations"},
    "payments.schedule_transaction_reconciliation": {"queue": "operations"},
    "payments.schedule_settlement_sync": {"queue": "operations"},
    "reporting.expire_exports": {"queue": "operations"},
}
CELERY_BEAT_SCHEDULE = {
    "billing-project-overdue-invoices": {
        "task": "billing.project_overdue_invoices",
        "schedule": 900.0,
        "options": {"queue": "operations"},
    },
    "jobs-sweep-outbox": {
        "task": "jobs.sweep_outbox",
        "schedule": 15.0,
        "options": {"queue": "operations"},
    },
    "jobs-recover-stale-outbox": {
        "task": "jobs.recover_stale_outbox",
        "schedule": 60.0,
        "options": {"queue": "operations"},
    },
    "payments-verify-pending-checkouts": {
        "task": "payments.schedule_pending_verifications",
        "schedule": 60.0,
        "options": {"queue": "operations"},
    },
    "payments-expire-stale-checkouts": {
        "task": "payments.expire_stale_checkouts",
        "schedule": 900.0,
        "options": {"queue": "operations"},
    },
    "payments-reconcile-transactions": {
        "task": "payments.schedule_transaction_reconciliation",
        "schedule": 300.0,
        "options": {"queue": "operations"},
    },
    "payments-sync-settlements": {
        "task": "payments.schedule_settlement_sync",
        "schedule": 3600.0,
        "options": {"queue": "operations"},
    },
    "reporting-expire-exports": {
        "task": "reporting.expire_exports",
        "schedule": 3600.0,
        "options": {"queue": "operations"},
    },
}

PROVIDER_MODE = env("FLEXSCHOOLS_PROVIDER_MODE", "disabled")
FLEXFEES_URL = env("FLEXSCHOOLS_FLEXFEES_URL", "https://flexfees.lsq.app/")
PAYSTACK_SECRET_KEY = env("FLEXSCHOOLS_PAYSTACK_SECRET_KEY")
PAYSTACK_BASE_URL = env(
    "FLEXSCHOOLS_PAYSTACK_BASE_URL",
    "https://api.paystack.co",
)
PAYSTACK_CALLBACK_URL = env("FLEXSCHOOLS_PAYSTACK_CALLBACK_URL")
RESEND_API_KEY = env("FLEXSCHOOLS_RESEND_API_KEY")
RESEND_WEBHOOK_SECRET = env("FLEXSCHOOLS_RESEND_WEBHOOK_SECRET")
RESEND_FROM_EMAIL = env("FLEXSCHOOLS_RESEND_FROM_EMAIL")
RESEND_BASE_URL = env("FLEXSCHOOLS_RESEND_BASE_URL", "https://api.resend.com")
META_ACCESS_TOKEN = env("FLEXSCHOOLS_META_ACCESS_TOKEN")
META_PHONE_NUMBER_ID = env("FLEXSCHOOLS_META_PHONE_NUMBER_ID")
META_APP_SECRET = env("FLEXSCHOOLS_META_APP_SECRET")
META_VERIFY_TOKEN = env("FLEXSCHOOLS_META_VERIFY_TOKEN")
META_GRAPH_VERSION = env("FLEXSCHOOLS_META_GRAPH_VERSION", "v23.0")
META_GRAPH_BASE_URL = env(
    "FLEXSCHOOLS_META_GRAPH_BASE_URL",
    "https://graph.facebook.com",
)
GOOGLE_VISION_API_KEY = env("FLEXSCHOOLS_GOOGLE_VISION_API_KEY")
GOOGLE_VISION_SERVICE_ACCOUNT_JSON = env("FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON")
GOOGLE_VISION_ENDPOINT_URL = env(
    "FLEXSCHOOLS_GOOGLE_VISION_ENDPOINT_URL",
    "https://vision.googleapis.com/v1/images:annotate",
)
STORAGE_BACKEND = env("FLEXSCHOOLS_STORAGE_BACKEND", "filesystem")
READINESS_CHECK_REDIS = env_bool("FLEXSCHOOLS_READINESS_CHECK_REDIS", False)
READINESS_CHECK_STORAGE = env_bool("FLEXSCHOOLS_READINESS_CHECK_STORAGE", False)

AWS_ACCESS_KEY_ID = env("FLEXSCHOOLS_STORAGE_ACCESS_KEY")
AWS_SECRET_ACCESS_KEY = env("FLEXSCHOOLS_STORAGE_SECRET_KEY")
AWS_STORAGE_BUCKET_NAME = env("FLEXSCHOOLS_STORAGE_BUCKET")
AWS_S3_ENDPOINT_URL = env("FLEXSCHOOLS_STORAGE_ENDPOINT_URL")
AWS_S3_REGION_NAME = env("FLEXSCHOOLS_STORAGE_REGION", "us-east-1")
STORAGE_SERVER_SIDE_ENCRYPTION = env(
    "FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION",
    "AES256",
)
AWS_DEFAULT_ACL = None
AWS_QUERYSTRING_AUTH = True
AWS_S3_FILE_OVERWRITE = False
AWS_S3_OBJECT_PARAMETERS = {
    "CacheControl": "private, no-store",
    "ServerSideEncryption": STORAGE_SERVER_SIDE_ENCRYPTION,
}

if STORAGE_BACKEND == "s3":
    STORAGES["default"] = {"BACKEND": "storages.backends.s3.S3Storage"}

LOG_LEVEL = env("FLEXSCHOOLS_LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "apps.core.logging.JsonFormatter"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
        }
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.security.DisallowedHost": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        }
    },
}
