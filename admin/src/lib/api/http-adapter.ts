import "server-only";

import type {
  AdminMembership as ApiAdminMembership,
  AdminMembershipPage,
  AuditEvent as ApiAuditEvent,
  AuditEventPage,
  DashboardAudit,
  DashboardSchool as ApiDashboardSchool,
  DeadLetterPage as ApiDeadLetterPage,
  DeadLetterRecord as ApiDeadLetterRecord,
  Invitation as ApiInvitation,
  InvitationPage,
  MeResponse,
  Membership as ApiMembership,
  MembershipPage,
  OutboxEvent as ApiOutboxEvent,
  OutboxEventPage as ApiOutboxEventPage,
  PlatformDashboard,
  ProviderReadinessResponse,
  QueueMetrics as ApiQueueMetrics,
  Role as ApiRole,
  RoleAssignment as ApiRoleAssignment,
  RoleAssignmentPage,
  RolePage,
  School as ApiSchool,
  SchoolPage,
  TaskRun as ApiTaskRun,
  TaskRunPage as ApiTaskRunPage,
  User as ApiUser,
  UserPage,
} from "@/generated/django/types.gen";
import { getAuth0 } from "@/lib/auth/auth0";
import { getAdminE2ESubject } from "@/lib/auth/e2e";
import { getAdminEnvironment } from "@/lib/env";
import type { AdminApi } from "./contract";
import { AdminApiError, buildDirectoryQuery, createApiRequest, type ApiRequest } from "./client";
import {
  permissionKeys,
  type AdminViewer,
  type AuditEvent,
  type CursorPage,
  type DashboardSchool,
  type DeadLetterQuery,
  type DeadLetterRecord,
  type Invitation,
  type Membership,
  type OutboxEvent,
  type OutboxQuery,
  type PaymentAccountStatus,
  type PermissionKey,
  type PlatformRole,
  type PlatformUser,
  type ProviderReadiness,
  type QueueMetrics,
  type RoleAssignment,
  type School,
  type SchoolContact,
  type TaskRun,
  type TaskRunQuery,
} from "./types";

const encode = encodeURIComponent;

const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

const isPermissionKey = (value: string): value is PermissionKey =>
  permissionKeys.includes(value as PermissionKey);

const page = <TInput, TOutput>(
  response: { items: TInput[]; next_cursor: string | null; has_more: boolean },
  map: (value: TInput) => TOutput,
): CursorPage<TOutput> => ({
  items: response.items.map(map),
  nextCursor: response.next_cursor,
  hasMore: response.has_more,
});

const mapRole = (role: ApiRole): PlatformRole => ({
  id: role.id,
  code: role.code,
  name: role.name,
  description: role.description,
  scope: role.scope,
  permissions: role.permission_codes.filter(isPermissionKey),
  isSystem: role.is_system ?? false,
});

const mapSchool = (school: ApiSchool): School => ({
  id: school.id,
  code: school.slug,
  name: school.name,
  slug: school.slug,
  legalName: school.legal_name ?? "",
  registrationNumber: school.registration_number ?? "",
  contactEmail: school.contact_email ?? "",
  contactPhone: school.contact_phone ?? "",
  address: school.address ?? "",
  city: school.city ?? "",
  state: school.state ?? "",
  countryCode: school.country_code ?? "NG",
  timezone: school.timezone ?? "Africa/Lagos",
  planCode: school.plan_code ?? "",
  status: school.status,
  onboardingStep: school.onboarding_step ?? "profile",
  onboardingCompletedAt: school.onboarding_completed_at,
  activatedAt: school.activated_at,
  suspendedAt: school.suspended_at,
  suspensionReason: school.suspension_reason,
  settlementReadiness: school.settlement_readiness ?? "not_started",
  paymentAccountReady:
    (school as ApiSchool & { payment_account_ready?: boolean }).payment_account_ready ?? null,
  createdAt: school.created_at,
  updatedAt: school.updated_at,
});

type ApiSchoolContact = {
  id: string;
  school_id: string;
  name: string;
  email: string;
  phone: string;
  job_title: string;
  is_primary: boolean;
  is_archived: boolean;
  archived_at: string | null;
  archive_reason: string;
  created_at: string;
  updated_at: string;
};

type ApiSchoolContactPage = {
  items: ApiSchoolContact[];
  next_cursor: string | null;
  has_more: boolean;
};

