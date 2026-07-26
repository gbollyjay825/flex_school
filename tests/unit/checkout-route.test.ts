import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  initialize: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/public-payment", () => ({
  initializePublicCheckout: mocks.initialize,
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {},
}));

import { POST } from "@/app/pay/[token]/checkout/route";

const token = "abcdefghijklmnopqrstuvwxyzABCDEFGH";
const reference = "FS-0123456789ABCDEF0123456789ABCDEF";

beforeEach(() => {
  vi.clearAllMocks();
  mocks.initialize.mockResolvedValue({
    reference,
    amount_kobo: 125_000,
    currency: "NGN",
    status: "initialized",
    authorization_url: "https://checkout.paystack.com/access",
    access_code: "access",
    initialized_at: "2026-07-26T10:00:00Z",
    succeeded_at: null,
  });
});

describe("public checkout route", () => {
  it("sets a short-lived HttpOnly same-site callback binding", async () => {
    const response = await POST(
      new Request(`https://flexschools.ng/pay/${token}/checkout`, {
        method: "POST",
        headers: { "Idempotency-Key": "checkout-route-test" },
      }),
      { params: Promise.resolve({ token }) },
    );

    expect(response.status).toBe(201);
    expect(mocks.initialize).toHaveBeenCalledWith(
      token,
      "checkout-route-test",
    );
    const cookie = response.headers.get("set-cookie") ?? "";
    expect(cookie).toContain(`flexschools_checkout_${reference}=${token}`);
    expect(cookie).toMatch(/HttpOnly/i);
    expect(cookie).toMatch(/SameSite=Lax/i);
    expect(cookie).toMatch(/Path=\/payments\/callback/i);
    expect(cookie).toMatch(/Max-Age=7200/i);
  });

  it("rejects a missing idempotency key before calling Django", async () => {
    const response = await POST(
      new Request(`https://flexschools.ng/pay/${token}/checkout`, {
        method: "POST",
      }),
      { params: Promise.resolve({ token }) },
    );

    expect(response.status).toBe(422);
    expect(mocks.initialize).not.toHaveBeenCalled();
  });
});
