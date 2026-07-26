from __future__ import annotations

from dataclasses import dataclass
from html import escape
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.core.tenant import set_school_context
from apps.identity.invitation_lifecycle import expire_invitation
from apps.identity.invitations import token_for, token_matches
from apps.identity.models import (
    Invitation,
    InvitationDeliveryRequest,
    InvitationDeliveryStatus,
    InvitationStatus,
    School,
    User,
)
from apps.identity.topics import INVITATION_DELIVERY_TOPIC
from apps.jobs.errors import JobError
from apps.jobs.providers.base import (
    ProviderConfigurationError,
    ProviderRequestError,
    production_environment,
    setting,
)
from apps.jobs.providers.resend import ResendAdapter
from apps.jobs.services import enqueue_outbox

INVITATION_ACCEPTANCE_PATH = "/auth/invitations/accept"
INVITATION_DELIVERY_MAX_ATTEMPTS = 12
LOCAL_PORTAL_BASE_URL = "http://localhost:3000"
PRODUCTION_PORTAL_BASE_URL = "https://flexschools.ng"


@dataclass(frozen=True)
class InvitationPortalConfig:
    base_url: str


def invitation_portal_config() -> InvitationPortalConfig:
    raw_url = setting("FLEXSCHOOLS_PORTAL_BASE_URL", LOCAL_PORTAL_BASE_URL)
    try:
        parsed = urlsplit(raw_url)
        port = parsed.port
    except ValueError as exc:
        raise ProviderConfigurationError(
            "invitation",
            "FLEXSCHOOLS_PORTAL_BASE_URL is not a valid URL.",
        ) from exc
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    secure = parsed.scheme == "https" or (
        not production_environment() and loopback and parsed.scheme == "http"
    )
    if (
        not secure
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ProviderConfigurationError(
            "invitation",
            (
                "FLEXSCHOOLS_PORTAL_BASE_URL must be an HTTPS origin without "
                "credentials, path, query, or fragment."
            ),
        )
    if production_environment() and (
        parsed.scheme != "https" or parsed.hostname != "flexschools.ng" or port is not None
    ):
        raise ProviderConfigurationError(
            "invitation",
            f"production must use {PRODUCTION_PORTAL_BASE_URL}.",
        )
    return InvitationPortalConfig(base_url=raw_url.rstrip("/"))


def invitation_acceptance_url(invitation_id: UUID) -> str:
    token = token_for(invitation_id)
    query = urlencode({"token": token})
    return f"{invitation_portal_config().base_url}{INVITATION_ACCEPTANCE_PATH}?{query}"


def create_invitation_delivery_request(
    *,
    invitation: Invitation,
    requested_by: User,
    reason: str,
    request_id: str = "",
) -> InvitationDeliveryRequest:
    clean_reason = reason.strip()[:1000]
    if not clean_reason:
        raise ValueError("An invitation delivery reason is required.")
    delivery = InvitationDeliveryRequest.objects.create(
        school=invitation.school,
        invitation=invitation,
        requested_by=requested_by,
        reason=clean_reason,
    )
    enqueue_outbox(
        topic=INVITATION_DELIVERY_TOPIC,
        deduplication_key=str(delivery.id),
        payload={
            "school_id": str(invitation.school_id),
            "delivery_request_id": str(delivery.id),
        },
        queue="communications",
        school_id=invitation.school_id,
        aggregate_type="invitation_delivery_request",
        aggregate_id=delivery.id,
        headers={"request_id": request_id[:100]} if request_id else None,
        max_attempts=INVITATION_DELIVERY_MAX_ATTEMPTS,
    )
    return delivery


def _delivery_error(
    *,
    code: str,
    message: str,
    retryable: bool = False,
) -> JobError:
    return JobError(code=code, message=message, retryable=retryable)


def _bounded_failure(error: BaseException) -> tuple[str, str]:
    if isinstance(error, JobError):
        return error.code[:100], error.safe_message[:500]
    return (
        "invitation_delivery_failed",
        "The invitation provider request failed unexpectedly.",
    )


def _record_failure(
    *,
    school_id: UUID,
    delivery_request_id: UUID,
    error: BaseException,
) -> None:
    code, detail = _bounded_failure(error)
    with transaction.atomic():
        set_school_context(school_id)
        delivery = (
            InvitationDeliveryRequest.objects.select_for_update()
            .filter(id=delivery_request_id, school_id=school_id)
            .first()
        )
        if delivery is None or delivery.status == InvitationDeliveryStatus.SENT:
            return
        delivery.status = InvitationDeliveryStatus.FAILED
        delivery.last_error_code = code
        delivery.last_error_detail = detail
        delivery.save(
            update_fields=[
                "status",
                "last_error_code",
                "last_error_detail",
                "updated_at",
            ]
        )


def _one_line(value: str, *, maximum: int) -> str:
    return " ".join(value.split())[:maximum]


def _message_content(
    *,
    school: School,
    full_name: str,
    acceptance_url: str,
) -> tuple[str, str, str]:
    school_name = _one_line(school.name, maximum=200)
    recipient_name = _one_line(full_name, maximum=200)
    subject = f"You are invited to join {school_name} on FlexSchools"
    greeting = f"Hello {recipient_name}," if recipient_name else "Hello,"
    text = (
        f"{greeting}\n\n"
        f"{school_name} has invited you to use the FlexSchools school portal.\n\n"
        f"Accept your invitation: {acceptance_url}\n\n"
        "Sign in with the email address that received this invitation. "
        "If you were not expecting it, you can ignore this email."
    )
    html = (
        f"<p>{escape(greeting)}</p>"
        f"<p>{escape(school_name)} has invited you to use the FlexSchools "
        "school portal.</p>"
        f'<p><a href="{escape(acceptance_url, quote=True)}">'
        "Accept your invitation</a></p>"
        "<p>Sign in with the email address that received this invitation. "
        "If you were not expecting it, you can ignore this email.</p>"
    )
    return subject, text, html


def send_invitation_delivery(
    *,
    school_id: UUID,
    delivery_request_id: UUID,
    request_id: str = "",
    resend_adapter: ResendAdapter | None = None,
) -> InvitationDeliveryRequest:
    terminal_error: JobError | None = None
    with transaction.atomic():
        set_school_context(school_id)
        delivery = (
            InvitationDeliveryRequest.objects.select_for_update()
            .select_related(
                "invitation",
                "invitation__invited_by",
                "invitation__school",
            )
            .filter(id=delivery_request_id, school_id=school_id)
            .first()
        )
        if delivery is None:
            raise _delivery_error(
                code="invitation_delivery_not_found",
                message="The invitation delivery request was not found.",
            )
        if delivery.status == InvitationDeliveryStatus.SENT:
            return delivery

        invitation = delivery.invitation
        delivery.attempt_count += 1
        if invitation.status != InvitationStatus.PENDING:
            terminal_error = _delivery_error(
                code="invitation_not_pending",
                message="The invitation is no longer pending.",
            )
        elif invitation.expires_at <= timezone.now():
            expire_invitation(
                invitation=invitation,
                actor=None,
                reason="Invitation expired before provider delivery.",
                request_id=request_id[:100],
                ip_address=None,
            )
            terminal_error = _delivery_error(
                code="invitation_expired",
                message="The invitation expired before it could be delivered.",
            )
        else:
            generated_token = token_for(invitation.id)
            if not token_matches(invitation, generated_token):
                terminal_error = _delivery_error(
                    code="invitation_token_unavailable",
                    message="The invitation token can no longer be generated safely.",
                )

        if terminal_error is not None:
            failure_code, failure_detail = _bounded_failure(terminal_error)
            delivery.status = InvitationDeliveryStatus.FAILED
            delivery.last_error_code = failure_code
            delivery.last_error_detail = failure_detail
        else:
            delivery.status = InvitationDeliveryStatus.PROCESSING
            delivery.last_error_code = ""
            delivery.last_error_detail = ""
        delivery.save(
            update_fields=[
                "status",
                "attempt_count",
                "last_error_code",
                "last_error_detail",
                "updated_at",
            ]
        )
        recipient = invitation.email
        full_name = invitation.full_name
        school = invitation.school
        invitation_id = invitation.id

    if terminal_error is not None:
        raise terminal_error

    try:
        acceptance_url = invitation_acceptance_url(invitation_id)
        subject, text, html = _message_content(
            school=school,
            full_name=full_name,
            acceptance_url=acceptance_url,
        )
        response = (resend_adapter or ResendAdapter()).send_email(
            recipients=[recipient],
            subject=subject,
            text=text,
            html=html,
            idempotency_key=f"flexschools-invitation-{delivery_request_id}",
        )
        provider_message_id = response.get("id")
        if (
            not isinstance(provider_message_id, str)
            or not provider_message_id.strip()
            or len(provider_message_id) > 255
        ):
            raise ProviderRequestError(
                "resend",
                code="invalid_response",
                message="Resend returned an invalid invitation delivery response.",
                retryable=True,
            )
    except Exception as exc:
        _record_failure(
            school_id=school_id,
            delivery_request_id=delivery_request_id,
            error=exc,
        )
        raise

    with transaction.atomic():
        set_school_context(school_id)
        delivery = InvitationDeliveryRequest.objects.select_for_update().get(
            id=delivery_request_id,
            school_id=school_id,
        )
        if delivery.status == InvitationDeliveryStatus.SENT:
            return delivery
        delivery.status = InvitationDeliveryStatus.SENT
        delivery.provider_message_id = provider_message_id
        delivery.last_error_code = ""
        delivery.last_error_detail = ""
        delivery.sent_at = timezone.now()
        delivery.save(
            update_fields=[
                "status",
                "provider_message_id",
                "last_error_code",
                "last_error_detail",
                "sent_at",
                "updated_at",
            ]
        )
    return delivery
