import "server-only";

import { cookies } from "next/headers";
import { getAdminEnvironment } from "@/lib/env";
import {
  ADMIN_E2E_ROLE_COOKIE,
  adminE2ESubjectForRole,
} from "./e2e-contract";

export async function getAdminE2ESubject(): Promise<string | null> {
  if (!getAdminEnvironment().e2eAuthBypassEnabled) return null;
  const role = (await cookies()).get(ADMIN_E2E_ROLE_COOKIE)?.value;
  return adminE2ESubjectForRole(role);
}
