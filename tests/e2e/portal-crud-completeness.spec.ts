import { expect, test } from "@playwright/test";

import {
  apiUrl,
  expectJsonOk,
  openPortalRoute,
  ownerApiHeaders,
  readPublicInvoice,
  schoolId,
} from "./support";

function mutationHeaders(key: string): Record<string, string> {
  return {
    ...ownerApiHeaders(),
    "Content-Type": "application/json",
    "Idempotency-Key": key,
  };
}

function testSuffix(project: string): string {
  return `${project}-${Date.now()}`
    .replace(/[^a-z0-9-]/gi, "")
    .slice(-36);
}

test("academic period edits and archives persist through Django", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name);
  const originalName = `E2E Year ${suffix}`;
  const updatedName = `Updated E2E ${suffix.slice(-28)}`;
  const createResponse = await request.post(
    apiUrl(`/schools/${schoolId}/academic-years`),
    {
      data: {
        name: originalName,
        starts_on: "2030-09-01",
        ends_on: "2031-07-31",
        status: "draft",
      },
      headers: mutationHeaders(`academic-create-${suffix}`),
    },
  );
  const created = await expectJsonOk(createResponse);
  const academicYearId = String(created.id);

  await openPortalRoute(page, "/portal/academics", "Academics");
  const originalRow = page
    .getByRole("cell", { name: originalName, exact: true })
    .locator("..");
  await originalRow.getByText("Edit", { exact: true }).click();
  await originalRow.getByLabel("Name").fill(updatedName);
  await originalRow.getByRole("button", { name: "Save year" }).click();

  await expect(page.getByRole("status")).toContainText(
    "Academic year updated.",
  );
  const updatedRow = page
    .getByRole("cell", { name: updatedName, exact: true })
    .locator("..");
  await expect(updatedRow).toBeVisible();

  const persisted = await request.get(
    apiUrl(
      `/schools/${schoolId}/academic-years/${encodeURIComponent(academicYearId)}`,
    ),
    { headers: ownerApiHeaders() },
  );
  await expect(expectJsonOk(persisted)).resolves.toMatchObject({
    id: academicYearId,
    name: updatedName,
  });

  await updatedRow
    .getByLabel(`Reason to archive ${updatedName}`)
    .fill("E2E lifecycle verification complete.");
  await updatedRow.getByRole("button", { name: "Archive" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Academic record archived.",
  );
  await expect(
    page.getByRole("cell", { name: updatedName, exact: true }),
  ).toHaveCount(0);
});

test("draft fee items can be edited and removed with persisted outcomes", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name);
  const scheduleName = `E2E Draft Fees ${suffix}`;
  const removableItemName = `Transport ${suffix}`;
  const createResponse = await request.post(
    apiUrl(`/schools/${schoolId}/fee-schedules`),
    {
      data: {
        name: scheduleName,
        description: "Created by the portal completeness E2E.",
        scope: "school",
        items: [
          {
            code: `TUITION-${suffix}`,
            name: "Tuition",
            amount_kobo: 10_000_000,
            mandatory: true,
            sort_order: 1,
          },
          {
            code: `TRANSPORT-${suffix}`,
            name: removableItemName,
            amount_kobo: 2_000_000,
            mandatory: false,
            sort_order: 2,
          },
        ],
      },
      headers: mutationHeaders(`fee-create-${suffix}`),
    },
  );
  const created = await expectJsonOk(createResponse);
  const scheduleId = String(created.id);

  await openPortalRoute(
    page,
    `/portal/fees?q=${encodeURIComponent(scheduleName)}`,
    "Fee schedules",
  );
  let scheduleRow = page
    .getByRole("row")
    .filter({ hasText: scheduleName });
  await scheduleRow.getByText("Edit or remove items", { exact: true }).click();
  let itemRegion = scheduleRow
    .locator("section")
    .filter({ hasText: removableItemName });
  await itemRegion.getByLabel("Amount (NGN)").fill("25000.50");
  await itemRegion.getByRole("button", { name: "Save item" }).click();

  await expect(page.getByRole("status")).toContainText("Fee item updated.");
  let detailResponse = await request.get(
    apiUrl(
      `/schools/${schoolId}/fee-schedules/${encodeURIComponent(scheduleId)}`,
    ),
    { headers: ownerApiHeaders() },
  );
  let detail = await expectJsonOk(detailResponse);
  expect(
    (detail.items as Array<Record<string, unknown>>).find(
      (item) => item.name === removableItemName,
    ),
  ).toMatchObject({ amount_kobo: 2_500_050 });

  scheduleRow = page.getByRole("row").filter({ hasText: scheduleName });
  await scheduleRow.getByText("Edit or remove items", { exact: true }).click();
  itemRegion = scheduleRow
    .locator("section")
    .filter({ hasText: removableItemName });
  await itemRegion.getByLabel("Type REMOVE to confirm").fill("REMOVE");
  await itemRegion.getByRole("button", { name: "Remove item" }).click();

  await expect(page.getByRole("status")).toContainText(
    "Fee item removed from the draft schedule.",
  );
  detailResponse = await request.get(
    apiUrl(
      `/schools/${schoolId}/fee-schedules/${encodeURIComponent(scheduleId)}`,
    ),
    { headers: ownerApiHeaders() },
  );
  detail = await expectJsonOk(detailResponse);
  expect(detail.items).toHaveLength(1);
  expect(detail.items).not.toEqual(
    expect.arrayContaining([
      expect.objectContaining({ name: removableItemName }),
    ]),
  );
});

test("payment-link history records and revokes the newly created link", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name);
  const publicInvoice = await readPublicInvoice(request);
  const invoice = publicInvoice.invoice as Record<string, unknown>;
  const invoiceId = String(invoice.id);
  const expiresAt = new Date(Date.now() + 30 * 24 * 60 * 60 * 1000)
    .toISOString();
  const createResponse = await request.post(
    apiUrl(
      `/schools/${schoolId}/invoices/${encodeURIComponent(invoiceId)}/payment-links`,
    ),
    {
      data: { expires_at: expiresAt },
      headers: mutationHeaders(`payment-link-create-${suffix}`),
    },
  );
  await expectJsonOk(createResponse);

  await openPortalRoute(
    page,
    `/portal/invoices?invoice_id=${encodeURIComponent(invoiceId)}`,
    "Invoices",
  );
  const history = page.getByRole("table", { name: "Payment link history" });
  const activeRow = history
    .locator("tbody tr")
    .filter({ hasText: "not revoked" })
    .first();
  await expect(activeRow).toBeVisible();
  const reason = `E2E replacement ${suffix}`;
  await activeRow.getByPlaceholder("Revocation reason").fill(reason);
  await activeRow.getByRole("button", { name: "Revoke link" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Payment link revoked.",
  );

  const linksResponse = await request.get(
    apiUrl(
      `/schools/${schoolId}/invoices/${encodeURIComponent(invoiceId)}/payment-links`,
    ),
    { headers: ownerApiHeaders() },
  );
  const links = await expectJsonOk(linksResponse);
  expect(links.items).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        revocation_reason: reason,
      }),
    ]),
  );
});
