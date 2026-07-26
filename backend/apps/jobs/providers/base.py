from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from django.conf import settings

from apps.jobs.errors import JobError


class ProviderConfigurationError(JobError):
    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(
            code=f"{provider}_configuration_error",
            message=f"{provider} is not ready: {reason}",
            retryable=False,
        )
        self.provider = provider


class ProviderRequestError(JobError):
    def __init__(
        self,
        provider: str,
        *,
        code: str = "request_failed",
        message: str = "The provider request failed.",
        status_code: int | None = None,
        retryable: bool | None = None,
    ) -> None:
        should_retry = (
            status_code is None or status_code in {408, 409, 425, 429} or status_code >= 500
            if retryable is None
            else retryable
        )
        super().__init__(
            code=f"{provider}_{code}"[:80],
            message=message,
            retryable=should_retry,
        )
        self.provider = provider
        self.status_code = status_code


class ProviderSignatureError(JobError):
    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(
            code=f"{provider}_invalid_signature",
            message=f"The {provider} webhook signature is invalid: {reason}",
            retryable=False,
        )
        self.provider = provider


@dataclass(frozen=True)
class ProviderReadiness:
    provider: str
    configured: bool
    ready: bool
    mode: str
    reason: str

    def as_dict(self) -> dict[str, str | bool]:
        return {
            "provider": self.provider,
            "configured": self.configured,
            "ready": self.ready,
            "mode": self.mode,
            "reason": self.reason,
        }


def setting(name: str, default: str = "") -> str:
    value = getattr(settings, name, None)
    if value is None or str(value).strip() == "":
        value = os.getenv(name, default)
    return str(value or "").strip()


def provider_mode() -> str:
    return setting("PROVIDER_MODE", "disabled").lower()


def production_environment() -> bool:
    return setting("ENVIRONMENT", "local").lower() == "production"


def require_live_provider_mode(provider: str) -> None:
    mode = provider_mode()
    if mode != "live":
        raise ProviderConfigurationError(
            provider,
            "FLEXSCHOOLS_PROVIDER_MODE must be 'live'.",
        )


def require_fields(provider: str, values: dict[str, str]) -> None:
    missing = sorted(name for name, value in values.items() if not value)
    if missing:
        raise ProviderConfigurationError(
            provider,
            f"missing configuration: {', '.join(missing)}.",
        )


def reject_placeholders(provider: str, values: dict[str, str]) -> None:
    markers = ("change_me", "placeholder", "example", "development")
    invalid = sorted(
        name for name, value in values.items() if any(marker in value.lower() for marker in markers)
    )
    if invalid:
        raise ProviderConfigurationError(
            provider,
            f"placeholder configuration: {', '.join(invalid)}.",
        )


def require_https(provider: str, value: str, label: str) -> None:
    if not value.startswith("https://"):
        raise ProviderConfigurationError(provider, f"{label} must use HTTPS.")


def json_mapping(value: Any, *, provider: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProviderRequestError(
            provider,
            code="invalid_response",
            message=f"{provider} returned an invalid response.",
            retryable=True,
        )
    return {str(key): item for key, item in value.items()}
