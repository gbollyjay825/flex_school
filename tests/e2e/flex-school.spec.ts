import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const waitForPortalReady = (page: Page) =>
  page.locator('[data-portal-ready="true"]').waitFor();

test("landing page opens the school portal", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: /Fees sorted\.\s*Kids in class\./i }),
  ).toBeVisible();
  await page.getByRole("link", { name: /Explore the school portal/i }).click();
  await expect(page).toHaveURL(/\/portal\/?$/);
  await waitForPortalReady(page);
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
});

test("all portal routes render their primary heading", async ({ page }) => {
  const routes = [
    ["/portal/invoices/", "Invoices"],
    ["/portal/fees/", "Fees setup"],
    ["/portal/reconciliation/", "Reconciliation"],
    ["/portal/students/", "Students"],
    ["/portal/settlements/", "Settlements"],
  ] as const;

  for (const [route, heading] of routes) {
    await page.goto(route);
    await waitForPortalReady(page);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
});

test("invoice filtering and detail drawer work", async ({ page }) => {
  await page.goto("/portal/invoices/");
  await waitForPortalReady(page);
  await page.getByRole("button", { name: "Overdue 12" }).click();

  const overdueInvoice = page.getByRole("button", {
    name: "Open Funke Adeyemi's invoice",
  });
  await expect(overdueInvoice).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Open Adaeze Nwosu's invoice" }),
  ).toHaveCount(0);

  await overdueInvoice.click();
  await expect(page.getByRole("heading", { name: "Funke Adeyemi" })).toBeVisible();
  await expect(page.getByText("PAYMENT HISTORY")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading", { name: "Funke Adeyemi" })).toBeHidden();
});

test("invoice generator reaches the success state", async ({ page }) => {
  await page.goto("/portal/");
  await waitForPortalReady(page);
  await page.getByRole("button", { name: "Generate invoices" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Generate 308 invoices" }).click();

  await expect(
    page.getByRole("heading", { name: "Invoices generated" }),
  ).toBeVisible({ timeout: 3_500 });
});

test("class naming preference persists locally", async ({ page }) => {
  await page.goto("/portal/fees/");
  await waitForPortalReady(page);
  await page.getByRole("button", { name: "Year 1–12" }).click();
  await expect(page.getByText("Year 7", { exact: false }).first()).toBeVisible();
  await page.reload();
  await waitForPortalReady(page);
  await expect(page.getByText("Year 7", { exact: false }).first()).toBeVisible();

  // Leave the demo in its supplied Nigerian class-naming scheme.
  await page.getByRole("button", { name: "Primary · JSS · SSS" }).click();
});

test("key pages have no serious automated accessibility violations", async ({
  page,
}) => {
  for (const route of [
    "/",
    "/portal/",
    "/portal/invoices/",
    "/portal/fees/",
    "/portal/reconciliation/",
    "/portal/students/",
    "/portal/settlements/",
  ]) {
    await page.goto(route);
    if (route.startsWith("/portal")) await waitForPortalReady(page);
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    const blocking = results.violations.filter((violation) =>
      ["serious", "critical"].includes(violation.impact ?? ""),
    );
    expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
  }
});
