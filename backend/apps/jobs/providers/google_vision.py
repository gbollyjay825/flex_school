from __future__ import annotations

import base64
import json
import threading
import time
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from apps.jobs.providers.base import (
    ProviderConfigurationError,
    ProviderReadiness,
    ProviderRequestError,
    production_environment,
    provider_mode,
    reject_placeholders,
    require_https,
    require_live_provider_mode,
    setting,
)
from apps.jobs.providers.http import JsonHttpClient, Transport

VISION_SCOPE = "https://www.googleapis.com/auth/cloud-vision"
ALLOWED_FEATURES = frozenset({"DOCUMENT_TEXT_DETECTION", "TEXT_DETECTION", "LOGO_DETECTION"})
MAX_IMAGE_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class GoogleVisionConfig:
    api_key: str
    service_account_json: str
    endpoint_url: str


def google_vision_config() -> GoogleVisionConfig:
    return GoogleVisionConfig(
        api_key=setting("FLEXSCHOOLS_GOOGLE_VISION_API_KEY"),
        service_account_json=setting("FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON"),
        endpoint_url=setting(
            "FLEXSCHOOLS_GOOGLE_VISION_ENDPOINT_URL",
            "https://vision.googleapis.com/v1/images:annotate",
        ),
    )


class GoogleVisionAdapter:
    provider = "google_vision"

    def __init__(
        self,
        *,
        config: GoogleVisionConfig | None = None,
        transport: Transport | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.config = config or google_vision_config()
        self.http = JsonHttpClient(self.provider, transport=transport, timeout_seconds=30)
        self.clock = clock or time.time
        self._token: str = ""
        self._token_expires_at = 0.0
        self._token_lock = threading.Lock()

    def _service_account(self) -> dict[str, Any] | None:
        if not self.config.service_account_json:
            return None
        try:
            value = json.loads(self.config.service_account_json)
        except json.JSONDecodeError as exc:
            raise ProviderConfigurationError(
                self.provider,
                "service account JSON is malformed.",
            ) from exc
        if not isinstance(value, dict):
            raise ProviderConfigurationError(
                self.provider,
                "service account credentials must be a JSON object.",
            )
        return {str(key): item for key, item in value.items()}

    def validate_configuration(self) -> None:
        require_live_provider_mode(self.provider)
        require_https(self.provider, self.config.endpoint_url, "Vision endpoint URL")
        reject_placeholders(
            self.provider,
            {
                "FLEXSCHOOLS_GOOGLE_VISION_API_KEY": self.config.api_key,
                "FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON": (
                    self.config.service_account_json
                ),
            },
        )
        service_account = self._service_account()
        if not self.config.api_key and service_account is None:
            raise ProviderConfigurationError(
                self.provider,
                "an API key or service account is required.",
            )
        if self.config.api_key and service_account is not None:
            raise ProviderConfigurationError(
                self.provider,
                "configure either an API key or service account, not both.",
            )
        if production_environment() and service_account is None:
            raise ProviderConfigurationError(
                self.provider,
                "production requires service account credentials.",
            )
        if service_account is not None:
            required = {
                "type",
                "client_email",
                "private_key",
                "token_uri",
                "project_id",
            }
            missing = sorted(key for key in required if not service_account.get(key))
            if missing:
                raise ProviderConfigurationError(
                    self.provider,
                    f"service account is missing: {', '.join(missing)}.",
                )
            if service_account["type"] != "service_account":
                raise ProviderConfigurationError(
                    self.provider,
                    "credential type must be service_account.",
                )
            private_key = str(service_account["private_key"])
            if production_environment() and (
                "-----BEGIN PRIVATE KEY-----" not in private_key
                or "-----END PRIVATE KEY-----" not in private_key
                or len(private_key) < 100
            ):
                raise ProviderConfigurationError(
                    self.provider,
                    "production service account private key is invalid.",
                )
            oauth_uri = str(service_account["token_uri"])
            require_https(self.provider, oauth_uri, "OAuth token URI")
            if production_environment() and oauth_uri != "https://oauth2.googleapis.com/token":
                raise ProviderConfigurationError(
                    self.provider,
                    "production must use Google's official OAuth token URI.",
                )
        if (
            production_environment()
            and self.config.endpoint_url != "https://vision.googleapis.com/v1/images:annotate"
        ):
            raise ProviderConfigurationError(
                self.provider,
                "production must use the official Google Vision endpoint.",
            )

    def readiness(self) -> ProviderReadiness:
        try:
            self.validate_configuration()
        except ProviderConfigurationError as exc:
            return ProviderReadiness(
                self.provider,
                configured=bool(self.config.api_key or self.config.service_account_json),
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

    def _access_token(self) -> str:
        service_account = self._service_account()
        if service_account is None:
            raise ProviderConfigurationError(
                self.provider,
                "service account credentials are not configured.",
            )
        with self._token_lock:
            now = self.clock()
            if self._token and self._token_expires_at - now > 60:
                return self._token
            try:
                import jwt

                assertion = jwt.encode(
                    {
                        "iss": service_account["client_email"],
                        "scope": VISION_SCOPE,
                        "aud": service_account["token_uri"],
                        "iat": int(now),
                        "exp": int(now) + 3600,
                    },
                    service_account["private_key"],
                    algorithm="RS256",
                )
            except Exception as exc:
                raise ProviderConfigurationError(
                    self.provider,
                    "service account signing failed.",
                ) from exc
            response = self.http.request_form(
                "POST",
                str(service_account["token_uri"]),
                form={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
                expected_statuses=(200,),
            )
            token = response.get("access_token")
            expires_in = response.get("expires_in", 3600)
            if not isinstance(token, str) or not isinstance(expires_in, int):
                raise ProviderRequestError(
                    self.provider,
                    code="invalid_token_response",
                    message="Google returned an invalid OAuth token response.",
                    retryable=True,
                )
            self._token = token
            self._token_expires_at = now + min(max(expires_in, 60), 3600)
            return token

    def annotate_image(
        self,
        *,
        content: bytes,
        features: Sequence[str] = ("DOCUMENT_TEXT_DETECTION",),
        language_hints: Sequence[str] = (),
    ) -> dict[str, Any]:
        self.validate_configuration()
        if not content or len(content) > MAX_IMAGE_BYTES:
            raise ValueError("Image content must be between 1 byte and 10 MiB.")
        clean_features = tuple(dict.fromkeys(value.strip() for value in features))
        if not clean_features or any(value not in ALLOWED_FEATURES for value in clean_features):
            raise ValueError("One or more Vision feature types are unsupported.")
        image_context: dict[str, Any] = {}
        if language_hints:
            image_context["languageHints"] = [value.strip() for value in language_hints]
        request: dict[str, Any] = {
            "image": {"content": base64.b64encode(content).decode("ascii")},
            "features": [{"type": value} for value in clean_features],
        }
        if image_context:
            request["imageContext"] = image_context
        headers: dict[str, str] = {}
        endpoint = self.config.endpoint_url
        if self.config.api_key:
            endpoint = f"{endpoint}?{urllib.parse.urlencode({'key': self.config.api_key})}"
        else:
            headers["Authorization"] = f"Bearer {self._access_token()}"
        response = self.http.request_json(
            "POST",
            endpoint,
            headers=headers,
            payload={"requests": [request]},
            expected_statuses=(200,),
        )
        responses = response.get("responses")
        if not isinstance(responses, list) or len(responses) != 1:
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message="Google Vision returned an invalid annotation response.",
                retryable=True,
            )
        annotation = responses[0]
        if not isinstance(annotation, dict):
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message="Google Vision returned an invalid annotation object.",
                retryable=True,
            )
        if "error" in annotation:
            raise ProviderRequestError(
                self.provider,
                code="annotation_failed",
                message="Google Vision could not annotate the image.",
                retryable=False,
            )
        return {str(key): value for key, value in annotation.items()}

    def probe(self) -> bool:
        self.validate_configuration()
        if self._service_account() is not None:
            return bool(self._access_token())
        return True