const mapSchoolContact = (contact: ApiSchoolContact): SchoolContact => ({
  id: contact.id,
  schoolId: contact.school_id,
  name: contact.name,
  email: contact.email,
  phone: contact.phone,
  jobTitle: contact.job_title,
  isPrimary: contact.is_primary,
  isArchived: contact.is_archived,
  archivedAt: contact.archived_at,
  archiveReason: contact.archive_reason,
  createdAt: contact.created_at,
  updatedAt: contact.updated_at,
});

const mapDashboardSchool = (school: ApiDashboardSchool): DashboardSchool => ({
  id: school.id,
  code: school.code,
  name: school.name,
  location: school.location,
  status: school.status as DashboardSchool["status"],
  plan: school.plan,
  students: school.student_count,
  staff: school.staff_count,
  createdAt: school.created_at,
  collectionRate: school.collection_rate,
  primaryContact: school.primary_contact?.full_name ?? null,
  primaryContactEmail: school.primary_contact?.email ?? null,
  paymentAccountReady: school.payment_account_ready,
});

const mapUser = (user: ApiUser): PlatformUser => ({
  id: user.id,
  name: user.full_name,
  email: user.email,
  initials: initials(user.full_name),
  status: user.status ?? "invited",
  lastActiveAt: user.last_active_at || user.last_seen_at,
  createdAt: user.created_at,
  updatedAt: user.updated_at,
});

const mapSchoolMembership = (membership: ApiMembership): Membership => ({
  id: membership.id,
  userId: membership.user.id,
  userName: membership.user.full_name,
  userEmail: membership.user.email,
  schoolId: membership.school.id,
  scopeLabel: membership.school.name,
  roleCodes: [],
  status: membership.status ?? "invited",
  title: membership.title ?? "",
  statusReason: membership.status_reason,
  activatedAt: membership.activated_at,
  suspendedAt: membership.suspended_at,
  revokedAt: membership.revoked_at,
  joinedAt: membership.created_at,
});

const mapAdminMembership = (membership: ApiAdminMembership): Membership => ({
  id: membership.id,
  userId: membership.user_id,
  userName: null,
  userEmail: null,
  schoolId: membership.school_id,
  scopeLabel: membership.school.name,
  roleCodes: membership.role_codes,
  status: membership.status,
  title: "",
  statusReason: "",
  activatedAt: null,
  suspendedAt: null,
  revokedAt: null,
  joinedAt: membership.created_at,
});

const recordMetadata = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};

const mapAudit = (event: ApiAuditEvent): AuditEvent => ({
  id: event.id,
  occurredAt: event.created_at,
  actorUserId: event.actor_user_id,
  schoolId: event.school_id,
  action: event.action,
  resourceType: event.target_type,
  resourceId: event.target_id,
  outcome: ["success", "denied", "failure"].includes(event.outcome ?? "")
    ? event.outcome as AuditEvent["outcome"]
    : "success",
  sourceIp: event.ip_address ?? null,
  metadata: recordMetadata(event.event_metadata),
  requestId: event.request_id || null,
});

const mapDashboardAudit = (event: DashboardAudit) => ({
  ...mapAudit({
    id: event.id,
    actor_user_id: event.actor?.id ?? null,
    school_id: null,
    action: event.action,
    target_type: event.target_type,
    target_id: event.target_id,
    outcome: event.outcome,
    event_metadata: event.event_metadata,
    request_id: event.request_id ?? "",
    ip_address: event.ip_address,
    created_at: event.created_at,
  }),
  actorName: event.actor?.full_name ?? "System",
  actorEmail: event.actor?.email ?? null,
  resourceLabel: event.target_label ?? event.target_id,
  details: event.details,
});

const mapAssignment = (assignment: ApiRoleAssignment): RoleAssignment => ({
  id: assignment.id,
  userId: assignment.user_id,
  roleCode: assignment.role_code,
  roleScope: assignment.role_scope === "platform" ? "platform" : "school",
  schoolId: assignment.school_id,
  assignedByUserId: assignment.assigned_by_user_id || null,
  assignmentReason: assignment.assignment_reason,
  createdAt: assignment.created_at,
  revokedAt: assignment.revoked_at ?? null,
  revokedByUserId: assignment.revoked_by_user_id || null,
  revocationReason: assignment.revocation_reason ?? "",
});

