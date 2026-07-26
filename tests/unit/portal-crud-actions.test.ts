import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  redirect: vi.fn((location: string) => {
    throw new Error(`REDIRECT:${location}`);
  }),
  revalidatePath: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({
  revalidatePath: mocks.revalidatePath,
}));
vi.mock("next/navigation", () => ({
  redirect: mocks.redirect,
}));
vi.mock("@/lib/server/portal-api", () => ({
  portalApiRequest: mocks.apiRequest,
  portalSchoolApiRequest: (
    suffix: string,
    options: Record<string, unknown>,
  ) =>
    mocks.apiRequest(
      `/schools/${schoolId}${suffix}`,
      options,
    ),
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/family-access", () => ({
  assertFamilyInvoiceAccess: vi.fn(),
  assertFamilyStudentAccess: vi.fn(),
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {
    code: string;
    requestId: string;
    status: number;

    constructor(options: {
      code: string;
      message: string;
      requestId: string;
      status: number;
    }) {
      super(options.message);
      this.code = options.code;
      this.requestId = options.requestId;
      this.status = options.status;
    }
  },
}));

import { DjangoApiError } from "@/lib/server/django-api";
import {
  createInvoiceBatchAction,
  createPaymentLinkAction,
  removeFeeItemAction,
  revokePaymentLinkAction,
  updateAcademicYearAction,
  updateFeeItemAction,
} from "@/app/portal/_actions/domain";

const schoolId = "00000000-0000-4000-8000-000000000001";
const academicYearId = "00000000-0000-4000-8000-000000000002";
const scheduleId = "00000000-0000-4000-8000-000000000003";
const itemId = "00000000-0000-4000-8000-000000000004";
const linkId = "00000000-0000-4000-8000-000000000005";
const batchId = "00000000-0000-4000-8000-000000000006";

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  data.set("mutation_id", "portal-crud-mutation");
  data.set("return_to", "/portal/academics");
  for (const [name, value] of Object.entries(values)) data.set(name, value);
  return data;
}

async function expectRedirect(task: Promise<unknown>): Promise<string> {
  await expect(task).rejects.toThrow(/^REDIRECT:/);
  return mocks.redirect.mock.calls.at(-1)?.[0] ?? "";
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
  mocks.apiRequest.mockResolvedValue({});
});

