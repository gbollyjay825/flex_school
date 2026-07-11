import type { jsPDF } from "jspdf";
import type { HookData } from "jspdf-autotable";
import type {
  Invoice,
  InvoiceStatus,
  PaymentHistoryEvent,
} from "@/lib/portal-fixtures";
import { feeClasses, totalForFeeClass } from "@/lib/portal-fixtures";

type RGB = readonly [number, number, number];

export interface InvoiceLineItem {
  description: string;
  quantity: number;
  unitAmount: number;
  amount: number;
}

export interface StatementPdfRecord {
  name: string;
  className: string;
  guardian: string;
  phone?: string;
  status: InvoiceStatus;
  history: PaymentHistoryEvent[];
  invoice?: Invoice | null;
}

type PdfWithTable = jsPDF & { lastAutoTable?: { finalY: number } };

const PAGE = {
  width: 595.28,
  height: 841.89,
  margin: 42,
  footerY: 808,
};

const CONTENT_WIDTH = PAGE.width - PAGE.margin * 2;
const CONTENT_BOTTOM = PAGE.footerY - 28;

const COLOR = {
  ink: [11, 21, 51] as RGB,
  body: [27, 36, 68] as RGB,
  secondary: [90, 103, 133] as RGB,
  muted: [102, 113, 141] as RGB,
  faint: [154, 163, 190] as RGB,
  blue: [43, 92, 246] as RGB,
  blueDeep: [30, 67, 196] as RGB,
  bluePale: [238, 242, 254] as RGB,
  canvas: [245, 247, 255] as RGB,
  track: [228, 232, 245] as RGB,
  success: [34, 181, 115] as RGB,
  successDark: [17, 107, 65] as RGB,
  successPale: [231, 246, 238] as RGB,
  warningDark: [124, 79, 11] as RGB,
  warningPale: [250, 237, 213] as RGB,
  dangerDark: [162, 59, 35] as RGB,
  dangerPale: [246, 228, 221] as RGB,
  white: [255, 255, 255] as RGB,
};

let fontPromise: Promise<{ regular: string; bold: string }> | null = null;

const money = (amount: number) =>
  `₦${Math.round(amount).toLocaleString("en-NG")}`;

const cleanText = (value: string) =>
  value
    .normalize("NFC")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "")
    .replace(/[–—]/g, "-");

const slugify = (value: string) =>
  value
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");

const localIsoDate = (date: Date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

const displayDate = (date: Date) =>
  date.toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });

export const invoicePdfFilename = (invoice: Invoice) =>
  `greenfield_invoice_${invoice.reference}_${slugify(invoice.studentName)}_2025-26-T2.pdf`;

export const statementPdfFilename = (record: StatementPdfRecord, now = new Date()) =>
  `greenfield_statement_${slugify(record.name)}_2025-26_as-of-${localIsoDate(now)}.pdf`;

export function getInvoiceLineItems(invoice: Invoice): InvoiceLineItem[] {
  const feeClass = feeClasses.find(
    (candidate) =>
      candidate.ng === invoice.className || candidate.yr === invoice.className,
  );

  if (feeClass && totalForFeeClass(feeClass) === invoice.billed) {
    return feeClass.items.map((item) => ({
      description: item.name,
      quantity: 1,
      unitAmount: item.amount,
      amount: item.amount,
    }));
  }

  return [
    {
      description: "Second Term school fees",
      quantity: 1,
      unitAmount: invoice.billed,
      amount: invoice.billed,
    },
  ];
}

const arrayBufferToBase64 = (buffer: ArrayBuffer) => {
  const bytes = new Uint8Array(buffer);
  const parts: string[] = [];
  const chunkSize = 16_384;

  for (let index = 0; index < bytes.length; index += chunkSize) {
    parts.push(
      String.fromCharCode(
        ...Array.from(bytes.subarray(index, index + chunkSize)),
      ),
    );
  }

  return window.btoa(parts.join(""));
};

