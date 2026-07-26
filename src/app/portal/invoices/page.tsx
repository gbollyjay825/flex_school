import Link from "next/link";

import {
  adjustInvoiceAction,
  createInvoiceBatchAction,
  generateInvoicePdfAction,
  revokePaymentLinkAction,
  retryInvoiceBatchAction,
  retryInvoiceDeliveryAction,
  voidInvoiceAction,
} from "@/app/portal/_actions/domain";
import { MutationSubmitButton } from "@/app/portal/_components/MutationSubmitButton";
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
  hasEveryPortalPermission,
  hasPortalPermission,
  isFamilyOnlyPortalContext,
} from "@/lib/portal-permissions";
import type { CursorCollection } from "@/lib/server/portal-api";
import { requirePortalContext } from "@/lib/server/portal-context";
import { DjangoApiError } from "@/lib/server/django-api";
import { assertFamilyInvoiceAccess } from "@/lib/server/family-access";
import {
  getFeeSchedules,
  getInvoice,
  getInvoiceBatches,
  getInvoicePaymentLinks,
  getInvoices,
  getStudents,
} from "@/lib/server/portal-domain";

import { PaymentLinkForm } from "./PaymentLinkForm";

function emptyCollection<T>(): CursorCollection<T> {
  return { has_more: false, items: [], next_cursor: null };
}

