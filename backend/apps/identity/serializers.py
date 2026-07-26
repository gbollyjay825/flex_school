from __future__ import annotations

from rest_framework import serializers

from apps.identity.models import (
    Invitation,
    Membership,
    MembershipStatus,
    School,
    SchoolContact,
    User,
    UserStatus,
)
from apps.identity.normalization import normalize_email, normalize_phone, normalize_spaces
from apps.rbac.models import RoleCode


class UserSerializer(serializers.ModelSerializer[User]):
    last_active_at = serializers.DateTimeField(source="last_seen_at", read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "status",
            "auth0_subject",
            "last_seen_at",
            "last_active_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "last_seen_at",
            "last_active_at",
            "created_at",
            "updated_at",
        )
        extra_kwargs = {"auth0_subject": {"write_only": True}}


class UserCreateSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ("email", "full_name", "auth0_subject", "status")
        extra_kwargs = {
            "auth0_subject": {"required": False, "allow_null": True},
            "status": {"required": False},
        }

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if attrs.get("status") == UserStatus.ACTIVE and not attrs.get("auth0_subject"):
            raise serializers.ValidationError(
                {"auth0_subject": "An active user must be linked to Auth0."}
            )
        return attrs


class UserReasonSerializer(serializers.Serializer[dict[str, str]]):
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class SchoolSummarySerializer(serializers.ModelSerializer[School]):
    class Meta:
        model = School
        fields = ("id", "name", "slug", "status")


class SchoolSerializer(serializers.ModelSerializer[School]):
    payment_account_ready = serializers.BooleanField(read_only=True)

    class Meta:
        model = School
        fields = (
            "id",
            "name",
            "slug",
            "legal_name",
            "registration_number",
            "contact_email",
            "contact_phone",
            "address",
            "city",
            "state",
            "country_code",
            "timezone",
            "plan_code",
            "status",
            "onboarding_step",
            "onboarding_completed_at",
            "activated_at",
            "suspended_at",
            "suspension_reason",
            "settlement_readiness",
            "payment_account_ready",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "status",
            "onboarding_completed_at",
            "activated_at",
            "suspended_at",
            "suspension_reason",
            "settlement_readiness",
            "payment_account_ready",
            "created_at",
            "updated_at",
        )


class SchoolCreateSerializer(serializers.ModelSerializer[School]):
    class Meta:
        model = School
        fields = (
            "name",
            "slug",
            "legal_name",
            "registration_number",
            "contact_email",
            "contact_phone",
            "address",
            "city",
            "state",
            "country_code",
            "timezone",
            "plan_code",
        )


class SchoolOnboardingSerializer(serializers.Serializer[dict[str, object]]):
    onboarding_step = serializers.CharField(max_length=80)
    completed = serializers.BooleanField(default=False)