const loadFonts = () => {
  if (!fontPromise) {
    fontPromise = Promise.all([
      fetch("/fonts/noto-sans-400.ttf"),
      fetch("/fonts/noto-sans-700.ttf"),
    ]).then(async ([regularResponse, boldResponse]) => {
      if (!regularResponse.ok || !boldResponse.ok) {
        throw new Error("Unable to load the PDF font assets.");
      }

      const [regular, bold] = await Promise.all([
        regularResponse.arrayBuffer(),
        boldResponse.arrayBuffer(),
      ]);

      return {
        regular: arrayBufferToBase64(regular),
        bold: arrayBufferToBase64(bold),
      };
    }).catch((error) => {
      fontPromise = null;
      throw error;
    });
  }

  return fontPromise;
};

const createDocument = async () => {
  const [{ jsPDF }, { default: autoTable }, fonts] = await Promise.all([
    import("jspdf"),
    import("jspdf-autotable"),
    loadFonts(),
  ]);

  const doc = new jsPDF({
    orientation: "portrait",
    unit: "pt",
    format: "a4",
    compress: true,
    putOnlyUsedFonts: true,
  });

  doc.addFileToVFS("NotoSans-Regular.ttf", fonts.regular);
  doc.addFont("NotoSans-Regular.ttf", "NotoSans", "normal", "Identity-H");
  doc.addFileToVFS("NotoSans-Bold.ttf", fonts.bold);
  doc.addFont("NotoSans-Bold.ttf", "NotoSans", "bold", "Identity-H");
  doc.setFont("NotoSans", "normal");

  return { doc, autoTable };
};

const setFill = (doc: jsPDF, color: RGB) => doc.setFillColor(...color);
const setText = (doc: jsPDF, color: RGB) => doc.setTextColor(...color);
const setDraw = (doc: jsPDF, color: RGB) => doc.setDrawColor(...color);

const drawSchoolMark = (doc: jsPDF, x: number, y: number, size = 38) => {
  const scale = size / 38;
  const scaled = (value: number) => value * scale;

  setFill(doc, COLOR.blue);
  doc.roundedRect(x, y, size, size, scaled(10), scaled(10), "F");

  setFill(doc, COLOR.white);
  const centerX = x + size / 2;
  const capY = y + scaled(10);
  doc.triangle(
    centerX,
    capY,
    x + scaled(8),
    y + scaled(17),
    centerX,
    y + scaled(24),
    "F",
  );
  doc.triangle(
    centerX,
    capY,
    x + size - scaled(8),
    y + scaled(17),
    centerX,
    y + scaled(24),
    "F",
  );
  doc.setLineWidth(scaled(1.35));
  setDraw(doc, COLOR.white);
  doc.line(x + scaled(11), y + scaled(22), x + scaled(11), y + scaled(27));
  doc.line(x + scaled(11), y + scaled(27), centerX, y + scaled(31));
  doc.line(centerX, y + scaled(31), x + size - scaled(11), y + scaled(27));
  doc.line(
    x + size - scaled(11),
    y + scaled(27),
    x + size - scaled(11),
    y + scaled(22),
  );
};

const statusColors = (status: InvoiceStatus) => {
  switch (status) {
    case "Paid":
      return { foreground: COLOR.successDark, background: COLOR.successPale };
    case "Part paid":
      return { foreground: COLOR.warningDark, background: COLOR.warningPale };
    case "Financed":
      return { foreground: COLOR.blueDeep, background: COLOR.bluePale };
    case "Overdue":
      return { foreground: COLOR.dangerDark, background: COLOR.dangerPale };
    default:
      return { foreground: COLOR.body, background: COLOR.track };
  }
};

const drawStatusPill = (
  doc: jsPDF,
  status: InvoiceStatus,
  right: number,
  y: number,
) => {
  doc.setFont("NotoSans", "bold");
  doc.setFontSize(9);
  const width = doc.getTextWidth(status) + 20;
  const colors = statusColors(status);
  setFill(doc, colors.background);
  doc.roundedRect(right - width, y, width, 22, 11, 11, "F");
  setText(doc, colors.foreground);
  doc.text(status, right - width / 2, y + 14.5, { align: "center" });
};

