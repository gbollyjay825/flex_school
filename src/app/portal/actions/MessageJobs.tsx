import {
  cancelMessageJobAction,
  createMessageJobAction,
  dispatchMessageJobAction,
} from "@/app/portal/_actions/communications";
import {
  EmptyState,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import type {
  CommunicationChannel,
  MessageAudienceKind,
  MessageJob,
  MessageJobPreview,
  MessageJobStatus,
  MessageRecipient,
  MessageTemplate,
} from "@/lib/server/communications-domain";

import { formatUtcTimestamp } from "./presentation";

interface MessageJobsProps {
  approvedTemplateCode?: string;
  approvedTemplates: MessageTemplate[];
  canManage: boolean;
  filters: {
    audienceKind?: MessageAudienceKind;
    channel?: CommunicationChannel;
    status?: MessageJobStatus;
  };
  jobLinks: Record<string, string>;
  jobs: MessageJob[];
  mutationId: string;
  nextJobsHref?: string;
  nextRecipientsHref?: string;
  nextTemplatesHref?: string;
  preview: MessageJobPreview | null;
  recipients: MessageRecipient[];
  returnTo: string;
  selectedJob: MessageJob | null;
}

function MutationFields({
  mutationId,
  returnTo,
}: {
  mutationId: string;
  returnTo: string;
}) {
  return (
    <>
      <input type="hidden" name="mutation_id" value={mutationId} />
      <input type="hidden" name="return_to" value={returnTo} />
    </>
  );
}

function targetDescription(audienceKind: MessageAudienceKind): string {
  switch (audienceKind) {
    case "class_guardians":
      return "Class ID required";
    case "student_guardians":
      return "Student ID required";
    case "invoice_guardian":
      return "Invoice ID required";
    default:
      return "No target ID";
  }
}

export function MessageJobs({
  approvedTemplateCode,
  approvedTemplates,
  canManage,
  filters,
  jobLinks,
  jobs,
  mutationId,
  nextJobsHref,
  nextRecipientsHref,
  nextTemplatesHref,
  preview,
  recipients,
  returnTo,
  selectedJob,
}: MessageJobsProps) {
  const canCancel =
    canManage &&
    selectedJob &&
    ["draft", "scheduled", "queued"].includes(selectedJob.status);

  return (
    <section className={styles.domainPanel} aria-labelledby="message-jobs-title">
      <div className={styles.domainPanelHeader}>
        <div>
          <h2 id="message-jobs-title">Recipient snapshots and message jobs</h2>
          <p>
            Django calculates each audience and freezes its recipients before
            preview, scheduling, or dispatch.
          </p>
        </div>
      </div>

      {canManage ? (
        <>
        <form className={styles.domainFilter} method="get">
          <label>
            Find approved template by code
            <input
              name="approved_template_code"
              defaultValue={approvedTemplateCode}
              maxLength={100}
              placeholder="For example fee-reminder"
            />
          </label>
          <button className={styles.domainButtonSecondary} type="submit">
            Find template
          </button>
        </form>
        <form action={createMessageJobAction} className={styles.domainForm}>
        <MutationFields mutationId={mutationId} returnTo={returnTo} />
        <label>
          Job name
          <input
            name="name"
            required
            maxLength={200}
            placeholder="Second-term overdue reminder"
          />
        </label>
        <label>
          Approved template
          <select name="template_id" required defaultValue="">
            <option value="" disabled>
              Select an approved template
            </option>
            {approvedTemplates.map((template) => (
              <option key={template.id} value={template.id}>
                {template.name} · {template.channel} · v{template.version}
              </option>
            ))}
          </select>
        </label>
        <label>
          Server-calculated audience
          <select name="audience_kind" required defaultValue="all_guardians">
            <option value="all_guardians">All guardians</option>
            <option value="class_guardians">Guardians for one class</option>
            <option value="student_guardians">
              Guardians for one student
            </option>
            <option value="outstanding_invoice_guardians">
              Guardians with outstanding invoices
            </option>
            <option value="invoice_guardian">
              Guardian for one invoice
            </option>
          </select>
        </label>
        <label>
          Target ID
          <input
            name="target_id"
            maxLength={36}
            placeholder="Required only for class, student, or invoice audiences"
          />
        </label>
        <div className={styles.domainFormActions}>
          <button
            className={styles.domainButton}
            type="submit"
            disabled={approvedTemplates.length === 0}
          >
            Calculate and freeze audience
          </button>
        </div>
        </form>
        {nextTemplatesHref ? (
          <div className={styles.domainPagination}>
            <a href={nextTemplatesHref}>Load the next approved templates</a>
          </div>
        ) : null}
        </>
      ) : null}

      {canManage && approvedTemplates.length === 0 ? (
        <div className={styles.domainError} role="alert">
          <strong>No approved template is available</strong>
          <span>Approve an email or WhatsApp template before creating a job.</span>
        </div>
      ) : null}

      <form className={styles.domainFilter} method="get">
        <label>
          Job status
          <select name="job_status" defaultValue={filters.status ?? ""}>
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="scheduled">Scheduled</option>
            <option value="queued">Queued</option>
            <option value="processing">Processing</option>
            <option value="completed">Completed</option>
            <option value="partial_failure">Partial failure</option>
            <option value="failed">Failed</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </label>
        <label>
          Channel
          <select name="job_channel" defaultValue={filters.channel ?? ""}>
            <option value="">All channels</option>
            <option value="email">Email</option>
            <option value="whatsapp">WhatsApp</option>
          </select>
        </label>
        <label>
          Audience
          <select
            name="job_audience"
            defaultValue={filters.audienceKind ?? ""}
          >
            <option value="">All audiences</option>
            <option value="all_guardians">All guardians</option>
            <option value="class_guardians">Class guardians</option>
            <option value="student_guardians">Student guardians</option>
            <option value="outstanding_invoice_guardians">
              Outstanding invoice guardians
            </option>
            <option value="invoice_guardian">Invoice guardian</option>
          </select>
        </label>
        <button className={styles.domainButtonSecondary} type="submit">
          Apply job filters
        </button>
      </form>

      {jobs.length === 0 ? (
        <EmptyState title="No message jobs">
          {canManage
            ? "Create a recipient snapshot above. Nothing is sent until a draft is explicitly dispatched or scheduled."
            : "No message jobs match the current filters."}
        </EmptyState>
      ) : (
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Job</th>
                <th>Audience</th>
                <th>Recipients</th>
                <th>Delivery</th>
                <th>Status</th>
                <th>Review</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td>
                    <strong>{job.name}</strong>
                    <br />
                    <small>
                      {job.channel} · template v{job.template_version}
                    </small>
                  </td>
                  <td>
                    {job.audience_kind.replaceAll("_", " ")}
                    <br />
                    <small>
                      {job.target_id ??
                        targetDescription(job.audience_kind)}
                    </small>
                  </td>
                  <td>{job.total_recipients}</td>
                  <td>
                    {job.delivered_recipients} delivered ·{" "}
                    {job.failed_recipients} failed ·{" "}
                    {job.suppressed_recipients} suppressed
                  </td>
                  <td>
                    <StatusPill status={job.status} />
                  </td>
                  <td>
                    <a href={jobLinks[job.id]}>
                      {canManage ? "Preview and manage" : "Preview"}
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {nextJobsHref ? (
        <div className={styles.domainPagination}>
          <a href={nextJobsHref}>Load more message jobs</a>
        </div>
      ) : null}

      {selectedJob && preview ? (
        <section aria-labelledby="selected-message-job">
          <div className={styles.domainPanelHeader}>
            <div>
              <h2 id="selected-message-job">{selectedJob.name}</h2>
              <p>
                Immutable preview for {preview.sample_recipient_name}; one of{" "}
                {preview.total_recipients} frozen recipients. Destinations are
                masked below.
              </p>
            </div>
            <StatusPill status={selectedJob.status} />
          </div>

          <dl className={styles.domainDetails}>
            <div>
              <dt>Channel</dt>
              <dd>{preview.channel}</dd>
            </div>
            <div>
              <dt>Snapshot created</dt>
              <dd>{formatUtcTimestamp(selectedJob.snapshot_at)} UTC</dd>
            </div>
            <div>
              <dt>Scheduled for</dt>
              <dd>
                {selectedJob.scheduled_for
                  ? `${formatUtcTimestamp(selectedJob.scheduled_for)} UTC`
                  : "Not scheduled"}
              </dd>
            </div>
            <div>
              <dt>Snapshot checksum</dt>
              <dd>
                <code>{selectedJob.snapshot_checksum}</code>
              </dd>
            </div>
          </dl>

          <div className={styles.messagePreviewGrid}>
            <section className={styles.messagePreviewCard}>
              <div className={styles.messagePreviewHeading}>
                <div>
                  <strong>
                    {preview.channel === "email"
                      ? "Email preview"
                      : "WhatsApp preview"}
                  </strong>
                  <span>Rendered by Django from the frozen snapshot</span>
                </div>
              </div>
              {preview.subject ? (
                <label>
                  Subject
                  <input
                    className={styles.fieldInput}
                    value={preview.subject}
                    readOnly
                  />
                </label>
              ) : null}
              <label>
                <span className="sr-only">Rendered message body</span>
                <textarea
                  className={styles.messageTextarea}
                  value={preview.body_text}
                  readOnly
                  rows={8}
                />
              </label>
              {preview.provider_template_name ? (
                <small>
                  Meta template: {preview.provider_template_name} ·{" "}
                  {preview.provider_language_code}
                </small>
              ) : null}
            </section>
          </div>

          {canManage && selectedJob.status === "draft" ? (
            <div className={styles.domainGrid}>
              <form
                action={dispatchMessageJobAction}
                className={styles.domainForm}
              >
                <MutationFields mutationId={mutationId} returnTo={returnTo} />
                <input type="hidden" name="job_id" value={selectedJob.id} />
                <div className={styles.domainFormWide}>
                  <strong>Send now</strong>
                  <p>
                    Queue the frozen snapshot immediately. Provider confirmation
                    determines the final delivery status.
                  </p>
                </div>
                <div className={styles.domainFormActions}>
                  <button className={styles.domainButton} type="submit">
                    Queue delivery now
                  </button>
                </div>
              </form>

              <form
                action={dispatchMessageJobAction}
                className={styles.domainForm}
              >
                <MutationFields mutationId={mutationId} returnTo={returnTo} />
                <input type="hidden" name="job_id" value={selectedJob.id} />
                <label className={styles.domainFormWide}>
                  Schedule date and time (UTC)
                  <input
                    name="scheduled_for"
                    type="datetime-local"
                    required
                  />
                </label>
                <div className={styles.domainFormActions}>
                  <button
                    className={styles.domainButtonSecondary}
                    type="submit"
                  >
                    Schedule delivery
                  </button>
                </div>
              </form>
            </div>
          ) : null}

          {canCancel ? (
            <form
              action={cancelMessageJobAction}
              className={styles.domainForm}
            >
              <MutationFields mutationId={mutationId} returnTo={returnTo} />
              <input type="hidden" name="job_id" value={selectedJob.id} />
              <label className={styles.domainFormWide}>
                Cancellation reason
                <input
                  name="reason"
                  required
                  minLength={5}
                  maxLength={500}
                />
              </label>
              <div className={styles.domainFormActions}>
                <button className={styles.domainDangerButton} type="submit">
                  Cancel message job
                </button>
              </div>
            </form>
          ) : null}

          {recipients.length === 0 ? (
            <EmptyState title="No recipient snapshot">
              This job cannot be dispatched until Django has frozen at least
              one eligible recipient.
            </EmptyState>
          ) : (
            <div className={styles.domainTableWrap}>
              <table className={styles.domainTable}>
                <thead>
                  <tr>
                    <th>Recipient</th>
                    <th>Destination</th>
                    <th>Channel</th>
                    <th>Latest status</th>
                    <th>Attempts</th>
                  </tr>
                </thead>
                <tbody>
                  {recipients.map((recipient) => (
                    <tr key={recipient.id}>
                      <td>{recipient.recipient_name}</td>
                      <td>{recipient.destination_hint}</td>
                      <td>{recipient.channel}</td>
                      <td>
                        <StatusPill status={recipient.latest_status} />
                      </td>
                      <td>{recipient.attempt_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {nextRecipientsHref ? (
            <div className={styles.domainPagination}>
              <a href={nextRecipientsHref}>Load more frozen recipients</a>
            </div>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}
