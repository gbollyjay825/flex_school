import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import { AdminApiError } from "@/lib/api/client";

const mocks = vi.hoisted(() => ({
  getAdminApi: vi.fn(),
  requirePermission: vi.fn(),
  revalidatePath: vi.fn(),
  redirect: vi.fn(),
}));

vi.mock("@/lib/api", () => ({ getAdminApi: mocks.getAdminApi }));
vi.mock("@/lib/auth/session", () => ({ requirePermission: mocks.requirePermission }));
vi.mock("next/cache", () => ({ revalidatePath: mocks.revalidatePath }));
vi.mock("next/navigation", () => ({ redirect: mocks.redirect }));

import {
  archiveSchoolContactAction,
  assignRoleAssignment,
  changeSchoolStatusAction,
  changeUserStatusAction,
  createSchoolContactAction,
  linkSchoolPaymentAccountAction,
  requeueDeadLetterAction,
  setPrimarySchoolContactAction,
  type ActionState,
  updateSchoolContactAction,
} from "./actions";

const idle: ActionState = { status: "idle", message: "" };

beforeEach(() => {
  mocks.getAdminApi.mockReset();
  mocks.requirePermission.mockReset();
  mocks.revalidatePath.mockReset();
  mocks.redirect.mockReset();
  mocks.requirePermission.mockResolvedValue({});
});

