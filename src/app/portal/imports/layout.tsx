import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function ImportsLayout({ children }: { children: ReactNode }) {
  return (
    <PortalRouteGuard permission="school.imports.manage">
      {children}
    </PortalRouteGuard>
  );
}