const drawDocumentHeader = (
  doc: jsPDF,
  title: string,
  reference: string,
  status?: InvoiceStatus,
) => {
  setFill(doc, COLOR.ink);
  doc.rect(0, 0, PAGE.width, 122, "F");
  setFill(doc, [24, 46, 104]);
  doc.circle(PAGE.width - 34, -4, 82, "F");
  setFill(doc, [31, 63, 154]);
  doc.circle(PAGE.width - 3, 42, 42, "F");

  drawSchoolMark(doc, PAGE.margin, 31);
  setText(doc, COLOR.white);
  doc.setFont("NotoSans", "bold");
  doc.setFontSize(15);
  doc.text("Greenfield Model College", 91, 47);
  doc.setFont("NotoSans", "normal");
  doc.setFontSize(9);
  setText(doc, [185, 197, 229]);
  doc.text("Second Term / 2025-26 Academic Session", 91, 64);
  doc.text("Powered by Flex School", 91, 79);

  setText(doc, COLOR.white);
  doc.setFont("NotoSans", "bold");
  if (title === "PAYMENT ACTIVITY STATEMENT") {
    doc.setFontSize(14.5);
    doc.text("PAYMENT ACTIVITY", PAGE.width - PAGE.margin, 39, {
      align: "right",
    });
    doc.text("STATEMENT", PAGE.width - PAGE.margin, 57, { align: "right" });
  } else {
    doc.setFontSize(20);
    doc.text(title, PAGE.width - PAGE.margin, 48, { align: "right" });
  }
  doc.setFont("NotoSans", "normal");
  doc.setFontSize(9);
  setText(doc, [185, 197, 229]);
  doc.text(cleanText(reference), PAGE.width - PAGE.margin, 72, {
    align: "right",
  });

  if (status) drawStatusPill(doc, status, PAGE.width - PAGE.margin, 82);

  return 146;
};

const drawContinuationHeader = (
  doc: jsPDF,
  title: string,
  reference: string,
) => {
  setFill(doc, COLOR.ink);
  doc.rect(0, 0, PAGE.width, 46, "F");
  drawSchoolMark(doc, PAGE.margin, 9, 27);
  setText(doc, COLOR.white);
  doc.setFont("NotoSans", "bold");
  doc.setFontSize(10.5);
  doc.text(title, 79, 22);
  doc.setFont("NotoSans", "normal");
  doc.setFontSize(8);
  setText(doc, [185, 197, 229]);
  doc.text(cleanText(`${reference} - continued`), 79, 34);
};

const drawLabel = (doc: jsPDF, label: string, x: number, y: number) => {
  doc.setFont("NotoSans", "bold");
  doc.setFontSize(7.5);
  setText(doc, COLOR.muted);
  doc.text(label.toUpperCase(), x, y);
};

const drawIdentityCards = (
  doc: jsPDF,
  record: Pick<StatementPdfRecord, "name" | "className" | "guardian" | "phone">,
  details: Array<[string, string]>,
  y: number,
) => {
  const gap = 12;
  const width = (PAGE.width - PAGE.margin * 2 - gap) / 2;

  setFill(doc, COLOR.canvas);
  doc.roundedRect(PAGE.margin, y, width, 82, 12, 12, "F");
  doc.roundedRect(PAGE.margin + width + gap, y, width, 82, 12, 12, "F");

  drawLabel(doc, "Student", PAGE.margin + 16, y + 18);
  doc.setFont("NotoSans", "bold");
  doc.setFontSize(12.5);
  setText(doc, COLOR.ink);
  doc.text(cleanText(record.name), PAGE.margin + 16, y + 37);
  doc.setFont("NotoSans", "normal");
  doc.setFontSize(9);
  setText(doc, COLOR.secondary);
  doc.text(cleanText(`${record.className} / Guardian: ${record.guardian}`), PAGE.margin + 16, y + 54, {
    maxWidth: width - 32,
  });
  if (record.phone) {
    doc.text(cleanText(`Guardian phone: ${record.phone}`), PAGE.margin + 16, y + 69);
  }

  const detailsX = PAGE.margin + width + gap + 16;
  details.slice(0, 3).forEach(([label, value], index) => {
    const rowY = y + 17 + index * 22;
    drawLabel(doc, label, detailsX, rowY);
    doc.setFont("NotoSans", "bold");
    doc.setFontSize(9.5);
    setText(doc, COLOR.body);
    doc.text(cleanText(value), detailsX + 82, rowY, {
      maxWidth: width - 112,
    });
  });

  return y + 100;
};

