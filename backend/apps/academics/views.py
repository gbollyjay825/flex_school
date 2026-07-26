from __future__ import annotations

import csv
from datetime import datetime
from typing import Any, ClassVar, cast
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.access import (
    visible_academic_years,
    visible_classes,
    visible_enrolments,
    visible_guardians,
    visible_relationships,
    visible_students,
    visible_teacher_assignments,
    visible_terms,
    visible_year_groups,
)
from apps.academics.imports import (
    confirm_import,
    create_import_job,
    csv_template,
)
from apps.academics.models import (
    AcademicYear,
    AnnualEnrolment,
    ArchiveableTenantModel,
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
from apps.academics.serializers import (
    AcademicYearPageSerializer,
    AcademicYearSerializer,
    AnnualEnrolmentPageSerializer,
    AnnualEnrolmentSerializer,
    ArchiveRequestSerializer,
    ClassTeacherAssignmentPageSerializer,
    ClassTeacherAssignmentSerializer,
    GuardianPageSerializer,
    GuardianSerializer,
    ImportConfirmationResultSerializer,
    ImportConfirmSerializer,
    ImportUploadSerializer,
    SchoolClassPageSerializer,
    SchoolClassSerializer,
    StudentGuardianRelationshipPageSerializer,
    StudentGuardianRelationshipSerializer,
    StudentImportJobPageSerializer,
    StudentImportJobSerializer,
    StudentImportRowPageSerializer,
    StudentImportRowSerializer,
    StudentPageSerializer,
    StudentSerializer,
    TermPageSerializer,
    TermSerializer,
    YearGroupPageSerializer,
    YearGroupSerializer,
)
from apps.academics.services import archive_record, audit_mutation, bump_revision
from apps.core.api_types import AuthenticatedRequest as Request
from apps.core.errors import ConflictError, NotFoundError
from apps.core.pagination import StableCursorPagination
from apps.core.requests import request_id, source_ip
from apps.rbac.services import activate_school_access


def _activate(
    request: Request,
    school_id: UUID,
    permission_codes: tuple[str, ...],
) -> None:
    header = request.headers.get("X-School-ID", "").strip()
    if not header:
        raise ValidationError({"school_id": "X-School-ID header is required."})
    try:
        header_id = UUID(header)
    except ValueError:
        raise ValidationError({"school_id": "X-School-ID must be a UUID."}) from None
    if header_id != school_id:
        raise ValidationError(
            {"school_id": "X-School-ID must match the school in the request path."}
        )
    activate_school_access(request.user, school_id, permission_codes)


class TenantListCreateView(generics.GenericAPIView[Any]):
    model: type[ArchiveableTenantModel]
    serializer_class: type
    read_permissions: tuple[str, ...]
    write_permissions: tuple[str, ...]
    search_fields: ClassVar[tuple[str, ...]] = ()
    filter_fields: ClassVar[dict[str, str]] = {}

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        del request
        return cast(
            QuerySet[Any],
            self.model._default_manager.filter(school_id=school_id),
        )

    def _filtered_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        queryset = self.scoped_queryset(request, school_id)
        include_archived = request.query_params.get("include_archived", "false").lower()
        if include_archived not in {"true", "false"}:
            raise ValidationError({"include_archived": "Must be true or false."})
        if include_archived != "true":
            queryset = queryset.filter(archived_at__isnull=True)
        query = request.query_params.get("q", "").strip()
        if query and self.search_fields:
            search = Q(pk__in=[])
            for field in self.search_fields:
                search |= Q(**{f"{field}__icontains": query})
            queryset = queryset.filter(search)
        for parameter, field in self.filter_fields.items():
            value = request.query_params.get(parameter)
            if value:
                parsed_value: str | UUID = value
                if field.endswith("_id"):
                    try:
                        parsed_value = UUID(value)
                    except ValueError:
                        raise ValidationError({parameter: "Must be a UUID."}) from None
                queryset = queryset.filter(**{field: parsed_value})
        return queryset.order_by("-created_at", "-id")

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        context["school_id"] = self.kwargs["school_id"]
        return context

    def get(self, request: Request, school_id: UUID) -> Response:
        _activate(request, school_id, self.read_permissions)
        paginator = StableCursorPagination()
        page = cast(
            list[Any],
            paginator.paginate_queryset(
                self._filtered_queryset(request, school_id),
                request,
            ),
        )
        serializer = self.get_serializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        _activate(request, school_id, self.write_permissions)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            instance = serializer.save()
        except IntegrityError as exc:
            raise ConflictError(
                code="duplicate_academic_record",
                message="A record with these identifiers already exists.",
            ) from exc
        bump_revision(school_id)
        audit_mutation(
            instance=instance,
            actor=request.user,
            action=f"academics.{instance._meta.model_name}.created",
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(
            self.get_serializer(instance).data,
            status=status.HTTP_201_CREATED,
        )


class TenantDetailView(generics.GenericAPIView[Any]):
    model: type[ArchiveableTenantModel]
    serializer_class: type
    read_permissions: tuple[str, ...]
    write_permissions: tuple[str, ...]
    scope_function: Any = None

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        context["school_id"] = self.kwargs["school_id"]
        return context

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        if self.scope_function is not None:
            return cast(QuerySet[Any], self.scope_function(request.user, school_id))
        return cast(
            QuerySet[Any],
            self.model._default_manager.filter(school_id=school_id),
        )

    def _read_object(
        self,
        request: Request,
        school_id: UUID,
        object_id: UUID,
    ) -> Any:
        try:
            return self.scoped_queryset(request, school_id).get(id=object_id)
        except self.model.DoesNotExist as exc:
            raise NotFoundError() from exc

    def _write_object(self, school_id: UUID, object_id: UUID) -> Any:
        try:
            return self.model._default_manager.select_for_update().get(
                id=object_id,
                school_id=school_id,
            )
        except self.model.DoesNotExist as exc:
            raise NotFoundError() from exc

    def get(self, request: Request, school_id: UUID, object_id: UUID) -> Response:
        _activate(request, school_id, self.read_permissions)
        return Response(self.get_serializer(self._read_object(request, school_id, object_id)).data)

    @transaction.atomic
    def patch(self, request: Request, school_id: UUID, object_id: UUID) -> Response:
        _activate(request, school_id, self.write_permissions)
        instance = self._write_object(school_id, object_id)
        if instance.archived_at is not None:
            raise ConflictError(
                code="archived_record",
                message="Archived records cannot be changed.",
            )
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            updated = serializer.save()
        except IntegrityError as exc:
            raise ConflictError(
                code="duplicate_academic_record",
                message="A record with these identifiers already exists.",
            ) from exc
        bump_revision(school_id)
        audit_mutation(
            instance=updated,
            actor=request.user,
            action=f"academics.{updated._meta.model_name}.updated",
            request_id=request_id(request),
            ip_address=source_ip(request),
            metadata={"changed_fields": sorted(serializer.validated_data)},
        )
        return Response(self.get_serializer(updated).data)


class TenantArchiveView(APIView):
    model: type[ArchiveableTenantModel]
    serializer_class: type
    write_permissions: tuple[str, ...]

    @extend_schema(request=ArchiveRequestSerializer)
    @transaction.atomic
    def post(
        self,
        request: Request,
        school_id: UUID,
        object_id: UUID,
    ) -> Response:
        _activate(request, school_id, self.write_permissions)
        serializer = ArchiveRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            instance = self.model._default_manager.get(
                id=object_id,
                school_id=school_id,
            )
        except self.model.DoesNotExist as exc:
            raise NotFoundError() from exc
        archived = archive_record(
            instance=instance,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(
            self.serializer_class(
                archived,
                context={"school_id": school_id, "request": request},
            ).data
        )


ACADEMICS_READ = ("school.academics.read",)
ACADEMICS_WRITE = ("school.academics.manage",)
STUDENTS_READ = ("school.students.read",)
STUDENTS_WRITE = ("school.students.manage",)
IMPORTS_WRITE = ("school.imports.manage",)


@extend_schema_view(
    get=extend_schema(
        operation_id="academic_years_list",
        responses=AcademicYearPageSerializer,
    ),
    post=extend_schema(operation_id="academic_years_create"),
)
class AcademicYearListCreateView(TenantListCreateView):
    model = AcademicYear
    queryset = AcademicYear.objects.none()
    serializer_class = AcademicYearSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    search_fields = ("name",)
    filter_fields = {"status": "status"}

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_academic_years(request.user, school_id)


@extend_schema_view(
    get=extend_schema(operation_id="academic_years_retrieve"),
    patch=extend_schema(operation_id="academic_years_update"),
)
class AcademicYearDetailView(TenantDetailView):
    model = AcademicYear
    queryset = AcademicYear.objects.none()
    serializer_class = AcademicYearSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    scope_function = staticmethod(visible_academic_years)


@extend_schema_view(
    post=extend_schema(operation_id="academic_years_archive"),
)
class AcademicYearArchiveView(TenantArchiveView):
    model = AcademicYear
    serializer_class = AcademicYearSerializer
    write_permissions = ACADEMICS_WRITE


@extend_schema_view(
    get=extend_schema(operation_id="terms_list", responses=TermPageSerializer),
    post=extend_schema(operation_id="terms_create"),
)
class TermListCreateView(TenantListCreateView):
    model = Term
    queryset = Term.objects.none()
    serializer_class = TermSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    search_fields = ("name", "code")
    filter_fields = {"academic_year_id": "academic_year_id"}

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_terms(request.user, school_id)


@extend_schema_view(
    get=extend_schema(operation_id="terms_retrieve"),
    patch=extend_schema(operation_id="terms_update"),
)
class TermDetailView(TenantDetailView):
    model = Term
    queryset = Term.objects.none()
    serializer_class = TermSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    scope_function = staticmethod(visible_terms)


@extend_schema_view(post=extend_schema(operation_id="terms_archive"))
class TermArchiveView(TenantArchiveView):
    model = Term
    serializer_class = TermSerializer
    write_permissions = ACADEMICS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="year_groups_list",
        responses=YearGroupPageSerializer,
    ),
    post=extend_schema(operation_id="year_groups_create"),
)
class YearGroupListCreateView(TenantListCreateView):
    model = YearGroup
    queryset = YearGroup.objects.none()
    serializer_class = YearGroupSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    search_fields = ("name", "code")

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_year_groups(request.user, school_id)


@extend_schema_view(
    get=extend_schema(operation_id="year_groups_retrieve"),
    patch=extend_schema(operation_id="year_groups_update"),
)
class YearGroupDetailView(TenantDetailView):
    model = YearGroup
    queryset = YearGroup.objects.none()
    serializer_class = YearGroupSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    scope_function = staticmethod(visible_year_groups)


@extend_schema_view(post=extend_schema(operation_id="year_groups_archive"))
class YearGroupArchiveView(TenantArchiveView):
    model = YearGroup
    serializer_class = YearGroupSerializer
    write_permissions = ACADEMICS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="classes_list",
        responses=SchoolClassPageSerializer,
    ),
    post=extend_schema(operation_id="classes_create"),
)
class SchoolClassListCreateView(TenantListCreateView):
    model = SchoolClass
    queryset = SchoolClass.objects.none()
    serializer_class = SchoolClassSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    search_fields = ("name", "code")
    filter_fields = {
        "academic_year_id": "academic_year_id",
        "year_group_id": "year_group_id",
    }

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_classes(request.user, school_id)


