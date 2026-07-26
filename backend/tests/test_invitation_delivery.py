from __future__ import annotations

from datetime import timedelta
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection, transaction
from django.test import override_settings
from django.utils import timezone
from psycopg import sql
from rest_framework.test import APIClient

from apps.identity.checks import identity_invitation_portal_check
from apps.identity.invitation_delivery import send_invitation_delivery
from apps.identity.invitations import token_for
from apps.identity.models import (
    Invitation,
    InvitationDeliveryRequest,
    InvitationDeliveryStatus,
    Membership,
    MembershipStatus,
    User,
    UserStatus,
)
from apps.identity.topics import INVITATION_DELIVERY_TOPIC
from apps.jobs.models import DeadLetterRecord, OutboxEvent, OutboxStatus
from apps.jobs.providers.base import ProviderRequestError
from apps.jobs.providers.resend import ResendAdapter
from apps.jobs.services import process_outbox_event
from apps.rbac.models import AuditEvent
from apps.rbac.services import effective_membership_access
from tests.conftest import authenticate, create_school
from tests.postgresql_roles import apply_runtime_role_grants

pytestmark = pytest.mark.django_db


class RecordingResend:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def send_email(self, **values: Any) -> dict[str, str]:
        self.calls.append(values)
        return {"id": "resend-invitation-001"}


class FailingResend:
    def send_email(self, **values: Any) -> dict[str, str]:
        del values
        raise ProviderRequestError(
            "resend",
            code="network_error",
            message="Resend is temporarily unavailable.",
            retryable=True,
        )


