import "server-only";

import { cache } from "react";
import { redirect } from "next/navigation";
import { getAdminApi } from "@/lib/api";
import { AdminApiError } from "@/lib/api/client";
import type { PermissionKey } from "@/lib/api/types";
import { getAdminEnvironment } from "@/lib/env";
import { getAuth0 } from "./auth0";
import { getAdminE2ESubject } from "./e2e";
import { hasPermission } from "./permissions";

export const getOptionalViewer = cache(async () => {
  const environment = getAdminEnvironment();
  if (environment.e2eAuthBypassEnabled) {
    if (!(await getAdminE2ESubject())) return null;
  } else if (!(await getAuth0().getSession())) {
    return null;
  }
  return (await getAdminApi()).getViewer();
});

export async function hasAuthenticatedAdminSession(): Promise<boolean> {
  const environment = getAdminEnvironment();
  if (environment.e2eAuthBypassEnabled) {
    return Boolean(await getAdminE2ESubject());
  }
  return Boolean(await getAuth0().getSession());
}

export async function requireViewer() {
  try {
    const viewer = await getOptionalViewer();
    if (!viewer) redirect("/login?reason=session");
    return viewer;
  } catch (error) {
    if (error instanceof AdminApiError && error.status === 403) {
      redirect("/forbidden?reason=platform-access");
    }
    throw error;
  }
}

export async function requirePermission(permission: PermissionKey) {
  const viewer = await requireViewer();
  if (!hasPermission(viewer.permissions, permission)) {
    redirect(`/forbidden?required=${encodeURIComponent(permission)}`);
  }
  return viewer;
}
