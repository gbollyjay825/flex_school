import {
  approveMessageTemplateAction,
  createMessageTemplateAction,
  createMessageTemplateVersionAction,
  retireMessageTemplateAction,
  updateMessageTemplateAction,
} from "@/app/portal/_actions/communications";
import {
  EmptyState,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import type {
  CommunicationChannel,
  MessageTemplate,
  MessageTemplatePurpose,
  MessageTemplateStatus,
} from "@/lib/server/communications-domain";

interface TemplateManagementProps {
  canManage: boolean;
  filters: {
    channel?: CommunicationChannel;
    purpose?: MessageTemplatePurpose;
    status?: MessageTemplateStatus;
  };
  mutationId: string;
  nextHref?: string;
  returnTo: string;
  templates: MessageTemplate[];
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

export function TemplateManagement({
  canManage,
  filters,
  mutationId,
  nextHref,
  returnTo,
  templates,
}: TemplateManagementProps) {
  const drafts = templates.filter((template) => template.status === "draft");

  return (
    <section className={styles.domainPanel} aria-labelledby="templates-title">
      <div className={styles.domainPanelHeader}>
        <div>
          <h2 id="templates-title">Approved message templates</h2>
          <p>
            Draft, approve, version, and retire governed email or WhatsApp
            content. Approved versions are immutable.
          </p>
        </div>
      </div>

      <form className={styles.domainFilter} method="get">
        <label>
          Status
          <select name="template_status" defaultValue={filters.status ?? ""}>
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="approved">Approved</option>
            <option value="retired">Retired</option>
          </select>
        </label>
        <label>
          Channel
          <select name="template_channel" defaultValue={filters.channel ?? ""}>
            <option value="">All channels</option>
            <option value="email">Email</option>
            <option value="whatsapp">WhatsApp</option>
          </select>
        </label>
        <label>
          Purpose
          <select name="template_purpose" defaultValue={filters.purpose ?? ""}>
            <option value="">All purposes</option>
            <option value="general">General</option>
            <option value="invoice_issued">Invoice issued</option>
          </select>
        </label>
        <button className={styles.domainButtonSecondary} type="submit">
          Apply template filters
        </button>
      </form>

      {canManage ? (
        <details>
        <summary>Create a template draft</summary>
        <form
          action={createMessageTemplateAction}
          className={styles.domainForm}
        >
          <MutationFields mutationId={mutationId} returnTo={returnTo} />
          <label>
            Internal code
            <input
              name="code"
              required
              maxLength={80}
              pattern="[a-z0-9_-]+"
              placeholder="overdue_fee_notice"
            />
          </label>
          <label>
            Display name
            <input name="name" required maxLength={200} />
          </label>
          <label>
            Channel
            <select name="channel" defaultValue="email" required>
              <option value="email">Email</option>
              <option value="whatsapp">WhatsApp</option>
            </select>
          </label>
          <label>
            Purpose
            <select name="purpose" defaultValue="general" required>
              <option value="general">General communication</option>
              <option value="invoice_issued">Invoice issued</option>
            </select>
          </label>
          <label className={styles.domainFormWide}>
            Email subject
            <input
              name="subject"
              maxLength={300}
              placeholder="Required for email; leave blank for WhatsApp"
            />
          </label>
          <label className={styles.domainFormWide}>
            Plain-text body
            <textarea
              name="body_text"
              required
              maxLength={100_000}
              placeholder="Use approved variables such as {{recipient_name}}, {{student_name}}, {{school_name}}, and {{outstanding_amount_kobo}}."
            />
          </label>
          <label className={styles.domainFormWide}>
            Email HTML body
            <textarea
              name="body_html"
              maxLength={250_000}
              placeholder="Optional for email; must be blank for WhatsApp"
            />
          </label>
          <label>
            Meta template name
            <input
              name="provider_template_name"
              maxLength={512}
              pattern="[a-z0-9_]+"
              placeholder="Required for WhatsApp"
            />
          </label>
          <label>
            Meta language code
            <input
              name="provider_language_code"
              maxLength={20}
              defaultValue="en"
            />
          </label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">
              Save template draft
            </button>
          </div>
        </form>
        </details>
      ) : null}

      {templates.length === 0 ? (
        <EmptyState title="No message templates">
          {canManage
            ? "Create the first governed template, then approve it before creating a recipient snapshot."
            : "No message templates match the current filters."}
        </EmptyState>
      ) : (
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Template</th>
                <th>Channel</th>
                <th>Purpose</th>
                <th>Variables</th>
                <th>Status</th>
                <th>Lifecycle action</th>
              </tr>
            </thead>
            <tbody>
              {templates.map((template) => (
                <tr key={template.id}>
                  <td>
                    <strong>{template.name}</strong>
                    <br />
                    <small>
                      {template.code} · version {template.version}
                    </small>
                  </td>
                  <td>{template.channel}</td>
                  <td>{template.purpose.replaceAll("_", " ")}</td>
                  <td>
                    {template.variable_names.length
                      ? template.variable_names.join(", ")
                      : "None"}
                  </td>
                  <td>
                    <StatusPill status={template.status} />
                  </td>
                  <td>
                    {!canManage ? (
                      "Read only"
                    ) : template.status === "draft" ? (
                      <form
                        action={approveMessageTemplateAction}
                        className={styles.domainInlineActions}
                      >
                        <MutationFields
                          mutationId={mutationId}
                          returnTo={returnTo}
                        />
                        <input
                          type="hidden"
                          name="template_id"
                          value={template.id}
                        />
                        <button className={styles.domainButton} type="submit">
                          Approve and lock
                        </button>
                      </form>
                    ) : (
                      <div className={styles.domainInlineActions}>
                        <form action={createMessageTemplateVersionAction}>
                          <MutationFields
                            mutationId={mutationId}
                            returnTo={returnTo}
                          />
                          <input
                            type="hidden"
                            name="template_id"
                            value={template.id}
                          />
                          <button
                            className={styles.domainButtonSecondary}
                            type="submit"
                          >
                            Create next version
                          </button>
                        </form>
                        {template.status === "approved" ? (
                          <form
                            action={retireMessageTemplateAction}
                            className={styles.domainInlineActions}
                          >
                            <MutationFields
                              mutationId={mutationId}
                              returnTo={returnTo}
                            />
                            <input
                              type="hidden"
                              name="template_id"
                              value={template.id}
                            />
                            <input
                              aria-label={`Reason to retire ${template.name}`}
                              name="reason"
                              required
                              minLength={5}
                              maxLength={500}
                              placeholder="Retirement reason"
                            />
                            <button
                              className={styles.domainDangerButton}
                              type="submit"
                            >
                              Retire
                            </button>
                          </form>
                        ) : null}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {nextHref ? (
        <div className={styles.domainPagination}>
          <a href={nextHref}>Load more templates</a>
        </div>
      ) : null}

      {canManage ? drafts.map((template) => (
        <details key={`editor-${template.id}`}>
          <summary>
            Edit draft: {template.name} (version {template.version})
          </summary>
          <form
            action={updateMessageTemplateAction}
            className={styles.domainForm}
          >
            <MutationFields mutationId={mutationId} returnTo={returnTo} />
            <input type="hidden" name="template_id" value={template.id} />
            <label>
              Display name
              <input
                name="name"
                required
                maxLength={200}
                defaultValue={template.name}
              />
            </label>
            <label>
              Channel
              <input value={template.channel} readOnly aria-readonly="true" />
            </label>
            <label className={styles.domainFormWide}>
              Email subject
              <input
                name="subject"
                maxLength={300}
                defaultValue={template.subject}
              />
            </label>
            <label className={styles.domainFormWide}>
              Plain-text body
              <textarea
                name="body_text"
                required
                maxLength={100_000}
                defaultValue={template.body_text}
              />
            </label>
            <label className={styles.domainFormWide}>
              Email HTML body
              <textarea
                name="body_html"
                maxLength={250_000}
                defaultValue={template.body_html}
              />
            </label>
            <label>
              Meta template name
              <input
                name="provider_template_name"
                maxLength={512}
                pattern="[a-z0-9_]+"
                defaultValue={template.provider_template_name}
              />
            </label>
            <label>
              Meta language code
              <input
                name="provider_language_code"
                maxLength={20}
                defaultValue={template.provider_language_code}
              />
            </label>
            <div className={styles.domainFormActions}>
              <button className={styles.domainButton} type="submit">
                Update draft
              </button>
            </div>
          </form>
        </details>
      )) : null}
    </section>
  );
}