const drawSectionTitle = (doc: jsPDF, title: string, y: number) => {
  const uppercaseTitle = title.toUpperCase();
  doc.setFont("NotoSans", "bold");
  doc.setFontSize(9);
  setText(doc, COLOR.blueDeep);
  doc.text(uppercaseTitle, PAGE.margin, y);
  setDraw(doc, COLOR.track);
  doc.setLineWidth(0.7);
  const dividerStart = PAGE.margin + doc.getTextWidth(uppercaseTitle) + 16;
  if (dividerStart < PAGE.width - PAGE.margin) {
    doc.line(dividerStart, y - 3, PAGE.width - PAGE.margin, y - 3);
  }
  return y + 11;
};

const startContinuationPage = (
  doc: jsPDF,
  title: string,
  reference: string,
) => {
  doc.addPage();
  drawContinuationHeader(doc, title, reference);
  return 72;
};

const ensureVerticalSpace = (
  doc: jsPDF,
  y: number,
  requiredHeight: number,
  title: string,
  reference: string,
) =>
  y + requiredHeight > CONTENT_BOTTOM
    ? startContinuationPage(doc, title, reference)
    : y;

const tableFinalY = (doc: jsPDF, fallback: number) =>
  (doc as PdfWithTable).lastAutoTable?.finalY ?? fallback;

const tableBase = (title: string, reference: string) => ({
  theme: "plain" as const,
  margin: {
    left: PAGE.margin,
    right: PAGE.margin,
    top: 58,
    bottom: 58,
  },
  tableWidth: CONTENT_WIDTH,
  styles: {
    font: "NotoSans",
    fontStyle: "normal" as const,
    fontSize: 8.5,
    textColor: [...COLOR.body] as [number, number, number],
    cellPadding: { top: 7, right: 7, bottom: 7, left: 7 },
    lineColor: [...COLOR.track] as [number, number, number],
    lineWidth: { bottom: 0.5 },
    overflow: "linebreak" as const,
    valign: "middle" as const,
  },
  headStyles: {
    font: "NotoSans",
    fontStyle: "bold" as const,
    fontSize: 8,
    fillColor: [...COLOR.bluePale] as [number, number, number],
    textColor: [...COLOR.ink] as [number, number, number],
    lineWidth: 0,
  },
  alternateRowStyles: {
    fillColor: [250, 251, 255] as [number, number, number],
  },
  didDrawPage: (data: HookData) => {
    if (data.pageNumber > 1) drawContinuationHeader(data.doc, title, reference);
  },
});

const drawSummaryCards = (
  doc: jsPDF,
  values: Array<{ label: string; value: string; sub?: string; accent?: RGB }>,
  y: number,
) => {
  const gap = 10;
  const width = (PAGE.width - PAGE.margin * 2 - gap * (values.length - 1)) / values.length;

  values.forEach((item, index) => {
    const x = PAGE.margin + index * (width + gap);
    setFill(doc, index === values.length - 1 ? COLOR.bluePale : COLOR.canvas);
    doc.roundedRect(x, y, width, 62, 10, 10, "F");
    drawLabel(doc, item.label, x + 13, y + 17);
    doc.setFont("NotoSans", "bold");
    doc.setFontSize(14);
    setText(doc, item.accent ?? COLOR.ink);
    doc.text(item.value, x + 13, y + 38);
    if (item.sub) {
      doc.setFont("NotoSans", "normal");
      doc.setFontSize(7.5);
      setText(doc, COLOR.muted);
      doc.text(cleanText(item.sub), x + 13, y + 52, { maxWidth: width - 26 });
    }
  });

  return y + 78;
};

