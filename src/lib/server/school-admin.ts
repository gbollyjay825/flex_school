import "server-only";

import type {
  AuditEventPage,
  InvitationPage,
  MembershipPage,
  PermissionPage,
  RoleAssignmentPage,
  RolePage,
  School,
} from "@/generated/django";

import type { CursorCollection } from "./portal-api";
import { portalApiRequest } from "./portal-api";
import { requirePortalContext } from "./portal-context";

type QueryValue = boolean | number | string | null | undefined;

function queryString(values: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

async function schoolPath(
  suffix: `/${string}` | "",
): Promise<`/schools/${string}${string}`> {
  const context = await requirePortalContext();
  return `/schools/${context.activeMembership.school.id}${suffix}`;
}

export interface MembershipFilters {
  cursor?: string;
  query?: string;
  status?: string;
}

export interface AuditFilters {
  action?: string;
  actorUserId?: string;
  cursor?: string;
  occurredBefore?: string;
  occurredFrom?: string;
  outcome?: string;
  query?: string;
}

export function normalizeAuditTimestamp(
  value: string | undefined,
): string | undefined {
  if (!value) return undefined;
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) {
    return `${value}:00Z`;
  }
  if (
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(
      value,
    )
  ) {
    return value;
  }
  return undefined;
}

export async function getSchoolProfile(): Promise<School> {
  return portalApiRequest<School>(await schoolPath(""), {
    method: "GET",
    requiredPermission: "school.profile.read",
  });
}

export async function getSchoolInvitations(
  cursor?: string,
): Promise<InvitationPage> {
  const path = await schoolPath(
    `/invitations${queryString({ cursor, page_size: 25 })}`,
  );
  return portalApiRequest<InvitationPage>(path, {
    method: "GET",
    requiredPermission: "school.memberships.read",
  });
}

export async function getSchoolAdminMemberships(
  filters: MembershipFilters,
): Promise<MembershipPage> {
  const path = await schoolPath(
    `/memberships${queryString({
      cursor: filters.cursor,
      page_size: 25,
      q: filters.query,
      status: filters.status,
    })}`,
  );
  return portalApiRequest<MembershipPage>(path, {
    method: "GET",
    requiredPermission: "school.memberships.read",
  });
}

export async function getSchoolRoles(cursor?: string): Promise<RolePage> {
  const context = await requirePortalContext();
  return portalApiRequest<RolePage>(
    `/admin/roles${queryString({
      cursor,
      page_size: 50,
      school_id: context.activeMembership.school.id,
    })}`,
    {
      method: "GET",
      requiredPermission: "school.permissions.read",
    },
  );
}

export async function getSchoolPermissions(
  cursor?: string,
): Promise<PermissionPage> {
  const context = await requirePortalContext();
  return portalApiRequest<PermissionPage>(
    `/admin/permissions${queryString({
      cursor,
      page_size: 50,
      school_id: context.activeMembership.school.id,
    })}`,
    {
      method: "GET",
      requiredPermission: "school.permissions.read",
    },
  );
}

export async function getSchoolRoleAssignments(options: {
  cursor?: string;
  includeRevoked?: boolean;
  userId?: string;
}): Promise<RoleAssignmentPage> {
  const context = await requirePortalContext();
  return portalApiRequest<RoleAssignmentPage>(
    `/admin/role-assignments${queryString({
      cursor: options.cursor,
      include_revoked: options.includeRevoked,
      page_size: 25,
      school_id: context.activeMembership.school.id,
      user_id: options.userId,
    })}`,
    {
      method: "GET",
      requiredPermission: "school.permissions.read",
    },
  );
}

export async function getSchoolAuditEvents(
  filters: AuditFilters,
): Promise<AuditEventPage> {
  const context = await requirePortalContext();
  return portalApiRequest<AuditEventPage>(
    `/admin/audit-logs${queryString({
      action: filters.action,
      actor_user_id: filters.actorUserId,
      cursor: filters.cursor,
      occurred_before: normalizeAuditTimestamp(filters.occurredBefore),
      occurred_from: normalizeAuditTimestamp(filters.occurredFrom),
      outcome: filters.outcome,
      page_size: 25,
      q: filters.query,
      school_id: context.activeMembership.school.id,
    })}`,
    {
      method: "GET",
      requiredPermission: "school.audit.read",
    },
  );
}

export function emptyCursorCollection<T>(): CursorCollection<T> {
  return { has_more: false, items: [], next_cursor: null };
}
