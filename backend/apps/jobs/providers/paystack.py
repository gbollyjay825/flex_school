from __future__ import annotations

import hashlib
import hmac
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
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

REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9.=-]{4,100}$")
TRANSACTION_IDENTIFIER_PATTERN = re.compile(r"^(?:\d{1,20}|[A-Za-z0-9.=-]{4,100})$")
SUBACCOUNT_PATTERN = re.compile(r"^(?:ACCT_[A-Za-z0-9]+|\d+)$")
SETTLEMENT_STATUSES = frozenset({"success", "processing", "pending", "failed"})
REFUND_EVENT_TYPES = frozenset(
    {
        "refund.pending",
        "refund.processing",
        "refund.needs-attention",
        "refund.failed",
        "refund.processed",
    }
)


def _provider_boolean(value: object) -> bool:
    return isinstance(value, bool) or (
        isinstance(value, int) and not isinstance(value, bool) and value in (0, 1)
    )


@dataclass(frozen=True)
class PaystackConfig:
    secret_key: str
    base_url: str


@dataclass(frozen=True)
class PaystackPage:
    items: tuple[dict[str, Any], ...]
    page: int
    per_page: int
    page_count: int
    total: int


@dataclass(frozen=True)
class PaystackSubaccount:
    provider_id: str
    code: str
    active: bool
    is_verified: bool
    currency: str
    settlement_schedule: str
    raw: Mapping[str, Any]

    @property
    def settlement_ready(self) -> bool:
        return self.active and self.is_verified and self.currency == "NGN"


def paystack_config() -> PaystackConfig:
    return PaystackConfig(
        secret_key=setting("FLEXSCHOOLS_PAYSTACK_SECRET_KEY"),
        base_url=setting("FLEXSCHOOLS_PAYSTACK_BASE_URL", "https://api.paystack.co").rstrip("/"),
    )


