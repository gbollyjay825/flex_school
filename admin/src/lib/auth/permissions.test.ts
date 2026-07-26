import { describe, expect, it } from "vitest";
import { hasPermission } from "./permissions";

describe("hasPermission", () => {
  it("recognizes an exact stable permission code", () => {
    expect(hasPermission(["platform.schools.read"], "platform.schools.read")).toBe(true);
  });

  it("does not infer access from a related permission", () => {
    expect(hasPermission(["platform.schools.read"], "platform.schools.manage")).toBe(false);
  });
});