describe("admin server actions", () => {
  it("reauthorizes and sends an exact scoped role assignment with a reason", async () => {
    const assignRole = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({ assignRole });
    const form = new FormData();
    form.set("membershipScope", "ec790cd5-95e8-4cf4-b83c-6467e393bb8e|9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("roleCode", "bursar");
    form.set("reason", "Approved access review AR-1042");
    form.set("confirmed", "on");

    const result = await assignRoleAssignment(idle, form);

    expect(mocks.requirePermission).toHaveBeenCalledWith("platform.roles.assign");
    expect(assignRole).toHaveBeenCalledWith({
      userId: "ec790cd5-95e8-4cf4-b83c-6467e393bb8e",
      roleCode: "bursar",
      schoolId: "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3",
      reason: "Approved access review AR-1042",
    });
    expect(result).toEqual({
      status: "success",
      message: "Role assignment recorded and audited.",
    });
  });

  it("does not invoke a mutation when explicit confirmation is absent", async () => {
    const assignRole = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({ assignRole });
    const form = new FormData();
    form.set("membershipScope", "ec790cd5-95e8-4cf4-b83c-6467e393bb8e|platform");
    form.set("roleCode", "support_admin");
    form.set("reason", "Approved support rotation");

    const result = await assignRoleAssignment(idle, form);

    expect(assignRole).not.toHaveBeenCalled();
    expect(result).toMatchObject({ status: "error", message: "Confirm the role assignment." });
  });

  it("surfaces final-super-admin protection and its request ID", async () => {
    const suspendUser = vi.fn().mockRejectedValue(new AdminApiError(
      409,
      "final_super_admin",
      "The final administrator cannot be suspended.",
      "75f99c41-ab2c-41f1-9e88-174bce40ff18",
      {},
    ));
    mocks.getAdminApi.mockResolvedValue({ suspendUser });
    const form = new FormData();
    form.set("userId", "ec790cd5-95e8-4cf4-b83c-6467e393bb8e");
    form.set("operation", "suspend");
    form.set("reason", "Approved access removal");
    form.set("confirmed", "on");

    const result = await changeUserStatusAction(idle, form);

    expect(mocks.requirePermission).toHaveBeenCalledWith("platform.users.manage");
    expect(result).toEqual({
      status: "error",
      message: "This change would remove the final active platform super administrator.",
      requestId: "75f99c41-ab2c-41f1-9e88-174bce40ff18",
    });
  });

  it("fails closed when payment-account readiness is not authoritatively reported", async () => {
    const activateSchool = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({
      getSchool: vi.fn().mockResolvedValue({ paymentAccountReady: null }),
      activateSchool,
    });
    const form = new FormData();
    form.set("schoolId", "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("operation", "activate");
    form.set("reason", "Approved onboarding completion");
    form.set("confirmed", "on");

    const result = await changeSchoolStatusAction(idle, form);

    expect(activateSchool).not.toHaveBeenCalled();
    expect(result).toEqual({
      status: "error",
      message: "Verified payment-account readiness is required before this lifecycle change.",
    });
  });

  it("verifies a Paystack account server-side with confirmation, reason, and idempotency", async () => {
    const linkSchoolPaymentAccount = vi.fn().mockResolvedValue({
      paymentAccountReady: true,
    });
    mocks.getAdminApi.mockResolvedValue({ linkSchoolPaymentAccount });
    const form = new FormData();
    form.set("schoolId", "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("subaccountCode", "ACCT_A1B2C3D4");
    form.set("reason", "Verified against the signed school mandate");
    form.set("confirmed", "on");

    const result = await linkSchoolPaymentAccountAction(idle, form);

    expect(mocks.requirePermission).toHaveBeenCalledWith("platform.schools.manage");
    expect(linkSchoolPaymentAccount).toHaveBeenCalledWith(
      "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3",
      "ACCT_A1B2C3D4",
      "Verified against the signed school mandate",
      expect.stringMatching(/^[0-9a-f-]{36}$/),
    );
    expect(result).toEqual({
      status: "success",
      message: "Paystack payment account verified, linked, and audited.",
    });
  });

  it("creates a normalized contact through the live school-contact API boundary", async () => {
    const createSchoolContact = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({ createSchoolContact });
    const form = new FormData();
    form.set("schoolId", "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("name", "  Ada Obi  ");
    form.set("email", "ada@example.com");
    form.set("phone", "0801 234 5678");
    form.set("jobTitle", "  Head Teacher ");
    form.set("reason", "Approved onboarding contact");
    form.set("isPrimary", "on");
    form.set("confirmed", "on");

    const result = await createSchoolContactAction(idle, form);

    expect(mocks.requirePermission).toHaveBeenCalledWith("platform.schools.manage");
    expect(createSchoolContact).toHaveBeenCalledWith(
      "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3",
      {
        name: "Ada Obi",
        email: "ada@example.com",
        phone: "0801 234 5678",
        jobTitle: "Head Teacher",
        isPrimary: true,
        reason: "Approved onboarding contact",
      },
    );
    expect(result).toEqual({
      status: "success",
      message: "School contact created and audited.",
    });
  });

  it("requires reviewed confirmation and an audit reason before requeueing", async () => {
    const requeueDeadLetter = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({ requeueDeadLetter });
    const form = new FormData();
    form.set("deadLetterId", "c810eb40-c070-4605-9948-e0262a8fdcdb");
    form.set("reason", "Provider recovery was verified");

    const denied = await requeueDeadLetterAction(idle, form);

    expect(mocks.requirePermission).toHaveBeenCalledWith("platform.jobs.manage");
    expect(requeueDeadLetter).not.toHaveBeenCalled();
    expect(denied).toMatchObject({
      status: "error",
      message: "Confirm that this failed delivery is safe to requeue.",
    });

    form.set("confirmed", "on");
    mocks.redirect.mockImplementationOnce((location: string) => {
      throw { location };
    });

    await expect(requeueDeadLetterAction(idle, form)).rejects.toEqual({
      location: "/operations?requeue=success",
    });
    expect(requeueDeadLetter).toHaveBeenCalledWith(
      "c810eb40-c070-4605-9948-e0262a8fdcdb",
      "Provider recovery was verified",
    );
    expect(mocks.revalidatePath).toHaveBeenCalledWith("/operations");
    expect(mocks.revalidatePath).toHaveBeenCalledWith("/audit");
    expect(mocks.redirect).toHaveBeenCalledWith("/operations?requeue=success");
  });

  it("edits contact fields with a required audit reason", async () => {
    const updateSchoolContact = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({ updateSchoolContact });
    const form = new FormData();
    form.set("schoolId", "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("contactId", "ec790cd5-95e8-4cf4-b83c-6467e393bb8e");
    form.set("name", "Ada Obi");
    form.set("email", "owner@example.com");
    form.set("phone", "+2348012345678");
    form.set("jobTitle", "School owner");
    form.set("reason", "Verified against the signed school record");

    const result = await updateSchoolContactAction(idle, form);

    expect(updateSchoolContact).toHaveBeenCalledWith(
      "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3",
      "ec790cd5-95e8-4cf4-b83c-6467e393bb8e",
      {
        name: "Ada Obi",
        email: "owner@example.com",
        phone: "+2348012345678",
        jobTitle: "School owner",
        reason: "Verified against the signed school record",
      },
    );
    expect(result.status).toBe("success");
  });

  it("requires confirmation before replacing the primary contact", async () => {
    const updateSchoolContact = vi.fn().mockResolvedValue({});
    mocks.getAdminApi.mockResolvedValue({ updateSchoolContact });
    const form = new FormData();
    form.set("schoolId", "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("contactId", "ec790cd5-95e8-4cf4-b83c-6467e393bb8e");
    form.set("reason", "Ownership contact changed");

    const result = await setPrimarySchoolContactAction(idle, form);

    expect(updateSchoolContact).not.toHaveBeenCalled();
    expect(result).toEqual({
      status: "error",
      message: "Confirm the primary-contact change.",
    });
  });

  it("archives instead of deleting a contact and preserves the API request ID on failure", async () => {
    const archiveSchoolContact = vi.fn().mockRejectedValue(new AdminApiError(
      409,
      "school_contact_archived",
      "The contact is already archived.",
      "8a8715ec-f162-4aee-9909-c821559f84db",
      {},
    ));
    mocks.getAdminApi.mockResolvedValue({ archiveSchoolContact });
    const form = new FormData();
    form.set("schoolId", "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3");
    form.set("contactId", "ec790cd5-95e8-4cf4-b83c-6467e393bb8e");
    form.set("reason", "Contact left the school");
    form.set("confirmed", "on");

    const result = await archiveSchoolContactAction(idle, form);

    expect(archiveSchoolContact).toHaveBeenCalledWith(
      "9c8fa4d1-e1c9-4ceb-9671-ced2ed0fe0b3",
      "ec790cd5-95e8-4cf4-b83c-6467e393bb8e",
      "Contact left the school",
    );
    expect(result).toEqual({
      status: "error",
      message: "The contact is already archived. Refresh the record before retrying.",
      requestId: "8a8715ec-f162-4aee-9909-c821559f84db",
    });
  });
});
