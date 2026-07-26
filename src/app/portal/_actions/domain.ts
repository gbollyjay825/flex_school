"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type {
  BillingDocument,
  FeeSchedule,
  Guardian,
  InvoiceBatch,
  PublicPaymentLink,
  PublicPaymentLinkCreated,
  ReportExport,
  StudentImportJob,
} from "@/generated/django";
import { DjangoApiError } from "@/lib/server/django-api";
import {
  assertFamilyInvoiceAccess,
  assertFamilyStudentAccess,
} from "@/lib/server/family-access";
import { portalSchoolApiRequest } from "@/lib/server/portal-api";

const mutationIdPattern = /^[A-Za-z0-9_-]{8,200}$/;
const academicResources = new Set([
  "academic-years",
  "terms",
  "year-groups",
  "classes",
]);

function field(formData: FormData, name: string, maxLength = 500): string {
  const value = formData.get(name);
  if (typeof value !== "string") return "";
  return value.trim().slice(0, maxLength);
}

function requiredField(
  formData: FormData,
  name: string,
  maxLength = 500,
): string {
  const value = field(formData, name, maxLength);
  if (!value) throw new Error(`${name.replaceAll("_", " ")} is required.`);
  return value;
}

function integerField(
  formData: FormData,
  name: string,
  options: { max?: number; min?: number } = {},
): number {
  const raw = requiredField(formData, name, 20);
  if (!/^-?\d+$/.test(raw)) {
    throw new Error(`${name.replaceAll("_", " ")} must be a whole number.`);
  }
  const value = Number(raw);
  const min = options.min ?? Number.MIN_SAFE_INTEGER;
  const max = options.max ?? Number.MAX_SAFE_INTEGER;
  if (!Number.isSafeInteger(value) || value < min || value > max) {
    throw new Error(`${name.replaceAll("_", " ")} is outside the allowed range.`);
  }
  return value;
}

function amountKobo(formData: FormData, name: string): number {
  const raw = requiredField(formData, name, 32);
  if (!/^\d{1,12}(?:\.\d{1,2})?$/.test(raw)) {
    throw new Error(`${name.replaceAll("_", " ")} must be a valid naira amount.`);
  }
  const [naira, kobo = ""] = raw.split(".");
  const value = Number(naira) * 100 + Number(kobo.padEnd(2, "0"));
  if (!Number.isSafeInteger(value) || value <= 0) {
    throw new Error(`${name.replaceAll("_", " ")} must be greater than zero.`);
  }
  return value;
}

function mutationKey(formData: FormData, suffix: string): string {
  const supplied = field(formData, "mutation_id", 200);
  const base = mutationIdPattern.test(supplied)
    ? supplied
    : crypto.randomUUID();
  if (base !== supplied) formData.set("mutation_id", base);
  return `${base}-${suffix}`.slice(0, 200);
}

function retryMutationId(
  formData: FormData,
  error: unknown,
): Record<string, string> | undefined {
  const supplied = field(formData, "mutation_id", 200);
  if (!mutationIdPattern.test(supplied) || !(error instanceof DjangoApiError)) {
    return undefined;
  }
  const outcomeIsUncertain =
    error.status >= 500 ||
    [
      "api_unavailable",
      "idempotency_request_in_progress",
      "invalid_api_response",
    ].includes(error.code);
  return outcomeIsUncertain ? { retry_mutation_id: supplied } : undefined;
}

function safeReturnTo(formData: FormData, fallback: string): string {
  const candidate = field(formData, "return_to", 1_500) || fallback;
  try {
    const parsed = new URL(candidate, "https://portal.flexschools.invalid");
    if (
      parsed.origin !== "https://portal.flexschools.invalid" ||
      !parsed.pathname.startsWith("/portal")
    ) {
      return fallback;
    }
    parsed.searchParams.delete("notice");
    parsed.searchParams.delete("error");
    parsed.searchParams.delete("request_id");
    parsed.searchParams.delete("retry_mutation_id");
    return `${parsed.pathname}${parsed.search}`;
  } catch {
    return fallback;
  }
}