const paymentBreakdown = (invoice: Invoice) => {
  const financed = invoice.history
    .filter((event) => event.kind === "finance")
    .reduce((sum, event) => sum + (event.amount ?? 0), 0);
  return {
    financed,
    direct: Math.max(0, invoice.paid - financed),
  };
};

const drawSettlementOrPaymentCard = (doc: jsPDF, invoice: Invoice, y: number) => {
  if (invoice.balance > 0) {
    setFill(doc, COLOR.bluePale);
    doc.roundedRect(PAGE.margin, y, PAGE.width - PAGE.margin * 2, 72, 12, 12, "F");
    doc.setFont("NotoSans", "bold");
    doc.setFontSize(10.5);
    setText(doc, COLOR.blueDeep);
    doc.text("Pay this invoice by bank transfer", PAGE.margin + 16, y + 21);
    doc.setFontSize(9);
    setText(doc, COLOR.body);
    doc.text(`Providus Bank / Account ${invoice.virtualAccount}`, PAGE.margin + 16, y + 40);
    doc.text(`Account name: Greenfield Model College / ${invoice.studentName}`, PAGE.margin + 16, y + 56);
    doc.setFont("NotoSans", "bold");
    doc.text(`Use reference: ${invoice.reference}`, PAGE.width - PAGE.margin - 16, y + 40, {
      align: "right",
    });
    doc.setFont("NotoSans", "normal");
    doc.setFontSize(7.5);
    setText(doc, COLOR.secondary);
    doc.text("Transfers to this dedicated account are matched automatically.", PAGE.width - PAGE.margin - 16, y + 56, {
      align: "right",
    });
  } else {
    setFill(doc, COLOR.successPale);
    doc.roundedRect(PAGE.margin, y, PAGE.width - PAGE.margin * 2, 57, 12, 12, "F");
    setFill(doc, COLOR.success);
    doc.circle(PAGE.margin + 24, y + 28.5, 11, "F");
    setDraw(doc, COLOR.white);
    doc.setLineWidth(1.8);
    doc.line(PAGE.margin + 18, y + 29, PAGE.margin + 22, y + 33);
    doc.line(PAGE.margin + 22, y + 33, PAGE.margin + 30, y + 24);
    doc.setFont("NotoSans", "bold");
    doc.setFontSize(10.5);
    setText(doc, COLOR.successDark);
    doc.text(
      invoice.status === "Financed"
        ? "School settled in full with FlexFees support"
        : "This invoice is paid in full",
      PAGE.margin + 43,
      y + 25,
    );
    doc.setFont("NotoSans", "normal");
    doc.setFontSize(8.5);
    doc.text("No balance is currently due to Greenfield Model College.", PAGE.margin + 43, y + 40);
  }

  return y + (invoice.balance > 0 ? 88 : 73);
};

const addFooters = (doc: jsPDF, reference: string, generatedAt: Date) => {
  const pages = doc.getNumberOfPages();

  for (let page = 1; page <= pages; page += 1) {
    doc.setPage(page);
    setDraw(doc, COLOR.track);
    doc.setLineWidth(0.6);
    doc.line(PAGE.margin, PAGE.footerY - 15, PAGE.width - PAGE.margin, PAGE.footerY - 15);
    doc.setFont("NotoSans", "normal");
    doc.setFontSize(7.2);
    setText(doc, COLOR.muted);
    doc.text("Greenfield Model College / Flex School", PAGE.margin, PAGE.footerY);
    doc.text(`Page ${page} of ${pages}`, PAGE.width - PAGE.margin, PAGE.footerY, {
      align: "right",
    });
    doc.text("Powered by FlexFees MFB", PAGE.margin, PAGE.footerY + 12);
    doc.text(
      `Generated ${displayDate(generatedAt)} / ${cleanText(reference)}`,
      PAGE.width - PAGE.margin,
      PAGE.footerY + 12,
      { align: "right" },
    );
  }
};

