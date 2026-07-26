import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  redirect: vi.fn((location: string) => {
    throw new Error(`REDIRECT:${location}`);
  }),
  revalidatePath: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({
  revalidatePath: mocks.revalidatePath,
}));
vi.mock("next/navigation", () => ({
  redirect: mocks.redirect,
}));
vi.mock("@/lib/server/portal-api", () => ({
  portalApiRequest: mocks.apiRequest,
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {
    code: string;
    requestId: string;
    status: number;

    constructor(options: {
      code: string;
      message: string;
      requestId: string;
      status: number;
    }) {
      super(options.message);
      this.code = options.code;
      this.requestId = options.requestId;
      this.status = options.status;
    }
  },
}));

import {
  assignSchoolRoleAction,
  changeMembershipStatusAction,
  createInvitationAction,
  revokeInvitationAction,
  revokeSchoolRoleAction,
  updateSchoolProfileAction,
} from "@/app/portal/settings/actions";

const schoolId = "00000000-0000-4000-8000-000000000001";
const membershipId = "00000000-0000-4000-8000-000000000002";
const invitationId = "00000000-0000-4000-8000-000000000003";
const userId = "00000000-0000-4000-8000-000000000004";
const assignmentId = "00000000-0000-4000-8000-000000000005";

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  data.set("mutation_id", "school-admin-stable-mutation");
  data.set("return_to", "/portal/settings?section=memberships");
  for (const [key, value] of Object.entries(values)) data.set(key, value);
  return data;
}

async function expectRedirect(task: Promise<unknown>): Promise<string> {
  await expect(task).rejects.toThrow(/^REDIRECT:/);
  return mocks.redirect.mock.calls.at(-1)?.[0] ?? "";
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
  mocks.apiRequest.mockResolvedValue({});
});

describe("school administration Server Actions", () => {
  it("updates only editable school profile fields through an authorized PATCH", async () => {
    const data = form({
      address: "12 Learning Avenue",
      city: "Lagos",
      contact_email: "ADMIN@EXAMPLE.TEST",
      contact_phone: "+2348012345678",
      country_code: "ng",
      legal_name: "Production Academy Limited",
      name: "Production Academy",
      registration_number: "RC-12345",
      slug: "production-academy",
      state: "Lagos",
      timezone: "Africa/Lagos",
    });
    data.set("status", "active");
    data.set("settlement_readiness", "ready");

    await expectRedirect(updateSchoolProfileAction(data));

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}`,
      expect.objectContaining({
        body: JSON.stringify({
          address: "12 Learning Avenue",
          city: "Lagos",
          contact_email: "admin@example.test",
          contact_phone: "+2348012345678",
          country_code: "NG",
          legal_name: "Production Academy Limited",
          name: "Production Academy",
          registration_number: "RC-12345",
          slug: "production-academy",
          state: "Lagos",
          timezone: "Africa/Lagos",
        }),
        idempotencyKey:
          "school-admin-stable-mutation-school-profile-update",
        method: "PATCH",
        requiredPermission: "school.profile.manage",
      }),
    );
  });

  it("creates invitations from server-validated school role data", async () => {
    await expectRedirect(
      createInvitationAction(
        form({
          email: "NEW.MEMBER@EXAMPLE.TEST",
          full_name: "New Member",
          role_code: "bursar",
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/invitations`,
      expect.objectContaining({
        body: JSON.stringify({
          email: "new.member@example.test",
          full_name: "New Member",
          role_code: "bursar",
        }),
        idempotencyKey:
          "school-admin-stable-mutation-invitation-create",
        requiredPermission: "school.memberships.manage",
      }),
    );
  });

  it("requires explicit confirmation before a membership lifecycle change", async () => {
    const rejected = await expectRedirect(
      changeMembershipStatusAction(
        form({
          confirmation: "YES",
          membership_id: membershipId,
          reason: "Access should be suspended pending review.",
          status: "suspended",
        }),
      ),
    );
    expect(new URL(rejected, "https://portal.invalid").searchParams.get("error"))
      .toBe("Type CHANGE to confirm this action.");
    expect(mocks.apiRequest).not.toHaveBeenCalled();

    await expectRedirect(
      changeMembershipStatusAction(
        form({
          confirmation: "CHANGE",
          membership_id: membershipId,
          reason: "Access should be suspended pending review.",
          status: "suspended",
        }),
      ),
    );
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/memberships/${membershipId}`,
      expect.objectContaining({
        body: JSON.stringify({
          reason: "Access should be suspended pending review.",
          status: "suspended",
        }),
        idempotencyKey:
          `school-admin-stable-mutation-membership-status-${membershipId}`,
        method: "PATCH",
        requiredPermission: "school.memberships.manage",
      }),
    );
  });

  it("captures a reason and confirmation before revoking an invitation", async () => {
    await expectRedirect(
      revokeInvitationAction(
        form({
          confirmation: "REVOKE",
          invitation_id: invitationId,
          reason: "The invitation was sent to the wrong address.",
        }),
      ),
    );
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/invitations/${invitationId}/revoke`,
      expect.objectContaining({
        body: JSON.stringify({
          reason: "The invitation was sent to the wrong address.",
        }),
        requiredPermission: "school.memberships.manage",
      }),
    );
  });

  it("delegates protected role decisions to Django with school scope and reason", async () => {
    await expectRedirect(
      assignSchoolRoleAction(
        form({
          reason: "Approved transfer of school ownership.",
          role_code: "school_owner",
          user_id: userId,
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      "/admin/role-assignments",
      expect.objectContaining({
        body: JSON.stringify({
          reason: "Approved transfer of school ownership.",
          role_code: "school_owner",
          school_id: schoolId,
          user_id: userId,
        }),
        idempotencyKey:
          "school-admin-stable-mutation-role-assignment-create",
        requiredPermission: "school.roles.assign",
      }),
    );
  });

  it("requires confirmation and reauthorization for role revocation", async () => {
    await expectRedirect(
      revokeSchoolRoleAction(
        form({
          assignment_id: assignmentId,
          confirmation: "REVOKE",
          reason: "The staff member changed responsibilities.",
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/admin/role-assignments/${assignmentId}/revoke`,
      expect.objectContaining({
        body: JSON.stringify({
          reason: "The staff member changed responsibilities.",
        }),
        idempotencyKey:
          `school-admin-stable-mutation-role-assignment-revoke-${assignmentId}`,
        requiredPermission: "school.roles.assign",
      }),
    );
  });
});