@extend_schema_view(
    get=extend_schema(operation_id="classes_retrieve"),
    patch=extend_schema(operation_id="classes_update"),
)
class SchoolClassDetailView(TenantDetailView):
    model = SchoolClass
    queryset = SchoolClass.objects.none()
    serializer_class = SchoolClassSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    scope_function = staticmethod(visible_classes)


@extend_schema_view(post=extend_schema(operation_id="classes_archive"))
class SchoolClassArchiveView(TenantArchiveView):
    model = SchoolClass
    serializer_class = SchoolClassSerializer
    write_permissions = ACADEMICS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="students_list",
        responses=StudentPageSerializer,
    ),
    post=extend_schema(operation_id="students_create"),
)
class StudentListCreateView(TenantListCreateView):
    model = Student
    queryset = Student.objects.none()
    serializer_class = StudentSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    search_fields = ("student_number", "first_name", "middle_name", "last_name")
    filter_fields = {"status": "status"}

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        queryset = visible_students(request.user, school_id)
        academic_year_id = request.query_params.get("academic_year_id")
        school_class_id = request.query_params.get("class_id")
        if academic_year_id:
            try:
                year_id = UUID(academic_year_id)
            except ValueError:
                raise ValidationError({"academic_year_id": "Must be a UUID."}) from None
            queryset = queryset.filter(enrolments__academic_year_id=year_id)
        if school_class_id:
            try:
                class_id = UUID(school_class_id)
            except ValueError:
                raise ValidationError({"class_id": "Must be a UUID."}) from None
            queryset = queryset.filter(enrolments__school_class_id=class_id)
        return queryset.distinct()


