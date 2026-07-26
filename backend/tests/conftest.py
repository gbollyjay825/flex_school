from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.identity.models import (
    Membership,
    MembershipStatus,
    School,
    SchoolStatus,
    User,
    UserStatus,
)
from apps.rbac.models import Role, RoleAssignment, RoleCode
from apps.rbac.services import bootstrap_catalog


@pytest.fixture(autouse=True)
def rbac_catalog(db: object) -> None:
    del db
    bootstrap_catalog()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


def create_user(
    *,
    email: str,
    subject: str,
    full_name: str = "Test User",
    status: str = UserStatus.ACTIVE,
) -> User:
    return User.objects.create_user(
        email=email,
        auth0_subject=subject,
        full_name=full_name,
        status=status,
    )


def create_school(*, slug: str, status: str = SchoolStatus.ACTIVE) -> School:
    return School.objects.create(
        name=f"{slug.replace('-', ' ').title()} School",
        slug=slug,
        contact_email=f"office@{slug}.invalid",
        status=status,
    )


def create_membership(
    *,
    user: User,
    school: School,
    status: str = MembershipStatus.ACTIVE,
) -> Membership:
    return Membership.objects.create(
        user=user,
        school=school,
        status=status,
    )


def assign_role(
    *,
    user: User,
    role_code: str,
    school: School | None = None,
) -> RoleAssignment:
    return RoleAssignment.objects.create(
        user=user,
        role=Role.objects.get(code=role_code),
        school=school,
        assignment_reason="Test setup",
    )


@pytest.fixture
def platform_admin() -> User:
    user = create_user(
        email="admin@example.invalid",
        subject="auth0|platform-admin",
        full_name="Platform Admin",
    )
    assign_role(user=user, role_code=RoleCode.PLATFORM_SUPER_ADMIN)
    return user


def authenticate(client: APIClient, user: User) -> None:
    client.credentials(HTTP_X_TEST_AUTH0_SUBJECT=user.auth0_subject)
