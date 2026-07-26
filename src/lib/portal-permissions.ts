import type { PortalContext } from "@/lib/server/portal-context";

export function hasPortalPermission(
  context: PortalContext,
  permission: string,
): boolean {
  return (
    context.activeMembership.permission_codes.includes(permission) ||
    context.platformPermissionCodes.includes(permission)
  );
}

export function hasEveryPortalPermission(
  context: PortalContext,
  permissions: readonly string[],
): boolean {
  return permissions.every((permission) =>
    hasPortalPermission(context, permission),
  );
}

const UNSCOPED_FINANCE_ROLES = new Set([
  "school_owner",
  "school_admin",
  "bursar",
  "accountant",
]);

/**
 * A membership with the parent role must not consume school-wide finance
 * endpoints unless it also has an explicitly finance-authorized staff role.
 *
 * A parent who is also a teacher still receives family-scoped finance data;
 * the teacher role does not imply school-wide billing access.
 */
export function isFamilyOnlyPortalContext(context: PortalContext): boolean {
  const roles = context.activeMembership.role_codes;
  return (
    roles.includes("parent") &&
    !roles.some((role) => UNSCOPED_FINANCE_ROLES.has(role)) &&
    context.platformRoleCodes.length === 0
  );
}
