import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function ReportsLayout({ children }: { children: ReactNode }) {
  return (
    <PortalRouteGuard permission="school.reporting.read">
      {children}
    </PortalRouteGuard>
  );
}
