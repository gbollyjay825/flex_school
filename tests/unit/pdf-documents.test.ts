import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  downloadStatementPdf,
  getInvoiceLineItems,
  invoicePdfFilename,
  statementPdfFilename,
  type StatementPdfRecord,
} from "@/lib/pdf-documents";
import { invoices } from "@/lib/portal-fixtures";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const invoiceByStudent = (studentName: string) => {
  const invoice = invoices.find((candidate) => candidate.studentName === studentName);
  if (!invoice) throw new Error(`Missing invoice fixture for ${studentName}`);
  return invoice;
};

describe("PDF filenames", () => {
  it("builds a stable invoice filename from its reference and student", () => {
    const invoice = invoiceByStudent("Chidi Okafor");

    expect(invoicePdfFilename(invoice)).toBe(
      "greenfield_invoice_INV-GMC-2402-118_chidi-okafor_2025-26-T2.pdf",
    );
  });

  it("sanitizes names and pins the statement as-of date", () => {
    const invoice = invoiceByStudent("Chidi Okafor");
    const record: StatementPdfRecord = {
      name: "Chidi O'Kafor Jr.",
      className: invoice.className,
      guardian: invoice.guardian,
      status: invoice.status,
      history: invoice.history,
      invoice,
    };

    expect(statementPdfFilename(record, new Date(2026, 6, 11, 12))).toBe(
      "greenfield_statement_chidi-o-kafor-jr_2025-26_as-of-2026-07-11.pdf",
    );
  });
});

describe("getInvoiceLineItems", () => {
  it("uses the matching class template when its total equals the invoice", () => {
    const invoice = invoiceByStudent("Chidi Okafor");
    const items = getInvoiceLineItems(invoice);

    expect(items).toHaveLength(6);
    expect(items[0]).toEqual({
      description: "Tuition",
      quantity: 1,
      unitAmount: 120_000,
      amount: 120_000,
    });
    expect(items.reduce((sum, item) => sum + item.amount, 0)).toBe(
      invoice.billed,
    );
  });

  it("supports the alternate year-group class label", () => {
    const invoice = invoiceByStudent("Chidi Okafor");
    const items = getInvoiceLineItems({ ...invoice, className: "Year 8" });

    expect(items).toHaveLength(6);
    expect(items.reduce((sum, item) => sum + item.amount, 0)).toBe(185_000);
  });

  it("falls back to one honest term-fee item when no exact template exists", () => {
    const invoice = invoiceByStudent("Ibrahim Bello");

    expect(getInvoiceLineItems(invoice)).toEqual([
      {
        description: "Second Term school fees",
        quantity: 1,
        unitAmount: 138_000,
        amount: 138_000,
      },
    ]);
  });

  it("never changes the billed total for any invoice fixture", () => {
    for (const invoice of invoices) {
      const total = getInvoiceLineItems(invoice).reduce(
        (sum, item) => sum + item.amount,
        0,
      );
      expect(total, invoice.reference).toBe(invoice.billed);
    }
  });
});

describe("statement pagination", () => {
  it("keeps long activity histories in a valid multi-page PDF", async () => {
    const [regularFont, boldFont] = await Promise.all([
      readFile(resolve(process.cwd(), "public/fonts/noto-sans-400.ttf")),
      readFile(resolve(process.cwd(), "public/fonts/noto-sans-700.ttf")),
    ]);
    const asArrayBuffer = (font: Buffer) =>
      font.buffer.slice(
        font.byteOffset,
        font.byteOffset + font.byteLength,
      ) as ArrayBuffer;

    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce({
          ok: true,
          arrayBuffer: async () => asArrayBuffer(regularFont),
        })
        .mockResolvedValueOnce({
          ok: true,
          arrayBuffer: async () => asArrayBuffer(boldFont),
        }),
    );

    const createObjectURL = vi.fn((blob: Blob) => {
      void blob;
      return "blob:statement";
    });
    const BrowserURL = URL;
    class PdfTestURL extends BrowserURL {
      static createObjectURL(blob: Blob) {
        return createObjectURL(blob);
      }

      static revokeObjectURL() {}
    }
    vi.stubGlobal("URL", PdfTestURL);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const invoice = invoiceByStudent("Chidi Okafor");
    await downloadStatementPdf({
      name: invoice.studentName,
      className: invoice.className,
      guardian: invoice.guardian,
      status: invoice.status,
      invoice,
      history: Array.from({ length: 80 }, (_, index) => ({
        ...invoice.history[index % invoice.history.length],
        id: `long-history-${index}`,
      })),
    });

    const pdfBlob = createObjectURL.mock.calls[0]?.[0] as Blob | undefined;
    expect(pdfBlob?.type).toBe("application/pdf");
    const pdfSource = new TextDecoder("latin1").decode(
      await pdfBlob!.arrayBuffer(),
    );
    expect(pdfSource.match(/\/Type \/Page\b/g)?.length ?? 0).toBeGreaterThan(1);
  });
});
