import { describe, expect, it } from "vitest";
import { getLoginHref, sanitizeReturnPath } from "./return-path";

describe("admin return path allowlist", () => {
  it.each([
    ["/", "/"],
    ["/schools?status=active", "/schools?status=active"],
    ["/users/18", "/users/18"],
    ["/audit?outcome=denied", "/audit?outcome=denied"],
  ])("allows %s", (input, expected) => {
    expect(sanitizeReturnPath(input)).toBe(expected);
  });

  it.each([
    "https://attacker.example/admin",
    "//attacker.example/admin",
    "/unknown",
    "\\\\attacker.example",
  ])("rejects %s", (input) => {
    expect(sanitizeReturnPath(input)).toBe("/");
  });

  it("encodes the safe path for Auth0", () => {
    expect(getLoginHref("/schools?status=active"))
      .toBe("/auth/login?returnTo=%2Fschools%3Fstatus%3Dactive");
  });
});
