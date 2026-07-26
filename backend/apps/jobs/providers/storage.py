from __future__ import annotations

import hashlib
import hmac
import importlib
import re
from dataclasses import dataclass
from typing import Any

from apps.jobs.providers.base import (
    ProviderConfigurationError,
    ProviderReadiness,
    ProviderRequestError,
    production_environment,
    provider_mode,
    reject_placeholders,
    require_fields,
    require_https,
    require_live_provider_mode,
    setting,
)

BUCKET_PATTERN = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


@dataclass(frozen=True)
class SpacesConfig:
    access_key: str
    secret_key: str
    bucket: str
    endpoint_url: str
    region: str
    server_side_encryption: str


def spaces_config() -> SpacesConfig:
    return SpacesConfig(
        access_key=setting("AWS_ACCESS_KEY_ID"),
        secret_key=setting("AWS_SECRET_ACCESS_KEY"),
        bucket=setting("AWS_STORAGE_BUCKET_NAME"),
        endpoint_url=setting("AWS_S3_ENDPOINT_URL"),
        region=setting("AWS_S3_REGION_NAME", "us-east-1"),
        server_side_encryption=setting(
            "FLEXSCHOOLS_STORAGE_SERVER_SIDE_ENCRYPTION",
            "AES256",
        ),
    )


def _safe_key(key: str) -> str:
    clean = key.strip().lstrip("/")
    if (
        not clean
        or clean.endswith("/")
        or "\\" in clean
        or any(part in {"", ".", ".."} for part in clean.split("/"))
    ):
        raise ValueError("Object key is invalid.")
    return clean


