import { describe, expect, it } from "vitest";
import {
  ADMIN_E2E_ROLES,
  ADMIN_E2E_SUBJECTS,
  adminE2ESubjectForRole,
} from "./e2e-contract";

describe("admin E2E authentication contract", () => {
  it("maps only the two reviewed test roles to fixed Django subjects", () => {
    expect(adminE2ESubjectForRole(ADMIN_E2E_ROLES.superAdmin))
      .toBe(ADMIN_E2E_SUBJECTS[ADMIN_E2E_ROLES.superAdmin]);
    expect(adminE2ESubjectForRole(ADMIN_E2E_ROLES.supportAdmin))
      .toBe(ADMIN_E2E_SUBJECTS[ADMIN_E2E_ROLES.supportAdmin]);
    expect(adminE2ESubjectForRole("platform_super_admin")).toBeNull();
    expect(adminE2ESubjectForRole("auth0|attacker-controlled")).toBeNull();
    expect(adminE2ESubjectForRole(undefined)).toBeNull();
  });
});
