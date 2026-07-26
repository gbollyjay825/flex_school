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
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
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
  refreshPaymentReadinessAction,
  requestRefundAction,
  reviewReceiptAction,
  uploadReceiptAction,
} from "@/app/portal/_actions/payments";

const schoolId = "00000000-0000-4000-8000-000000000003";
const paymentId = "00000000-0000-4000-8000-000000000004";
const receiptId = "00000000-0000-4000-8000-000000000005";
const suggestionId = "00000000-0000-4000-8000-000000000006";

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  data.set("mutation_id", "payments-test-mutation");
  data.set("return_to", "/portal/reconciliation");
  for (const [name, value] of Object.entries(values)) data.set(name, value);
  return data;
}

async function expectRedirect(task: Promise<unknown>): Promise<string> {
  await expect(task).rejects.toThrow(/^REDIRECT:/);
  const lastCall = mocks.redirect.mock.calls.at(-1);
  expect(lastCall).toBeDefined();
  return lastCall?.[0] ?? "";
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
  mocks.apiRequest.mockResolvedValue({ id: receiptId });
});

describe("payment Server Actions", () => {
  it("rejects a PDF receipt before calling Django", async () => {
    const data = form({});
    data.set(
      "file",
      new File(["not-an-image"], "receipt.pdf", { type: "application/pdf" }),
    );

    const redirectTo = await expectRedirect(uploadReceiptAction(data));

    expect(mocks.apiRequest).not.toHaveBeenCalled();
    expect(
      new URL(redirectTo, "https://portal.invalid").searchParams.get("error"),
    ).toMatch(/PNG or JPEG/i);
  });

  it("records a rejection without requiring or forwarding financial fields", async () => {
    const redirectTo = await expectRedirect(
      reviewReceiptAction(
        form({
          receipt_id: receiptId,
          suggestion_id: suggestionId,
          decision: "reject",
          confirmed_amount_naira: "",
          confirmed_reference: "",
          confirmed_date: "",
          notes: "The uploaded document is not a valid receipt.",
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/receipts/${receiptId}/reviews`,
      expect.objectContaining({
        body: JSON.stringify({
          decision: "reject",
          notes: "The uploaded document is not a valid receipt.",
        }),
        idempotencyKey: "payments-test-mutation-receipt-review",
        method: "POST",
        requiredPermission: "school.payments.manage",
      }),
    );
    expect(
      new URL(redirectTo, "https://portal.invalid").searchParams.get("notice"),
    ).toMatch(/balances remain unchanged/i);
  });

  it("converts a reviewed naira amount to integer kobo on the server", async () => {
    await expectRedirect(
      reviewReceiptAction(
        form({
          receipt_id: receiptId,
          suggestion_id: suggestionId,
          decision: "accept",
          confirmed_amount_naira: "1250.50",
          confirmed_reference: "BANK-REFERENCE-17",
          confirmed_date: "2026-07-26",
          notes: "Matched against the bank transfer evidence.",
        }),
      ),
    );

    const [, options] = mocks.apiRequest.mock.calls[0];
    expect(JSON.parse(options.body)).toEqual({
      decision: "accept",
      notes: "Matched against the bank transfer evidence.",
      suggestion_id: suggestionId,
      confirmed_amount_kobo: 125_050,
      confirmed_reference: "BANK-REFERENCE-17",
      confirmed_date: "2026-07-26",
    });
  });

  it("uses an idempotent, authorized provider refund request", async () => {
    await expectRedirect(
      requestRefundAction(
        form({
          payment_id: paymentId,
          amount_naira: "500.00",
          reason: "Duplicate provider charge confirmed",
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/payments/${paymentId}/refunds`,
      expect.objectContaining({
        body: JSON.stringify({
          amount_kobo: 50_000,
          reason: "Duplicate provider charge confirmed",
        }),
        idempotencyKey: "payments-test-mutation-refund",
        method: "POST",
        requiredPermission: "school.payments.manage",
      }),
    );
  });

  it("preserves the refund operation key when the provider outcome is unknown", async () => {
    mocks.apiRequest.mockRejectedValueOnce(
      new DjangoApiError({
        code: "api_unavailable",
        message: "The school service is temporarily unavailable.",
        requestId: "request-unknown-outcome",
        status: 503,
      }),
    );

    const redirectTo = await expectRedirect(
      requestRefundAction(
        form({
          payment_id: paymentId,
          amount_naira: "500.00",
          reason: "Duplicate provider charge confirmed",
        }),
      ),
    );

    const retryUrl = new URL(redirectTo, "https://portal.invalid");
    expect(retryUrl.searchParams.get("retry_mutation_id")).toBe(
      "payments-test-mutation",
    );
    expect(retryUrl.searchParams.get("request_id")).toBe(
      "request-unknown-outcome",
    );
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/payments/${paymentId}/refunds`,
      expect.objectContaining({
        idempotencyKey: "payments-test-mutation-refund",
      }),
    );
  });

  it("does not preserve a rejected refund key when no mutation outcome is uncertain", async () => {
    mocks.apiRequest.mockRejectedValueOnce(
      new DjangoApiError({
        code: "validation_error",
        message: "The refund amount is invalid.",
        requestId: "request-validation",
        status: 400,
      }),
    );

    const redirectTo = await expectRedirect(
      requestRefundAction(
        form({
          payment_id: paymentId,
          amount_naira: "500.00",
          reason: "Duplicate provider charge confirmed",
        }),
      ),
    );

    expect(
      new URL(
        redirectTo,
        "https://portal.invalid",
      ).searchParams.has("retry_mutation_id"),
    ).toBe(false);
  });

  it("refreshes provider readiness without accepting browser account data", async () => {
    const data = form({});
    data.set("provider_reference", "attacker-controlled");

    await expectRedirect(refreshPaymentReadinessAction(data));

    const [path, options] = mocks.apiRequest.mock.calls[0];
    expect(path).toBe(`/schools/${schoolId}/payment-account/readiness`);
    expect(JSON.parse(options.body)).toEqual({});
    expect(options.requiredPermission).toBe("school.payments.manage");
  });
});
