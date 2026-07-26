import Link from "next/link";

import {
  confirmStudentImportAction,
  uploadStudentImportAction,
} from "@/app/portal/_actions/domain";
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
import {
  getStudentImport,
  getStudentImportRows,
  getStudentImports,
} from "@/lib/server/portal-domain";

function readableJson(value: unknown): string {
  if (!value) return "—";
  try {
    return JSON.stringify(value);
  } catch {
    return "Unavailable";
  }
}

export default async function StudentImportsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const cursor = firstSearchValue(params, "cursor");
  const importId = firstSearchValue(params, "import_id");
  const rowStatus = firstSearchValue(params, "row_status");
  const rowCursor = firstSearchValue(params, "row_cursor");
  const [imports, selected, rows] = await Promise.all([
    getStudentImports({ cursor }),
    importId ? getStudentImport(importId) : Promise.resolve(null),
    importId
      ? getStudentImportRows(importId, {
          cursor: rowCursor,
          status: rowStatus,
        })
      : Promise.resolve(null),
  ]);
  const returnTo = portalReturnTo("/portal/imports", params);
  const mutationId = crypto.randomUUID();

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
            <h2>Upload student CSV</h2>
            <p>Uploads are normalized and validated before an atomic confirmation.</p>
          </div>
          <a className={styles.domainButtonSecondary} href="/portal/downloads/import-template">
            Download template
          </a>
        </div>
        <form action={uploadStudentImportAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label className={styles.domainFormWide}>
            CSV file
            <input name="file" type="file" accept=".csv,text/csv" required />
          </label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Upload and validate</button>
          </div>
        </form>
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Import jobs</h2><p>Persisted processing and confirmation state.</p></div>
        </div>
        {imports.items.length === 0 ? (
          <EmptyState title="No imports">Upload the first CSV above.</EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>File</th><th>Progress</th><th>Valid</th><th>Errors</th><th>Status</th></tr></thead>
              <tbody>{imports.items.map((job) => (
                <tr key={job.id}>
                  <td><Link href={`/portal/imports?import_id=${job.id}`}>{job.source_filename}</Link></td>
                  <td>{job.progress_percent}% ({job.processed_rows ?? 0}/{job.total_rows ?? 0})</td>
                  <td>{job.valid_rows ?? 0}</td>
                  <td>{job.error_rows ?? 0}</td>
                  <td><StatusPill status={job.status ?? "queued"} /></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/imports"
          hasMore={imports.has_more}
          nextCursor={imports.next_cursor}
        />
      </section>

      {selected ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div>
              <h2>Preview: {selected.source_filename}</h2>
              <p>Preview version {selected.preview_version || "pending"}</p>
            </div>
            <div className={styles.domainInlineActions}>
              {(selected.error_rows ?? 0) > 0 ? (
                <a
                  className={styles.domainButtonSecondary}
                  href={`/portal/downloads/imports/${selected.id}/errors`}
                >
                  Download row errors
                </a>
              ) : null}
              {selected.status === "preview_ready" ? (
                <form action={confirmStudentImportAction}>
                  <input type="hidden" name="mutation_id" value={mutationId} />
                  <input type="hidden" name="return_to" value={returnTo} />
                  <input type="hidden" name="import_id" value={selected.id} />
                  <input type="hidden" name="preview_version" value={selected.preview_version} />
                  <button className={styles.domainButton} type="submit">
                    Confirm atomic import
                  </button>
                </form>
              ) : null}
            </div>
          </div>
          {rows && rows.items.length > 0 ? (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <thead><tr><th>Row</th><th>Status</th><th>Proposed action</th><th>Normalized data</th><th>Errors</th></tr></thead>
                <tbody>{rows.items.map((row) => (
                  <tr key={row.id}>
                    <td>{row.row_number}</td>
                    <td><StatusPill status={row.status} /></td>
                    <td>{row.proposed_action || "—"}</td>
                    <td><code>{readableJson(row.normalized_data)}</code></td>
                    <td><code>{readableJson(row.errors)}</code></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : (
            <EmptyState title="Preview is not ready">
              Refresh this page while the worker validates the upload.
            </EmptyState>
          )}
          {rows ? (
            <PaginationLinks
              basePath="/portal/imports"
              cursorParam="row_cursor"
              hasMore={rows.has_more}
              nextCursor={rows.next_cursor}
              query={{
                cursor,
                import_id: selected.id,
                row_status: rowStatus,
              }}
            />
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