function resultLocation(
  returnTo: string,
  result: { error?: string; notice?: string; requestId?: string },
  extras?: Record<string, string>,
): string {
  const parsed = new URL(returnTo, "https://portal.flexschools.invalid");
  if (result.error) parsed.searchParams.set("error", result.error);
  if (result.notice) parsed.searchParams.set("notice", result.notice);
  if (result.requestId) {
    parsed.searchParams.set("request_id", result.requestId);
  }
  for (const [key, value] of Object.entries(extras ?? {})) {
    parsed.searchParams.set(key, value);
  }
  return `${parsed.pathname}${parsed.search}`;
}

async function schoolMutation<T>(
  suffix: `/${string}`,
  options: {
    body?: BodyInit;
    idempotencyKey: string;
    method?: "DELETE" | "PATCH" | "POST";
    permission: string;
  },
): Promise<T> {
  return portalSchoolApiRequest<T>(suffix, {
    method: options.method ?? "POST",
    body: options.body,
    idempotencyKey: options.idempotencyKey,
    requiredPermission: options.permission,
  });
}

async function completeMutation(
  formData: FormData,
  options: {
    fallback: string;
    notice: string;
    revalidate: string[];
    task: () => Promise<unknown>;
  },
): Promise<never> {
  const returnTo = safeReturnTo(formData, options.fallback);
  let result: { error?: string; notice?: string; requestId?: string };
  let extras: Record<string, string> | undefined;
  try {
    await options.task();
    result = { notice: options.notice };
  } catch (error) {
    result = {
      error:
        error instanceof Error
          ? error.message
          : "The requested action could not be completed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
    extras = retryMutationId(formData, error);
  }
  for (const path of options.revalidate) revalidatePath(path);
  redirect(resultLocation(returnTo, result, extras));
}

export async function createAcademicYearAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Academic year created.",
    revalidate: ["/portal/academics"],
    task: () =>
      schoolMutation("/academic-years", {
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "academic-year"),
        body: JSON.stringify({
          name: requiredField(formData, "name", 40),
          starts_on: requiredField(formData, "starts_on", 10),
          ends_on: requiredField(formData, "ends_on", 10),
          status: field(formData, "status", 20) || "draft",
        }),
      }),
  });
}

export async function updateAcademicYearAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Academic year updated.",
    revalidate: ["/portal/academics", "/portal"],
    task: () => {
      const academicYearId = requiredField(
        formData,
        "academic_year_id",
        36,
      );
      const status = requiredField(formData, "status", 20);
      if (!["draft", "active", "closed"].includes(status)) {
        throw new Error("Academic year status is invalid.");
      }
      return schoolMutation(
        `/academic-years/${encodeURIComponent(academicYearId)}`,
        {
          method: "PATCH",
          permission: "school.academics.manage",
          idempotencyKey: mutationKey(formData, "update-academic-year"),
          body: JSON.stringify({
            name: requiredField(formData, "name", 40),
            starts_on: requiredField(formData, "starts_on", 10),
            ends_on: requiredField(formData, "ends_on", 10),
            status,
          }),
        },
      );
    },
  });
}

export async function createTermAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Term created.",
    revalidate: ["/portal/academics"],
    task: () =>
      schoolMutation("/terms", {
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "term"),
        body: JSON.stringify({
          academic_year_id: requiredField(formData, "academic_year_id", 36),
          name: requiredField(formData, "name", 80),
          code: requiredField(formData, "code", 40),
          sequence: integerField(formData, "sequence", { min: 1, max: 100 }),
          starts_on: requiredField(formData, "starts_on", 10),
          ends_on: requiredField(formData, "ends_on", 10),
        }),
      }),
  });
}

export async function updateTermAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Term updated.",
    revalidate: ["/portal/academics"],
    task: () => {
      const termId = requiredField(formData, "term_id", 36);
      return schoolMutation(`/terms/${encodeURIComponent(termId)}`, {
        method: "PATCH",
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "update-term"),
        body: JSON.stringify({
          academic_year_id: requiredField(
            formData,
            "academic_year_id",
            36,
          ),
          name: requiredField(formData, "name", 80),
          code: requiredField(formData, "code", 40),
          sequence: integerField(formData, "sequence", {
            min: 1,
            max: 100,
          }),
          starts_on: requiredField(formData, "starts_on", 10),
          ends_on: requiredField(formData, "ends_on", 10),
        }),
      });
    },
  });
}

