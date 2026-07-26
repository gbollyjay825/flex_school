import { createReportExportAction } from "@/app/portal/_actions/domain";
import {
  EmptyState,
  PageNotice,
  PaginationLinks,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import {
  firstSearchValue,
  portalReturnTo,
  type PageSearchParams,
} from "@/lib/search-params";
import { hasPortalPermission } from "@/lib/portal-permissions";
import { getReportExports } from "@/lib/server/portal-domain";
import { requirePortalContext } from "@/lib/server/portal-context";

export default async function ReportsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const cursor = firstSearchValue(params, "cursor");
  const context = await requirePortalContext();
  const reportOptions = [
    hasPortalPermission(context, "school.students.read")
      ? { label: "Students", value: "students" }
      : null,
    hasPortalPermission(context, "school.invoices.read")
      ? { label: "Invoices", value: "invoices" }
      : null,
    hasPortalPermission(context, "school.audit.export") ||
    hasPortalPermission(context, "platform.audit.export")
      ? { label: "Audit log", value: "audit" }
      : null,
  ].filter((option): option is { label: string; value: string } => option !== null);
  const exports = await getReportExports({ cursor });
  const mutationId = crypto.randomUUID();
  const returnTo = portalReturnTo("/portal/reports", params);

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />
      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Create export</h2>
            <p>
              Exports are queued with a fixed request-time inclusion cutoff.
              Field values are read when the worker generates the file.
            </p>
          </div>
        </div>
        {reportOptions.length > 0 ? (
          <form action={createReportExportAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label>Report
            <select name="report_type" defaultValue={reportOptions[0].value}>
              {reportOptions.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
          <label>From date<input name="date_from" type="date" /></label>
          <label>To date<input name="date_to" type="date" /></label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Queue CSV export</button>
          </div>
          </form>
        ) : (
          <EmptyState title="No export types available">
            Your role can view export history but cannot create an export for
            the available report types.
          </EmptyState>
        )}
      </section>
      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Export history</h2><p>Files are private, checksum-backed, and expire automatically.</p></div>
        </div>
        {exports.items.length === 0 ? (
          <EmptyState title="No exports">Queue the first report above.</EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Report</th><th>Request cutoff</th><th>Rows</th><th>Size</th><th>Status</th><th>Download</th></tr></thead>
              <tbody>{exports.items.map((item) => (
                <tr key={item.id}>
                  <td>{item.report_type}</td>
                  <td>{new Date(item.snapshot_at).toLocaleString("en-NG")}</td>
                  <td>{item.row_count.toLocaleString("en-NG")}</td>
                  <td>{item.size_bytes ? `${Math.ceil(item.size_bytes / 1024)} KB` : "—"}</td>
                  <td><StatusPill status={item.status} /></td>
                  <td>{item.download_ready ? (
                    <a href={`/portal/downloads/reports/${item.id}`}>Download CSV</a>
                  ) : item.failure_message || "Processing"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/reports"
          hasMore={exports.has_more}
          nextCursor={exports.next_cursor}
        />
      </section>
    </div>
  );
}