const mapInvitation = (invitation: ApiInvitation): Invitation => ({
  id: invitation.id,
  schoolId: invitation.school_id,
  email: invitation.email,
  fullName: invitation.full_name,
  requestedRoleCode: invitation.requested_role_code,
  status: invitation.status,
  expiresAt: invitation.expires_at,
  acceptedAt: invitation.accepted_at,
  revokedAt: invitation.revoked_at,
  resendCount: invitation.resend_count,
  lastDeliveryRequestedAt: invitation.last_delivery_requested_at,
  createdAt: invitation.created_at,
});

const boundedPageSize = (value = 25) => Math.min(Math.max(value, 1), 100);

const operationsQuery = (
  query: Record<string, string | number | boolean | undefined>,
): string => {
  const parameters = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "" && value !== "all") {
      parameters.set(key, String(value));
    }
  }
  return `?${parameters.toString()}`;
};

const mapQueueMetrics = (metrics: ApiQueueMetrics): QueueMetrics => ({
  pending: metrics.pending,
  dispatching: metrics.dispatching,
  retrying: metrics.retrying,
  dispatched: metrics.dispatched,
  deadLetter: metrics.dead_letter,
  unresolvedDeadLetters: metrics.unresolved_dead_letters,
  unprocessedWebhooks: metrics.unprocessed_webhooks,
  totalAttempts: metrics.total_attempts,
  totalRetries: metrics.total_retries,
  oldestReadyAgeSeconds: metrics.oldest_ready_age_seconds,
  oldestUnprocessedWebhookAgeSeconds: metrics.oldest_unprocessed_webhook_age_seconds,
  oldestRunningTaskAgeSeconds: metrics.oldest_running_task_age_seconds,
  taskStates: metrics.task_states,
  webhookLagSeconds: metrics.webhook_lag_seconds,
});

const mapOutboxEvent = (event: ApiOutboxEvent): OutboxEvent => ({
  id: event.id,
  topic: event.topic,
  queue: event.queue ?? "default",
  schoolId: event.school_id ?? null,
  aggregateType: event.aggregate_type ?? "",
  aggregateId: event.aggregate_id ?? null,
  payloadDigest: event.payload_digest,
  status: event.status ?? "pending",
  availableAt: event.available_at,
  attemptCount: event.attempt_count ?? 0,
  maxAttempts: event.max_attempts ?? 0,
  lockedAt: event.locked_at ?? null,
  dispatchedAt: event.dispatched_at ?? null,
  deadLetteredAt: event.dead_lettered_at ?? null,
  firstFailedAt: event.first_failed_at ?? null,
  lastErrorCode: event.last_error_code ?? "",
  lastErrorMessage: event.last_error_message ?? "",
  createdAt: event.created_at,
  updatedAt: event.updated_at,
});

const mapTaskRun = (run: ApiTaskRun): TaskRun => ({
  id: run.id,
  taskId: run.task_id,
  taskName: run.task_name,
  outboxEventId: run.outbox_event_id ?? null,
  queue: run.queue ?? "default",
  state: run.state ?? "received",
  deliveryCount: run.delivery_count ?? 0,
  startedAt: run.started_at ?? null,
  finishedAt: run.finished_at ?? null,
  retryAt: run.retry_at ?? null,
  lastErrorCode: run.last_error_code ?? "",
  lastErrorMessage: run.last_error_message ?? "",
  createdAt: run.created_at,
  updatedAt: run.updated_at,
});

const mapDeadLetter = (record: ApiDeadLetterRecord): DeadLetterRecord => ({
  id: record.id,
  outboxEventId: record.outbox_event_id,
  occurrence: record.occurrence,
  topic: record.topic,
  queue: record.queue,
  payloadDigest: record.payload_digest,
  attempts: record.attempts,
  reasonCode: record.reason_code,
  reasonMessage: record.reason_message,
  firstFailedAt: record.first_failed_at,
  lastFailedAt: record.last_failed_at,
  requeuedAt: record.requeued_at ?? null,
  requeuedBy: record.requeued_by ?? "",
  requeueReason: record.requeue_reason ?? "",
  createdAt: record.created_at,
});

