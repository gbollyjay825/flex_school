import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { seededSchoolId } from "./support";

const authenticatedRoutes = [
  "/",
  "/operations",
  "/schools",
  `/schools/${seededSchoolId}`,
  "/users",
  "/access",
  "/audit",
];

function scriptSourceDirective(policy: string): string {
  return (
    policy
      .split(";")
      .map((directive) => directive.trim())
      .find((directive) => directive.startsWith("script-src ")) ?? ""
  );
}

test("authenticated admin routes have no serious or critical Axe violations", async ({
  page,
}) => {
  for (const route of authenticatedRoutes) {
    await page.goto(route);
    await expect(page.locator("h1").first()).toBeVisible();
    await expect(page.locator("body")).not.toContainText(
      /platform service is temporarily unavailable|internal server error/i,
    );
    const results = await new AxeBuilder({ page }).analyze();
    const blocking = results.violations.filter((violation) =>
      violation.impact === "critical" || violation.impact === "serious"
    );
    expect(blocking, `${route} has blocking Axe violations`).toEqual([]);
  }
});

test("authenticated admin HTML enforces nonce CSP without script violations", async ({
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

  const response = await page.goto("/", { waitUntil: "domcontentloaded" });
  expect(response?.ok()).toBe(true);
  await expect(page.locator("h1").first()).toBeVisible();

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
