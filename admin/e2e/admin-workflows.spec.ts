import {
  expect,
  test,
  type APIRequestContext,
} from "@playwright/test";
import { ADMIN_E2E_ROLES } from "../src/lib/auth/e2e-contract";
import {
  apiAuthHeaders,
  apiBaseUrl,
  seededSchoolId,
} from "./support";

const seededOwnerId = "00000000-0000-4000-8000-000000000001";
const seededOwnerEmail = "portal.e2e@example.invalid";

type ApiCollection = {
  items: Array<Record<string, unknown>>;
  next_cursor: string | null;
  has_more: boolean;
};

async function getApiCollection(
  request: APIRequestContext,
  path: string,
): Promise<Array<Record<string, unknown>>> {
  const response = await request.get(`${apiBaseUrl}${path}`, {
    headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin),
  });
  expect(response.status(), await response.text()).toBe(200);
  expect(response.headers()["x-request-id"]).toBeTruthy();
  return ((await response.json()) as ApiCollection).items;
}

test("super-admin creates and edits a school with a directly verified Django outcome", async ({
  page,
  request,
}, testInfo) => {
  const suffix = `${Date.now().toString(36)}-${testInfo.retry}`;
  const schoolName = `Admin E2E School ${suffix}`;
  const slug = `admin-e2e-school-${suffix}`;
  const updatedCity = `Ikeja ${suffix}`;

  await page.goto("/schools/new");
  await expect(page.getByText("Admin E2E Super", { exact: true })).toBeVisible();
  await page.getByLabel("School name").fill(schoolName);
  await page.getByLabel("URL slug").fill(slug);
  await page.getByLabel("Legal name").fill(`${schoolName} Limited`);
  await page.getByLabel("Contact email").fill(`admin-e2e-${suffix}@qa.flexschools.ng`);
  await page.getByLabel("City").fill("Lagos");
  await page.getByLabel("State").fill("Lagos");
  await page.getByLabel("Plan code").fill("standard");
  await page.getByRole("button", { name: "Create school" }).click();

  await page.waitForURL(/\/schools\/[0-9a-f-]{36}$/);
  const schoolId = new URL(page.url()).pathname.split("/").at(-1)!;
  await expect(page.getByRole("heading", { level: 1, name: schoolName })).toBeVisible();

  const firstContactName = `Primary Contact ${suffix}`;
  const secondContactName = `Operations Contact ${suffix}`;
  await page.locator("summary").filter({ hasText: "Create contact" }).click();
  const createContactForm = page.locator("form").filter({
    has: page.getByRole("button", { name: "Create contact" }),
  });
  await createContactForm.getByLabel("Full name").fill(firstContactName);
  await createContactForm.getByLabel("Job title").fill("School owner");
  await createContactForm.getByLabel("Email").fill(`primary-${suffix}@qa.flexschools.ng`);
  await createContactForm.getByLabel("Audit reason").fill("Verified during school onboarding");
  await createContactForm.getByLabel(/Make this the primary contact/).check();
  await createContactForm.getByLabel(/authorized for the school/).check();
  await createContactForm.getByRole("button", { name: "Create contact" }).click();
  await expect(page.getByText("School contact created and audited.")).toBeVisible();

  await createContactForm.getByLabel("Full name").fill(secondContactName);
  await createContactForm.getByLabel("Job title").fill("Operations lead");
  await createContactForm.getByLabel("Email").fill(`operations-${suffix}@qa.flexschools.ng`);
  await createContactForm.getByLabel("Audit reason").fill("Verified operations contact");
  await createContactForm.getByLabel(/Make this the primary contact/).uncheck();
  await createContactForm.getByLabel(/authorized for the school/).check();
  await createContactForm.getByRole("button", { name: "Create contact" }).click();
  await expect(page.getByText(secondContactName, { exact: true })).toBeVisible();

  let secondContactRow = page.locator("article").filter({ hasText: secondContactName });
  await secondContactRow.getByText("Manage", { exact: true }).click();
  const editContactForm = secondContactRow.locator("form").filter({
    hasText: "Save contact",
  });
  await editContactForm.getByLabel("Job title").fill("Head of operations");
  await editContactForm.getByLabel("Audit reason").fill("Verified updated job title");
  await editContactForm.getByRole("button", { name: "Save contact" }).click();
  await expect(page.getByText("School contact updated and audited.")).toBeVisible();

  secondContactRow = page.locator("article").filter({ hasText: secondContactName });
  const primaryContactForm = secondContactRow.locator("form").filter({
    hasText: "Set as primary",
  });
  await primaryContactForm.getByLabel("Audit reason").fill("Operations lead now owns school contact");
  await primaryContactForm.getByLabel(/Replace the current primary contact/).check();
  await primaryContactForm.getByRole("button", { name: "Set as primary" }).click();
  await expect(
    page.locator("article").filter({ hasText: secondContactName })
      .getByText("Primary contact", { exact: true }),
  ).toBeVisible();

  const firstContactRow = page.locator("article").filter({ hasText: firstContactName });
  await firstContactRow.getByText("Manage", { exact: true }).click();
  const archiveContactForm = firstContactRow.locator("form").filter({
    hasText: "Archive contact",
  });
  await archiveContactForm.getByLabel("Archive reason").fill("Contact superseded after onboarding");
  await archiveContactForm.getByLabel(/Archive this contact/).check();
  await archiveContactForm.getByRole("button", { name: "Archive contact" }).click();
  await expect(
    page.locator("article").filter({ hasText: firstContactName })
      .getByText("archived", { exact: true }),
  ).toBeVisible();

  const contactsResponse = await request.get(
    `${apiBaseUrl}/schools/${schoolId}/contacts?include_archived=true&page_size=20`,
    { headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin) },
  );
  expect(contactsResponse.status()).toBe(200);
  expect(contactsResponse.headers()["x-request-id"]).toBeTruthy();
  const contactPayload = await contactsResponse.json() as {
    items: Array<{
      name: string;
      job_title: string;
      is_primary: boolean;
      is_archived: boolean;
    }>;
  };
  expect(contactPayload.items.find((contact) => contact.name === secondContactName))
    .toMatchObject({
      job_title: "Head of operations",
      is_primary: true,
      is_archived: false,
    });
  expect(contactPayload.items.find((contact) => contact.name === firstContactName))
    .toMatchObject({
      is_primary: false,
      is_archived: true,
    });

  await page.getByText("Edit school profile", { exact: true }).click();
  await page.getByLabel("City").fill(updatedCity);
  await page.getByRole("button", { name: "Save school profile" }).click();
  await expect(page.getByText("School profile saved and audited.")).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: schoolName })).toBeVisible();
  await page.getByText("Edit school profile", { exact: true }).click();
  await expect(page.getByLabel("City")).toHaveValue(updatedCity);

  const response = await request.get(`${apiBaseUrl}/schools/${schoolId}`, {
    headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin),
  });
  expect(response.status()).toBe(200);
  expect(response.headers()["x-request-id"]).toBeTruthy();
  await expect(response.json()).resolves.toMatchObject({
    id: schoolId,
    name: schoolName,
    slug,
    city: updatedCity,
    state: "Lagos",
    status: "draft",
  });
});

