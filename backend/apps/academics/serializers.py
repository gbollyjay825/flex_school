from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.academics.models import (
    AcademicYear,
    AnnualEnrolment,
    ClassTeacherAssignment,
    Guardian,
    SchoolClass,
    Student,
    StudentGuardianRelationship,
    StudentImportJob,
    StudentImportRow,
    Term,
    YearGroup,
)
from apps.academics.normalization import normalize_email, normalize_phone
from apps.identity.models import Membership, MembershipStatus
from apps.rbac.models import RoleAssignment, RoleCode, effective_role_assignment_q


def _django_error(exc: DjangoValidationError) -> serializers.ValidationError:
    if hasattr(exc, "message_dict"):
        return serializers.ValidationError(exc.message_dict)
    return serializers.ValidationError({"non_field_errors": exc.messages})


class TenantModelSerializer(serializers.ModelSerializer[Any]):
    school_id = serializers.UUIDField(read_only=True)

    def _school_id(self) -> UUID:
        school_id = self.context.get("school_id")
        if not isinstance(school_id, UUID):
            raise RuntimeError("school_id serializer context is required")
        return school_id

    def create(self, validated_data: dict[str, Any]) -> Any:
        model = self.Meta.model
        instance = model(  # type: ignore[misc]
            school_id=self._school_id(),
            **validated_data,
        )
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            raise _django_error(exc) from exc
        instance.save()
        return instance

    def update(self, instance: Any, validated_data: dict[str, Any]) -> Any:
        for field, value in validated_data.items():
            setattr(instance, field, value)
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            raise _django_error(exc) from exc
        instance.save()
        return instance


class ArchiveFieldsMixin(serializers.Serializer[Any]):
    archived_at = serializers.DateTimeField(read_only=True)
    archived_by_id = serializers.UUIDField(read_only=True)
    archived_reason = serializers.CharField(read_only=True)


class AcademicYearSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    class Meta:
        model = AcademicYear
        fields = [
            "id",
            "school_id",
            "name",
            "starts_on",
            "ends_on",
            "status",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class TermSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    academic_year_id = serializers.PrimaryKeyRelatedField(
        source="academic_year",
        queryset=AcademicYear.objects.all(),
    )

    class Meta:
        model = Term
        fields = [
            "id",
            "school_id",
            "academic_year_id",
            "name",
            "code",
            "sequence",
            "starts_on",
            "ends_on",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_academic_year_id(self, value: AcademicYear) -> AcademicYear:
        if value.school_id != self._school_id():
            raise serializers.ValidationError("Academic year belongs to another school.")
        if value.archived_at is not None:
            raise serializers.ValidationError("Academic year is archived.")
        return value


class YearGroupSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    class Meta:
        model = YearGroup
        fields = [
            "id",
            "school_id",
            "name",
            "code",
            "sequence",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class SchoolClassSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    academic_year_id = serializers.PrimaryKeyRelatedField(
        source="academic_year",
        queryset=AcademicYear.objects.all(),
    )
    year_group_id = serializers.PrimaryKeyRelatedField(
        source="year_group",
        queryset=YearGroup.objects.all(),
    )

    class Meta:
        model = SchoolClass
        fields = [
            "id",
            "school_id",
            "academic_year_id",
            "year_group_id",
            "name",
            "code",
            "capacity",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        school_id = self._school_id()
        academic_year = attrs.get("academic_year", getattr(self.instance, "academic_year", None))
        year_group = attrs.get("year_group", getattr(self.instance, "year_group", None))
        if academic_year and (
            academic_year.school_id != school_id or academic_year.archived_at is not None
        ):
            raise serializers.ValidationError(
                {"academic_year_id": "Academic year is unavailable in this school."}
            )
        if year_group and (year_group.school_id != school_id or year_group.archived_at is not None):
            raise serializers.ValidationError(
                {"year_group_id": "Year group is unavailable in this school."}
            )
        return attrs


class StudentSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    full_name = serializers.CharField(read_only=True)

    class Meta:
        model = Student
        fields = [
            "id",
            "school_id",
            "student_number",
            "first_name",
            "middle_name",
            "last_name",
            "full_name",
            "date_of_birth",
            "gender",
            "status",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class GuardianSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    user_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = Guardian
        fields = [
            "id",
            "school_id",
            "user_id",
            "full_name",
            "email",
            "normalized_email",
            "phone",
            "normalized_phone",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "normalized_email",
            "normalized_phone",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        email = attrs.get("email", getattr(self.instance, "email", ""))
        phone = attrs.get("phone", getattr(self.instance, "phone", ""))
        try:
            normalized_email = normalize_email(email)
            normalized_phone = normalize_phone(phone)
        except ValueError as exc:
            raise serializers.ValidationError({"contact": str(exc)}) from exc
        if not normalized_email and not normalized_phone:
            raise serializers.ValidationError(
                {"contact": "Provide an email address or E.164 phone number."}
            )
        attrs["normalized_email"] = normalized_email
        attrs["normalized_phone"] = normalized_phone
        user_id = attrs.get("user_id")
        if (
            user_id is not None
            and not Membership.objects.filter(
                school_id=self._school_id(),
                user_id=user_id,
                status=MembershipStatus.ACTIVE,
            ).exists()
        ):
            raise serializers.ValidationError(
                {"user_id": "The linked user must be an active member of this school."}
            )
        return attrs


class StudentGuardianRelationshipSerializer(
    ArchiveFieldsMixin,
    TenantModelSerializer,
):
    student_id = serializers.PrimaryKeyRelatedField(
        source="student",
        queryset=Student.objects.all(),
    )
    guardian_id = serializers.PrimaryKeyRelatedField(
        source="guardian",
        queryset=Guardian.objects.all(),
    )
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    guardian_name = serializers.CharField(source="guardian.full_name", read_only=True)

    class Meta:
        model = StudentGuardianRelationship
        fields = [
            "id",
            "school_id",
            "student_id",
            "student_name",
            "guardian_id",
            "guardian_name",
            "relationship_type",
            "is_primary_contact",
            "is_billing_contact",
            "is_pickup_authorized",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        school_id = self._school_id()
        for field in ("student", "guardian"):
            value = attrs.get(field, getattr(self.instance, field, None))
            if value and (value.school_id != school_id or value.archived_at is not None):
                raise serializers.ValidationError(
                    {f"{field}_id": f"{field.title()} is unavailable in this school."}
                )
        return attrs


class AnnualEnrolmentSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    student_id = serializers.PrimaryKeyRelatedField(
        source="student",
        queryset=Student.objects.all(),
    )
    academic_year_id = serializers.PrimaryKeyRelatedField(
        source="academic_year",
        queryset=AcademicYear.objects.all(),
    )
    school_class_id = serializers.PrimaryKeyRelatedField(
        source="school_class",
        queryset=SchoolClass.objects.all(),
    )
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    academic_year_name = serializers.CharField(
        source="academic_year.name",
        read_only=True,
    )
    school_class_name = serializers.CharField(
        source="school_class.name",
        read_only=True,
    )

    class Meta:
        model = AnnualEnrolment
        fields = [
            "id",
            "school_id",
            "student_id",
            "student_name",
            "academic_year_id",
            "academic_year_name",
            "school_class_id",
            "school_class_name",
            "status",
            "enrolled_on",
            "left_on",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        school_id = self._school_id()
        values = {
            field: attrs.get(field, getattr(self.instance, field, None))
            for field in ("student", "academic_year", "school_class")
        }
        for field, value in values.items():
            if value and (value.school_id != school_id or value.archived_at is not None):
                raise serializers.ValidationError(
                    {f"{field}_id": f"{field.replace('_', ' ').title()} is unavailable."}
                )
        school_class = values["school_class"]
        academic_year = values["academic_year"]
        if school_class and academic_year and school_class.academic_year_id != academic_year.id:
            raise serializers.ValidationError(
                {"school_class_id": "Class does not belong to this academic year."}
            )
        return attrs


class ClassTeacherAssignmentSerializer(ArchiveFieldsMixin, TenantModelSerializer):
    school_class_id = serializers.PrimaryKeyRelatedField(
        source="school_class",
        queryset=SchoolClass.objects.all(),
    )
    teacher_id = serializers.UUIDField(source="teacher.id")
    teacher_name = serializers.CharField(source="teacher.full_name", read_only=True)
    school_class_name = serializers.CharField(
        source="school_class.name",
        read_only=True,
    )

    class Meta:
        model = ClassTeacherAssignment
        fields = [
            "id",
            "school_id",
            "school_class_id",
            "school_class_name",
            "teacher_id",
            "teacher_name",
            "archived_at",
            "archived_by_id",
            "archived_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def create(self, validated_data: dict[str, Any]) -> ClassTeacherAssignment:
        teacher_data = validated_data.pop("teacher")
        validated_data["teacher_id"] = teacher_data["id"]
        return cast(ClassTeacherAssignment, super().create(validated_data))

    def update(
        self,
        instance: ClassTeacherAssignment,
        validated_data: dict[str, Any],
    ) -> ClassTeacherAssignment:
        teacher_data = validated_data.pop("teacher", None)
        if teacher_data:
            validated_data["teacher_id"] = teacher_data["id"]
        return cast(
            ClassTeacherAssignment,
            super().update(instance, validated_data),
        )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        school_id = self._school_id()
        school_class = attrs.get(
            "school_class",
            getattr(self.instance, "school_class", None),
        )
        teacher_data = attrs.get("teacher")
        teacher_id = (
            teacher_data["id"] if teacher_data else getattr(self.instance, "teacher_id", None)
        )
        if school_class and (
            school_class.school_id != school_id or school_class.archived_at is not None
        ):
            raise serializers.ValidationError(
                {"school_class_id": "Class is unavailable in this school."}
            )
        if (
            teacher_id
            and not Membership.objects.filter(
                school_id=school_id,
                user_id=teacher_id,
                status=MembershipStatus.ACTIVE,
            ).exists()
        ):
            raise serializers.ValidationError(
                {"teacher_id": "Teacher must be an active school member."}
            )
        if (
            teacher_id
            and not RoleAssignment.objects.filter(
                effective_role_assignment_q(),
                school_id=school_id,
                user_id=teacher_id,
                role__code=RoleCode.TEACHER,
                revoked_at__isnull=True,
            ).exists()
        ):
            raise serializers.ValidationError(
                {"teacher_id": "User does not have an active teacher role."}
            )
        return attrs


class AcademicYearPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = AcademicYearSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class TermPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = TermSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class YearGroupPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = YearGroupSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class SchoolClassPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = SchoolClassSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class StudentPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = StudentSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class GuardianPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = GuardianSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class StudentGuardianRelationshipPageSerializer(
    serializers.Serializer[dict[str, Any]],
):
    items = StudentGuardianRelationshipSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class AnnualEnrolmentPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = AnnualEnrolmentSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class ClassTeacherAssignmentPageSerializer(
    serializers.Serializer[dict[str, Any]],
):
    items = ClassTeacherAssignmentSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class ArchiveRequestSerializer(serializers.Serializer[dict[str, str]]):
    reason = serializers.CharField(min_length=5, max_length=1000, trim_whitespace=True)


class ImportUploadSerializer(serializers.Serializer[dict[str, Any]]):
    file = serializers.FileField()

    def validate_file(self, value: Any) -> Any:
        allowed_types = {
            "text/csv",
            "application/csv",
            "application/vnd.ms-excel",
            "text/plain",
        }
        if value.size <= 0:
            raise serializers.ValidationError("CSV file is empty.")
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("CSV file must not exceed 5 MiB.")
        content_type = getattr(value, "content_type", "text/csv")
        if content_type not in allowed_types:
            raise serializers.ValidationError("Upload a CSV file.")
        return value


class ImportConfirmSerializer(serializers.Serializer[dict[str, UUID]]):
    preview_version = serializers.UUIDField()


class StudentImportRowSerializer(serializers.ModelSerializer[StudentImportRow]):
    school_id = serializers.UUIDField(read_only=True)
    import_job_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = StudentImportRow
        fields = [
            "id",
            "school_id",
            "import_job_id",
            "row_number",
            "status",
            "normalized_data",
            "errors",
            "proposed_action",
            "created_at",
            "updated_at",
        ]


class StudentImportJobSerializer(serializers.ModelSerializer[StudentImportJob]):
    school_id = serializers.UUIDField(read_only=True)
    created_by_id = serializers.UUIDField(read_only=True)
    source_file = serializers.SerializerMethodField()
    progress_percent = serializers.SerializerMethodField()

    class Meta:
        model = StudentImportJob
        fields = [
            "id",
            "school_id",
            "created_by_id",
            "status",
            "source_file",
            "source_filename",
            "source_content_type",
            "source_size_bytes",
            "source_sha256",
            "preview_version",
            "previewed_at",
            "stale_after",
            "total_rows",
            "processed_rows",
            "valid_rows",
            "error_rows",
            "progress_percent",
            "confirmation_result",
            "confirmed_at",
            "error_code",
            "error_detail",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_source_file(self, obj: StudentImportJob) -> None:
        del obj
        return None

    def get_progress_percent(self, obj: StudentImportJob) -> int:
        if obj.total_rows == 0:
            return 100 if obj.status in {"preview_ready", "completed"} else 0
        return min(100, round((obj.processed_rows / obj.total_rows) * 100))


class StudentImportJobPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = StudentImportJobSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class StudentImportRowPageSerializer(serializers.Serializer[dict[str, Any]]):
    items = StudentImportRowSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    has_more = serializers.BooleanField()


class ImportConfirmationResultSerializer(serializers.Serializer[dict[str, Any]]):
    import_id = serializers.UUIDField()
    preview_version = serializers.UUIDField()
    processed_rows = serializers.IntegerField(min_value=0)
    students = serializers.IntegerField(min_value=0)
    guardians = serializers.IntegerField(min_value=0)
    created_or_changed_rows = serializers.IntegerField(min_value=0)
    status = serializers.CharField()
