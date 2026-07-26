import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import {
  openPortalRoute,
  publicPaymentToken,
} from "./support";

const keyRoutes = [
  ["/", "School Billing. Automated. Payments. Simplified. Reconciliation. Instant."],
  ["/portal", "Dashboard"],
  ["/portal/academics", "Academics"],
  ["/portal/students", "Students"],
  ["/portal/imports", "CSV imports"],
  ["/portal/fees", "Fee schedules"],
  ["/portal/invoices", "Invoices"],
  ["/portal/reconciliation", "Payments"],
  ["/portal/settlements", "Settlements"],
  ["/portal/actions", "Communications"],
  ["/portal/reports", "Exports"],
] as const;

function scriptSourceDirective(policy: string): string {
  return (
    policy
      .split(";")
      .map((directive) => directive.trim())
      .find((directive) => directive.startsWith("script-src ")) ?? ""
  );
}

test("key public and authenticated routes render without serious accessibility violations", async ({
  page,
}) => {
  for (const [path, heading] of keyRoutes) {
    if (path === "/") {
      const response = await page.goto(path, { waitUntil: "domcontentloaded" });
      expect(response?.ok()).toBe(true);
      await expect(
        page.getByRole("heading", { name: /School Billing/i }),
      ).toBeVisible();
    } else {
      await openPortalRoute(page, path, heading);
    }

    if (path === "/") {
      await expect(
        page.getByRole("heading", { name: "Scheduled Payment Reminders" }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "Receipt Generation & Downloads" }),
      ).toBeVisible();
      await expect(page.getByText(/Automatic reminders are sent/i)).toHaveCount(0);
    }
    if (path === "/portal/reconciliation") {
      await expect(page.getByLabel("Receipt image (PNG or JPEG)")).toHaveAttribute(
        "accept",
        "image/png,image/jpeg",
      );
    }

    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    const blocking = results.violations.filter((violation) =>
      ["serious", "critical"].includes(violation.impact ?? ""),
    );
    expect(blocking, `${path}\n${JSON.stringify(blocking, null, 2)}`).toEqual(
      [],
    );
  }

  await page.goto(`/pay/${encodeURIComponent(publicPaymentToken)}`, {
    waitUntil: "domcontentloaded",
  });
  await expect(
    page.getByRole("link", { name: "Continue to FlexFees" }),
  ).toBeVisible();
  const publicResults = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const publicBlocking = publicResults.violations.filter((violation) =>
    ["serious", "critical"].includes(violation.impact ?? ""),
  );
  expect(
    publicBlocking,
    JSON.stringify(publicBlocking, null, 2),
  ).toEqual([]);
});

test("authenticated HTML enforces nonce CSP without script violations", async ({
  page,
}) => {
  const consoleViolations: string[] = [];
  page.on("console", (message) => {
    if (
      /refused to (?:load|execute).*content security policy|violat(?:es|ion).*script-src/i.test(
        message.text(),
      )
    ) {
      consoleViolations.push(message.text());
    }
  });
  await page.addInitScript(() => {
    const violations: string[] = [];
    Object.defineProperty(window, "__flexschoolsCspViolations", {
      configurable: false,
      value: violations,
    });
    document.addEventListener("securitypolicyviolation", (event) => {
      violations.push(
        `${event.effectiveDirective}:${event.blockedURI || "inline"}`,
      );
    });
  });

  const response = await page.goto("/portal", {
    waitUntil: "domcontentloaded",
  });
  expect(response?.ok()).toBe(true);
  await expect(
    page.getByRole("heading", { name: "Dashboard", exact: true }),
  ).toBeVisible();

  const headers = await response?.allHeaders();
  const policy = headers?.["content-security-policy"] ?? "";
  const scriptSource = scriptSourceDirective(policy);
  const nonceMatch = scriptSource.match(/'nonce-([^']+)'/);
  expect(scriptSource).toContain("'strict-dynamic'");
  expect(scriptSource).not.toContain("'unsafe-inline'");
  expect(nonceMatch?.[1]).toMatch(/^[A-Za-z0-9+/]+=*$/);

  const responseNonce = nonceMatch?.[1] ?? "";
  const scriptNonces = await page.locator("script").evaluateAll((scripts) =>
    scripts
      .map((script) => (script as HTMLScriptElement).nonce)
      .filter(Boolean),
  );
  expect(scriptNonces).toContain(responseNonce);

  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }),
  );
  const documentViolations = await page.evaluate(
    () =>
      (
        window as typeof window & {
          __flexschoolsCspViolations?: string[];
        }
      ).__flexschoolsCspViolations ?? [],
  );
  expect(documentViolations).toEqual([]);
  expect(consoleViolations).toEqual([]);
});