const triggerDownload = (doc: jsPDF, filename: string) => {
  const blob = doc.output("blob");
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_500);
};

export async function downloadInvoicePdf(invoice: Invoice) {
  const generatedAt = new Date();
  const { doc, autoTable } = await createDocument();
  const title = "INVOICE";
  const reference = invoice.reference;
  const phone = "";

  doc.setProperties({
    title: `${reference} - ${invoice.studentName}`,
    subject: "Greenfield Model College school fee invoice",
    author: "Greenfield Model College",
    creator: "Flex School",
    keywords: "school fees, invoice, Flex School",
  });

  let y = drawDocumentHeader(doc, title, reference, invoice.status);
  const dueLabel = invoice.dueDate
    ? `${invoice.dueDate} 2026`
    : invoice.status === "Financed"
      ? "School settled"
      : invoice.status === "Paid"
        ? "Paid in full"
        : "Not set";

  y = drawIdentityCards(
    doc,
    {
      name: invoice.studentName,
      className: invoice.className,
      guardian: invoice.guardian,
      phone,
    },
    [
      ["Academic term", "Second Term / 2025-26"],
      ["Issue date", "05 Apr 2026"],
      ["Due / status", dueLabel],
    ],
    y,
  );

  y = drawSectionTitle(doc, "Fee items", y);
  const lineItems = getInvoiceLineItems(invoice);
  autoTable(doc, {
    ...tableBase(title, reference),
    startY: y,
    head: [["DESCRIPTION", "QTY", "UNIT AMOUNT", "AMOUNT"]],
    body: lineItems.map((item) => [
      cleanText(item.description),
      String(item.quantity),
      money(item.unitAmount),
      money(item.amount),
    ]),
    columnStyles: {
      0: { cellWidth: 268 },
      1: { cellWidth: 42, halign: "center" },
      2: { cellWidth: 100, halign: "right" },
      3: {
        cellWidth: CONTENT_WIDTH - 268 - 42 - 100,
        halign: "right",
        fontStyle: "bold",
      },
    },
  });
  y = tableFinalY(doc, y + 80) + 17;

  const breakdown = paymentBreakdown(invoice);
  y = ensureVerticalSpace(doc, y, 166, title, reference);
  y = drawSummaryCards(
    doc,
    [
      { label: "Billed", value: money(invoice.billed) },
      {
        label: "Paid / settled",
        value: money(invoice.paid),
        sub:
          breakdown.financed > 0
            ? `${money(breakdown.direct)} direct / ${money(breakdown.financed)} FlexFees`
            : "Parent payments received",
        accent: COLOR.successDark,
      },
      {
        label: "Balance due",
        value: money(invoice.balance),
        accent: invoice.balance > 0 ? COLOR.dangerDark : COLOR.successDark,
      },
    ],
    y,
  );

  y = drawSettlementOrPaymentCard(doc, invoice, y);

  const payments = invoice.history.filter(
    (event) =>
      (event.kind === "pay" || event.kind === "finance") && event.amount,
  );
  if (payments.length) {
    y = ensureVerticalSpace(doc, y, 90, title, reference);
    y = drawSectionTitle(doc, "Payments received", y);
    autoTable(doc, {
      ...tableBase(title, reference),
      startY: y,
      head: [["DATE", "ACTIVITY", "DETAILS", "AMOUNT"]],
      body: payments.map((event) => [
        `${event.date} 2026`,
        cleanText(event.title),
        cleanText(event.detail),
        money(event.amount ?? 0),
      ]),
      columnStyles: {
        0: { cellWidth: 70 },
        1: { cellWidth: 105 },
        2: { cellWidth: 236 },
        3: {
          cellWidth: CONTENT_WIDTH - 70 - 105 - 236,
          halign: "right",
          fontStyle: "bold",
        },
      },
    });
  }

  addFooters(doc, reference, generatedAt);
  triggerDownload(doc, invoicePdfFilename(invoice));
}

