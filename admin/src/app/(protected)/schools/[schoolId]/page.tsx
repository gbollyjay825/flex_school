import type { Metadata } from "next";
import Link from "next/link";
import { Building2, Mail, MapPin, ShieldCheck, UsersRound } from "lucide-react";
import { notFound } from "next/navigation";
import {
  archiveSchoolContactAction,
  changeMembershipStatusAction,
  changeSchoolStatusAction,
  createInvitationAction,
  createMembershipAction,
  createSchoolContactAction,
  linkSchoolPaymentAccountAction,
  resendInvitationAction,
  revokeInvitationAction,
  setPrimarySchoolContactAction,
  updateSchoolContactAction,
  updateSchoolAction,
  updateSchoolOnboardingAction,
} from "@/app/actions";
import { DirectoryPagination } from "@/components/directory-pagination";
import { MutationForm } from "@/components/mutation-form";
import { PageHeader, StatusBadge, TextLink } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import type { CursorPage, Membership, PlatformUser } from "@/lib/api/types";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDate, formatDateTime } from "@/lib/format";

export const metadata: Metadata = { title: "School record" };

const emptyPage = <T,>(): CursorPage<T> => ({ items: [], nextCursor: null, hasMore: false });

function auditSummary(metadata: Record<string, unknown>) {
  if (typeof metadata.reason === "string") return metadata.reason;
  const entries = Object.entries(metadata).slice(0, 3);
  return entries.length > 0
    ? entries.map(([key, value]) => `${key.replaceAll("_", " ")}: ${String(value)}`).join(" · ")
    : "No additional event metadata.";
}

