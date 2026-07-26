from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from apps.identity.invitations import token_for
from apps.identity.models import (
    Invitation,
    InvitationDeliveryRequest,
    Membership,
    MembershipStatus,
    SchoolStatus,
    SettlementReadiness,
    User,
    UserStatus,
)
from apps.rbac.models import AuditEvent, RoleAssignment, RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)

pytestmark = pytest.mark.django_db


def test_bootstrap_rbac_creates_one_audited_initial_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL", "release@flexschools.ng")
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT",
        "auth0|release-bootstrap",
    )
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME",
        "Release Bootstrap Owner",
    )

    call_command("bootstrap_rbac", with_admin=True, verbosity=0)
    call_command("bootstrap_rbac", with_admin=True, verbosity=0)

    user = User.objects.get(email="release@flexschools.ng")
    assignment = RoleAssignment.objects.get(
        user=user,
        role__code=RoleCode.PLATFORM_SUPER_ADMIN,
        school__isnull=True,
        revoked_at__isnull=True,
    )
    assert assignment.assigned_by == user
    assert (
        AuditEvent.objects.filter(
            action="platform.bootstrap.completed",
            target_id=str(assignment.id),
        ).count()
        == 1
    )


def test_bootstrap_rbac_refuses_to_rebind_an_existing_auth0_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = create_user(
        email="existing@flexschools.ng",
        subject="auth0|protected-subject",
    )
    monkeypatch.setenv("FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL", "attacker@flexschools.ng")
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT",
        original.auth0_subject or "",
    )
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME",
        "Different Identity",
    )

    with pytest.raises(CommandError, match="already linked"):
        call_command("bootstrap_rbac", with_admin=True, verbosity=0)

    original.refresh_from_db()
    assert original.email == "existing@flexschools.ng"
    assert not User.objects.filter(email="attacker@flexschools.ng").exists()


def test_auth_me_exact_frozen_shape_and_immediate_membership_revocation(
    api_client: APIClient,
) -> None:
    user = create_user(
        email="owner@example.invalid",
        subject="auth0|owner",
        full_name="School Owner",
    )
    school = create_school(slug="greenfield")
    membership = create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.SCHOOL_OWNER, school=school)
    authenticate(api_client, user)

    response = api_client.get("/api/v1/auth/me")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"user", "platform", "memberships"}
    assert body["user"] == {
        "id": str(user.id),
        "email": user.email,
        "full_name": "School Owner",
        "status": "active",
    }
    assert body["platform"] == {"role_codes": [], "permission_codes": []}
    assert body["memberships"][0]["school"] == {
        "id": str(school.id),
        "name": school.name,
        "slug": school.slug,
        "status": "active",
    }
    assert body["memberships"][0]["role_codes"] == ["school_owner"]
    assert "school.profile.read" in body["memberships"][0]["permission_codes"]

    membership.status = MembershipStatus.SUSPENDED
    membership.save(update_fields=["status", "updated_at"])
    revoked_context = api_client.get("/api/v1/auth/me").json()
    assert revoked_context["memberships"][0]["role_codes"] == []
    assert revoked_context["memberships"][0]["permission_codes"] == []


def test_suspended_user_is_rejected_on_next_request(api_client: APIClient) -> None:
    user = create_user(email="person@example.invalid", subject="auth0|person")
    authenticate(api_client, user)
    assert api_client.get("/api/v1/auth/me").status_code == 200
    user.status = UserStatus.SUSPENDED
    user.save(update_fields=["status", "updated_at"])
    response = api_client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_cross_tenant_access_is_denied(api_client: APIClient) -> None:
    actor = create_user(email="school-admin@example.invalid", subject="auth0|school-admin")
    school_a = create_school(slug="school-a")
    school_b = create_school(slug="school-b")
    create_membership(user=actor, school=school_a)
    assign_role(user=actor, role_code=RoleCode.SCHOOL_ADMIN, school=school_a)
    authenticate(api_client, actor)

    allowed = api_client.get(f"/api/v1/schools/{school_a.id}")
    denied = api_client.get(f"/api/v1/schools/{school_b.id}")
    assert allowed.status_code == 200
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "permission_denied"


