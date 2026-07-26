import { LockKeyhole } from "lucide-react";
import { redirect } from "next/navigation";
import { permissionLabels } from "@/lib/auth/permissions";
import { hasAuthenticatedAdminSession } from "@/lib/auth/session";
import type { PermissionKey } from "@/lib/api/types";

export const dynamic = "force-dynamic";

export default async function ForbiddenPage({
  searchParams,
}: {
  searchParams: Promise<{ required?: string; reason?: string }>;
}) {
  if (!(await hasAuthenticatedAdminSession())) redirect("/login?reason=session");
  const params = await searchParams;
  const key = params.required as PermissionKey | undefined;
  const message = key && permissionLabels[key]
    ? `Your active platform access does not include “${permissionLabels[key]}”.`
    : "Your Auth0 identity does not currently have an active FlexSchools platform role.";

  return (
    <main className="plainState forbiddenState">
      <span className="forbiddenIcon"><LockKeyhole size={26} /></span>
      <p className="eyebrow">Access boundary</p>
      <h1>This workspace is outside your role.</h1>
      <p>{message} Ask an access administrator if your responsibilities have changed.</p>
      <a className="secondaryButton" href="/auth/logout">Sign out</a>
    </main>
  );
}
