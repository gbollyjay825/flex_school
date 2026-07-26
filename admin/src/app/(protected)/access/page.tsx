import type { Metadata } from "next";
import Link from "next/link";
import { Check, Minus, Search, ShieldCheck } from "lucide-react";
import { revokeRoleAssignmentAction } from "@/app/actions";
import { DirectoryPagination } from "@/components/directory-pagination";
import { MutationForm } from "@/components/mutation-form";
import { RoleAssignmentForm } from "@/components/role-assignment-form";
import { PageHeader, StatusBadge } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import type { CursorPage, Membership, PlatformUser } from "@/lib/api/types";
import { hasPermission, permissionLabels } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDateTime } from "@/lib/format";

export const metadata: Metadata = { title: "Roles & permissions" };

const permissionGroups = [
  { label: "Platform operations", keys: ["platform.dashboard.read", "platform.providers.read", "platform.jobs.manage"] as const },
  { label: "Platform schools", keys: ["platform.schools.read", "platform.schools.manage"] as const },
  { label: "Platform users", keys: ["platform.users.read", "platform.users.manage", "platform.roles.assign"] as const },
  { label: "Platform audit", keys: ["platform.audit.read", "platform.audit.export"] as const },
  { label: "School profile & people", keys: ["school.profile.read", "school.profile.manage", "school.memberships.read", "school.memberships.manage", "school.roles.assign", "school.permissions.read"] as const },
  { label: "School audit", keys: ["school.audit.read", "school.audit.export"] as const },
  { label: "Academics & students", keys: ["school.academics.read", "school.academics.manage", "school.students.read", "school.students.manage", "school.imports.manage"] as const },
  { label: "Billing & payments", keys: ["school.fee_schedules.read", "school.fee_schedules.manage", "school.invoices.read", "school.invoices.manage", "school.invoices.issue", "school.payments.read", "school.payments.manage", "school.settlements.read"] as const },
  { label: "Communications & reporting", keys: ["school.messaging.read", "school.messaging.manage", "school.reporting.read"] as const },
] as const;

const emptyPage = <T,>(): CursorPage<T> => ({ items: [], nextCursor: null, hasMore: false });