def test_school_membership_directory_searches_server_side(
    api_client: APIClient,
) -> None:
    owner = create_user(
        email="owner-memberships@example.invalid",
        subject="auth0|owner-memberships",
    )
    teacher = create_user(
        email="teacher-search@example.invalid",
        subject="auth0|teacher-search",
        full_name="Searchable Teacher",
    )
    bursar = create_user(
        email="bursar-other@example.invalid",
        subject="auth0|bursar-other",
        full_name="Other Bursar",
    )
    school = create_school(slug="membership-search")
    create_membership(user=owner, school=school)
    teacher_membership = create_membership(user=teacher, school=school)
    teacher_membership.title = "Form tutor"
    teacher_membership.save(update_fields=["title", "updated_at"])
    bursar_membership = create_membership(user=bursar, school=school)
    bursar_membership.title = "Accounts"
    bursar_membership.save(update_fields=["title", "updated_at"])
    assign_role(user=owner, role_code=RoleCode.SCHOOL_OWNER, school=school)
    authenticate(api_client, owner)

    response = api_client.get(
        f"/api/v1/schools/{school.id}/memberships",
        {"q": "form tutor"},
    )

    assert response.status_code == 200
    assert [item["user"]["id"] for item in response.json()["items"]] == [str(teacher.id)]


def test_school_directory_requires_active_membership_and_effective_profile_access(
    api_client: APIClient,
) -> None:
    user = create_user(
        email="directory-scope@example.invalid",
        subject="auth0|directory-scope",
    )
    visible_school = create_school(slug="directory-visible")
    suspended_school = create_school(slug="directory-suspended")
    invited_school = create_school(slug="directory-invited")
    missing_role_school = create_school(slug="directory-no-role")
    create_membership(user=user, school=visible_school)
    create_membership(
        user=user,
        school=suspended_school,
        status=MembershipStatus.SUSPENDED,
    )
    create_membership(
        user=user,
        school=invited_school,
        status=MembershipStatus.INVITED,
    )
    create_membership(user=user, school=missing_role_school)
    assign_role(user=user, role_code=RoleCode.PARENT, school=visible_school)
    assign_role(user=user, role_code=RoleCode.PARENT, school=suspended_school)
    assign_role(user=user, role_code=RoleCode.PARENT, school=invited_school)
    authenticate(api_client, user)

    response = api_client.get("/api/v1/schools")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [str(visible_school.id)]


def test_platform_admin_role_assignment_revocation_and_audit(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="lagos-academy")
    target = create_user(email="bursar@example.invalid", subject="auth0|bursar")
    create_membership(user=target, school=school)
    authenticate(api_client, platform_admin)

    assigned = api_client.post(
        "/api/v1/admin/role-assignments",
        {
            "user_id": str(target.id),
            "role_code": "bursar",
            "school_id": str(school.id),
            "reason": "Approved by the school owner",
        },
        format="json",
    )
    assert assigned.status_code == 201, assigned.content
    assignment_id = assigned.json()["id"]

    revoked = api_client.post(
        f"/api/v1/admin/role-assignments/{assignment_id}/revoke",
        {"reason": "Employment ended"},
        format="json",
    )
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    assert list(
        AuditEvent.objects.filter(target_id=assignment_id).values_list("action", flat=True)
    ) == ["role_assignment.revoked", "role_assignment.created"]


