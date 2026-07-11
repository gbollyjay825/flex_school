import { describe, expect, it } from "vitest";
import { formatNaira, initials } from "@/lib/format";

describe("formatNaira", () => {
  it("uses the naira symbol and Nigerian grouping", () => {
    expect(formatNaira(185000)).toBe("₦185,000");
    expect(formatNaira(39640000)).toBe("₦39,640,000");
  });
});

describe("initials", () => {
  it("uses at most the first two names", () => {
    expect(initials("Hauwa Bello")).toBe("HB");
    expect(initials("Greenfield Model College")).toBe("GM");
  });
});