class PaystackAdapter:
    provider = "paystack"

    def __init__(
        self,
        *,
        config: PaystackConfig | None = None,
        transport: Transport | None = None,
    ) -> None:
        self.config = config or paystack_config()
        self.http = JsonHttpClient(self.provider, transport=transport)

    def validate_configuration(self) -> None:
        require_live_provider_mode(self.provider)
        require_fields(
            self.provider,
            {"FLEXSCHOOLS_PAYSTACK_SECRET_KEY": self.config.secret_key},
        )
        require_https(self.provider, self.config.base_url, "Paystack base URL")
        reject_placeholders(
            self.provider,
            {"FLEXSCHOOLS_PAYSTACK_SECRET_KEY": self.config.secret_key},
        )
        if not self.config.secret_key.startswith(("sk_test_", "sk_live_")):
            raise ProviderConfigurationError(
                self.provider,
                "the secret key format is invalid.",
            )
        if production_environment() and not self.config.secret_key.startswith("sk_live_"):
            raise ProviderConfigurationError(
                self.provider,
                "production requires an sk_live_ credential.",
            )
        if production_environment() and len(self.config.secret_key) < 24:
            raise ProviderConfigurationError(
                self.provider,
                "production secret key is unexpectedly short.",
            )
        if production_environment() and self.config.base_url != "https://api.paystack.co":
            raise ProviderConfigurationError(
                self.provider,
                "production must use the official Paystack API origin.",
            )

    def readiness(self) -> ProviderReadiness:
        try:
            self.validate_configuration()
        except ProviderConfigurationError as exc:
            return ProviderReadiness(
                self.provider,
                configured=bool(self.config.secret_key),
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

    def _authorization_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.config.secret_key}"}

    def _object_data(self, response: Mapping[str, Any], *, operation: str) -> dict[str, Any]:
        data = response.get("data")
        if response.get("status") is not True or not isinstance(data, dict):
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message=f"Paystack returned invalid {operation} data.",
                retryable=True,
            )
        return {str(key): value for key, value in data.items()}

    def _page_data(self, response: Mapping[str, Any], *, operation: str) -> PaystackPage:
        data = response.get("data")
        metadata = response.get("meta")
        if (
            response.get("status") is not True
            or not isinstance(data, list)
            or not isinstance(metadata, dict)
            or any(not isinstance(item, dict) for item in data)
        ):
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message=f"Paystack returned invalid {operation} data.",
                retryable=True,
            )

        def required_integer(key: str) -> int:
            value = metadata.get(key)
            if not isinstance(value, int) or isinstance(value, bool):
                raise ProviderRequestError(
                    self.provider,
                    code="invalid_response",
                    message=f"Paystack returned invalid {operation} pagination.",
                    retryable=True,
                )
            return value

        page = required_integer("page")
        per_page = required_integer("perPage")
        page_count = required_integer("pageCount")
        total = required_integer("total")
        if page < 1 or per_page < 1 or page_count < 0 or total < 0:
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message=f"Paystack returned invalid {operation} pagination.",
                retryable=True,
            )
        return PaystackPage(
            items=tuple({str(key): value for key, value in item.items()} for item in data),
            page=page,
            per_page=per_page,
            page_count=page_count,
            total=total,
        )

    @staticmethod
    def _validate_page(page: int, per_page: int) -> None:
        if page < 1:
            raise ValueError("page must be at least 1.")
        if per_page < 1 or per_page > 100:
            raise ValueError("per_page must be between 1 and 100.")

    @staticmethod
    def _date_value(value: datetime | None) -> str:
        if value is None:
            return ""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paystack date filters must be timezone-aware.")
        return value.isoformat()

    def _query_url(self, path: str, values: Mapping[str, str | int]) -> str:
        query = urllib.parse.urlencode(
            {name: value for name, value in values.items() if value != ""}
        )
        return f"{self.config.base_url}{path}" + (f"?{query}" if query else "")

    def initialize_transaction(
        self,
        *,
        email: str,
        amount_kobo: int,
        reference: str,
        callback_url: str,
        metadata: Mapping[str, Any],
        subaccount: str = "",
    ) -> dict[str, Any]:
        self.validate_configuration()
        if amount_kobo < 100:
            raise ValueError("amount_kobo must be at least 100.")
        if not REFERENCE_PATTERN.fullmatch(reference):
            raise ValueError("Paystack reference format is invalid.")
        if not callback_url.startswith("https://"):
            raise ValueError("callback_url must use HTTPS.")
        payload: dict[str, Any] = {
            "email": email.strip().lower(),
            "amount": amount_kobo,
            "currency": "NGN",
            "reference": reference,
            "callback_url": callback_url,
            "metadata": dict(metadata),
        }
        if subaccount:
            payload["subaccount"] = subaccount
        response = self.http.request_json(
            "POST",
            f"{self.config.base_url}/transaction/initialize",
            headers=self._authorization_headers(),
            payload=payload,
            expected_statuses=(200,),
        )
        return self._object_data(response, operation="transaction initialization")

    def verify_transaction(self, reference: str) -> dict[str, Any]:
        self.validate_configuration()
        if not REFERENCE_PATTERN.fullmatch(reference):
            raise ValueError("Paystack reference format is invalid.")
        response = self.http.request_json(
            "GET",
            f"{self.config.base_url}/transaction/verify/{reference}",
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        return self._object_data(response, operation="transaction verification")

    def fetch_subaccount(self, id_or_code: str) -> PaystackSubaccount:
        self.validate_configuration()
        clean_identifier = id_or_code.strip()
        if not SUBACCOUNT_PATTERN.fullmatch(clean_identifier):
            raise ValueError("Paystack subaccount identifier is invalid.")
        response = self.http.request_json(
            "GET",
            f"{self.config.base_url}/subaccount/{clean_identifier}",
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        data = self._object_data(response, operation="subaccount")
        provider_id = data.get("id")
        code = data.get("subaccount_code")
        active = data.get("active")
        verified = data.get("is_verified")
        currency = data.get("currency")
        schedule = data.get("settlement_schedule", "")
        if (
            not isinstance(provider_id, int | str)
            or isinstance(provider_id, bool)
            or not isinstance(code, str)
            or not SUBACCOUNT_PATTERN.fullmatch(code)
            or not _provider_boolean(active)
            or not _provider_boolean(verified)
            or not isinstance(currency, str)
            or not isinstance(schedule, str)
        ):
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message="Paystack returned invalid subaccount readiness data.",
                retryable=True,
            )
        return PaystackSubaccount(
            provider_id=str(provider_id),
            code=code,
            active=bool(active),
            is_verified=bool(verified),
            currency=currency,
            settlement_schedule=schedule,
            raw=data,
        )

    def create_refund(
        self,
        *,
        transaction: str,
        amount_kobo: int | None = None,
        currency: str = "NGN",
        customer_note: str = "",
        merchant_note: str = "",
    ) -> dict[str, Any]:
        self.validate_configuration()
        clean_transaction = transaction.strip()
        if not TRANSACTION_IDENTIFIER_PATTERN.fullmatch(clean_transaction):
            raise ValueError("Paystack transaction identifier is invalid.")
        if amount_kobo is not None and amount_kobo < 1:
            raise ValueError("amount_kobo must be positive when supplied.")
        if currency != "NGN":
            raise ValueError("FlexSchools refunds must use NGN.")
        if len(customer_note) > 500 or len(merchant_note) > 500:
            raise ValueError("Refund notes cannot exceed 500 characters.")
        payload: dict[str, Any] = {
            "transaction": clean_transaction,
            "currency": currency,
        }
        if amount_kobo is not None:
            payload["amount"] = amount_kobo
        if customer_note.strip():
            payload["customer_note"] = customer_note.strip()
        if merchant_note.strip():
            payload["merchant_note"] = merchant_note.strip()
        try:
            response = self.http.request_json(
                "POST",
                f"{self.config.base_url}/refund",
                headers=self._authorization_headers(),
                payload=payload,
                expected_statuses=(200,),
            )
        except ProviderRequestError as exc:
            raise ProviderRequestError(
                self.provider,
                code="refund_outcome_unknown",
                message=("Paystack did not confirm the refund outcome; reconcile before retrying."),
                status_code=exc.status_code,
                retryable=False,
            ) from exc
        return self._object_data(response, operation="refund initiation")

    def fetch_refund(self, refund_id: int) -> dict[str, Any]:
        self.validate_configuration()
        if refund_id < 1:
            raise ValueError("refund_id must be positive.")
        response = self.http.request_json(
            "GET",
            f"{self.config.base_url}/refund/{refund_id}",
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        return self._object_data(response, operation="refund")

    def list_refunds(
        self,
        *,
        page: int = 1,
        per_page: int = 50,
        transaction: str = "",
        from_at: datetime | None = None,
        to_at: datetime | None = None,
    ) -> PaystackPage:
        self.validate_configuration()
        self._validate_page(page, per_page)
        if transaction and not TRANSACTION_IDENTIFIER_PATTERN.fullmatch(transaction):
            raise ValueError("Paystack transaction identifier is invalid.")
        response = self.http.request_json(
            "GET",
            self._query_url(
                "/refund",
                {
                    "page": page,
                    "perPage": per_page,
                    "transaction": transaction,
                    "currency": "NGN",
                    "from": self._date_value(from_at),
                    "to": self._date_value(to_at),
                },
            ),
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        return self._page_data(response, operation="refund list")

    def list_settlements(
        self,
        *,
        page: int = 1,
        per_page: int = 50,
        status: str = "",
        subaccount: str = "",
        from_at: datetime | None = None,
        to_at: datetime | None = None,
    ) -> PaystackPage:
        self.validate_configuration()
        self._validate_page(page, per_page)
        if status and status not in SETTLEMENT_STATUSES:
            raise ValueError("Paystack settlement status is invalid.")
        if subaccount and subaccount != "none" and not SUBACCOUNT_PATTERN.fullmatch(subaccount):
            raise ValueError("Paystack subaccount identifier is invalid.")
        response = self.http.request_json(
            "GET",
            self._query_url(
                "/settlement",
                {
                    "page": page,
                    "perPage": per_page,
                    "status": status,
                    "subaccount": subaccount,
                    "from": self._date_value(from_at),
                    "to": self._date_value(to_at),
                },
            ),
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        return self._page_data(response, operation="settlement list")

    def list_settlement_transactions(
        self,
        settlement_id: int,
        *,
        page: int = 1,
        per_page: int = 50,
        from_at: datetime | None = None,
        to_at: datetime | None = None,
    ) -> PaystackPage:
        self.validate_configuration()
        if settlement_id < 1:
            raise ValueError("settlement_id must be positive.")
        self._validate_page(page, per_page)
        response = self.http.request_json(
            "GET",
            self._query_url(
                f"/settlement/{settlement_id}/transactions",
                {
                    "page": page,
                    "perPage": per_page,
                    "from": self._date_value(from_at),
                    "to": self._date_value(to_at),
                },
            ),
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        return self._page_data(response, operation="settlement transaction list")

    def probe(self) -> bool:
        self.validate_configuration()
        response = self.http.request_json(
            "GET",
            f"{self.config.base_url}/balance",
            headers=self._authorization_headers(),
            expected_statuses=(200,),
        )
        if response.get("status") is not True or not isinstance(response.get("data"), list):
            raise ProviderRequestError(
                self.provider,
                code="unavailable",
                message="Paystack credential validation failed.",
                retryable=True,
            )
        return True

    def verify_webhook(self, raw_body: bytes, signature: str) -> dict[str, Any]:
        self.validate_configuration()
        expected = hmac.new(
            self.config.secret_key.encode("utf-8"),
            raw_body,
            hashlib.sha512,
        ).hexdigest()
        if not signature or not hmac.compare_digest(expected, signature.strip().lower()):
            raise ProviderSignatureError(self.provider, "signature mismatch.")
        import json

        try:
            payload = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderSignatureError(self.provider, "payload is not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise ProviderSignatureError(self.provider, "payload must be a JSON object.")
        return {str(key): value for key, value in payload.items()}
