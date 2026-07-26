from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from apps.identity.invitation_delivery import send_invitation_delivery
from apps.identity.topics import INVITATION_DELIVERY_TOPIC
from apps.jobs.errors import JobError
from apps.jobs.registry import job_handler


@job_handler(INVITATION_DELIVERY_TOPIC)
def send_invitation_delivery_handler(
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
) -> Mapping[str, Any]:
    try:
        school_id = UUID(str(payload["school_id"]))
        delivery_request_id = UUID(str(payload["delivery_request_id"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise JobError(
            code="invalid_invitation_delivery_payload",
            message="The invitation delivery job payload is invalid.",
            retryable=False,
        ) from exc
    delivery = send_invitation_delivery(
        school_id=school_id,
        delivery_request_id=delivery_request_id,
        request_id=str(headers.get("request_id", "")),
    )
    return {
        "status": delivery.status,
        "provider_id": delivery.provider_message_id,
    }
