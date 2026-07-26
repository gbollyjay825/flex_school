import type {
  AdminViewer,
  AuditEvent,
  CursorPage,
  DashboardSnapshot,
  DeadLetterQuery,
  DeadLetterRecord,
  DirectoryQuery,
  Invitation,
  InvitationCreateInput,
  Membership,
  MembershipCreateInput,
  MembershipStatus,
  OutboxEvent,
  OutboxQuery,
  PaymentAccountStatus,
  PlatformRole,
  PlatformUser,
  ProviderReadiness,
  QueueMetrics,
  RoleAssignment,
  RoleAssignmentInput,
  School,
  SchoolContact,
  SchoolContactCreateInput,
  SchoolContactUpdateInput,
  SchoolCreateInput,
  SchoolOnboardingInput,
  SchoolUpdateInput,
  TaskRun,
  TaskRunQuery,
  UserCreateInput,
} from "./types";

/**
 * Server-only UI boundary over the reviewed generated Django client.
 *
 * Cursor values remain opaque, access tokens never cross the RSC boundary,
 * and every method maps generated snake_case DTOs into minimal UI DTOs.
 */
export interface AdminApi {
  getViewer(): Promise<AdminViewer | null>;
  getDashboard(): Promise<DashboardSnapshot>;
  getProviderReadiness(): Promise<ProviderReadiness>;
  getQueueMetrics(): Promise<QueueMetrics>;
  listOutboxEvents(query?: OutboxQuery): Promise<CursorPage<OutboxEvent>>;
  listTaskRuns(query?: TaskRunQuery): Promise<CursorPage<TaskRun>>;
  listDeadLetters(query?: DeadLetterQuery): Promise<CursorPage<DeadLetterRecord>>;
  requeueDeadLetter(id: string, reason: string): Promise<OutboxEvent>;

  listSchools(query?: DirectoryQuery): Promise<CursorPage<School>>;
  getSchool(id: string): Promise<School | null>;
  createSchool(input: SchoolCreateInput): Promise<School>;
  updateSchool(id: string, input: SchoolUpdateInput): Promise<School>;
  updateSchoolOnboarding(id: string, input: SchoolOnboardingInput): Promise<School>;
  linkSchoolPaymentAccount(
    id: string,
    subaccountCode: string,
    reason: string,
    idempotencyKey: string,
  ): Promise<PaymentAccountStatus>;
  activateSchool(id: string, reason: string): Promise<School>;
  suspendSchool(id: string, reason: string): Promise<School>;
  reactivateSchool(id: string, reason: string): Promise<School>;
  listSchoolContacts(
    schoolId: string,
    query?: DirectoryQuery,
  ): Promise<CursorPage<SchoolContact>>;
  createSchoolContact(
    schoolId: string,
    input: SchoolContactCreateInput,
  ): Promise<SchoolContact>;
  updateSchoolContact(
    schoolId: string,
    contactId: string,
    input: SchoolContactUpdateInput,
  ): Promise<SchoolContact>;
  archiveSchoolContact(
    schoolId: string,
    contactId: string,
    reason: string,
  ): Promise<SchoolContact>;

  listUsers(query?: DirectoryQuery): Promise<CursorPage<PlatformUser>>;
  getUser(id: string): Promise<PlatformUser | null>;
  createUser(input: UserCreateInput): Promise<PlatformUser>;
  suspendUser(id: string, reason: string): Promise<PlatformUser>;
  reactivateUser(id: string, reason: string): Promise<PlatformUser>;

  listMemberships(query?: DirectoryQuery): Promise<CursorPage<Membership>>;
  listSchoolMemberships(schoolId: string, query?: DirectoryQuery): Promise<CursorPage<Membership>>;
  createMembership(schoolId: string, input: MembershipCreateInput): Promise<Membership>;
  updateMembershipStatus(
    schoolId: string,
    membershipId: string,
    status: MembershipStatus,
    reason: string,
  ): Promise<Membership>;

  listInvitations(schoolId: string, query?: DirectoryQuery): Promise<CursorPage<Invitation>>;
  createInvitation(schoolId: string, input: InvitationCreateInput): Promise<Invitation>;
  resendInvitation(schoolId: string, invitationId: string, reason: string): Promise<Invitation>;
  revokeInvitation(schoolId: string, invitationId: string, reason: string): Promise<Invitation>;

  listRoles(schoolId?: string): Promise<PlatformRole[]>;
  listRoleAssignments(query?: DirectoryQuery): Promise<CursorPage<RoleAssignment>>;
  assignRole(input: RoleAssignmentInput): Promise<RoleAssignment>;
  revokeRole(assignmentId: string, reason: string): Promise<RoleAssignment>;

  listAuditEvents(query?: DirectoryQuery): Promise<CursorPage<AuditEvent>>;
  exportAuditEvents(query?: DirectoryQuery): Promise<ArrayBuffer>;
}
