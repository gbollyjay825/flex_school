"use client";

import { Check } from "lucide-react";

import {
  historyKindMeta,
  type InvoiceStatus,
  type PaymentHistoryEvent,
} from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";

import styles from "./portal.module.css";

export const cn = (...classes: Array<string | false | null | undefined>) =>
  classes.filter(Boolean).join(" ");

export function formatCompactNaira(amount: number) {
  if (amount >= 1_000_000) {
    const millions = (amount / 1_000_000).toFixed(2).replace(/\.?0+$/, "");
    return `₦${millions}M`;
  }

  return formatNaira(amount);
}

export function Avatar({
  initials,
  color,
  large = false,
}: {
  initials: string;
  color: string;
  large?: boolean;
}) {
  const accessibleColor =
    {
      "#3e7cb1": "#356B99",
      "#de9a33": "#7C4F0B",
      "#22b573": "#116B41",
      "#2f8f6b": "#246B50",
      "#b0771a": "#7C4F0B",
    }[color.toLowerCase()] ?? color;

  return (
    <span
      className={cn(styles.avatar, large && styles.avatarLarge)}
      style={{ background: accessibleColor }}
      aria-hidden="true"
    >
      {initials}
    </span>
  );
}

const statusClass: Record<InvoiceStatus, string> = {
  Paid: styles.tonePaid,
  "Part paid": styles.tonePartPaid,
  Financed: styles.toneFinanced,
  Overdue: styles.toneOverdue,
  Sent: styles.toneSent,
};

export function StatusPill({ status }: { status: InvoiceStatus }) {
  return (
    <span className={cn(styles.statusPill, statusClass[status])}>{status}</span>
  );
}

export function PaymentHistory({
  events,
}: {
  events: PaymentHistoryEvent[];
}) {
  return (
    <div className={styles.historyCard}>
      <div className={styles.eyebrow}>Payment history</div>
      <div className={styles.historyList}>
        {events.map((event) => {
          const tone = historyKindMeta[event.kind];
          return (
            <div className={styles.historyRow} key={event.id}>
              <div className={styles.historyDate}>{event.date}</div>
              <span
                className={styles.historyDot}
                style={{
                  background: tone.foreground,
                  boxShadow: `0 0 0 3px ${tone.background}`,
                }}
                aria-hidden="true"
              />
              <div className={styles.historyMain}>
                <div className={styles.historyTitle}>{event.title}</div>
                <div className={styles.historySub}>{event.detail}</div>
              </div>
              {event.amount !== null ? (
                <div
                  className={styles.historyAmount}
                  style={{
                    color:
                      event.kind === "pay"
                        ? "var(--fs-success-dark)"
                        : event.kind === "finance"
                          ? "var(--fs-blue-deep)"
                          : "var(--fs-ink)",
                  }}
                >
                  {formatNaira(event.amount)}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function CheckTile({ size = 16 }: { size?: number }) {
  return (
    <span className={styles.checkTile} aria-hidden="true">
      <Check size={size} strokeWidth={2.8} />
    </span>
  );
}
