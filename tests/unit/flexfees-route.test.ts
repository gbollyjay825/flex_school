import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  createHandoff: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/public-payment", () => ({
  createFlexFeesHandoff: mocks.createHandoff,
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {},
}));

import { GET } from "@/app/pay/[token]/flexfees/route";

const token = "abcdefghijklmnopqrstuvwxyzABCDEFGH";

beforeEach(() => {
  vi.clearAllMocks();
  mocks.createHandoff.mockResolvedValue({
    url: "https://flexfees.lsq.app/",
  });
});

describe("browser FlexFees handoff route", () => {
  it("records the handoff before redirecting to the exact private destination", async () => {
    const response = await GET(
      new Request(`https://flexschools.ng/pay/${token}/flexfees`),
      { params: Promise.resolve({ token }) },
    );

    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe(
      "https://flexfees.lsq.app/",
    );
    expect(response.headers.get("referrer-policy")).toBe("no-referrer");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(mocks.createHandoff).toHaveBeenCalledWith(
      token,
      expect.stringMatching(
        /^browser-handoff-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
      ),
    );
  });

  it("fails closed when the backend returns any other destination", async () => {
    mocks.createHandoff.mockResolvedValueOnce({
      url: "https://attacker.example/",
    });

    const response = await GET(
      new Request(`https://flexschools.ng/pay/${token}/flexfees`),
      { params: Promise.resolve({ token }) },
    );

    expect(response.status).toBe(502);
    await expect(response.json()).resolves.toMatchObject({
      error: { code: "invalid_handoff_destination" },
    });
  });
});