export async function createYearGroupAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Year group created.",
    revalidate: ["/portal/academics"],
    task: () =>
      schoolMutation("/year-groups", {
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "year-group"),
        body: JSON.stringify({
          name: requiredField(formData, "name", 100),
          code: requiredField(formData, "code", 40),
          sequence: integerField(formData, "sequence", { min: 1, max: 1_000 }),
        }),
      }),
  });
}

export async function updateYearGroupAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Year group updated.",
    revalidate: ["/portal/academics"],
    task: () => {
      const yearGroupId = requiredField(formData, "year_group_id", 36);
      return schoolMutation(
        `/year-groups/${encodeURIComponent(yearGroupId)}`,
        {
          method: "PATCH",
          permission: "school.academics.manage",
          idempotencyKey: mutationKey(formData, "update-year-group"),
          body: JSON.stringify({
            name: requiredField(formData, "name", 100),
            code: requiredField(formData, "code", 40),
            sequence: integerField(formData, "sequence", {
              min: 1,
              max: 1_000,
            }),
          }),
        },
      );
    },
  });
}

export async function createClassAction(formData: FormData) {
  const capacity = field(formData, "capacity", 10);
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Class created.",
    revalidate: ["/portal/academics", "/portal"],
    task: () =>
      schoolMutation("/classes", {
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "class"),
        body: JSON.stringify({
          academic_year_id: requiredField(formData, "academic_year_id", 36),
          year_group_id: requiredField(formData, "year_group_id", 36),
          name: requiredField(formData, "name", 100),
          code: requiredField(formData, "code", 60),
          capacity: capacity
            ? integerField(formData, "capacity", { min: 1, max: 10_000 })
            : null,
        }),
      }),
  });
}

export async function updateClassAction(formData: FormData) {
  const capacity = field(formData, "capacity", 10);
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Class updated.",
    revalidate: ["/portal/academics", "/portal"],
    task: () => {
      const classId = requiredField(formData, "class_id", 36);
      return schoolMutation(`/classes/${encodeURIComponent(classId)}`, {
        method: "PATCH",
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "update-class"),
        body: JSON.stringify({
          academic_year_id: requiredField(
            formData,
            "academic_year_id",
            36,
          ),
          year_group_id: requiredField(formData, "year_group_id", 36),
          name: requiredField(formData, "name", 100),
          code: requiredField(formData, "code", 60),
          capacity: capacity
            ? integerField(formData, "capacity", {
                min: 1,
                max: 10_000,
              })
            : null,
        }),
      });
    },
  });
}

export async function archiveAcademicRecordAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Academic record archived.",
    revalidate: ["/portal/academics", "/portal"],
    task: () => {
      const resource = requiredField(formData, "resource", 40);
      const objectId = requiredField(formData, "object_id", 36);
      if (!academicResources.has(resource)) {
        throw new Error("Academic resource is invalid.");
      }
      return schoolMutation(`/${resource}/${encodeURIComponent(objectId)}/archive`, {
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "archive"),
        body: JSON.stringify({
          reason: requiredField(formData, "reason", 1_000),
        }),
      });
    },
  });
}

export async function createStudentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Student created.",
    revalidate: ["/portal/students", "/portal"],
    task: () =>
      schoolMutation("/students", {
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "student"),
        body: JSON.stringify({
          student_number: requiredField(formData, "student_number", 100),
          first_name: requiredField(formData, "first_name", 150),
          middle_name: field(formData, "middle_name", 150),
          last_name: requiredField(formData, "last_name", 150),
          date_of_birth: field(formData, "date_of_birth", 10) || null,
          gender: field(formData, "gender", 20) || "not_specified",
          status: "active",
        }),
      }),
  });
}

