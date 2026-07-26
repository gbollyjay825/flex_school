import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function InvoicesLayout({ children }: { children: ReactNode }) {
  return (
    <PortalRouteGuard permission="school.invoices.read">
      {children}
    </PortalRouteGuard>
  );
}
