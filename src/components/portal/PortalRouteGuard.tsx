import type { ReactNode } from "react";

import { getPortalContext } from "@/lib/server/portal-context";

import { PortalAccessState } from "./PortalAccessState";

export async function PortalRouteGuard({
  children,
  permission,
}: {
  children: ReactNode;
  permission: string;
}) {
  const result = await getPortalContext();
  if (result.state !== "ready") {
    return (
      <PortalAccessState
        state={result.state}
        message={result.message}
        requestId={result.requestId}
      />
    );
  }

  const allowed =
    result.context.activeMembership.permission_codes.includes(permission) ||
    result.context.platformPermissionCodes.includes(permission);
  if (!allowed) {
    return (
      <PortalAccessState
        state="forbidden"
        message="Your role does not permit access to this portal area."
      />
    );
  }

  return children;
}
