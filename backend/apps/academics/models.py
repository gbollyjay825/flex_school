from __future__ import annotations

import uuid
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel
from apps.identity.models import School


class AcademicYearStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    ACTIVE = "active", "Active"
    CLOSED = "closed", "Closed"


class StudentStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    WITHDRAWN = "withdrawn", "Withdrawn"
    GRADUATED = "graduated", "Graduated"


class Gender(models.TextChoices):
    FEMALE = "female", "Female"
    MALE = "male", "Male"
    OTHER = "other", "Other"
    NOT_SPECIFIED = "not_specified", "Not specified"


class RelationshipType(models.TextChoices):
    MOTHER = "mother", "Mother"
    FATHER = "father", "Father"
    GUARDIAN = "guardian", "Guardian"
    SIBLING = "sibling", "Sibling"
    OTHER = "other", "Other"


class EnrolmentStatus(models.TextChoices):
    ENROLLED = "enrolled", "Enrolled"
    COMPLETED = "completed", "Completed"
    WITHDRAWN = "withdrawn", "Withdrawn"


class ImportStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    PREVIEW_READY = "preview_ready", "Preview ready"
    CONFIRMING = "confirming", "Confirming"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    STALE = "stale", "Stale"


class ImportRowStatus(models.TextChoices):
    VALID = "valid", "Valid"
    ERROR = "error", "Error"


class TenantModel(TimeStampedUUIDModel):
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="+")

    class Meta:
        abstract = True


class ArchiveableTenantModel(TenantModel):
    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    archived_reason = models.TextField(blank=True)

    class Meta:
        abstract = True

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        del args, kwargs
        raise RuntimeError("Academic records must be archived rather than deleted")


class AcademicYear(ArchiveableTenantModel):
    name = models.CharField(max_length=40)
    starts_on = models.DateField()
    ends_on = models.DateField()
    status = models.CharField(
        max_length=16,
        choices=AcademicYearStatus.choices,
        default=AcademicYearStatus.DRAFT,
        db_index=True,
    )

    class Meta:
        db_table = "academics_academic_years"
        ordering = ("-starts_on", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "name"],
                name="uq_academic_year_school_name",
            ),
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_academic_year_id_school",
            ),
            models.CheckConstraint(
                condition=Q(ends_on__gt=models.F("starts_on")),
                name="ck_academic_year_dates",
            ),
            models.UniqueConstraint(
                fields=["school"],
                condition=Q(status=AcademicYearStatus.ACTIVE, archived_at__isnull=True),
                name="uq_active_academic_year_school",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "archived_at", "starts_on"],
                name="idx_acad_year_school_active",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = " ".join(self.name.split())
        super().save(*args, **kwargs)