export default async function AccessPage({
  searchParams,
}: {
  searchParams: Promise<{
    q?: string;
    user_cursor?: string;
    membership_cursor?: string;
    assignment_cursor?: string;
  }>;
}) {
  const viewer = await requirePermission("platform.users.read");
  const {
    q = "",
    user_cursor: userCursor,
    membership_cursor: membershipCursor,
    assignment_cursor: assignmentCursor,
  } = await searchParams;
  const api = await getAdminApi();
  const canAssign = hasPermission(viewer.permissions, "platform.roles.assign");
  const [roles, memberships, users, assignments] = await Promise.all([
    api.listRoles(),
    q.trim()
      ? api.listMemberships({ q, cursor: membershipCursor, pageSize: 25 })
      : Promise.resolve(emptyPage<Membership>()),
    q.trim()
      ? api.listUsers({ q, cursor: userCursor, pageSize: 25 })
      : Promise.resolve(emptyPage<PlatformUser>()),
    api.listRoleAssignments({ cursor: assignmentCursor, pageSize: 25 }),
  ]);
  const userById = new Map(users.items.map((user) => [user.id, user]));
  const schoolById = new Map(memberships.items.map((membership) => [membership.schoolId, membership.scopeLabel]));

  return (
    <>
      <PageHeader
        eyebrow="Access policy"
        title="Roles & permissions"
        description="System role definitions are read-only. Assignments and revocations are persisted by Django with reason capture and audit evidence."
      />
      <section className="roleSummaryGrid">
        {roles.map((role, index) => (
          <article className="roleSummary" key={role.id}>
            <span className="roleNumber">{String(index + 1).padStart(2, "0")}</span>
            <ShieldCheck size={19} />
            <h2>{role.name}</h2>
            <p>{role.description}</p>
            <div><strong>{role.permissions.length}</strong><span>permissions</span><strong>{role.scope}</strong><span>scope</span></div>
          </article>
        ))}
      </section>

      <section className="paperPanel permissionPanel">
        <div className="panelHeading">
          <div><p className="eyebrow">Policy matrix</p><h2>Permission coverage</h2></div>
          <p className="panelNote">System role definitions cannot be edited in this application.</p>
        </div>
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable role permission matrix">
          <table className="permissionTable">
            <thead><tr><th>Capability</th>{roles.map((role) => <th key={role.id}>{role.name}<small>{role.isSystem ? "System role" : "Managed role"}</small></th>)}</tr></thead>
            <tbody>
              {permissionGroups.flatMap((group) => [
                <tr className="permissionGroup" key={`${group.label}-group`}><th colSpan={roles.length + 1}>{group.label}</th></tr>,
                ...group.keys.map((permission) => (
                  <tr key={permission}>
                    <td><strong>{permissionLabels[permission]}</strong><small>{permission}</small></td>
                    {roles.map((role) => (
                      <td key={role.id}>
                        {role.permissions.includes(permission)
                          ? <span className="allowedMark" title="Allowed"><Check size={15} /></span>
                          : <span className="deniedMark" title="Not allowed"><Minus size={15} /></span>}
                      </td>
                    ))}
                  </tr>
                )),
              ])}
            </tbody>
          </table>
        </div>
      </section>

      <section className="assignmentSection">
        {canAssign ? (
          <div>
            <form className="paperPanel filterBar accessSearch">
              <label className="searchField">
                <Search size={16} />
                <span className="srOnly">Find a user or school scope</span>
                <input name="q" defaultValue={q} placeholder="Search a user name, email or school" required />
              </label>
              <button className="secondaryButton">Find assignment target</button>
            </form>
            {q.trim() ? (
              <>
                <RoleAssignmentForm memberships={memberships.items} roles={roles} users={users.items} />
                {(memberships.hasMore || users.hasMore) && (
                  <p className="formMessage formMessageError" role="status">
                    Refine the search before assigning if the intended identity or scope is not shown.
                  </p>
                )}
                <DirectoryPagination
                  nextCursor={users.nextCursor}
                  hasMore={users.hasMore}
                  parameters={{ q, membership_cursor: membershipCursor, assignment_cursor: assignmentCursor }}
                  cursorParameter="user_cursor"
                  label="Matching users"
                />
                <DirectoryPagination
                  nextCursor={memberships.nextCursor}
                  hasMore={memberships.hasMore}
                  parameters={{ q, user_cursor: userCursor, assignment_cursor: assignmentCursor }}
                  cursorParameter="membership_cursor"
                  label="Matching memberships"
                />
              </>
            ) : (
              <div className="paperPanel readOnlyNotice">
                <Search size={22} />
                <div><p className="eyebrow">Server-side lookup</p><h2>Search before assigning</h2><p>No capped client-side user list is loaded. Search for the exact identity or school scope first.</p></div>
              </div>
            )}
          </div>
        ) : (
          <div className="paperPanel readOnlyNotice">
            <ShieldCheck size={22} />
            <div><p className="eyebrow">Read-only policy view</p><h2>Assignment controls are hidden</h2><p>Your current role can inspect access policy, but cannot grant or revoke roles.</p></div>
          </div>
        )}
        <aside className="assignmentGuide">
          <p className="eyebrow">Before assigning</p>
          <h2>Keep the scope as small as the work.</h2>
          <ol>
            <li><span>01</span><p><strong>Confirm the request</strong>Match the role to an approved operating responsibility.</p></li>
            <li><span>02</span><p><strong>Check the scope</strong>Prefer school scope where platform-wide access is unnecessary.</p></li>
            <li><span>03</span><p><strong>Leave a reason</strong>Use a ticket, review or incident reference that auditors can follow.</p></li>
          </ol>
        </aside>
      </section>

      <section className="paperPanel detailSection">
        <div className="panelHeading">
          <div><p className="eyebrow">Active access register</p><h2>Role assignments</h2></div>
          <span className="countStamp">{assignments.items.length}{assignments.hasMore ? "+" : ""}</span>
        </div>
        <div className="compactList">
          {assignments.items.map((assignment) => {
            const role = roles.find((candidate) => candidate.code === assignment.roleCode);
            const user = userById.get(assignment.userId);
            return (
              <article className="compactRow compactRowWrap" key={assignment.id}>
                <span className="avatar avatarLight"><ShieldCheck size={15} /></span>
                <span>
                  <strong>{user?.name ?? assignment.userId}</strong>
                  <small>{role?.name ?? assignment.roleCode} · {assignment.schoolId ? schoolById.get(assignment.schoolId) ?? `School ${assignment.schoolId}` : "Platform scope"} · assigned {formatDateTime(assignment.createdAt)}</small>
                </span>
                <StatusBadge value="active" />
                <Link className="textLink" href={`/users/${assignment.userId}`}>User record</Link>
                {canAssign && (
                  <details className="inlineAction dangerCard">
                    <summary>Revoke</summary>
                    <MutationForm action={revokeRoleAssignmentAction} submitLabel="Revoke role">
                      <input type="hidden" name="assignmentId" value={assignment.id} />
                      <input type="hidden" name="userId" value={assignment.userId} />
                      <label className="fieldLabel">Reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                      <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this revocation.</label>
                    </MutationForm>
                  </details>
                )}
              </article>
            );
          })}
          {assignments.items.length === 0 && <p className="noResults">No active role assignments were returned.</p>}
        </div>
        <DirectoryPagination
          nextCursor={assignments.nextCursor}
          hasMore={assignments.hasMore}
          parameters={{ q, user_cursor: userCursor, membership_cursor: membershipCursor }}
          cursorParameter="assignment_cursor"
          label="Role assignments"
        />
      </section>
    </>
  );
}
