from __future__ import annotations

import json
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import override_settings

from apps.billing.models import BillingDocument, Invoice, PublicPaymentLink
from apps.billing.services import generate_invoice_document
from apps.billing.tokens import payment_link_token
from apps.communications.models import AudienceKind, MessageTemplate
from apps.communications.services import create_message_job
from apps.core.errors import ConflictError
from apps.core.management.commands.provision_release_smoke import (
    _reject_bootstrap_admin_overlap,
    load_configuration,
)
from apps.core.tenant import set_platform_context
from apps.identity.models import School, SchoolStatus, User
from apps.payments.models import SchoolPaymentAccount
from apps.rbac.models import AuditEvent, Role, RoleAssignment, RoleCode
from apps.rbac.services import bootstrap_catalog

pytestmark = pytest.mark.django_db

RELEASE_SHA = "a" * 40
SCHOOL_ID = UUID("10000000-0000-4000-8000-000000000001")
OTHER_SCHOOL_ID = UUID("10000000-0000-4000-8000-000000000002")
PARENT_INVOICE_ID = UUID("10000000-0000-4000-8000-000000000003")
UNRELATED_INVOICE_ID = UUID("10000000-0000-4000-8000-000000000004")
BILLING_DOCUMENT_ID = UUID("10000000-0000-4000-8000-000000000005")
MESSAGE_TEMPLATE_ID = UUID("10000000-0000-4000-8000-000000000006")
PAYMENT_LINK_ID = UUID("10000000-0000-4000-8000-000000000007")


