from __future__ import annotations

import hashlib
import hmac
from uuid import UUID

from django.core import signing

from apps.core.errors import ConflictError
from apps.identity.models import Invitation

TOKEN_SALT = "flexschools.identity.invitation.v1"  # noqa: S105


def token_for(invitation_id: UUID) -> str:
    return signing.Signer(salt=TOKEN_SALT).sign(str(invitation_id))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invitation_id_from_token(token: str) -> UUID:
    try:
        raw = signing.Signer(salt=TOKEN_SALT).unsign(token)
        return UUID(raw)
    except (signing.BadSignature, ValueError) as exc:
        raise ConflictError(
            code="invalid_invitation",
            message="The invitation token is invalid.",
        ) from exc


def token_matches(invitation: Invitation, token: str) -> bool:
    return hmac.compare_digest(invitation.token_digest, token_digest(token))
