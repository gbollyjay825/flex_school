import { expect, test } from "@playwright/test";

import {
  apiUrl,
  expectJsonOk,
  openPortalRoute,
  ownerApiHeaders,
  schoolId,
} from "./support";

function mutationHeaders(key: string): Record<string, string> {
  return {
    ...ownerApiHeaders(),
    "Content-Type": "application/json",
    "Idempotency-Key": key,
  };
}

function suffix(project: string): string {
  return `${project}-${Date.now()}`
    .toLowerCase()
    .replace(/[^a-z0-9-]/g, "")
    .slice(-36);
}

test("school profile edits persist through Django", async ({
  page,
  request,
}, testInfo) => {
  const schoolResponse = await request.get(apiUrl(`/schools/${schoolId}`), {
    headers: ownerApiHeaders(),
  });
  const school = await expectJsonOk(schoolResponse);
  const originalPhone = String(school.contact_phone ?? "");
  const testPhone = `+23480${Date.now().toString().slice(-8)}`;

  try {
    await openPortalRoute(page, "/portal/settings?section=profile", "Settings");
    await page.getByLabel("Contact phone").fill(testPhone);
    await page.getByRole("button", { name: "Save school profile" }).click();
    await expect(page.getByRole("status")).toContainText(
      "School profile updated.",
    );

    const persistedResponse = await request.get(
      apiUrl(`/schools/${schoolId}`),
      { headers: ownerApiHeaders() },
    );
    await expect(expectJsonOk(persistedResponse)).resolves.toMatchObject({
      contact_phone: testPhone,
      id: schoolId,
    });
  } finally {
    const restore = await request.patch(apiUrl(`/schools/${schoolId}`), {
      data: { contact_phone: originalPhone },
      headers: mutationHeaders(
        `e2e-settings-profile-restore-${suffix(testInfo.project.name)}`,
      ),
    });
    expect(restore.ok(), await restore.text()).toBe(true);
  }
});

test("invitation creation and revocation persist without provider credentials", async ({
  page,
  request,
}, testInfo) => {
  const run = suffix(testInfo.project.name);
  const email = `settings-${run}@example.invalid`;

  await openPortalRoute(
    page,
    "/portal/settings?section=invitations",
    "Settings",
  );
  await page.getByLabel("Full name").fill(`Settings E2E ${run}`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Initial role").selectOption("bursar");
  await page.getByRole("button", { name: "Create invitation" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Invitation created and delivery requested.",
  );

  const invitationRow = page.getByRole("row").filter({ hasText: email });
  await expect(invitationRow).toContainText("pending");
  const revokePanel = invitationRow
    .getByRole("group")
    .filter({ hasText: "Revoke" });
  await revokePanel.getByText("Revoke", { exact: true }).click();
  await revokePanel
    .getByLabel("Reason")
    .fill("E2E invitation lifecycle verification complete.");
  await revokePanel.getByLabel("Type REVOKE to confirm").fill("REVOKE");
  await revokePanel
    .getByRole("button", { name: "Revoke invitation" })
    .click();
  await expect(page.getByRole("status")).toContainText("Invitation revoked.");

  const listResponse = await request.get(
    apiUrl(`/schools/${schoolId}/invitations`),
    { headers: ownerApiHeaders() },
  );
  const list = await expectJsonOk(listResponse);
  expect(list.items).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        email,
        requested_role_code: "bursar",
        status: "revoked",
      }),
    ]),
  );
});

test("school audit filters and authorized CSV export are usable", async ({
  page,
}) => {
  await openPortalRoute(page, "/portal/settings?section=audit", "Settings");
  await page.getByLabel("Exact action").fill("school.profile.updated");
  await page.getByRole("button", { name: "Apply audit filters" }).click();
  await expect(page).toHaveURL(/section=audit/);

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download audited CSV" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(
    /^flexschools-school-audit-\d{4}-\d{2}-\d{2}\.csv$/,
  );
});
