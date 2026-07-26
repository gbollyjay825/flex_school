import { defineConfig, devices } from "@playwright/test";
import {
  ADMIN_E2E_ROLE_COOKIE,
  ADMIN_E2E_ROLES,
  type AdminE2ERole,
} from "./src/lib/auth/e2e-contract";

const localBaseUrl = "http://127.0.0.1:3510";
const externalBaseUrl = process.env.ADMIN_E2E_BASE_URL?.trim() || undefined;

const externalVariables = [
  "ADMIN_E2E_API_BASE_URL",
  "ADMIN_E2E_API_TOKEN",
  "ADMIN_E2E_SUPPORT_API_TOKEN",
  "ADMIN_E2E_SCHOOL_ID",
  "ADMIN_E2E_STORAGE_STATE",
  "ADMIN_E2E_SUPPORT_STORAGE_STATE",
] as const;

if (externalBaseUrl) {
  const missing = externalVariables.filter((name) => !process.env[name]?.trim());
  if (process.env.FLEXSCHOOLS_E2E_ALLOW_MUTATIONS !== "1") {
    missing.push("FLEXSCHOOLS_E2E_ALLOW_MUTATIONS" as typeof externalVariables[number]);
  }
  if (missing.length > 0) {
    throw new Error(
      `External admin E2E requires: ${missing.join(", ")}. Mutations must target a disposable staging environment.`,
    );
  }
  const applicationUrl = new URL(externalBaseUrl);
  const apiUrl = new URL(process.env.ADMIN_E2E_API_BASE_URL!);
  if (applicationUrl.protocol !== "https:" || apiUrl.protocol !== "https:") {
    throw new Error("External admin E2E application and API URLs must use HTTPS.");
  }
  if (!apiUrl.pathname.replace(/\/$/, "").endsWith("/api/v1")) {
    throw new Error("ADMIN_E2E_API_BASE_URL must end in /api/v1.");
  }
}

function localStorageState(role: AdminE2ERole) {
  return {
    cookies: [{
      name: ADMIN_E2E_ROLE_COOKIE,
      value: role,
      domain: "127.0.0.1",
      path: "/",
      expires: -1,
      httpOnly: true,
      secure: false,
      sameSite: "Lax" as const,
    }],
    origins: [],
  };
}

const superAdminStorage = externalBaseUrl
  ? process.env.ADMIN_E2E_STORAGE_STATE!
  : localStorageState(ADMIN_E2E_ROLES.superAdmin);
const supportAdminStorage = externalBaseUrl
  ? process.env.ADMIN_E2E_SUPPORT_STORAGE_STATE!
  : localStorageState(ADMIN_E2E_ROLES.supportAdmin);

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: process.env.CI ? [["html", { open: "never" }], ["line"]] : "list",
  outputDir: "test-results",
  use: {
    baseURL: externalBaseUrl ?? localBaseUrl,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "public-chromium",
      testMatch: /public\.spec\.ts/,
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "public-mobile-chromium",
      testMatch: /public\.spec\.ts/,
      use: { ...devices["Pixel 7"] },
    },
    {
      name: "super-admin-chromium",
      testMatch: /(admin-workflows|authenticated-accessibility|operations)\.spec\.ts/,
      use: {
        ...devices["Desktop Chrome"],
        storageState: superAdminStorage,
      },
    },
    {
      name: "super-admin-mobile-chromium",
      testMatch: /authenticated-accessibility\.spec\.ts/,
      use: {
        ...devices["Pixel 7"],
        storageState: superAdminStorage,
      },
    },
    {
      name: "support-admin-chromium",
      testMatch: /support-admin\.spec\.ts/,
      use: {
        ...devices["Desktop Chrome"],
        storageState: supportAdminStorage,
      },
    },
  ],
  webServer: externalBaseUrl
    ? undefined
    : {
        command: "bash ../scripts/run-admin-e2e-stack.sh",
        url: `${localBaseUrl}/login`,
        reuseExistingServer: false,
        timeout: 180_000,
      },
});
