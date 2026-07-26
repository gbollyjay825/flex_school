from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from apps.jobs.providers.base import ProviderRequestError
from apps.jobs.providers.storage import SpacesStorageAdapter


@dataclass(frozen=True)
class StoredReceipt:
    key: str
    version_id: str
    checksum_sha256: str


class ReceiptObjectStore:
    """Private receipt storage backed by the production Spaces adapter."""

    def __init__(self, adapter: SpacesStorageAdapter | None = None) -> None:
        self.adapter = adapter or SpacesStorageAdapter()

    def put(
        self,
        *,
        key: str,
        content: bytes,
        content_type: str,
        checksum_sha256: str,
    ) -> StoredReceipt:
        result = self.adapter.put_private_object(
            key=key,
            content=content,
            content_type=content_type,
            checksum_sha256=checksum_sha256,
            metadata={"classification": "private-receipt"},
        )
        return StoredReceipt(
            key=str(result["key"]),
            version_id=str(result.get("version_id") or ""),
            checksum_sha256=str(result["checksum_sha256"]),
        )

    def read(
        self,
        *,
        key: str,
        version_id: str = "",
        expected_checksum: str,
        maximum_bytes: int,
    ) -> bytes:
        request: dict[str, Any] = {
            "Bucket": self.adapter.config.bucket,
            "Key": key,
        }
        if version_id:
            request["VersionId"] = version_id
        try:
            response: dict[str, Any] = self.adapter._s3().get_object(  # noqa: SLF001
                **request
            )
            body = response.get("Body")
            if body is None or not hasattr(body, "read"):
                raise TypeError("object body is missing")
            content = body.read(maximum_bytes + 1)
        except Exception as exc:
            raise ProviderRequestError(
                "spaces",
                code="get_failed",
                message="The private receipt could not be retrieved.",
                retryable=True,
            ) from exc
        if not isinstance(content, bytes) or len(content) > maximum_bytes:
            raise ProviderRequestError(
                "spaces",
                code="invalid_object",
                message="The stored receipt exceeded its trusted size.",
                retryable=False,
            )
        digest = hashlib.sha256(content).hexdigest()
        if not hmac.compare_digest(digest, expected_checksum):
            raise ProviderRequestError(
                "spaces",
                code="checksum_mismatch",
                message="The private receipt checksum did not match.",
                retryable=False,
            )
        return content

    def delete(self, key: str) -> None:
        self.adapter.delete_object(key)