export function createHttpAdminApi(request: ApiRequest): AdminApi {
  return {
    async getViewer(): Promise<AdminViewer | null> {
      try {
        const current = await request<MeResponse>("/auth/me");
        if (current.user.status !== "active" || current.platform.role_codes.length === 0) {
          throw new AdminApiError(
            403,
            "platform_access_required",
            "An active platform role is required.",
            null,
            {},
          );
        }
        const roles = await this.listRoles();
        const primaryRole = roles.find((role) => current.platform.role_codes.includes(role.code));
        if (!primaryRole) {
          throw new AdminApiError(
            403,
            "platform_role_unknown",
            "The assigned platform role is not present in the role catalog.",
            null,
            {},
          );
        }
        return {
          id: current.user.id,
          name: current.user.full_name,
          email: current.user.email,
          initials: initials(current.user.full_name),
          role: primaryRole,
          roleCodes: current.platform.role_codes,
          permissions: current.platform.permission_codes.filter(isPermissionKey),
        };
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 401) return null;
        throw error;
      }
    },

    async getDashboard() {
      const response = await request<PlatformDashboard>("/admin/dashboard");
      return {
        activeSchools: response.active_schools,
        onboardingSchoolsCount: response.onboarding_schools_count,
        totalUsers: response.total_users,
        pendingInvites: response.pending_invites,
        flaggedEvents: response.flagged_events,
        generatedAt: response.generated_at,
        onboardingSchools: response.onboarding_schools.map(mapDashboardSchool),
        recentAudit: response.recent_audit.map(mapDashboardAudit),
      };
    },

    async getProviderReadiness(): Promise<ProviderReadiness> {
      const response = await request<ProviderReadinessResponse>("/admin/providers/readiness");
      return {
        configurationReady: response.configuration_ready,
        probePerformed: response.probe_performed,
        probeCheckedAt: response.probe_checked_at,
        providers: response.providers.map((provider) => ({
          provider: provider.provider,
          configured: provider.configured,
          configurationReady: provider.configuration_ready,
          reachable: provider.reachable,
          mode: provider.mode,
          reason: provider.reason,
        })),
      };
    },

    async getQueueMetrics() {
      return mapQueueMetrics(await request<ApiQueueMetrics>("/admin/jobs/metrics"));
    },

    async listOutboxEvents(query: OutboxQuery = {}) {
      return page(
        await request<ApiOutboxEventPage>(
          `/admin/jobs/outbox${operationsQuery({
            cursor: query.cursor,
            status: query.status,
            topic: query.topic?.trim(),
            page_size: boundedPageSize(query.pageSize),
          })}`,
        ),
        mapOutboxEvent,
      );
    },

    async listTaskRuns(query: TaskRunQuery = {}) {
      return page(
        await request<ApiTaskRunPage>(
          `/admin/jobs/task-runs${operationsQuery({
            cursor: query.cursor,
            state: query.state,
            task_name: query.taskName?.trim(),
            page_size: boundedPageSize(query.pageSize),
          })}`,
        ),
        mapTaskRun,
      );
    },

    async listDeadLetters(query: DeadLetterQuery = {}) {
      return page(
        await request<ApiDeadLetterPage>(
          `/admin/jobs/dead-letters${operationsQuery({
            cursor: query.cursor,
            include_requeued: query.includeRequeued || undefined,
            page_size: boundedPageSize(query.pageSize),
          })}`,
        ),
        mapDeadLetter,
      );
    },

    async requeueDeadLetter(id, reason) {
      return mapOutboxEvent(await request<ApiOutboxEvent>(
        `/admin/jobs/dead-letters/${encode(id)}/requeue`,
        { method: "POST", body: JSON.stringify({ reason }) },
      ));
    },

    async listSchools(query = {}) {
      return page(
        await request<SchoolPage>(`/schools${buildDirectoryQuery(query)}`),
        mapSchool,
      );
    },

    async getSchool(id) {
      try {
        return mapSchool(await request<ApiSchool>(`/schools/${encode(id)}`));
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 404) return null;
        throw error;
      }
    },

    async createSchool(input) {
      return mapSchool(await request<ApiSchool>("/schools", {
        method: "POST",
        body: JSON.stringify({
          name: input.name,
          slug: input.slug,
          legal_name: input.legalName,
          registration_number: input.registrationNumber,
          contact_email: input.contactEmail,
          contact_phone: input.contactPhone,
          address: input.address,
          city: input.city,
          state: input.state,
          country_code: input.countryCode,
          timezone: input.timezone,
          plan_code: input.planCode,
        }),
      }));
    },

    async updateSchool(id, input) {
      return mapSchool(await request<ApiSchool>(`/schools/${encode(id)}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: input.name,
          slug: input.slug,
          legal_name: input.legalName,
          registration_number: input.registrationNumber,
          contact_email: input.contactEmail,
          contact_phone: input.contactPhone,
          address: input.address,
          city: input.city,
          state: input.state,
          country_code: input.countryCode,
          timezone: input.timezone,
          plan_code: input.planCode,
        }),
      }));
    },

    async updateSchoolOnboarding(id, input) {
      return mapSchool(await request<ApiSchool>(`/schools/${encode(id)}/onboarding`, {
        method: "PATCH",
        body: JSON.stringify({
          onboarding_step: input.onboardingStep,
          completed: input.completed,
        }),
      }));
    },

    async linkSchoolPaymentAccount(
      id,
      subaccountCode,
      reason,
      idempotencyKey,
    ): Promise<PaymentAccountStatus> {
      const response = await request<{
        payment_account_ready: boolean;
        active: boolean;
        is_verified: boolean;
        currency: string;
        settlement_schedule: string;
        checked_at: string;
      }>(`/platform/schools/${encode(id)}/payment-account`, {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({
          subaccount_code: subaccountCode,
          reason,
        }),
      });
      return {
        paymentAccountReady: response.payment_account_ready,
        active: response.active,
        isVerified: response.is_verified,
        currency: response.currency,
        settlementSchedule: response.settlement_schedule,
        checkedAt: response.checked_at,
      };
    },

    async activateSchool(id, reason) {
      return mapSchool(await request<ApiSchool>(`/schools/${encode(id)}/activate`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }));
    },

    async suspendSchool(id, reason) {
      return mapSchool(await request<ApiSchool>(`/schools/${encode(id)}/suspend`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }));
    },

    async reactivateSchool(id, reason) {
      return mapSchool(await request<ApiSchool>(`/schools/${encode(id)}/reactivate`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }));
    },

    async listSchoolContacts(schoolId, query = {}) {
      return page(
        await request<ApiSchoolContactPage>(
          `/schools/${encode(schoolId)}/contacts${buildDirectoryQuery(query)}`,
        ),
        mapSchoolContact,
      );
    },

    async createSchoolContact(schoolId, input) {
      return mapSchoolContact(await request<ApiSchoolContact>(
        `/schools/${encode(schoolId)}/contacts`,
        {
          method: "POST",
          body: JSON.stringify({
            name: input.name,
            email: input.email,
            phone: input.phone,
            job_title: input.jobTitle,
            is_primary: input.isPrimary,
            reason: input.reason,
          }),
        },
      ));
    },

    async updateSchoolContact(schoolId, contactId, input) {
      return mapSchoolContact(await request<ApiSchoolContact>(
        `/schools/${encode(schoolId)}/contacts/${encode(contactId)}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            name: input.name,
            email: input.email,
            phone: input.phone,
            job_title: input.jobTitle,
            is_primary: input.isPrimary,
            reason: input.reason,
          }),
        },
      ));
    },

    async archiveSchoolContact(schoolId, contactId, reason) {
      return mapSchoolContact(await request<ApiSchoolContact>(
        `/schools/${encode(schoolId)}/contacts/${encode(contactId)}/archive`,
        {
          method: "POST",
          body: JSON.stringify({ reason }),
        },
      ));
    },

    async listUsers(query = {}) {
      return page(
        await request<UserPage>(`/users${buildDirectoryQuery(query)}`),
        mapUser,
      );
    },

    async getUser(id) {
      try {
        return mapUser(await request<ApiUser>(`/users/${encode(id)}`));
      } catch (error) {
        if (error instanceof AdminApiError && error.status === 404) return null;
        throw error;
      }
    },

    async createUser(input) {
      return mapUser(await request<ApiUser>("/users", {
        method: "POST",
        body: JSON.stringify({ email: input.email, full_name: input.fullName }),
      }));
    },

    async suspendUser(id, reason) {
      return mapUser(await request<ApiUser>(`/users/${encode(id)}/suspend`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }));
    },

    async reactivateUser(id, reason) {
      return mapUser(await request<ApiUser>(`/users/${encode(id)}/reactivate`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }));
    },

    async listMemberships(query = {}) {
      return page(
        await request<AdminMembershipPage>(
          `/admin/memberships${buildDirectoryQuery(query)}`,
        ),
        mapAdminMembership,
      );
    },

    async listSchoolMemberships(schoolId, query = {}) {
      return page(
        await request<MembershipPage>(
          `/schools/${encode(schoolId)}/memberships${buildDirectoryQuery(query)}`,
        ),
        mapSchoolMembership,
      );
    },

    async createMembership(schoolId, input) {
      return mapSchoolMembership(await request<ApiMembership>(
        `/schools/${encode(schoolId)}/memberships`,
        {
          method: "POST",
          body: JSON.stringify({
            user_id: input.userId,
            status: input.status,
            title: input.title,
          }),
        },
      ));
    },

    async updateMembershipStatus(schoolId, membershipId, status, reason) {
      return mapSchoolMembership(await request<ApiMembership>(
        `/schools/${encode(schoolId)}/memberships/${encode(membershipId)}`,
        {
          method: "PATCH",
          body: JSON.stringify({ status, reason }),
        },
      ));
    },

    async listInvitations(schoolId, query = {}) {
      return page(
        await request<InvitationPage>(
          `/schools/${encode(schoolId)}/invitations${buildDirectoryQuery(query)}`,
        ),
        mapInvitation,
      );
    },

    async createInvitation(schoolId, input) {
      return mapInvitation(await request<ApiInvitation>(
        `/schools/${encode(schoolId)}/invitations`,
        {
          method: "POST",
          body: JSON.stringify({
            email: input.email,
            full_name: input.fullName,
            role_code: input.roleCode,
          }),
        },
      ));
    },

    async resendInvitation(schoolId, invitationId, reason) {
      return mapInvitation(await request<ApiInvitation>(
        `/schools/${encode(schoolId)}/invitations/${encode(invitationId)}/resend`,
        { method: "POST", body: JSON.stringify({ reason }) },
      ));
    },

    async revokeInvitation(schoolId, invitationId, reason) {
      return mapInvitation(await request<ApiInvitation>(
        `/schools/${encode(schoolId)}/invitations/${encode(invitationId)}/revoke`,
        { method: "POST", body: JSON.stringify({ reason }) },
      ));
    },

    async listRoles(schoolId) {
      const query = schoolId ? `?school_id=${encode(schoolId)}&page_size=100` : "?page_size=100";
      const response = await request<RolePage | ApiRole[]>(`/admin/roles${query}`);
      return (Array.isArray(response) ? response : response.items).map(mapRole);
    },

    async listRoleAssignments(query = {}) {
      return page(
        await request<RoleAssignmentPage>(
          `/admin/role-assignments${buildDirectoryQuery(query)}`,
        ),
        mapAssignment,
      );
    },

    async assignRole(input) {
      return mapAssignment(await request<ApiRoleAssignment>("/admin/role-assignments", {
        method: "POST",
        body: JSON.stringify({
          user_id: input.userId,
          role_code: input.roleCode,
          school_id: input.schoolId,
          reason: input.reason,
        }),
      }));
    },

    async revokeRole(assignmentId, reason) {
      return mapAssignment(await request<ApiRoleAssignment>(
        `/admin/role-assignments/${encode(assignmentId)}/revoke`,
        { method: "POST", body: JSON.stringify({ reason }) },
      ));
    },

    async listAuditEvents(query = {}) {
      return page(
        await request<AuditEventPage>(
          `/admin/audit-logs${buildDirectoryQuery(query)}`,
        ),
        mapAudit,
      );
    },

    async exportAuditEvents(query = {}) {
      return request<ArrayBuffer>(
        `/admin/audit-logs/export${buildDirectoryQuery({ ...query, pageSize: undefined })}`,
        { responseType: "arrayBuffer", headers: { Accept: "text/csv" } },
      );
    },
  };
}

let api: AdminApi | undefined;

export function getHttpAdminApi(): AdminApi {
  if (api) return api;
  const env = getAdminEnvironment();
  const request = createApiRequest({
    baseUrl: env.apiBaseUrl,
    getAccessToken: async () => {
      if (env.e2eAuthBypassEnabled) return null;
      return (await getAuth0().getAccessToken({ audience: env.auth0Audience })).token;
    },
    getTestAuthSubject: env.e2eAuthBypassEnabled
      ? getAdminE2ESubject
      : undefined,
  });
  api = createHttpAdminApi(request);
  return api;
}