export default async function InvoicesPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const cursor = firstSearchValue(params, "cursor");
  const query = firstSearchValue(params, "q");
  const state = firstSearchValue(params, "state");
  const invoiceId = firstSearchValue(params, "invoice_id");
  const studentQuery = firstSearchValue(params, "student_q");
  const studentCursor = firstSearchValue(params, "student_cursor");
  const scheduleQuery = firstSearchValue(params, "schedule_q");
  const scheduleCursor = firstSearchValue(params, "schedule_cursor");
  const batchCursor = firstSearchValue(params, "batch_cursor");
  const linkCursor = firstSearchValue(params, "link_cursor");
  const requestedStudentId = firstSearchValue(params, "student_id");
  const familyStudentCursor = firstSearchValue(
    params,
    "family_student_cursor",
  );
  const context = await requirePortalContext();
  const canManageInvoices = hasPortalPermission(
    context,
    "school.invoices.manage",
  );
  const canIssueInvoices = hasPortalPermission(
    context,
    "school.invoices.issue",
  );
  const canReadStudents = hasPortalPermission(
    context,
    "school.students.read",
  );
  const canBuildInvoiceBatch = hasEveryPortalPermission(context, [
    "school.invoices.manage",
    "school.invoices.issue",
    "school.fee_schedules.read",
    "school.students.read",
  ]);
  const familyOnly = isFamilyOnlyPortalContext(context);
  const canGenerateDocuments = !familyOnly;

  const students = canReadStudents && (familyOnly || canBuildInvoiceBatch)
    ? familyOnly
      ? await getStudents({
          cursor: familyStudentCursor,
          status: undefined,
        })
      : await getStudents({
          cursor: studentCursor,
          query: studentQuery,
          status: "active",
        })
    : emptyCollection<Awaited<ReturnType<typeof getStudents>>["items"][number]>();
  const linkedStudentIds = new Set(students.items.map((student) => student.id));
  const selectedFamilyStudentId = familyOnly
    ? requestedStudentId && linkedStudentIds.has(requestedStudentId)
      ? requestedStudentId
      : students.items[0]?.id
    : undefined;

  let invoices: Awaited<ReturnType<typeof getInvoices>>;
  let batches: Awaited<ReturnType<typeof getInvoiceBatches>>;
  let schedules: Awaited<ReturnType<typeof getFeeSchedules>>;
  if (familyOnly) {
    invoices = selectedFamilyStudentId
      ? await getInvoices({
          cursor,
          query,
          state,
          studentId: selectedFamilyStudentId,
        })
      : emptyCollection<
          Awaited<ReturnType<typeof getInvoices>>["items"][number]
        >();
    batches = emptyCollection<
      Awaited<ReturnType<typeof getInvoiceBatches>>["items"][number]
    >();
    schedules = emptyCollection<
      Awaited<ReturnType<typeof getFeeSchedules>>["items"][number]
    >();
  } else {
    [invoices, batches, schedules] = await Promise.all([
      getInvoices({ cursor, query, state }),
      getInvoiceBatches({ cursor: batchCursor }),
      canBuildInvoiceBatch
        ? getFeeSchedules({
            cursor: scheduleCursor,
            query: scheduleQuery,
            status: "published",
          })
        : Promise.resolve(
            emptyCollection<
              Awaited<ReturnType<typeof getFeeSchedules>>["items"][number]
            >(),
          ),
    ]);
  }

  let selectedInvoice: Awaited<ReturnType<typeof getInvoice>> | null = null;
  if (invoiceId) {
    try {
      if (familyOnly) await assertFamilyInvoiceAccess(invoiceId);
      selectedInvoice = await getInvoice(invoiceId);
    } catch (error) {
      if (
        !familyOnly ||
        !(error instanceof DjangoApiError) ||
        error.status !== 403
      ) {
        throw error;
      }
    }
  }
  const paymentLinks = selectedInvoice
    ? await getInvoicePaymentLinks(selectedInvoice.id, {
        cursor: linkCursor,
      })
    : emptyCollection<
        Awaited<
          ReturnType<typeof getInvoicePaymentLinks>
        >["items"][number]
      >();
  const returnTo = portalReturnTo("/portal/invoices", params);
  const mutationId = mutationIdForPage(params);
  const documentId = firstSearchValue(params, "document_id");

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />
      {documentId ? (
        <div className={styles.domainNotice} role="status">
          <strong>PDF ready</strong>
          <a href={`/portal/downloads/documents/${encodeURIComponent(documentId)}`}>
            Download the immutable invoice PDF
          </a>
        </div>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Invoices</h2><p>Balances and states are projected from append-only financial facts.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          {familyOnly ? (
            <label>Student
              <select name="student_id" defaultValue={selectedFamilyStudentId ?? ""}>
                {students.items.length === 0 ? (
                  <option value="">No linked students</option>
                ) : students.items.map((student) => (
                  <option key={student.id} value={student.id}>{student.full_name}</option>
                ))}
              </select>
            </label>
          ) : null}
          <label>Search<input name="q" defaultValue={query} placeholder="Invoice or student" /></label>
          <label>State
            <select name="state" defaultValue={state ?? ""}>
              <option value="">All states</option>
              {["draft", "issued", "part_paid", "paid", "overdue", "void", "delivery_failed"].map((value) => (
                <option key={value} value={value}>{value.replaceAll("_", " ")}</option>
              ))}
            </select>
          </label>
          <button className={styles.domainButtonSecondary} type="submit">Apply</button>
        </form>
        {invoices.items.length === 0 ? (
          <EmptyState title="No invoices found">
            {canBuildInvoiceBatch
              ? "Issue an invoice batch below or change the filters."
              : "No invoices available to your role match the current filters."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Invoice</th><th>Student</th><th>Due</th><th>Total</th><th>Paid</th><th>Balance</th><th>Status</th></tr></thead>
              <tbody>{invoices.items.map((invoice) => (
                <tr key={invoice.id}>
                  <td>
                    <Link href={
                      familyOnly
                        ? `/portal/invoices?student_id=${encodeURIComponent(invoice.student_id)}&invoice_id=${encodeURIComponent(invoice.id)}`
                        : `/portal/invoices?invoice_id=${invoice.id}`
                    }>
                      {invoice.invoice_number}
                    </Link>
                  </td>
                  <td>{invoice.student_name}</td><td>{invoice.due_date}</td>
                  <td>{formatKobo(invoice.total_amount_kobo)}</td>
                  <td>{formatKobo(invoice.paid_amount_kobo)}</td>
                  <td>{formatKobo(invoice.balance_kobo)}</td>
                  <td><StatusPill status={invoice.state} /></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/invoices"
          hasMore={invoices.has_more}
          nextCursor={invoices.next_cursor}
          query={{
            q: query,
            state,
            student_id: familyOnly ? selectedFamilyStudentId : undefined,
          }}
        />
        {familyOnly ? (
          <PaginationLinks
            basePath="/portal/invoices"
            cursorParam="family_student_cursor"
            hasMore={students.has_more}
            nextCursor={students.next_cursor}
            query={{
              q: query,
              state,
            }}
          />
        ) : null}
      </section>

      {selectedInvoice ? (
        <section className={styles.domainPanel}>
          <div className={styles.domainPanelHeader}>
            <div>
              <h2>{selectedInvoice.invoice_number}</h2>
              <p>{selectedInvoice.student_name} · fee schedule v{selectedInvoice.fee_schedule_version}</p>
            </div>
            <StatusPill status={selectedInvoice.state} />
          </div>
          <dl className={styles.domainDetails}>
            <div><dt>Total</dt><dd>{formatKobo(selectedInvoice.total_amount_kobo)}</dd></div>
            <div><dt>Paid</dt><dd>{formatKobo(selectedInvoice.paid_amount_kobo)}</dd></div>
            <div><dt>Balance</dt><dd>{formatKobo(selectedInvoice.balance_kobo)}</dd></div>
            <div><dt>Due date</dt><dd>{selectedInvoice.due_date}</dd></div>
            <div><dt>Adjustments</dt><dd>{selectedInvoice.adjustments.length}</dd></div>
            <div><dt>Delivery attempts</dt><dd>{selectedInvoice.delivery_history.length}</dd></div>
          </dl>
          {selectedInvoice.adjustments.length > 0 ? (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <caption>Invoice adjustments</caption>
                <thead><tr><th>Recorded</th><th>Kind</th><th>Amount</th><th>Resulting balance</th><th>Reason</th></tr></thead>
                <tbody>{selectedInvoice.adjustments.map((adjustment) => (
                  <tr key={adjustment.id}>
                    <td>{new Date(adjustment.created_at).toLocaleString("en-NG")}</td>
                    <td><StatusPill status={adjustment.kind} /></td>
                    <td>{formatKobo(adjustment.amount_kobo)}</td>
                    <td>{formatKobo(adjustment.resulting_balance_kobo)}</td>
                    <td>{adjustment.reason}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
          {selectedInvoice.state_history.length > 0 ? (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <caption>State history</caption>
                <thead><tr><th>Recorded</th><th>Previous</th><th>Current</th><th>Reason</th></tr></thead>
                <tbody>{selectedInvoice.state_history.map((event) => (
                  <tr key={event.id}>
                    <td>{new Date(event.created_at).toLocaleString("en-NG")}</td>
                    <td>{event.previous_state}</td><td><StatusPill status={event.current_state} /></td>
                    <td>{event.reason}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
          {selectedInvoice.delivery_history.length > 0 ? (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <caption>Delivery history</caption>
                <thead><tr><th>Recorded</th><th>Channel</th><th>Attempt</th><th>Status</th><th>Detail</th></tr></thead>
                <tbody>{selectedInvoice.delivery_history.map((event) => (
                  <tr key={event.id}>
                    <td>{new Date(event.created_at).toLocaleString("en-NG")}</td>
                    <td>{event.channel}</td><td>{event.attempt_number}</td>
                    <td><StatusPill status={event.status} /></td>
                    <td>{event.failure_code || event.detail || "—"}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <caption>Payment link history</caption>
              <thead>
                <tr>
                  <th>Created</th>
                  <th>Expires</th>
                  <th>Status</th>
                  <th>Revocation reason</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {paymentLinks.items.length === 0 ? (
                  <tr>
                    <td colSpan={5}>No payment links have been created.</td>
                  </tr>
                ) : (
                  paymentLinks.items.map((link) => {
                    const status = link.revoked_at
                      ? "revoked"
                      : "not_revoked";
                    return (
                      <tr key={link.id}>
                        <td>
                          {new Date(link.created_at).toLocaleString("en-NG")}
                        </td>
                        <td>
                          {new Date(link.expires_at).toLocaleString("en-NG")}
                        </td>
                        <td>
                          <StatusPill status={status} />
                        </td>
                        <td>{link.revocation_reason || "—"}</td>
                        <td>
                          {canManageInvoices && status === "not_revoked" ? (
                            <form
                              action={revokePaymentLinkAction}
                              className={styles.domainInlineActions}
                            >
                              <input
                                type="hidden"
                                name="mutation_id"
                                value={mutationId}
                              />
                              <input
                                type="hidden"
                                name="return_to"
                                value={returnTo}
                              />
                              <input
                                type="hidden"
                                name="link_id"
                                value={link.id}
                              />
                              <input
                                name="reason"
                                required
                                maxLength={1000}
                                placeholder="Revocation reason"
                                aria-label={`Reason to revoke payment link created ${new Date(link.created_at).toLocaleString("en-NG")}`}
                              />
                              <MutationSubmitButton
                                className={styles.domainDangerButton}
                                label="Revoke link"
                                pendingLabel="Revoking…"
                              />
                            </form>
                          ) : status === "not_revoked" ? "Read only" : "—"}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
          <PaginationLinks
            basePath="/portal/invoices"
            cursorParam="link_cursor"
            hasMore={paymentLinks.has_more}
            nextCursor={paymentLinks.next_cursor}
            query={{
              invoice_id: selectedInvoice.id,
              q: query,
              state,
            }}
          />
          {canGenerateDocuments ? (
            <div className={styles.domainToolbar}>
              <form action={generateInvoicePdfAction}>
                <input type="hidden" name="mutation_id" value={mutationId} />
                <input type="hidden" name="return_to" value={returnTo} />
                <input type="hidden" name="invoice_id" value={selectedInvoice.id} />
                <button className={styles.domainButtonSecondary} type="submit">Generate immutable PDF</button>
              </form>
            </div>
          ) : null}
          {canManageInvoices &&
          selectedInvoice.state !== "void" &&
          selectedInvoice.state !== "paid" ? (
            <>
              <PaymentLinkForm invoiceId={selectedInvoice.id} mutationId={mutationId} />
              <form action={adjustInvoiceAction} className={styles.domainForm}>
                <input type="hidden" name="mutation_id" value={mutationId} />
                <input type="hidden" name="return_to" value={returnTo} />
                <input type="hidden" name="invoice_id" value={selectedInvoice.id} />
                <label>Adjustment
                  <select name="kind" defaultValue="credit"><option value="credit">Credit</option><option value="debit">Debit</option></select>
                </label>
                <label>Amount (NGN)<input name="amount_naira" required inputMode="decimal" /></label>
                <label className={styles.domainFormWide}>Reason<textarea name="reason" required maxLength={1000} /></label>
                <div className={styles.domainFormActions}><button className={styles.domainButtonSecondary} type="submit">Record adjustment</button></div>
              </form>
              <form action={retryInvoiceDeliveryAction} className={styles.domainForm}>
                <input type="hidden" name="mutation_id" value={mutationId} />
                <input type="hidden" name="return_to" value={returnTo} />
                <input type="hidden" name="invoice_id" value={selectedInvoice.id} />
                <label>Channel<select name="channel" defaultValue="email"><option value="email">Email</option><option value="whatsapp">WhatsApp</option></select></label>
                <label>Retry reason<input name="reason" required maxLength={1000} /></label>
                <div className={styles.domainFormActions}><button className={styles.domainButtonSecondary} type="submit">Retry delivery</button></div>
              </form>
              <form action={voidInvoiceAction} className={styles.domainForm}>
                <input type="hidden" name="mutation_id" value={mutationId} />
                <input type="hidden" name="return_to" value={returnTo} />
                <input type="hidden" name="invoice_id" value={selectedInvoice.id} />
                <label className={styles.domainFormWide}>Void reason<textarea name="reason" required maxLength={1000} /></label>
                <div className={styles.domainFormActions}><button className={styles.domainDangerButton} type="submit">Void invoice</button></div>
              </form>
            </>
          ) : null}
        </section>
      ) : null}

      {canBuildInvoiceBatch ? (
        <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Issue invoice batch</h2><p>Recipients are re-resolved and snapshotted by Django before issue.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>Find recipients<input name="student_q" defaultValue={studentQuery} placeholder="Student name or number" /></label>
          <label>Find published schedule<input name="schedule_q" defaultValue={scheduleQuery} placeholder="Schedule name" /></label>
          <button className={styles.domainButtonSecondary} type="submit">Search batch inputs</button>
        </form>
        <form action={createInvoiceBatchAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label>Published fee schedule
            <select name="fee_schedule_id" required defaultValue="">
              <option value="" disabled>Select a schedule</option>
              {schedules.items.map((schedule) => (
                <option key={schedule.id} value={schedule.id}>{schedule.name} v{schedule.version} · {formatKobo(schedule.total_amount_kobo)}</option>
              ))}
            </select>
          </label>
          <label>Batch name<input name="name" required maxLength={200} /></label>
          <label>Due date<input name="due_date" type="date" required /></label>
          <label className={styles.domainFormWide}>Notes<textarea name="notes" maxLength={5000} /></label>
          <fieldset className={styles.domainFormWide}>
            <legend>Select authoritative student recipients</legend>
            <div className={styles.domainInlineActions}>
              {students.items.map((student) => (
                <label key={student.id}>
                  <input name="student_ids" type="checkbox" value={student.id} />
                  {student.full_name} ({student.student_number})
                </label>
              ))}
            </div>
          </fieldset>
          <div className={styles.domainFormActions}><button className={styles.domainButton} type="submit">Preview and queue batch</button></div>
        </form>
        <PaginationLinks
          basePath="/portal/invoices"
          cursorParam="student_cursor"
          hasMore={students.has_more}
          nextCursor={students.next_cursor}
          query={{
            schedule_q: scheduleQuery,
            student_q: studentQuery,
          }}
        />
        <PaginationLinks
          basePath="/portal/invoices"
          cursorParam="schedule_cursor"
          hasMore={schedules.has_more}
          nextCursor={schedules.next_cursor}
          query={{
            schedule_q: scheduleQuery,
            student_q: studentQuery,
          }}
        />
        </section>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Invoice batch jobs</h2><p>Retry only failed recipients; successful invoices remain immutable.</p></div>
        </div>
        {batches.items.length === 0 ? (
          <EmptyState title="No invoice batches">
            {canBuildInvoiceBatch
              ? "Create the first batch above."
              : "No invoice batch history is available."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Batch</th><th>Recipients</th><th>Issued</th><th>Failed</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{batches.items.map((batch) => (
                <tr key={batch.id}>
                  <td>{batch.name}</td><td>{batch.total_recipients}</td><td>{batch.issued_recipients}</td>
                  <td>{batch.failed_recipients}</td><td><StatusPill status={batch.status} /></td>
                  <td><div className={styles.domainInlineActions}>
                    {batch.failed_recipients > 0 ? (
                      <>
                        <a className={styles.domainButtonSecondary} href={`/portal/downloads/batches/${batch.id}/failures`}>Failure CSV</a>
                        {canIssueInvoices ? (
                          <form action={retryInvoiceBatchAction}>
                          <input type="hidden" name="mutation_id" value={mutationId} />
                          <input type="hidden" name="return_to" value={returnTo} />
                          <input type="hidden" name="batch_id" value={batch.id} />
                          <button className={styles.domainButtonSecondary} type="submit">Retry failures</button>
                          </form>
                        ) : null}
                      </>
                    ) : "—"}
                  </div></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/invoices"
          cursorParam="batch_cursor"
          hasMore={batches.has_more}
          nextCursor={batches.next_cursor}
          query={{ q: query, state }}
        />
      </section>
    </div>
  );
}
