import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PortalContext } from "@/lib/server/portal-context";

const mocks = vi.hoisted(() => ({
  getPortalContext: vi.fn(),
  getSchoolDashboard: vi.fn(),
  redirect: vi.fn((location: string) => {
    throw { location };
  }),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: mocks.redirect }));
vi.mock("@/lib/server/portal-context", () => ({
  getPortalContext: mocks.getPortalContext,
}));
vi.mock("@/lib/server/portal-domain", () => ({
  getSchoolDashboard: mocks.getSchoolDashboard,
}));

import DashboardPage from "@/app/portal/page";

const SCHOOL_ID = "11111111-1111-4111-8111-111111111111";
const USER_ID = "22222222-2222-4222-8222-222222222222";

function readyContext(
  roleCode: "parent" | "teacher",
  permissionCodes: string[],
): { context: PortalContext; state: "ready" } {
  return {
    context: {
      activeMembership: {
        id: "33333333-3333-4333-8333-333333333333",
        permission_codes: permissionCodes,
        role_codes: [roleCode],
        school: {
          id: SCHOOL_ID,
          name: "Role Routing School",
          slug: "role-routing-school",
          status: "active",
        },
        status: "active",
      },
      memberships: [],
      platformPermissionCodes: [],
      platformRoleCodes: [],
      user: {
        email: `${roleCode}@example.test`,
        full_name: roleCode,
        id: USER_ID,
        status: "active",
      },
    },
    state: "ready",
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("portal dashboard role routing", () => {
  it.each([
    [
      "teacher",
      ["school.profile.read", "school.academics.read", "school.students.read"],
      "/portal/academics",
    ],
    [
      "parent",
      [
        "school.profile.read",
        "school.students.read",
        "school.invoices.read",
        "school.payments.read",
      ],
      "/portal/students",
    ],
  ] as const)(
    "redirects a %s to the first authorized portal route",
    async (roleCode, permissions, expectedLocation) => {
      mocks.getPortalContext.mockResolvedValue(
        readyContext(roleCode, [...permissions]),
      );

      await expect(DashboardPage()).rejects.toEqual({
        location: expectedLocation,
      });

      expect(mocks.redirect).toHaveBeenCalledOnce();
      expect(mocks.redirect).toHaveBeenCalledWith(expectedLocation);
      expect(mocks.getSchoolDashboard).not.toHaveBeenCalled();
    },
  );
});
