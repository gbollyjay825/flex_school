import type { ReactNode } from "react";

import { PortalRouteGuard } from "@/components/portal/PortalRouteGuard";

export default function StudentsLayout({ children }: { children: ReactNode }) {
  return (
    <PortalRouteGuard permission="school.students.read">
      {children}
    </PortalRouteGuard>
  );
}
