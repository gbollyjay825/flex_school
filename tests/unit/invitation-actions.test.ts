import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  getAccessToken: vi.fn(),
  getSession: vi.fn(),
  redirect: vi.fn((location: string) => {
    throw { location };
  }),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: mocks.redirect }));
vi.mock("@/lib/server/auth0", () => ({
  getAuth0: () => ({
    getAccessToken: mocks.getAccessToken,
    getSession: mocks.getSession,
  }),
}));
vi.mock("@/lib/server/django-api", () => {
  class DjangoApiError extends Error {
    readonly code: string;
    readonly requestId: string;
    readonly status: number;

    constructor(options: {
      code: string;
      message: string;
      requestId: string;
      status: number;
    }) {
      super(options.message);
      this.code = options.code;
      this.requestId = options.requestId;
      this.status = options.status;
    }
  }

  return {
    DjangoApiError,
    djangoApiRequest: mocks.apiRequest,
  };
});

import { acceptInvitationAction } from "@/app/auth/invitations/accept/actions";
import { DjangoApiError } from "@/lib/server/django-api";
import { invitationFailureFromError } from "@/lib/server/invitation-acceptance";

const invitationToken =
  "11111111-1111-4111-8111-111111111111:abcdefghijklmnopqrstuvwxyzABCDE";
const canonicalPath =
  `/auth/invitations/accept?token=${encodeURIComponent(invitationToken)}`;

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getSession.mockResolvedValue({ user: { sub: "auth0|invited" } });
  mocks.getAccessToken.mockResolvedValue({ token: "server-access-token" });
  mocks.apiRequest.mockResolvedValue({ status: "active" });
});

describe("invitation acceptance server action", () => {
  it("re-authorizes and accepts through the server-only Django client", async () => {
    await expect(
      acceptInvitationAction(invitationToken, new FormData()),
    ).rejects.toEqual({ location: "/portal" });

    expect(mocks.getSession).toHaveBeenCalledOnce();
    expect(mocks.getAccessToken).toHaveBeenCalledOnce();
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      "/auth/invitations/accept",
      {
        accessToken: "server-access-token",
        body: JSON.stringify({ token: invitationToken }),
        method: "POST",
      },
    );
  });

  it("returns an unauthenticated user to the exact allowlisted invitation", async () => {
    mocks.getSession.mockResolvedValue(null);

    await expect(
      acceptInvitationAction(invitationToken, new FormData()),
    ).rejects.toEqual({
      location: `/auth/login?returnTo=${encodeURIComponent(canonicalPath)}`,
    });
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("maps identity mismatch without exposing backend details", async () => {
    mocks.apiRequest.mockRejectedValue(
      new DjangoApiError({
        code: "invitation_identity_mismatch",
        message: "Backend-only detail",
        requestId: "request-mismatch",
        status: 409,
      }),
    );

    await expect(
      acceptInvitationAction(invitationToken, new FormData()),
    ).rejects.toEqual({
      location:
        `${canonicalPath}&state=identity_mismatch` +
        "&request_id=request-mismatch",
    });
  });

  it("handles expired, conflict, unavailable, and session states distinctly", () => {
    expect(
      invitationFailureFromError(
        new DjangoApiError({
          code: "invitation_expired",
          message: "Expired",
          requestId: "expired-id",
          status: 409,
        }),
      ),
    ).toEqual({ requestId: "expired-id", state: "expired" });
    expect(
      invitationFailureFromError(
        new DjangoApiError({
          code: "conflict",
          message: "No longer pending",
          requestId: "conflict-id",
          status: 409,
        }),
      ),
    ).toEqual({ requestId: "conflict-id", state: "conflict" });
    expect(
      invitationFailureFromError(
        new DjangoApiError({
          code: "api_unavailable",
          message: "Unavailable",
          requestId: "unavailable-id",
          status: 503,
        }),
      ),
    ).toEqual({ requestId: "unavailable-id", state: "api_unavailable" });
    expect(
      invitationFailureFromError(
        new DjangoApiError({
          code: "authentication_required",
          message: "Sign in",
          requestId: "session-id",
          status: 401,
        }),
      ),
    ).toEqual({ requestId: "session-id", state: "session_expired" });
  });

  it("rejects malformed tokens before making any backend call", async () => {
    await expect(
      acceptInvitationAction("not-valid", new FormData()),
    ).rejects.toEqual({
      location: "/auth/invitations/accept?state=invalid",
    });
    expect(mocks.getSession).not.toHaveBeenCalled();
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });
});
