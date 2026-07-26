"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type {
  Invitation,
  InvitationCreateRequest,
  Membership,
  PatchedMembershipStatusRequest,
  RoleAssignment,
  RoleAssignmentCreateRequest,
  RoleRevocationRequest,
  School,
  UserReasonRequest,
} from "@/generated/django";
import { DjangoApiError } from "@/lib/server/django-api";
import { portalApiRequest } from "@/lib/server/portal-api";
import { requirePortalContext } from "@/lib/server/portal-context";

const SETTINGS_PATH = "/portal/settings";
const mutationIdPattern = /^[A-Za-z0-9_-]{8,160}$/;
const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const schoolRoleCodes = new Set([
  "school_owner",
  "school_admin",
  "bursar",
  "accountant",
  "teacher",
  "parent",
]);
const membershipStatuses = new Set([
  "active",
  "suspended",
  "revoked",
]);

function field(formData: FormData, name: string, maxLength = 500): string {
  const value = formData.get(name);
  if (typeof value !== "string") return "";
  return value.trim().slice(0, maxLength);
}

function requiredField(
  formData: FormData,
  name: string,
  maxLength = 500,
): string {
  const value = field(formData, name, maxLength);
  if (!value) {
    throw new Error(`${name.replaceAll("_", " ")} is required.`);
  }
  return value;
}

function uuidField(formData: FormData, name: string): string {
  const value = requiredField(formData, name, 36);
  if (!uuidPattern.test(value)) {
    throw new Error(`${name.replaceAll("_", " ")} must be a valid ID.`);
  }
  return value;
}

function reasonField(formData: FormData): string {
  const value = requiredField(formData, "reason", 1_000);
  if (value.length < 5) {
    throw new Error("reason must contain at least five characters.");
  }
  return value;
}

function requireConfirmation(formData: FormData, expected: string): void {
  if (field(formData, "confirmation", 32).toUpperCase() !== expected) {
    throw new Error(`Type ${expected} to confirm this action.`);
  }
}

function mutationKey(formData: FormData, suffix: string): string {
  const mutationId = requiredField(formData, "mutation_id", 160);
  if (!mutationIdPattern.test(mutationId)) {
    throw new Error("A valid mutation ID is required.");
  }
  return `${mutationId}-${suffix}`.slice(0, 200);
}

function retryMutationId(
  formData: FormData,
  error: unknown,
): Record<string, string> | undefined {
  const supplied = field(formData, "mutation_id", 160);
  if (!mutationIdPattern.test(supplied) || !(error instanceof DjangoApiError)) {
    return undefined;
  }
  const outcomeIsUncertain =
    error.status >= 500 ||
    [
      "api_unavailable",
      "idempotency_request_in_progress",
      "invalid_api_response",
    ].includes(error.code);
  return outcomeIsUncertain ? { retry_mutation_id: supplied } : undefined;
}

function returnPath(formData: FormData): string {
  const candidate = field(formData, "return_to", 1_500) || SETTINGS_PATH;
  try {
    const url = new URL(candidate, "https://portal.flexschools.invalid");
    if (
      url.origin !== "https://portal.flexschools.invalid" ||
      url.pathname !== SETTINGS_PATH
    ) {
      return SETTINGS_PATH;
    }
    url.searchParams.delete("error");
    url.searchParams.delete("notice");
    url.searchParams.delete("request_id");
    url.searchParams.delete("retry_mutation_id");
    return `${url.pathname}${url.search}`;
  } catch {
    return SETTINGS_PATH;
  }
}

function resultLocation(
  returnTo: string,
  result: { error?: string; notice?: string; requestId?: string },
  extras?: Record<string, string>,
): string {
  const url = new URL(returnTo, "https://portal.flexschools.invalid");
  if (result.error) url.searchParams.set("error", result.error.slice(0, 500));
  if (result.notice) url.searchParams.set("notice", result.notice);
  if (result.requestId) url.searchParams.set("request_id", result.requestId);
  for (const [key, value] of Object.entries(extras ?? {})) {
    url.searchParams.set(key, value);
  }
  return `${url.pathname}${url.search}`;
}

async function settingsMutation<T>(
  path: `/${string}`,
  options: {
    body: unknown;
    idempotencyKey: string;
    method?: "PATCH" | "POST";
    permission: string;
  },
): Promise<T> {
  return portalApiRequest<T>(path, {
    body: JSON.stringify(options.body),
    idempotencyKey: options.idempotencyKey,
    method: options.method ?? "POST",
    requiredPermission: options.permission,
  });
}

async function schoolSettingsMutation<T>(
  suffix: `/${string}` | "",
  options: {
    body: unknown;
    idempotencyKey: string;
    method?: "PATCH" | "POST";
    permission: string;
  },
): Promise<T> {
  const context = await requirePortalContext();
  return settingsMutation<T>(
    `/schools/${context.activeMembership.school.id}${suffix}`,
    options,
  );
}

