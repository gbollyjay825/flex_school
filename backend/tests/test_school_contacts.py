from __future__ import annotations

from urllib.parse import urlencode

import pytest
from django.db import IntegrityError, transaction
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.identity.models import SchoolContact, User
from apps.rbac.models import AuditEvent, RoleCode
from tests.conftest import (
    assign_role,
    authenticate,
    create_membership,
    create_school,
    create_user,
)

pytestmark = pytest.mark.django_db


def test_platform_admin_manages_normalized_paginated_and_audited_contacts(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="contact-admin")
    authenticate(api_client, platform_admin)
    base_url = f"/api/v1/schools/{school.id}/contacts"

    first = api_client.post(
        base_url,
        {
            "name": "  Ada   Obi  ",
            "email": " ADA.OBI@EXAMPLE.COM ",
            "phone": "0801 234 5678",
            "job_title": "  Head   Teacher ",
            "is_primary": True,
            "reason": "Initial onboarding contact",
        },
        format="json",
    )
    assert first.status_code == 201, first.content
    assert first.json() == {
        "id": first.json()["id"],
        "school_id": str(school.id),
        "name": "Ada Obi",
        "email": "ada.obi@example.com",
        "phone": "+2348012345678",
        "job_title": "Head Teacher",
        "is_primary": True,
        "is_archived": False,
        "archived_at": None,
        "archive_reason": "",
        "created_at": first.json()["created_at"],
        "updated_at": first.json()["updated_at"],
    }

    second = api_client.post(
        base_url,
        {
            "name": "Bola Cole",
            "email": "bola@example.com",
            "phone": "",
            "job_title": "Proprietor",
            "is_primary": True,
            "reason": "Ownership contact supersedes the initial contact",
        },
        format="json",
    )
    assert second.status_code == 201, second.content
    first_contact = SchoolContact.objects.get(id=first.json()["id"])
    assert first_contact.is_primary is False

    page_one = api_client.get(f"{base_url}?{urlencode({'page_size': 1})}")
    assert page_one.status_code == 200
    assert len(page_one.json()["items"]) == 1
    assert page_one.json()["has_more"] is True
    page_two = api_client.get(
        f"{base_url}?{urlencode({'page_size': 1, 'cursor': page_one.json()['next_cursor']})}"
    )
    assert page_two.status_code == 200
    assert len(page_two.json()["items"]) == 1

    updated = api_client.patch(
        f"{base_url}/{second.json()['id']}",
        {
            "email": "owner@example.com",
            "job_title": "School Proprietor",
            "reason": "Corrected after onboarding verification",
        },
        format="json",
    )
    assert updated.status_code == 200, updated.content
    assert updated.json()["email"] == "owner@example.com"
    assert updated.json()["job_title"] == "School Proprietor"

    archived = api_client.post(
        f"{base_url}/{second.json()['id']}/archive",
        {
            "reason": "Contact left the school",
        },
        format="json",
    )
    assert archived.status_code == 200, archived.content
    assert archived.json()["is_archived"] is True
    assert archived.json()["is_primary"] is False
    assert archived.json()["archive_reason"] == "Contact left the school"

    active = api_client.get(base_url)
    assert [item["id"] for item in active.json()["items"]] == [first.json()["id"]]
    history = api_client.get(f"{base_url}?include_archived=true&q=owner")
    assert [item["id"] for item in history.json()["items"]] == [second.json()["id"]]

    actions = list(
        AuditEvent.objects.filter(target_type="school_contact")
        .order_by("created_at", "id")
        .values_list("action", flat=True)
    )
    assert actions == [
        "school_contact.created",
        "school_contact.primary.unset",
        "school_contact.created",
        "school_contact.updated",
        "school_contact.archived",
    ]


