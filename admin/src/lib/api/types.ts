export const permissionKeys = [
  "platform.dashboard.read",
  "platform.schools.read",
  "platform.schools.manage",
  "platform.users.read",
  "platform.users.manage",
  "platform.roles.assign",
  "platform.audit.read",
  "platform.audit.export",
  "platform.providers.read",
  "platform.jobs.manage",
  "school.profile.read",
  "school.profile.manage",
  "school.memberships.read",
  "school.memberships.manage",
  "school.roles.assign",
  "school.permissions.read",
  "school.audit.read",
  "school.audit.export",
  "school.academics.read",
  "school.academics.manage",
  "school.students.read",
  "school.students.manage",
  "school.imports.manage",
  "school.fee_schedules.read",
  "school.fee_schedules.manage",
  "school.invoices.read",
  "school.invoices.manage",
  "school.invoices.issue",
  "school.payments.read",
  "school.payments.manage",
  "school.settlements.read",
  "school.messaging.read",
  "school.messaging.manage",
  "school.reporting.read",
] as const;

export type PermissionKey = (typeof permissionKeys)[number];
export type SchoolStatus = "draft" | "active" | "onboarding" | "suspended";
export type UserStatus = "active" | "invited" | "suspended";
export type MembershipStatus = "active" | "invited" | "suspended" | "revoked";
export type InvitationStatus = "pending" | "accepted" | "revoked" | "expired";
export type SettlementReadiness = "not_started" | "pending" | "ready" | "restricted";
export type RoleCode =
  | "platform_super_admin"
  | "support_admin"
  | "school_owner"
  | "school_admin"
  | "bursar"
  | "accountant"
  | "teacher"
  | "parent";

export type CursorPage<T> = {
  items: T[];
  nextCursor: string | null;
  hasMore: boolean;
};

export type DirectoryQuery = {
  cursor?: string;
  q?: string;
  status?: string;
  schoolId?: string;
  userId?: string;
  actorUserId?: string;
  outcome?: string;
  action?: string;
  occurredFrom?: string;
  occurredBefore?: string;
  includeRevoked?: boolean;
  includeArchived?: boolean;
  pageSize?: number;
};

export type PlatformRole = {
  id: string;
  code: RoleCode;
  name: string;
  description: string;
  scope: "platform" | "school";
  permissions: PermissionKey[];
  isSystem: boolean;
};

export type School = {
  id: string;
  code: string;
  name: string;
  slug: string;
  legalName: string;
  registrationNumber: string;
  contactEmail: string;
  contactPhone: string;
  address: string;
  city: string;
  state: string;
  countryCode: string;
  timezone: string;
  planCode: string;
  status: SchoolStatus;
  onboardingStep: string;
  onboardingCompletedAt: string | null;
  activatedAt: string | null;
  suspendedAt: string | null;
  suspensionReason: string;
  settlementReadiness: SettlementReadiness;
  paymentAccountReady: boolean | null;
  createdAt: string;
  updatedAt: string;
};

export type SchoolContact = {
  id: string;
  schoolId: string;
  name: string;
  email: string;
  phone: string;
  jobTitle: string;
  isPrimary: boolean;
  isArchived: boolean;
  archivedAt: string | null;
  archiveReason: string;
  createdAt: string;
  updatedAt: string;
};

export type SchoolContactFields = {
  name: string;
  email?: string;
  phone?: string;
  jobTitle?: string;
  isPrimary?: boolean;
};

export type SchoolContactCreateInput = SchoolContactFields & {
  reason: string;
};

export type SchoolContactUpdateInput = Partial<SchoolContactFields> & {
  reason: string;
};

export type DashboardSchool = {
  id: string;
  code: string;
  name: string;
  location: string | null;
  status: SchoolStatus;
  plan: string;
  students: number;
  staff: number;
  createdAt: string;
  collectionRate: number;
  primaryContact: string | null;
  primaryContactEmail: string | null;
  paymentAccountReady: boolean;
};

export type Membership = {
  id: string;
  userId: string;
  userName: string | null;
  userEmail: string | null;
  schoolId: string;
  scopeLabel: string;
  roleCodes: string[];
  status: MembershipStatus;
  title: string;
  statusReason: string;
  activatedAt: string | null;
  suspendedAt: string | null;
  revokedAt: string | null;
  joinedAt: string;
};

export type PlatformUser = {
  id: string;
  name: string;
  email: string;
  initials: string;
  status: UserStatus;
  lastActiveAt: string | null;
  createdAt: string;
  updatedAt: string;
};

export type Invitation = {
  id: string;
  schoolId: string;
  email: string;
  fullName: string;
  requestedRoleCode: string;
  status: InvitationStatus;
  expiresAt: string;
  acceptedAt: string | null;
  revokedAt: string | null;
  resendCount: number;
  lastDeliveryRequestedAt: string;
  createdAt: string;
};

