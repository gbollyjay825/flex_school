import { describe, expect, it } from "vitest";

import { buildContentSecurityPolicy } from "./csp";

describe("admin content security policy", () => {
  it("uses a per-request nonce without allowing arbitrary inline scripts", () => {
    const policy = buildContentSecurityPolicy("request-nonce", false);

    expect(policy).toContain("script-src 'self' 'nonce-request-nonce' 'strict-dynamic'");
    expect(policy).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    expect(policy).not.toContain("'unsafe-eval'");
    expect(policy).toContain("upgrade-insecure-requests");
  });
});
