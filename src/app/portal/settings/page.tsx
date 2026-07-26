import type { ReactNode } from "react";

import {
  assignSchoolRoleAction,
  changeMembershipStatusAction,
  createInvitationAction,
  resendInvitationAction,
  revokeInvitationAction,
  revokeSchoolRoleAction,
  updateSchoolProfileAction,
} from "./actions";

import { MutationSubmitButton } from "@/app/portal/_components/MutationSubmitButton";
import {
  EmptyState,
  PageNotice,
  PaginationLinks,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import type {
  Membership,
  Role,
  RoleAssignment,
} from "@/generated/django";
import { hasPortalPermission } from "@/lib/portal-permissions";
import {
  firstSearchValue,
  mutationIdForPage,
  portalReturnTo,
  type PageSearchParams,
} from "@/lib/search-params";
import {
  emptyCursorCollection,
  getSchoolAdminMemberships,
  getSchoolAuditEvents,
  getSchoolInvitations,
  getSchoolPermissions,
  getSchoolProfile,
  getSchoolRoleAssignments,
  getSchoolRoles,
} from "@/lib/server/school-admin";
import {
  requirePortalContext,
  type PortalContext,
} from "@/lib/server/portal-context";

type ResolvedSearchParams = Record<
  string,
  string | string[] | undefined
>;
type SettingsSection =
  | "profile"
  | "invitations"
  | "memberships"
  | "roles"
  | "audit";

function dateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("en-NG", {
        dateStyle: "medium",
        timeStyle: "short",
      });
}

function localUtcInput(value: string | undefined): string {
  return value?.match(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/)?.[0] ?? "";
}

function hiddenMutationFields({
  mutationId,
  returnTo,
}: {
  mutationId: string;
  returnTo: string;
}) {
  return (
    <>
      <input type="hidden" name="mutation_id" value={mutationId} />
      <input type="hidden" name="return_to" value={returnTo} />
    </>
  );
}

function SettingsNavigation({
  active,
  sections,
}: {
  active: SettingsSection;
  sections: Array<{ key: SettingsSection; label: string }>;
}) {
  return (
    <section className={styles.domainPanel}>
      <div className={styles.domainPanelHeader}>
        <div>
          <h2>School administration</h2>
          <p>
            Every view and mutation is scoped to the active school and
            re-authorized by Django.
          </p>
        </div>
        <nav
          aria-label="School settings sections"
          className={styles.domainInlineActions}
        >
          {sections.map((section) => (
            <a
              aria-current={active === section.key ? "page" : undefined}
              className={
                active === section.key
                  ? styles.domainButton
                  : styles.domainButtonSecondary
              }
              href={`/portal/settings?section=${section.key}`}
              key={section.key}
            >
              {section.label}
            </a>
          ))}
        </nav>
      </div>
    </section>
  );
}

