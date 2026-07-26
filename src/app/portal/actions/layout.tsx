import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function CommunicationsLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <PortalRouteGuard permission="school.messaging.read">
      {children}
    </PortalRouteGuard>
  );
}
