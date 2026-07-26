from __future__ import annotations

import base64
import hashlib
import re
from uuid import UUID

from django.utils.crypto import salted_hmac

TOKEN_BYTES = 48
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{64}$")
TOKEN_SALT = "flexschools.billing.public-payment-link.v1"  # noqa: S105


def payment_link_token(link_id: UUID) -> str:
    signature = salted_hmac(TOKEN_SALT, link_id.hex, algorithm="sha256").digest()
    payload = link_id.bytes + signature
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def is_valid_payment_link_token(token: str) -> bool:
    return len(token) == 64 and TOKEN_PATTERN.fullmatch(token) is not None


def payment_link_token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()
