import "server-only";

import { getAuth0 } from "./auth0";
import {
  DjangoApiError,
  djangoApiDownload,
  djangoApiRequest,
  type DjangoDownload,
  type DjangoApiRequestOptions,
} from "./django-api";
import {
  requirePortalContext,
  type PortalContext,
} from "./portal-context";
import { isPortalTestAuthBypassEnabled } from "./env";

const E2E_AUTH0_SUBJECT = "auth0|portal-e2e";

export interface CursorCollection<T> {
  has_more: boolean;
  items: T[];
  next_cursor: string | null;
}

export interface PortalApiRequestOptions
  extends Omit<DjangoApiRequestOptions, "accessToken" | "schoolId"> {
  requiredPermission?: string;
}

export function assertPortalPermission(
  context: PortalContext,
  permissionCode: string,
): void {
  if (
    context.activeMembership.permission_codes.includes(permissionCode) ||
    context.platformPermissionCodes.includes(permissionCode)
  ) {
    return;
  }

  throw new DjangoApiError({
    code: "permission_denied",
    details: { required_permission: permissionCode },
    message: "You do not have permission to perform this action.",
    requestId: crypto.randomUUID(),
    status: 403,
  });
}

/**
 * Server-only API wrapper for Server Components and Server Actions.
 * Auth0 establishes identity; both this DAL and Django re-authorize each call.
 */
async function authorizedPortalApiRequest<T>(
  context: PortalContext,
  path: `/${string}`,
  options: PortalApiRequestOptions,
): Promise<T> {
  if (options.requiredPermission) {
    assertPortalPermission(context, options.requiredPermission);
  }

  const testBypass = isPortalTestAuthBypassEnabled();
  const token = testBypass
    ? ""
    : (await getAuth0().getAccessToken()).token;
  const { requiredPermission, ...requestOptions } = options;
  void requiredPermission;

  return djangoApiRequest<T>(path, {
    ...requestOptions,
    accessToken: token,
    headers: {
      ...requestOptions.headers,
      ...(testBypass
        ? { "X-Test-Auth0-Subject": E2E_AUTH0_SUBJECT }
        : {}),
    },
    schoolId: context.activeMembership.school.id,
  });
}

export async function portalApiRequest<T>(
  path: `/${string}`,
  options: PortalApiRequestOptions,
): Promise<T> {
  const context = await requirePortalContext();
  return authorizedPortalApiRequest(context, path, options);
}

export async function portalSchoolApiRequest<T>(
  suffix: `/${string}`,
  options: PortalApiRequestOptions,
): Promise<T> {
  const context = await requirePortalContext();
  return authorizedPortalApiRequest(
    context,
    `/schools/${context.activeMembership.school.id}${suffix}`,
    options,
  );
}

export async function portalApiDownload(
  path: `/${string}`,
  requiredPermission: string,
): Promise<DjangoDownload> {
  const context = await requirePortalContext();
  assertPortalPermission(context, requiredPermission);
  const testBypass = isPortalTestAuthBypassEnabled();
  const token = testBypass
    ? ""
    : (await getAuth0().getAccessToken()).token;
  return djangoApiDownload(path, {
    accessToken: token,
    headers: testBypass
      ? { "X-Test-Auth0-Subject": E2E_AUTH0_SUBJECT }
      : undefined,
    method: "GET",
    schoolId: context.activeMembership.school.id,
  });
}
