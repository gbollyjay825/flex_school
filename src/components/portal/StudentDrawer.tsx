"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { CheckCircle2, Download, Send, X } from "lucide-react";
import { useMemo, useState } from "react";

import { invoices, roster } from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";
import { usePortalStore } from "@/store/portal-store";

import { Avatar, PaymentHistory, StatusPill } from "./PortalUi";
import styles from "./portal.module.css";

export function StudentDrawer({ source }: { source: "invoice" | "student" }) {
  const invoiceId = usePortalStore((state) => state.selectedInvoiceId);
  const studentId = usePortalStore((state) => state.selectedStudentId);
  const close = usePortalStore((state) => state.closeDrawers);
  const [notice, setNotice] = useState<{
    recordKey: string;
    message: string;
  } | null>(null);

  const record = useMemo(() => {
    if (source === "invoice") {
      const invoice = invoices.find((item) => item.id === invoiceId);
      if (!invoice) return null;
      return {
        name: invoice.studentName,
        className: invoice.className,
        guardian: invoice.guardian,
        initials: invoice.initials,
        avatarColor: invoice.avatarColor,
        status: invoice.status,
        history: invoice.history,
        invoice,
      };
    }

    const student = roster.find((item) => item.id === studentId);
    if (!student) return null;
    return {
      name: student.name,
      className: student.className,
      guardian: student.guardian,
      initials: student.initials,
      avatarColor: student.avatarColor,
      status: student.status,
      history: student.history,
      invoice: null,
    };
  }, [invoiceId, source, studentId]);

  const recordKey = invoiceId ?? studentId ?? "";

  const downloadStatement = () => {
    if (!record) return;
    const lines = [
      "FLEX SCHOOL · GREENFIELD MODEL COLLEGE",
      `${record.name} · ${record.className}`,
      "Second Term · 2025/26",
      "",
      ...record.history.map(
        (event) =>
          `${event.date}  ${event.title}  ${event.detail}${event.amount === null ? "" : `  ${formatNaira(event.amount)}`}`,
      ),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${record.name.toLowerCase().replace(/\s+/g, "-")}-statement.txt`;
    link.click();
    URL.revokeObjectURL(url);
    setNotice({ recordKey, message: "Statement prepared for download." });
  };

  return (
    <Dialog.Root
      open={Boolean(record)}
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className={styles.drawerOverlay} />
        <Dialog.Content className={styles.drawerContent}>
          {record ? (
            <>
              <header className={styles.drawerHeader}>
                <Avatar
                  initials={record.initials}
                  color={record.avatarColor}
                  large
                />
                <div className={styles.drawerIdentity}>
                  <Dialog.Title className={styles.drawerName}>
                    {record.name}
                  </Dialog.Title>
                  <Dialog.Description className={styles.drawerSub}>
                    {record.className} · {record.guardian}
                  </Dialog.Description>
                </div>
                <StatusPill status={record.status} />
                <Dialog.Close className={styles.iconButton}>
                  <X size={14} />
                  <span className="sr-only">Close student details</span>
                </Dialog.Close>
              </header>

              <div className={styles.drawerBody}>
                {record.invoice ? (
                  <section className={styles.invoiceCard}>
                    <div className={styles.invoiceCardTop}>
                      <div className={styles.eyebrow}>Current invoice</div>
                      <div className={styles.invoiceRef}>
                        {record.invoice.reference}
                      </div>
                    </div>
                    <div className={styles.invoiceTotals}>
                      <div>
                        <div className={styles.invoiceMetricLabel}>BILLED</div>
                        <div className={styles.invoiceMetricValue}>
                          {formatNaira(record.invoice.billed)}
                        </div>
                      </div>
                      <div>
                        <div className={styles.invoiceMetricLabel}>PAID</div>
                        <div
                          className={`${styles.invoiceMetricValue} ${styles.invoiceMetricPaid}`}
                        >
                          {formatNaira(record.invoice.paid)}
                        </div>
                      </div>
                      <div>
                        <div className={styles.invoiceMetricLabel}>BALANCE</div>
                        <div className={styles.invoiceMetricValue}>
                          {formatNaira(record.invoice.balance)}
                        </div>
                      </div>
                    </div>
                    <div className={styles.virtualAccount}>
                      <div className={styles.invoiceMetricLabel}>
                        DEDICATED ACCOUNT · PROVIDUS
                      </div>
                      <div className={styles.virtualAccountNumber}>
                        {record.invoice.virtualAccount}
                      </div>
                    </div>
                  </section>
                ) : null}

                <PaymentHistory events={record.history} />

                <div className={styles.drawerActions}>
                  <button
                    type="button"
                    className={styles.secondaryButton}
                    onClick={downloadStatement}
                  >
                    <Download size={15} />
                    Download statement
                  </button>
                  <button
                    type="button"
                    className={styles.primaryButton}
                    onClick={() =>
                      setNotice({
                        recordKey,
                        message: `Reminder queued for ${record.guardian} via SMS and WhatsApp.`,
                      })
                    }
                  >
                    <Send size={15} />
                    Send reminder
                  </button>
                </div>

                {notice?.recordKey === recordKey ? (
                  <div className={styles.actionNotice} role="status">
                    <CheckCircle2 size={16} />
                    {notice.message}
                  </div>
                ) : null}
              </div>
            </>
          ) : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
