from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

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
from apps.rbac.models import Role, RoleAssignment
from apps.rbac.services import bootstrap_catalog


@pytest.fixture(autouse=True)
def rbac_catalog(db: object) -> None:
    del db
    bootstrap_catalog()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def user_factory() -> Callable[..., User]:
    def create(
        email: str,
        *,
        subject: str | None = None,
        full_name: str = "Test User",
    ) -> User:
        return User.objects.create_user(
            email=email,
            auth0_subject=subject or f"auth0|{email}",
            full_name=full_name,
            status=UserStatus.ACTIVE,
        )

    return create


@pytest.fixture
def school_factory() -> Callable[[str], School]:
    def create(slug: str) -> School:
        return School.objects.create(
            name=f"{slug.title()} School",
            slug=slug,
            status=SchoolStatus.ACTIVE,
        )

    return create


@pytest.fixture
def grant_school_role() -> Callable[[User, School, str], None]:
    def grant(user: User, school: School, role_code: str) -> None:
        Membership.objects.create(
            user=user,
            school=school,
            status=MembershipStatus.ACTIVE,
        )
        RoleAssignment.objects.create(
            user=user,
            school=school,
            role=Role.objects.get(code=role_code),
            assignment_reason="Academic test setup",
        )

    return grant


def authenticate(client: APIClient, user: User, school_id: UUID) -> None:
    client.credentials(
        HTTP_X_TEST_AUTH0_SUBJECT=user.auth0_subject,
        HTTP_X_SCHOOL_ID=str(school_id),
    )
