import { readFile } from "node:fs/promises";

import { expect, type Download, type Page, test } from "@playwright/test";

const waitForPortalReady = (page: Page) =>
  page.locator('[data-portal-ready="true"]').waitFor();

const openChidiInvoice = async (page: Page) => {
  await page.goto("/portal/invoices/");
  await waitForPortalReady(page);
  await page
    .getByRole("button", { name: "Open Chidi Okafor's invoice" })
    .click();
  await expect(page.getByRole("heading", { name: "Chidi Okafor" })).toBeVisible();
};

const expectNonTrivialPdf = async (
  download: Download,
  filename: string | RegExp,
) => {
  if (typeof filename === "string") {
    expect(download.suggestedFilename()).toBe(filename);
  } else {
    expect(download.suggestedFilename()).toMatch(filename);
  }

  expect(await download.failure()).toBeNull();
  const path = await download.path();
  expect(path).not.toBeNull();

  const bytes = await readFile(path!);
  expect(bytes.subarray(0, 5).toString("ascii")).toBe("%PDF-");
  expect(bytes.byteLength).toBeGreaterThan(10_000);
};

test.beforeEach(async ({ page }) => {
  await openChidiInvoice(page);
});

test("invoice download has a PDF header and non-trivial size", async ({
  page,
}) => {
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: /Invoice PDF/i }).click();
  const download = await downloadPromise;

  await expectNonTrivialPdf(
    download,
    "greenfield_invoice_INV-GMC-2402-118_chidi-okafor_2025-26-T2.pdf",
  );
});

test("statement download has a PDF header and non-trivial size", async ({
  page,
}) => {
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: /Statement PDF/i }).click();
  const download = await downloadPromise;

  await expectNonTrivialPdf(
    download,
    /^greenfield_statement_chidi-okafor_2025-26_as-of-\d{4}-\d{2}-\d{2}\.pdf$/,
  );
});
