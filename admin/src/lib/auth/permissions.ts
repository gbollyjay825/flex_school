import type { PermissionKey } from "@/lib/api/types";

export const permissionLabels: Record<PermissionKey, string> = {
  "platform.dashboard.read": "View the platform dashboard",
  "platform.schools.read": "View every school",
  "platform.schools.manage": "Manage schools",
  "platform.users.read": "View platform users",
  "platform.users.manage": "Manage platform users",
  "platform.roles.assign": "Assign protected roles",
  "platform.audit.read": "View platform audit history",
  "platform.audit.export": "Export platform audit history",
  "platform.providers.read": "View provider configuration status",
  "platform.jobs.manage": "Manage background jobs",
  "school.profile.read": "View school profile",
  "school.profile.manage": "Manage school profile",
  "school.memberships.read": "View school memberships",
  "school.memberships.manage": "Manage school memberships",
  "school.roles.assign": "Assign school roles",
  "school.permissions.read": "View school access policy",
  "school.audit.read": "View school audit history",
  "school.audit.export": "Export school audit history",
  "school.academics.read": "View academic structure",
  "school.academics.manage": "Manage academic structure",
  "school.students.read": "View students",
  "school.students.manage": "Manage students",
  "school.imports.manage": "Manage student imports",
  "school.fee_schedules.read": "View fee schedules",
  "school.fee_schedules.manage": "Manage fee schedules",
  "school.invoices.read": "View invoices",
  "school.invoices.manage": "Manage invoices",
  "school.invoices.issue": "Issue invoices",
  "school.payments.read": "View payments",
  "school.payments.manage": "Manage payment operations",
  "school.settlements.read": "View settlements",
  "school.messaging.read": "View communications",
  "school.messaging.manage": "Manage communications",
  "school.reporting.read": "View reporting",
};

export function hasPermission(
  permissions: readonly PermissionKey[],
  required: PermissionKey,
) {
  return permissions.includes(required);
}