@extend_schema_view(
    get=extend_schema(operation_id="students_retrieve"),
    patch=extend_schema(operation_id="students_update"),
)
class StudentDetailView(TenantDetailView):
    model = Student
    queryset = Student.objects.none()
    serializer_class = StudentSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    scope_function = staticmethod(visible_students)


@extend_schema_view(post=extend_schema(operation_id="students_archive"))
class StudentArchiveView(TenantArchiveView):
    model = Student
    serializer_class = StudentSerializer
    write_permissions = STUDENTS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="guardians_list",
        responses=GuardianPageSerializer,
    ),
    post=extend_schema(operation_id="guardians_create"),
)
class GuardianListCreateView(TenantListCreateView):
    model = Guardian
    queryset = Guardian.objects.none()
    serializer_class = GuardianSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    search_fields = ("full_name", "normalized_email", "normalized_phone")

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_guardians(request.user, school_id)


@extend_schema_view(
    get=extend_schema(operation_id="guardians_retrieve"),
    patch=extend_schema(operation_id="guardians_update"),
)
class GuardianDetailView(TenantDetailView):
    model = Guardian
    queryset = Guardian.objects.none()
    serializer_class = GuardianSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    scope_function = staticmethod(visible_guardians)


@extend_schema_view(post=extend_schema(operation_id="guardians_archive"))
class GuardianArchiveView(TenantArchiveView):
    model = Guardian
    serializer_class = GuardianSerializer
    write_permissions = STUDENTS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="student_guardian_relationships_list",
        responses=StudentGuardianRelationshipPageSerializer,
    ),
    post=extend_schema(operation_id="student_guardian_relationships_create"),
)
class RelationshipListCreateView(TenantListCreateView):
    model = StudentGuardianRelationship
    queryset = StudentGuardianRelationship.objects.none()
    serializer_class = StudentGuardianRelationshipSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    filter_fields = {
        "student_id": "student_id",
        "guardian_id": "guardian_id",
    }

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_relationships(request.user, school_id).select_related(
            "student",
            "guardian",
        )