def test_final_platform_super_admin_cannot_be_revoked(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    authenticate(api_client, platform_admin)
    assignment = RoleAssignment.objects.get(
        user=platform_admin,
        role__code=RoleCode.PLATFORM_SUPER_ADMIN,
        revoked_at__isnull=True,
    )
    response = api_client.post(
        f"/api/v1/admin/role-assignments/{assignment.id}/revoke",
        {"reason": "Would lock out the platform"},
        format="json",
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "final_super_admin"


def test_invitation_acceptance_activates_reserved_access(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="inviting-school")
    authenticate(api_client, platform_admin)
    invited = api_client.post(
        f"/api/v1/schools/{school.id}/invitations",
        {
            "email": "new-owner@example.invalid",
            "full_name": "New Owner",
            "role_code": "school_owner",
        },
        format="json",
    )
    assert invited.status_code == 201, invited.content
    invitation = Invitation.objects.get(id=invited.json()["id"])
    delivery = InvitationDeliveryRequest.objects.get(invitation=invitation)
    assert delivery.status == "queued"
    assert delivery.reason == "Initial invitation"
    user = User.objects.get(email=invitation.email)
    user.auth0_subject = "auth0|new-owner"
    user.save(update_fields=["auth0_subject", "updated_at"])
    authenticate(api_client, user)

    accepted = api_client.post(
        "/api/v1/auth/invitations/accept",
        {"token": token_for(invitation.id)},
        format="json",
    )
    assert accepted.status_code == 200, accepted.content
    user.refresh_from_db()
    membership = Membership.objects.get(user=user, school=school)
    assert user.status == UserStatus.ACTIVE
    assert membership.status == MembershipStatus.ACTIVE
    assert RoleAssignment.objects.filter(
        user=user,
        school=school,
        role__code=RoleCode.SCHOOL_OWNER,
        revoked_at__isnull=True,
    ).exists()


def test_school_suspension_removes_school_role_effect(api_client: APIClient) -> None:
    user = create_user(email="accountant@example.invalid", subject="auth0|accountant")
    school = create_school(slug="finance-school")
    create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.ACCOUNTANT, school=school)
    authenticate(api_client, user)
    assert api_client.get(f"/api/v1/schools/{school.id}").status_code == 200
    school.status = SchoolStatus.SUSPENDED
    school.save(update_fields=["status", "updated_at"])
    assert api_client.get(f"/api/v1/schools/{school.id}").status_code == 403


def test_school_activation_requires_provider_backed_payment_account(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="activation-school", status=SchoolStatus.ONBOARDING)
    school.onboarding_completed_at = school.created_at
    school.settlement_readiness = SettlementReadiness.READY
    school.save(
        update_fields=[
            "onboarding_completed_at",
            "settlement_readiness",
            "updated_at",
        ]
    )
    authenticate(api_client, platform_admin)

    detail = api_client.get(f"/api/v1/schools/{school.id}")
    assert detail.status_code == 200
    assert detail.json()["payment_account_ready"] is False
    assert "payment_subaccount_reference" not in detail.json()

    blocked = api_client.post(
        f"/api/v1/schools/{school.id}/activate",
        {"reason": "Onboarding review completed"},
        format="json",
    )
    assert blocked.status_code == 422
    assert blocked.json()["error"]["details"]["missing"] == ["payment_account_ready"]

    school.payment_subaccount_reference = "ACCT_provider_reference"
    school.save(update_fields=["payment_subaccount_reference", "updated_at"])
    activated = api_client.post(
        f"/api/v1/schools/{school.id}/activate",
        {"reason": "Payment account verified"},
        format="json",
    )
    assert activated.status_code == 200
    assert activated.json()["payment_account_ready"] is True
    assert "payment_subaccount_reference" not in activated.json()

    suspended = api_client.post(
        f"/api/v1/schools/{school.id}/suspend",
        {"reason": "Temporary compliance review"},
        format="json",
    )
    assert suspended.status_code == 200
    school.payment_subaccount_reference = ""
    school.save(update_fields=["payment_subaccount_reference", "updated_at"])
    reactivation = api_client.post(
        f"/api/v1/schools/{school.id}/reactivate",
        {"reason": "Compliance review completed"},
        format="json",
    )
    assert reactivation.status_code == 422
    assert "payment_account_ready" in reactivation.json()["error"]["details"]


def test_school_provider_state_is_read_only_outside_payment_account_api(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="provider-state-school", status=SchoolStatus.DRAFT)
    authenticate(api_client, platform_admin)

    profile_update = api_client.patch(
        f"/api/v1/schools/{school.id}",
        {"settlement_readiness": "ready"},
        format="json",
    )
    assert profile_update.status_code == 422
    assert profile_update.json()["error"]["code"] == "protected_school_fields"

    onboarding_update = api_client.patch(
        f"/api/v1/schools/{school.id}/onboarding",
        {
            "onboarding_step": "payment_account",
            "completed": False,
            "settlement_readiness": "ready",
        },
        format="json",
    )
    assert onboarding_update.status_code == 422
    assert onboarding_update.json()["error"]["code"] == "provider_derived_field"

    school.refresh_from_db()
    assert school.settlement_readiness == SettlementReadiness.NOT_STARTED


def test_role_catalog_is_read_only_and_cursor_envelope(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    authenticate(api_client, platform_admin)
    roles = api_client.get("/api/v1/admin/roles")
    assert roles.status_code == 200
    assert set(roles.json()) == {"items", "next_cursor", "has_more"}
    assert {role["code"] for role in roles.json()["items"]} == {
        choice for choice, _ in RoleCode.choices
    }

    permissions = api_client.get("/api/v1/admin/permissions")
    assert permissions.status_code == 200
    assert set(permissions.json()) == {"items", "next_cursor", "has_more"}
    assert permissions.json()["items"]

    users = api_client.get("/api/v1/users?page_size=2")
    assert users.status_code == 200
    assert set(users.json()) == {"items", "next_cursor", "has_more"}
    assert users.json()["has_more"] is False
    assert users.json()["items"][0]["last_active_at"] is not None

    unsupported = api_client.post("/api/v1/admin/roles", {}, format="json")
    assert unsupported.status_code == 400
    assert unsupported.json()["error"]["code"] == "method_not_allowed"


def test_admin_membership_directory_is_flat_filtered_and_paginated(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="directory-school")
    user = create_user(email="member@example.invalid", subject="auth0|member")
    membership = create_membership(user=user, school=school)
    assign_role(user=user, role_code=RoleCode.BURSAR, school=school)
    authenticate(api_client, platform_admin)

    response = api_client.get(
        "/api/v1/admin/memberships",
        {
            "school_id": str(school.id),
            "user_id": str(user.id),
            "status": MembershipStatus.ACTIVE,
            "q": "member@example.invalid",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": str(membership.id),
                "user_id": str(user.id),
                "school_id": str(school.id),
                "school": {
                    "id": str(school.id),
                    "name": school.name,
                    "slug": school.slug,
                    "status": school.status,
                },
                "status": MembershipStatus.ACTIVE,
                "role_codes": [RoleCode.BURSAR],
                "created_at": membership.created_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            }
        ],
        "next_cursor": None,
        "has_more": False,
    }

    invalid = api_client.get("/api/v1/admin/memberships", {"status": "unknown"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"


def test_audit_csv_export_neutralises_spreadsheet_formulas(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    authenticate(api_client, platform_admin)
    malicious_request_id = '=HYPERLINK("https://attacker.invalid","open")'
    created = api_client.post(
        "/api/v1/users",
        {
            "email": "csv-safe@example.invalid",
            "full_name": "CSV Safe",
            "status": UserStatus.INVITED,
        },
        format="json",
        HTTP_X_REQUEST_ID=malicious_request_id,
    )
    assert created.status_code == 201

    exported = api_client.get("/api/v1/admin/audit-logs/export")
    assert exported.status_code == 200
    rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8"))))
    created_row = next(row for row in rows if row["action"] == "user.created")
    assert created_row["request_id"] == f"'{malicious_request_id}"


def test_audit_date_range_is_utc_safe_cursor_stable_and_matches_csv(
    api_client: APIClient,
    platform_admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    authenticate(api_client, platform_admin)

    def event_at(
        timestamp: datetime,
        *,
        action: str,
        target_id: str,
        metadata: dict[str, object],
    ) -> AuditEvent:
        with monkeypatch.context() as frozen_time:
            frozen_time.setattr(
                "django.db.models.fields.timezone.now",
                lambda: timestamp,
            )
            event = AuditEvent.objects.create(
                actor_user=platform_admin,
                action=action,
                target_type="release_test",
                target_id=target_id,
                event_metadata=metadata,
                request_id=f"request-{target_id}",
            )
        event.refresh_from_db()
        return event

    outside_before = event_at(
        datetime(2026, 7, 25, 23, 59, 59, tzinfo=UTC),
        action="audit.outside_before",
        target_id="outside-before",
        metadata={},
    )
    first = event_at(
        datetime(2026, 7, 26, 0, 0, tzinfo=UTC),
        action="audit.first",
        target_id="first",
        metadata={"reason": "first event", "nested": {"verified": True}},
    )
    second = event_at(
        datetime(2026, 7, 26, 23, 59, 59, tzinfo=UTC),
        action="audit.second",
        target_id="second",
        metadata={"reason": "second event"},
    )
    outside_after = event_at(
        datetime(2026, 7, 27, 0, 0, tzinfo=UTC),
        action="audit.outside_after",
        target_id="outside-after",
        metadata={},
    )
    filters = {
        "occurred_from": "2026-07-26T01:00:00+01:00",
        "occurred_before": "2026-07-27T01:00:00+01:00",
        "page_size": 1,
    }

    first_page = api_client.get("/api/v1/admin/audit-logs", filters)
    assert first_page.status_code == 200
    assert [item["id"] for item in first_page.json()["items"]] == [str(second.id)]
    assert first_page.json()["has_more"] is True

    second_page = api_client.get(
        "/api/v1/admin/audit-logs",
        {**filters, "cursor": first_page.json()["next_cursor"]},
    )
    assert second_page.status_code == 200
    assert [item["id"] for item in second_page.json()["items"]] == [str(first.id)]
    assert second_page.json()["has_more"] is False

    exported = api_client.get(
        "/api/v1/admin/audit-logs/export",
        {
            "occurred_from": filters["occurred_from"],
            "occurred_before": filters["occurred_before"],
        },
    )
    assert exported.status_code == 200
    rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8"))))
    assert {row["id"] for row in rows} == {str(first.id), str(second.id)}
    assert str(outside_before.id) not in {row["id"] for row in rows}
    assert str(outside_after.id) not in {row["id"] for row in rows}
    first_row = next(row for row in rows if row["id"] == str(first.id))
    assert json.loads(first_row["event_metadata"]) == {
        "nested": {"verified": True},
        "reason": "first event",
    }


@pytest.mark.parametrize(
    ("parameters", "field"),
    [
        ({"occurred_from": "not-a-timestamp"}, "occurred_from"),
        ({"occurred_from": "0000-01-01T00:00:00Z"}, "occurred_from"),
        ({"occurred_from": "2026-07-26T00:00:00"}, "occurred_from"),
        (
            {
                "occurred_from": "2026-07-27T00:00:00Z",
                "occurred_before": "2026-07-26T00:00:00Z",
            },
            "occurred_before",
        ),
    ],
)
def test_audit_date_range_rejects_invalid_or_ambiguous_timestamps(
    api_client: APIClient,
    platform_admin: User,
    parameters: dict[str, str],
    field: str,
) -> None:
    authenticate(api_client, platform_admin)

    response = api_client.get("/api/v1/admin/audit-logs", parameters)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert field in response.json()["error"]["details"]
