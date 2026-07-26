import { servePortalDownload } from "@/lib/server/portal-download";
import { requirePortalContext } from "@/lib/server/portal-context";
import { normalizeAuditTimestamp } from "@/lib/server/school-admin";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const outcomes = new Set(["denied", "failure", "success"]);

function bounded(
  params: URLSearchParams,
  name: string,
  maxLength: number,
): string | undefined {
  const value = params.get(name)?.trim();
  return value ? value.slice(0, maxLength) : undefined;
}

export async function GET(request: Request) {
  const context = await requirePortalContext();
  const incoming = new URL(request.url).searchParams;
  const query = new URLSearchParams({
    school_id: context.activeMembership.school.id,
  });
  const action = bounded(incoming, "action", 120);
  const actorUserId = bounded(incoming, "actor_user_id", 36);
  const outcome = bounded(incoming, "outcome", 20);
  const search = bounded(incoming, "q", 200);
  const occurredFrom = normalizeAuditTimestamp(
    bounded(incoming, "occurred_from", 40),
  );
  const occurredBefore = normalizeAuditTimestamp(
    bounded(incoming, "occurred_before", 40),
  );

  if (action) query.set("action", action);
  if (actorUserId && uuidPattern.test(actorUserId)) {
    query.set("actor_user_id", actorUserId);
  }
  if (outcome && outcomes.has(outcome)) query.set("outcome", outcome);
  if (search) query.set("q", search);
  if (occurredFrom) query.set("occurred_from", occurredFrom);
  if (occurredBefore) query.set("occurred_before", occurredBefore);

  const date = new Date().toISOString().slice(0, 10);
  return servePortalDownload({
    apiPath: `/admin/audit-logs/export?${query.toString()}`,
    filename: `flexschools-school-audit-${date}.csv`,
    permission: "school.audit.export",
  });
}
