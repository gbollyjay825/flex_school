import { describe, expect, it } from "vitest";

import { buildContentSecurityPolicy } from "@/lib/csp";

describe("portal content security policy", () => {
  it("uses a per-request nonce and never permits arbitrary inline scripts", () => {
    const policy = buildContentSecurityPolicy("request-nonce", false);

    expect(policy).toContain("script-src 'self' 'nonce-request-nonce' 'strict-dynamic'");
    expect(policy).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    expect(policy).not.toContain("'unsafe-eval'");
    expect(policy).toContain("upgrade-insecure-requests");
  });

  it("allows React development evaluation without weakening inline scripts", () => {
    const policy = buildContentSecurityPolicy("development-nonce", true);

    expect(policy).toContain("'unsafe-eval'");
    expect(policy).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    expect(policy).not.toContain("upgrade-insecure-requests");
  });
});
