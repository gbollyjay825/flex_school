"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { z } from "zod";
import { getAdminApi } from "@/lib/api";
import { AdminApiError } from "@/lib/api/client";
import type { MembershipStatus, RoleCode } from "@/lib/api/types";
import { requirePermission } from "@/lib/auth/session";

export type ActionState = {
  status: "idle" | "success" | "error";
  message: string;
  requestId?: string;
};

export type RoleAssignmentState = ActionState;

const uuid = z.string().uuid("The referenced record is invalid.");
const reason = z.string().trim().min(5, "Add a reason of at least 5 characters.").max(1000);
const optionalEmail = z.union([z.literal(""), z.email("Enter a valid email address.")]);
const optionalUrlSafeText = z.string().trim().max(255);
const roleCodes = [
  "platform_super_admin",
  "support_admin",
  "school_owner",
  "school_admin",
  "bursar",
  "accountant",
  "teacher",
  "parent",
] as const satisfies readonly RoleCode[];

const schoolSchema = z.object({
  name: z.string().trim().min(2).max(200),
  slug: z.string().trim().min(2).max(80).regex(/^[a-z0-9]+(?:-[a-z0-9]+)*$/, "Use lowercase letters, numbers and hyphens."),
  legalName: optionalUrlSafeText,
  registrationNumber: optionalUrlSafeText,
  contactEmail: optionalEmail,
  contactPhone: z.string().trim().max(40),
  address: z.string().trim().max(500),
  city: z.string().trim().max(120),
  state: z.string().trim().max(120),
  countryCode: z.string().trim().length(2).transform((value) => value.toUpperCase()),
  timezone: z.string().trim().min(1).max(80),
  planCode: z.string().trim().max(80),
});

const userSchema = z.object({
  email: z.email("Enter a valid email address."),
  fullName: z.string().trim().min(2).max(200),
});

const onboardingSchema = z.object({
  schoolId: uuid,
  onboardingStep: z.string().trim().min(1).max(80),
  completed: z.boolean(),
});

const membershipSchema = z.object({
  schoolId: uuid,
  userId: uuid,
  status: z.enum(["invited", "active"]),
  title: z.string().trim().max(120),
});

const invitationSchema = z.object({
  schoolId: uuid,
  email: z.email("Enter a valid email address."),
  fullName: z.string().trim().min(2).max(200),
  roleCode: z.enum(["school_owner", "school_admin", "bursar", "accountant", "teacher", "parent"]),
});

const schoolContactFieldsSchema = z.object({
  name: z.string().trim().min(2, "Enter a contact name.").max(200),
  email: optionalEmail,
  phone: z.string().trim().max(32),
  jobTitle: z.string().trim().max(120),
}).refine(
  ({ email, phone }) => Boolean(email || phone),
  { message: "Provide an email address or phone number.", path: ["email"] },
);

const roleAssignmentSchema = z.object({
  membershipScope: z.string().min(1, "Choose a person and scope."),
  roleCode: z.enum(roleCodes),
  reason,
  confirmed: z.literal(true, { error: "Confirm the role assignment." }),
});

function text(formData: FormData, key: string): string {
  const value = formData.get(key);
  return typeof value === "string" ? value : "";
}

function firstIssue(result: z.ZodError): ActionState {
  return {
    status: "error",
    message: result.issues[0]?.message ?? "Review the submitted details.",
  };
}

function apiFailure(error: unknown, fallback: string): ActionState {
  if (!(error instanceof AdminApiError)) {
    return { status: "error", message: fallback };
  }

  let message = error.message || fallback;
  if (error.status === 401) {
    message = "Your session expired. Sign in again before retrying.";
  } else if (error.status === 403) {
    message = "Your current permissions do not allow this change.";
  } else if (error.status === 409 && error.code === "final_super_admin") {
    message = "This change would remove the final active platform super administrator.";
  } else if (error.status === 409) {
    message = `${error.message} Refresh the record before retrying.`;
  } else if (error.status === 422) {
    const missing = Array.isArray(error.details.missing)
      ? ` Missing: ${error.details.missing.join(", ")}.`
      : "";
    message = `${error.message}${missing}`;
  } else if (error.status === 429) {
    message = "Too many changes were attempted. Wait briefly, then retry.";
  } else if (error.status >= 500) {
    message = "The API did not confirm the change. Nothing should be assumed complete.";
  }

  return {
    status: "error",
    message,
    requestId: error.requestId ?? undefined,
  };
}

