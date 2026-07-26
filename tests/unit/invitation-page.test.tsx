import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  accept: vi.fn(),
  getSession: vi.fn(),
  redirect: vi.fn((location: string) => {
    throw { location };
  }),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ redirect: mocks.redirect }));
vi.mock("@/lib/server/auth0", () => ({
  getAuth0: () => ({ getSession: mocks.getSession }),
}));
vi.mock("@/app/auth/invitations/accept/actions", () => ({
  acceptInvitationAction: mocks.accept,
}));

import InvitationAcceptancePage from "@/app/auth/invitations/accept/page";

const invitationToken =
  "11111111-1111-4111-8111-111111111111:abcdefghijklmnopqrstuvwxyzABCDE";
const canonicalPath =
  `/auth/invitations/accept?token=${encodeURIComponent(invitationToken)}`;

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getSession.mockResolvedValue({ user: { sub: "auth0|invited" } });
});

afterEach(() => {
  cleanup();
});

describe("invitation acceptance page", () => {
  it("requires an authenticated session while preserving the invitation", async () => {
    mocks.getSession.mockResolvedValue(null);

    await expect(
      InvitationAcceptancePage({
        searchParams: Promise.resolve({ token: invitationToken }),
      }),
    ).rejects.toEqual({
      location: `/auth/login?returnTo=${encodeURIComponent(canonicalPath)}`,
    });
  });

  it("offers an explicit acceptance action for a live invitation", async () => {
    render(
      await InvitationAcceptancePage({
        searchParams: Promise.resolve({ token: invitationToken }),
      }),
    );

    expect(
      screen.getByRole("heading", { name: /accept your school invitation/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /accept invitation/i }),
    ).toBeInTheDocument();
  });

  it.each([
    ["expired", /this invitation has expired/i],
    ["conflict", /this invitation is no longer pending/i],
    [
      "identity_mismatch",
      /this invitation belongs to a different account/i,
    ],
    ["invalid", /this invitation link is not valid/i],
  ] as const)("renders the %s state without a success control", async (state, heading) => {
    render(
      await InvitationAcceptancePage({
        searchParams: Promise.resolve({
          state,
          token: invitationToken,
        }),
      }),
    );

    expect(screen.getByRole("heading", { name: heading })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /accept invitation/i }),
    ).not.toBeInTheDocument();
  });

  it("shows a bounded support reference and a safe retry state", async () => {
    render(
      await InvitationAcceptancePage({
        searchParams: Promise.resolve({
          request_id: "request-123",
          state: "api_unavailable",
          token: invitationToken,
        }),
      }),
    );

    expect(screen.getByText(/request-123/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /accept invitation/i }),
    ).toBeInTheDocument();
  });
});
