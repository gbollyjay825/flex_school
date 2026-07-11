"use client";

import { ArrowRight, Check, ShieldCheck } from "lucide-react";
import Link from "next/link";

import { FlexFeesMark } from "@/components/brand";
import {
  agingBuckets,
  dashboardMetrics,
  nextSettlement,
  reconFeed,
} from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";
import { usePortalStore } from "@/store/portal-store";

import {
  CheckTile,
  cn,
  formatCompactNaira,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";

export default function DashboardPage() {
  const setInvoiceFilter = usePortalStore((state) => state.setInvoiceFilter);

  return (
    <>
      <section className={styles.dashboardHero}>
        <div className={styles.heroInner}>
          <div>
            <div className={styles.heroLabelRow}>
              <span className={styles.heroLabel}>COLLECTED · SECOND TERM</span>
              <span className={styles.growthPill}>
                +{dashboardMetrics.termChangePercentage}% vs last term
              </span>
            </div>
            <div className={styles.collectionFigure}>
              <span className={styles.collectionAmount}>
                {formatCompactNaira(dashboardMetrics.collected)}
              </span>
              <span className={styles.collectionSub}>
                of {formatCompactNaira(dashboardMetrics.billed)} billed ·{" "}
                {dashboardMetrics.collectedPercentage}%
              </span>
            </div>
            <div
              className={styles.progressTrack}
              role="img"
              aria-label="74 percent paid direct and 8 percent via FlexFees"
            >
              <span className={styles.progressPaid} />
              <span className={styles.progressFinanced} />
            </div>
            <div className={styles.legend}>
              <span className={styles.legendItem}>
                <span
                  className={styles.legendDot}
                  style={{ background: "var(--fs-success)" }}
                />
                Paid direct <b>₦35.52M</b>
              </span>
              <span className={styles.legendItem}>
                <span
                  className={styles.legendDot}
                  style={{ background: "var(--fs-blue)" }}
                />
                Via FlexFees <b>₦4.12M</b>
              </span>
              <span className={styles.legendItem}>
                <span
                  className={styles.legendDot}
                  style={{ background: "rgba(255,255,255,.25)" }}
                />
                Outstanding <b>₦8.61M</b>
              </span>
            </div>
          </div>

          <div className={styles.heroStats}>
            <div className={styles.heroStat}>
              <div className={styles.heroStatLabel}>BILLED</div>
              <div className={styles.heroStatValue}>₦48.25M</div>
              <div className={styles.heroStatSub}>312 invoices</div>
            </div>
            <div className={styles.heroStat}>
              <div className={styles.heroStatLabel}>OUTSTANDING</div>
              <div
                className={styles.heroStatValue}
                style={{ color: "var(--fs-peach)" }}
              >
                ₦8.61M
              </div>
              <div className={styles.heroStatSub}>47 invoices open</div>
            </div>
            <div className={styles.heroStat}>
              <div className={styles.heroStatLabel}>FINANCED</div>
              <div
                className={styles.heroStatValue}
                style={{ color: "#9db6ff" }}
              >
                ₦4.12M
              </div>
              <div className={styles.heroStatSub}>
                via FlexFees · 26 parents
              </div>
            </div>
            <div className={styles.heroStat}>
              <div className={styles.heroStatLabel}>NEXT SETTLEMENT</div>
              <div
                className={styles.heroStatValue}
                style={{ color: "var(--fs-success-light)" }}
              >
                ₦2.94M
              </div>
              <div className={styles.heroStatSub}>
                {nextSettlement.date} · Providus ····4471
              </div>
            </div>
          </div>
        </div>
      </section>

      <div className={styles.dashboardGrid}>
        <section className={styles.impactCard}>
          <div className={styles.impactTag}>
            <span
              style={{
                display: "grid",
                placeItems: "center",
                width: 18,
                height: 18,
                borderRadius: 5,
                background: "#fff",
                color: "var(--fs-blue)",
              }}
            >
              <FlexFeesMark size={11} />
            </span>
            FlexFees impact
          </div>
          <div className={styles.impactTitle}>₦4.12M recovered</div>
          <p className={styles.impactText}>
            26 parents split their invoice this term. Your school was paid 100%
            on day one — money that would otherwise sit unpaid.
          </p>
          <div className={styles.impactStats}>
            <div>
              <div className={styles.impactStatValue}>26</div>
              <div className={styles.impactStatLabel}>parents financed</div>
            </div>
            <div>
              <div className={styles.impactStatValue}>100%</div>
              <div className={styles.impactStatLabel}>settled day one</div>
            </div>
            <div>
              <div className={styles.impactStatValue}>0</div>
              <div className={styles.impactStatLabel}>kids sent home</div>
            </div>
          </div>
          <Link
            href="/portal/invoices"
            className={styles.whiteButton}
            onClick={() => setInvoiceFilter("financed")}
          >
            See financed invoices
            <ArrowRight size={14} />
          </Link>
        </section>

        <section className={cn(styles.card, styles.agingCard)}>
          <h2 className={styles.cardTitle}>Outstanding by age</h2>
          <div className={styles.agingList}>
            {agingBuckets.map((bucket) => (
              <div key={bucket.id}>
                <div className={styles.agingLabel}>
                  <span>{bucket.label}</span>
                  <strong
                    style={
                      bucket.label === "30+ days"
                        ? { color: "var(--fs-danger-dark)" }
                        : undefined
                    }
                  >
                    {formatCompactNaira(bucket.amount)}
                  </strong>
                </div>
                <div className={styles.agingTrack}>
                  <div
                    className={styles.agingFill}
                    style={{
                      width: `${bucket.percentage}%`,
                      background: bucket.color,
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
          <Link
            href="/portal/reconciliation"
            className={cn(styles.secondaryButton, styles.fullButton)}
          >
            Chase overdue
            <ArrowRight size={14} />
          </Link>
        </section>
      </div>

      <section className={cn(styles.card, styles.activityCard)}>
        <div className={styles.activityHeader}>
          <div className={styles.activityTitle}>
            Recent payments <span>· auto-reconciled</span>
          </div>
          <Link href="/portal/reconciliation" className={styles.textButton}>
            View ledger
          </Link>
        </div>
        {reconFeed.map((payment) => (
          <div className={styles.activityRow} key={payment.id}>
            <CheckTile />
            <div className={styles.activityMain}>
              <div className={styles.activityName}>{payment.studentName}</div>
              <div className={styles.activityMeta}>
                {payment.method} · matched to {payment.reference}
              </div>
            </div>
            <div className={styles.money}>{formatNaira(payment.amount)}</div>
          </div>
        ))}
        <div className="sr-only">
          <Check /> <ShieldCheck />
        </div>
      </section>
    </>
  );
}
