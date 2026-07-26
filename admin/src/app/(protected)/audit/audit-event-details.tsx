import type { AuditEvent } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";

export function AuditEventDetails({ event }: { event: AuditEvent }) {
  return (
    <details className="auditEventDetails">
      <summary aria-label={`View full details for audit event ${event.id}`}>
        View details
      </summary>
      <div className="auditDetailBody">
        <dl className="auditDetailList">
          <div><dt>Event ID</dt><dd>{event.id}</dd></div>
          <div>
            <dt>Timestamp</dt>
            <dd>
              <time dateTime={event.occurredAt}>{formatDateTime(event.occurredAt)}</time>
              <small>{new Date(event.occurredAt).toISOString()} UTC</small>
            </dd>
          </div>
          <div><dt>Actor user ID</dt><dd>{event.actorUserId ?? "System"}</dd></div>
          <div><dt>School ID</dt><dd>{event.schoolId ?? "Platform"}</dd></div>
          <div><dt>Action</dt><dd>{event.action}</dd></div>
          <div><dt>Outcome</dt><dd>{event.outcome}</dd></div>
          <div><dt>Resource type</dt><dd>{event.resourceType}</dd></div>
          <div><dt>Resource ID</dt><dd>{event.resourceId}</dd></div>
          <div><dt>Request ID</dt><dd>{event.requestId ?? "Not recorded"}</dd></div>
          <div><dt>Source IP</dt><dd>{event.sourceIp ?? "Not recorded"}</dd></div>
        </dl>
        <section className="auditMetadata" aria-labelledby={`metadata-${event.id}`}>
          <h3 id={`metadata-${event.id}`}>Immutable metadata</h3>
          <pre>{JSON.stringify(event.metadata, null, 2)}</pre>
        </section>
      </div>
    </details>
  );
}
