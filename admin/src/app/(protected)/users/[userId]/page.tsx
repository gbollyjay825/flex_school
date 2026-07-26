import type { Metadata } from "next";
import Link from "next/link";
import { CalendarDays, Mail, ShieldCheck, UserRound } from "lucide-react";
import { notFound } from "next/navigation";
import {
  changeMembershipStatusAction,
  changeUserStatusAction,
  revokeRoleAssignmentAction,
} from "@/app/actions";
import { DirectoryPagination } from "@/components/directory-pagination";
import { MutationForm } from "@/components/mutation-form";
import { PageHeader, StatusBadge } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDate, formatDateTime } from "@/lib/format";

export const metadata: Metadata = { title: "User record" };

function metadataSummary(metadata: Record<string, unknown>) {
  if (typeof metadata.reason === "string") return metadata.reason;
  return Object.entries(metadata).slice(0, 3).map(([key, value]) => `${key.replaceAll("_", " ")}: ${String(value)}`).join(" · ") || "No additional event metadata.";
}

export default async function UserDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ userId: string }>;
  searchParams: Promise<{ membership_cursor?: string; role_cursor?: string; audit_cursor?: string }>;
}) {
  const viewer = await requirePermission("platform.users.read");
  const { userId } = await params;
  const {
    membership_cursor: membershipCursor,
    role_cursor: roleCursor,
    audit_cursor: auditCursor,
  } = await searchParams;
  const api = await getAdminApi();
  const user = await api.getUser(userId);
  if (!user) notFound();

  const canManageUsers = hasPermission(viewer.permissions, "platform.users.manage");
  const canAssignRoles = hasPermission(viewer.permissions, "platform.roles.assign");
  const canReadAudit = hasPermission(viewer.permissions, "platform.audit.read");
  const [roles, memberships, assignments, audit] = await Promise.all([
    api.listRoles(),
    api.listMemberships({ userId, cursor: membershipCursor, pageSize: 20 }),
    api.listRoleAssignments({ userId, cursor: roleCursor, includeRevoked: true, pageSize: 20 }),
    canReadAudit
      ? api.listAuditEvents({ actorUserId: userId, cursor: auditCursor, pageSize: 8 })
      : Promise.resolve({ items: [], nextCursor: null, hasMore: false }),
  ]);
  const activeAssignments = assignments.items.filter((assignment) => !assignment.revokedAt);

  return (
    <>
      <PageHeader
        backHref="/users"
        eyebrow={`User record · ${user.id}`}
        title={user.name}
        description={user.email}
        actions={<StatusBadge value={user.status} />}
      />
      <section className="recordHero userRecordHero">
        <div className="recordIdentity">
          <span className="recordMonogram recordAvatar">{user.initials}</span>
          <div><p>Identity</p><strong>{user.name}</strong><a href={`mailto:${user.email}`}><Mail size={14} />{user.email}</a></div>
        </div>
        <div className="recordFact"><UserRound size={18} /><span><strong>{memberships.items.length}{memberships.hasMore ? "+" : ""}</strong><small>Memberships shown</small></span></div>
        <div className="recordFact"><ShieldCheck size={18} /><span><strong>{activeAssignments.length}{assignments.hasMore ? "+" : ""}</strong><small>Active roles shown</small></span></div>
        <div className="recordFact"><CalendarDays size={18} /><span><strong>{user.lastActiveAt ? formatDateTime(user.lastActiveAt) : "Never"}</strong><small>Last active</small></span></div>
      </section>

      <div className="recordGrid recordGridWide">
        <section className="paperPanel">
          <div className="panelHeading"><div><p className="eyebrow">Access scope</p><h2>Memberships</h2></div><span className="countStamp">{memberships.items.length}{memberships.hasMore ? "+" : ""}</span></div>
          <div className="membershipCards">
            {memberships.items.map((membership) => (
              <article className="membershipCard" key={membership.id}>
                <div><p>School scope</p><h3>{membership.scopeLabel}</h3></div>
                <dl>
                  <div><dt>Role</dt><dd>{membership.roleCodes.map((code) => roles.find((role) => role.code === code)?.name ?? code).join(", ") || "No active role"}</dd></div>
                  <div><dt>Joined</dt><dd>{formatDate(membership.joinedAt)}</dd></div>
                </dl>
                <StatusBadge value={membership.status} />
                {canManageUsers && membership.status !== "revoked" && (
                  <details className="inlineAction">
                    <summary>Change membership</summary>
                    <MutationForm action={changeMembershipStatusAction} submitLabel="Save membership">
                      <input type="hidden" name="schoolId" value={membership.schoolId} />
                      <input type="hidden" name="membershipId" value={membership.id} />
                      <input type="hidden" name="userId" value={user.id} />
                      <label className="fieldLabel">New status
                        <select name="status" defaultValue={membership.status === "suspended" ? "active" : "suspended"}>
                          <option value="active">Active</option>
                          <option value="suspended">Suspended</option>
                          <option value="revoked">Revoked</option>
                        </select>
                      </label>
                      <label className="fieldLabel">Reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                      <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this access change.</label>
                    </MutationForm>
                  </details>
                )}
              </article>
            ))}
            {memberships.items.length === 0 && <p className="noResults">This user has no school memberships.</p>}
          </div>
          <DirectoryPagination
            nextCursor={memberships.nextCursor}
            hasMore={memberships.hasMore}
            parameters={{ role_cursor: roleCursor, audit_cursor: auditCursor }}
            cursorParameter="membership_cursor"
            label="User memberships"
          />
        </section>

        <aside className="paperPanel definitionPanel">
          <div className="panelHeading"><div><p className="eyebrow">Identity details</p><h2>Account</h2></div></div>
          <dl className="definitionList">
            <div><dt>User ID</dt><dd>{user.id}</dd></div>
            <div><dt>Email</dt><dd>{user.email}</dd></div>
            <div><dt>Status</dt><dd>{user.status}</dd></div>
            <div><dt>Created</dt><dd>{formatDate(user.createdAt)}</dd></div>
            <div><dt>Last active</dt><dd>{user.lastActiveAt ? formatDateTime(user.lastActiveAt) : "Never"}</dd></div>
          </dl>
          {canManageUsers && (
            <details className={user.status === "active" ? "inlineAction dangerCard" : "inlineAction"}>
              <summary>{user.status === "suspended" ? "Reactivate account" : "Suspend account"}</summary>
              <MutationForm action={changeUserStatusAction} submitLabel={user.status === "suspended" ? "Reactivate user" : "Suspend user"}>
                <input type="hidden" name="userId" value={user.id} />
                <input type="hidden" name="operation" value={user.status === "suspended" ? "reactivate" : "suspend"} />
                <label className="fieldLabel">Audit reason<textarea name="reason" required minLength={5} maxLength={1000} rows={3} /></label>
                <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this account change.</label>
              </MutationForm>
            </details>
          )}
        </aside>
      </div>

      <section className="paperPanel detailSection">
        <div className="panelHeading">
          <div><p className="eyebrow">Role assignment register</p><h2>Assigned roles</h2></div>
          <Link className="textLink" href={`/access?q=${encodeURIComponent(user.email)}`}>Assign role</Link>
        </div>
        <div className="compactList">
          {assignments.items.map((assignment) => {
            const role = roles.find((candidate) => candidate.code === assignment.roleCode);
            return (
              <article className="compactRow compactRowWrap" key={assignment.id}>
                <span className="avatar avatarLight"><ShieldCheck size={15} /></span>
                <span><strong>{role?.name ?? assignment.roleCode}</strong><small>{assignment.schoolId ? `School ${assignment.schoolId}` : "Platform scope"} · {assignment.assignmentReason}</small></span>
                <StatusBadge value={assignment.revokedAt ? "revoked" : "active"} />
                {canAssignRoles && !assignment.revokedAt && (
                  <details className="inlineAction dangerCard">
                    <summary>Revoke</summary>
                    <MutationForm action={revokeRoleAssignmentAction} submitLabel="Revoke role">
                      <input type="hidden" name="assignmentId" value={assignment.id} />
                      <input type="hidden" name="userId" value={user.id} />
                      <label className="fieldLabel">Reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                      <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this role revocation.</label>
                    </MutationForm>
                  </details>
                )}
              </article>
            );
          })}
          {assignments.items.length === 0 && <p className="noResults">No role assignments were found.</p>}
        </div>
        <DirectoryPagination
          nextCursor={assignments.nextCursor}
          hasMore={assignments.hasMore}
          parameters={{ membership_cursor: membershipCursor, audit_cursor: auditCursor }}
          cursorParameter="role_cursor"
          label="Role assignments"
        />
      </section>

      {canReadAudit && (
        <section className="paperPanel detailActivity">
          <div className="panelHeading"><div><p className="eyebrow">Audit excerpt</p><h2>Actions by this user</h2></div></div>
          {audit.items.map((event) => (
            <div className="auditExcerpt" key={event.id}>
              <time>{formatDateTime(event.occurredAt)}</time>
              <span><strong>{event.action.replaceAll(".", " ")}</strong><small>{metadataSummary(event.metadata)}</small></span>
              <StatusBadge value={event.outcome} />
            </div>
          ))}
          {audit.items.length === 0 && <p className="noResults">No recent audit events were attributed to this user.</p>}
          <DirectoryPagination
            nextCursor={audit.nextCursor}
            hasMore={audit.hasMore}
            parameters={{ membership_cursor: membershipCursor, role_cursor: roleCursor }}
            cursorParameter="audit_cursor"
            label="User audit"
          />
        </section>
      )}
    </>
  );
}
