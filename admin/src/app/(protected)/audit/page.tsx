import type { Metadata } from "next";
import { Download, Search } from "lucide-react";
import { DirectoryPagination } from "@/components/directory-pagination";
import { PageHeader, StatusBadge } from "@/components/ui";
import { buildAuditDateRange } from "@/lib/audit-date-range";
import { getAdminApi } from "@/lib/api";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDateTime } from "@/lib/format";
import { AuditEventDetails } from "./audit-event-details";

export const metadata: Metadata = { title: "Audit history" };

function metadataSummary(metadata: Record<string, unknown>) {
  if (typeof metadata.reason === "string") return metadata.reason;
  const values = Object.entries(metadata).slice(0, 4);
  return values.length > 0
    ? values.map(([key, value]) => `${key.replaceAll("_", " ")}: ${String(value)}`).join(" · ")
    : "No additional metadata.";
}

export default async function AuditPage({
  searchParams,
}: {
  searchParams: Promise<{
    q?: string;
    outcome?: string;
    action?: string;
    actor_user_id?: string;
    school_id?: string;
    date_from?: string;
    date_to?: string;
    cursor?: string;
  }>;
}) {
  const viewer = await requirePermission("platform.audit.read");
  const {
    q = "",
    outcome = "all",
    action = "",
    actor_user_id: actorUserId = "",
    school_id: schoolId = "",
    date_from: dateFrom = "",
    date_to: dateTo = "",
    cursor,
  } = await searchParams;
  const dateRange = buildAuditDateRange(dateFrom, dateTo);
  const events = dateRange.error
    ? { items: [], nextCursor: null, hasMore: false }
    : await (await getAdminApi()).listAuditEvents({
      q,
      outcome,
      action,
      actorUserId: actorUserId || undefined,
      schoolId: schoolId || undefined,
      occurredFrom: dateRange.occurredFrom,
      occurredBefore: dateRange.occurredBefore,
      cursor,
    });
  const exportQuery = new URLSearchParams();
  if (q) exportQuery.set("q", q);
  if (outcome !== "all") exportQuery.set("outcome", outcome);
  if (action) exportQuery.set("action", action);
  if (actorUserId) exportQuery.set("actor_user_id", actorUserId);
  if (schoolId) exportQuery.set("school_id", schoolId);
  if (dateFrom) exportQuery.set("date_from", dateFrom);
  if (dateTo) exportQuery.set("date_to", dateTo);

  return (
    <>
      <PageHeader
        eyebrow="Accountability register"
        title="Audit history"
        description="Immutable platform events using Django-supported server filters. All times are shown in West Africa Time."
        actions={hasPermission(viewer.permissions, "platform.audit.export") && !dateRange.error
          ? <a className="secondaryButton" href={`/audit/export?${exportQuery.toString()}`}><Download size={15} /> Export filtered CSV</a>
          : undefined}
      />
      <section className="paperPanel tablePanel auditPanel">
        <form className="filterBar auditFilters" method="get">
          <label className="searchField">
            <Search size={16} />
            <span className="srOnly">Search audit events</span>
            <input name="q" defaultValue={q} placeholder="Search action, resource ID or request ID" />
          </label>
          <label className="selectField"><span>Outcome
            <select name="outcome" defaultValue={outcome}>
              <option value="all">Any outcome</option>
              <option value="success">Success</option>
              <option value="denied">Denied</option>
              <option value="failure">Failure</option>
            </select>
          </span></label>
          <label className="fieldLabel compactField">Exact action<input name="action" defaultValue={action} placeholder="school.suspended" /></label>
          <label className="fieldLabel compactField">Actor user ID<input name="actor_user_id" defaultValue={actorUserId} placeholder="UUID" /></label>
          <label className="fieldLabel compactField">School ID<input name="school_id" defaultValue={schoolId} placeholder="UUID" /></label>
          <label className="fieldLabel compactField">From date (UTC)<input name="date_from" type="date" defaultValue={dateFrom} /></label>
          <label className="fieldLabel compactField">Through date (UTC)<input name="date_to" type="date" defaultValue={dateTo} /></label>
          <button className="secondaryButton" type="submit">Apply filters</button>
          <span className="resultCount">Showing {events.items.length}{events.hasMore ? "+" : ""} events</span>
        </form>
        {dateRange.error && <p className="formMessage formMessageError" role="alert">{dateRange.error}</p>}
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable audit history">
          <table className="dataTable auditTable">
            <thead><tr><th>Time / event</th><th>Actor</th><th>Action</th><th>Resource</th><th>School / source</th><th>Outcome</th><th>Details</th></tr></thead>
            <tbody>
              {events.items.map((event) => (
                <tr key={event.id}>
                  <td><span className="auditTime"><strong>{formatDateTime(event.occurredAt)}</strong><small>{event.id}</small></span></td>
                  <td className="monoCell">{event.actorUserId ?? "System"}</td>
                  <td><span className="twoLine"><strong className="actionLabel">{event.action}</strong><small>{metadataSummary(event.metadata)}</small></span></td>
                  <td><span className="resourceLabel"><small>{event.resourceType}</small>{event.resourceId}</span></td>
                  <td><span className="twoLine"><strong>{event.schoolId ?? "Platform"}</strong><small>{event.sourceIp ?? "No source IP"}</small></span></td>
                  <td><StatusBadge value={event.outcome} /></td>
                  <td><AuditEventDetails event={event} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {events.items.length === 0 && <p className="noResults">No audit events match those filters.</p>}
        <DirectoryPagination
          nextCursor={events.nextCursor}
          hasMore={events.hasMore}
          parameters={{
            q,
            outcome,
            action,
            actor_user_id: actorUserId,
            school_id: schoolId,
            date_from: dateFrom,
            date_to: dateTo,
          }}
          label="Audit events"
        />
      </section>
    </>
  );
}
