from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimeStampedUUIDModel
from apps.identity.normalization import normalize_email, normalize_phone, normalize_spaces


class UserStatus(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"


class SchoolStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    ONBOARDING = "onboarding", "Onboarding"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"


class MembershipStatus(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    REVOKED = "revoked", "Revoked"


class InvitationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    REVOKED = "revoked", "Revoked"
    EXPIRED = "expired", "Expired"


class SettlementReadiness(models.TextChoices):
    NOT_STARTED = "not_started", "Not started"
    PENDING = "pending", "Pending"
    READY = "ready", "Ready"
    RESTRICTED = "restricted", "Restricted"


class InvitationDeliveryStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    SENT = "sent", "Sent"
    FAILED = "failed", "Failed"


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def _create_user(self, email: str, **extra_fields: Any) -> User:
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra_fields)
        user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, **extra_fields: Any) -> User:
        return self._create_user(email, **extra_fields)

    def create_superuser(self, email: str, **extra_fields: Any) -> User:
        raise ValueError("Use bootstrap_rbac with an Auth0 identity")


class User(TimeStampedUUIDModel, AbstractBaseUser):
    email = models.EmailField(max_length=320, unique=True)
    auth0_subject = models.CharField(max_length=255, unique=True, null=True, blank=True)
    full_name = models.CharField(max_length=200)
    status = models.CharField(
        max_length=20,
        choices=UserStatus.choices,
        default=UserStatus.INVITED,
        db_index=True,
    )
    last_seen_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspension_reason = models.TextField(blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["full_name"]

    class Meta:
        db_table = "identity_users"
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="uq_identity_users_email_ci",
            )
        ]

    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self.status == UserStatus.ACTIVE

    @property
    def is_staff(self) -> bool:
        return False

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.email = self.email.strip().lower()
        self.full_name = self.full_name.strip()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.email


class School(TimeStampedUUIDModel):
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=120, unique=True)
    legal_name = models.CharField(max_length=255, blank=True)
    registration_number = models.CharField(max_length=100, blank=True)
    contact_email = models.EmailField(max_length=320, blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=120, blank=True)
    country_code = models.CharField(max_length=2, default="NG")
    timezone = models.CharField(max_length=64, default="Africa/Lagos")
    plan_code = models.CharField(max_length=64, default="standard")
    status = models.CharField(
        max_length=20,
        choices=SchoolStatus.choices,
        default=SchoolStatus.DRAFT,
        db_index=True,
    )
    onboarding_step = models.CharField(max_length=80, default="profile")
    onboarding_completed_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspension_reason = models.TextField(blank=True)
    settlement_readiness = models.CharField(
        max_length=20,
        choices=SettlementReadiness.choices,
        default=SettlementReadiness.NOT_STARTED,
    )
    payment_subaccount_reference = models.CharField(max_length=120, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "identity_schools"
        ordering = ("-created_at", "-id")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = self.name.strip()
        self.slug = slugify(self.slug).lower()
        super().save(*args, **kwargs)

    @property
    def payment_account_ready(self) -> bool:
        return self.settlement_readiness == SettlementReadiness.READY and bool(
            self.payment_subaccount_reference.strip()
        )

    def __str__(self) -> str:
        return self.name


class SchoolContact(TimeStampedUUIDModel):
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="contacts")
    name = models.CharField(max_length=200)
    email = models.EmailField(max_length=320, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    job_title = models.CharField(max_length=120, blank=True)
    is_primary = models.BooleanField(default=False)
    archived_at = models.DateTimeField(null=True, blank=True)
    archive_reason = models.TextField(blank=True)

    class Meta:
        db_table = "identity_school_contacts"
        ordering = ("-is_primary", "name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school"],
                condition=models.Q(is_primary=True, archived_at__isnull=True),
                name="uq_school_contact_primary_active",
            )
        ]
        indexes = [
            models.Index(fields=["school", "is_primary"], name="idx_contact_school_primary"),
            models.Index(
                fields=["school", "archived_at"],
                name="idx_contact_school_archived",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = normalize_spaces(self.name)
        self.email = normalize_email(self.email)
        self.phone = normalize_phone(self.phone)
        self.job_title = normalize_spaces(self.job_title)
        self.archive_reason = normalize_spaces(self.archive_reason)
        super().save(*args, **kwargs)

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


class Membership(TimeStampedUUIDModel):
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(
        max_length=20,
        choices=MembershipStatus.choices,
        default=MembershipStatus.INVITED,
        db_index=True,
    )
    title = models.CharField(max_length=120, blank=True)
    invited_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="memberships_invited",
    )
    activated_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    status_reason = models.TextField(blank=True)

    class Meta:
        db_table = "identity_memberships"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "user"],
                name="uq_membership_school_user",
            )
        ]
        indexes = [
            models.Index(fields=["user", "status"], name="idx_membership_user_status"),
            models.Index(fields=["school", "status"], name="idx_membership_school_status"),
        ]


class Invitation(TimeStampedUUIDModel):
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="invitations")
    reservation_assignment = models.OneToOneField(
        "rbac.RoleAssignment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reservation_invitation",
    )
    email = models.EmailField(max_length=320)
    full_name = models.CharField(max_length=200)
    requested_role_code = models.CharField(max_length=64)
    token_digest = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=20,
        choices=InvitationStatus.choices,
        default=InvitationStatus.PENDING,
        db_index=True,
    )
    invited_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="invitations_sent",
    )
    accepted_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invitations_accepted",
    )
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    resend_count = models.PositiveSmallIntegerField(default=0)
    last_delivery_requested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "identity_invitations"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["school", "status"], name="idx_invitation_school_status"),
            models.Index(fields=["email", "status"], name="idx_invitation_email_status"),
        ]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                "school",
                condition=models.Q(status=InvitationStatus.PENDING),
                name="uq_pending_invite_school_email",
            )
        ]

    @staticmethod
    def new_token() -> str:
        return secrets.token_urlsafe(32)

    @staticmethod
    def default_expiry() -> datetime:
        return timezone.now() + timedelta(days=7)

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.email = self.email.strip().lower()
        self.full_name = self.full_name.strip()
        super().save(*args, **kwargs)


class InvitationDeliveryRequest(TimeStampedUUIDModel):
    school = models.ForeignKey(
        School,
        on_delete=models.PROTECT,
        related_name="invitation_delivery_requests",
    )
    invitation = models.ForeignKey(
        Invitation,
        on_delete=models.PROTECT,
        related_name="delivery_requests",
    )
    requested_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="invitation_deliveries_requested",
    )
    status = models.CharField(
        max_length=20,
        choices=InvitationDeliveryStatus.choices,
        default=InvitationDeliveryStatus.QUEUED,
        db_index=True,
    )
    reason = models.TextField()
    provider_message_id = models.CharField(max_length=255, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    last_error_code = models.CharField(max_length=100, blank=True)
    last_error_detail = models.CharField(max_length=500, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "identity_invitation_delivery_requests"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="idx_invite_delivery_status",
            ),
            models.Index(
                fields=["school", "created_at"],
                name="idx_invite_delivery_school",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.invitation_id}:{self.status}"
