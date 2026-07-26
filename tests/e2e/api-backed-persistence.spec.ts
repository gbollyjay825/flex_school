import { expect, test } from "@playwright/test";

import {
  apiUrl,
  expectJsonOk,
  openPortalRoute,
  ownerApiHeaders,
  readOnlyApiHeaders,
  schoolId,
} from "./support";

test("credentialed student creation survives reload and is returned by Django", async ({
  page,
  request,
}, testInfo) => {
  const suffix = `${testInfo.project.name}-${Date.now()}`
    .replace(/[^a-z0-9-]/gi, "")
    .slice(-40);
  const studentNumber = `E2E-${suffix}`;
  const firstName = `Persisted${suffix.slice(-8)}`;

  await openPortalRoute(page, "/portal/students", "Students");
  const createForm = page
    .locator("form")
    .filter({ has: page.getByRole("button", { name: "Create student" }) });
  await createForm.getByLabel("Student number").fill(studentNumber);
  await createForm.getByLabel("First name").fill(firstName);
  await createForm.getByLabel("Last name").fill("Verification");
  await createForm.getByLabel("Gender").selectOption("not_specified");
  await createForm.getByRole("button", { name: "Create student" }).click();

  await expect(page.getByRole("status")).toContainText("Student created.");
  await expect(page.getByText(studentNumber, { exact: true })).toBeVisible();

  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByText(studentNumber, { exact: true })).toBeVisible();

  const response = await request.get(
    apiUrl(
      `/schools/${schoolId}/students?q=${encodeURIComponent(studentNumber)}`,
    ),
    { headers: ownerApiHeaders() },
  );
  const body = await expectJsonOk(response);
  const items = body.items as Array<Record<string, unknown>>;
  expect(items).toHaveLength(1);
  expect(items[0]).toMatchObject({
    first_name: firstName,
    last_name: "Verification",
    school_id: schoolId,
    student_number: studentNumber,
  });
});

test("Django rejects unauthenticated and read-only mutations with request IDs", async ({
  request,
}, testInfo) => {
  const path = apiUrl(`/schools/${schoolId}/students`);
  const payload = {
    first_name: "Forbidden",
    last_name: "Mutation",
    student_number: `DENIED-${testInfo.project.name}-${Date.now()}`,
  };

  const unauthenticated = await request.post(path, { data: payload });
  expect(unauthenticated.status()).toBe(401);
  expect(unauthenticated.headers()["x-request-id"]).toBeTruthy();
  await expect(unauthenticated.json()).resolves.toMatchObject({
    error: { code: "authentication_required" },
  });

  const forbidden = await request.post(path, {
    data: payload,
    headers: readOnlyApiHeaders(),
  });
  expect(forbidden.status()).toBe(403);
  expect(forbidden.headers()["x-request-id"]).toBeTruthy();
  await expect(forbidden.json()).resolves.toMatchObject({
    error: {
      code: "permission_denied",
      details: {
        required_permissions: expect.arrayContaining([
          "school.students.manage",
        ]),
      },
    },
  });

  const listing = await request.get(
    `${path}?q=${encodeURIComponent(String(payload.student_number))}`,
    { headers: ownerApiHeaders() },
  );
  const listingBody = await expectJsonOk(listing);
  expect(listingBody.items).toEqual([]);
});
