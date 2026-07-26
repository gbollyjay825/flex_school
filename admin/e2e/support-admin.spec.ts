import { expect, test } from "@playwright/test";
import { ADMIN_E2E_ROLES } from "../src/lib/auth/e2e-contract";
import {
  apiAuthHeaders,
  apiBaseUrl,
  getDjangoJson,
  seededSchoolId,
} from "./support";

test("support-admin remains read-only in the UI and Django API", async ({
  page,
  request,
}) => {
  await page.goto("/schools");
  await expect(page.getByText("Admin E2E Support", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Schools" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Add school" })).toHaveCount(0);

  await page.goto(`/schools/${seededSchoolId}`);
  await expect(page.getByRole("heading", {
    level: 1,
    name: "Greenfield Model College",
  })).toBeVisible();
  await expect(page.getByText("Edit school profile", { exact: true })).toHaveCount(0);
  await expect(page.locator("[aria-label='School management']")).toHaveCount(0);
  await expect(page.getByText("Create contact", { exact: true })).toHaveCount(0);

  await page.goto("/users");
  await expect(page.getByRole("link", { name: "Add user" })).toHaveCount(0);
  await page.goto("/access");
  await expect(page.getByRole("heading", {
    name: "Assignment controls are hidden",
  })).toBeVisible();
  await expect(page.getByRole("button", { name: /record assignment/i })).toHaveCount(0);

  await page.goto("/schools/new");
  await expect(page).toHaveURL(/\/forbidden\?required=platform\.schools\.manage/);
  await expect(page.getByRole("heading", {
    name: "This workspace is outside your role.",
  })).toBeVisible();

  const list = await request.get(`${apiBaseUrl}/schools?page_size=10`, {
    headers: apiAuthHeaders(ADMIN_E2E_ROLES.supportAdmin),
  });
  expect(list.status()).toBe(200);

  const create = await request.post(`${apiBaseUrl}/schools`, {
    headers: apiAuthHeaders(ADMIN_E2E_ROLES.supportAdmin),
    data: {
      name: "Support must not create",
      slug: `support-denied-${Date.now().toString(36)}`,
      country_code: "NG",
      timezone: "Africa/Lagos",
      plan_code: "standard",
    },
  });
  expect(create.status()).toBe(403);
  expect(create.headers()["x-request-id"]).toBeTruthy();
  await expect(create.json()).resolves.toMatchObject({
    error: {
      code: "permission_denied",
      details: { required_permission: "platform.schools.manage" },
    },
  });

  const suspend = await request.post(
    `${apiBaseUrl}/schools/${seededSchoolId}/suspend`,
    {
      headers: apiAuthHeaders(ADMIN_E2E_ROLES.supportAdmin),
      data: { reason: "Support role must remain read-only" },
    },
  );
  expect(suspend.status()).toBe(403);
  expect(suspend.headers()["x-request-id"]).toBeTruthy();
  await expect(suspend.json()).resolves.toMatchObject({
    error: {
      code: "permission_denied",
      details: { required_permission: "platform.schools.manage" },
    },
  });

  const contacts = await request.get(
    `${apiBaseUrl}/schools/${seededSchoolId}/contacts?page_size=10`,
    { headers: apiAuthHeaders(ADMIN_E2E_ROLES.supportAdmin) },
  );
  expect(contacts.status()).toBe(200);
  const createContact = await request.post(
    `${apiBaseUrl}/schools/${seededSchoolId}/contacts`,
    {
      headers: apiAuthHeaders(ADMIN_E2E_ROLES.supportAdmin),
      data: {
        name: "Support must not create",
        email: "support-denied@qa.flexschools.ng",
        reason: "Support role must remain read only",
      },
    },
  );
  expect(createContact.status()).toBe(403);
  expect(createContact.headers()["x-request-id"]).toBeTruthy();
  await expect(createContact.json()).resolves.toMatchObject({
    error: {
      code: "permission_denied",
      details: {
        required_permissions: [
          "platform.schools.manage",
          "school.profile.manage",
        ],
      },
    },
  });

  const { response, payload } = await getDjangoJson<{ status: string }>(
    request,
    `/schools/${seededSchoolId}`,
    ADMIN_E2E_ROLES.supportAdmin,
  );
  expect(response.status()).toBe(200);
  expect(payload.status).toBe("active");
});

test("support-admin can inspect operations but cannot requeue failed work", async ({
  page,
  request,
}) => {
  const seededDeadLetterId = "40000000-0000-4000-8000-000000000002";
  await page.goto("/operations?include_requeued=true");
  await expect(page.getByRole("heading", { level: 1, name: "Operations" })).toBeVisible();
  await expect(
    page.locator('section[aria-labelledby="dead-letters-heading"]')
      .getByText("e2e.operations.failure", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Review and requeue", { exact: true })).toHaveCount(0);

  const denied = await request.post(
    `${apiBaseUrl}/admin/jobs/dead-letters/${seededDeadLetterId}/requeue`,
    {
      headers: apiAuthHeaders(ADMIN_E2E_ROLES.supportAdmin),
      data: { reason: "Support role must remain read only" },
    },
  );
  expect(denied.status()).toBe(403);
  expect(denied.headers()["x-request-id"]).toBeTruthy();
  await expect(denied.json()).resolves.toMatchObject({
    error: {
      code: "permission_denied",
      details: { required_permission: "platform.jobs.manage" },
    },
  });
});
