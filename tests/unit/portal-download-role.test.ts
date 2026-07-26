import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  requirePortalContext: vi.fn(),
  servePortalSchoolDownload: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/portal-download", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/lib/server/portal-download")>();
  return {
    ...actual,
    servePortalSchoolDownload: mocks.servePortalSchoolDownload,
  };
});

import { GET as downloadBatchFailures } from "@/app/portal/downloads/batches/[batchId]/failures/route";
import { GET as downloadDocument } from "@/app/portal/downloads/documents/[documentId]/route";
import { GET as downloadReceipt } from "@/app/portal/downloads/receipts/[receiptId]/route";

const ID = "11111111-1111-4111-8111-111111111111";

function roleContext(role: string) {
  return {
    activeMembership: { role_codes: [role] },
    platformRoleCodes: [],
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.servePortalSchoolDownload.mockResolvedValue(
    new Response("download", { status: 200 }),
  );
});

describe("portal download role composition", () => {
  it.each([
    ["billing document", downloadDocument],
    ["batch failure export", downloadBatchFailures],
  ])("fails closed for a parent-only %s", async (_label, handler) => {
    mocks.requirePortalContext.mockResolvedValue(roleContext("parent"));

    const response = await handler(new Request("https://example.test"), {
      params: Promise.resolve(
        handler === downloadDocument ? { documentId: ID } : { batchId: ID },
      ) as never,
    });

    expect(response.status).toBe(403);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(mocks.servePortalSchoolDownload).not.toHaveBeenCalled();
  });

  it("preserves staff document downloads", async () => {
    mocks.requirePortalContext.mockResolvedValue(roleContext("school_admin"));

    const response = await downloadDocument(
      new Request("https://example.test"),
      { params: Promise.resolve({ documentId: ID }) },
    );

    expect(response.status).toBe(200);
    expect(mocks.servePortalSchoolDownload).toHaveBeenCalledWith({
      filename: `flexschools-document-${ID}.pdf`,
      permission: "school.invoices.read",
      suffix: `/billing-documents/${ID}`,
    });
  });

  it.each([
    ["inline view", "https://example.test/portal/downloads/receipts", "inline"],
    [
      "explicit download",
      "https://example.test/portal/downloads/receipts?download=1",
      "attachment",
    ],
  ])("proxies an authenticated receipt %s without exposing the API origin", async (
    _label,
    requestUrl,
    disposition,
  ) => {
    mocks.requirePortalContext.mockResolvedValue(roleContext("school_admin"));

    const response = await downloadReceipt(new Request(requestUrl), {
      params: Promise.resolve({ receiptId: ID }),
    });

    expect(response.status).toBe(200);
    expect(mocks.servePortalSchoolDownload).toHaveBeenCalledWith({
      disposition,
      filename: expect.any(Function),
      permission: "school.payments.read",
      suffix: `/receipts/${ID}/file`,
    });
    const options = mocks.servePortalSchoolDownload.mock.calls.at(-1)?.[0];
    expect(options.filename("image/png")).toBe(`receipt-${ID}.png`);
    expect(options.filename("image/jpeg")).toBe(`receipt-${ID}.jpg`);
    expect(requestUrl).not.toContain("/api/v1");
  });
});
