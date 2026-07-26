import { buildAuditDateRange } from "@/lib/audit-date-range";
import { getAdminApi } from "@/lib/api";
import { requirePermission } from "@/lib/auth/session";

export async function GET(request: Request) {
  await requirePermission("platform.audit.export");
  const source = new URL(request.url).searchParams;
  const dateRange = buildAuditDateRange(
    source.get("date_from") || "",
    source.get("date_to") || "",
  );
  if (dateRange.error) {
    return Response.json(
      { error: { code: "invalid_audit_date_range", message: dateRange.error } },
      { status: 400, headers: { "Cache-Control": "private, no-store" } },
    );
  }
  const data = await (await getAdminApi()).exportAuditEvents({
    q: source.get("q") || undefined,
    outcome: source.get("outcome") || undefined,
    action: source.get("action") || undefined,
    actorUserId: source.get("actor_user_id") || undefined,
    schoolId: source.get("school_id") || undefined,
    occurredFrom: dateRange.occurredFrom,
    occurredBefore: dateRange.occurredBefore,
  });
  const timestamp = new Date().toISOString().replaceAll(/[-:]/g, "").slice(0, 15);

  return new Response(data, {
    headers: {
      "Cache-Control": "private, no-store",
      "Content-Disposition": `attachment; filename="flexschools-audit-${timestamp}Z.csv"`,
      "Content-Type": "text/csv; charset=utf-8",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
