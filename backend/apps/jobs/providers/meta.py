from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Mapping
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

E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")
GRAPH_VERSION_PATTERN = re.compile(r"^v\d{1,2}\.\d{1,2}$")


@dataclass(frozen=True)
class MetaConfig:
    access_token: str
    phone_number_id: str
    app_secret: str
    verify_token: str
    graph_version: str
    graph_base_url: str


def meta_config() -> MetaConfig:
    return MetaConfig(
        access_token=setting("FLEXSCHOOLS_META_ACCESS_TOKEN"),
        phone_number_id=setting("FLEXSCHOOLS_META_PHONE_NUMBER_ID"),
        app_secret=setting("FLEXSCHOOLS_META_APP_SECRET"),
        verify_token=setting("FLEXSCHOOLS_META_VERIFY_TOKEN"),
        graph_version=setting("FLEXSCHOOLS_META_GRAPH_VERSION"),
        graph_base_url=setting(
            "FLEXSCHOOLS_META_GRAPH_BASE_URL",
            "https://graph.facebook.com",
        ).rstrip("/"),
    )


class MetaCloudAdapter:
    provider = "meta"

    def __init__(
        self,
        *,
        config: MetaConfig | None = None,
        transport: Transport | None = None,
    ) -> None:
        self.config = config or meta_config()
        self.http = JsonHttpClient(self.provider, transport=transport)

    def validate_configuration(self) -> None:
        require_live_provider_mode(self.provider)
        require_fields(
            self.provider,
            {
                "FLEXSCHOOLS_META_ACCESS_TOKEN": self.config.access_token,
                "FLEXSCHOOLS_META_PHONE_NUMBER_ID": self.config.phone_number_id,
                "FLEXSCHOOLS_META_APP_SECRET": self.config.app_secret,
                "FLEXSCHOOLS_META_VERIFY_TOKEN": self.config.verify_token,
                "FLEXSCHOOLS_META_GRAPH_VERSION": self.config.graph_version,
            },
        )
        require_https(self.provider, self.config.graph_base_url, "Meta Graph base URL")
        reject_placeholders(
            self.provider,
            {
                "FLEXSCHOOLS_META_ACCESS_TOKEN": self.config.access_token,
                "FLEXSCHOOLS_META_APP_SECRET": self.config.app_secret,
                "FLEXSCHOOLS_META_VERIFY_TOKEN": self.config.verify_token,
            },
        )
        if not self.config.phone_number_id.isdigit():
            raise ProviderConfigurationError(self.provider, "phone number ID must be numeric.")
        if len(self.config.app_secret) < 32:
            raise ProviderConfigurationError(
                self.provider,
                "app secret must contain at least 32 characters.",
            )
        if len(self.config.verify_token) < 16:
            raise ProviderConfigurationError(
                self.provider,
                "verify token must contain at least 16 characters.",
            )
        if production_environment() and len(self.config.access_token) < 20:
            raise ProviderConfigurationError(
                self.provider,
                "production access token is unexpectedly short.",
            )
        if not GRAPH_VERSION_PATTERN.fullmatch(self.config.graph_version):
            raise ProviderConfigurationError(self.provider, "Graph API version is invalid.")
        if production_environment() and self.config.graph_base_url != "https://graph.facebook.com":
            raise ProviderConfigurationError(
                self.provider,
                "production must use the official Meta Graph API origin.",
            )

    def readiness(self) -> ProviderReadiness:
        try:
            self.validate_configuration()
        except ProviderConfigurationError as exc:
            configured = all(
                (
                    self.config.access_token,
                    self.config.phone_number_id,
                    self.config.app_secret,
                    self.config.verify_token,
                    self.config.graph_version,
                )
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

    def send_template(
        self,
        *,
        recipient_e164: str,
        template_name: str,
        language_code: str,
        components: list[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self.validate_configuration()
        if not E164_PATTERN.fullmatch(recipient_e164):
            raise ValueError("recipient_e164 must use E.164 format.")
        if not template_name.strip() or not language_code.strip():
            raise ValueError("Template name and language code are required.")
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_e164,
            "type": "template",
            "template": {
                "name": template_name.strip(),
                "language": {"code": language_code.strip()},
            },
        }
        if components:
            payload["template"]["components"] = [dict(value) for value in components]
        response = self.http.request_json(
            "POST",
            (
                f"{self.config.graph_base_url}/{self.config.graph_version}/"
                f"{self.config.phone_number_id}/messages"
            ),
            headers={"Authorization": f"Bearer {self.config.access_token}"},
            payload=payload,
            expected_statuses=(200,),
        )
        messages = response.get("messages")
        if not isinstance(messages, list) or not messages:
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message="Meta returned an invalid message response.",
                retryable=True,
            )
        return response

    def verify_webhook(self, raw_body: bytes, signature_header: str) -> dict[str, Any]:
        self.validate_configuration()
        if not signature_header.startswith("sha256="):
            raise ProviderSignatureError(self.provider, "signature prefix is missing.")
        supplied = signature_header.removeprefix("sha256=").strip().lower()
        expected = hmac.new(
            self.config.app_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, supplied):
            raise ProviderSignatureError(self.provider, "signature mismatch.")
        try:
            payload = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderSignatureError(self.provider, "payload is not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise ProviderSignatureError(self.provider, "payload must be a JSON object.")
        return {str(key): value for key, value in payload.items()}

    def probe(self) -> bool:
        self.validate_configuration()
        response = self.http.request_json(
            "GET",
            (
                f"{self.config.graph_base_url}/{self.config.graph_version}/"
                f"{self.config.phone_number_id}?fields=id"
            ),
            headers={"Authorization": f"Bearer {self.config.access_token}"},
            expected_statuses=(200,),
        )
        if str(response.get("id", "")) != self.config.phone_number_id:
            raise ProviderRequestError(
                self.provider,
                code="unavailable",
                message="Meta credential validation failed.",
                retryable=True,
            )
        return True

    def verify_subscription(
        self,
        *,
        mode: str,
        verify_token: str,
        challenge: str,
    ) -> str:
        self.validate_configuration()
        if mode != "subscribe" or not hmac.compare_digest(
            self.config.verify_token,
            verify_token,
        ):
            raise ProviderSignatureError(self.provider, "subscription token mismatch.")
        if not challenge:
            raise ProviderSignatureError(self.provider, "challenge is missing.")
        return challenge