function schoolValues(formData: FormData) {
  return {
    name: text(formData, "name"),
    slug: text(formData, "slug"),
    legalName: text(formData, "legalName"),
    registrationNumber: text(formData, "registrationNumber"),
    contactEmail: text(formData, "contactEmail"),
    contactPhone: text(formData, "contactPhone"),
    address: text(formData, "address"),
    city: text(formData, "city"),
    state: text(formData, "state"),
    countryCode: text(formData, "countryCode") || "NG",
    timezone: text(formData, "timezone") || "Africa/Lagos",
    planCode: text(formData, "planCode"),
  };
}

export async function createSchoolAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const parsed = schoolSchema.safeParse({
    ...schoolValues(formData),
    planCode: text(formData, "planCode") || "standard",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  let schoolId: string;
  try {
    schoolId = (await (await getAdminApi()).createSchool(parsed.data)).id;
  } catch (error) {
    return apiFailure(error, "The API did not confirm school creation.");
  }
  revalidatePath("/schools");
  redirect(`/schools/${schoolId}`);
}

export async function updateSchoolAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const schoolId = text(formData, "schoolId");
  const parsedId = uuid.safeParse(schoolId);
  if (!parsedId.success) return firstIssue(parsedId.error);
  const parsed = schoolSchema.safeParse(schoolValues(formData));
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).updateSchool(schoolId, parsed.data);
    revalidatePath("/schools");
    revalidatePath(`/schools/${schoolId}`);
    return { status: "success", message: "School profile saved and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the school profile change.");
  }
}

export async function updateSchoolOnboardingAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const parsed = onboardingSchema.safeParse({
    schoolId: text(formData, "schoolId"),
    onboardingStep: text(formData, "onboardingStep"),
    completed: formData.get("completed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).updateSchoolOnboarding(parsed.data.schoolId, {
      onboardingStep: parsed.data.onboardingStep,
      completed: parsed.data.completed,
    });
    revalidatePath("/");
    revalidatePath("/schools");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return { status: "success", message: "Onboarding state saved and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the onboarding change.");
  }
}

export async function linkSchoolPaymentAccountAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const parsed = z.object({
    schoolId: uuid,
    subaccountCode: z.string().trim().regex(
      /^ACCT_[A-Za-z0-9]+$/,
      "Enter a valid Paystack subaccount code.",
    ).max(120),
    reason,
    confirmed: z.literal(true, {
      error: "Confirm that this verified Paystack account belongs to the school.",
    }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    subaccountCode: text(formData, "subaccountCode"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    const result = await (await getAdminApi()).linkSchoolPaymentAccount(
      parsed.data.schoolId,
      parsed.data.subaccountCode,
      parsed.data.reason,
      crypto.randomUUID(),
    );
    revalidatePath("/");
    revalidatePath("/schools");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return {
      status: result.paymentAccountReady ? "success" : "error",
      message: result.paymentAccountReady
        ? "Paystack payment account verified, linked, and audited."
        : "Paystack verified the account, but it is not settlement-ready.",
    };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the payment-account link.");
  }
}

export async function changeSchoolStatusAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const parsed = z.object({
    schoolId: uuid,
    operation: z.enum(["activate", "suspend", "reactivate"]),
    reason,
    confirmed: z.literal(true, { error: "Confirm the status change." }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    operation: text(formData, "operation"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    const api = await getAdminApi();
    if (parsed.data.operation !== "suspend") {
      const school = await api.getSchool(parsed.data.schoolId);
      if (!school || school.paymentAccountReady !== true) {
        return {
          status: "error",
          message: "Verified payment-account readiness is required before this lifecycle change.",
        };
      }
    }
    if (parsed.data.operation === "activate") {
      await api.activateSchool(parsed.data.schoolId, parsed.data.reason);
    } else if (parsed.data.operation === "suspend") {
      await api.suspendSchool(parsed.data.schoolId, parsed.data.reason);
    } else {
      await api.reactivateSchool(parsed.data.schoolId, parsed.data.reason);
    }
    revalidatePath("/");
    revalidatePath("/schools");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return { status: "success", message: `School ${parsed.data.operation} operation completed and audited.` };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the school status change.");
  }
}

export async function createSchoolContactAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const contact = schoolContactFieldsSchema.safeParse({
    name: text(formData, "name"),
    email: text(formData, "email"),
    phone: text(formData, "phone"),
    jobTitle: text(formData, "jobTitle"),
  });
  if (!contact.success) return firstIssue(contact.error);
  const operation = z.object({
    schoolId: uuid,
    reason,
    isPrimary: z.boolean(),
    confirmed: z.literal(true, { error: "Confirm the contact creation." }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    reason: text(formData, "reason"),
    isPrimary: formData.get("isPrimary") === "on",
    confirmed: formData.get("confirmed") === "on",
  });
  if (!operation.success) return firstIssue(operation.error);

  try {
    await (await getAdminApi()).createSchoolContact(operation.data.schoolId, {
      ...contact.data,
      isPrimary: operation.data.isPrimary,
      reason: operation.data.reason,
    });
    revalidatePath("/");
    revalidatePath(`/schools/${operation.data.schoolId}`);
    return { status: "success", message: "School contact created and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm contact creation.");
  }
}

export async function updateSchoolContactAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const contact = schoolContactFieldsSchema.safeParse({
    name: text(formData, "name"),
    email: text(formData, "email"),
    phone: text(formData, "phone"),
    jobTitle: text(formData, "jobTitle"),
  });
  if (!contact.success) return firstIssue(contact.error);
  const operation = z.object({
    schoolId: uuid,
    contactId: uuid,
    reason,
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    contactId: text(formData, "contactId"),
    reason: text(formData, "reason"),
  });
  if (!operation.success) return firstIssue(operation.error);

  try {
    await (await getAdminApi()).updateSchoolContact(
      operation.data.schoolId,
      operation.data.contactId,
      { ...contact.data, reason: operation.data.reason },
    );
    revalidatePath("/");
    revalidatePath(`/schools/${operation.data.schoolId}`);
    return { status: "success", message: "School contact updated and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the contact update.");
  }
}

export async function setPrimarySchoolContactAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const parsed = z.object({
    schoolId: uuid,
    contactId: uuid,
    reason,
    confirmed: z.literal(true, { error: "Confirm the primary-contact change." }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    contactId: text(formData, "contactId"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).updateSchoolContact(
      parsed.data.schoolId,
      parsed.data.contactId,
      { isPrimary: true, reason: parsed.data.reason },
    );
    revalidatePath("/");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return { status: "success", message: "Primary contact changed and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the primary-contact change.");
  }
}

export async function archiveSchoolContactAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.schools.manage");
  const parsed = z.object({
    schoolId: uuid,
    contactId: uuid,
    reason,
    confirmed: z.literal(true, { error: "Confirm the contact archive." }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    contactId: text(formData, "contactId"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).archiveSchoolContact(
      parsed.data.schoolId,
      parsed.data.contactId,
      parsed.data.reason,
    );
    revalidatePath("/");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return { status: "success", message: "School contact archived and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the contact archive.");
  }
}

export async function createUserAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.users.manage");
  const parsed = userSchema.safeParse({
    email: text(formData, "email"),
    fullName: text(formData, "fullName"),
  });
  if (!parsed.success) return firstIssue(parsed.error);

  let userId: string;
  try {
    userId = (await (await getAdminApi()).createUser(parsed.data)).id;
  } catch (error) {
    return apiFailure(error, "The API did not confirm user creation.");
  }
  revalidatePath("/users");
  redirect(`/users/${userId}`);
}

export async function changeUserStatusAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.users.manage");
  const parsed = z.object({
    userId: uuid,
    operation: z.enum(["suspend", "reactivate"]),
    reason,
    confirmed: z.literal(true, { error: "Confirm the account status change." }),
  }).safeParse({
    userId: text(formData, "userId"),
    operation: text(formData, "operation"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    const api = await getAdminApi();
    if (parsed.data.operation === "suspend") {
      await api.suspendUser(parsed.data.userId, parsed.data.reason);
    } else {
      await api.reactivateUser(parsed.data.userId, parsed.data.reason);
    }
    revalidatePath("/users");
    revalidatePath(`/users/${parsed.data.userId}`);
    return { status: "success", message: `User ${parsed.data.operation} operation completed and audited.` };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the account status change.");
  }
}

export async function createMembershipAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.users.manage");
  const parsed = membershipSchema.safeParse({
    schoolId: text(formData, "schoolId"),
    userId: text(formData, "userId"),
    status: text(formData, "status"),
    title: text(formData, "title"),
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).createMembership(parsed.data.schoolId, {
      userId: parsed.data.userId,
      status: parsed.data.status,
      title: parsed.data.title,
    });
    revalidatePath("/users");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    revalidatePath(`/users/${parsed.data.userId}`);
    return { status: "success", message: "Membership created and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm membership creation.");
  }
}

export async function changeMembershipStatusAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.users.manage");
  const parsed = z.object({
    schoolId: uuid,
    membershipId: uuid,
    userId: uuid,
    status: z.enum(["active", "suspended", "revoked"]),
    reason,
    confirmed: z.literal(true, { error: "Confirm the membership change." }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    membershipId: text(formData, "membershipId"),
    userId: text(formData, "userId"),
    status: text(formData, "status"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).updateMembershipStatus(
      parsed.data.schoolId,
      parsed.data.membershipId,
      parsed.data.status as MembershipStatus,
      parsed.data.reason,
    );
    revalidatePath("/users");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    revalidatePath(`/users/${parsed.data.userId}`);
    return { status: "success", message: "Membership status saved and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the membership change.");
  }
}

export async function createInvitationAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.users.manage");
  const parsed = invitationSchema.safeParse({
    schoolId: text(formData, "schoolId"),
    email: text(formData, "email"),
    fullName: text(formData, "fullName"),
    roleCode: text(formData, "roleCode"),
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).createInvitation(parsed.data.schoolId, parsed.data);
    revalidatePath("/");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return { status: "success", message: "Invitation created; delivery was queued and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm invitation creation.");
  }
}

async function invitationOperation(
  operation: "resend" | "revoke",
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.users.manage");
  const parsed = z.object({
    schoolId: uuid,
    invitationId: uuid,
    reason,
    confirmed: z.literal(true, { error: `Confirm the invitation ${operation}.` }),
  }).safeParse({
    schoolId: text(formData, "schoolId"),
    invitationId: text(formData, "invitationId"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    const api = await getAdminApi();
    if (operation === "resend") {
      await api.resendInvitation(parsed.data.schoolId, parsed.data.invitationId, parsed.data.reason);
    } else {
      await api.revokeInvitation(parsed.data.schoolId, parsed.data.invitationId, parsed.data.reason);
    }
    revalidatePath("/");
    revalidatePath(`/schools/${parsed.data.schoolId}`);
    return {
      status: "success",
      message: operation === "resend"
        ? "Invitation resend was queued and audited."
        : "Invitation revoked and audited.",
    };
  } catch (error) {
    return apiFailure(error, `The API did not confirm the invitation ${operation}.`);
  }
}

export async function resendInvitationAction(
  _previousState: ActionState,
  formData: FormData,
) {
  return invitationOperation("resend", formData);
}

export async function revokeInvitationAction(
  _previousState: ActionState,
  formData: FormData,
) {
  return invitationOperation("revoke", formData);
}

export async function assignRoleAssignment(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.roles.assign");
  const parsed = roleAssignmentSchema.safeParse({
    membershipScope: text(formData, "membershipScope"),
    roleCode: text(formData, "roleCode"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  const separator = parsed.data.membershipScope.lastIndexOf("|");
  const userId = parsed.data.membershipScope.slice(0, separator);
  const scope = parsed.data.membershipScope.slice(separator + 1);
  if (separator < 1 || !uuid.safeParse(userId).success || (scope !== "platform" && !uuid.safeParse(scope).success)) {
    return { status: "error", message: "Choose a valid person and scope." };
  }

  try {
    await (await getAdminApi()).assignRole({
      userId,
      roleCode: parsed.data.roleCode,
      schoolId: scope === "platform" ? null : scope,
      reason: parsed.data.reason,
    });
    revalidatePath("/access");
    revalidatePath("/users");
    revalidatePath(`/users/${userId}`);
    return { status: "success", message: "Role assignment recorded and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the role assignment.");
  }
}

export async function revokeRoleAssignmentAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.roles.assign");
  const parsed = z.object({
    assignmentId: uuid,
    userId: uuid,
    reason,
    confirmed: z.literal(true, { error: "Confirm the role revocation." }),
  }).safeParse({
    assignmentId: text(formData, "assignmentId"),
    userId: text(formData, "userId"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).revokeRole(parsed.data.assignmentId, parsed.data.reason);
    revalidatePath("/access");
    revalidatePath("/users");
    revalidatePath(`/users/${parsed.data.userId}`);
    return { status: "success", message: "Role assignment revoked and audited." };
  } catch (error) {
    return apiFailure(error, "The API did not confirm the role revocation.");
  }
}

export async function requeueDeadLetterAction(
  _previousState: ActionState,
  formData: FormData,
): Promise<ActionState> {
  await requirePermission("platform.jobs.manage");
  const parsed = z.object({
    deadLetterId: uuid,
    reason,
    confirmed: z.literal(true, {
      error: "Confirm that this failed delivery is safe to requeue.",
    }),
  }).safeParse({
    deadLetterId: text(formData, "deadLetterId"),
    reason: text(formData, "reason"),
    confirmed: formData.get("confirmed") === "on",
  });
  if (!parsed.success) return firstIssue(parsed.error);

  try {
    await (await getAdminApi()).requeueDeadLetter(
      parsed.data.deadLetterId,
      parsed.data.reason,
    );
    revalidatePath("/operations");
    revalidatePath("/audit");
  } catch (error) {
    return apiFailure(error, "The API did not confirm the dead-letter requeue.");
  }
  redirect("/operations?requeue=success");
}
