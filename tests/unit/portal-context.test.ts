import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  cookies: vi.fn(),
  getAuth0: vi.fn(),
  isTestBypassEnabled: vi.fn(),
  redirect: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: mocks.cookies }));
vi.mock("next/navigation", () => ({ redirect: mocks.redirect }));
vi.mock("@/lib/server/auth0", () => ({ getAuth0: mocks.getAuth0 }));
vi.mock("@/lib/server/env", () => ({
  isPortalTestAuthBypassEnabled: mocks.isTestBypassEnabled,
}));
vi.mock("@/lib/server/django-api", () => {
  class DjangoApiError extends Error {
    readonly requestId = "request-id";
    readonly status = 500;
  }

  return {
    DjangoApiError,
    djangoApiRequest: mocks.apiRequest,
  };
});

import { resolvePortalContext } from "@/lib/server/portal-context";

const authMe = {
  user: {
    id: "00000000-0000-4000-8000-000000000001",
    email: "portal.e2e@example.invalid",
    full_name: "Portal E2E Owner",
    status: "active",
  },
  platform: {
    role_codes: [],
    permission_codes: [],
  },
  memberships: [
    {
      id: "00000000-0000-4000-8000-000000000002",
      status: "active",
      school: {
        id: "00000000-0000-4000-8000-000000000003",
        name: "Greenfield Model College",
        slug: "greenfield-model-college",
        status: "active",
      },
      role_codes: ["school_owner"],
      permission_codes: [
        "school.academics.read",
        "school.academics.manage",
      ],
    },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.isTestBypassEnabled.mockReturnValue(true);
  mocks.cookies.mockResolvedValue({ get: vi.fn().mockReturnValue(undefined) });
  mocks.apiRequest.mockResolvedValue(authMe);
});

describe("portal E2E authentication", () => {
  it("derives the portal context from Django instead of a runtime fixture", async () => {
    await expect(resolvePortalContext()).resolves.toEqual({
      state: "ready",
      context: {
        activeMembership: authMe.memberships[0],
        memberships: authMe.memberships,
        platformPermissionCodes: [],
        platformRoleCodes: [],
        user: authMe.user,
      },
    });

    expect(mocks.getAuth0).not.toHaveBeenCalled();
    expect(mocks.apiRequest).toHaveBeenCalledWith("/auth/me", {
      accessToken: "",
      headers: { "X-Test-Auth0-Subject": "auth0|portal-e2e" },
      method: "GET",
    });
  });

  it("fails closed when Django returns an incompatible test identity", async () => {
    mocks.apiRequest.mockResolvedValue({ user: authMe.user });

    await expect(resolvePortalContext()).resolves.toEqual({
      message: "The school service returned an incompatible user profile.",
      state: "api_unavailable",
    });
  });
});
