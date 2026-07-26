import Link from "next/link";

import { refreshPaymentReadinessAction } from "@/app/portal/_actions/payments";
import {
  EmptyState,
  PageNotice,
  PaginationLinks,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import { formatKobo } from "@/lib/format";
import {
  firstSearchValue,
  portalReturnTo,
  type PageSearchParams,
} from "@/lib/search-params";
import { hasPortalPermission } from "@/lib/portal-permissions";
import {
  getPaymentAccountReadiness,
  getSettlement,
  getSettlements,
} from "@/lib/server/payments-domain";
import { requirePortalContext } from "@/lib/server/portal-context";

export default async function SettlementsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const cursor = firstSearchValue(params, "cursor");
  const status = firstSearchValue(params, "status");
  const settlementId = firstSearchValue(params, "settlement_id");
  const context = await requirePortalContext();
  const canManagePayments = hasPortalPermission(
    context,
    "school.payments.manage",
  );
  const [readiness, settlements, selected] = await Promise.all([
    getPaymentAccountReadiness(),
    getSettlements({ cursor, status }),
    settlementId ? getSettlement(settlementId) : Promise.resolve(null),
  ]);
  const mutationId = crypto.randomUUID();
  const returnTo = portalReturnTo("/portal/settlements", params);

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
            <h2>Paystack account readiness</h2>
            <p>Provider-derived verification is required before school activation and settlement.</p>
          </div>
          {canManagePayments ? (
            <form action={refreshPaymentReadinessAction}>
              <input type="hidden" name="mutation_id" value={mutationId} />
              <input type="hidden" name="return_to" value={returnTo} />
              <button className={styles.domainButtonSecondary} type="submit">Refresh from Paystack</button>
            </form>
          ) : null}
        </div>
        {readiness ? (
          <dl className={styles.domainDetails}>
            <div><dt>Overall</dt><dd><StatusPill status={readiness.settlement_ready ? "ready" : "not_ready"} /></dd></div>
            <div><dt>Active</dt><dd>{readiness.active ? "Yes" : "No"}</dd></div>
            <div><dt>Verified</dt><dd>{readiness.is_verified ? "Yes" : "No"}</dd></div>
            <div><dt>Currency</dt><dd>{readiness.currency}</dd></div>
            <div><dt>Schedule</dt><dd>{readiness.settlement_schedule}</dd></div>
            <div><dt>Checked</dt><dd>{new Date(readiness.checked_at).toLocaleString("en-NG")}</dd></div>
          </dl>
        ) : (
          <EmptyState title="Readiness has not been checked">
            {canManagePayments
              ? "Refresh from Paystack. FlexSchools will not infer or fabricate the account state."
              : "No provider-derived readiness snapshot is available."}
          </EmptyState>
        )}
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Settlement snapshots</h2><p>Amounts and transaction membership are provider-derived and read-only.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>Provider status<input name="status" defaultValue={status} placeholder="success, pending…" /></label>
          <button className={styles.domainButtonSecondary} type="submit">Apply</button>
        </form>
        {settlements.items.length === 0 ? (
          <EmptyState title="No settlements">Snapshots appear after the scheduled Paystack synchronization.</EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Provider settlement</th><th>Date</th><th>Gross</th><th>Fees</th><th>Transactions</th><th>Status</th></tr></thead>
              <tbody>{settlements.items.map((item) => (
                <tr key={item.id}>
                  <td><Link href={`/portal/settlements?settlement_id=${item.id}`}>{item.provider_settlement_id}</Link></td>
                  <td>{item.settlement_date ? new Date(item.settlement_date).toLocaleString("en-NG") : "Pending"}</td><td>{formatKobo(item.amount_kobo)}</td>
                  <td>{formatKobo(item.fees_kobo)}</td><td>{item.transaction_count}</td>
                  <td><StatusPill status={item.status} /></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/settlements"
          hasMore={settlements.has_more}
          nextCursor={settlements.next_cursor}
          query={{ status }}
        />
      </section>

      {selected ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div><h2>Settlement {selected.provider_settlement_id}</h2><p>Captured {new Date(selected.captured_at).toLocaleString("en-NG")}</p></div>
            <StatusPill status={selected.status} />
          </div>
          <dl className={styles.domainDetails}>
            <div><dt>Gross amount</dt><dd>{formatKobo(selected.amount_kobo)}</dd></div>
            <div><dt>Provider fees</dt><dd>{formatKobo(selected.fees_kobo)}</dd></div>
            <div><dt>Expected net</dt><dd>{formatKobo(selected.amount_kobo - selected.fees_kobo)}</dd></div>
          </dl>
          {selected.transactions.length > 0 ? (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <caption>Provider settlement transactions</caption>
                <thead><tr><th>Reference</th><th>Paid</th><th>Gross</th><th>Fees</th><th>Net</th></tr></thead>
                <tbody>{selected.transactions.map((transaction) => (
                  <tr key={transaction.id}>
                    <td>{transaction.reference}</td>
                    <td>{transaction.paid_at ? new Date(transaction.paid_at).toLocaleString("en-NG") : "Not provided"}</td>
                    <td>{formatKobo(transaction.gross_amount_kobo)}</td>
                    <td>{formatKobo(transaction.fees_kobo)}</td>
                    <td>{formatKobo(transaction.net_amount_kobo)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