class SchoolContactSerializer(serializers.ModelSerializer[SchoolContact]):
    school_id = serializers.UUIDField(read_only=True)
    is_archived = serializers.BooleanField(read_only=True)

    class Meta:
        model = SchoolContact
        fields = (
            "id",
            "school_id",
            "name",
            "email",
            "phone",
            "job_title",
            "is_primary",
            "is_archived",
            "archived_at",
            "archive_reason",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class SchoolContactMutationSerializer(serializers.ModelSerializer[SchoolContact]):
    reason = serializers.CharField(
        min_length=5,
        max_length=1000,
        trim_whitespace=True,
        write_only=True,
    )

    class Meta:
        model = SchoolContact
        fields = (
            "name",
            "email",
            "phone",
            "job_title",
            "is_primary",
            "reason",
        )
        extra_kwargs = {
            "email": {"required": False, "allow_blank": True},
            "phone": {"required": False, "allow_blank": True},
            "job_title": {"required": False, "allow_blank": True},
            "is_primary": {"required": False},
        }

    def validate_name(self, value: str) -> str:
        normalized = normalize_spaces(value)
        if len(normalized) < 2:
            raise serializers.ValidationError("Enter a name of at least 2 characters.")
        return normalized

    def validate_email(self, value: str) -> str:
        try:
            return normalize_email(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_phone(self, value: str) -> str:
        try:
            return normalize_phone(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_job_title(self, value: str) -> str:
        return normalize_spaces(value)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        attrs["reason"] = normalize_spaces(str(attrs["reason"]))
        instance = self.instance
        email = str(attrs.get("email", getattr(instance, "email", "")))
        phone = str(attrs.get("phone", getattr(instance, "phone", "")))
        if not email and not phone:
            raise serializers.ValidationError(
                {"contact": "Provide an email address or E.164 phone number."}
            )
        mutable_fields = {"name", "email", "phone", "job_title", "is_primary"}
        if instance is not None and not mutable_fields.intersection(attrs):
            raise serializers.ValidationError(
                {"contact": "Provide at least one contact field to update."}
            )
        return attrs

    def create(self, validated_data: dict[str, object]) -> SchoolContact:
        validated_data.pop("reason")
        return super().create(validated_data)

    def update(
        self,
        instance: SchoolContact,
        validated_data: dict[str, object],
    ) -> SchoolContact:
        validated_data.pop("reason")
        return super().update(instance, validated_data)


class SchoolContactUpdateSerializer(SchoolContactMutationSerializer):
    class Meta(SchoolContactMutationSerializer.Meta):
        extra_kwargs = {
            **SchoolContactMutationSerializer.Meta.extra_kwargs,
            "name": {"required": False},
        }


class SchoolContactArchiveSerializer(serializers.Serializer[dict[str, str]]):
    reason = serializers.CharField(
        min_length=5,
        max_length=1000,
        trim_whitespace=True,
    )

    def validate_reason(self, value: str) -> str:
        return normalize_spaces(value)


class MembershipSerializer(serializers.ModelSerializer[Membership]):
    user = UserSerializer(read_only=True)
    user_id = serializers.UUIDField(write_only=True, required=False)
    school = SchoolSummarySerializer(read_only=True)

    class Meta:
        model = Membership
        fields = (
            "id",
            "school",
            "user",
            "user_id",
            "status",
            "title",
            "activated_at",
            "suspended_at",
            "revoked_at",
            "status_reason",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "activated_at",
            "suspended_at",
            "revoked_at",
            "status_reason",
            "created_at",
            "updated_at",
        )


class AdminMembershipSerializer(serializers.ModelSerializer[Membership]):
    user_id = serializers.UUIDField(read_only=True)
    school_id = serializers.UUIDField(read_only=True)
    school = SchoolSummarySerializer(read_only=True)
    role_codes = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = (
            "id",
            "user_id",
            "school_id",
            "school",
            "status",
            "role_codes",
            "created_at",
        )
        read_only_fields = fields

    def get_role_codes(self, membership: Membership) -> list[str]:
        assignments = getattr(membership.user, "_directory_role_assignments", ())
        return sorted(
            assignment.role.code
            for assignment in assignments
            if assignment.school_id == membership.school_id
        )


class MembershipCreateSerializer(serializers.Serializer[dict[str, object]]):
    user_id = serializers.UUIDField()
    status = serializers.ChoiceField(
        choices=MembershipStatus.choices,
        default=MembershipStatus.INVITED,
    )
    title = serializers.CharField(max_length=120, required=False, allow_blank=True)


class MembershipStatusSerializer(serializers.Serializer[dict[str, str]]):
    status = serializers.ChoiceField(choices=MembershipStatus.choices)
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class InvitationSerializer(serializers.ModelSerializer[Invitation]):
    class Meta:
        model = Invitation
        fields = (
            "id",
            "school_id",
            "email",
            "full_name",
            "requested_role_code",
            "status",
            "expires_at",
            "accepted_at",
            "revoked_at",
            "resend_count",
            "last_delivery_requested_at",
            "created_at",
        )
        read_only_fields = fields


class InvitationCreateSerializer(serializers.Serializer[dict[str, str]]):
    email = serializers.EmailField(max_length=320)
    full_name = serializers.CharField(max_length=200, trim_whitespace=True)
    role_code = serializers.ChoiceField(
        choices=[
            (code, label)
            for code, label in RoleCode.choices
            if code not in {RoleCode.PLATFORM_SUPER_ADMIN, RoleCode.SUPPORT_ADMIN}
        ]
    )


class InvitationAcceptSerializer(serializers.Serializer[dict[str, str]]):
    token = serializers.CharField(min_length=32, max_length=500)


class MeUserSerializer(serializers.Serializer[dict[str, object]]):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()
    status = serializers.ChoiceField(choices=UserStatus.choices)


class MePlatformSerializer(serializers.Serializer[dict[str, list[str]]]):
    role_codes = serializers.ListField(child=serializers.CharField())
    permission_codes = serializers.ListField(child=serializers.CharField())


class MeMembershipSerializer(serializers.Serializer[dict[str, object]]):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=MembershipStatus.choices)
    school = SchoolSummarySerializer()
    role_codes = serializers.ListField(child=serializers.CharField())
    permission_codes = serializers.ListField(child=serializers.CharField())


class MeResponseSerializer(serializers.Serializer[dict[str, object]]):
    user = MeUserSerializer()
    platform = MePlatformSerializer()
    memberships = MeMembershipSerializer(many=True)


class CursorEnvelopeSerializer(serializers.Serializer[dict[str, object]]):
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class UserPageSerializer(CursorEnvelopeSerializer):
    items = UserSerializer(many=True)


class SchoolPageSerializer(CursorEnvelopeSerializer):
    items = SchoolSerializer(many=True)


class SchoolContactPageSerializer(CursorEnvelopeSerializer):
    items = SchoolContactSerializer(many=True)


class MembershipPageSerializer(CursorEnvelopeSerializer):
    items = MembershipSerializer(many=True)


class AdminMembershipPageSerializer(CursorEnvelopeSerializer):
    items = AdminMembershipSerializer(many=True)


class InvitationPageSerializer(CursorEnvelopeSerializer):
    items = InvitationSerializer(many=True)
