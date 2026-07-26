from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from apps.jobs.providers.base import (
    ProviderConfigurationError,
    ProviderReadiness,
    ProviderRequestError,
    ProviderSignatureError,
    production_environment,
    provider_mode,
    reject_placeholders,
    require_fields,
    require_https,
    require_live_provider_mode,
    setting,
)
from apps.jobs.providers.http import JsonHttpClient, Transport


@dataclass(frozen=True)
class ResendConfig:
    api_key: str
    webhook_secret: str
    from_email: str
    base_url: str


def resend_config() -> ResendConfig:
    return ResendConfig(
        api_key=setting("FLEXSCHOOLS_RESEND_API_KEY"),
        webhook_secret=setting("FLEXSCHOOLS_RESEND_WEBHOOK_SECRET"),
        from_email=setting("FLEXSCHOOLS_RESEND_FROM_EMAIL"),
        base_url=setting("FLEXSCHOOLS_RESEND_BASE_URL", "https://api.resend.com").rstrip("/"),
    )


class ResendAdapter:
    provider = "resend"

    def __init__(
        self,
        *,
        config: ResendConfig | None = None,
        transport: Transport | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.config = config or resend_config()
        self.http = JsonHttpClient(self.provider, transport=transport)
        self.clock = clock or time.time

    def validate_configuration(self) -> None:
        require_live_provider_mode(self.provider)
        require_fields(
            self.provider,
            {
                "FLEXSCHOOLS_RESEND_API_KEY": self.config.api_key,
                "FLEXSCHOOLS_RESEND_WEBHOOK_SECRET": self.config.webhook_secret,
                "FLEXSCHOOLS_RESEND_FROM_EMAIL": self.config.from_email,
            },
        )
        require_https(self.provider, self.config.base_url, "Resend base URL")
        reject_placeholders(
            self.provider,
            {
                "FLEXSCHOOLS_RESEND_API_KEY": self.config.api_key,
                "FLEXSCHOOLS_RESEND_WEBHOOK_SECRET": self.config.webhook_secret,
            },
        )
        if not self.config.api_key.startswith("re_"):
            raise ProviderConfigurationError(self.provider, "the API key format is invalid.")
        if not self.config.webhook_secret.startswith("whsec_"):
            raise ProviderConfigurationError(
                self.provider,
                "the webhook secret format is invalid.",
            )
        if "@" not in self.config.from_email:
            raise ProviderConfigurationError(self.provider, "the sender email is invalid.")
        if production_environment() and len(self.config.api_key) < 16:
            raise ProviderConfigurationError(
                self.provider,
                "production API key is unexpectedly short.",
            )
        if production_environment() and self.config.base_url != "https://api.resend.com":
            raise ProviderConfigurationError(
                self.provider,
                "production must use the official Resend API origin.",
            )

    def readiness(self) -> ProviderReadiness:
        try:
            self.validate_configuration()
        except ProviderConfigurationError as exc:
            configured = bool(
                self.config.api_key and self.config.webhook_secret and self.config.from_email
            )
            return ProviderReadiness(
                self.provider,
                configured=configured,
                ready=False,
                mode=provider_mode(),
                reason=exc.safe_message,
            )
        return ProviderReadiness(
            self.provider,
            configured=True,
            ready=True,
            mode=provider_mode(),
            reason="configured",
        )

    def send_email(
        self,
        *,
        recipients: Sequence[str],
        subject: str,
        idempotency_key: str,
        html: str = "",
        text: str = "",
        reply_to: str = "",
    ) -> dict[str, Any]:
        self.validate_configuration()
        clean_recipients = [value.strip().lower() for value in recipients if value.strip()]
        if not clean_recipients or any("@" not in value for value in clean_recipients):
            raise ValueError("At least one valid recipient is required.")
        if not subject.strip() or (not html.strip() and not text.strip()):
            raise ValueError("Subject and either HTML or text content are required.")
        if not idempotency_key.strip():
            raise ValueError("idempotency_key is required.")
        payload: dict[str, Any] = {
            "from": self.config.from_email,
            "to": clean_recipients,
            "subject": subject.strip(),
        }
        if html:
            payload["html"] = html
        if text:
            payload["text"] = text
        if reply_to:
            payload["reply_to"] = reply_to
        response = self.http.request_json(
            "POST",
            f"{self.config.base_url}/emails",
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Idempotency-Key": idempotency_key.strip(),
            },
            payload=payload,
            expected_statuses=(200, 201),
        )
        if not isinstance(response.get("id"), str):
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message="Resend returned an invalid delivery response.",
                retryable=True,
            )
        return response

    def probe(self) -> bool:
        self.validate_configuration()
        response = self.http.request_json(
            "GET",
            f"{self.config.base_url}/domains?limit=1",
            headers={"Authorization": f"Bearer {self.config.api_key}"},
            expected_statuses=(200,),
        )
        if not isinstance(response.get("data"), list):
            raise ProviderRequestError(
                self.provider,
                code="unavailable",
                message="Resend credential validation failed.",
                retryable=True,
            )
        return True

    def verify_webhook(
        self,
        raw_body: bytes,
        *,
        message_id: str,
        timestamp: str,
        signature: str,
        tolerance_seconds: int = 300,
    ) -> dict[str, Any]:
        self.validate_configuration()
        if tolerance_seconds < 1 or tolerance_seconds > 3600:
            raise ValueError("tolerance_seconds must be between 1 and 3600.")
        try:
            timestamp_value = int(timestamp)
        except ValueError as exc:
            raise ProviderSignatureError(self.provider, "timestamp is invalid.") from exc
        if abs(self.clock() - timestamp_value) > tolerance_seconds:
            raise ProviderSignatureError(self.provider, "timestamp is outside the replay window.")
        secret_value = self.config.webhook_secret.removeprefix("whsec_")
        try:
            secret = base64.b64decode(secret_value, validate=True)
        except ValueError as exc:
            raise ProviderConfigurationError(
                self.provider,
                "the webhook secret is not valid base64.",
            ) from exc
        signed_content = (
            message_id.encode("utf-8") + b"." + timestamp.encode("ascii") + b"." + raw_body
        )
        expected = base64.b64encode(
            hmac.new(secret, signed_content, hashlib.sha256).digest()
        ).decode("ascii")
        candidates = [
            item.split(",", 1)[1]
            for item in signature.split()
            if item.startswith("v1,") and "," in item
        ]
        if not candidates or not any(
            hmac.compare_digest(expected, candidate) for candidate in candidates
        ):
            raise ProviderSignatureError(self.provider, "signature mismatch.")
        try:
            payload = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderSignatureError(self.provider, "payload is not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise ProviderSignatureError(self.provider, "payload must be a JSON object.")
        return {str(key): value for key, value in payload.items()}
