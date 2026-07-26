from __future__ import annotations

import hashlib
import hmac

from django.conf import settings


def destination_digest(channel: str, destination: str) -> str:
    normalized = destination.strip().lower() if channel == "email" else destination.strip()
    return hmac.new(
        settings.SECRET_KEY.encode(),
        f"{channel}:{normalized}".encode(),
        hashlib.sha256,
    ).hexdigest()