export async function updateStudentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Student updated.",
    revalidate: ["/portal/students", "/portal"],
    task: () => {
      const studentId = requiredField(formData, "student_id", 36);
      return schoolMutation(`/students/${encodeURIComponent(studentId)}`, {
        method: "PATCH",
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "update-student"),
        body: JSON.stringify({
          student_number: requiredField(formData, "student_number", 100),
          first_name: requiredField(formData, "first_name", 150),
          middle_name: field(formData, "middle_name", 150),
          last_name: requiredField(formData, "last_name", 150),
          date_of_birth: field(formData, "date_of_birth", 10) || null,
          gender: field(formData, "gender", 20) || "not_specified",
          status: field(formData, "status", 20) || "active",
        }),
      });
    },
  });
}

export async function archiveStudentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Student archived.",
    revalidate: ["/portal/students", "/portal"],
    task: () => {
      const studentId = requiredField(formData, "student_id", 36);
      return schoolMutation(`/students/${encodeURIComponent(studentId)}/archive`, {
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "archive-student"),
        body: JSON.stringify({
          reason: requiredField(formData, "reason", 1_000),
        }),
      });
    },
  });
}

export async function createGuardianAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Guardian created and linked.",
    revalidate: ["/portal/students"],
    task: async () => {
      const guardian = await schoolMutation<Guardian>("/guardians", {
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "guardian"),
        body: JSON.stringify({
          full_name: requiredField(formData, "full_name", 200),
          email: field(formData, "email", 254),
          phone: field(formData, "phone", 32),
        }),
      });
      const studentId = requiredField(formData, "student_id", 36);
      await schoolMutation("/student-guardian-relationships", {
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "guardian-link"),
        body: JSON.stringify({
          student_id: studentId,
          guardian_id: guardian.id,
          relationship_type:
            field(formData, "relationship_type", 20) || "guardian",
          is_primary_contact: field(formData, "is_primary_contact") === "on",
          is_billing_contact: field(formData, "is_billing_contact") === "on",
          is_pickup_authorized:
            field(formData, "is_pickup_authorized") === "on",
        }),
      });
    },
  });
}

export async function updateGuardianAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Guardian updated.",
    revalidate: ["/portal/students"],
    task: () => {
      const guardianId = requiredField(formData, "guardian_id", 36);
      return schoolMutation(`/guardians/${encodeURIComponent(guardianId)}`, {
        method: "PATCH",
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "update-guardian"),
        body: JSON.stringify({
          full_name: requiredField(formData, "full_name", 200),
          email: field(formData, "email", 254),
          phone: field(formData, "phone", 32),
        }),
      });
    },
  });
}

export async function archiveGuardianAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Guardian archived.",
    revalidate: ["/portal/students"],
    task: () => {
      const guardianId = requiredField(formData, "guardian_id", 36);
      return schoolMutation(
        `/guardians/${encodeURIComponent(guardianId)}/archive`,
        {
          permission: "school.students.manage",
          idempotencyKey: mutationKey(formData, "archive-guardian"),
          body: JSON.stringify({
            reason: requiredField(formData, "reason", 1_000),
          }),
        },
      );
    },
  });
}

export async function linkExistingGuardianAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Guardian linked to student.",
    revalidate: ["/portal/students"],
    task: () =>
      schoolMutation("/student-guardian-relationships", {
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "link-existing-guardian"),
        body: JSON.stringify({
          student_id: requiredField(formData, "student_id", 36),
          guardian_id: requiredField(formData, "guardian_id", 36),
          relationship_type:
            field(formData, "relationship_type", 20) || "guardian",
          is_primary_contact: field(formData, "is_primary_contact") === "on",
          is_billing_contact: field(formData, "is_billing_contact") === "on",
          is_pickup_authorized:
            field(formData, "is_pickup_authorized") === "on",
        }),
      }),
  });
}

export async function archiveGuardianRelationshipAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/students",
    notice: "Guardian relationship archived.",
    revalidate: ["/portal/students"],
    task: () => {
      const relationshipId = requiredField(formData, "relationship_id", 36);
      return schoolMutation(
        `/student-guardian-relationships/${encodeURIComponent(relationshipId)}/archive`,
        {
          permission: "school.students.manage",
          idempotencyKey: mutationKey(formData, "archive-guardian-link"),
          body: JSON.stringify({
            reason: requiredField(formData, "reason", 1_000),
          }),
        },
      );
    },
  });
}

