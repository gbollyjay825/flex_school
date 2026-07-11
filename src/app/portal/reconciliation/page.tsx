"use client";

import { AlertTriangle, Check, CheckCircle2 } from "lucide-react";
import { useState } from "react";

import { CheckTile, cn } from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import { invoices, reconException, reconFeed } from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";

export default function ReconciliationPage() {
  const [matching, setMatching] = useState(false);
  const [matched, setMatched] = useState(false);
  const [invoiceId, setInvoiceId] = useState(invoices[1]?.id ?? "");

  const chosenInvoice = invoices.find((invoice) => invoice.id === invoiceId);

  return (
    <>
      <div className={styles.metricGrid}>
        <section className={cn(styles.card, styles.metricCard)}>
          <div className={styles.metricLabel}>Auto-match rate</div>
          <div className={styles.metricLine}>
            <span className={styles.metricValue}>
              {matched ? "100%" : "99.7%"}
            </span>
            <span className={styles.metricSub}>
              {matched
                ? "312 of 312 matched"
                : "311 of 312 matched with no manual entry"}
            </span>
          </div>
        </section>
        <section className={cn(styles.card, styles.metricCard)}>
          <div className={styles.metricLabel}>In exceptions</div>
          <div className={styles.metricLine}>
            <span
              className={cn(
                styles.metricValue,
                !matched && styles.metricValueDanger,
              )}
            >
              {matched ? "₦0" : formatNaira(reconException.amount)}
            </span>
            <span className={styles.metricSub}>
              {matched ? "All items resolved" : "1 item needs a human"}
            </span>
          </div>
        </section>
      </div>

      {!matched ? (
        <section className={styles.exceptionCard}>
          <div className={styles.exceptionRow}>
            <span className={styles.warningTile}>
              <AlertTriangle size={19} strokeWidth={1.9} />
            </span>
            <div className={styles.exceptionMain}>
              <div className={styles.exceptionTitle}>
                Unmatched transfer · {formatNaira(reconException.amount)}
              </div>
              <div className={styles.exceptionSub}>
                Transfer · GTBank · sender name doesn&apos;t match any open
                invoice
              </div>
            </div>
            <button
              type="button"
              className={styles.primaryButton}
              style={{ background: "var(--fs-ink)" }}
              onClick={() => setMatching((value) => !value)}
            >
              Find matching invoice
            </button>
          </div>

          {matching ? (
            <div className={styles.matchingPanel}>
              <label className={styles.matchingField}>
                <span className={styles.fieldLabel}>Open invoice</span>
                <select
                  className={styles.selectField}
                  value={invoiceId}
                  onChange={(event) => setInvoiceId(event.target.value)}
                >
                  {invoices
                    .filter((invoice) => invoice.balance > 0)
                    .map((invoice) => (
                      <option key={invoice.id} value={invoice.id}>
                        {invoice.studentName} · {invoice.reference} ·{" "}
                        {formatNaira(invoice.balance)} balance
                      </option>
                    ))}
                </select>
              </label>
              <button
                type="button"
                className={styles.primaryButton}
                disabled={!chosenInvoice}
                onClick={() => setMatched(true)}
              >
                <Check size={15} />
                Match transfer
              </button>
            </div>
          ) : null}
        </section>
      ) : (
        <div className={styles.actionNotice} role="status">
          <CheckCircle2 size={17} />
          Transfer matched to {chosenInvoice?.studentName}. The ledger is now
          fully reconciled.
        </div>
      )}

      <section className={cn(styles.card, styles.activityCard)}>
        <div className={styles.activityHeader}>
          <div className={styles.activityTitle}>
            Matched today <span>· no bursar action needed</span>
          </div>
        </div>
        {reconFeed.map((payment) => (
          <div className={styles.reconRow} key={payment.id}>
            <CheckTile size={17} />
            <div className={styles.activityMain}>
              <div className={styles.activityName}>{payment.studentName}</div>
              <div className={styles.activityMeta}>{payment.method}</div>
            </div>
            <div className={styles.reconRef}>{payment.reference}</div>
            <div className={cn(styles.money, styles.reconAmount)}>
              {formatNaira(payment.amount)}
            </div>
          </div>
        ))}
      </section>
    </>
  );
}
