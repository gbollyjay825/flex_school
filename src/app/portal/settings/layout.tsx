import type { ReactNode } from "react";

import { PortalAccessState } from "@/components/portal/PortalAccessState";
import { hasPortalPermission } from "@/lib/portal-permissions";
import { requirePortalContext } from "@/lib/server/portal-context";

export default async function SettingsLayout({
  children,
}: {
  children: ReactNode;
}) {
  const context = await requirePortalContext();
  const allowed =
    hasPortalPermission(context, "school.profile.read") ||
    hasPortalPermission(context, "school.memberships.read");

  if (!allowed) {
    return (
      <PortalAccessState
        message="Your active school role cannot view school settings or membership administration."
        state="forbidden"
      />
    );
  }

  return children;
}