export async function createEnrolmentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Annual enrolment created.",
    revalidate: ["/portal/academics", "/portal/students", "/portal"],
    task: () =>
      schoolMutation("/enrolments", {
        permission: "school.students.manage",
        idempotencyKey: mutationKey(formData, "enrolment"),
        body: JSON.stringify({
          student_id: requiredField(formData, "student_id", 36),
          academic_year_id: requiredField(formData, "academic_year_id", 36),
          school_class_id: requiredField(formData, "school_class_id", 36),
          status: field(formData, "status", 20) || "enrolled",
          enrolled_on: requiredField(formData, "enrolled_on", 10),
          left_on: field(formData, "left_on", 10) || null,
        }),
      }),
  });
}

export async function createTeacherAssignmentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Teacher assigned to class.",
    revalidate: ["/portal/academics"],
    task: () =>
      schoolMutation("/class-teacher-assignments", {
        permission: "school.academics.manage",
        idempotencyKey: mutationKey(formData, "teacher-assignment"),
        body: JSON.stringify({
          school_class_id: requiredField(formData, "school_class_id", 36),
          teacher_id: requiredField(formData, "teacher_id", 36),
        }),
      }),
  });
}

export async function archiveEnrolmentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Annual enrolment archived.",
    revalidate: ["/portal/academics", "/portal/students", "/portal"],
    task: () => {
      const enrolmentId = requiredField(formData, "enrolment_id", 36);
      return schoolMutation(
        `/enrolments/${encodeURIComponent(enrolmentId)}/archive`,
        {
          permission: "school.students.manage",
          idempotencyKey: mutationKey(formData, "archive-enrolment"),
          body: JSON.stringify({
            reason: requiredField(formData, "reason", 1_000),
          }),
        },
      );
    },
  });
}

export async function archiveTeacherAssignmentAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/academics",
    notice: "Teacher assignment archived.",
    revalidate: ["/portal/academics"],
    task: () => {
      const assignmentId = requiredField(formData, "assignment_id", 36);
      return schoolMutation(
        `/class-teacher-assignments/${encodeURIComponent(assignmentId)}/archive`,
        {
          permission: "school.academics.manage",
          idempotencyKey: mutationKey(formData, "archive-teacher-assignment"),
          body: JSON.stringify({
            reason: requiredField(formData, "reason", 1_000),
          }),
        },
      );
    },
  });
}

export async function uploadStudentImportAction(formData: FormData) {
  const returnTo = safeReturnTo(formData, "/portal/imports");
  const upload = formData.get("file");
  let result: { error?: string; notice?: string; requestId?: string };
  let importId = "";
  try {
    if (!(upload instanceof File) || upload.size === 0) {
      throw new Error("Choose a CSV file to upload.");
    }
    const body = new FormData();
    body.set("file", upload);
    const job = await schoolMutation<StudentImportJob>("/student-imports", {
      permission: "school.imports.manage",
      idempotencyKey: mutationKey(formData, "student-import"),
      body,
    });
    importId = job.id;
    result = {
      notice: "CSV accepted. Preview processing has started.",
    };
  } catch (error) {
    result = {
      error:
        error instanceof Error ? error.message : "The CSV could not be uploaded.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
  }
  revalidatePath("/portal/imports");
  redirect(
    resultLocation(
      returnTo,
      result,
      importId ? { import_id: importId } : undefined,
    ),
  );
}

export async function confirmStudentImportAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/imports",
    notice: "CSV import confirmation queued.",
    revalidate: ["/portal/imports", "/portal/students", "/portal"],
    task: () => {
      const importId = requiredField(formData, "import_id", 36);
      return schoolMutation(`/student-imports/${encodeURIComponent(importId)}/confirm`, {
        permission: "school.imports.manage",
        idempotencyKey: mutationKey(formData, "confirm-import"),
        body: JSON.stringify({
          preview_version: requiredField(formData, "preview_version", 100),
        }),
      });
    },
  });
}

