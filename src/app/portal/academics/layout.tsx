import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function AcademicsLayout({ children }: { children: ReactNode }) {
  return (
    <PortalRouteGuard permission="school.academics.read">
      {children}
    </PortalRouteGuard>
  );
}
