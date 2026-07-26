import { defineConfig, devices } from "@playwright/test";

const localBaseUrl = "http://127.0.0.1:3410";
const externalBaseUrl = process.env.PORTAL_E2E_BASE_URL?.replace(/\/$/, "");
const storageState = process.env.PORTAL_E2E_STORAGE_STATE || undefined;

if (externalBaseUrl) {
  const requiredExternalVariables = [
    "PORTAL_E2E_API_BASE_URL",
    "PORTAL_E2E_API_TOKEN",
    "PORTAL_E2E_PUBLIC_PAYMENT_TOKEN",
    "PORTAL_E2E_READ_ONLY_API_TOKEN",
    "PORTAL_E2E_SCHOOL_ID",
    "PORTAL_E2E_STORAGE_STATE",
  ] as const;
  const missing = requiredExternalVariables.filter(
    (name) => !process.env[name]?.trim(),
  );
  if (missing.length > 0) {
    throw new Error(
      `External portal E2E requires: ${missing.join(", ")}.`,
    );
  }
  if (process.env.PORTAL_E2E_ALLOW_MUTATIONS !== "1") {
    throw new Error(
      "External persisted-outcome tests require PORTAL_E2E_ALLOW_MUTATIONS=1.",
    );
  }
}

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: process.env.CI
    ? [["html", { open: "never" }], ["line"]]
    : "list",
  timeout: 60_000,
  use: {
    baseURL: externalBaseUrl ?? localBaseUrl,
    storageState,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile-chromium", use: { ...devices["Pixel 7"] } },
  ],
  webServer: externalBaseUrl
    ? undefined
    : {
        command: "bash scripts/run-e2e-stack.sh",
        url: localBaseUrl,
        reuseExistingServer: false,
        timeout: 180_000,
      },
});