export async function createFeeScheduleAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/fees",
    notice: "Draft fee schedule created.",
    revalidate: ["/portal/fees"],
    task: () =>
      schoolMutation<FeeSchedule>("/fee-schedules", {
        permission: "school.fee_schedules.manage",
        idempotencyKey: mutationKey(formData, "fee-schedule"),
        body: JSON.stringify({
          name: requiredField(formData, "name", 200),
          description: field(formData, "description", 2_000),
          scope: field(formData, "scope", 20) || "school",
          target_id: field(formData, "target_id", 36) || null,
          academic_year_id:
            field(formData, "academic_year_id", 36) || null,
          term_id: field(formData, "term_id", 36) || null,
          effective_from: field(formData, "effective_from", 10) || null,
          effective_to: field(formData, "effective_to", 10) || null,
          items: [
            {
              code: requiredField(formData, "item_code", 50),
              name: requiredField(formData, "item_name", 200),
              description: field(formData, "item_description", 1_000),
              amount_kobo: amountKobo(formData, "amount_naira"),
              mandatory: field(formData, "mandatory") === "on",
              sort_order: 1,
            },
          ],
        }),
      }),
  });
}

export async function addFeeItemAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/fees",
    notice: "Fee item added.",
    revalidate: ["/portal/fees"],
    task: () => {
      const scheduleId = requiredField(formData, "schedule_id", 36);
      return schoolMutation(
        `/fee-schedules/${encodeURIComponent(scheduleId)}/items`,
        {
          permission: "school.fee_schedules.manage",
          idempotencyKey: mutationKey(formData, "fee-item"),
          body: JSON.stringify({
            code: requiredField(formData, "item_code", 50),
            name: requiredField(formData, "item_name", 200),
            description: field(formData, "item_description", 1_000),
            amount_kobo: amountKobo(formData, "amount_naira"),
            mandatory: field(formData, "mandatory") === "on",
            sort_order: integerField(formData, "sort_order", {
              min: 0,
              max: 10_000,
            }),
          }),
        },
      );
    },
  });
}

export async function updateFeeItemAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/fees",
    notice: "Fee item updated.",
    revalidate: ["/portal/fees"],
    task: () => {
      const scheduleId = requiredField(formData, "schedule_id", 36);
      const itemId = requiredField(formData, "item_id", 36);
      return schoolMutation(
        `/fee-schedules/${encodeURIComponent(scheduleId)}/items/${encodeURIComponent(itemId)}`,
        {
          method: "PATCH",
          permission: "school.fee_schedules.manage",
          idempotencyKey: mutationKey(formData, "update-fee-item"),
          body: JSON.stringify({
            code: requiredField(formData, "item_code", 50),
            name: requiredField(formData, "item_name", 200),
            description: field(formData, "item_description", 1_000),
            amount_kobo: amountKobo(formData, "amount_naira"),
            mandatory: field(formData, "mandatory") === "on",
            sort_order: integerField(formData, "sort_order", {
              min: 0,
              max: 10_000,
            }),
          }),
        },
      );
    },
  });
}

export async function removeFeeItemAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/fees",
    notice: "Fee item removed from the draft schedule.",
    revalidate: ["/portal/fees"],
    task: () => {
      if (requiredField(formData, "confirmation", 20) !== "REMOVE") {
        throw new Error("Type REMOVE to confirm fee item removal.");
      }
      const scheduleId = requiredField(formData, "schedule_id", 36);
      const itemId = requiredField(formData, "item_id", 36);
      return schoolMutation(
        `/fee-schedules/${encodeURIComponent(scheduleId)}/items/${encodeURIComponent(itemId)}`,
        {
          method: "DELETE",
          permission: "school.fee_schedules.manage",
          idempotencyKey: mutationKey(formData, "remove-fee-item"),
        },
      );
    },
  });
}

export async function publishFeeScheduleAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/fees",
    notice: "Fee schedule published.",
    revalidate: ["/portal/fees"],
    task: () => {
      const scheduleId = requiredField(formData, "schedule_id", 36);
      return schoolMutation(
        `/fee-schedules/${encodeURIComponent(scheduleId)}/publish`,
        {
          permission: "school.fee_schedules.manage",
          idempotencyKey: mutationKey(formData, "publish-fee"),
          body: JSON.stringify({}),
        },
      );
    },
  });
}