@extend_schema_view(
    get=extend_schema(operation_id="student_guardian_relationships_retrieve"),
    patch=extend_schema(operation_id="student_guardian_relationships_update"),
)
class RelationshipDetailView(TenantDetailView):
    model = StudentGuardianRelationship
    queryset = StudentGuardianRelationship.objects.none()
    serializer_class = StudentGuardianRelationshipSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    scope_function = staticmethod(visible_relationships)


@extend_schema_view(
    post=extend_schema(operation_id="student_guardian_relationships_archive"),
)
class RelationshipArchiveView(TenantArchiveView):
    model = StudentGuardianRelationship
    serializer_class = StudentGuardianRelationshipSerializer
    write_permissions = STUDENTS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="enrolments_list",
        responses=AnnualEnrolmentPageSerializer,
    ),
    post=extend_schema(operation_id="enrolments_create"),
)
class EnrolmentListCreateView(TenantListCreateView):
    model = AnnualEnrolment
    queryset = AnnualEnrolment.objects.none()
    serializer_class = AnnualEnrolmentSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    filter_fields = {
        "student_id": "student_id",
        "academic_year_id": "academic_year_id",
        "class_id": "school_class_id",
        "status": "status",
    }

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_enrolments(request.user, school_id).select_related(
            "student",
            "academic_year",
            "school_class",
        )


