export interface PortalNavigationItem {
  alternatePermissions?: readonly string[];
  href: string;
  label: string;
  permission: string;
}

export const PORTAL_NAVIGATION_ITEMS = [
  {
    href: "/portal",
    label: "Dashboard",
    permission: "school.reporting.read",
  },
  {
    href: "/portal/academics",
    label: "Academics",
    permission: "school.academics.read",
  },
  {
    href: "/portal/students",
    label: "Students",
    permission: "school.students.read",
  },
  {
    href: "/portal/imports",
    label: "CSV imports",
    permission: "school.imports.manage",
  },
  {
    href: "/portal/fees",
    label: "Fee schedules",
    permission: "school.fee_schedules.read",
  },
  {
    href: "/portal/invoices",
    label: "Invoices",
    permission: "school.invoices.read",
  },
  {
    href: "/portal/reconciliation",
    label: "Payments",
    permission: "school.payments.read",
  },
  {
    href: "/portal/settlements",
    label: "Settlements",
    permission: "school.settlements.read",
  },
  {
    href: "/portal/actions",
    label: "Communications",
    permission: "school.messaging.read",
  },
  {
    href: "/portal/reports",
    label: "Exports",
    permission: "school.reporting.read",
  },
  {
    href: "/portal/settings",
    label: "Settings",
    permission: "school.profile.read",
    alternatePermissions: ["school.memberships.read"],
  },
] as const satisfies readonly PortalNavigationItem[];

export function visiblePortalNavigation(
  membershipPermissions: readonly string[],
  platformPermissions: readonly string[],
): readonly PortalNavigationItem[] {
  const effective = new Set([
    ...membershipPermissions,
    ...platformPermissions,
  ]);
  return PORTAL_NAVIGATION_ITEMS.filter(
    (item) =>
      effective.has(item.permission) ||
      ("alternatePermissions" in item &&
        item.alternatePermissions.some((permission: string) =>
          effective.has(permission),
        )),
  );
}