export async function createFeeScheduleVersionAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/fees",
    notice: "A new editable schedule version was created.",
    revalidate: ["/portal/fees"],
    task: () => {
      const scheduleId = requiredField(formData, "schedule_id", 36);
      return schoolMutation(
        `/fee-schedules/${encodeURIComponent(scheduleId)}/versions`,
        {
          permission: "school.fee_schedules.manage",
          idempotencyKey: mutationKey(formData, "version-fee"),
          body: JSON.stringify({}),
        },
      );
    },
  });
}

export async function createInvoiceBatchAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/invoices",
    notice: "Invoice batch queued from an authoritative recipient preview.",
    revalidate: ["/portal/invoices", "/portal"],
    task: async () => {
      const studentIds = formData
        .getAll("student_ids")
        .filter((value): value is string => typeof value === "string");
      if (studentIds.length === 0) {
        throw new Error("Select at least one student for the invoice batch.");
      }
      const batch = await schoolMutation<InvoiceBatch>("/invoice-batches", {
        permission: "school.invoices.manage",
        idempotencyKey: mutationKey(formData, "invoice-batch"),
        body: JSON.stringify({
          fee_schedule_id: requiredField(formData, "fee_schedule_id", 36),
          name: requiredField(formData, "name", 200),
          due_date: requiredField(formData, "due_date", 10),
          notes: field(formData, "notes", 5_000),
        }),
      });
      await schoolMutation(`/invoice-batches/${batch.id}/preview`, {
        permission: "school.invoices.manage",
        idempotencyKey: mutationKey(formData, "preview-batch"),
        body: JSON.stringify({ student_ids: studentIds }),
      });
      await schoolMutation(`/invoice-batches/${batch.id}/issue`, {
        permission: "school.invoices.issue",
        idempotencyKey: mutationKey(formData, "issue-batch"),
        body: JSON.stringify({}),
      });
    },
  });
}

export async function retryInvoiceBatchAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/invoices",
    notice: "Failed invoice recipients were queued for retry.",
    revalidate: ["/portal/invoices"],
    task: () => {
      const batchId = requiredField(formData, "batch_id", 36);
      return schoolMutation(`/invoice-batches/${encodeURIComponent(batchId)}/retry`, {
        permission: "school.invoices.issue",
        idempotencyKey: mutationKey(formData, "retry-batch"),
        body: JSON.stringify({}),
      });
    },
  });
}

export async function adjustInvoiceAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/invoices",
    notice: "Invoice adjustment recorded.",
    revalidate: ["/portal/invoices", "/portal"],
    task: () => {
      const invoiceId = requiredField(formData, "invoice_id", 36);
      return schoolMutation(`/invoices/${encodeURIComponent(invoiceId)}/adjustments`, {
        permission: "school.invoices.manage",
        idempotencyKey: mutationKey(formData, "invoice-adjustment"),
        body: JSON.stringify({
          kind: requiredField(formData, "kind", 10),
          amount_kobo: amountKobo(formData, "amount_naira"),
          reason: requiredField(formData, "reason", 1_000),
        }),
      });
    },
  });
}

export async function voidInvoiceAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/invoices",
    notice: "Invoice voided and active payment links revoked.",
    revalidate: ["/portal/invoices", "/portal"],
    task: () => {
      const invoiceId = requiredField(formData, "invoice_id", 36);
      return schoolMutation(`/invoices/${encodeURIComponent(invoiceId)}/void`, {
        permission: "school.invoices.manage",
        idempotencyKey: mutationKey(formData, "void-invoice"),
        body: JSON.stringify({
          reason: requiredField(formData, "reason", 1_000),
        }),
      });
    },
  });
}

export async function retryInvoiceDeliveryAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/invoices",
    notice: "Invoice delivery queued for retry.",
    revalidate: ["/portal/invoices"],
    task: () => {
      const invoiceId = requiredField(formData, "invoice_id", 36);
      return schoolMutation(
        `/invoices/${encodeURIComponent(invoiceId)}/delivery-retries`,
        {
          permission: "school.invoices.manage",
          idempotencyKey: mutationKey(formData, "delivery-retry"),
          body: JSON.stringify({
            channel: requiredField(formData, "channel", 20),
            reason: requiredField(formData, "reason", 1_000),
          }),
        },
      );
    },
  });
}

