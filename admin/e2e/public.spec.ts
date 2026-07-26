import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("login is usable, honest, and has no serious accessibility violations", async ({ page }) => {
  await page.goto("/login");

  await expect(page.getByRole("heading", { name: "Sign in to the operator workspace" })).toBeVisible();
  const login = page.getByRole("link", { name: "Continue securely" });
  await expect(login).toHaveAttribute("href", /^\/auth\/login/);
  await expect(page.getByText(/Auth0 Universal Login/i)).toBeVisible();
  await expect(page.locator("body")).not.toContainText(/mock|demo persona|fake provider/i);

  const results = await new AxeBuilder({ page }).analyze();
  const blocking = results.violations.filter((violation) =>
    violation.impact === "critical" || violation.impact === "serious"
  );
  expect(blocking).toEqual([]);
});

test("protected pages redirect unauthenticated sessions to login", async ({ page }) => {
  await page.context().clearCookies();
  await page.goto("/schools");

  await expect(page).toHaveURL(/\/login\?next=%2Fschools&reason=session/);
  await expect(page.getByRole("link", { name: "Continue securely" })).toBeVisible();
});
