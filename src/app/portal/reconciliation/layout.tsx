import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function ReconciliationLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <PortalRouteGuard permission="school.payments.read">
      {children}
    </PortalRouteGuard>
  );
}