@extend_schema_view(
    get=extend_schema(operation_id="enrolments_retrieve"),
    patch=extend_schema(operation_id="enrolments_update"),
)
class EnrolmentDetailView(TenantDetailView):
    model = AnnualEnrolment
    queryset = AnnualEnrolment.objects.none()
    serializer_class = AnnualEnrolmentSerializer
    read_permissions = STUDENTS_READ
    write_permissions = STUDENTS_WRITE
    scope_function = staticmethod(visible_enrolments)


@extend_schema_view(post=extend_schema(operation_id="enrolments_archive"))
class EnrolmentArchiveView(TenantArchiveView):
    model = AnnualEnrolment
    serializer_class = AnnualEnrolmentSerializer
    write_permissions = STUDENTS_WRITE


@extend_schema_view(
    get=extend_schema(
        operation_id="class_teacher_assignments_list",
        responses=ClassTeacherAssignmentPageSerializer,
    ),
    post=extend_schema(operation_id="class_teacher_assignments_create"),
)
class TeacherAssignmentListCreateView(TenantListCreateView):
    model = ClassTeacherAssignment
    queryset = ClassTeacherAssignment.objects.none()
    serializer_class = ClassTeacherAssignmentSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    filter_fields = {
        "class_id": "school_class_id",
        "teacher_id": "teacher_id",
    }

    def scoped_queryset(self, request: Request, school_id: UUID) -> QuerySet[Any]:
        return visible_teacher_assignments(request.user, school_id).select_related(
            "teacher",
            "school_class",
        )


@extend_schema_view(
    get=extend_schema(operation_id="class_teacher_assignments_retrieve"),
    patch=extend_schema(operation_id="class_teacher_assignments_update"),
)
class TeacherAssignmentDetailView(TenantDetailView):
    model = ClassTeacherAssignment
    queryset = ClassTeacherAssignment.objects.none()
    serializer_class = ClassTeacherAssignmentSerializer
    read_permissions = ACADEMICS_READ
    write_permissions = ACADEMICS_WRITE
    scope_function = staticmethod(visible_teacher_assignments)


@extend_schema_view(
    post=extend_schema(operation_id="class_teacher_assignments_archive"),
)
class TeacherAssignmentArchiveView(TenantArchiveView):
    model = ClassTeacherAssignment
    serializer_class = ClassTeacherAssignmentSerializer
    write_permissions = ACADEMICS_WRITE


