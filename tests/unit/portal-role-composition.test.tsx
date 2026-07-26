import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PortalContext } from "@/lib/server/portal-context";
import { visiblePortalNavigation } from "@/lib/portal-navigation";
import { isFamilyOnlyPortalContext } from "@/lib/portal-permissions";

const mocks = vi.hoisted(() => ({
  getAcademicYears: vi.fn(),
  getClasses: vi.fn(),
  getEnrolments: vi.fn(),
  getFeeSchedules: vi.fn(),
  getGuardians: vi.fn(),
  getInvoice: vi.fn(),
  getInvoiceBatches: vi.fn(),
  getInvoices: vi.fn(),
  getPayments: vi.fn(),
  getPayment: vi.fn(),
  getReceipt: vi.fn(),
  getReceipts: vi.fn(),
  getReconciliationCases: vi.fn(),
  getReportExports: vi.fn(),
  getSchoolMemberships: vi.fn(),
  getStudentGuardianRelationships: vi.fn(),
  getStudents: vi.fn(),
  getTeacherAssignments: vi.fn(),
  getTerms: vi.fn(),
  getYearGroups: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/portal-domain", () => ({
  getAcademicYears: mocks.getAcademicYears,
  getClasses: mocks.getClasses,
  getEnrolments: mocks.getEnrolments,
  getFeeSchedules: mocks.getFeeSchedules,
  getGuardians: mocks.getGuardians,
  getInvoice: mocks.getInvoice,
  getInvoiceBatches: mocks.getInvoiceBatches,
  getInvoices: mocks.getInvoices,
  getReportExports: mocks.getReportExports,
  getSchoolMemberships: mocks.getSchoolMemberships,
  getStudentGuardianRelationships: mocks.getStudentGuardianRelationships,
  getStudents: mocks.getStudents,
  getTeacherAssignments: mocks.getTeacherAssignments,
  getTerms: mocks.getTerms,
  getYearGroups: mocks.getYearGroups,
}));
vi.mock("@/lib/server/payments-domain", () => ({
  getPayment: mocks.getPayment,
  getPayments: mocks.getPayments,
  getReceipt: mocks.getReceipt,
  getReceipts: mocks.getReceipts,
  getReconciliationCases: mocks.getReconciliationCases,
}));
vi.mock("@/app/portal/_actions/domain", () => ({
  addFeeItemAction: vi.fn(),
  adjustInvoiceAction: vi.fn(),
  archiveAcademicRecordAction: vi.fn(),
  archiveEnrolmentAction: vi.fn(),
  archiveGuardianAction: vi.fn(),
  archiveGuardianRelationshipAction: vi.fn(),
  archiveStudentAction: vi.fn(),
  archiveTeacherAssignmentAction: vi.fn(),
  createAcademicYearAction: vi.fn(),
  createClassAction: vi.fn(),
  createEnrolmentAction: vi.fn(),
  createFeeScheduleAction: vi.fn(),
  createFeeScheduleVersionAction: vi.fn(),
  createGuardianAction: vi.fn(),
  createInvoiceBatchAction: vi.fn(),
  createPaymentLinkAction: vi.fn(),
  createReportExportAction: vi.fn(),
  createStudentAction: vi.fn(),
  createTeacherAssignmentAction: vi.fn(),
  createTermAction: vi.fn(),
  createYearGroupAction: vi.fn(),
  generateInvoicePdfAction: vi.fn(),
  generateStudentStatementAction: vi.fn(),
  linkExistingGuardianAction: vi.fn(),
  publishFeeScheduleAction: vi.fn(),
  retryInvoiceBatchAction: vi.fn(),
  retryInvoiceDeliveryAction: vi.fn(),
  updateGuardianAction: vi.fn(),
  updateStudentAction: vi.fn(),
  voidInvoiceAction: vi.fn(),
}));
vi.mock("@/app/portal/_actions/payments", () => ({
  decideReconciliationAction: vi.fn(),
  requestRefundAction: vi.fn(),
  reverseAllocationAction: vi.fn(),
  reviewReceiptAction: vi.fn(),
  uploadReceiptAction: vi.fn(),
}));

