import type { APIRequestContext } from "@playwright/test";
import {
  ADMIN_E2E_ROLES,
  ADMIN_E2E_SUBJECTS,
  type AdminE2ERole,
} from "../src/lib/auth/e2e-contract";

const localApiBaseUrl = "http://127.0.0.1:8510/api/v1";
const localSchoolId = "00000000-0000-4000-8000-000000000003";

export const seededSchoolId =
  process.env.ADMIN_E2E_SCHOOL_ID?.trim() || localSchoolId;

export const apiBaseUrl =
  process.env.ADMIN_E2E_API_BASE_URL?.trim().replace(/\/$/, "")
  || localApiBaseUrl;

export function apiAuthHeaders(role: AdminE2ERole): Record<string, string> {
  if (process.env.ADMIN_E2E_BASE_URL) {
    const token = role === ADMIN_E2E_ROLES.superAdmin
      ? process.env.ADMIN_E2E_API_TOKEN
      : process.env.ADMIN_E2E_SUPPORT_API_TOKEN;
    if (!token) {
      throw new Error(`Missing external API token for ${role}.`);
    }
    return { Authorization: `Bearer ${token}` };
  }
  return { "X-Test-Auth0-Subject": ADMIN_E2E_SUBJECTS[role] };
}

export async function getDjangoJson<T>(
  request: APIRequestContext,
  path: string,
  role: AdminE2ERole = ADMIN_E2E_ROLES.superAdmin,
): Promise<{ response: Awaited<ReturnType<APIRequestContext["get"]>>; payload: T }> {
  const response = await request.get(`${apiBaseUrl}${path}`, {
    headers: apiAuthHeaders(role),
  });
  return { response, payload: await response.json() as T };
}