def _configuration(path: Path) -> Path:
    path.write_text(
        json.dumps(
            {
                "release_sha": RELEASE_SHA,
                "school_admin_email": "release-admin@flexschools.ng",
                "school_admin_auth0_subject": "auth0|release-school-admin",
                "school_admin_full_name": "Release School Admin",
                "support_admin_email": "release-support@flexschools.ng",
                "support_admin_auth0_subject": "auth0|release-support-admin",
                "support_admin_full_name": "Release Support Admin",
                "parent_email": "release-parent@flexschools.ng",
                "parent_auth0_subject": "auth0|release-parent",
                "parent_full_name": "Release Parent",
                "paystack_subaccount_code": "ACCT_RELEASE123",
                "paystack_subaccount_purpose": "release_verification",
                "school_id": str(SCHOOL_ID),
                "other_school_id": str(OTHER_SCHOOL_ID),
                "parent_invoice_id": str(PARENT_INVOICE_ID),
                "unrelated_invoice_id": str(UNRELATED_INVOICE_ID),
                "billing_document_id": str(BILLING_DOCUMENT_ID),
                "message_template_id": str(MESSAGE_TEMPLATE_ID),
                "payment_link_id": str(PAYMENT_LINK_ID),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


def _verified_subaccount(**kwargs: Any) -> tuple[SchoolPaymentAccount, SimpleNamespace]:
    school_id = kwargs["school_id"]
    actor = kwargs["actor"]
    subaccount_code = kwargs["subaccount_code"]
    with transaction.atomic():
        set_platform_context()
        school = School.objects.get(id=school_id)
        account, _ = SchoolPaymentAccount.objects.get_or_create(
            school=school,
            defaults={
                "provider_reference": subaccount_code,
                "provider_id": "987654321",
                "active": True,
                "is_verified": True,
                "currency": "NGN",
                "settlement_schedule": "auto",
                "response_digest": "f" * 64,
                "linked_by": actor,
            },
        )
        School.objects.filter(id=school_id).update(
            payment_subaccount_reference=subaccount_code,
            settlement_readiness="ready",
        )
    return account, SimpleNamespace(
        settlement_ready=True,
        provider_reference=subaccount_code,
        active=True,
        is_verified=True,
        currency="NGN",
    )


@override_settings(
    ENVIRONMENT="production",
    AUTH_TEST_BYPASS_ENABLED=False,
    PROVIDER_MODE="live",
    RELEASE_SHA=RELEASE_SHA,
)
def test_release_smoke_provisioning_is_idempotent_and_provider_backed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "apps.core.management.commands.provision_release_smoke.connection",
        SimpleNamespace(vendor="postgresql"),
    )
    monkeypatch.setattr(
        "apps.core.management.commands.provision_release_smoke.os.geteuid",
        lambda: 0,
    )
    monkeypatch.setattr(
        "apps.core.management.commands.provision_release_smoke._is_root_owned",
        lambda _path: True,
    )
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL",
        "platform-owner@flexschools.ng",
    )
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT",
        "auth0|platform-owner",
    )
    monkeypatch.setattr(
        "apps.core.management.commands.provision_release_smoke.link_school_subaccount",
        _verified_subaccount,
    )
    monkeypatch.setattr(
        "apps.billing.services.render_invoice_pdf",
        lambda _snapshot: b"%PDF-1.7\n" + (b"release-verification\n" * 40),
    )
    config = _configuration(tmp_path / "authenticated-smoke.json")
    first_token = tmp_path / "payment-token-first"
    second_token = tmp_path / "payment-token-second"
    bootstrap_catalog()

    call_command(
        "provision_release_smoke",
        config=str(config),
        payment_token_output=str(first_token),
        verbosity=0,
    )
    call_command(
        "provision_release_smoke",
        config=str(config),
        payment_token_output=str(second_token),
        verbosity=0,
    )

    expected_token = payment_link_token(PAYMENT_LINK_ID)
    assert first_token.read_text(encoding="utf-8").strip() == expected_token
    assert second_token.read_text(encoding="utf-8").strip() == expected_token
    assert stat.S_IMODE(first_token.stat().st_mode) == 0o600
    school = School.objects.get(id=SCHOOL_ID)
    assert school.status == SchoolStatus.ACTIVE
    assert school.payment_account_ready is True
    assert SchoolPaymentAccount.objects.filter(
        school=school,
        provider_reference="ACCT_RELEASE123",
        active=True,
        is_verified=True,
        currency="NGN",
    ).exists()
    assert set(
        Invoice.objects.filter(id__in=[PARENT_INVOICE_ID, UNRELATED_INVOICE_ID]).values_list(
            "id",
            flat=True,
        )
    ) == {PARENT_INVOICE_ID, UNRELATED_INVOICE_ID}
    assert (
        BillingDocument.objects.filter(
            id=BILLING_DOCUMENT_ID,
            invoice_id=PARENT_INVOICE_ID,
        ).count()
        == 1
    )
    template = MessageTemplate.objects.get(id=MESSAGE_TEMPLATE_ID)
    assert template.variable_names == ["recipient_name", "student_name"]
    assert "{{recipient_name}}" in template.body_text
    assert "{{guardian_name}}" not in template.body_text
    assert (
        PublicPaymentLink.objects.filter(
            id=PAYMENT_LINK_ID,
            invoice_id=PARENT_INVOICE_ID,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert (
        RoleAssignment.objects.filter(
            user__email="release-support@flexschools.ng",
            role__code=RoleCode.SUPPORT_ADMIN,
            school__isnull=True,
            revoked_at__isnull=True,
        ).count()
        == 1
    )
    assert (
        AuditEvent.objects.filter(
            action="release_smoke.provisioned",
            request_id=f"release-smoke-{RELEASE_SHA}",
        ).count()
        == 1
    )
    school_admin = User.objects.get(email="release-admin@flexschools.ng")
    message_job = create_message_job(
        school_id=school.id,
        template_id=template.id,
        name="Production release template contract verification",
        audience_kind=AudienceKind.STUDENT_GUARDIANS,
        target_id=Invoice.objects.get(id=PARENT_INVOICE_ID).student_id,
        actor=school_admin,
        request_id=f"release-smoke-message-{RELEASE_SHA}",
        ip_address=None,
    )
    assert message_job.total_recipients == 1
    assert message_job.recipients.get().template_context["recipient_name"]
    with pytest.raises(ConflictError, match="identifier"):
        generate_invoice_document(
            school_id=SCHOOL_ID,
            invoice_id=PARENT_INVOICE_ID,
            actor=school_admin,
            document_id=UUID("20000000-0000-4000-8000-000000000005"),
        )

    parent = User.objects.get(email="release-parent@flexschools.ng")
    support_admin = User.objects.get(email="release-support@flexschools.ng")
    RoleAssignment.objects.create(
        user=parent,
        role=Role.objects.get(code=RoleCode.SUPPORT_ADMIN),
        school=None,
        assigned_by=support_admin,
        assignment_reason="Unexpected privilege used to prove fail-closed provisioning",
    )
    rejected_token = tmp_path / "payment-token-rejected"
    with pytest.raises(CommandError, match="unexpected effective roles"):
        call_command(
            "provision_release_smoke",
            config=str(config),
            payment_token_output=str(rejected_token),
            verbosity=0,
        )
    assert not rejected_token.exists()


def test_release_smoke_identity_cannot_overlap_first_platform_admin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_configuration(_configuration(tmp_path / "authenticated-smoke.json"))
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL",
        config.support_admin.email,
    )
    monkeypatch.setenv(
        "FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT",
        "auth0|different-platform-owner",
    )
    with pytest.raises(CommandError, match="must not overlap"):
        _reject_bootstrap_admin_overlap(config)
