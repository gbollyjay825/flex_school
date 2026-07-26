from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from apps.core.errors import UnprocessableEntityError

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
ALLOWED_CONTENT_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
}


@dataclass(frozen=True)
class ValidatedReceipt:
    content: bytes
    content_type: str
    extension: str
    checksum_sha256: str
    filename_digest: str


def _detected_content_type(content: bytes) -> str:
    if content.startswith(PNG_MAGIC):
        return "image/png"
    if content.startswith(JPEG_MAGIC):
        return "image/jpeg"
    return ""


def validate_receipt_upload(
    *,
    content: bytes,
    declared_content_type: str,
    original_filename: str,
    maximum_bytes: int,
) -> ValidatedReceipt:
    if not content:
        raise UnprocessableEntityError(details={"file": "The receipt file is empty."})
    if len(content) > maximum_bytes:
        raise UnprocessableEntityError(
            code="receipt_too_large",
            message="The receipt exceeds the upload limit.",
            details={"file": f"Maximum size is {maximum_bytes} bytes."},
        )
    clean_type = declared_content_type.split(";", 1)[0].strip().lower()
    detected = _detected_content_type(content)
    if clean_type not in ALLOWED_CONTENT_TYPES or detected != clean_type:
        raise UnprocessableEntityError(
            code="invalid_receipt_type",
            message="The receipt type is not supported or does not match its content.",
            details={"file": "Upload a genuine PNG or JPEG receipt."},
        )
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", original_filename.strip())[:255]
    return ValidatedReceipt(
        content=content,
        content_type=clean_type,
        extension=ALLOWED_CONTENT_TYPES[clean_type],
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        filename_digest=hashlib.sha256(safe_name.encode("utf-8")).hexdigest(),
    )
