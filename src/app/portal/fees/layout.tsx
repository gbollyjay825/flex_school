import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function FeesLayout({ children }: { children: ReactNode }) {
  return (
    <PortalRouteGuard permission="school.fee_schedules.read">
      {children}
    </PortalRouteGuard>
  );
}
