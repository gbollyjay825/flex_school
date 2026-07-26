# ruff: noqa: S101

from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APIClient

from apps.academics.models import Student
from apps.billing.models import Invoice, PublicPaymentLink
from apps.communications.models import MessageTemplate
from apps.core.management.commands.seed_e2e import (
    ADMIN_SUPER_SUBJECT,
    ADMIN_SUPPORT_SUBJECT,
    INVOICE_ID,
    MESSAGE_TEMPLATE_ID,
    OWNER_SUBJECT,
    PUBLIC_PAYMENT_TOKEN,
    SCHOOL_ID,
    STUDENT_ID,
)
from apps.identity.models import School, User
from apps.rbac.models import RoleAssignment, RoleCode

pytestmark = pytest.mark.django_db


def test_seed_e2e_is_idempotent_and_authenticates_against_persisted_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLEXSCHOOLS_E2E_ALLOW_POSTGRES", "1")
    manifest = tmp_path / "seed.json"

    call_command("seed_e2e", manifest=str(manifest))
    call_command("seed_e2e", manifest=str(manifest))

    assert School.objects.filter(id=SCHOOL_ID).count() == 1
    assert User.objects.filter(auth0_subject=OWNER_SUBJECT).count() == 1
    assert User.objects.filter(auth0_subject=ADMIN_SUPER_SUBJECT).count() == 1
    assert User.objects.filter(auth0_subject=ADMIN_SUPPORT_SUBJECT).count() == 1
    assert Student.objects.filter(school_id=SCHOOL_ID).count() == 1
    assert Invoice.objects.filter(id=INVOICE_ID, balance_kobo=25_000_000).count() == 1
    assert PublicPaymentLink.objects.filter(invoice_id=INVOICE_ID).count() == 1
    assert (
        RoleAssignment.objects.filter(
            school_id=SCHOOL_ID,
            role__code=RoleCode.SCHOOL_OWNER,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert (
        RoleAssignment.objects.filter(
            user__auth0_subject=ADMIN_SUPER_SUBJECT,
            role__code=RoleCode.PLATFORM_SUPER_ADMIN,
            school__isnull=True,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert (
        RoleAssignment.objects.filter(
            user__auth0_subject=ADMIN_SUPPORT_SUBJECT,
            role__code=RoleCode.SUPPORT_ADMIN,
            school__isnull=True,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert json.loads(manifest.read_text()) == {
        "admin_super_subject": ADMIN_SUPER_SUBJECT,
        "admin_support_subject": ADMIN_SUPPORT_SUBJECT,
        "api_subject": OWNER_SUBJECT,
        "invoice_id": str(INVOICE_ID),
        "public_payment_token": PUBLIC_PAYMENT_TOKEN,
        "read_only_subject": "auth0|portal-e2e-read-only",
        "school_id": str(SCHOOL_ID),
    }

    client = APIClient()
    client.credentials(HTTP_X_TEST_AUTH0_SUBJECT=OWNER_SUBJECT)
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["memberships"][0]["school"]["id"] == str(SCHOOL_ID)
    assert "school_owner" in response.json()["memberships"][0]["role_codes"]
    template = MessageTemplate.objects.get(id=MESSAGE_TEMPLATE_ID)
    assert template.variable_names == ["recipient_name", "student_name"]
    assert "{{recipient_name}}" in template.body_text
    assert "{{guardian_name}}" not in template.body_text
    message_job = client.post(
        f"/api/v1/schools/{SCHOOL_ID}/message-jobs",
        {
            "template_id": str(MESSAGE_TEMPLATE_ID),
            "name": "Seed contract verification",
            "audience_kind": "student_guardians",
            "target_id": str(STUDENT_ID),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="seed-contract-message-job",
    )
    assert message_job.status_code == 201, message_job.content
    assert message_job.json()["total_recipients"] == 1
    assert message_job.json()["audience_kind"] == "student_guardians"

    client.credentials(HTTP_X_TEST_AUTH0_SUBJECT=ADMIN_SUPER_SUBJECT)
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["platform"]["role_codes"] == ["platform_super_admin"]
    assert "platform.schools.manage" in response.json()["platform"]["permission_codes"]

    client.credentials(HTTP_X_TEST_AUTH0_SUBJECT=ADMIN_SUPPORT_SUBJECT)
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["platform"]["role_codes"] == ["support_admin"]
    assert "platform.schools.read" in response.json()["platform"]["permission_codes"]
    assert "platform.schools.manage" not in response.json()["platform"]["permission_codes"]

    response = client.post(
        f"/api/v1/schools/{SCHOOL_ID}/suspend",
        {"reason": "E2E support must remain read-only"},
        format="json",
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"
    assert School.objects.get(id=SCHOOL_ID).status == "active"


def test_seed_e2e_refuses_non_test_environments() -> None:
    with override_settings(ENVIRONMENT="production"):
        with pytest.raises(CommandError, match="restricted"):
            call_command("seed_e2e")


def test_seed_e2e_refuses_when_authentication_bypass_is_disabled() -> None:
    with override_settings(AUTH_TEST_BYPASS_ENABLED=False):
        with pytest.raises(CommandError, match="authentication bypass"):
            call_command("seed_e2e")
