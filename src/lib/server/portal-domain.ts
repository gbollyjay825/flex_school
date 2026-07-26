import "server-only";

import type {
  AcademicYear,
  AnnualEnrolment,
  ClassTeacherAssignment,
  FeeSchedule,
  Guardian,
  InvoiceBatch,
  InvoiceDetail,
  InvoiceList,
  Membership,
  PublicPaymentLink,
  ReportExport,
  SchoolClass,
  SchoolDashboard,
  Student,
  StudentGuardianRelationship,
  StudentImportJob,
  StudentImportRow,
  Term,
  YearGroup,
} from "@/generated/django";

import {
  portalApiRequest,
  type CursorCollection,
} from "./portal-api";
import { requirePortalContext } from "./portal-context";

type QueryValue = boolean | number | string | null | undefined;

function queryString(values: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

async function schoolRequest<T>(
  suffix: `/${string}` | "",
  options: {
    permission: string;
    query?: Record<string, QueryValue>;
  },
): Promise<T> {
  const context = await requirePortalContext();
  const query = queryString(options.query ?? {});
  return portalApiRequest<T>(
    `/schools/${context.activeMembership.school.id}${suffix}${query}`,
    {
      method: "GET",
      requiredPermission: options.permission,
    },
  );
}

export function getSchoolDashboard(): Promise<SchoolDashboard> {
  return schoolRequest("/dashboard", {
    permission: "school.reporting.read",
  });
}

export function getStudents(options: {
  cursor?: string;
  query?: string;
  status?: string;
}): Promise<CursorCollection<Student>> {
  return schoolRequest("/students", {
    permission: "school.students.read",
    query: {
      cursor: options.cursor,
      q: options.query,
      status: options.status,
    },
  });
}

export function getGuardians(options: {
  cursor?: string;
  query?: string;
}): Promise<CursorCollection<Guardian>> {
  return schoolRequest("/guardians", {
    permission: "school.students.read",
    query: {
      cursor: options.cursor,
      q: options.query,
    },
  });
}

export function getStudentGuardianRelationships(options: {
  cursor?: string;
  guardianId?: string;
  studentId?: string;
}): Promise<CursorCollection<StudentGuardianRelationship>> {
  return schoolRequest("/student-guardian-relationships", {
    permission: "school.students.read",
    query: {
      cursor: options.cursor,
      guardian_id: options.guardianId,
      student_id: options.studentId,
    },
  });
}

export function getAcademicYears(
  cursor?: string,
  query?: string,
): Promise<CursorCollection<AcademicYear>> {
  return schoolRequest("/academic-years", {
    permission: "school.academics.read",
    query: { cursor, q: query },
  });
}

export function getTerms(
  academicYearId?: string,
  cursor?: string,
  query?: string,
): Promise<CursorCollection<Term>> {
  return schoolRequest("/terms", {
    permission: "school.academics.read",
    query: { academic_year_id: academicYearId, cursor, q: query },
  });
}

export function getYearGroups(
  cursor?: string,
  query?: string,
): Promise<CursorCollection<YearGroup>> {
  return schoolRequest("/year-groups", {
    permission: "school.academics.read",
    query: { cursor, q: query },
  });
}

export function getClasses(
  academicYearId?: string,
  cursor?: string,
  query?: string,
): Promise<CursorCollection<SchoolClass>> {
  return schoolRequest("/classes", {
    permission: "school.academics.read",
    query: { academic_year_id: academicYearId, cursor, q: query },
  });
}

export function getEnrolments(options: {
  academicYearId?: string;
  classId?: string;
  cursor?: string;
  studentId?: string;
}): Promise<CursorCollection<AnnualEnrolment>> {
  return schoolRequest("/enrolments", {
    permission: "school.students.read",
    query: {
      academic_year_id: options.academicYearId,
      class_id: options.classId,
      cursor: options.cursor,
      student_id: options.studentId,
    },
  });
}

export function getTeacherAssignments(options: {
  classId?: string;
  cursor?: string;
}): Promise<CursorCollection<ClassTeacherAssignment>> {
  return schoolRequest("/class-teacher-assignments", {
    permission: "school.academics.read",
    query: {
      class_id: options.classId,
      cursor: options.cursor,
    },
  });
}

export function getSchoolMemberships(
  cursor?: string,
  query?: string,
): Promise<CursorCollection<Membership>> {
  return schoolRequest("/memberships", {
    permission: "school.memberships.read",
    query: { cursor, q: query },
  });
}

export function getStudentImports(options: {
  cursor?: string;
}): Promise<CursorCollection<StudentImportJob>> {
  return schoolRequest("/student-imports", {
    permission: "school.imports.manage",
    query: { cursor: options.cursor },
  });
}

export function getStudentImport(
  importId: string,
): Promise<StudentImportJob> {
  return schoolRequest(
    `/student-imports/${encodeURIComponent(importId)}`,
    {
      permission: "school.imports.manage",
    },
  );
}

export function getStudentImportRows(
  importId: string,
  options: { cursor?: string; status?: string },
): Promise<CursorCollection<StudentImportRow>> {
  return schoolRequest(`/student-imports/${encodeURIComponent(importId)}/rows`, {
    permission: "school.imports.manage",
    query: { cursor: options.cursor, status: options.status },
  });
}

export function getFeeSchedules(options: {
  cursor?: string;
  query?: string;
  scope?: string;
  status?: string;
}): Promise<CursorCollection<FeeSchedule>> {
  return schoolRequest("/fee-schedules", {
    permission: "school.fee_schedules.read",
    query: {
      cursor: options.cursor,
      q: options.query,
      scope: options.scope,
      status: options.status,
    },
  });
}

export function getInvoiceBatches(options: {
  cursor?: string;
  query?: string;
  status?: string;
}): Promise<CursorCollection<InvoiceBatch>> {
  return schoolRequest("/invoice-batches", {
    permission: "school.invoices.read",
    query: {
      cursor: options.cursor,
      q: options.query,
      status: options.status,
    },
  });
}

export function getInvoices(options: {
  cursor?: string;
  query?: string;
  state?: string;
  studentId?: string;
}): Promise<CursorCollection<InvoiceList>> {
  return schoolRequest("/invoices", {
    permission: "school.invoices.read",
    query: {
      cursor: options.cursor,
      q: options.query,
      state: options.state,
      student_id: options.studentId,
    },
  });
}

export async function getInvoice(invoiceId: string): Promise<InvoiceDetail> {
  return schoolRequest(`/invoices/${encodeURIComponent(invoiceId)}`, {
    permission: "school.invoices.read",
  });
}

export function getInvoicePaymentLinks(
  invoiceId: string,
  options: { cursor?: string } = {},
): Promise<CursorCollection<PublicPaymentLink>> {
  return schoolRequest(
    `/invoices/${encodeURIComponent(invoiceId)}/payment-links`,
    {
      permission: "school.invoices.read",
      query: { cursor: options.cursor },
    },
  );
}

export function getReportExports(options: {
  cursor?: string;
}): Promise<CursorCollection<ReportExport>> {
  return schoolRequest("/reports/exports", {
    permission: "school.reporting.read",
    query: { cursor: options.cursor },
  });
}