def test_school_owner_can_manage_while_read_only_roles_cannot_mutate(
    api_client: APIClient,
) -> None:
    school = create_school(slug="contact-permissions")
    owner = create_user(email="owner@contacts.invalid", subject="auth0|contact-owner")
    create_membership(user=owner, school=school)
    assign_role(user=owner, role_code=RoleCode.SCHOOL_OWNER, school=school)
    authenticate(api_client, owner)
    base_url = f"/api/v1/schools/{school.id}/contacts"

    created = api_client.post(
        base_url,
        {
            "name": "Owner Contact",
            "email": "owner.contact@example.com",
            "reason": "School owner added the contact",
        },
        format="json",
    )
    assert created.status_code == 201, created.content

    teacher = create_user(email="teacher@contacts.invalid", subject="auth0|contact-teacher")
    create_membership(user=teacher, school=school)
    assign_role(user=teacher, role_code=RoleCode.TEACHER, school=school)
    authenticate(api_client, teacher)
    assert api_client.get(base_url).status_code == 200
    denied = api_client.patch(
        f"{base_url}/{created.json()['id']}",
        {
            "name": "Unapproved Change",
            "reason": "Teacher should not manage contacts",
        },
        format="json",
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["details"]["required_permissions"] == [
        "platform.schools.manage",
        "school.profile.manage",
    ]


def test_platform_support_can_read_contacts_but_cannot_mutate(
    api_client: APIClient,
) -> None:
    school = create_school(slug="contact-platform-support")
    SchoolContact.objects.create(
        school=school,
        name="Support Visible",
        email="support-visible@example.com",
    )
    support = create_user(
        email="support@contacts.invalid",
        subject="auth0|contact-support",
    )
    assign_role(user=support, role_code=RoleCode.SUPPORT_ADMIN)
    authenticate(api_client, support)
    base_url = f"/api/v1/schools/{school.id}/contacts"

    assert api_client.get(base_url).status_code == 200
    denied = api_client.post(
        base_url,
        {
            "name": "Support Mutation",
            "email": "support-mutation@example.com",
            "reason": "Support must remain read only",
        },
        format="json",
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "permission_denied"


def test_setting_primary_through_patch_atomically_reassigns_the_contact(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="contact-primary-patch")
    first = SchoolContact.objects.create(
        school=school,
        name="First Contact",
        email="first-contact@example.com",
        is_primary=True,
    )
    second = SchoolContact.objects.create(
        school=school,
        name="Second Contact",
        email="second-contact@example.com",
    )
    authenticate(api_client, platform_admin)

    response = api_client.patch(
        f"/api/v1/schools/{school.id}/contacts/{second.id}",
        {
            "is_primary": True,
            "reason": "School ownership contact changed",
        },
        format="json",
    )

    assert response.status_code == 200, response.content
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.is_primary is False
    assert second.is_primary is True
    assert list(
        AuditEvent.objects.filter(target_type="school_contact")
        .order_by("created_at", "id")
        .values_list("action", flat=True)
    ) == [
        "school_contact.primary.unset",
        "school_contact.updated",
    ]


def test_contact_access_is_scoped_to_the_school_in_the_url(api_client: APIClient) -> None:
    actor = create_user(email="scoped@contacts.invalid", subject="auth0|contact-scoped")
    school_a = create_school(slug="contact-scope-a")
    school_b = create_school(slug="contact-scope-b")
    create_membership(user=actor, school=school_a)
    assign_role(user=actor, role_code=RoleCode.SCHOOL_OWNER, school=school_a)
    contact_b = SchoolContact.objects.create(
        school=school_b,
        name="Other School",
        email="other@example.com",
    )
    authenticate(api_client, actor)

    cross_tenant_school = api_client.get(f"/api/v1/schools/{school_b.id}/contacts")
    assert cross_tenant_school.status_code == 403

    cross_tenant_identifier = api_client.get(
        f"/api/v1/schools/{school_a.id}/contacts/{contact_b.id}"
    )
    assert cross_tenant_identifier.status_code == 404


def test_contact_validation_and_archive_conflicts_are_explicit(
    api_client: APIClient,
    platform_admin: User,
) -> None:
    school = create_school(slug="contact-validation")
    authenticate(api_client, platform_admin)
    base_url = f"/api/v1/schools/{school.id}/contacts"

    missing_channel = api_client.post(
        base_url,
        {
            "name": "No Channel",
            "email": "",
            "phone": "",
            "reason": "Attempted onboarding contact",
        },
        format="json",
    )
    assert missing_channel.status_code == 422
    assert "contact" in missing_channel.json()["error"]["details"]

    invalid_phone = api_client.post(
        base_url,
        {
            "name": "Invalid Phone",
            "phone": "123",
            "reason": "Attempted onboarding contact",
        },
        format="json",
    )
    assert invalid_phone.status_code == 422
    assert invalid_phone.json()["error"]["details"]["phone"][0]["code"] == "invalid"

    created = api_client.post(
        base_url,
        {
            "name": "Archived Contact",
            "email": "archived@example.com",
            "reason": "Validated onboarding contact",
        },
        format="json",
    )
    contact_url = f"{base_url}/{created.json()['id']}"
    assert (
        api_client.post(
            f"{contact_url}/archive",
            {"reason": "Contact record is obsolete"},
            format="json",
        ).status_code
        == 200
    )
    repeated = api_client.post(
        f"{contact_url}/archive",
        {"reason": "Repeated archive request"},
        format="json",
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "school_contact_archived"
    edit = api_client.patch(
        contact_url,
        {
            "name": "Edited Archived Contact",
            "reason": "This edit must be rejected",
        },
        format="json",
    )
    assert edit.status_code == 409
    assert edit.json()["error"]["code"] == "school_contact_archived"


def test_database_enforces_one_active_primary_contact_per_school() -> None:
    school = create_school(slug="contact-primary-constraint")
    SchoolContact.objects.create(
        school=school,
        name="First Primary",
        email="first@example.com",
        is_primary=True,
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            SchoolContact.objects.create(
                school=school,
                name="Second Primary",
                email="second@example.com",
                is_primary=True,
            )

    SchoolContact.objects.filter(name="First Primary").update(
        archived_at=school.created_at,
    )
    SchoolContact.objects.create(
        school=school,
        name="Replacement Primary",
        email="replacement@example.com",
        is_primary=True,
    )


def test_school_contact_openapi_documents_cursor_history_and_mutations() -> None:
    schema = SchemaGenerator().get_schema(request=None, public=True)
    collection = schema["paths"]["/api/v1/schools/{school_id}/contacts"]
    detail = schema["paths"]["/api/v1/schools/{school_id}/contacts/{contact_id}"]
    archive = schema["paths"]["/api/v1/schools/{school_id}/contacts/{contact_id}/archive"]

    assert collection["get"]["operationId"] == "school_contacts_list"
    assert {
        parameter["name"]
        for parameter in collection["get"]["parameters"]
        if parameter["in"] == "query"
    } == {"cursor", "page_size", "q", "include_archived"}
    assert collection["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SchoolContactPage"
    }
    assert collection["post"]["operationId"] == "school_contacts_create"
    assert detail["get"]["operationId"] == "school_contacts_retrieve"
    assert detail["patch"]["operationId"] == "school_contacts_update"
    assert archive["post"]["operationId"] == "school_contacts_archive"
    assert schema["components"]["schemas"]["SchoolContactArchiveRequest"]["required"] == ["reason"]