export type RoleAssignment = {
  id: string;
  userId: string;
  roleCode: string;
  roleScope: "platform" | "school";
  schoolId: string | null;
  assignedByUserId: string | null;
  assignmentReason: string;
  createdAt: string;
  revokedAt: string | null;
  revokedByUserId: string | null;
  revocationReason: string;
};

export type AuditEvent = {
  id: string;
  occurredAt: string;
  actorUserId: string | null;
  schoolId: string | null;
  action: string;
  resourceType: string;
  resourceId: string;
  outcome: "success" | "denied" | "failure";
  sourceIp: string | null;
  metadata: Record<string, unknown>;
  requestId: string | null;
};

export type AdminViewer = {
  id: string;
  name: string;
  email: string;
  initials: string;
  role: PlatformRole;
  roleCodes: string[];
  permissions: PermissionKey[];
};

export type DashboardSnapshot = {
  activeSchools: number;
  onboardingSchoolsCount: number;
  totalUsers: number;
  pendingInvites: number;
  flaggedEvents: number;
  generatedAt: string;
  onboardingSchools: DashboardSchool[];
  recentAudit: Array<
    AuditEvent & {
      actorName: string;
      actorEmail: string | null;
      resourceLabel: string;
      details: string;
    }
  >;
};

export type ProviderReadiness = {
  configurationReady: boolean;
  probePerformed: boolean;
  probeCheckedAt: string | null;
  providers: Array<{
    provider: string;
    configured: boolean;
    configurationReady: boolean;
    reachable: boolean | null;
    mode: string;
    reason: string;
  }>;
};

export type QueueMetrics = {
  pending: number;
  dispatching: number;
  retrying: number;
  dispatched: number;
  deadLetter: number;
  unresolvedDeadLetters: number;
  unprocessedWebhooks: number;
  totalAttempts: number;
  totalRetries: number;
  oldestReadyAgeSeconds: number | null;
  oldestUnprocessedWebhookAgeSeconds: number | null;
  oldestRunningTaskAgeSeconds: number | null;
  taskStates: Record<string, number>;
  webhookLagSeconds: Record<string, number | null>;
};

export type OutboxEvent = {
  id: string;
  topic: string;
  queue: string;
  schoolId: string | null;
  aggregateType: string;
  aggregateId: string | null;
  payloadDigest: string;
  status: "pending" | "dispatching" | "retrying" | "dispatched" | "dead_letter";
  availableAt: string;
  attemptCount: number;
  maxAttempts: number;
  lockedAt: string | null;
  dispatchedAt: string | null;
  deadLetteredAt: string | null;
  firstFailedAt: string | null;
  lastErrorCode: string;
  lastErrorMessage: string;
  createdAt: string;
  updatedAt: string;
};

export type TaskRun = {
  id: string;
  taskId: string;
  taskName: string;
  outboxEventId: string | null;
  queue: string;
  state: "received" | "running" | "succeeded" | "retrying" | "failed" | "dead_letter";
  deliveryCount: number;
  startedAt: string | null;
  finishedAt: string | null;
  retryAt: string | null;
  lastErrorCode: string;
  lastErrorMessage: string;
  createdAt: string;
  updatedAt: string;
};

export type DeadLetterRecord = {
  id: string;
  outboxEventId: string;
  occurrence: number;
  topic: string;
  queue: string;
  payloadDigest: string;
  attempts: number;
  reasonCode: string;
  reasonMessage: string;
  firstFailedAt: string;
  lastFailedAt: string;
  requeuedAt: string | null;
  requeuedBy: string;
  requeueReason: string;
  createdAt: string;
};

export type OutboxQuery = {
  cursor?: string;
  status?: string;
  topic?: string;
  pageSize?: number;
};

export type TaskRunQuery = {
  cursor?: string;
  state?: string;
  taskName?: string;
  pageSize?: number;
};

export type DeadLetterQuery = {
  cursor?: string;
  includeRequeued?: boolean;
  pageSize?: number;
};

export type SchoolCreateInput = {
  name: string;
  slug: string;
  legalName?: string;
  registrationNumber?: string;
  contactEmail?: string;
  contactPhone?: string;
  address?: string;
  city?: string;
  state?: string;
  countryCode?: string;
  timezone?: string;
  planCode?: string;
};

export type SchoolUpdateInput = Partial<Omit<SchoolCreateInput, "slug">> & {
  slug?: string;
};

export type SchoolOnboardingInput = {
  onboardingStep: string;
  completed: boolean;
};

export type PaymentAccountStatus = {
  paymentAccountReady: boolean;
  active: boolean;
  isVerified: boolean;
  currency: string;
  settlementSchedule: string;
  checkedAt: string;
};

export type UserCreateInput = {
  email: string;
  fullName: string;
};

export type MembershipCreateInput = {
  userId: string;
  status: MembershipStatus;
  title?: string;
};

export type InvitationCreateInput = {
  email: string;
  fullName: string;
  roleCode: Exclude<RoleCode, "platform_super_admin" | "support_admin">;
};

export type RoleAssignmentInput = {
  userId: string;
  roleCode: RoleCode;
  schoolId: string | null;
  reason: string;
};
