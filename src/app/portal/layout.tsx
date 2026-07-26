import type { ReactNode } from "react";
import { connection } from "next/server";

import { PortalAccessState } from "@/components/portal/PortalAccessState";
import { PortalShell } from "@/components/portal/PortalShell";
import { getPortalContext } from "@/lib/server/portal-context";

export default async function PortalLayout({
  children,
}: {
  children: ReactNode;
}) {
  // Portal identity and tenant context are request-specific runtime data.
  await connection();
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

  return <PortalShell context={result.context}>{children}</PortalShell>;
}
