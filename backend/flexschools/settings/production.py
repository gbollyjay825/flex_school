from __future__ import annotations

from ipaddress import ip_network
from pathlib import Path
from urllib.parse import SplitResult, urlsplit

from django.core.exceptions import ImproperlyConfigured

from flexschools.settings.base import *  # noqa: F403

DEBUG = False

validate_production_database_url(DATABASE_URL)  # noqa: F405

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
READINESS_CHECK_REDIS = True
READINESS_CHECK_STORAGE = True


def _placeholder(value: str) -> bool:
    lowered = value.lower()
    return (
        not value
        or "change_me" in lowered
        or "placeholder" in lowered
        or "example" in lowered
        or value == "development"
    )


def _secure_endpoint(value: str) -> SplitResult | None:
    try:
        endpoint = urlsplit(value)
    except ValueError:
        return None
    if (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.password is not None
        or endpoint.query
        or endpoint.fragment
    ):
        return None
    return endpoint


errors: list[str] = []
allowed_proxy_networks = tuple(
    ip_network(cidr)
    for cidr in (
        "10.0.0.0/8",
        "127.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)
if ENVIRONMENT != "production":  # noqa: F405
    errors.append("FLEXSCHOOLS_ENVIRONMENT must be production")
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":  # noqa: F405
    errors.append("production requires PostgreSQL")
if REST_FRAMEWORK.get("NUM_PROXIES") != 1:  # noqa: F405
    errors.append("Django REST Framework NUM_PROXIES must be exactly 1")
if not env("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS"):  # noqa: F405
    errors.append("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS must be explicitly configured")
for trusted_proxy_cidr in TRUSTED_PROXY_CIDRS:  # noqa: F405
    try:
        trusted_proxy_network = ip_network(trusted_proxy_cidr, strict=True)
    except ValueError:
        errors.append("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS must contain valid canonical CIDR networks")
        continue
    if not any(
        trusted_proxy_network.version == allowed_network.version
        and int(trusted_proxy_network.network_address) >= int(allowed_network.network_address)
        and int(trusted_proxy_network.broadcast_address) <= int(allowed_network.broadcast_address)
        for allowed_network in allowed_proxy_networks
    ):
        errors.append(
            "FLEXSCHOOLS_TRUSTED_PROXY_CIDRS may contain only private or loopback networks"
        )
expected_database_users = {
    "api": "flexschools_api",
    "worker": "flexschools_worker",
    "migration": "flexschools_owner",
}
if RUNTIME_ROLE not in expected_database_users:  # noqa: F405
    errors.append("FLEXSCHOOLS_RUNTIME_ROLE must be api, worker, or migration")
elif DATABASES["default"]["USER"] != expected_database_users[RUNTIME_ROLE]:  # noqa: F405
    errors.append("FLEXSCHOOLS_DATABASE_URL login does not match FLEXSCHOOLS_RUNTIME_ROLE")
if len(SECRET_KEY) < 50 or _placeholder(SECRET_KEY):  # noqa: F405
    errors.append("FLEXSCHOOLS_SECRET_KEY must be a strong, non-placeholder secret")
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:  # noqa: F405
    errors.append("FLEXSCHOOLS_ALLOWED_HOSTS must be an explicit allowlist")
if PROVIDER_MODE != "live":  # noqa: F405
    errors.append("FLEXSCHOOLS_PROVIDER_MODE must be live")
auth0_issuer = _secure_endpoint(AUTH0_ISSUER)  # noqa: F405
auth0_jwks = _secure_endpoint(AUTH0_JWKS_URL)  # noqa: F405
if auth0_issuer is None:
    errors.append("FLEXSCHOOLS_AUTH0_ISSUER must be a credential-free HTTPS URL")
if auth0_jwks is None:
    errors.append("FLEXSCHOOLS_AUTH0_JWKS_URL must be a credential-free HTTPS URL")
if auth0_issuer is not None and auth0_jwks is not None:
    expected_jwks_path = f"{auth0_issuer.path.rstrip('/')}/.well-known/jwks.json"
    if (
        auth0_jwks.netloc.lower() != auth0_issuer.netloc.lower()
        or auth0_jwks.path != expected_jwks_path
    ):
        errors.append(
            "FLEXSCHOOLS_AUTH0_JWKS_URL must use the Auth0 issuer origin "
            "and /.well-known/jwks.json path"
        )
if FLEXFEES_URL != "https://flexfees.lsq.app/":  # noqa: F405
    errors.append("FLEXSCHOOLS_FLEXFEES_URL must be exactly https://flexfees.lsq.app/")
if STORAGE_BACKEND != "s3":  # noqa: F405
    errors.append("FLEXSCHOOLS_STORAGE_BACKEND must be s3")
if STORAGE_SERVER_SIDE_ENCRYPTION not in {"AES256", "aws:kms"}:  # noqa: F405
    errors.append("FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION must be AES256 or aws:kms")
for name, value in {
    "FLEXSCHOOLS_AUTH0_ISSUER": AUTH0_ISSUER,  # noqa: F405
    "FLEXSCHOOLS_AUTH0_AUDIENCE": AUTH0_AUDIENCE,  # noqa: F405
    "FLEXSCHOOLS_REDIS_URL": REDIS_URL,  # noqa: F405
    "FLEXSCHOOLS_STORAGE_ACCESS_KEY": AWS_ACCESS_KEY_ID,  # noqa: F405
    "FLEXSCHOOLS_STORAGE_SECRET_KEY": AWS_SECRET_ACCESS_KEY,  # noqa: F405
    "FLEXSCHOOLS_STORAGE_BUCKET": AWS_STORAGE_BUCKET_NAME,  # noqa: F405
    "FLEXSCHOOLS_STORAGE_ENDPOINT_URL": AWS_S3_ENDPOINT_URL,  # noqa: F405
    "FLEXSCHOOLS_RELEASE_SHA": RELEASE_SHA,  # noqa: F405
    "FLEXSCHOOLS_METRICS_TOKEN": METRICS_TOKEN,  # noqa: F405
}.items():
    if _placeholder(value):
        errors.append(f"{name} must be configured")
if len(METRICS_TOKEN) < 32:  # noqa: F405
    errors.append("FLEXSCHOOLS_METRICS_TOKEN must contain at least 32 characters")
if not PROMETHEUS_MULTIPROC_DIR:  # noqa: F405
    errors.append("PROMETHEUS_MULTIPROC_DIR must be configured")
else:
    metrics_path = Path(PROMETHEUS_MULTIPROC_DIR)  # noqa: F405
    if not metrics_path.is_absolute() or metrics_path == Path(metrics_path.anchor):
        errors.append("PROMETHEUS_MULTIPROC_DIR must be a safe absolute path")
if AUTH_TEST_BYPASS_ENABLED:  # noqa: F405
    errors.append("authentication test bypass cannot be enabled in production")
if errors:
    raise ImproperlyConfigured("; ".join(errors))