class Term(ArchiveableTenantModel):
    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="terms",
    )
    name = models.CharField(max_length=80)
    code = models.SlugField(max_length=40)
    sequence = models.PositiveSmallIntegerField()
    starts_on = models.DateField()
    ends_on = models.DateField()

    class Meta:
        db_table = "academics_terms"
        ordering = ("academic_year__starts_on", "sequence", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "academic_year", "code"],
                name="uq_term_school_year_code",
            ),
            models.UniqueConstraint(
                fields=["school", "academic_year", "sequence"],
                name="uq_term_school_year_sequence",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_term_id_school"),
            models.CheckConstraint(
                condition=Q(ends_on__gt=models.F("starts_on")),
                name="ck_term_dates",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "academic_year", "archived_at"],
                name="idx_term_school_year_active",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.academic_year_id and self.school_id != self.academic_year.school_id:
            raise ValidationError({"academic_year_id": "Academic year belongs to another school."})
        if self.academic_year_id and (
            self.starts_on < self.academic_year.starts_on
            or self.ends_on > self.academic_year.ends_on
        ):
            raise ValidationError({"ends_on": "Term dates must fall within the academic year."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = " ".join(self.name.split())
        self.code = self.code.strip().lower()
        super().save(*args, **kwargs)


class YearGroup(ArchiveableTenantModel):
    name = models.CharField(max_length=100)
    code = models.SlugField(max_length=40)
    sequence = models.PositiveSmallIntegerField()

    class Meta:
        db_table = "academics_year_groups"
        ordering = ("sequence", "name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "code"],
                name="uq_year_group_school_code",
            ),
            models.UniqueConstraint(
                fields=["school", "sequence"],
                name="uq_year_group_school_sequence",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_year_group_id_school"),
        ]
        indexes = [
            models.Index(
                fields=["school", "archived_at", "sequence"],
                name="idx_year_group_school_active",
            )
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = " ".join(self.name.split())
        self.code = self.code.strip().lower()
        super().save(*args, **kwargs)


class SchoolClass(ArchiveableTenantModel):
    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="classes",
    )
    year_group = models.ForeignKey(
        YearGroup,
        on_delete=models.PROTECT,
        related_name="classes",
    )
    name = models.CharField(max_length=100)
    code = models.SlugField(max_length=60)
    capacity = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = "academics_classes"
        ordering = ("year_group__sequence", "name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "academic_year", "code"],
                name="uq_class_school_year_code",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_class_id_school"),
            models.CheckConstraint(
                condition=Q(capacity__isnull=True) | Q(capacity__gt=0),
                name="ck_class_capacity_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "academic_year", "archived_at"],
                name="idx_class_school_year_active",
            ),
            models.Index(
                fields=["school", "year_group", "archived_at"],
                name="idx_class_school_group_active",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.academic_year_id and self.school_id != self.academic_year.school_id:
            raise ValidationError({"academic_year_id": "Academic year belongs to another school."})
        if self.year_group_id and self.school_id != self.year_group.school_id:
            raise ValidationError({"year_group_id": "Year group belongs to another school."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name = " ".join(self.name.split())
        self.code = self.code.strip().lower()
        super().save(*args, **kwargs)


class Student(ArchiveableTenantModel):
    student_number = models.CharField(max_length=80)
    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(
        max_length=20,
        choices=Gender.choices,
        default=Gender.NOT_SPECIFIED,
    )
    status = models.CharField(
        max_length=20,
        choices=StudentStatus.choices,
        default=StudentStatus.ACTIVE,
        db_index=True,
    )

    class Meta:
        db_table = "academics_students"
        ordering = ("last_name", "first_name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "student_number"],
                name="uq_student_school_number",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_student_id_school"),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "archived_at"],
                name="idx_student_school_status",
            ),
            models.Index(
                fields=["school", "last_name", "first_name"],
                name="idx_student_school_name",
            ),
        ]

    @property
    def full_name(self) -> str:
        return " ".join(
            item for item in (self.first_name, self.middle_name, self.last_name) if item
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.student_number = self.student_number.strip()
        self.first_name = " ".join(self.first_name.split())
        self.middle_name = " ".join(self.middle_name.split())
        self.last_name = " ".join(self.last_name.split())
        super().save(*args, **kwargs)


class Guardian(ArchiveableTenantModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="guardian_profiles",
    )
    full_name = models.CharField(max_length=200)
    email = models.EmailField(max_length=320, blank=True)
    normalized_email = models.EmailField(max_length=320, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    normalized_phone = models.CharField(max_length=16, blank=True)

    class Meta:
        db_table = "academics_guardians"
        ordering = ("full_name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "normalized_email"],
                condition=~Q(normalized_email=""),
                name="uq_guardian_school_email",
            ),
            models.UniqueConstraint(
                fields=["school", "normalized_phone"],
                condition=~Q(normalized_phone=""),
                name="uq_guardian_school_phone",
            ),
            models.UniqueConstraint(
                fields=["school", "user"],
                condition=Q(user__isnull=False),
                name="uq_guardian_school_user",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_guardian_id_school"),
        ]
        indexes = [
            models.Index(
                fields=["school", "archived_at", "full_name"],
                name="idx_guardian_school_active",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if not self.normalized_email and not self.normalized_phone:
            raise ValidationError("A guardian requires an email address or phone number.")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.full_name = " ".join(self.full_name.split())
        self.email = self.email.strip()
        self.normalized_email = self.normalized_email.strip().lower()
        self.phone = self.phone.strip()
        self.normalized_phone = self.normalized_phone.strip()
        super().save(*args, **kwargs)


class StudentGuardianRelationship(ArchiveableTenantModel):
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="guardian_relationships",
    )
    guardian = models.ForeignKey(
        Guardian,
        on_delete=models.PROTECT,
        related_name="student_relationships",
    )
    relationship_type = models.CharField(
        max_length=20,
        choices=RelationshipType.choices,
        default=RelationshipType.GUARDIAN,
    )
    is_primary_contact = models.BooleanField(default=False)
    is_billing_contact = models.BooleanField(default=False)
    is_pickup_authorized = models.BooleanField(default=False)

    class Meta:
        db_table = "academics_student_guardians"
        ordering = ("-is_primary_contact", "guardian__full_name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "student", "guardian"],
                name="uq_student_guardian_relationship",
            ),
            models.UniqueConstraint(
                fields=["school", "student"],
                condition=Q(is_primary_contact=True, archived_at__isnull=True),
                name="uq_student_primary_guardian",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_relationship_id_school"),
        ]
        indexes = [
            models.Index(
                fields=["school", "student", "archived_at"],
                name="idx_relation_school_student",
            ),
            models.Index(
                fields=["school", "guardian", "archived_at"],
                name="idx_relation_school_guardian",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.student_id and self.school_id != self.student.school_id:
            raise ValidationError({"student_id": "Student belongs to another school."})
        if self.guardian_id and self.school_id != self.guardian.school_id:
            raise ValidationError({"guardian_id": "Guardian belongs to another school."})


class AnnualEnrolment(ArchiveableTenantModel):
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="enrolments")
    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="enrolments",
    )
    school_class = models.ForeignKey(
        SchoolClass,
        on_delete=models.PROTECT,
        related_name="enrolments",
    )
    status = models.CharField(
        max_length=20,
        choices=EnrolmentStatus.choices,
        default=EnrolmentStatus.ENROLLED,
        db_index=True,
    )
    enrolled_on = models.DateField()
    left_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "academics_enrolments"
        ordering = ("-academic_year__starts_on", "student__last_name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "student", "academic_year"],
                name="uq_enrolment_school_student_year",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_enrolment_id_school"),
            models.CheckConstraint(
                condition=Q(left_on__isnull=True) | Q(left_on__gte=models.F("enrolled_on")),
                name="ck_enrolment_dates",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "academic_year", "school_class", "status"],
                name="idx_enrolment_class_status",
            )
        ]

    def clean(self) -> None:
        super().clean()
        related = (self.student, self.academic_year, self.school_class)
        if any(item.school_id != self.school_id for item in related):
            raise ValidationError("All enrolment records must belong to the same school.")
        if self.school_class.academic_year_id != self.academic_year_id:
            raise ValidationError(
                {"school_class_id": "Class does not belong to this academic year."}
            )


class ClassTeacherAssignment(ArchiveableTenantModel):
    school_class = models.ForeignKey(
        SchoolClass,
        on_delete=models.PROTECT,
        related_name="teacher_assignments",
    )
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="academic_class_assignments",
    )

    class Meta:
        db_table = "academics_class_teachers"
        ordering = ("school_class__name", "teacher__full_name", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "school_class", "teacher"],
                name="uq_class_teacher_assignment",
            ),
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_class_teacher_id_school",
            ),
        ]
        indexes = [
            models.Index(
                fields=["school", "teacher", "archived_at"],
                name="idx_class_teacher_user_active",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.school_class_id and self.school_id != self.school_class.school_id:
            raise ValidationError({"school_class_id": "Class belongs to another school."})


class AcademicDataRevision(TenantModel):
    version = models.PositiveBigIntegerField(default=0)

    class Meta:
        db_table = "academics_data_revisions"
        constraints = [
            models.UniqueConstraint(fields=["school"], name="uq_academic_revision_school"),
            models.UniqueConstraint(
                fields=["id", "school"],
                name="uq_academic_revision_id_school",
            ),
        ]


def student_import_upload_path(instance: StudentImportJob, filename: str) -> str:
    del filename
    return f"private/schools/{instance.school_id}/academic-imports/{instance.id}/{uuid.uuid4()}.csv"


class StudentImportJob(TenantModel):
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_import_jobs",
    )
    status = models.CharField(
        max_length=24,
        choices=ImportStatus.choices,
        default=ImportStatus.QUEUED,
        db_index=True,
    )
    source_file = models.FileField(upload_to=student_import_upload_path, max_length=500)
    source_filename = models.CharField(max_length=255)
    source_content_type = models.CharField(max_length=120)
    source_size_bytes = models.PositiveIntegerField()
    source_sha256 = models.CharField(max_length=64)
    preview_version = models.UUIDField(default=uuid.uuid4, editable=False)
    preview_revision = models.PositiveBigIntegerField(null=True, blank=True)
    previewed_at = models.DateTimeField(null=True, blank=True)
    stale_after = models.DateTimeField(null=True, blank=True)
    total_rows = models.PositiveIntegerField(default=0)
    processed_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    error_rows = models.PositiveIntegerField(default=0)
    confirmation_key_digest = models.CharField(max_length=64, blank=True)
    confirmation_request_digest = models.CharField(max_length=64, blank=True)
    confirmation_result = models.JSONField(default=dict, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=100, blank=True)
    error_detail = models.TextField(blank=True)

    class Meta:
        db_table = "academics_student_import_jobs"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "source_sha256"],
                condition=Q(
                    status__in=[
                        ImportStatus.QUEUED,
                        ImportStatus.PROCESSING,
                        ImportStatus.PREVIEW_READY,
                    ]
                ),
                name="uq_active_import_school_hash",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_import_job_id_school"),
        ]
        indexes = [
            models.Index(
                fields=["school", "status", "created_at"],
                name="idx_import_school_status",
            )
        ]


class StudentImportRow(TenantModel):
    import_job = models.ForeignKey(
        StudentImportJob,
        on_delete=models.PROTECT,
        related_name="rows",
    )
    row_number = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=ImportRowStatus.choices)
    normalized_data = models.JSONField(default=dict)
    errors = models.JSONField(default=list)
    proposed_action = models.CharField(max_length=128, blank=True)

    class Meta:
        db_table = "academics_student_import_rows"
        ordering = ("row_number", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["school", "import_job", "row_number"],
                name="uq_import_row_job_number",
            ),
            models.UniqueConstraint(fields=["id", "school"], name="uq_import_row_id_school"),
        ]
        indexes = [
            models.Index(
                fields=["school", "import_job", "status"],
                name="idx_import_row_status",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.import_job_id and self.school_id != self.import_job.school_id:
            raise ValidationError({"import_job_id": "Import job belongs to another school."})
