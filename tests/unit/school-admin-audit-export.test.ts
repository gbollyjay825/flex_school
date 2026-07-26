import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  requirePortalContext: vi.fn(),
  servePortalDownload: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/portal-download", () => ({
  servePortalDownload: mocks.servePortalDownload,
}));

import { GET } from "@/app/portal/settings/audit-export/route";

const schoolId = "00000000-0000-4000-8000-000000000001";

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
  mocks.servePortalDownload.mockResolvedValue(
    new Response("id,action\n", {
      headers: { "Content-Type": "text/csv" },
    }),
  );
});

describe("school audit export route", () => {
  it("allowlists filters and forces the active school scope", async () => {
    const response = await GET(
      new Request(
        "https://portal.example/portal/settings/audit-export" +
          "?action=membership.status_changed" +
          `&actor_user_id=${schoolId}` +
          "&outcome=success" +
          "&q=membership" +
          "&occurred_from=2026-07-26T00%3A00" +
          "&occurred_before=2026-07-27T00%3A00" +
          "&school_id=attacker-school" +
          "&cursor=attacker-cursor",
      ),
    );

    expect(response.status).toBe(200);
    expect(mocks.servePortalDownload).toHaveBeenCalledWith(
      expect.objectContaining({
        apiPath:
          `/admin/audit-logs/export?school_id=${schoolId}` +
          "&action=membership.status_changed" +
          `&actor_user_id=${schoolId}` +
          "&outcome=success" +
          "&q=membership" +
          "&occurred_from=2026-07-26T00%3A00%3A00Z" +
          "&occurred_before=2026-07-27T00%3A00%3A00Z",
        permission: "school.audit.export",
      }),
    );
  });

  it("drops malformed actor, outcome, and timestamps", async () => {
    await GET(
      new Request(
        "https://portal.example/portal/settings/audit-export" +
          "?actor_user_id=not-a-uuid&outcome=pending" +
          "&occurred_from=not-a-date",
      ),
    );

    expect(mocks.servePortalDownload).toHaveBeenCalledWith(
      expect.objectContaining({
        apiPath: `/admin/audit-logs/export?school_id=${schoolId}`,
      }),
    );
  });
});