test("super-admin persists membership lifecycle and audited scoped role revocation", async ({
  page,
  request,
}, testInfo) => {
  const suffix = `${Date.now().toString(36)}-${testInfo.retry}`;
  const userName = `Lifecycle User ${suffix}`;
  const userEmail = `lifecycle-${suffix}@qa.flexschools.ng`;
  const membershipTitle = `Operations ${suffix}`;
  const suspendReason = `E2E suspend membership ${suffix}`;
  const reactivateReason = `E2E reactivate membership ${suffix}`;
  const assignmentReason = `Approved access review ${suffix}`;
  const revocationReason = `Access review closed ${suffix}`;

  await page.goto("/users/new");
  await page.getByLabel("Full name").fill(userName);
  await page.getByLabel("Email").fill(userEmail);
  await page.getByRole("button", { name: "Create invited user" }).click();
  await page.waitForURL(/\/users\/[0-9a-f-]{36}$/);
  const userId = new URL(page.url()).pathname.split("/").at(-1)!;
  await expect(page.getByRole("heading", { level: 1, name: userName })).toBeVisible();

  const userResponse = await request.get(`${apiBaseUrl}/users/${userId}`, {
    headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin),
  });
  expect(userResponse.status()).toBe(200);
  expect(userResponse.headers()["x-request-id"]).toBeTruthy();
  await expect(userResponse.json()).resolves.toMatchObject({
    id: userId,
    email: userEmail,
    full_name: userName,
    status: "invited",
  });

  await page.goto(
    `/schools/${seededSchoolId}?member_q=${encodeURIComponent(userEmail)}`,
  );
  const createMembershipForm = page.locator("form").filter({
    has: page.getByRole("button", { name: "Create membership" }),
  });
  await createMembershipForm.locator('select[name="userId"]').selectOption(userId);
  await createMembershipForm.getByLabel("Initial status").selectOption("active");
  await createMembershipForm.getByLabel("Title").fill(membershipTitle);
  await createMembershipForm
    .getByRole("button", { name: "Create membership" })
    .click();

  let membership: Record<string, unknown> | undefined;
  await expect
    .poll(async () => {
      const items = await getApiCollection(
        request,
        `/schools/${seededSchoolId}/memberships?page_size=100`,
      );
      membership = items.find(
        (item) =>
          (item.user as Record<string, unknown> | undefined)?.id === userId,
      );
      return membership?.status;
    })
    .toBe("active");
  const membershipId = String(membership?.id);
  expect(membership).toMatchObject({
    id: membershipId,
    status: "active",
    title: membershipTitle,
  });
  expect(membership?.activated_at).toBeTruthy();

  await page.goto(`/users/${userId}`);
  let membershipCard = page
    .locator("article.membershipCard")
    .filter({ hasText: "Greenfield Model College" });
  await membershipCard.getByText("Change membership", { exact: true }).click();
  let membershipForm = membershipCard.locator("form").filter({
    has: page.getByRole("button", { name: "Save membership" }),
  });
  await membershipForm.getByLabel("New status").selectOption("suspended");
  await membershipForm.getByLabel("Reason").fill(suspendReason);
  await membershipForm.getByLabel(/I confirm this access change/).check();
  await membershipForm.getByRole("button", { name: "Save membership" }).click();

  await expect
    .poll(async () => {
      const items = await getApiCollection(
        request,
        `/schools/${seededSchoolId}/memberships?page_size=100`,
      );
      membership = items.find((item) => item.id === membershipId);
      return membership?.status;
    })
    .toBe("suspended");
  expect(membership).toMatchObject({
    status: "suspended",
    status_reason: suspendReason,
  });
  expect(membership?.suspended_at).toBeTruthy();

  await page.goto(`/users/${userId}`);
  membershipCard = page
    .locator("article.membershipCard")
    .filter({ hasText: "Greenfield Model College" });
  await membershipCard.getByText("Change membership", { exact: true }).click();
  membershipForm = membershipCard.locator("form").filter({
    has: page.getByRole("button", { name: "Save membership" }),
  });
  await membershipForm.getByLabel("New status").selectOption("active");
  await membershipForm.getByLabel("Reason").fill(reactivateReason);
  await membershipForm.getByLabel(/I confirm this access change/).check();
  await membershipForm.getByRole("button", { name: "Save membership" }).click();

  await expect
    .poll(async () => {
      const items = await getApiCollection(
        request,
        `/schools/${seededSchoolId}/memberships?page_size=100`,
      );
      membership = items.find((item) => item.id === membershipId);
      return membership?.status;
    })
    .toBe("active");
  expect(membership).toMatchObject({
    status: "active",
    status_reason: reactivateReason,
  });
  expect(membership?.activated_at).toBeTruthy();
  expect(membership?.suspended_at).toBeNull();

  const membershipCreatedAudit = await getApiCollection(
    request,
    `/admin/audit-logs?school_id=${seededSchoolId}&action=membership.created&q=${membershipId}&page_size=10`,
  );
  expect(membershipCreatedAudit).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        action: "membership.created",
        target_id: membershipId,
        target_type: "membership",
        outcome: "success",
        event_metadata: expect.objectContaining({
          status: "active",
          user_id: userId,
        }),
      }),
    ]),
  );
  const membershipStatusAudit = await getApiCollection(
    request,
    `/admin/audit-logs?school_id=${seededSchoolId}&action=membership.status_changed&q=${membershipId}&page_size=10`,
  );
  expect(membershipStatusAudit).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        action: "membership.status_changed",
        target_id: membershipId,
        event_metadata: {
          from: "active",
          reason: suspendReason,
          to: "suspended",
        },
      }),
      expect.objectContaining({
        action: "membership.status_changed",
        target_id: membershipId,
        event_metadata: {
          from: "suspended",
          reason: reactivateReason,
          to: "active",
        },
      }),
    ]),
  );

  const preexistingAssignments = await getApiCollection(
    request,
    `/admin/role-assignments?school_id=${seededSchoolId}&user_id=${seededOwnerId}&page_size=100`,
  );
  for (const existing of preexistingAssignments) {
    if (
      existing.role_code !== "teacher" ||
      !String(existing.assignment_reason).startsWith("Approved access review ")
    ) {
      continue;
    }
    const cleanup = await request.post(
      `${apiBaseUrl}/admin/role-assignments/${String(existing.id)}/revoke`,
      {
        headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin),
        data: { reason: "E2E cleanup after an interrupted lifecycle test" },
      },
    );
    expect(cleanup.status(), await cleanup.text()).toBe(200);
    expect(cleanup.headers()["x-request-id"]).toBeTruthy();
  }

  await page.goto(`/access?q=${encodeURIComponent(seededOwnerEmail)}`);
  await page
    .getByLabel("Person and scope")
    .selectOption(`${seededOwnerId}|${seededSchoolId}`);
  await page.getByLabel("New role").selectOption("teacher");
  await page.getByLabel("Reason for change").fill(assignmentReason);
  await page
    .getByLabel(/I confirm the selected identity, scope and role/)
    .check();
  await page.getByRole("button", { name: "Record assignment" }).click();

  let assignment: Record<string, unknown> | undefined;
  await expect
    .poll(async () => {
      const items = await getApiCollection(
        request,
        `/admin/role-assignments?school_id=${seededSchoolId}&user_id=${seededOwnerId}&include_revoked=true&page_size=100`,
      );
      assignment = items.find(
        (item) =>
          item.role_code === "teacher" &&
          item.assignment_reason === assignmentReason,
      );
      return assignment ? assignment.revoked_at : "missing";
    })
    .toBeNull();
  const assignmentId = String(assignment?.id);
  expect(assignment).toMatchObject({
    assignment_reason: assignmentReason,
    role_code: "teacher",
    role_scope: "school",
    school_id: seededSchoolId,
    user_id: seededOwnerId,
  });

  await page.goto(`/users/${seededOwnerId}`);
  const assignmentRow = page
    .locator("article.compactRow")
    .filter({ hasText: assignmentReason });
  await assignmentRow.getByText("Revoke", { exact: true }).click();
  const revokeForm = assignmentRow.locator("form").filter({
    has: page.getByRole("button", { name: "Revoke role" }),
  });
  await revokeForm.getByLabel("Reason").fill(revocationReason);
  await revokeForm.getByLabel(/I confirm this role revocation/).check();
  await revokeForm.getByRole("button", { name: "Revoke role" }).click();

  await expect
    .poll(async () => {
      const items = await getApiCollection(
        request,
        `/admin/role-assignments?school_id=${seededSchoolId}&user_id=${seededOwnerId}&include_revoked=true&page_size=100`,
      );
      assignment = items.find((item) => item.id === assignmentId);
      return assignment?.revocation_reason;
    })
    .toBe(revocationReason);
  expect(assignment?.revoked_at).toBeTruthy();
  expect(assignment?.revoked_by_user_id).toBeTruthy();

  const createdRoleAudit = await getApiCollection(
    request,
    `/admin/audit-logs?school_id=${seededSchoolId}&action=role_assignment.created&q=${assignmentId}&page_size=10`,
  );
  expect(createdRoleAudit).toEqual([
    expect.objectContaining({
      action: "role_assignment.created",
      target_id: assignmentId,
      target_type: "role_assignment",
      outcome: "success",
      event_metadata: {
        reason: assignmentReason,
        role_code: "teacher",
        target_user_id: seededOwnerId,
      },
    }),
  ]);
  const revokedRoleAudit = await getApiCollection(
    request,
    `/admin/audit-logs?school_id=${seededSchoolId}&action=role_assignment.revoked&q=${assignmentId}&page_size=10`,
  );
  expect(revokedRoleAudit).toEqual([
    expect.objectContaining({
      action: "role_assignment.revoked",
      target_id: assignmentId,
      target_type: "role_assignment",
      outcome: "success",
      event_metadata: {
        reason: revocationReason,
        role_code: "teacher",
        target_user_id: seededOwnerId,
      },
    }),
  ]);
});