def _create_invitation(
    api_client: APIClient,
    platform_admin: User,
) -> tuple[Invitation, InvitationDeliveryRequest, OutboxEvent]:
    school = create_school(slug="invitation-delivery")
    school.name = "Oak & <River> Academy"
    school.save(update_fields=["name", "updated_at"])
    authenticate(api_client, platform_admin)
    response = api_client.post(
        f"/api/v1/schools/{school.id}/invitations",
        {
            "email": "invited.person@example.invalid",
            "full_name": "Invited Person",
            "role_code": "school_owner",
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    invitation = Invitation.objects.get(id=response.json()["id"])
    delivery = InvitationDeliveryRequest.objects.get(invitation=invitation)
    event = OutboxEvent.objects.get(
        topic=INVITATION_DELIVERY_TOPIC,
        aggregate_id=delivery.id,
    )
    return invitation, delivery, event


def test_create_and_resend_enqueue_privacy_safe_delivery_work(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    invitation, first_delivery, first_event = _create_invitation(
        api_client,
        platform_admin,
    )
    token = token_for(invitation.id)
    assert first_delivery.status == InvitationDeliveryStatus.QUEUED
    assert first_event.queue == "communications"
    assert first_event.school_id == invitation.school_id
    assert first_event.deduplication_key == str(first_delivery.id)
    assert first_event.payload == {
        "school_id": str(invitation.school_id),
        "delivery_request_id": str(first_delivery.id),
    }
    assert invitation.email not in str(first_event.payload)
    assert token not in str(first_event.payload)

    create_response = api_client.get(f"/api/v1/schools/{invitation.school_id}/invitations")
    assert create_response.status_code == 200
    assert token not in create_response.content.decode()
    assert "token_digest" not in create_response.content.decode()

    resend = api_client.post(
        (f"/api/v1/schools/{invitation.school_id}/invitations/{invitation.id}/resend"),
        {"reason": "The recipient requested another invitation email."},
        format="json",
    )
    assert resend.status_code == 202, resend.content
    deliveries = list(
        InvitationDeliveryRequest.objects.filter(invitation=invitation).order_by("created_at")
    )
    assert len(deliveries) == 2
    assert deliveries[1].reason == ("The recipient requested another invitation email.")
    events = OutboxEvent.objects.filter(
        topic=INVITATION_DELIVERY_TOPIC,
        school_id=invitation.school_id,
    )
    assert events.count() == 2
    second_event = events.get(aggregate_id=deliveries[1].id)
    assert second_event.payload == {
        "school_id": str(invitation.school_id),
        "delivery_request_id": str(deliveries[1].id),
    }
    assert token not in str(second_event.payload)


@override_settings(
    FLEXSCHOOLS_PORTAL_BASE_URL="https://portal.test.invalid",
)
def test_delivery_uses_safe_url_and_is_idempotent(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    invitation, delivery, _ = _create_invitation(api_client, platform_admin)
    adapter = RecordingResend()
    sent = send_invitation_delivery(
        school_id=invitation.school_id,
        delivery_request_id=delivery.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )
    repeated = send_invitation_delivery(
        school_id=invitation.school_id,
        delivery_request_id=delivery.id,
        resend_adapter=cast(ResendAdapter, adapter),
    )

    assert sent.id == repeated.id
    assert sent.status == InvitationDeliveryStatus.SENT
    assert sent.attempt_count == 1
    assert sent.provider_message_id == "resend-invitation-001"
    assert sent.sent_at is not None
    assert sent.last_error_code == ""
    assert sent.last_error_detail == ""
    assert len(adapter.calls) == 1
    call = adapter.calls[0]
    assert call["recipients"] == [invitation.email]
    assert call["idempotency_key"] == f"flexschools-invitation-{delivery.id}"
    assert "&lt;River&gt;" in call["html"]
    assert "<River>" not in call["html"]

    html_link_start = call["html"].index('href="') + len('href="')
    html_link_end = call["html"].index('"', html_link_start)
    link = call["html"][html_link_start:html_link_end].replace("&amp;", "&")
    parsed = urlsplit(link)
    assert (parsed.scheme, parsed.netloc, parsed.path) == (
        "https",
        "portal.test.invalid",
        "/auth/invitations/accept",
    )
    assert set(parse_qs(parsed.query)) == {"token"}
    assert parse_qs(parsed.query)["token"] == [token_for(invitation.id)]


def test_registered_handler_retries_then_dead_letters_with_bounded_failure(
    api_client: APIClient,
    platform_admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "apps.identity.invitation_delivery.INVITATION_DELIVERY_MAX_ATTEMPTS",
        2,
    )
    invitation, delivery, event = _create_invitation(api_client, platform_admin)
    assert event.max_attempts == 2
    monkeypatch.setattr(
        "apps.identity.invitation_delivery.ResendAdapter",
        lambda: FailingResend(),
    )

    first = process_outbox_event(event.id)
    assert first.state == OutboxStatus.RETRYING
    delivery.refresh_from_db()
    event.refresh_from_db()
    assert delivery.status == InvitationDeliveryStatus.FAILED
    assert delivery.attempt_count == 1
    assert delivery.last_error_code == "resend_network_error"
    assert delivery.last_error_detail == "Resend is temporarily unavailable."
    assert len(delivery.last_error_detail) <= 500
    assert event.last_error_code == "resend_network_error"

    OutboxEvent.objects.filter(id=event.id).update(available_at=timezone.now())
    second = process_outbox_event(event.id)
    assert second.state == OutboxStatus.DEAD_LETTER
    delivery.refresh_from_db()
    event.refresh_from_db()
    assert delivery.status == InvitationDeliveryStatus.FAILED
    assert delivery.attempt_count == 2
    assert event.attempt_count == 2
    dead_letter = DeadLetterRecord.objects.get(outbox_event_id=event.id)
    assert dead_letter.reason_code == "resend_network_error"
    assert invitation.email not in dead_letter.reason_message
    assert token_for(invitation.id) not in dead_letter.reason_message


@override_settings(
    ENVIRONMENT="production",
    FLEXSCHOOLS_PORTAL_BASE_URL="http://flexschools.ng",
)
def test_production_check_rejects_unsafe_invitation_origin() -> None:
    errors = identity_invitation_portal_check(None)
    assert [error.id for error in errors] == ["identity.E001"]


@override_settings(
    ENVIRONMENT="production",
    FLEXSCHOOLS_PORTAL_BASE_URL="https://flexschools.ng",
)
def test_production_check_accepts_locked_invitation_origin() -> None:
    assert identity_invitation_portal_check(None) == []


@pytest.mark.parametrize("replacement_role", ["school_owner", "bursar"])
def test_expired_reservation_is_revoked_before_safe_reinvitation(
    api_client: APIClient,
    platform_admin: User,
    replacement_role: str,
) -> None:
    invitation, _, _ = _create_invitation(api_client, platform_admin)
    original_assignment = invitation.reservation_assignment
    assert original_assignment is not None
    invitation.expires_at = timezone.now() - timedelta(seconds=1)
    invitation.save(update_fields=["expires_at", "updated_at"])

    authenticate(api_client, platform_admin)
    replacement_response = api_client.post(
        f"/api/v1/schools/{invitation.school_id}/invitations",
        {
            "email": invitation.email,
            "full_name": invitation.full_name,
            "role_code": replacement_role,
        },
        format="json",
    )
    assert replacement_response.status_code == 201, replacement_response.content

    invitation.refresh_from_db()
    original_assignment.refresh_from_db()
    replacement = Invitation.objects.get(id=replacement_response.json()["id"])
    replacement_assignment = replacement.reservation_assignment
    assert replacement_assignment is not None
    assert invitation.status == "expired"
    assert original_assignment.revoked_at is not None
    assert original_assignment.revocation_reason
    assert replacement.reservation_assignment_id != original_assignment.id
    assert replacement_assignment.revoked_at is None
    assert (
        AuditEvent.objects.filter(
            action="role_assignment.reservation_revoked",
            target_id=str(original_assignment.id),
        ).count()
        == 1
    )

    invited_user = User.objects.get(email=invitation.email)
    invited_user.auth0_subject = "auth0|replacement-invite"
    invited_user.save(update_fields=["auth0_subject", "updated_at"])
    authenticate(api_client, invited_user)
    accepted = api_client.post(
        "/api/v1/auth/invitations/accept",
        {"token": token_for(replacement.id)},
        format="json",
    )
    assert accepted.status_code == 200, accepted.content
    membership = Membership.objects.select_related("school", "user").get(
        school_id=invitation.school_id,
        user=invited_user,
    )
    role_codes, _ = effective_membership_access(membership)
    assert role_codes == [replacement_role]


def test_expired_acceptance_commits_lifecycle_revocation_with_error_response(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    invitation, _, _ = _create_invitation(api_client, platform_admin)
    reservation = invitation.reservation_assignment
    assert reservation is not None
    invitation.expires_at = timezone.now() - timedelta(seconds=1)
    invitation.save(update_fields=["expires_at", "updated_at"])
    invited_user = User.objects.get(email=invitation.email)
    invited_user.auth0_subject = "auth0|expired-invitation"
    invited_user.save(update_fields=["auth0_subject", "updated_at"])
    authenticate(api_client, invited_user)

    response = api_client.post(
        "/api/v1/auth/invitations/accept",
        {"token": token_for(invitation.id)},
        format="json",
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invitation_expired"
    invitation.refresh_from_db()
    reservation.refresh_from_db()
    invited_user.refresh_from_db()
    membership = Membership.objects.get(
        school_id=invitation.school_id,
        user=invited_user,
    )
    assert invitation.status == "expired"
    assert reservation.revoked_at is not None
    assert invited_user.status == UserStatus.INVITED
    assert membership.status == MembershipStatus.INVITED
    assert (
        AuditEvent.objects.filter(
            action="role_assignment.reservation_revoked",
            target_id=str(reservation.id),
        ).count()
        == 1
    )


def test_revoked_reservation_cannot_activate_after_another_invite_is_accepted(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    invitation, _, _ = _create_invitation(api_client, platform_admin)
    original_assignment = invitation.reservation_assignment
    assert original_assignment is not None
    revoked = api_client.post(
        (f"/api/v1/schools/{invitation.school_id}/invitations/{invitation.id}/revoke"),
        {"reason": "The original school access request was cancelled."},
        format="json",
    )
    assert revoked.status_code == 200, revoked.content
    original_assignment.refresh_from_db()
    assert original_assignment.revoked_at is not None

    repeated = api_client.post(
        (f"/api/v1/schools/{invitation.school_id}/invitations/{invitation.id}/revoke"),
        {"reason": "A duplicate revocation must not write another audit event."},
        format="json",
    )
    assert repeated.status_code == 409
    assert (
        AuditEvent.objects.filter(
            action="role_assignment.reservation_revoked",
            target_id=str(original_assignment.id),
        ).count()
        == 1
    )

    replacement_response = api_client.post(
        f"/api/v1/schools/{invitation.school_id}/invitations",
        {
            "email": invitation.email,
            "full_name": invitation.full_name,
            "role_code": "bursar",
        },
        format="json",
    )
    assert replacement_response.status_code == 201, replacement_response.content
    replacement = Invitation.objects.get(id=replacement_response.json()["id"])
    invited_user = User.objects.get(email=invitation.email)
    invited_user.auth0_subject = "auth0|post-revocation-invite"
    invited_user.save(update_fields=["auth0_subject", "updated_at"])
    authenticate(api_client, invited_user)
    accepted = api_client.post(
        "/api/v1/auth/invitations/accept",
        {"token": token_for(replacement.id)},
        format="json",
    )
    assert accepted.status_code == 200, accepted.content
    membership = Membership.objects.select_related("school", "user").get(
        school_id=invitation.school_id,
        user=invited_user,
    )
    role_codes, _ = effective_membership_access(membership)
    assert role_codes == ["bursar"]


def test_pending_reservation_never_grants_access(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    invitation, _, _ = _create_invitation(api_client, platform_admin)
    invited_user = User.objects.get(email=invitation.email)
    membership = Membership.objects.get(
        school_id=invitation.school_id,
        user=invited_user,
    )
    invited_user.status = UserStatus.ACTIVE
    invited_user.save(update_fields=["status", "updated_at"])
    membership.status = MembershipStatus.ACTIVE
    membership.save(update_fields=["status", "updated_at"])
    membership = Membership.objects.select_related("school", "user").get(id=membership.id)

    assert effective_membership_access(membership) == ([], [])
    authenticate(api_client, platform_admin)
    directory = api_client.get(f"/api/v1/admin/memberships?user_id={invited_user.id}")
    assert directory.status_code == 200
    assert directory.json()["items"][0]["role_codes"] == []
    assignments = api_client.get(f"/api/v1/admin/role-assignments?user_id={invited_user.id}")
    assert assignments.status_code == 200
    assert assignments.json()["items"] == []
    history = api_client.get(
        f"/api/v1/admin/role-assignments?user_id={invited_user.id}&include_revoked=true"
    )
    assert history.status_code == 200
    assert [item["id"] for item in history.json()["items"]] == [
        str(invitation.reservation_assignment_id)
    ]


@pytest.mark.django_db(transaction=True)
def test_invitation_delivery_requests_are_forced_through_school_rls() -> None:
    runtime_role = apply_runtime_role_grants().api
    from apps.core.tenant import set_platform_context

    set_platform_context()
    inviter = User.objects.create_user(
        email="invitation-rls@example.invalid",
        auth0_subject="auth0|invitation-rls",
        full_name="Invitation RLS",
        status=UserStatus.ACTIVE,
    )
    school_a = create_school(slug="invitation-rls-a")
    school_b = create_school(slug="invitation-rls-b")
    invitation_a = Invitation.objects.create(
        school=school_a,
        email="a@example.invalid",
        full_name="A",
        requested_role_code="bursar",
        token_digest="a" * 64,
        invited_by=inviter,
        expires_at=timezone.now() + timedelta(days=1),
    )
    invitation_b = Invitation.objects.create(
        school=school_b,
        email="b@example.invalid",
        full_name="B",
        requested_role_code="bursar",
        token_digest="b" * 64,
        invited_by=inviter,
        expires_at=timezone.now() + timedelta(days=1),
    )
    delivery_a = InvitationDeliveryRequest.objects.create(
        school=school_a,
        invitation=invitation_a,
        requested_by=inviter,
        reason="RLS test A",
    )
    InvitationDeliveryRequest.objects.create(
        school=school_b,
        invitation=invitation_b,
        requested_by=inviter,
        reason="RLS test B",
    )

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(runtime_role)))
        cursor.execute(
            "SELECT set_config('flexschools.school_id', %s, true)",
            [str(school_a.id)],
        )
        cursor.execute("SELECT id FROM identity_invitation_delivery_requests ORDER BY id")
        assert cursor.fetchall() == [(delivery_a.id,)]