import AcademicsPage from "@/app/portal/academics/page";
import FeeSchedulesPage from "@/app/portal/fees/page";
import InvoicesPage from "@/app/portal/invoices/page";
import PaymentsPage from "@/app/portal/reconciliation/page";
import ReportsPage from "@/app/portal/reports/page";
import StudentsPage from "@/app/portal/students/page";
import {
  assertFamilyInvoiceAccess,
  assertFamilyStudentAccess,
} from "@/lib/server/family-access";

const SCHOOL_ID = "11111111-1111-4111-8111-111111111111";
const USER_ID = "22222222-2222-4222-8222-222222222222";
const STUDENT_ID = "33333333-3333-4333-8333-333333333333";
const INVOICE_ID = "44444444-4444-4444-8444-444444444444";
const RECEIPT_ID = "77777777-7777-4777-8777-777777777777";

function emptyCollection() {
  return { has_more: false, items: [], next_cursor: null };
}

function context(
  roleCode: string,
  permissionCodes: string[],
): PortalContext {
  return {
    activeMembership: {
      id: "55555555-5555-4555-8555-555555555555",
      permission_codes: permissionCodes,
      role_codes: [roleCode],
      school: {
        id: SCHOOL_ID,
        name: "Role Matrix School",
        slug: "role-matrix-school",
        status: "active",
      },
      status: "active",
    },
    memberships: [],
    platformPermissionCodes: [],
    platformRoleCodes: [],
    user: {
      email: `${roleCode}@example.test`,
      full_name: roleCode,
      id: USER_ID,
      status: "active",
    },
  };
}

const OWNER_PERMISSIONS = [
  "school.profile.read",
  "school.profile.manage",
  "school.memberships.read",
  "school.memberships.manage",
  "school.roles.assign",
  "school.permissions.read",
  "school.audit.read",
  "school.audit.export",
  "school.academics.read",
  "school.academics.manage",
  "school.students.read",
  "school.students.manage",
  "school.imports.manage",
  "school.fee_schedules.read",
  "school.fee_schedules.manage",
  "school.invoices.read",
  "school.invoices.manage",
  "school.invoices.issue",
  "school.payments.read",
  "school.payments.manage",
  "school.settlements.read",
  "school.messaging.read",
  "school.messaging.manage",
  "school.reporting.read",
];

const SCHOOL_ADMIN_PERMISSIONS = OWNER_PERMISSIONS.filter(
  (permission) => permission !== "school.profile.manage",
);

const BURSAR_PERMISSIONS = [
  "school.profile.read",
  "school.memberships.read",
  "school.fee_schedules.read",
  "school.fee_schedules.manage",
  "school.invoices.read",
  "school.invoices.manage",
  "school.invoices.issue",
  "school.payments.read",
  "school.payments.manage",
  "school.settlements.read",
  "school.reporting.read",
  "school.messaging.read",
  "school.messaging.manage",
];

const ACCOUNTANT_PERMISSIONS = [
  "school.profile.read",
  "school.memberships.read",
  "school.audit.read",
  "school.audit.export",
  "school.fee_schedules.read",
  "school.invoices.read",
  "school.payments.read",
  "school.payments.manage",
  "school.settlements.read",
  "school.reporting.read",
];

const TEACHER_PERMISSIONS = [
  "school.profile.read",
  "school.academics.read",
  "school.students.read",
];

const PARENT_PERMISSIONS = [
  "school.profile.read",
  "school.students.read",
  "school.invoices.read",
  "school.payments.read",
];

beforeEach(() => {
  vi.clearAllMocks();
  for (const mock of [
    mocks.getAcademicYears,
    mocks.getClasses,
    mocks.getEnrolments,
    mocks.getFeeSchedules,
    mocks.getGuardians,
    mocks.getInvoiceBatches,
    mocks.getInvoices,
    mocks.getPayments,
    mocks.getReceipts,
    mocks.getReconciliationCases,
    mocks.getReportExports,
    mocks.getSchoolMemberships,
    mocks.getStudentGuardianRelationships,
    mocks.getStudents,
    mocks.getTeacherAssignments,
    mocks.getTerms,
    mocks.getYearGroups,
  ]) {
    mock.mockResolvedValue(emptyCollection());
  }
  mocks.getInvoice.mockResolvedValue(null);
  mocks.getPayment.mockResolvedValue(null);
  mocks.getReceipt.mockResolvedValue(null);
});