class SpacesStorageAdapter:
    provider = "spaces"

    def __init__(
        self,
        *,
        config: SpacesConfig | None = None,
        client: Any | None = None,
    ) -> None:
        self.config = config or spaces_config()
        self._client = client

    def validate_configuration(self) -> None:
        require_live_provider_mode(self.provider)
        require_fields(
            self.provider,
            {
                "FLEXSCHOOLS_STORAGE_ACCESS_KEY": self.config.access_key,
                "FLEXSCHOOLS_STORAGE_SECRET_KEY": self.config.secret_key,
                "FLEXSCHOOLS_STORAGE_BUCKET": self.config.bucket,
                "FLEXSCHOOLS_STORAGE_ENDPOINT_URL": self.config.endpoint_url,
                "FLEXSCHOOLS_STORAGE_REGION": self.config.region,
            },
        )
        require_https(self.provider, self.config.endpoint_url, "storage endpoint URL")
        reject_placeholders(
            self.provider,
            {
                "FLEXSCHOOLS_STORAGE_ACCESS_KEY": self.config.access_key,
                "FLEXSCHOOLS_STORAGE_SECRET_KEY": self.config.secret_key,
                "FLEXSCHOOLS_STORAGE_BUCKET": self.config.bucket,
            },
        )
        if not BUCKET_PATTERN.fullmatch(self.config.bucket):
            raise ProviderConfigurationError(self.provider, "bucket name is invalid.")
        if self.config.server_side_encryption not in {"AES256", "aws:kms"}:
            raise ProviderConfigurationError(
                self.provider,
                "server-side encryption must be AES256 or aws:kms.",
            )
        if production_environment() and setting("STORAGE_BACKEND") != "s3":
            raise ProviderConfigurationError(
                self.provider,
                "production storage backend must be s3.",
            )
        if production_environment() and (
            len(self.config.access_key) < 8 or len(self.config.secret_key) < 16
        ):
            raise ProviderConfigurationError(
                self.provider,
                "production storage credentials are unexpectedly short.",
            )

    def readiness(self) -> ProviderReadiness:
        try:
            self.validate_configuration()
        except ProviderConfigurationError as exc:
            configured = all(
                (
                    self.config.access_key,
                    self.config.secret_key,
                    self.config.bucket,
                    self.config.endpoint_url,
                    self.config.region,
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

    def _s3(self) -> Any:
        self.validate_configuration()
        if self._client is None:
            try:
                boto3 = importlib.import_module("boto3")
            except ImportError as exc:
                raise ProviderConfigurationError(
                    self.provider,
                    "the boto3 runtime dependency is unavailable.",
                ) from exc
            self._client = boto3.client(
                "s3",
                endpoint_url=self.config.endpoint_url,
                region_name=self.config.region,
                aws_access_key_id=self.config.access_key,
                aws_secret_access_key=self.config.secret_key,
            )
        return self._client

    def put_private_object(
        self,
        *,
        key: str,
        content: bytes,
        content_type: str,
        checksum_sha256: str,
        metadata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        object_key = _safe_key(key)
        calculated = hashlib.sha256(content).hexdigest()
        if not checksum_sha256 or not hmac.compare_digest(
            calculated,
            checksum_sha256.lower(),
        ):
            raise ValueError("Object checksum does not match content.")
        if not content_type.strip():
            raise ValueError("content_type is required.")
        object_metadata = {
            "sha256": calculated,
            **{str(name): str(value) for name, value in (metadata or {}).items()},
        }
        try:
            response = self._s3().put_object(
                Bucket=self.config.bucket,
                Key=object_key,
                Body=content,
                ContentLength=len(content),
                ContentType=content_type,
                Metadata=object_metadata,
                ServerSideEncryption=self.config.server_side_encryption,
            )
        except Exception as exc:
            raise ProviderRequestError(
                self.provider,
                code="put_failed",
                message="Private object storage rejected the upload.",
                retryable=True,
            ) from exc
        return {
            "key": object_key,
            "etag": str(response.get("ETag", "")).strip('"'),
            "version_id": response.get("VersionId"),
            "checksum_sha256": calculated,
        }

    def head_object(self, key: str) -> dict[str, Any]:
        object_key = _safe_key(key)
        try:
            response = self._s3().head_object(Bucket=self.config.bucket, Key=object_key)
        except Exception as exc:
            raise ProviderRequestError(
                self.provider,
                code="head_failed",
                message="Private object metadata could not be retrieved.",
                retryable=True,
            ) from exc
        return {str(name): value for name, value in response.items()}

    def presigned_download_url(self, key: str, *, expires_seconds: int = 300) -> str:
        object_key = _safe_key(key)
        if expires_seconds < 60 or expires_seconds > 3600:
            raise ValueError("expires_seconds must be between 60 and 3600.")
        try:
            value = self._s3().generate_presigned_url(
                "get_object",
                Params={"Bucket": self.config.bucket, "Key": object_key},
                ExpiresIn=expires_seconds,
                HttpMethod="GET",
            )
        except Exception as exc:
            raise ProviderRequestError(
                self.provider,
                code="presign_failed",
                message="A private download URL could not be created.",
                retryable=True,
            ) from exc
        if not isinstance(value, str) or not value.startswith("https://"):
            raise ProviderRequestError(
                self.provider,
                code="invalid_response",
                message="Object storage returned an invalid download URL.",
                retryable=True,
            )
        return value

    def delete_object(self, key: str) -> None:
        object_key = _safe_key(key)
        try:
            self._s3().delete_object(Bucket=self.config.bucket, Key=object_key)
        except Exception as exc:
            raise ProviderRequestError(
                self.provider,
                code="delete_failed",
                message="The private object could not be deleted.",
                retryable=True,
            ) from exc

    def probe(self) -> bool:
        try:
            client = self._s3()
            client.head_bucket(Bucket=self.config.bucket)
            versioning = client.get_bucket_versioning(Bucket=self.config.bucket)
        except Exception as exc:
            raise ProviderRequestError(
                self.provider,
                code="unavailable",
                message="Private object storage is unavailable.",
                retryable=True,
            ) from exc
        if not isinstance(versioning, dict) or versioning.get("Status") != "Enabled":
            raise ProviderRequestError(
                self.provider,
                code="versioning_required",
                message="Private object storage versioning is not enabled.",
                retryable=False,
            )
        return True
