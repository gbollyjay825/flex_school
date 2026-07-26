export const ADMIN_E2E_ROLE_COOKIE = "flexschools-admin-e2e-role";

export const ADMIN_E2E_ROLES = {
  superAdmin: "super-admin",
  supportAdmin: "support-admin",
} as const;

export type AdminE2ERole = typeof ADMIN_E2E_ROLES[keyof typeof ADMIN_E2E_ROLES];

export const ADMIN_E2E_SUBJECTS: Readonly<Record<AdminE2ERole, string>> = {
  [ADMIN_E2E_ROLES.superAdmin]: "auth0|admin-e2e-super",
  [ADMIN_E2E_ROLES.supportAdmin]: "auth0|admin-e2e-support",
};

export function adminE2ESubjectForRole(role: string | undefined): string | null {
  if (role === ADMIN_E2E_ROLES.superAdmin || role === ADMIN_E2E_ROLES.supportAdmin) {
    return ADMIN_E2E_SUBJECTS[role];
  }
  return null;
}