export async function generateInvoicePdfAction(formData: FormData) {
  const returnTo = safeReturnTo(formData, "/portal/invoices");
  let result: { error?: string; notice?: string; requestId?: string };
  let documentId = "";
  try {
    const invoiceId = requiredField(formData, "invoice_id", 36);
    await assertFamilyInvoiceAccess(invoiceId);
    const document = await schoolMutation<BillingDocument>(
      `/invoices/${encodeURIComponent(invoiceId)}/pdf`,
      {
        permission: "school.invoices.read",
        idempotencyKey: mutationKey(formData, "invoice-pdf"),
        body: JSON.stringify({}),
      },
    );
    documentId = document.id;
    result = { notice: "Immutable invoice PDF is ready." };
  } catch (error) {
    result = {
      error: error instanceof Error ? error.message : "PDF generation failed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
  }
  revalidatePath("/portal/invoices");
  redirect(
    resultLocation(
      returnTo,
      result,
      documentId ? { document_id: documentId } : undefined,
    ),
  );
}

export async function generateStudentStatementAction(formData: FormData) {
  const returnTo = safeReturnTo(formData, "/portal/students");
  let result: { error?: string; notice?: string; requestId?: string };
  let documentId = "";
  try {
    const studentId = requiredField(formData, "student_id", 36);
    await assertFamilyStudentAccess(studentId);
    const document = await schoolMutation<BillingDocument>(
      `/students/${encodeURIComponent(studentId)}/statement`,
      {
        permission: "school.invoices.read",
        idempotencyKey: mutationKey(formData, "student-statement"),
        body: JSON.stringify({}),
      },
    );
    documentId = document.id;
    result = { notice: "Immutable student statement is ready." };
  } catch (error) {
    result = {
      error:
        error instanceof Error ? error.message : "Statement generation failed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
  }
  revalidatePath("/portal/students");
  redirect(
    resultLocation(
      returnTo,
      result,
      documentId ? { document_id: documentId } : undefined,
    ),
  );
}

export async function createReportExportAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/reports",
    notice: "Report export queued.",
    revalidate: ["/portal/reports"],
    task: () =>
      schoolMutation<ReportExport>("/reports/exports", {
        permission: "school.reporting.read",
        idempotencyKey: mutationKey(formData, "report-export"),
        body: JSON.stringify({
          report_type: requiredField(formData, "report_type", 20),
          format: "csv",
          date_from: field(formData, "date_from", 10) || undefined,
          date_to: field(formData, "date_to", 10) || undefined,
        }),
      }),
  });
}

export interface PaymentLinkActionState {
  error?: string;
  paymentUrl?: string;
  requestId?: string;
}

export async function createPaymentLinkAction(
  _previousState: PaymentLinkActionState,
  formData: FormData,
): Promise<PaymentLinkActionState> {
  try {
    const invoiceId = requiredField(formData, "invoice_id", 36);
    const link = await schoolMutation<PublicPaymentLinkCreated>(
      `/invoices/${encodeURIComponent(invoiceId)}/payment-links`,
      {
        permission: "school.invoices.manage",
        idempotencyKey: mutationKey(formData, "payment-link"),
        body: JSON.stringify({
          expires_at: requiredField(formData, "expires_at", 40),
        }),
      },
    );
    revalidatePath("/portal/invoices");
    return {
      paymentUrl: `/pay/${encodeURIComponent(link.token)}`,
    };
  } catch (error) {
    return {
      error:
        error instanceof Error
          ? error.message
          : "The payment link could not be created.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
  }
}

export async function revokePaymentLinkAction(formData: FormData) {
  return completeMutation(formData, {
    fallback: "/portal/invoices",
    notice: "Payment link revoked.",
    revalidate: ["/portal/invoices"],
    task: () => {
      const linkId = requiredField(formData, "link_id", 36);
      return schoolMutation<PublicPaymentLink>(
        `/payment-links/${encodeURIComponent(linkId)}/revoke`,
        {
          permission: "school.invoices.manage",
          idempotencyKey: mutationKey(formData, "revoke-payment-link"),
          body: JSON.stringify({
            reason: requiredField(formData, "reason", 1_000),
          }),
        },
      );
    },
  });
}
