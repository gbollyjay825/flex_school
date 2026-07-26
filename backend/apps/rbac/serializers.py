from __future__ import annotations

from rest_framework import serializers

from apps.rbac.models import AuditEvent, Permission, Role, RoleAssignment, RoleCode, RoleScope


class PermissionSerializer(serializers.ModelSerializer[Permission]):
    class Meta:
        model = Permission
        fields = ("id", "code", "description")


class RoleSerializer(serializers.ModelSerializer[Role]):
    permission_codes = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = (
            "id",
            "code",
            "name",
            "description",
            "scope",
            "is_system",
            "permission_codes",
        )

    def get_permission_codes(self, role: Role) -> list[str]:
        return list(role.permissions.order_by("code").values_list("code", flat=True))


class RoleAssignmentSerializer(serializers.ModelSerializer[RoleAssignment]):
    role_code = serializers.CharField(source="role.code", read_only=True)
    role_scope = serializers.CharField(source="role.scope", read_only=True)
    user_id = serializers.UUIDField(read_only=True)
    school_id = serializers.UUIDField(read_only=True, allow_null=True)
    assigned_by_user_id = serializers.UUIDField(source="assigned_by_id", read_only=True)
    revoked_by_user_id = serializers.UUIDField(source="revoked_by_id", read_only=True)

    class Meta:
        model = RoleAssignment
        fields = (
            "id",
            "user_id",
            "role_code",
            "role_scope",
            "school_id",
            "assigned_by_user_id",
            "assignment_reason",
            "created_at",
            "revoked_at",
            "revoked_by_user_id",
            "revocation_reason",
        )


class RoleAssignmentCreateSerializer(serializers.Serializer[dict[str, object]]):
    user_id = serializers.UUIDField()
    role_code = serializers.ChoiceField(choices=RoleCode.choices)
    school_id = serializers.UUIDField(required=False, allow_null=True)
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        role_code = attrs["role_code"]
        school_id = attrs.get("school_id")
        platform_codes = {RoleCode.PLATFORM_SUPER_ADMIN, RoleCode.SUPPORT_ADMIN}
        if role_code in platform_codes and school_id is not None:
            raise serializers.ValidationError(
                {"school_id": "Platform roles cannot have school_id."}
            )
        if role_code not in platform_codes and school_id is None:
            raise serializers.ValidationError(
                {"school_id": "School-scoped roles require school_id."}
            )
        return attrs


class RoleRevocationSerializer(serializers.Serializer[dict[str, str]]):
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class AuditEventSerializer(serializers.ModelSerializer[AuditEvent]):
    actor_user_id = serializers.UUIDField(read_only=True, allow_null=True)
    school_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = AuditEvent
        fields = (
            "id",
            "actor_user_id",
            "school_id",
            "action",
            "target_type",
            "target_id",
            "outcome",
            "event_metadata",
            "request_id",
            "ip_address",
            "created_at",
        )


class RoleScopeSerializer(serializers.Serializer[dict[str, str]]):
    scope = serializers.ChoiceField(choices=RoleScope.choices)


class RoleAssignmentPageSerializer(serializers.Serializer[dict[str, object]]):
    items = RoleAssignmentSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class RolePageSerializer(serializers.Serializer[dict[str, object]]):
    items = RoleSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class PermissionPageSerializer(serializers.Serializer[dict[str, object]]):
    items = PermissionSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class AuditEventPageSerializer(serializers.Serializer[dict[str, object]]):
    items = AuditEventSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()
