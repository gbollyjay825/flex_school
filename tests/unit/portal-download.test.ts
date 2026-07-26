import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  portalApiDownload: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/portal-api", () => ({
  portalApiDownload: mocks.portalApiDownload,
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: vi.fn(),
}));

import { servePortalDownload } from "@/lib/server/portal-download";

beforeEach(() => {
  vi.clearAllMocks();
});

describe("portal binary download proxy", () => {
  it.each([
    ["image/png", "receipt.png"],
    ["image/jpeg", "receipt.jpg"],
  ])("serves a private inline %s without exposing the Django origin", async (
    contentType,
    filename,
  ) => {
    mocks.portalApiDownload.mockResolvedValue({
      body: new Uint8Array([1, 2, 3]).buffer,
      contentType,
      requestId: "receipt-file-request",
    });

    const response = await servePortalDownload({
      apiPath:
        "/schools/11111111-1111-4111-8111-111111111111/receipts/22222222-2222-4222-8222-222222222222/file",
      disposition: "inline",
      filename,
      permission: "school.payments.read",
    });

    expect(mocks.portalApiDownload).toHaveBeenCalledWith(
      expect.stringMatching(/^\/schools\//),
      "school.payments.read",
    );
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe(contentType);
    expect(response.headers.get("content-disposition")).toBe(
      `inline; filename="${filename}"`,
    );
    expect(response.headers.get("cache-control")).toBe("private, no-store");
    expect(response.headers.get("content-security-policy")).toBe(
      "default-src 'none'; sandbox",
    );
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    expect(response.headers.get("x-request-id")).toBe("receipt-file-request");
    expect(await response.arrayBuffer()).toEqual(
      new Uint8Array([1, 2, 3]).buffer,
    );
  });
});
