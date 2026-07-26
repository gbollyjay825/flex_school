from __future__ import annotations

import hashlib
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.billing.models import PublicLinkAccessOutcome
from apps.billing.services import resolve_public_payment_link
from apps.core.errors import NotFoundError, UnprocessableEntityError
from apps.lending.models import FLEXFEES_DESTINATION, FlexFeesHandoffEvent


@dataclass(frozen=True)
class FlexFeesHandoffResult:
    event: FlexFeesHandoffEvent
    created: bool


def _idempotency_digest(key: str) -> str:
    invalid_character = any(ord(character) < 33 or ord(character) > 126 for character in key)
    if not key or len(key) > 200 or invalid_character:
        raise UnprocessableEntityError(
            code="idempotency_key_required",
            message="A valid Idempotency-Key header is required.",
        )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@transaction.atomic
def record_flexfees_handoff(
    *,
    token: str,
    idempotency_key: str,
    request_id: str,
) -> FlexFeesHandoffResult:
    key_digest = _idempotency_digest(idempotency_key)
    link, outcome = resolve_public_payment_link(token=token, request_id=request_id)
    if link is None or outcome != PublicLinkAccessOutcome.VIEWED:
        raise NotFoundError(message="The requested resource was not found.")

    try:
        with transaction.atomic():
            event = FlexFeesHandoffEvent.objects.create(
                school_id=link.school_id,
                invoice_id=link.invoice_id,
                payment_link=link,
                destination_url=FLEXFEES_DESTINATION,
                idempotency_key_digest=key_digest,
                request_id=request_id,
            )
    except IntegrityError:
        event = FlexFeesHandoffEvent.objects.get(
            payment_link=link,
            idempotency_key_digest=key_digest,
        )
        return FlexFeesHandoffResult(event=event, created=False)
    return FlexFeesHandoffResult(event=event, created=True)