afterEach(() => {
  cleanup();
});

describe("portal role composition", () => {
  it("keeps parent finance family-scoped when the same member is also a teacher", () => {
    const parentTeacher = context("parent", [
      ...PARENT_PERMISSIONS,
      ...TEACHER_PERMISSIONS,
    ]);
    parentTeacher.activeMembership.role_codes = ["parent", "teacher"];
    expect(isFamilyOnlyPortalContext(parentTeacher)).toBe(true);

    parentTeacher.activeMembership.role_codes = ["parent", "bursar"];
    expect(isFamilyOnlyPortalContext(parentTeacher)).toBe(false);
  });

  it.each([
    [
      "school owner",
      OWNER_PERMISSIONS,
      [
        "/portal",
        "/portal/academics",
        "/portal/students",
        "/portal/imports",
        "/portal/fees",
        "/portal/invoices",
        "/portal/reconciliation",
        "/portal/settlements",
        "/portal/actions",
        "/portal/reports",
        "/portal/settings",
      ],
    ],
    [
      "school admin",
      SCHOOL_ADMIN_PERMISSIONS,
      [
        "/portal",
        "/portal/academics",
        "/portal/students",
        "/portal/imports",
        "/portal/fees",
        "/portal/invoices",
        "/portal/reconciliation",
        "/portal/settlements",
        "/portal/actions",
        "/portal/reports",
        "/portal/settings",
      ],
    ],
    [
      "bursar",
      BURSAR_PERMISSIONS,
      [
        "/portal",
        "/portal/fees",
        "/portal/invoices",
        "/portal/reconciliation",
        "/portal/settlements",
        "/portal/actions",
        "/portal/reports",
        "/portal/settings",
      ],
    ],
    [
      "accountant",
      ACCOUNTANT_PERMISSIONS,
      [
        "/portal",
        "/portal/fees",
        "/portal/invoices",
        "/portal/reconciliation",
        "/portal/settlements",
        "/portal/reports",
        "/portal/settings",
      ],
    ],
    [
      "teacher",
      TEACHER_PERMISSIONS,
      ["/portal/academics", "/portal/students", "/portal/settings"],
    ],
    [
      "parent",
      PARENT_PERMISSIONS,
      [
        "/portal/students",
        "/portal/invoices",
        "/portal/reconciliation",
        "/portal/settings",
      ],
    ],
  ])("shows only the seeded %s navigation", (_role, permissions, expected) => {
    expect(
      visiblePortalNavigation(permissions, []).map((item) => item.href),
    ).toEqual(expected);
  });

  it("renders the school-owner academic controls and loads the membership catalog", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("school_owner", OWNER_PERMISSIONS),
    );

    render(
      await AcademicsPage({ searchParams: Promise.resolve({}) }),
    );

    expect(
      screen.getByRole("button", { name: "Create academic year" }),
    ).toBeInTheDocument();
    expect(mocks.getSchoolMemberships).toHaveBeenCalledOnce();
  });

  it("renders school-admin student management controls", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("school_admin", SCHOOL_ADMIN_PERMISSIONS),
    );

    render(await StudentsPage({ searchParams: Promise.resolve({}) }));

    expect(
      screen.getByRole("button", { name: "Create student" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Create and link guardian" }),
    ).toBeInTheDocument();
  });

  it("lets a bursar manage school-wide fees without forbidden academic or student reads", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("bursar", BURSAR_PERMISSIONS),
    );

    render(
      await FeeSchedulesPage({ searchParams: Promise.resolve({}) }),
    );

    expect(
      screen.getByRole("button", { name: "Create draft schedule" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Whole school" })).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "One class" }),
    ).not.toBeInTheDocument();
    expect(mocks.getAcademicYears).not.toHaveBeenCalled();
    expect(mocks.getTerms).not.toHaveBeenCalled();
    expect(mocks.getClasses).not.toHaveBeenCalled();
    expect(mocks.getStudents).not.toHaveBeenCalled();
  });

  it("renders bursar invoice history without calling the forbidden student catalog", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("bursar", BURSAR_PERMISSIONS),
    );

    render(await InvoicesPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByRole("heading", { name: "Invoices" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Invoice batch jobs" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Issue invoice batch" }),
    ).not.toBeInTheDocument();
    expect(mocks.getInvoiceBatches).toHaveBeenCalledOnce();
    expect(mocks.getStudents).not.toHaveBeenCalled();
    expect(mocks.getFeeSchedules).not.toHaveBeenCalled();
  });

  it("renders accountant invoice history without forbidden fee or student catalogs", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("accountant", ACCOUNTANT_PERMISSIONS),
    );

    render(await InvoicesPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByRole("heading", { name: "Invoices" })).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Issue invoice batch" }),
    ).not.toBeInTheDocument();
    expect(mocks.getFeeSchedules).not.toHaveBeenCalled();
    expect(mocks.getStudents).not.toHaveBeenCalled();
  });

  it("renders teacher-scoped academics without reading memberships or mutation controls", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("teacher", TEACHER_PERMISSIONS),
    );

    render(
      await AcademicsPage({ searchParams: Promise.resolve({}) }),
    );

    expect(
      screen.getByRole("heading", { name: "Academic years" }),
    ).toBeInTheDocument();
    expect(mocks.getSchoolMemberships).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Create academic year" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Assign teacher" }),
    ).not.toBeInTheDocument();
  });

  it("loads only linked-student invoices for a parent and never calls batch or fee APIs", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("parent", PARENT_PERMISSIONS),
    );
    mocks.getStudents.mockResolvedValue({
      ...emptyCollection(),
      items: [{
        id: STUDENT_ID,
        full_name: "Linked Student",
        student_number: "STU-001",
      }],
    });
    mocks.getInvoices.mockResolvedValue({
      ...emptyCollection(),
      items: [{
        balance_kobo: 75_000,
        due_date: "2026-08-10",
        id: INVOICE_ID,
        invoice_number: "INV-001",
        paid_amount_kobo: 25_000,
        state: "part_paid",
        student_id: STUDENT_ID,
        student_name: "Linked Student",
        total_amount_kobo: 100_000,
      }],
    });

    render(
      await InvoicesPage({
        searchParams: Promise.resolve({
          invoice_id: "99999999-9999-4999-8999-999999999999",
        }),
      }),
    );

    expect(screen.getByText("INV-001")).toBeInTheDocument();
    expect(mocks.getInvoices).toHaveBeenCalledWith({
      cursor: undefined,
      query: undefined,
      state: undefined,
      studentId: STUDENT_ID,
    });
    expect(mocks.getInvoiceBatches).not.toHaveBeenCalled();
    expect(mocks.getFeeSchedules).not.toHaveBeenCalled();
    expect(mocks.getInvoice).not.toHaveBeenCalled();
  });

  it("paginates the parent invoice view for the selected linked student", async () => {
    const secondStudentId = "66666666-6666-4666-8666-666666666666";
    mocks.requirePortalContext.mockResolvedValue(
      context("parent", PARENT_PERMISSIONS),
    );
    mocks.getStudents.mockResolvedValue({
      ...emptyCollection(),
      items: [
        { id: STUDENT_ID, full_name: "First Student" },
        { id: secondStudentId, full_name: "Second Student" },
      ],
    });

    render(
      await InvoicesPage({
        searchParams: Promise.resolve({
          cursor: "safe-backend-cursor",
          student_id: secondStudentId,
        }),
      }),
    );

    expect(mocks.getInvoices).toHaveBeenCalledWith({
      cursor: "safe-backend-cursor",
      query: undefined,
      state: undefined,
      studentId: secondStudentId,
    });
    expect(screen.getByRole("combobox", { name: "Student" })).toHaveValue(
      secondStudentId,
    );
  });

  it("rejects forged family invoice and student identifiers before a mutation", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("parent", PARENT_PERMISSIONS),
    );
    mocks.getStudents.mockResolvedValue({
      ...emptyCollection(),
      items: [{ id: STUDENT_ID }],
    });
    mocks.getInvoices.mockResolvedValue({
      ...emptyCollection(),
      items: [{ id: INVOICE_ID }],
    });

    await expect(
      assertFamilyStudentAccess("99999999-9999-4999-8999-999999999999"),
    ).rejects.toMatchObject({ code: "permission_denied", status: 403 });
    await expect(
      assertFamilyInvoiceAccess("99999999-9999-4999-8999-999999999999"),
    ).rejects.toMatchObject({ code: "permission_denied", status: 403 });
    await expect(assertFamilyStudentAccess(STUDENT_ID)).resolves.toBeUndefined();
    await expect(assertFamilyInvoiceAccess(INVOICE_ID)).resolves.toBeUndefined();
  });

  it("renders parent family balances without calling school-wide payment operations", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("parent", PARENT_PERMISSIONS),
    );
    mocks.getStudents.mockResolvedValue({
      ...emptyCollection(),
      items: [{
        id: STUDENT_ID,
        full_name: "Linked Student",
        student_number: "STU-001",
      }],
    });
    mocks.getInvoices.mockResolvedValue({
      ...emptyCollection(),
      items: [{
        balance_kobo: 75_000,
        due_date: "2026-08-10",
        id: INVOICE_ID,
        invoice_number: "INV-001",
        paid_amount_kobo: 25_000,
        state: "part_paid",
        student_id: STUDENT_ID,
        student_name: "Linked Student",
        total_amount_kobo: 100_000,
      }],
    });

    render(await PaymentsPage({ searchParams: Promise.resolve({}) }));

    expect(
      screen.getByRole("heading", { name: "Family payment balances" }),
    ).toBeInTheDocument();
    expect(mocks.getPayments).not.toHaveBeenCalled();
    expect(mocks.getPayment).not.toHaveBeenCalled();
    expect(mocks.getReceipts).not.toHaveBeenCalled();
    expect(mocks.getReceipt).not.toHaveBeenCalled();
    expect(mocks.getReconciliationCases).not.toHaveBeenCalled();
    expect(mocks.getInvoices).toHaveBeenCalledWith({
      cursor: undefined,
      query: undefined,
      studentId: STUDENT_ID,
    });
  });

  it("offers staff same-origin view and download links for a malware-clean receipt", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("accountant", ACCOUNTANT_PERMISSIONS),
    );
    mocks.getReceipt.mockResolvedValue({
      byte_size: 2048,
      checksum_sha256: "a".repeat(64),
      content_type: "image/png",
      created_at: "2026-07-26T10:00:00Z",
      id: RECEIPT_ID,
      last_error_code: "",
      ocr_suggestions: [],
      reviews: [],
      scan_history: [{
        created_at: "2026-07-26T10:01:00Z",
        detail_code: "",
        id: "88888888-8888-4888-8888-888888888888",
        outcome: "clean",
        scanner: "clamav-instream",
        signature_version: "",
      }],
      status: "ocr_pending",
      updated_at: "2026-07-26T10:01:00Z",
    });

    render(
      await PaymentsPage({
        searchParams: Promise.resolve({ receipt_id: RECEIPT_ID }),
      }),
    );

    const viewLink = screen.getByRole("link", {
      name: "View original image",
    });
    expect(viewLink).toHaveAttribute(
      "href",
      `/portal/downloads/receipts/${RECEIPT_ID}`,
    );
    expect(viewLink).toHaveAttribute("target", "_blank");
    expect(viewLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("link", {
      name: "Download original image",
    })).toHaveAttribute(
      "href",
      `/portal/downloads/receipts/${RECEIPT_ID}?download=1`,
    );
  });

  it("offers an accountant only invoice and audit exports", async () => {
    mocks.requirePortalContext.mockResolvedValue(
      context("accountant", ACCOUNTANT_PERMISSIONS),
    );

    render(await ReportsPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByRole("option", { name: "Invoices" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Audit log" })).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "Students" }),
    ).not.toBeInTheDocument();
  });
});
