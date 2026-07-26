import Link from "next/link";

import {
  decideReconciliationAction,
  requestRefundAction,
  reverseAllocationAction,
  reviewReceiptAction,
  uploadReceiptAction,
} from "@/app/portal/_actions/payments";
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
  mutationIdForPage,
  portalReturnTo,
  type PageSearchParams,
} from "@/lib/search-params";
import {
  hasPortalPermission,
  isFamilyOnlyPortalContext,
} from "@/lib/portal-permissions";
import {
  getPayment,
  getPayments,
  getReceipt,
  getReceipts,
  getReconciliationCases,
} from "@/lib/server/payments-domain";
import { getInvoices, getStudents } from "@/lib/server/portal-domain";
import { requirePortalContext } from "@/lib/server/portal-context";

function nairaInput(amountKobo: number): string {
  return (amountKobo / 100).toFixed(2);
}

export default async function PaymentsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const cursor = firstSearchValue(params, "cursor");
  const query = firstSearchValue(params, "q");
  const channel = firstSearchValue(params, "channel");
  const caseStatus = firstSearchValue(params, "case_status");
  const receiptStatus = firstSearchValue(params, "receipt_status");
  const caseCursor = firstSearchValue(params, "case_cursor");
  const receiptCursor = firstSearchValue(params, "receipt_cursor");
  const invoiceCursor = firstSearchValue(params, "invoice_cursor");
  const invoiceQuery = firstSearchValue(params, "invoice_q");
  const paymentId = firstSearchValue(params, "payment_id");
  const receiptId = firstSearchValue(params, "receipt_id");
  const requestedStudentId = firstSearchValue(params, "student_id");
  const familyStudentCursor = firstSearchValue(
    params,
    "family_student_cursor",
  );
  const context = await requirePortalContext();
  const canManagePayments = hasPortalPermission(
    context,
    "school.payments.manage",
  );
  const canReadInvoices = hasPortalPermission(
    context,
    "school.invoices.read",
  );
  if (isFamilyOnlyPortalContext(context)) {
    const linkedStudents = await getStudents({ cursor: familyStudentCursor });
    const linkedStudentIds = new Set(
      linkedStudents.items.map((student) => student.id),
    );
    const selectedStudentId =
      requestedStudentId && linkedStudentIds.has(requestedStudentId)
        ? requestedStudentId
        : linkedStudents.items[0]?.id;
    const familyInvoices = selectedStudentId
      ? await getInvoices({ cursor, query, studentId: selectedStudentId })
      : { has_more: false, items: [], next_cursor: null };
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
              <h2>Family payment balances</h2>
              <p>
                These balances come only from invoices for students linked to
                your guardian account.
              </p>
            </div>
          </div>
          <form className={styles.domainFilter} method="get">
            <label>Student
              <select name="student_id" defaultValue={selectedStudentId ?? ""}>
                {linkedStudents.items.length === 0 ? (
                  <option value="">No linked students</option>
                ) : linkedStudents.items.map((student) => (
                  <option key={student.id} value={student.id}>{student.full_name}</option>
                ))}
              </select>
            </label>
            <label>Search invoice<input name="q" defaultValue={query} /></label>
            <button className={styles.domainButtonSecondary} type="submit">Apply</button>
          </form>
          {familyInvoices.items.length === 0 ? (
            <EmptyState title="No family invoices">
              Confirm that your guardian account is linked to the student, or
              change the search.
            </EmptyState>
          ) : (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <thead>
                  <tr>
                    <th>Invoice</th><th>Student</th><th>Total</th>
                    <th>Paid</th><th>Balance</th><th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {familyInvoices.items.map((invoice) => (
                    <tr key={invoice.id}>
                      <td>
                        <Link href={`/portal/invoices?invoice_id=${invoice.id}`}>
                          {invoice.invoice_number}
                        </Link>
                      </td>
                      <td>{invoice.student_name}</td>
                      <td>{formatKobo(invoice.total_amount_kobo)}</td>
                      <td>{formatKobo(invoice.paid_amount_kobo)}</td>
                      <td>{formatKobo(invoice.balance_kobo)}</td>
                      <td><StatusPill status={invoice.state} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <PaginationLinks
            basePath="/portal/reconciliation"
            hasMore={familyInvoices.has_more}
            nextCursor={familyInvoices.next_cursor}
            query={{ q: query, student_id: selectedStudentId }}
          />
          <PaginationLinks
            basePath="/portal/reconciliation"
            cursorParam="family_student_cursor"
            hasMore={linkedStudents.has_more}
            nextCursor={linkedStudents.next_cursor}
            query={{ q: query }}
          />
        </section>
      </div>
    );
  }
  const [payments, receipts, cases, invoices, payment, receipt] =
    await Promise.all([
      getPayments({ channel, cursor, query }),
      getReceipts({ cursor: receiptCursor, status: receiptStatus }),
      getReconciliationCases({ cursor: caseCursor, status: caseStatus }),
      canManagePayments && canReadInvoices
        ? getInvoices({ cursor: invoiceCursor, query: invoiceQuery })
        : Promise.resolve({ has_more: false, items: [], next_cursor: null }),
      paymentId ? getPayment(paymentId) : Promise.resolve(null),
      receiptId ? getReceipt(receiptId) : Promise.resolve(null),
    ]);
  const openInvoices = invoices.items.filter(
    (invoice) => invoice.balance_kobo > 0 && invoice.state !== "void",
  );
  const receiptSourceAvailable = Boolean(
    receipt?.scan_history.some((event) => event.outcome === "clean"),
  );
  const mutationId = mutationIdForPage(params);
  const returnTo = portalReturnTo("/portal/reconciliation", params);

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Payment ledger</h2><p>Only Paystack-verified or reconciled append-only payments appear here.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>Search reference<input name="q" defaultValue={query} /></label>
          <label>Channel
            <select name="channel" defaultValue={channel ?? ""}>
              <option value="">All channels</option><option value="card">Card</option>
              <option value="bank">Bank</option><option value="bank_transfer">Bank transfer</option>
              <option value="ussd">USSD</option>
            </select>
          </label>
          <button className={styles.domainButtonSecondary} type="submit">Apply</button>
        </form>
        {payments.items.length === 0 ? (
          <EmptyState title="No confirmed payments">Payments appear only after provider verification.</EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Reference</th><th>Paid</th><th>Amount</th><th>Allocated</th><th>Available</th><th>Channel</th></tr></thead>
              <tbody>{payments.items.map((item) => (
                <tr key={item.id}>
                  <td><Link href={`/portal/reconciliation?payment_id=${item.id}`}>{item.reference}</Link></td>
                  <td>{new Date(item.paid_at).toLocaleString("en-NG")}</td>
                  <td>{formatKobo(item.amount_kobo)}</td>
                  <td>{formatKobo(item.allocated_amount_kobo)}</td>
                  <td>{formatKobo(item.available_amount_kobo)}</td>
                  <td>{item.channel || item.source}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/reconciliation"
          hasMore={payments.has_more}
          nextCursor={payments.next_cursor}
          query={{ q: query, channel }}
        />
      </section>

      {payment ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div><h2>Payment {payment.reference}</h2><p>Provider transaction {payment.provider_transaction_id}</p></div>
            <StatusPill status={payment.source} />
          </div>
          <dl className={styles.domainDetails}>
            <div><dt>Amount</dt><dd>{formatKobo(payment.amount_kobo)}</dd></div>
            <div><dt>Allocated</dt><dd>{formatKobo(payment.allocated_amount_kobo)}</dd></div>
            <div><dt>Available</dt><dd>{formatKobo(payment.available_amount_kobo)}</dd></div>
          </dl>
          {canManagePayments ? (
            <form action={requestRefundAction} className={styles.domainForm}>
            <input type="hidden" name="mutation_id" value={mutationId} />
            <input type="hidden" name="return_to" value={returnTo} />
            <input type="hidden" name="payment_id" value={payment.id} />
            <label>Refund amount (NGN)<input name="amount_naira" required inputMode="decimal" max={nairaInput(payment.amount_kobo)} /></label>
            <label>Reason<input name="reason" required minLength={5} maxLength={1000} /></label>
            <div className={styles.domainFormActions}><button className={styles.domainDangerButton} type="submit">Request provider refund</button></div>
            </form>
          ) : null}
          {payment.allocations.length > 0 ? (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <thead><tr><th>Invoice</th><th>Original</th><th>Active</th><th>Source</th><th>Reversal</th></tr></thead>
                <tbody>{payment.allocations.map((allocation) => (
                  <tr key={allocation.id}>
                    <td><Link href={`/portal/invoices?invoice_id=${allocation.invoice_id}`}>{allocation.invoice_id}</Link></td>
                    <td>{formatKobo(allocation.amount_kobo)}</td><td>{formatKobo(allocation.active_amount_kobo)}</td>
                    <td>{allocation.source}</td>
                    <td>{canManagePayments && allocation.active_amount_kobo > 0 ? (
                      <form action={reverseAllocationAction} className={styles.domainInlineActions}>
                        <input type="hidden" name="mutation_id" value={mutationId} />
                        <input type="hidden" name="return_to" value={returnTo} />
                        <input type="hidden" name="allocation_id" value={allocation.id} />
                        <input name="amount_naira" required inputMode="decimal" defaultValue={nairaInput(allocation.active_amount_kobo)} aria-label="Reversal amount in naira" />
                        <input name="reason" required minLength={5} maxLength={1000} placeholder="Reversal reason" aria-label="Allocation reversal reason" />
                        <button className={styles.domainDangerButton} type="submit">Reverse</button>
                      </form>
                    ) : allocation.active_amount_kobo > 0 ? "Read only" : "Fully reversed"}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
        </section>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Offline receipt OCR</h2><p>Private upload, malware scan, OCR suggestion, then explicit human review.</p></div>
        </div>
        {canManagePayments ? (
          <form action={uploadReceiptAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label className={styles.domainFormWide}>Receipt image (PNG or JPEG)
            <input name="file" type="file" accept="image/png,image/jpeg" required />
          </label>
          <div className={styles.domainFormActions}><button className={styles.domainButton} type="submit">Upload for scan and OCR</button></div>
          </form>
        ) : null}
        {receipts.items.length > 0 ? (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Uploaded</th><th>Type</th><th>Size</th><th>Status</th><th>Review</th></tr></thead>
              <tbody>{receipts.items.map((item) => (
                <tr key={item.id}>
                  <td>{new Date(item.created_at).toLocaleString("en-NG")}</td><td>{item.content_type}</td>
                  <td>{Math.ceil(item.byte_size / 1024)} KB</td><td><StatusPill status={item.status} /></td>
                  <td><Link href={`/portal/reconciliation?receipt_id=${item.id}`}>Open review</Link></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : null}
        <PaginationLinks
          basePath="/portal/reconciliation"
          cursorParam="receipt_cursor"
          hasMore={receipts.has_more}
          nextCursor={receipts.next_cursor}
          query={{
            channel,
            payment_id: paymentId,
            q: query,
            receipt_id: receiptId,
            receipt_status: receiptStatus,
          }}
        />
      </section>

      {receipt ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div>
              <h2>Receipt review</h2>
              <p>
                Compare OCR suggestions with the private source image. OCR never
                alters a balance automatically.
              </p>
            </div>
            <div className={styles.domainInlineActions}>
              {receiptSourceAvailable ? (
                <>
                  <a
                    className={styles.domainButtonSecondary}
                    href={`/portal/downloads/receipts/${encodeURIComponent(receipt.id)}`}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    View original image
                  </a>
                  <a
                    className={styles.domainButtonSecondary}
                    href={`/portal/downloads/receipts/${encodeURIComponent(receipt.id)}?download=1`}
                  >
                    Download original image
                  </a>
                </>
              ) : null}
              <StatusPill status={receipt.status} />
            </div>
          </div>
          {!receiptSourceAvailable ? (
            <p className={styles.domainNotice}>
              The original image becomes available after its malware scan passes.
            </p>
          ) : null}
          {receipt.ocr_suggestions.length === 0 ? (
            <EmptyState title="OCR suggestion is not ready">
              Refresh after malware scanning and OCR complete. Error: {receipt.last_error_code || "none"}.
            </EmptyState>
          ) : (
            canManagePayments ? receipt.ocr_suggestions.map((suggestion) => (
              <form key={suggestion.id} action={reviewReceiptAction} className={styles.domainForm}>
                <input type="hidden" name="mutation_id" value={mutationId} />
                <input type="hidden" name="return_to" value={returnTo} />
                <input type="hidden" name="receipt_id" value={receipt.id} />
                <input type="hidden" name="suggestion_id" value={suggestion.id} />
                <label>Decision<select name="decision" defaultValue="accept"><option value="accept">Accept after review</option><option value="reject">Reject receipt</option></select></label>
                <label>Confirmed amount (NGN)<input name="confirmed_amount_naira" inputMode="decimal" defaultValue={suggestion.amount_kobo ? nairaInput(suggestion.amount_kobo) : ""} /></label>
                <label>Reference<input name="confirmed_reference" maxLength={160} defaultValue={suggestion.transaction_reference} /></label>
                <label>Date<input name="confirmed_date" type="date" defaultValue={suggestion.transaction_date ?? ""} /></label>
                <label>OCR confidence<input readOnly value={suggestion.confidence === null ? "Not provided" : `${Math.round(suggestion.confidence * 100)}%`} /></label>
                <label className={styles.domainFormWide}>Review notes<textarea name="notes" maxLength={2000} /></label>
                <div className={styles.domainFormActions}><button className={styles.domainButtonSecondary} type="submit">Record human review</button></div>
              </form>
            )) : (
              <p className={styles.domainToolbar}>
                OCR suggestions are available to payment reviewers.
              </p>
            )
          )}
        </section>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Reconciliation cases</h2><p>Resolve unmatched or conflicting provider facts without editing payments.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>Status
            <select name="case_status" defaultValue={caseStatus ?? ""}>
              <option value="">All statuses</option><option value="open">Open</option>
              <option value="partially_resolved">Partially resolved</option><option value="resolved">Resolved</option>
              <option value="escalated">Escalated</option>
            </select>
          </label>
          {canManagePayments && canReadInvoices ? (
            <label>
              Find open invoice for matching
              <input
                name="invoice_q"
                defaultValue={invoiceQuery}
                placeholder="Invoice number or student"
              />
            </label>
          ) : null}
          <button className={styles.domainButtonSecondary} type="submit">Apply</button>
        </form>
        <PaginationLinks
          basePath="/portal/reconciliation"
          cursorParam="invoice_cursor"
          hasMore={invoices.has_more}
          nextCursor={invoices.next_cursor}
          query={{
            case_status: caseStatus,
            invoice_q: invoiceQuery,
          }}
        />
        {cases.items.length === 0 ? (
          <EmptyState title="No reconciliation cases">Provider transactions are currently reconciled.</EmptyState>
        ) : cases.items.map((item) => (
          <article key={item.id} className={styles.domainPanel}>
            <div className={styles.domainPanelHeader}>
              <div><h2>{item.reason_code.replaceAll("_", " ")}</h2><p>{item.payment.reference} · {formatKobo(item.amount_kobo)}</p></div>
              <StatusPill status={item.status} />
            </div>
            <p className={styles.domainToolbar}>{item.detail || "No additional provider detail."}</p>
            {canManagePayments &&
            (item.status === "open" || item.status === "partially_resolved") ? (
              <form action={decideReconciliationAction} className={styles.domainForm}>
                <input type="hidden" name="mutation_id" value={mutationId} />
                <input type="hidden" name="return_to" value={returnTo} />
                <input type="hidden" name="case_id" value={item.id} />
                <label>Decision
                  <select name="kind" defaultValue="match">
                    <option value="match">Match to invoice</option><option value="escalate">Escalate</option>
                    <option value="close">Close without allocation</option>
                  </select>
                </label>
                <label>Invoice for match
                  <select name="invoice_id" defaultValue="">
                    <option value="">Not used for escalate/close</option>
                    {openInvoices.map((invoice) => (
                      <option key={invoice.id} value={invoice.id}>{invoice.invoice_number} · {invoice.student_name} · {formatKobo(invoice.balance_kobo)}</option>
                    ))}
                  </select>
                </label>
                <label>Match amount (NGN)<input name="amount_naira" inputMode="decimal" defaultValue={nairaInput(Math.min(item.payment.available_amount_kobo, item.amount_kobo))} /></label>
                <label>Reason<input name="reason" required minLength={5} maxLength={1000} /></label>
                <div className={styles.domainFormActions}><button className={styles.domainButton} type="submit">Record decision</button></div>
              </form>
            ) : null}
          </article>
        ))}
        <PaginationLinks
          basePath="/portal/reconciliation"
          cursorParam="case_cursor"
          hasMore={cases.has_more}
          nextCursor={cases.next_cursor}
          query={{
            case_status: caseStatus,
            channel,
            payment_id: paymentId,
            q: query,
          }}
        />
      </section>
    </div>
  );
}
