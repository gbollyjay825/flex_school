import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/portal-api", () => ({
  portalApiRequest: mocks.apiRequest,
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {
    code: string;
    details: unknown;
    requestId: string;
    status: number;

    constructor(options: {
      code: string;
      details?: unknown;
      message: string;
      requestId: string;
      status: number;
    }) {
      super(options.message);
      this.code = options.code;
      this.details = options.details;
      this.requestId = options.requestId;
      this.status = options.status;
    }
  },
}));

import {
  getPaymentAccountReadiness,
  getPayments,
} from "@/lib/server/payments-domain";

const schoolId = "00000000-0000-4000-8000-000000000003";

function payment() {
  return {
    id: "00000000-0000-4000-8000-000000000004",
    provider: "paystack",
    provider_transaction_id: 129_384,
    reference: "FLEXSCHOOLS.reference",
    amount_kobo: 125_000,
    currency: "NGN",
    paid_at: "2026-07-26T10:00:00Z",
    channel: "card",
    source: "paystack_webhook",
    allocated_amount_kobo: 100_000,
    reversed_amount_kobo: 0,
    available_amount_kobo: 25_000,
    created_at: "2026-07-26T10:00:01Z",
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
});

describe("payment server data layer", () => {
  it("authorizes on the server and forwards bounded ledger filters", async () => {
    mocks.apiRequest.mockResolvedValue({
      items: [payment()],
      next_cursor: "opaque-next",
      has_more: true,
    });

    const result = await getPayments({
      channel: "bank_transfer",
      cursor: "opaque cursor",
      query: "FLEXSCHOOLS",
    });

    expect(result.items[0].available_amount_kobo).toBe(25_000);
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/payments?channel=bank_transfer&cursor=opaque+cursor&q=FLEXSCHOOLS`,
      {
        method: "GET",
        requiredPermission: "school.payments.read",
      },
    );
  });

  it("strips provider account identifiers from readiness data", async () => {
    mocks.apiRequest.mockResolvedValue({
      id: "00000000-0000-4000-8000-000000000007",
      provider_reference: "ACCT_sensitive",
      provider_id: 98_765,
      active: true,
      is_verified: true,
      currency: "NGN",
      settlement_schedule: "T+1",
      settlement_ready: true,
      checked_at: "2026-07-26T10:00:00Z",
    });

    const readiness = await getPaymentAccountReadiness();

    expect(readiness).toEqual({
      id: "00000000-0000-4000-8000-000000000007",
      active: true,
      is_verified: true,
      currency: "NGN",
      settlement_schedule: "T+1",
      settlement_ready: true,
      checked_at: "2026-07-26T10:00:00Z",
    });
    expect(readiness).not.toHaveProperty("provider_reference");
    expect(readiness).not.toHaveProperty("provider_id");
  });

  it("fails closed when Django returns an invalid financial projection", async () => {
    mocks.apiRequest.mockResolvedValue({
      items: [{ ...payment(), available_amount_kobo: -1 }],
      next_cursor: null,
      has_more: false,
    });

    await expect(getPayments({})).rejects.toMatchObject({
      code: "incompatible_api_response",
      status: 503,
    });
  });
});