const statementActivityRows = (events: PaymentHistoryEvent[]) =>
  events.map((event) => {
    const isDebit = event.kind === "bill";
    const isCredit = event.kind === "pay" || event.kind === "finance";
    return [
      `${event.date} 2026`,
      cleanText(event.title),
      cleanText(event.detail),
      isDebit && event.amount ? money(event.amount) : "-",
      isCredit && event.amount ? money(event.amount) : "-",
    ];
  });

export async function downloadStatementPdf(record: StatementPdfRecord) {
  const generatedAt = new Date();
  const { doc, autoTable } = await createDocument();
  const title = "PAYMENT ACTIVITY STATEMENT";
  const reference = record.invoice?.reference ?? `STMT-${slugify(record.name).toUpperCase()}`;

  doc.setProperties({
    title: `Payment activity statement - ${record.name}`,
    subject: "Greenfield Model College student payment activity statement",
    author: "Greenfield Model College",
    creator: "Flex School",
    keywords: "school fees, statement, payment activity, Flex School",
  });

  let y = drawDocumentHeader(doc, title, reference, record.status);
  y = drawIdentityCards(
    doc,
    record,
    [
      ["Statement period", "2025-26 academic session"],
      ["As of", displayDate(generatedAt)],
      ["Current status", record.status],
    ],
    y,
  );

  if (record.invoice) {
    y = drawSummaryCards(
      doc,
      [
        { label: "Current invoice", value: money(record.invoice.billed) },
        {
          label: "Paid / settled",
          value: money(record.invoice.paid),
          accent: COLOR.successDark,
        },
        {
          label: "Current balance",
          value: money(record.invoice.balance),
          accent:
            record.invoice.balance > 0 ? COLOR.dangerDark : COLOR.successDark,
        },
      ],
      y,
    );
  }

  setFill(doc, COLOR.bluePale);
  doc.roundedRect(PAGE.margin, y, PAGE.width - PAGE.margin * 2, 39, 10, 10, "F");
  doc.setFont("NotoSans", "normal");
  doc.setFontSize(8);
  setText(doc, COLOR.blueDeep);
  doc.text(
    "This statement reflects payment activity available in Flex School. It is not a bank statement or a complete accounting ledger.",
    PAGE.margin + 13,
    y + 24,
    { maxWidth: PAGE.width - PAGE.margin * 2 - 26 },
  );
  y += 57;

  y = drawSectionTitle(doc, "Recorded activity", y);
  const activityRows = statementActivityRows(record.history);
  autoTable(doc, {
    ...tableBase(title, reference),
    startY: y,
    head: [["DATE", "ACTIVITY", "DETAILS", "DEBIT", "CREDIT"]],
    body:
      activityRows.length > 0
        ? activityRows
        : [["-", "No activity", "No payment activity is available for this period.", "-", "-"]],
    columnStyles: {
      0: { cellWidth: 68 },
      1: { cellWidth: 102 },
      2: { cellWidth: 191 },
      3: { cellWidth: 75, halign: "right" },
      4: {
        cellWidth: CONTENT_WIDTH - 68 - 102 - 191 - 75,
        halign: "right",
        fontStyle: "bold",
      },
    },
  });
  y = tableFinalY(doc, y + 100) + 17;

  if (record.invoice) {
    y = ensureVerticalSpace(doc, y, 105, title, reference);
    y = drawSectionTitle(doc, "Current invoice position", y);
    drawSettlementOrPaymentCard(doc, record.invoice, y);
  }

  addFooters(doc, reference, generatedAt);
  triggerDownload(doc, statementPdfFilename(record, generatedAt));
}
