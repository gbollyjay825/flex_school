import Link from "next/link";
import { redirect } from "next/navigation";

import {
  EmptyState,
  StatusPill,
} from "@/components/portal/PortalUi";
import { PortalAccessState } from "@/components/portal/PortalAccessState";
import styles from "@/components/portal/portal.module.css";
import { formatKobo } from "@/lib/format";
import { visiblePortalNavigation } from "@/lib/portal-navigation";
import { getPortalContext } from "@/lib/server/portal-context";
import { getSchoolDashboard } from "@/lib/server/portal-domain";

function percentage(value: number): string {
  return new Intl.NumberFormat("en-NG", {
    maximumFractionDigits: 1,
    minimumFractionDigits: 0,
    style: "percent",
  }).format(value > 1 ? value / 100 : value);
}

export default async function DashboardPage() {
  const contextResult = await getPortalContext();
  if (contextResult.state !== "ready") {
    return (
      <PortalAccessState
        state={contextResult.state}
        message={contextResult.message}
        requestId={contextResult.requestId}
      />
    );
  }
  if (
    !contextResult.context.activeMembership.permission_codes.includes(
      "school.reporting.read",
    ) &&
    !contextResult.context.platformPermissionCodes.includes(
      "school.reporting.read",
    )
  ) {
    const firstPermittedDestination = visiblePortalNavigation(
      contextResult.context.activeMembership.permission_codes,
      contextResult.context.platformPermissionCodes,
    ).find((item) => item.href !== "/portal");
    if (firstPermittedDestination) {
      redirect(firstPermittedDestination.href);
    }
    return (
      <PortalAccessState
        state="forbidden"
        message="Your role does not permit access to the school dashboard."
      />
    );
  }
  const dashboard = await getSchoolDashboard();
  const ageing = dashboard.ageing;

  return (
    <div className={styles.domainStack}>
      <section className={styles.domainGrid} aria-label="School summary">
        <article className={styles.domainMetric}>
          <span>Active students</span>
          <strong>{dashboard.student_count.toLocaleString("en-NG")}</strong>
          <small>{dashboard.class_count.toLocaleString("en-NG")} classes</small>
        </article>
        <article className={styles.domainMetric}>
          <span>Amount billed</span>
          <strong>{formatKobo(dashboard.amount_billed_kobo)}</strong>
          <small>{dashboard.invoice_count.toLocaleString("en-NG")} invoices</small>
        </article>
        <article className={styles.domainMetric}>
          <span>Collected</span>
          <strong>{formatKobo(dashboard.amount_collected_kobo)}</strong>
          <small>{percentage(dashboard.collection_rate)} collection rate</small>
        </article>
        <article className={styles.domainMetric}>
          <span>Outstanding</span>
          <strong>{formatKobo(dashboard.outstanding_amount_kobo)}</strong>
          <small>{formatKobo(dashboard.overdue_amount_kobo)} overdue</small>
        </article>
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Receivables ageing</h2>
            <p>Server-calculated from live issued invoice balances.</p>
          </div>
          <Link className={styles.domainButtonSecondary} href="/portal/reconciliation">
            Review payments
          </Link>
        </div>
        <dl className={styles.domainDetails}>
          <div>
            <dt>Current</dt>
            <dd>{formatKobo(ageing.current_amount_kobo)}</dd>
          </div>
          <div>
            <dt>1–30 days</dt>
            <dd>{formatKobo(ageing.days_1_30_amount_kobo)}</dd>
          </div>
          <div>
            <dt>31–60 days</dt>
            <dd>{formatKobo(ageing.days_31_60_amount_kobo)}</dd>
          </div>
          <div>
            <dt>61–90 days</dt>
            <dd>{formatKobo(ageing.days_61_90_amount_kobo)}</dd>
          </div>
          <div>
            <dt>Over 90 days</dt>
            <dd>{formatKobo(ageing.over_90_days_amount_kobo)}</dd>
          </div>
          <div>
            <dt>Generated</dt>
            <dd>{new Date(dashboard.generated_at).toLocaleString("en-NG")}</dd>
          </div>
        </dl>
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Recent invoices</h2>
            <p>Latest persisted invoices across the active school.</p>
          </div>
          <Link className={styles.domainButtonSecondary} href="/portal/invoices">
            View all invoices
          </Link>
        </div>
        {dashboard.recent_invoices.length === 0 ? (
          <EmptyState title="No invoices yet">
            Publish a fee schedule and issue an invoice batch to begin collecting
            school fees.
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead>
                <tr>
                  <th>Invoice</th>
                  <th>Student</th>
                  <th>Due</th>
                  <th>Total</th>
                  <th>Balance</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.recent_invoices.map((invoice) => (
                  <tr key={invoice.id}>
                    <td>
                      <Link href={`/portal/invoices?invoice_id=${invoice.id}`}>
                        {invoice.invoice_number}
                      </Link>
                    </td>
                    <td>{invoice.student_name}</td>
                    <td>{invoice.due_date}</td>
                    <td>{formatKobo(invoice.total_amount_kobo)}</td>
                    <td>{formatKobo(invoice.balance_amount_kobo)}</td>
                    <td><StatusPill status={invoice.state} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
