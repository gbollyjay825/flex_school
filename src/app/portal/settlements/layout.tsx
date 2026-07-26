import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function SettlementsLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <PortalRouteGuard permission="school.settlements.read">
      {children}
    </PortalRouteGuard>
  );
}
