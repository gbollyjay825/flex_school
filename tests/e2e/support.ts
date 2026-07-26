import { expect, type APIRequestContext, type APIResponse, type Page } from "@playwright/test";

export const LOCAL_SCHOOL_ID = "00000000-0000-4000-8000-000000000003";
export const LOCAL_INVOICE_ID = "20000000-0000-4000-8000-000000000006";
export const LOCAL_PUBLIC_PAYMENT_TOKEN = `e2e${"0".repeat(61)}`;
const LOCAL_OWNER_SUBJECT = "auth0|portal-e2e";
const LOCAL_READ_ONLY_SUBJECT = "auth0|portal-e2e-read-only";

function requiredExternal(name: string): string | undefined {
  const value = process.env[name]?.trim();
  if (process.env.PORTAL_E2E_BASE_URL && !value) {
    throw new Error(`${name} is required for external portal E2E.`);
  }
  return value;
}

const rawApiBaseUrl =
  requiredExternal("PORTAL_E2E_API_BASE_URL") ?? "http://127.0.0.1:8410";

export const apiBaseUrl = rawApiBaseUrl.replace(/\/api\/v1\/?$/, "");
export const schoolId =
  requiredExternal("PORTAL_E2E_SCHOOL_ID") ?? LOCAL_SCHOOL_ID;
export const publicPaymentToken =
  requiredExternal("PORTAL_E2E_PUBLIC_PAYMENT_TOKEN") ??
  LOCAL_PUBLIC_PAYMENT_TOKEN;

export function apiUrl(path: `/${string}`): string {
  return `${apiBaseUrl}/api/v1${path}`;
}

export function ownerApiHeaders(): Record<string, string> {
  const token = requiredExternal("PORTAL_E2E_API_TOKEN");
  return {
    Accept: "application/json",
    "X-School-ID": schoolId,
    ...(token
      ? { Authorization: `Bearer ${token}` }
      : { "X-Test-Auth0-Subject": LOCAL_OWNER_SUBJECT }),
  };
}

export function readOnlyApiHeaders(): Record<string, string> {
  const token = requiredExternal("PORTAL_E2E_READ_ONLY_API_TOKEN");
  return {
    Accept: "application/json",
    "Content-Type": "application/json",
    "X-School-ID": schoolId,
    ...(token
      ? { Authorization: `Bearer ${token}` }
      : { "X-Test-Auth0-Subject": LOCAL_READ_ONLY_SUBJECT }),
  };
}

export async function expectJsonOk(
  response: APIResponse,
): Promise<Record<string, unknown>> {
  expect(
    response.ok(),
    `${response.status()} ${response.url()}: ${await response.text()}`,
  ).toBe(true);
  expect(response.headers()["x-request-id"]).toBeTruthy();
  return (await response.json()) as Record<string, unknown>;
}

export async function readPublicInvoice(
  request: APIRequestContext,
): Promise<Record<string, unknown>> {
  const response = await request.get(
    apiUrl(`/public/payment-links/${encodeURIComponent(publicPaymentToken)}`),
    { headers: { Accept: "application/json" } },
  );
  return expectJsonOk(response);
}

export async function openPortalRoute(
  page: Page,
  path: string,
  heading: string,
): Promise<void> {
  const response = await page.goto(path, { waitUntil: "domcontentloaded" });
  expect(response?.ok(), `${path} returned ${response?.status()}`).toBe(true);
  await expect(
    page.getByRole("heading", { name: heading, exact: true }).first(),
  ).toBeVisible();
  await expect(page.getByText("SERVICE UNAVAILABLE")).toHaveCount(0);
}