describe("portal CRUD Server Actions", () => {
  it("updates an academic year through an authorized PATCH", async () => {
    await expectRedirect(
      updateAcademicYearAction(
        form({
          academic_year_id: academicYearId,
          name: "2026/2027",
          starts_on: "2026-09-01",
          ends_on: "2027-07-30",
          status: "active",
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/academic-years/${academicYearId}`,
      expect.objectContaining({
        body: JSON.stringify({
          name: "2026/2027",
          starts_on: "2026-09-01",
          ends_on: "2027-07-30",
          status: "active",
        }),
        idempotencyKey: "portal-crud-mutation-update-academic-year",
        method: "PATCH",
        requiredPermission: "school.academics.manage",
      }),
    );
  });

  it("converts edited fee amounts to kobo and re-authorizes the item", async () => {
    const data = form({
      schedule_id: scheduleId,
      item_id: itemId,
      item_code: "TUITION",
      item_name: "Tuition",
      item_description: "Term tuition",
      amount_naira: "25000.50",
      sort_order: "3",
    });
    data.set("mandatory", "on");
    await expectRedirect(updateFeeItemAction(data));

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/fee-schedules/${scheduleId}/items/${itemId}`,
      expect.objectContaining({
        body: JSON.stringify({
          code: "TUITION",
          name: "Tuition",
          description: "Term tuition",
          amount_kobo: 2_500_050,
          mandatory: true,
          sort_order: 3,
        }),
        method: "PATCH",
        requiredPermission: "school.fee_schedules.manage",
      }),
    );
  });

  it("requires explicit confirmation before deleting a draft fee item", async () => {
    const rejectedLocation = await expectRedirect(
      removeFeeItemAction(
        form({
          schedule_id: scheduleId,
          item_id: itemId,
          confirmation: "remove",
        }),
      ),
    );
    expect(rejectedLocation).toContain("error=");
    expect(mocks.apiRequest).not.toHaveBeenCalled();

    await expectRedirect(
      removeFeeItemAction(
        form({
          schedule_id: scheduleId,
          item_id: itemId,
          confirmation: "REMOVE",
        }),
      ),
    );
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/fee-schedules/${scheduleId}/items/${itemId}`,
      expect.objectContaining({
        method: "DELETE",
        requiredPermission: "school.fee_schedules.manage",
      }),
    );
  });

  it("revokes a payment link with a captured reason and invoice permission", async () => {
    const data = form({
      link_id: linkId,
      reason: "Guardian requested a replacement link.",
    });
    data.set("return_to", "/portal/invoices?invoice_id=invoice-safe");
    await expectRedirect(revokePaymentLinkAction(data));

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/payment-links/${linkId}/revoke`,
      expect.objectContaining({
        body: JSON.stringify({
          reason: "Guardian requested a replacement link.",
        }),
        requiredPermission: "school.invoices.manage",
      }),
    );
    expect(mocks.redirect).toHaveBeenLastCalledWith(
      expect.stringContaining("/portal/invoices?"),
    );
  });

  it("creates a private payment link without exposing the API token", async () => {
    mocks.apiRequest.mockResolvedValue({
      expires_at: "2027-01-31T12:00:00Z",
      id: linkId,
      token: "opaque-payment-token",
    });
    const data = form({
      expires_at: "2027-01-31T12:00:00Z",
      invoice_id: "00000000-0000-4000-8000-000000000006",
    });

    const state = await createPaymentLinkAction({}, data);

    expect(state).toEqual({ paymentUrl: "/pay/opaque-payment-token" });
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/invoices/00000000-0000-4000-8000-000000000006/payment-links`,
      expect.objectContaining({
        body: JSON.stringify({
          expires_at: "2027-01-31T12:00:00Z",
        }),
        requiredPermission: "school.invoices.manage",
      }),
    );
    expect(mocks.revalidatePath).toHaveBeenCalledWith("/portal/invoices");
  });

  it("resumes an invoice batch with one stable key after an uncertain response", async () => {
    mocks.apiRequest.mockImplementation(
      async (path: string) => {
        if (path === `/schools/${schoolId}/invoice-batches`) {
          return { id: batchId };
        }
        if (path === `/schools/${schoolId}/invoice-batches/${batchId}/preview`) {
          throw new DjangoApiError({
            code: "api_unavailable",
            message: "The school service is temporarily unavailable.",
            requestId: "batch-unknown-outcome",
            status: 503,
          });
        }
        return {};
      },
    );
    const data = form({
      due_date: "2026-09-30",
      fee_schedule_id: scheduleId,
      name: "First term 2026",
      notes: "Authoritative first-term invoices",
    });
    data.set("return_to", "/portal/invoices");
    data.append("student_ids", "00000000-0000-4000-8000-000000000011");
    data.append("student_ids", "00000000-0000-4000-8000-000000000012");

    const redirectTo = await expectRedirect(createInvoiceBatchAction(data));

    expect(
      new URL(
        redirectTo,
        "https://portal.invalid",
      ).searchParams.get("retry_mutation_id"),
    ).toBe("portal-crud-mutation");
    expect(mocks.apiRequest.mock.calls).toEqual([
      [
        `/schools/${schoolId}/invoice-batches`,
        expect.objectContaining({
          idempotencyKey: "portal-crud-mutation-invoice-batch",
        }),
      ],
      [
        `/schools/${schoolId}/invoice-batches/${batchId}/preview`,
        expect.objectContaining({
          idempotencyKey: "portal-crud-mutation-preview-batch",
        }),
      ],
    ]);
  });
});
