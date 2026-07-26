import { describe, expect, it } from "vitest";

import {
  authLoginPath,
  isInvitationAcceptancePath,
  isPortalPath,
  safeAuthenticationReturnPath,
  safePortalReturnPath,
} from "@/lib/navigation";
import { visiblePortalNavigation } from "@/lib/portal-navigation";

describe("portal authentication navigation", () => {
  const invitationToken =
    "11111111-1111-4111-8111-111111111111:abcdefghijklmnopqrstuvwxyzABCDE";

  it("allows portal-local paths and query state", () => {
    expect(
      safePortalReturnPath(
        "/portal/invoices?academic_year=2025%2F26&period=second-term",
      ),
    ).toBe(
      "/portal/invoices?academic_year=2025%2F26&period=second-term",
    );
  });

  it.each([
    "https://attacker.example/portal",
    "//attacker.example/portal",
    "/auth/logout",
    "/",
    "\\\\attacker.example\\portal",
    "javascript:alert(1)",
  ])("rejects an unsafe return path: %s", (candidate) => {
    expect(safePortalReturnPath(candidate)).toBe("/portal");
  });

  it("encodes the allowlisted return path", () => {
    expect(authLoginPath("/portal/invoices?status=overdue")).toBe(
      "/auth/login?returnTo=%2Fportal%2Finvoices%3Fstatus%3Doverdue",
    );
  });

  it("recognizes portal route boundaries", () => {
    expect(isPortalPath("/portal")).toBe(true);
    expect(isPortalPath("/portal/invoices")).toBe(true);
    expect(isPortalPath("/portal-attack")).toBe(false);
  });

  it("preserves only a canonical invitation acceptance return path", () => {
    const invitationPath =
      `/auth/invitations/accept?token=${encodeURIComponent(invitationToken)}`;

    expect(safeAuthenticationReturnPath(invitationPath)).toBe(invitationPath);
    expect(authLoginPath(invitationPath)).toBe(
      `/auth/login?returnTo=${encodeURIComponent(invitationPath)}`,
    );
    expect(isInvitationAcceptancePath("/auth/invitations/accept")).toBe(true);
    expect(isInvitationAcceptancePath("/auth/invitations/accept/extra")).toBe(
      false,
    );
  });

  it.each([
    "/auth/invitations/accept",
    "/auth/invitations/accept?token=short",
    `/auth/invitations/accept?token=${encodeURIComponent(invitationToken)}&next=https://attacker.example`,
    `/auth/invitations/accept?token=${encodeURIComponent(invitationToken)}&token=${encodeURIComponent(invitationToken)}`,
  ])("discards malformed invitation return state: %s", (candidate) => {
    expect(safeAuthenticationReturnPath(candidate)).toBe(
      "/auth/invitations/accept?state=invalid",
    );
  });

  it("rejects an external invitation return origin", () => {
    expect(
      safeAuthenticationReturnPath(
        `https://attacker.example/auth/invitations/accept?token=${invitationToken}`,
      ),
    ).toBe("/portal");
  });

  it("shows only navigation destinations authorized for the active school", () => {
    expect(
      visiblePortalNavigation(
        ["school.academics.read", "school.students.read"],
        [],
      ).map((item) => item.href),
    ).toEqual(["/portal/academics", "/portal/students"]);

    expect(
      visiblePortalNavigation(
        ["school.students.read"],
        ["school.imports.manage", "school.reporting.read"],
      ).map((item) => item.href),
    ).toEqual([
      "/portal",
      "/portal/students",
      "/portal/imports",
      "/portal/reports",
    ]);
  });

  it("shows school settings for either profile or membership readers", () => {
    expect(
      visiblePortalNavigation(["school.profile.read"], []).map(
        (item) => item.href,
      ),
    ).toEqual(["/portal/settings"]);
    expect(
      visiblePortalNavigation([], ["school.memberships.read"]).map(
        (item) => item.href,
      ),
    ).toEqual(["/portal/settings"]);
    expect(visiblePortalNavigation([], []).map((item) => item.href)).not.toContain(
      "/portal/settings",
    );
  });
});