export default async function SchoolDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ schoolId: string }>;
  searchParams: Promise<{
    member_cursor?: string;
    invite_cursor?: string;
    audit_cursor?: string;
    contact_cursor?: string;
    member_q?: string;
  }>;
}) {
  const viewer = await requirePermission("platform.schools.read");
  const { schoolId } = await params;
  const {
    member_cursor: memberCursor,
    invite_cursor: inviteCursor,
    audit_cursor: auditCursor,
    contact_cursor: contactCursor,
    member_q: memberQuery = "",
  } = await searchParams;
  const api = await getAdminApi();
  const school = await api.getSchool(schoolId);
  if (!school) notFound();

  const canReadUsers = hasPermission(viewer.permissions, "platform.users.read");
  const canManageSchools = hasPermission(viewer.permissions, "platform.schools.manage");
  const canManageUsers = hasPermission(viewer.permissions, "platform.users.manage");
  const canReadAudit = hasPermission(viewer.permissions, "platform.audit.read");

  const [memberships, directoryMemberships, invitations, audit, roles, candidateUsers, contacts] = await Promise.all([
    canReadUsers
      ? api.listSchoolMemberships(schoolId, { cursor: memberCursor, pageSize: 20 })
      : Promise.resolve(emptyPage<Membership>()),
    canReadUsers
      ? api.listMemberships({ schoolId, cursor: memberCursor, pageSize: 20 })
      : Promise.resolve(emptyPage<Membership>()),
    canReadUsers
      ? api.listInvitations(schoolId, { cursor: inviteCursor, pageSize: 20 })
      : Promise.resolve(emptyPage<Awaited<ReturnType<typeof api.listInvitations>>["items"][number]>()),
    canReadAudit
      ? api.listAuditEvents({ schoolId, cursor: auditCursor, pageSize: 8 })
      : Promise.resolve(emptyPage<Awaited<ReturnType<typeof api.listAuditEvents>>["items"][number]>()),
    canReadUsers ? api.listRoles() : Promise.resolve([]),
    canManageUsers && memberQuery.trim()
      ? api.listUsers({ q: memberQuery, pageSize: 20 })
      : Promise.resolve(emptyPage<PlatformUser>()),
    api.listSchoolContacts(schoolId, {
      cursor: contactCursor,
      includeArchived: true,
      pageSize: 20,
    }),
  ]);

  const directoryById = new Map(directoryMemberships.items.map((membership) => [membership.id, membership]));
  const enrichedMemberships = memberships.items.map((membership) => ({
    ...membership,
    roleCodes: directoryById.get(membership.id)?.roleCodes ?? [],
  }));
  const location = [school.address, school.city, school.state, school.countryCode].filter(Boolean).join(", ");
  const lifecycleOperation = school.status === "active"
    ? "suspend"
    : school.status === "suspended"
      ? "reactivate"
      : "activate";
  const lifecycleNeedsPaymentReadiness =
    lifecycleOperation === "activate" || lifecycleOperation === "reactivate";
  const lifecycleAvailable =
    !lifecycleNeedsPaymentReadiness || school.paymentAccountReady === true;

  return (
    <>
      <PageHeader
        backHref="/schools"
        eyebrow={`${school.code} · ${school.planCode || "Plan not set"}`}
        title={school.name}
        description={`${[school.city, school.state].filter(Boolean).join(", ") || "Location not set"} · Joined ${formatDate(school.createdAt)}`}
        actions={<StatusBadge value={school.status} />}
      />

      <section className="recordHero">
        <div className="recordIdentity">
          <span className="recordMonogram">{school.name.split(" ").map((word) => word[0]).join("").slice(0, 2)}</span>
          <div>
            <p>School contact</p>
            <strong>{school.legalName || school.name}</strong>
            {school.contactEmail
              ? <a href={`mailto:${school.contactEmail}`}><Mail size={14} />{school.contactEmail}</a>
              : <span className="mutedText">Email not set</span>}
          </div>
        </div>
        <div className="recordFact"><UsersRound size={18} /><span><strong>{memberships.items.length}{memberships.hasMore ? "+" : ""}</strong><small>Memberships shown</small></span></div>
        <div className="recordFact"><ShieldCheck size={18} /><span><strong>{school.settlementReadiness.replaceAll("_", " ")}</strong><small>Settlement readiness</small></span></div>
        <div className="recordFact"><MapPin size={18} /><span><strong>{school.city || "Not set"}</strong><small>Location</small></span></div>
      </section>

      <section className="paperPanel detailSection" aria-labelledby="school-contacts-heading">
        <div className="panelHeading">
          <div>
            <p className="eyebrow">Contact register</p>
            <h2 id="school-contacts-heading">School contacts</h2>
          </div>
          <span className="countStamp">{contacts.items.length}{contacts.hasMore ? "+" : ""}</span>
        </div>
        {canManageSchools && (
          <details className="inlineCreate">
            <summary>Create contact</summary>
            <MutationForm action={createSchoolContactAction} submitLabel="Create contact">
              <input type="hidden" name="schoolId" value={school.id} />
              <div className="formGrid">
                <label className="fieldLabel">Full name<input name="name" required minLength={2} maxLength={200} /></label>
                <label className="fieldLabel">Job title<input name="jobTitle" maxLength={120} /></label>
                <label className="fieldLabel">Email<input name="email" type="email" maxLength={320} /></label>
                <label className="fieldLabel">Phone<input name="phone" type="tel" maxLength={32} placeholder="+234…" /></label>
                <label className="fieldLabel fieldSpan">Audit reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
              </div>
              <label className="confirmField"><input type="checkbox" name="isPrimary" /> Make this the primary contact. Any current primary will be replaced.</label>
              <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this contact is authorized for the school.</label>
            </MutationForm>
          </details>
        )}
        <div className="compactList">
          {contacts.items.map((contact) => (
            <article className="compactRow compactRowWrap" key={contact.id}>
              <span className="avatar avatarLight"><Mail size={15} /></span>
              <span>
                <strong>{contact.name}</strong>
                <small>
                  {[contact.jobTitle, contact.email, contact.phone].filter(Boolean).join(" · ")}
                  {contact.isArchived && contact.archivedAt
                    ? ` · archived ${formatDate(contact.archivedAt)}`
                    : ""}
                </small>
              </span>
              <span className="roleChip">{contact.isPrimary ? "Primary contact" : "Contact"}</span>
              <StatusBadge value={contact.isArchived ? "archived" : "active"} />
              {canManageSchools && !contact.isArchived && (
                <details className="inlineAction">
                  <summary>Manage</summary>
                  <div className="splitActions">
                    <MutationForm action={updateSchoolContactAction} submitLabel="Save contact">
                      <input type="hidden" name="schoolId" value={school.id} />
                      <input type="hidden" name="contactId" value={contact.id} />
                      <label className="fieldLabel">Full name<input name="name" required minLength={2} maxLength={200} defaultValue={contact.name} /></label>
                      <label className="fieldLabel">Job title<input name="jobTitle" maxLength={120} defaultValue={contact.jobTitle} /></label>
                      <label className="fieldLabel">Email<input name="email" type="email" maxLength={320} defaultValue={contact.email} /></label>
                      <label className="fieldLabel">Phone<input name="phone" type="tel" maxLength={32} defaultValue={contact.phone} /></label>
                      <label className="fieldLabel">Audit reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                    </MutationForm>
                    {!contact.isPrimary && (
                      <MutationForm action={setPrimarySchoolContactAction} submitLabel="Set as primary">
                        <input type="hidden" name="schoolId" value={school.id} />
                        <input type="hidden" name="contactId" value={contact.id} />
                        <label className="fieldLabel">Audit reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                        <label className="confirmField"><input type="checkbox" name="confirmed" required /> Replace the current primary contact.</label>
                      </MutationForm>
                    )}
                    <MutationForm action={archiveSchoolContactAction} submitLabel="Archive contact">
                      <input type="hidden" name="schoolId" value={school.id} />
                      <input type="hidden" name="contactId" value={contact.id} />
                      <label className="fieldLabel">Archive reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                      <label className="confirmField"><input type="checkbox" name="confirmed" required /> Archive this contact without deleting its history.</label>
                    </MutationForm>
                  </div>
                </details>
              )}
            </article>
          ))}
          {contacts.items.length === 0 && <p className="noResults">No school contacts are registered.</p>}
        </div>
        <DirectoryPagination
          nextCursor={contacts.nextCursor}
          hasMore={contacts.hasMore}
          parameters={{
            member_cursor: memberCursor,
            invite_cursor: inviteCursor,
            audit_cursor: auditCursor,
            member_q: memberQuery,
          }}
          cursorParameter="contact_cursor"
          label="School contacts"
        />
      </section>

      <div className="recordGrid">
        <section className="paperPanel">
          <div className="panelHeading">
            <div><p className="eyebrow">Membership register</p><h2>People with school access</h2></div>
            <span className="countStamp">{enrichedMemberships.length}{memberships.hasMore ? "+" : ""}</span>
          </div>
          {canReadUsers ? (
            <div className="compactList">
              {enrichedMemberships.map((membership) => {
                const roleNames = membership.roleCodes.map(
                  (roleCode) => roles.find((role) => role.code === roleCode)?.name ?? roleCode,
                );
                return (
                  <article className="compactRow compactRowWrap" key={membership.id}>
                    <Link href={`/users/${membership.userId}`} className="entityCell">
                      <span className="avatar avatarLight">{(membership.userName ?? "?").split(" ").map((part) => part[0]).join("").slice(0, 2)}</span>
                      <span><strong>{membership.userName ?? membership.userId}</strong><small>{membership.userEmail || membership.title || "No title"}</small></span>
                    </Link>
                    <span className="roleChip">{roleNames.join(", ") || "No active role"}</span>
                    <StatusBadge value={membership.status} />
                    {canManageUsers && membership.status !== "revoked" && (
                      <details className="inlineAction">
                        <summary>Change</summary>
                        <MutationForm action={changeMembershipStatusAction} submitLabel="Save membership">
                          <input type="hidden" name="schoolId" value={school.id} />
                          <input type="hidden" name="membershipId" value={membership.id} />
                          <input type="hidden" name="userId" value={membership.userId} />
                          <label className="fieldLabel">New status
                            <select name="status" required defaultValue={membership.status === "suspended" ? "active" : "suspended"}>
                              <option value="active">Active</option>
                              <option value="suspended">Suspended</option>
                              <option value="revoked">Revoked</option>
                            </select>
                          </label>
                          <label className="fieldLabel">Reason<textarea name="reason" minLength={5} maxLength={1000} required rows={2} /></label>
                          <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this access change.</label>
                        </MutationForm>
                      </details>
                    )}
                  </article>
                );
              })}
              {enrichedMemberships.length === 0 && <p className="noResults">No memberships are registered for this school.</p>}
            </div>
          ) : <p className="noResults">Your role cannot read school memberships.</p>}
          <DirectoryPagination
            nextCursor={memberships.nextCursor}
            hasMore={memberships.hasMore}
            parameters={{ member_q: memberQuery, invite_cursor: inviteCursor, audit_cursor: auditCursor, contact_cursor: contactCursor }}
            cursorParameter="member_cursor"
            label="School memberships"
          />
        </section>

        <aside className="paperPanel definitionPanel">
          <div className="panelHeading"><div><p className="eyebrow">Account record</p><h2>Operating details</h2></div></div>
          <dl className="definitionList">
            <div><dt>School ID</dt><dd>{school.id}</dd></div>
            <div><dt>Reference slug</dt><dd>{school.slug}</dd></div>
            <div><dt>Plan</dt><dd>{school.planCode || "Not set"}</dd></div>
            <div><dt>Location</dt><dd>{location || "Not set"}</dd></div>
            <div><dt>Settlement readiness</dt><dd>{school.settlementReadiness.replaceAll("_", " ")}</dd></div>
            <div><dt>Payment account</dt><dd>{school.paymentAccountReady === true ? "Verified ready" : school.paymentAccountReady === false ? "Not ready" : "Not reported by API"}</dd></div>
            <div><dt>Onboarding</dt><dd>{school.onboardingCompletedAt ? `Completed ${formatDate(school.onboardingCompletedAt)}` : school.onboardingStep.replaceAll("_", " ")}</dd></div>
            <div><dt>Created</dt><dd>{formatDate(school.createdAt)}</dd></div>
          </dl>
          <p className="inlineHint">Activation requires a verified provider payment account. The UI never infers readiness from settlement state or exposes the provider reference.</p>
        </aside>
      </div>

      {canManageSchools && (
        <section className="managementGrid" aria-label="School management">
          <details className="paperPanel actionCard">
            <summary><Building2 size={18} /> Edit school profile</summary>
            <MutationForm action={updateSchoolAction} submitLabel="Save school profile">
              <input type="hidden" name="schoolId" value={school.id} />
              <div className="formGrid">
                <label className="fieldLabel">School name<input name="name" required maxLength={200} defaultValue={school.name} /></label>
                <label className="fieldLabel">URL slug<input name="slug" required maxLength={80} pattern="[a-z0-9]+(?:-[a-z0-9]+)*" defaultValue={school.slug} /></label>
                <label className="fieldLabel">Legal name<input name="legalName" maxLength={255} defaultValue={school.legalName} /></label>
                <label className="fieldLabel">Registration number<input name="registrationNumber" maxLength={255} defaultValue={school.registrationNumber} /></label>
                <label className="fieldLabel">Contact email<input name="contactEmail" type="email" defaultValue={school.contactEmail} /></label>
                <label className="fieldLabel">Contact phone<input name="contactPhone" type="tel" maxLength={40} defaultValue={school.contactPhone} /></label>
                <label className="fieldLabel fieldSpan">Address<textarea name="address" rows={2} maxLength={500} defaultValue={school.address} /></label>
                <label className="fieldLabel">City<input name="city" maxLength={120} defaultValue={school.city} /></label>
                <label className="fieldLabel">State<input name="state" maxLength={120} defaultValue={school.state} /></label>
                <label className="fieldLabel">Country code<input name="countryCode" minLength={2} maxLength={2} required defaultValue={school.countryCode} /></label>
                <label className="fieldLabel">Timezone<input name="timezone" maxLength={80} required defaultValue={school.timezone} /></label>
                <label className="fieldLabel">Plan code<input name="planCode" maxLength={80} defaultValue={school.planCode} /></label>
              </div>
            </MutationForm>
          </details>

          {school.status !== "active" && school.status !== "suspended" && (
            <details className="paperPanel actionCard">
              <summary><ShieldCheck size={18} /> Update onboarding</summary>
              <MutationForm action={updateSchoolOnboardingAction} submitLabel="Save onboarding">
                <input type="hidden" name="schoolId" value={school.id} />
                <label className="fieldLabel">Current step<input name="onboardingStep" required maxLength={80} defaultValue={school.onboardingStep} /></label>
                <p className="inlineHint">Settlement readiness is read-only and refreshed from the verified Paystack account.</p>
                {school.onboardingCompletedAt ? (
                  <>
                    <input type="hidden" name="completed" value="on" />
                    <label className="confirmField"><input type="checkbox" defaultChecked disabled /> Onboarding is already complete; this milestone is not reversed here.</label>
                  </>
                ) : (
                  <label className="confirmField"><input type="checkbox" name="completed" /> Mark onboarding complete</label>
                )}
              </MutationForm>
            </details>
          )}

          <details className="paperPanel actionCard">
            <summary><ShieldCheck size={18} /> Verify Paystack payment account</summary>
            <MutationForm
              action={linkSchoolPaymentAccountAction}
              submitLabel="Verify and link account"
            >
              <input type="hidden" name="schoolId" value={school.id} />
              <label className="fieldLabel">
                Paystack subaccount code
                <input
                  name="subaccountCode"
                  required
                  maxLength={120}
                  pattern="ACCT_[A-Za-z0-9]+"
                  autoComplete="off"
                />
              </label>
              <label className="fieldLabel">
                Audit reason
                <textarea name="reason" required minLength={5} maxLength={1000} rows={3} />
              </label>
              <p className="inlineHint">
                Django verifies this code directly with Paystack. FlexSchools never
                displays or returns the provider identifier after submission.
              </p>
              <label className="confirmField">
                <input type="checkbox" name="confirmed" required /> I confirm this
                Paystack account belongs to this school.
              </label>
            </MutationForm>
          </details>

          {lifecycleAvailable ? (
            <details className={`paperPanel actionCard ${lifecycleOperation === "suspend" ? "dangerCard" : ""}`}>
              <summary><ShieldCheck size={18} /> {lifecycleOperation[0].toUpperCase() + lifecycleOperation.slice(1)} school</summary>
              <MutationForm action={changeSchoolStatusAction} submitLabel={`${lifecycleOperation[0].toUpperCase() + lifecycleOperation.slice(1)} school`}>
                <input type="hidden" name="schoolId" value={school.id} />
                <input type="hidden" name="operation" value={lifecycleOperation} />
                <p className="inlineHint">
                  {lifecycleOperation === "activate"
                    ? "Django will revalidate contact, onboarding, settlement and provider-account prerequisites."
                    : lifecycleOperation === "suspend"
                      ? "Suspension takes effect on the next authorized request."
                      : "Django will revalidate settlement and provider-account readiness before restoring service."}
                </p>
                <label className="fieldLabel">Audit reason<textarea name="reason" required minLength={5} maxLength={1000} rows={3} /></label>
                <label className="confirmField"><input type="checkbox" name="confirmed" required /> I confirm this lifecycle change.</label>
              </MutationForm>
            </details>
          ) : (
            <div className="paperPanel blockedAction">
              <ShieldCheck size={18} />
              <div>
                <strong>{lifecycleOperation === "activate" ? "Activation" : "Reactivation"} is blocked</strong>
                <p>{school.paymentAccountReady === false
                  ? "The payment-account readiness API reports that the provider account is not ready."
                  : "The school API does not yet report verified payment-account readiness."}</p>
              </div>
            </div>
          )}
        </section>
      )}

      {canManageUsers && (
        <section className="paperPanel detailSection">
          <div className="panelHeading"><div><p className="eyebrow">Access onboarding</p><h2>Add an existing user</h2></div></div>
          <form className="filterBar">
            <label className="searchField"><span className="srOnly">Find a user</span><input name="member_q" defaultValue={memberQuery} placeholder="Search user name or email" required /></label>
            <button className="secondaryButton">Find user</button>
          </form>
          {memberQuery && (
            <MutationForm action={createMembershipAction} submitLabel="Create membership">
              <input type="hidden" name="schoolId" value={school.id} />
              <div className="formGrid">
                <label className="fieldLabel">User
                  <select name="userId" required defaultValue="">
                    <option value="" disabled>Select a matching user</option>
                    {candidateUsers.items.map((user) => <option key={user.id} value={user.id}>{user.name} — {user.email}</option>)}
                  </select>
                </label>
                <label className="fieldLabel">Initial status
                  <select name="status" defaultValue="invited"><option value="invited">Invited</option><option value="active">Active</option></select>
                </label>
                <label className="fieldLabel fieldSpan">Title<input name="title" maxLength={120} placeholder="For example: Bursar" /></label>
              </div>
              {candidateUsers.items.length === 0 && <p className="formMessage formMessageError">No API-backed users match this search.</p>}
              {candidateUsers.hasMore && <p className="formFootnote">Refine the search to select a user beyond the first page.</p>}
            </MutationForm>
          )}
        </section>
      )}

      {canReadUsers && (
        <section className="paperPanel detailSection">
          <div className="panelHeading">
            <div><p className="eyebrow">Invitation register</p><h2>School invitations</h2></div>
            <span className="countStamp">{invitations.items.length}{invitations.hasMore ? "+" : ""}</span>
          </div>
          {canManageUsers && (
            <details className="inlineCreate">
              <summary>Create invitation</summary>
              <MutationForm action={createInvitationAction} submitLabel="Create and queue invitation">
                <input type="hidden" name="schoolId" value={school.id} />
                <div className="formGrid">
                  <label className="fieldLabel">Full name<input name="fullName" required maxLength={200} /></label>
                  <label className="fieldLabel">Email<input name="email" type="email" required /></label>
                  <label className="fieldLabel">Requested role
                    <select name="roleCode" defaultValue="school_admin">
                      {roles.filter((role) => role.scope === "school").map((role) => <option key={role.id} value={role.code}>{role.name}</option>)}
                    </select>
                  </label>
                </div>
              </MutationForm>
            </details>
          )}
          <div className="compactList">
            {invitations.items.map((invitation) => (
              <article className="compactRow compactRowWrap" key={invitation.id}>
                <span className="avatar avatarLight"><Mail size={15} /></span>
                <span><strong>{invitation.fullName}</strong><small>{invitation.email} · expires {formatDate(invitation.expiresAt)}</small></span>
                <span className="roleChip">{roles.find((role) => role.code === invitation.requestedRoleCode)?.name ?? invitation.requestedRoleCode}</span>
                <StatusBadge value={invitation.status} />
                {canManageUsers && invitation.status === "pending" && (
                  <details className="inlineAction">
                    <summary>Manage</summary>
                    <div className="splitActions">
                      <MutationForm action={resendInvitationAction} submitLabel="Resend invitation">
                        <input type="hidden" name="schoolId" value={school.id} />
                        <input type="hidden" name="invitationId" value={invitation.id} />
                        <label className="fieldLabel">Reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                        <label className="confirmField"><input type="checkbox" name="confirmed" required /> Confirm resend.</label>
                      </MutationForm>
                      <MutationForm action={revokeInvitationAction} submitLabel="Revoke invitation">
                        <input type="hidden" name="schoolId" value={school.id} />
                        <input type="hidden" name="invitationId" value={invitation.id} />
                        <label className="fieldLabel">Reason<textarea name="reason" required minLength={5} maxLength={1000} rows={2} /></label>
                        <label className="confirmField"><input type="checkbox" name="confirmed" required /> Confirm revocation.</label>
                      </MutationForm>
                    </div>
                  </details>
                )}
              </article>
            ))}
            {invitations.items.length === 0 && <p className="noResults">No invitations are registered for this school.</p>}
          </div>
          <DirectoryPagination
            nextCursor={invitations.nextCursor}
            hasMore={invitations.hasMore}
            parameters={{ member_cursor: memberCursor, member_q: memberQuery, audit_cursor: auditCursor, contact_cursor: contactCursor }}
            cursorParameter="invite_cursor"
            label="School invitations"
          />
        </section>
      )}

      {canReadAudit && (
        <section className="paperPanel detailActivity">
          <div className="panelHeading">
            <div><p className="eyebrow">Audit excerpt</p><h2>Changes to this school</h2></div>
            <TextLink href={`/audit?school_id=${school.id}`}>Audit history</TextLink>
          </div>
          {audit.items.map((event) => (
            <div className="auditExcerpt" key={event.id}>
              <time>{formatDateTime(event.occurredAt)}</time>
              <span><strong>{event.action.replaceAll(".", " ")}</strong><small>{auditSummary(event.metadata)}</small></span>
              <StatusBadge value={event.outcome} />
            </div>
          ))}
          {audit.items.length === 0 && <p className="noResults">No recent school-specific events.</p>}
          <DirectoryPagination
            nextCursor={audit.nextCursor}
            hasMore={audit.hasMore}
            parameters={{ member_cursor: memberCursor, invite_cursor: inviteCursor, member_q: memberQuery, contact_cursor: contactCursor }}
            cursorParameter="audit_cursor"
            label="School audit"
          />
        </section>
      )}
    </>
  );
}