async function ProfileSection({
  canManage,
  mutationId,
  returnTo,
}: {
  canManage: boolean;
  mutationId: string;
  returnTo: string;
}) {
  const school = await getSchoolProfile();
  return (
    <>
      <div className={styles.domainGrid}>
        <div className={styles.domainMetric}>
          <span>School status</span>
          <strong>{school.status}</strong>
          <small>Lifecycle state is managed through audited platform controls.</small>
        </div>
        <div className={styles.domainMetric}>
          <span>Plan</span>
          <strong>{school.plan_code || "—"}</strong>
          <small>Read-only for school staff.</small>
        </div>
        <div className={styles.domainMetric}>
          <span>Settlement readiness</span>
          <strong>{school.settlement_readiness}</strong>
          <small>
            {school.payment_account_ready
              ? "Payment account is ready."
              : "Provider qualification is not yet complete."}
          </small>
        </div>
        <div className={styles.domainMetric}>
          <span>Last updated</span>
          <strong>{new Date(school.updated_at).toLocaleDateString("en-NG")}</strong>
          <small>{dateTime(school.updated_at)}</small>
        </div>
      </div>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>School profile</h2>
            <p>
              Legal and contact information used across school documents and
              staff workflows.
            </p>
          </div>
          <StatusPill status={school.status} />
        </div>
        {canManage ? (
          <form action={updateSchoolProfileAction} className={styles.domainForm}>
            {hiddenMutationFields({ mutationId, returnTo })}
            <label>
              Display name
              <input
                defaultValue={school.name}
                maxLength={200}
                name="name"
                required
              />
            </label>
            <label>
              Portal slug
              <input
                defaultValue={school.slug}
                maxLength={120}
                name="slug"
                pattern="[a-z0-9]+(?:-[a-z0-9]+)*"
                required
              />
            </label>
            <label>
              Legal name
              <input
                defaultValue={school.legal_name}
                maxLength={255}
                name="legal_name"
              />
            </label>
            <label>
              Registration number
              <input
                defaultValue={school.registration_number}
                maxLength={100}
                name="registration_number"
              />
            </label>
            <label>
              Contact email
              <input
                defaultValue={school.contact_email}
                maxLength={320}
                name="contact_email"
                type="email"
              />
            </label>
            <label>
              Contact phone
              <input
                defaultValue={school.contact_phone}
                maxLength={32}
                name="contact_phone"
                type="tel"
              />
            </label>
            <label>
              City
              <input
                defaultValue={school.city}
                maxLength={120}
                name="city"
              />
            </label>
            <label>
              State
              <input
                defaultValue={school.state}
                maxLength={120}
                name="state"
              />
            </label>
            <label>
              Country code
              <input
                defaultValue={school.country_code}
                maxLength={2}
                minLength={2}
                name="country_code"
                pattern="[A-Za-z]{2}"
                required
              />
            </label>
            <label>
              IANA timezone
              <input
                defaultValue={school.timezone}
                maxLength={64}
                name="timezone"
                required
              />
            </label>
            <label className={styles.domainFormWide}>
              Address
              <textarea
                defaultValue={school.address}
                maxLength={5_000}
                name="address"
              />
            </label>
            <div className={styles.domainFormActions}>
              <MutationSubmitButton
                className={styles.domainButton}
                label="Save school profile"
                pendingLabel="Saving profile…"
              />
            </div>
          </form>
        ) : (
          <dl className={styles.domainDetails}>
            <div>
              <dt>Name</dt>
              <dd>{school.name}</dd>
            </div>
            <div>
              <dt>Legal name</dt>
              <dd>{school.legal_name || "Not recorded"}</dd>
            </div>
            <div>
              <dt>Registration</dt>
              <dd>{school.registration_number || "Not recorded"}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{school.contact_email || "Not recorded"}</dd>
            </div>
            <div>
              <dt>Phone</dt>
              <dd>{school.contact_phone || "Not recorded"}</dd>
            </div>
            <div>
              <dt>Timezone</dt>
              <dd>{school.timezone}</dd>
            </div>
          </dl>
        )}
      </section>
    </>
  );
}

