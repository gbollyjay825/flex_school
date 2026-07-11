"use client";

import { cn, formatCompactNaira } from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import { nextSettlement, settlements } from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";

export default function SettlementsPage() {
  return (
    <>
      <div className={styles.settlementTop}>
        <section className={styles.settlementHero}>
          <div className={styles.heroLabel}>NEXT SETTLEMENT</div>
          <div className={styles.settlementAmount}>₦2.94M</div>
          <div className={styles.settlementMeta}>
            <div>
              <div className={styles.metaLabel}>Arrives</div>
              <div className={styles.metaValue}>{nextSettlement.date}</div>
            </div>
            <div>
              <div className={styles.metaLabel}>Destination</div>
              <div className={styles.metaValue}>Providus •••• 4471</div>
            </div>
            <div>
              <div className={styles.metaLabel}>Status</div>
              <div className={cn(styles.metaValue, styles.scheduled)}>
                <span className={styles.liveDot} />
                Scheduled
              </div>
            </div>
          </div>
        </section>

        <section className={cn(styles.card, styles.batchCard)}>
          <h2 className={styles.cardTitle}>What&apos;s in this batch</h2>
          <div className={styles.batchList}>
            <div className={styles.batchRow}>
              <span>Parent payments</span>
              <strong>₦2.31M</strong>
            </div>
            <div className={styles.batchRow}>
              <span>FlexFees disbursements</span>
              <strong style={{ color: "var(--fs-blue-deep)" }}>₦0.66M</strong>
            </div>
            <div className={styles.batchRow}>
              <span>Collection fee (1%)</span>
              <strong style={{ color: "var(--fs-danger-dark)" }}>
                −₦29,700
              </strong>
            </div>
            <div className={cn(styles.batchRow, styles.batchNet)}>
              <span>Net to school</span>
              <strong style={{ color: "var(--fs-blue-deep)" }}>₦2.94M</strong>
            </div>
          </div>
        </section>
      </div>

      <section className={styles.tableCard} aria-label="Settlement history">
        <div className={cn(styles.tableHeader, styles.settlementHeader)}>
          <div>DATE</div>
          <div className={styles.alignRight}>GROSS</div>
          <div className={styles.alignRight}>FEES</div>
          <div className={styles.alignRight}>NET</div>
          <div className={styles.alignRight}>STATUS</div>
        </div>
        {settlements.map((settlement) => (
          <div
            className={cn(styles.tableRow, styles.settlementRow)}
            key={settlement.id}
          >
            <div className={styles.personName}>{settlement.date}</div>
            <div className={cn(styles.money, styles.alignRight)}>
              {formatCompactNaira(settlement.gross)}
            </div>
            <div className={cn(styles.mutedCell, styles.alignRight)}>
              {formatNaira(settlement.fees)}
            </div>
            <div
              className={cn(styles.money, styles.alignRight)}
              style={{ color: "var(--fs-success-dark)" }}
            >
              {formatCompactNaira(settlement.net)}
            </div>
            <div className={styles.alignRight}>
              <span className={cn(styles.statusPill, styles.tonePaid)}>
                {settlement.status}
              </span>
            </div>
          </div>
        ))}
      </section>
    </>
  );
}