async function completeMutation(
  formData: FormData,
  options: {
    notice: string;
    task: () => Promise<unknown>;
  },
): Promise<never> {
  const returnTo = returnPath(formData);
  let result: { error?: string; notice?: string; requestId?: string };
  let extras: Record<string, string> | undefined;
  try {
    await options.task();
    result = { notice: options.notice };
  } catch (error) {
    result = {
      error:
        error instanceof Error
          ? error.message
          : "The requested school administration action could not be completed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
    extras = retryMutationId(formData, error);
  }
  revalidatePath(SETTINGS_PATH);
  revalidatePath("/portal");
  redirect(resultLocation(returnTo, result, extras));
}

export async function updateSchoolProfileAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "School profile updated.",
    task: () => {
      const countryCode = requiredField(
        formData,
        "country_code",
        2,
      ).toUpperCase();
      if (!/^[A-Z]{2}$/.test(countryCode)) {
        throw new Error("country code must be a two-letter ISO code.");
      }
      return schoolSettingsMutation<School>("", {
        body: {
          address: field(formData, "address", 5_000),
          city: field(formData, "city", 120),
          contact_email: field(formData, "contact_email", 320).toLowerCase(),
          contact_phone: field(formData, "contact_phone", 32),
          country_code: countryCode,
          legal_name: field(formData, "legal_name", 255),
          name: requiredField(formData, "name", 200),
          registration_number: field(
            formData,
            "registration_number",
            100,
          ),
          slug: requiredField(formData, "slug", 120).toLowerCase(),
          state: field(formData, "state", 120),
          timezone: requiredField(formData, "timezone", 64),
        },
        idempotencyKey: mutationKey(formData, "school-profile-update"),
        method: "PATCH",
        permission: "school.profile.manage",
      });
    },
  });
}

export async function createInvitationAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Invitation created and delivery requested.",
    task: () => {
      const roleCode = requiredField(formData, "role_code", 64);
      if (!schoolRoleCodes.has(roleCode)) {
        throw new Error("role code is not a school-scoped role.");
      }
      const body: InvitationCreateRequest = {
        email: requiredField(formData, "email", 320).toLowerCase(),
        full_name: requiredField(formData, "full_name", 200),
        role_code: roleCode as InvitationCreateRequest["role_code"],
      };
      return schoolSettingsMutation<Invitation>("/invitations", {
        body,
        idempotencyKey: mutationKey(formData, "invitation-create"),
        permission: "school.memberships.manage",
      });
    },
  });
}

export async function resendInvitationAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Invitation resend requested.",
    task: () => {
      const invitationId = uuidField(formData, "invitation_id");
      const body: UserReasonRequest = { reason: reasonField(formData) };
      return schoolSettingsMutation<Invitation>(
        `/invitations/${invitationId}/resend`,
        {
          body,
          idempotencyKey: mutationKey(
            formData,
            `invitation-resend-${invitationId}`,
          ),
          permission: "school.memberships.manage",
        },
      );
    },
  });
}

export async function revokeInvitationAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Invitation revoked.",
    task: () => {
      requireConfirmation(formData, "REVOKE");
      const invitationId = uuidField(formData, "invitation_id");
      const body: UserReasonRequest = { reason: reasonField(formData) };
      return schoolSettingsMutation<Invitation>(
        `/invitations/${invitationId}/revoke`,
        {
          body,
          idempotencyKey: mutationKey(
            formData,
            `invitation-revoke-${invitationId}`,
          ),
          permission: "school.memberships.manage",
        },
      );
    },
  });
}

export async function changeMembershipStatusAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Membership status updated.",
    task: () => {
      requireConfirmation(formData, "CHANGE");
      const membershipId = uuidField(formData, "membership_id");
      const status = requiredField(formData, "status", 20);
      if (!membershipStatuses.has(status)) {
        throw new Error("membership status is invalid.");
      }
      const body: PatchedMembershipStatusRequest = {
        reason: reasonField(formData),
        status: status as NonNullable<
          PatchedMembershipStatusRequest["status"]
        >,
      };
      return schoolSettingsMutation<Membership>(
        `/memberships/${membershipId}`,
        {
          body,
          idempotencyKey: mutationKey(
            formData,
            `membership-status-${membershipId}`,
          ),
          method: "PATCH",
          permission: "school.memberships.manage",
        },
      );
    },
  });
}

export async function assignSchoolRoleAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "School role assigned.",
    task: async () => {
      const context = await requirePortalContext();
      const roleCode = requiredField(formData, "role_code", 64);
      if (!schoolRoleCodes.has(roleCode)) {
        throw new Error("role code is not a school-scoped role.");
      }
      const body: RoleAssignmentCreateRequest = {
        reason: reasonField(formData),
        role_code: roleCode as RoleAssignmentCreateRequest["role_code"],
        school_id: context.activeMembership.school.id,
        user_id: uuidField(formData, "user_id"),
      };
      return settingsMutation<RoleAssignment>("/admin/role-assignments", {
        body,
        idempotencyKey: mutationKey(formData, "role-assignment-create"),
        permission: "school.roles.assign",
      });
    },
  });
}

export async function revokeSchoolRoleAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "School role revoked.",
    task: () => {
      requireConfirmation(formData, "REVOKE");
      const assignmentId = uuidField(formData, "assignment_id");
      const body: RoleRevocationRequest = { reason: reasonField(formData) };
      return settingsMutation<RoleAssignment>(
        `/admin/role-assignments/${assignmentId}/revoke`,
        {
          body,
          idempotencyKey: mutationKey(
            formData,
            `role-assignment-revoke-${assignmentId}`,
          ),
          permission: "school.roles.assign",
        },
      );
    },
  });
}