async function InvitationsSection({
  canManage,
  canReadPermissions,
  context,
  cursor,
  mutationId,
  returnTo,
}: {
  canManage: boolean;
  canReadPermissions: boolean;
  context: PortalContext;
  cursor?: string;
  mutationId: string;
  returnTo: string;
}) {
  const [invitations, rolePage] = await Promise.all([
    getSchoolInvitations(cursor),
    canManage && canReadPermissions
      ? getSchoolRoles()
      : Promise.resolve(emptyCursorCollection<Role>()),
  ]);
  const canManageProtectedRoles = hasPortalPermission(
    context,
    "platform.roles.assign",
  );
  const invitationRoles = rolePage.items.filter(
    (role) =>
      role.scope === "school" &&
      (role.code !== "school_owner" || canManageProtectedRoles),
  );

  return (
    <>
      {canManage ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div>
              <h2>Invite a school member</h2>
              <p>
                Django reserves the selected role and sends the invitation
                through the configured delivery workflow.
              </p>
            </div>
          </div>
          {invitationRoles.length > 0 ? (
            <form action={createInvitationAction} className={styles.domainForm}>
              {hiddenMutationFields({ mutationId, returnTo })}
              <label>
                Full name
                <input maxLength={200} name="full_name" required />
              </label>
              <label>
                Email
                <input maxLength={320} name="email" required type="email" />
              </label>
              <label>
                Initial role
                <select name="role_code" required>
                  {invitationRoles.map((role) => (
                    <option key={role.id} value={role.code}>
                      {role.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className={styles.domainFormActions}>
                <MutationSubmitButton
                  className={styles.domainButton}
                  label="Create invitation"
                  pendingLabel="Creating invitation…"
                />
              </div>
            </form>
          ) : (
            <EmptyState title="Role catalog unavailable">
              Your role can manage memberships but cannot read an assignable
              school role catalog. No invitation is created without a
              Django-authorized role.
            </EmptyState>
          )}
        </section>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Invitations</h2>
            <p>
              Pending, accepted, revoked, and expired invitations for this
              school.
            </p>
          </div>
        </div>
        {invitations.items.length === 0 ? (
          <EmptyState title="No invitations">
            No invitation records are available on this page.
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead>
                <tr>
                  <th>Recipient</th>
                  <th>Role</th>
                  <th>Created</th>
                  <th>Expires</th>
                  <th>Status</th>
                  <th>Lifecycle</th>
                </tr>
              </thead>
              <tbody>
                {invitations.items.map((invitation) => (
                  <tr key={invitation.id}>
                    <td>
                      <strong>{invitation.full_name}</strong>
                      <br />
                      {invitation.email}
                    </td>
                    <td>{invitation.requested_role_code.replaceAll("_", " ")}</td>
                    <td>{dateTime(invitation.created_at)}</td>
                    <td>{dateTime(invitation.expires_at)}</td>
                    <td>
                      <StatusPill status={invitation.status} />
                      {invitation.resend_count > 0 ? (
                        <small>
                          <br />
                          {invitation.resend_count} resend request(s)
                        </small>
                      ) : null}
                    </td>
                    <td>
                      {canManage && invitation.status === "pending" ? (
                        <div className={styles.domainInlineActions}>
                          <details>
                            <summary>Resend</summary>
                            <form
                              action={resendInvitationAction}
                              className={styles.domainForm}
                            >
                              {hiddenMutationFields({ mutationId, returnTo })}
                              <input
                                name="invitation_id"
                                type="hidden"
                                value={invitation.id}
                              />
                              <label className={styles.domainFormWide}>
                                Reason
                                <textarea
                                  maxLength={1_000}
                                  minLength={5}
                                  name="reason"
                                  required
                                />
                              </label>
                              <div className={styles.domainFormActions}>
                                <MutationSubmitButton
                                  className={styles.domainButtonSecondary}
                                  label="Request resend"
                                  pendingLabel="Requesting resend…"
                                />
                              </div>
                            </form>
                          </details>
                          <details>
                            <summary>Revoke</summary>
                            <form
                              action={revokeInvitationAction}
                              className={styles.domainForm}
                            >
                              {hiddenMutationFields({ mutationId, returnTo })}
                              <input
                                name="invitation_id"
                                type="hidden"
                                value={invitation.id}
                              />
                              <label className={styles.domainFormWide}>
                                Reason
                                <textarea
                                  maxLength={1_000}
                                  minLength={5}
                                  name="reason"
                                  required
                                />
                              </label>
                              <label className={styles.domainFormWide}>
                                Type REVOKE to confirm
                                <input
                                  autoComplete="off"
                                  name="confirmation"
                                  pattern="REVOKE"
                                  required
                                />
                              </label>
                              <div className={styles.domainFormActions}>
                                <MutationSubmitButton
                                  className={styles.domainDangerButton}
                                  label="Revoke invitation"
                                  pendingLabel="Revoking invitation…"
                                />
                              </div>
                            </form>
                          </details>
                        </div>
                      ) : (
                        "No action available"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/settings"
          cursorParam="invitation_cursor"
          hasMore={invitations.has_more}
          nextCursor={invitations.next_cursor}
          query={{ section: "invitations" }}
        />
      </section>
    </>
  );
}

function nextMembershipStatuses(status: Membership["status"]): string[] {
  switch (status) {
    case "active":
      return ["suspended", "revoked"];
    case "suspended":
      return ["active", "revoked"];
    case "invited":
      return ["active", "revoked"];
    case "revoked":
      return ["active"];
    default:
      return ["active", "suspended", "revoked"];
  }
}

async function MembershipsSection({
  canManage,
  cursor,
  mutationId,
  params,
  query,
  returnTo,
  status,
}: {
  canManage: boolean;
  cursor?: string;
  mutationId: string;
  params: ResolvedSearchParams;
  query?: string;
  returnTo: string;
  status?: string;
}) {
  const memberships = await getSchoolAdminMemberships({
    cursor,
    query,
    status,
  });
  return (
    <section className={styles.domainPanel}>
      <div className={styles.domainPanelHeader}>
        <div>
          <h2>School memberships</h2>
          <p>
            Status changes take effect on the member&apos;s next authorized
            request.
          </p>
        </div>
      </div>
      <form className={styles.domainFilter} method="get">
        <input name="section" type="hidden" value="memberships" />
        <label>
          Search
          <input
            defaultValue={query}
            maxLength={200}
            name="member_q"
            placeholder="Name, email, or title"
          />
        </label>
        <label>
          Status
          <select defaultValue={status ?? ""} name="member_status">
            <option value="">All statuses</option>
            <option value="invited">Invited</option>
            <option value="active">Active</option>
            <option value="suspended">Suspended</option>
            <option value="revoked">Revoked</option>
          </select>
        </label>
        <button className={styles.domainButtonSecondary} type="submit">
          Apply filters
        </button>
      </form>
      {memberships.items.length === 0 ? (
        <EmptyState title="No memberships found">
          Change the filters or create an invitation from the invitations
          section.
        </EmptyState>
      ) : (
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Member</th>
                <th>School title</th>
                <th>Joined</th>
                <th>Status</th>
                <th>Lifecycle</th>
              </tr>
            </thead>
            <tbody>
              {memberships.items.map((membership) => (
                <tr key={membership.id}>
                  <td>
                    <strong>{membership.user.full_name}</strong>
                    <br />
                    {membership.user.email}
                  </td>
                  <td>{membership.title || "Not set"}</td>
                  <td>{dateTime(membership.created_at)}</td>
                  <td>
                    <StatusPill status={membership.status ?? "invited"} />
                    {membership.status_reason ? (
                      <small>
                        <br />
                        {membership.status_reason}
                      </small>
                    ) : null}
                  </td>
                  <td>
                    {canManage ? (
                      <details>
                        <summary>Change status</summary>
                        <form
                          action={changeMembershipStatusAction}
                          className={styles.domainForm}
                        >
                          {hiddenMutationFields({ mutationId, returnTo })}
                          <input
                            name="membership_id"
                            type="hidden"
                            value={membership.id}
                          />
                          <label>
                            New status
                            <select name="status" required>
                              {nextMembershipStatuses(membership.status).map(
                                (nextStatus) => (
                                  <option key={nextStatus} value={nextStatus}>
                                    {nextStatus}
                                  </option>
                                ),
                              )}
                            </select>
                          </label>
                          <label>
                            Type CHANGE to confirm
                            <input
                              autoComplete="off"
                              name="confirmation"
                              pattern="CHANGE"
                              required
                            />
                          </label>
                          <label className={styles.domainFormWide}>
                            Reason
                            <textarea
                              maxLength={1_000}
                              minLength={5}
                              name="reason"
                              required
                            />
                          </label>
                          <div className={styles.domainFormActions}>
                            <MutationSubmitButton
                              className={styles.domainDangerButton}
                              label="Change membership status"
                              pendingLabel="Changing status…"
                            />
                          </div>
                        </form>
                      </details>
                    ) : (
                      "Read-only"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <PaginationLinks
        basePath="/portal/settings"
        cursorParam="membership_cursor"
        hasMore={memberships.has_more}
        nextCursor={memberships.next_cursor}
        query={{
          member_q: firstSearchValue(params, "member_q"),
          member_status: firstSearchValue(params, "member_status"),
          section: "memberships",
        }}
      />
    </section>
  );
}

function roleName(
  roles: readonly Role[],
  assignment: RoleAssignment,
): string {
  return (
    roles.find((role) => role.code === assignment.role_code)?.name ??
    assignment.role_code.replaceAll("_", " ")
  );
}

async function RolesSection({
  canAssign,
  context,
  mutationId,
  params,
  returnTo,
}: {
  canAssign: boolean;
  context: PortalContext;
  mutationId: string;
  params: ResolvedSearchParams;
  returnTo: string;
}) {
  const memberQuery = firstSearchValue(params, "role_member_q");
  const [roles, permissions, assignments, members] = await Promise.all([
    getSchoolRoles(firstSearchValue(params, "role_cursor")),
    getSchoolPermissions(firstSearchValue(params, "permission_cursor")),
    getSchoolRoleAssignments({
      cursor: firstSearchValue(params, "assignment_cursor"),
    }),
    getSchoolAdminMemberships({
      cursor: firstSearchValue(params, "role_member_cursor"),
      query: memberQuery,
      status: "active",
    }),
  ]);
  const canManageProtectedRoles = hasPortalPermission(
    context,
    "platform.roles.assign",
  );
  const assignableRoles = roles.items.filter(
    (role) =>
      role.scope === "school" &&
      (role.code !== "school_owner" || canManageProtectedRoles),
  );
  const memberNames = new Map(
    members.items.map((membership) => [
      membership.user.id,
      membership.user.full_name,
    ]),
  );

  return (
    <>
      {canAssign ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div>
              <h2>Assign a school role</h2>
              <p>
                Target users must have an active membership. Protected-role
                safeguards are evaluated transactionally by Django.
              </p>
            </div>
          </div>
          <form className={styles.domainFilter} method="get">
            <input name="section" type="hidden" value="roles" />
            <label>
              Find member
              <input
                defaultValue={memberQuery}
                maxLength={200}
                name="role_member_q"
                placeholder="Name or email"
              />
            </label>
            <button className={styles.domainButtonSecondary} type="submit">
              Search members
            </button>
          </form>
          {members.items.length > 0 && assignableRoles.length > 0 ? (
            <form action={assignSchoolRoleAction} className={styles.domainForm}>
              {hiddenMutationFields({ mutationId, returnTo })}
              <label>
                Member
                <select name="user_id" required>
                  {members.items.map((membership) => (
                    <option
                      key={membership.id}
                      value={membership.user.id}
                    >
                      {membership.user.full_name} ({membership.user.email})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Role
                <select name="role_code" required>
                  {assignableRoles.map((role) => (
                    <option key={role.id} value={role.code}>
                      {role.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className={styles.domainFormWide}>
                Assignment reason
                <textarea
                  maxLength={1_000}
                  minLength={5}
                  name="reason"
                  required
                />
              </label>
              <div className={styles.domainFormActions}>
                <MutationSubmitButton
                  className={styles.domainButton}
                  label="Assign school role"
                  pendingLabel="Assigning role…"
                />
              </div>
            </form>
          ) : (
            <EmptyState title="No assignable member or role">
              Search for an active member or review the school role catalog.
            </EmptyState>
          )}
          <PaginationLinks
            basePath="/portal/settings"
            cursorParam="role_member_cursor"
            hasMore={members.has_more}
            nextCursor={members.next_cursor}
            query={{ role_member_q: memberQuery, section: "roles" }}
          />
        </section>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Active role assignments</h2>
            <p>
              Revocation preserves immutable assignment and audit history.
            </p>
          </div>
        </div>
        {assignments.items.length === 0 ? (
          <EmptyState title="No active role assignments">
            There are no effective role assignments on this page.
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead>
                <tr>
                  <th>User</th>
                  <th>Role</th>
                  <th>Assigned</th>
                  <th>Reason</th>
                  <th>Lifecycle</th>
                </tr>
              </thead>
              <tbody>
                {assignments.items.map((assignment) => {
                  const protectedRole =
                    assignment.role_code === "school_owner" &&
                    !canManageProtectedRoles;
                  return (
                    <tr key={assignment.id}>
                      <td>
                        {memberNames.get(assignment.user_id) ?? "School member"}
                        <br />
                        <code>{assignment.user_id}</code>
                      </td>
                      <td>{roleName(roles.items, assignment)}</td>
                      <td>{dateTime(assignment.created_at)}</td>
                      <td>{assignment.assignment_reason}</td>
                      <td>
                        {canAssign && !protectedRole ? (
                          <details>
                            <summary>Revoke role</summary>
                            <form
                              action={revokeSchoolRoleAction}
                              className={styles.domainForm}
                            >
                              {hiddenMutationFields({ mutationId, returnTo })}
                              <input
                                name="assignment_id"
                                type="hidden"
                                value={assignment.id}
                              />
                              <label className={styles.domainFormWide}>
                                Revocation reason
                                <textarea
                                  maxLength={1_000}
                                  minLength={5}
                                  name="reason"
                                  required
                                />
                              </label>
                              <label className={styles.domainFormWide}>
                                Type REVOKE to confirm
                                <input
                                  autoComplete="off"
                                  name="confirmation"
                                  pattern="REVOKE"
                                  required
                                />
                              </label>
                              <div className={styles.domainFormActions}>
                                <MutationSubmitButton
                                  className={styles.domainDangerButton}
                                  label="Revoke school role"
                                  pendingLabel="Revoking role…"
                                />
                              </div>
                            </form>
                          </details>
                        ) : protectedRole ? (
                          "Protected platform action"
                        ) : (
                          "Read-only"
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/settings"
          cursorParam="assignment_cursor"
          hasMore={assignments.has_more}
          nextCursor={assignments.next_cursor}
          query={{ section: "roles" }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>School role catalog</h2>
            <p>System role definitions are read-only.</p>
          </div>
        </div>
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Role</th>
                <th>Description</th>
                <th>Permissions</th>
              </tr>
            </thead>
            <tbody>
              {roles.items.map((role) => (
                <tr key={role.id}>
                  <td>
                    <strong>{role.name}</strong>
                    <br />
                    <code>{role.code}</code>
                  </td>
                  <td>{role.description}</td>
                  <td>
                    <details>
                      <summary>
                        {role.permission_codes.length} permission(s)
                      </summary>
                      <ul>
                        {role.permission_codes.map((permission) => (
                          <li key={permission}>
                            <code>{permission}</code>
                          </li>
                        ))}
                      </ul>
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <PaginationLinks
          basePath="/portal/settings"
          cursorParam="role_cursor"
          hasMore={roles.has_more}
          nextCursor={roles.next_cursor}
          query={{ section: "roles" }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Permission catalog</h2>
            <p>Stable permission codes used by Django authorization.</p>
          </div>
        </div>
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Permission code</th>
                <th>Description</th>
              </tr>
            </thead>
            <tbody>
              {permissions.items.map((permission) => (
                <tr key={permission.id}>
                  <td>
                    <code>{permission.code}</code>
                  </td>
                  <td>{permission.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <PaginationLinks
          basePath="/portal/settings"
          cursorParam="permission_cursor"
          hasMore={permissions.has_more}
          nextCursor={permissions.next_cursor}
          query={{ section: "roles" }}
        />
      </section>
    </>
  );
}

function auditExportHref(params: ResolvedSearchParams): string {
  const query = new URLSearchParams();
  for (const key of [
    "action",
    "actor_user_id",
    "audit_q",
    "occurred_before",
    "occurred_from",
    "outcome",
  ]) {
    const value = firstSearchValue(params, key);
    if (!value) continue;
    query.set(key === "audit_q" ? "q" : key, value);
  }
  const encoded = query.toString();
  return `/portal/settings/audit-export${encoded ? `?${encoded}` : ""}`;
}

async function AuditSection({
  canExport,
  params,
}: {
  canExport: boolean;
  params: ResolvedSearchParams;
}) {
  const query = firstSearchValue(params, "audit_q");
  const action = firstSearchValue(params, "action");
  const actorUserId = firstSearchValue(params, "actor_user_id");
  const outcome = firstSearchValue(params, "outcome");
  const occurredFrom = firstSearchValue(params, "occurred_from");
  const occurredBefore = firstSearchValue(params, "occurred_before");
  const events = await getSchoolAuditEvents({
    action,
    actorUserId,
    cursor: firstSearchValue(params, "audit_cursor"),
    occurredBefore,
    occurredFrom,
    outcome,
    query,
  });

  return (
    <section className={styles.domainPanel}>
      <div className={styles.domainPanelHeader}>
        <div>
          <h2>School audit history</h2>
          <p>
            Append-only events with actor, request, target, outcome, and
            captured metadata.
          </p>
        </div>
        {canExport ? (
          <a
            className={styles.domainButtonSecondary}
            href={auditExportHref(params)}
          >
            Download audited CSV
          </a>
        ) : null}
      </div>
      <form className={styles.domainForm} method="get">
        <input name="section" type="hidden" value="audit" />
        <label>
          Search
          <input
            defaultValue={query}
            maxLength={200}
            name="audit_q"
            placeholder="Action, target, or request ID"
          />
        </label>
        <label>
          Exact action
          <input defaultValue={action} maxLength={120} name="action" />
        </label>
        <label>
          Actor user ID
          <input
            defaultValue={actorUserId}
            maxLength={36}
            name="actor_user_id"
            pattern="[0-9a-fA-F-]{36}"
          />
        </label>
        <label>
          Outcome
          <select defaultValue={outcome ?? ""} name="outcome">
            <option value="">All outcomes</option>
            <option value="success">Success</option>
            <option value="denied">Denied</option>
            <option value="failure">Failure</option>
          </select>
        </label>
        <label>
          Occurred from (UTC)
          <input
            defaultValue={localUtcInput(occurredFrom)}
            name="occurred_from"
            type="datetime-local"
          />
        </label>
        <label>
          Occurred before (UTC)
          <input
            defaultValue={localUtcInput(occurredBefore)}
            name="occurred_before"
            type="datetime-local"
          />
        </label>
        <div className={styles.domainFormActions}>
          <button className={styles.domainButtonSecondary} type="submit">
            Apply audit filters
          </button>
        </div>
      </form>
      {events.items.length === 0 ? (
        <EmptyState title="No audit events">
          No school event matches the current filters.
        </EmptyState>
      ) : (
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Occurred</th>
                <th>Action</th>
                <th>Target</th>
                <th>Actor</th>
                <th>Outcome</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {events.items.map((event) => (
                <tr key={event.id}>
                  <td>{dateTime(event.created_at)}</td>
                  <td>
                    <code>{event.action}</code>
                  </td>
                  <td>
                    {event.target_type}
                    <br />
                    <code>{event.target_id}</code>
                  </td>
                  <td>
                    <code>{event.actor_user_id ?? "system"}</code>
                  </td>
                  <td>
                    <StatusPill status={event.outcome ?? "success"} />
                  </td>
                  <td>
                    <details>
                      <summary>View details</summary>
                      <dl className={styles.domainDetails}>
                        <div>
                          <dt>Event ID</dt>
                          <dd>{event.id}</dd>
                        </div>
                        <div>
                          <dt>Request ID</dt>
                          <dd>{event.request_id || "Not recorded"}</dd>
                        </div>
                        <div>
                          <dt>Source IP</dt>
                          <dd>{event.ip_address ?? "Not recorded"}</dd>
                        </div>
                        <div>
                          <dt>Metadata</dt>
                          <dd>
                            <code>
                              {JSON.stringify(event.event_metadata ?? {})}
                            </code>
                          </dd>
                        </div>
                      </dl>
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <PaginationLinks
        basePath="/portal/settings"
        cursorParam="audit_cursor"
        hasMore={events.has_more}
        nextCursor={events.next_cursor}
        query={{
          action,
          actor_user_id: actorUserId,
          audit_q: query,
          occurred_before: occurredBefore,
          occurred_from: occurredFrom,
          outcome,
          section: "audit",
        }}
      />
    </section>
  );
}

function firstAvailableSection(
  sections: Array<{ key: SettingsSection; label: string }>,
  requested: string | undefined,
): SettingsSection {
  return (
    sections.find((section) => section.key === requested)?.key ??
    sections[0]?.key ??
    "profile"
  );
}

function ActiveSection({
  children,
}: {
  children: ReactNode;
}) {
  return <>{children}</>;
}

export default async function SettingsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const context = await requirePortalContext();
  const canReadProfile = hasPortalPermission(
    context,
    "school.profile.read",
  );
  const canManageProfile = hasPortalPermission(
    context,
    "school.profile.manage",
  );
  const canReadMembers = hasPortalPermission(
    context,
    "school.memberships.read",
  );
  const canManageMembers = hasPortalPermission(
    context,
    "school.memberships.manage",
  );
  const canReadPermissions = hasPortalPermission(
    context,
    "school.permissions.read",
  );
  const canAssignRoles = hasPortalPermission(
    context,
    "school.roles.assign",
  );
  const canReadAudit = hasPortalPermission(context, "school.audit.read");
  const canExportAudit = hasPortalPermission(
    context,
    "school.audit.export",
  );
  const sections = [
    canReadProfile ? { key: "profile" as const, label: "Profile" } : null,
    canReadMembers
      ? { key: "invitations" as const, label: "Invitations" }
      : null,
    canReadMembers
      ? { key: "memberships" as const, label: "Memberships" }
      : null,
    canReadPermissions ? { key: "roles" as const, label: "Roles" } : null,
    canReadAudit ? { key: "audit" as const, label: "Audit" } : null,
  ].filter(
    (
      section,
    ): section is { key: SettingsSection; label: string } =>
      section !== null,
  );
  const active = firstAvailableSection(
    sections,
    firstSearchValue(params, "section"),
  );
  const mutationId = mutationIdForPage(params);
  const returnTo = portalReturnTo("/portal/settings", params);

  let content: ReactNode;
  switch (active) {
    case "invitations":
      content = (
        <InvitationsSection
          canManage={canManageMembers}
          canReadPermissions={canReadPermissions}
          context={context}
          cursor={firstSearchValue(params, "invitation_cursor")}
          mutationId={mutationId}
          returnTo={returnTo}
        />
      );
      break;
    case "memberships":
      content = (
        <MembershipsSection
          canManage={canManageMembers}
          cursor={firstSearchValue(params, "membership_cursor")}
          mutationId={mutationId}
          params={params}
          query={firstSearchValue(params, "member_q")}
          returnTo={returnTo}
          status={firstSearchValue(params, "member_status")}
        />
      );
      break;
    case "roles":
      content = (
        <RolesSection
          canAssign={canAssignRoles}
          context={context}
          mutationId={mutationId}
          params={params}
          returnTo={returnTo}
        />
      );
      break;
    case "audit":
      content = <AuditSection canExport={canExportAudit} params={params} />;
      break;
    case "profile":
    default:
      content = (
        <ProfileSection
          canManage={canManageProfile}
          mutationId={mutationId}
          returnTo={returnTo}
        />
      );
      break;
  }

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />
      <SettingsNavigation active={active} sections={sections} />
      <ActiveSection>{content}</ActiveSection>
    </div>
  );
}
