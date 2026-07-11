"use client";

import * as Dialog from "@radix-ui/react-dialog";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileText,
  LoaderCircle,
  Send,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";

import { invoices, roster } from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";
import { usePortalStore } from "@/store/portal-store";

import { Avatar, cn, PaymentHistory, StatusPill } from "./PortalUi";
import styles from "./portal.module.css";

type PdfDownload = "invoice" | "statement";

type DrawerNotice = {
  recordKey: string;
  message: string;
  tone: "success" | "error";
};

export function StudentDrawer({ source }: { source: "invoice" | "student" }) {
  const invoiceId = usePortalStore((state) => state.selectedInvoiceId);
  const studentId = usePortalStore((state) => state.selectedStudentId);
  const close = usePortalStore((state) => state.closeDrawers);
  const [notice, setNotice] = useState<DrawerNotice | null>(null);
  const [pdfDownload, setPdfDownload] = useState<PdfDownload | null>(null);

  const record = useMemo(() => {
    if (source === "invoice") {
      const invoice = invoices.find((item) => item.id === invoiceId);
      if (!invoice) return null;
      const student = roster.find((item) => item.id === invoice.studentId);
      return {
        name: invoice.studentName,
        className: invoice.className,
        guardian: invoice.guardian,
        phone: student?.phone,
        initials: invoice.initials,
        avatarColor: invoice.avatarColor,
        status: invoice.status,
        history: invoice.history,
        invoice,
      };
    }

    const student = roster.find((item) => item.id === studentId);
    if (!student) return null;
    const invoice = student.invoiceId
      ? (invoices.find((item) => item.id === student.invoiceId) ?? null)
      : null;
    return {
      name: student.name,
      className: student.className,
      guardian: student.guardian,
      phone: student.phone,
      initials: student.initials,
      avatarColor: student.avatarColor,
      status: student.status,
      history: student.history,
      invoice,
    };
  }, [invoiceId, source, studentId]);

  const recordKey =
    source === "invoice" ? (invoiceId ?? "") : (studentId ?? "");
  const pdfBusy = pdfDownload !== null;

  const downloadPdf = async (kind: PdfDownload) => {
    if (!record || pdfBusy || (kind === "invoice" && !record.invoice)) return;

    setPdfDownload(kind);
    setNotice(null);

    try {
      const { downloadInvoicePdf, downloadStatementPdf } = await import(
        "@/lib/pdf-documents"
      );

      if (kind === "invoice" && record.invoice) {
        await downloadInvoicePdf(record.invoice);
      } else {
        await downloadStatementPdf({
          name: record.name,
          className: record.className,
          guardian: record.guardian,
          phone: record.phone,
          status: record.status,
          history: record.history,
          invoice: record.invoice,
        });
      }

      setNotice({
        recordKey,
        tone: "success",
        message:
          kind === "invoice"
            ? "Invoice PDF downloaded."
            : "Payment statement PDF downloaded.",
      });
    } catch (error) {
      console.error(`Unable to generate the ${kind} PDF.`, error);
      setNotice({
        recordKey,
        tone: "error",
        message: "We couldn't prepare that PDF. Please try again.",
      });
    } finally {
      setPdfDownload(null);
    }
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

                <div
                  className={styles.drawerActions}
                  aria-label="Document and reminder actions"
                >
                  {record.invoice ? (
                    <button
                      type="button"
                      className={cn(
                        styles.secondaryButton,
                        styles.pdfActionButton,
                        styles.invoicePdfButton,
                      )}
                      onClick={() => void downloadPdf("invoice")}
                      disabled={pdfBusy}
                      aria-busy={pdfDownload === "invoice"}
                    >
                      {pdfDownload === "invoice" ? (
                        <LoaderCircle
                          className={styles.buttonSpinner}
                          size={17}
                        />
                      ) : (
                        <FileText size={17} />
                      )}
                      <span className={styles.pdfActionCopy}>
                        <span className={styles.pdfActionTitle}>
                          {pdfDownload === "invoice"
                            ? "Preparing invoice…"
                            : "Invoice PDF"}
                        </span>
                        <span className={styles.pdfActionMeta}>
                          Fee bill &amp; account
                        </span>
                      </span>
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className={cn(
                      styles.secondaryButton,
                      styles.pdfActionButton,
                      !record.invoice && styles.drawerActionWide,
                    )}
                    onClick={() => void downloadPdf("statement")}
                    disabled={pdfBusy}
                    aria-busy={pdfDownload === "statement"}
                  >
                    {pdfDownload === "statement" ? (
                      <LoaderCircle
                        className={styles.buttonSpinner}
                        size={17}
                      />
                    ) : (
                      <Download size={17} />
                    )}
                    <span className={styles.pdfActionCopy}>
                      <span className={styles.pdfActionTitle}>
                        {pdfDownload === "statement"
                          ? "Preparing statement…"
                          : "Statement PDF"}
                      </span>
                      <span className={styles.pdfActionMeta}>
                        Recorded payment activity
                      </span>
                    </span>
                  </button>
                  <button
                    type="button"
                    className={cn(
                      styles.primaryButton,
                      styles.drawerReminderButton,
                    )}
                    disabled={pdfBusy}
                    onClick={() =>
                      setNotice({
                        recordKey,
                        tone: "success",
                        message: `Reminder queued for ${record.guardian} via SMS and WhatsApp.`,
                      })
                    }
                  >
                    <Send size={15} />
                    Send reminder
                  </button>
                </div>

                {notice?.recordKey === recordKey ? (
                  <div
                    className={cn(
                      styles.actionNotice,
                      notice.tone === "error" && styles.actionNoticeError,
                    )}
                    role={notice.tone === "error" ? "alert" : "status"}
                  >
                    {notice.tone === "error" ? (
                      <AlertCircle size={16} />
                    ) : (
                      <CheckCircle2 size={16} />
                    )}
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
