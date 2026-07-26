from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from apps.jobs.providers.base import (
    ProviderConfigurationError,
    production_environment,
    reject_placeholders,
    require_fields,
    require_https,
    setting,
)


@dataclass(frozen=True)
class PaymentsConfig:
    callback_url: str
    clamav_host: str
    clamav_port: int
    clamav_timeout_seconds: float
    max_receipt_bytes: int


def payments_config() -> PaymentsConfig:
    raw_port = setting("FLEXSCHOOLS_CLAMAV_PORT", "3310")
    raw_timeout = setting("FLEXSCHOOLS_CLAMAV_TIMEOUT_SECONDS", "20")
    raw_max_bytes = setting(
        "FLEXSCHOOLS_RECEIPT_MAX_BYTES",
        str(10 * 1024 * 1024),
    )
    try:
        port = int(raw_port)
        timeout = float(raw_timeout)
        max_bytes = int(raw_max_bytes)
    except ValueError as exc:
        raise ProviderConfigurationError(
            "payments",
            "ClamAV and receipt size settings must be numeric.",
        ) from exc
    return PaymentsConfig(
        callback_url=setting("FLEXSCHOOLS_PAYSTACK_CALLBACK_URL"),
        clamav_host=setting("FLEXSCHOOLS_CLAMAV_HOST"),
        clamav_port=port,
        clamav_timeout_seconds=timeout,
        max_receipt_bytes=max_bytes,
    )


def validate_payments_configuration() -> PaymentsConfig:
    config = payments_config()
    validate_checkout_configuration(config)
    validate_clamav_configuration(config)
    return config


def validate_checkout_configuration(config: PaymentsConfig | None = None) -> PaymentsConfig:
    resolved = config or payments_config()
    require_fields(
        "payments",
        {
            "FLEXSCHOOLS_PAYSTACK_CALLBACK_URL": resolved.callback_url,
        },
    )
    require_https("payments", resolved.callback_url, "Paystack callback URL")
    reject_placeholders(
        "payments",
        {
            "FLEXSCHOOLS_PAYSTACK_CALLBACK_URL": resolved.callback_url,
        },
    )
    parsed = urlparse(resolved.callback_url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path != "/payments/callback"
    ):
        raise ProviderConfigurationError(
            "payments",
            "Paystack callback URL must be an HTTPS /payments/callback URL without query data.",
        )
    return resolved


def validate_clamav_configuration(config: PaymentsConfig | None = None) -> PaymentsConfig:
    resolved = config or payments_config()
    require_fields(
        "payments",
        {
            "FLEXSCHOOLS_CLAMAV_HOST": resolved.clamav_host,
        },
    )
    reject_placeholders(
        "payments",
        {
            "FLEXSCHOOLS_CLAMAV_HOST": resolved.clamav_host,
        },
    )
    if resolved.clamav_port < 1 or resolved.clamav_port > 65535:
        raise ProviderConfigurationError("payments", "ClamAV port is invalid.")
    if resolved.clamav_timeout_seconds <= 0 or resolved.clamav_timeout_seconds > 120:
        raise ProviderConfigurationError(
            "payments",
            "ClamAV timeout must be between 0 and 120 seconds.",
        )
    if resolved.max_receipt_bytes < 1024 or resolved.max_receipt_bytes > 10 * 1024 * 1024:
        raise ProviderConfigurationError(
            "payments",
            "receipt maximum size must be between 1 KiB and 10 MiB.",
        )
    if production_environment() and resolved.clamav_host.lower() in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise ProviderConfigurationError(
            "payments",
            "production ClamAV must use the private service hostname.",
        )
    return resolved
