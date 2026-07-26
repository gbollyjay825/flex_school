import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/django-api", () => ({
  djangoPublicApiRequest: mocks.apiRequest,
}));

import { getPublicCheckout } from "@/lib/server/public-payment";
import {
  publicCheckoutReturnCookieName,
  publicCheckoutReturnPath,
} from "@/lib/public-payment";

const token = "abcdefghijklmnopqrstuvwxyzABCDEFGH";
const reference = "FS-0123456789ABCDEF0123456789ABCDEF";

function checkout() {
  return {
    reference,
    amount_kobo: 125_000,
    currency: "NGN",
    status: "initialized",
    authorization_url: "https://checkout.paystack.com/access",
    access_code: "access",
    initialized_at: "2026-07-26T10:00:00Z",
    succeeded_at: null,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("public checkout response validation", () => {
  it("builds only a same-origin return path for FlexSchools references", () => {
    expect(publicCheckoutReturnCookieName(reference)).toBe(
      `flexschools_checkout_${reference}`,
    );
    expect(publicCheckoutReturnPath(reference, token)).toBe(
      `/pay/${token}?reference=${reference}`,
    );
    expect(
      publicCheckoutReturnPath("https://attacker.invalid", token),
    ).toBeNull();
    expect(() =>
      publicCheckoutReturnCookieName("reference=unsafe"),
    ).toThrow(/reference is invalid/i);
  });

  it("allows a provider initialization that is still pending", async () => {
    mocks.apiRequest.mockResolvedValue({
      ...checkout(),
      status: "pending",
      authorization_url: "",
      access_code: "",
      initialized_at: null,
    });

    await expect(getPublicCheckout(token, reference)).resolves.toMatchObject({
      status: "pending",
      authorization_url: "",
    });
  });

  it("rejects an initialized checkout that points outside Paystack", async () => {
    mocks.apiRequest.mockResolvedValue({
      ...checkout(),
      authorization_url: "https://attacker.invalid/checkout",
    });

    await expect(getPublicCheckout(token, reference)).rejects.toThrow(
      /Paystack authorization URL is invalid/i,
    );
  });

  it("requires provider-confirmed success metadata before showing success", async () => {
    mocks.apiRequest.mockResolvedValue({
      ...checkout(),
      status: "succeeded",
      succeeded_at: null,
    });

    await expect(getPublicCheckout(token, reference)).rejects.toThrow(
      /Confirmed Paystack checkout data is incomplete/i,
    );
  });
});
