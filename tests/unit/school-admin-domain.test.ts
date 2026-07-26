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

import {
  getSchoolAdminMemberships,
  getSchoolAuditEvents,
  getSchoolInvitations,
  getSchoolRoleAssignments,
  getSchoolRoles,
  normalizeAuditTimestamp,
} from "@/lib/server/school-admin";

const schoolId = "00000000-0000-4000-8000-000000000001";
const cursor = "cD0yMDI2LTA3LTI2KzAwJTNBMDA=";

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
  mocks.apiRequest.mockResolvedValue({
    has_more: false,
    items: [],
    next_cursor: null,
  });
});

describe("school administration data access", () => {
  it("normalizes supported audit times to explicit UTC instants", () => {
    expect(normalizeAuditTimestamp("2026-07-26T09:30")).toBe(
      "2026-07-26T09:30:00Z",
    );
    expect(normalizeAuditTimestamp("2026-07-26T09:30:00+01:00")).toBe(
      "2026-07-26T09:30:00+01:00",
    );
    expect(normalizeAuditTimestamp("not-a-date")).toBeUndefined();
  });

  it("uses a single cursor-backed request for invitations", async () => {
    await getSchoolInvitations(cursor);

    expect(mocks.apiRequest).toHaveBeenCalledOnce();
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/invitations?cursor=${encodeURIComponent(cursor)}&page_size=25`,
      {
        method: "GET",
        requiredPermission: "school.memberships.read",
      },
    );
  });

  it("passes membership search, status, and cursor to Django", async () => {
    await getSchoolAdminMemberships({
      cursor,
      query: "Ada Owner",
      status: "active",
    });

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/memberships?cursor=${encodeURIComponent(cursor)}&page_size=25&q=Ada+Owner&status=active`,
      {
        method: "GET",
        requiredPermission: "school.memberships.read",
      },
    );
  });

  it("scopes role catalogs and assignments to the active school", async () => {
    await getSchoolRoles(cursor);
    await getSchoolRoleAssignments({ cursor, userId: schoolId });

    expect(mocks.apiRequest.mock.calls).toEqual([
      [
        `/admin/roles?cursor=${encodeURIComponent(cursor)}&page_size=50&school_id=${schoolId}`,
        {
          method: "GET",
          requiredPermission: "school.permissions.read",
        },
      ],
      [
        `/admin/role-assignments?cursor=${encodeURIComponent(cursor)}&page_size=25&school_id=${schoolId}&user_id=${schoolId}`,
        {
          method: "GET",
          requiredPermission: "school.permissions.read",
        },
      ],
    ]);
  });

  it("keeps audit filtering server-side with a stable cursor", async () => {
    await getSchoolAuditEvents({
      action: "membership.status_changed",
      actorUserId: schoolId,
      cursor,
      occurredBefore: "2026-07-27T00:00",
      occurredFrom: "2026-07-26T00:00",
      outcome: "success",
      query: "membership",
    });

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/admin/audit-logs?action=membership.status_changed&actor_user_id=${schoolId}&cursor=${encodeURIComponent(cursor)}&occurred_before=2026-07-27T00%3A00%3A00Z&occurred_from=2026-07-26T00%3A00%3A00Z&outcome=success&page_size=25&q=membership&school_id=${schoolId}`,
      {
        method: "GET",
        requiredPermission: "school.audit.read",
      },
    );
  });
});