class StudentImportTemplateView(APIView):
    @extend_schema(
        operation_id="student_imports_template",
        responses={(200, "text/csv"): bytes},
    )
    def get(self, request: Request, school_id: UUID) -> HttpResponse:
        _activate(request, school_id, IMPORTS_WRITE)
        response = HttpResponse(csv_template(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="flexschools-students.csv"'
        return response


class StudentImportListCreateView(APIView):
    @extend_schema(
        operation_id="student_imports_list",
        responses=StudentImportJobPageSerializer,
    )
    def get(self, request: Request, school_id: UUID) -> Response:
        _activate(request, school_id, IMPORTS_WRITE)
        queryset = StudentImportJob.objects.filter(school_id=school_id).order_by(
            "-created_at",
            "-id",
        )
        paginator = StableCursorPagination()
        page = cast(list[Any], paginator.paginate_queryset(queryset, request))
        return paginator.get_paginated_response(
            list(StudentImportJobSerializer(page, many=True).data)
        )

    @extend_schema(
        operation_id="student_imports_create",
        request=ImportUploadSerializer,
        responses={202: StudentImportJobSerializer},
    )
    def post(self, request: Request, school_id: UUID) -> Response:
        _activate(request, school_id, IMPORTS_WRITE)
        serializer = ImportUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = create_import_job(
            school_id=school_id,
            actor=request.user,
            upload=serializer.validated_data["file"],
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(
            StudentImportJobSerializer(job).data,
            status=status.HTTP_202_ACCEPTED,
        )


class StudentImportDetailView(APIView):
    @extend_schema(
        operation_id="student_imports_retrieve",
        responses=StudentImportJobSerializer,
    )
    def get(self, request: Request, school_id: UUID, import_id: UUID) -> Response:
        _activate(request, school_id, IMPORTS_WRITE)
        try:
            job = StudentImportJob.objects.get(id=import_id, school_id=school_id)
        except StudentImportJob.DoesNotExist as exc:
            raise NotFoundError(message="Import job was not found.") from exc
        return Response(StudentImportJobSerializer(job).data)


class StudentImportRowsView(APIView):
    @extend_schema(
        operation_id="student_imports_rows_list",
        responses=StudentImportRowPageSerializer,
    )
    def get(self, request: Request, school_id: UUID, import_id: UUID) -> Response:
        _activate(request, school_id, IMPORTS_WRITE)
        if not StudentImportJob.objects.filter(id=import_id, school_id=school_id).exists():
            raise NotFoundError(message="Import job was not found.")
        queryset = StudentImportRow.objects.filter(
            school_id=school_id,
            import_job_id=import_id,
        ).order_by("row_number", "id")
        row_status = request.query_params.get("status")
        if row_status:
            queryset = queryset.filter(status=row_status)
        paginator = StableCursorPagination()
        paginator.ordering = ("row_number", "id")
        page = cast(list[Any], paginator.paginate_queryset(queryset, request))
        return paginator.get_paginated_response(
            list(StudentImportRowSerializer(page, many=True).data)
        )


class StudentImportConfirmView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        operation_id="student_imports_confirm",
        request=ImportConfirmSerializer,
        responses=ImportConfirmationResultSerializer,
    )
    def post(self, request: Request, school_id: UUID, import_id: UUID) -> Response:
        _activate(request, school_id, IMPORTS_WRITE)
        serializer = ImportConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = confirm_import(
            import_id=import_id,
            school_id=school_id,
            actor=request.user,
            preview_version=serializer.validated_data["preview_version"],
            idempotency_key=request.headers.get("Idempotency-Key", ""),
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(result)


class StudentImportErrorsExportView(APIView):
    throttle_scope = "exports"

    @extend_schema(
        operation_id="student_imports_errors_export",
        responses={(200, "text/csv"): bytes},
    )
    def get(
        self,
        request: Request,
        school_id: UUID,
        import_id: UUID,
    ) -> HttpResponse:
        _activate(request, school_id, IMPORTS_WRITE)
        try:
            job = StudentImportJob.objects.get(id=import_id, school_id=school_id)
        except StudentImportJob.DoesNotExist as exc:
            raise NotFoundError(message="Import job was not found.") from exc
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        timestamp = datetime.now().strftime("%Y%m%dT%H%M%SZ")
        response["Content-Disposition"] = (
            f'attachment; filename="student-import-errors-{timestamp}.csv"'
        )
        writer = csv.writer(response, lineterminator="\n")
        writer.writerow(["row_number", "field", "code", "message"])
        for row in job.rows.filter(status="error").order_by("row_number"):
            for error in row.errors:
                writer.writerow(
                    [
                        row.row_number,
                        error.get("field", ""),
                        error.get("code", ""),
                        error.get("message", ""),
                    ]
                )
        audit_mutation(
            instance=job,
            actor=request.user,
            action="academics.student_import.errors_exported",
            request_id=request_id(request),
            ip_address=source_ip(request),
            metadata={"error_rows": job.error_rows},
        )
        return response
