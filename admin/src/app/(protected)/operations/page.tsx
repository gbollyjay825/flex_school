import type { Metadata } from "next";
import {
  Activity,
  CircleAlert,
  Clock3,
  ListRestart,
  Search,
  Webhook,
} from "lucide-react";
import { requeueDeadLetterAction } from "@/app/actions";
import { DirectoryPagination } from "@/components/directory-pagination";
import { MutationForm } from "@/components/mutation-form";
import { PageHeader, StatusBadge } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDateTime, formatNumber } from "@/lib/format";

export const metadata: Metadata = { title: "Operations" };

type OperationsSearchParams = {
  outbox_status?: string;
  topic?: string;
  outbox_cursor?: string;
  task_state?: string;
  task_name?: string;
  task_cursor?: string;
  include_requeued?: string;
  dead_letter_cursor?: string;
  requeue?: string;
};

function duration(value: number | null): string {
  if (value === null) return "No waiting work";
  if (value < 60) return `${Math.round(value)} sec`;
  if (value < 3_600) return `${Math.round(value / 60)} min`;
  return `${(value / 3_600).toFixed(1)} hr`;
}

function errorSummary(code: string, message: string): string {
  if (!code && !message) return "No recorded error";
  return [code, message].filter(Boolean).join(" · ");
}

export default async function OperationsPage({
  searchParams,
}: {
  searchParams: Promise<OperationsSearchParams>;
}) {
  const viewer = await requirePermission("platform.dashboard.read");
  const parameters = await searchParams;
  const outboxStatus = parameters.outbox_status ?? "all";
  const topic = parameters.topic ?? "";
  const taskState = parameters.task_state ?? "all";
  const taskName = parameters.task_name ?? "";
  const includeRequeued = parameters.include_requeued === "true";
  const api = await getAdminApi();

  const [metrics, outbox, taskRuns, deadLetters, readiness] = await Promise.all([
    api.getQueueMetrics(),
    api.listOutboxEvents({
      status: outboxStatus,
      topic,
      cursor: parameters.outbox_cursor,
      pageSize: 25,
    }),
    api.listTaskRuns({
      state: taskState,
      taskName,
      cursor: parameters.task_cursor,
      pageSize: 25,
    }),
    api.listDeadLetters({
      includeRequeued,
      cursor: parameters.dead_letter_cursor,
      pageSize: 25,
    }),
    hasPermission(viewer.permissions, "platform.providers.read")
      ? api.getProviderReadiness()
      : Promise.resolve(null),
  ]);

  const preserved = {
    outbox_status: outboxStatus,
    topic,
    task_state: taskState,
    task_name: taskName,
    include_requeued: includeRequeued ? "true" : undefined,
  };

  return (
    <>
      <PageHeader
        eyebrow="Durable processing"
        title="Operations"
        description="Live queue, webhook, provider-configuration, task-run and dead-letter diagnostics from Django. Requeue is an audited recovery action and never represents an unconfirmed result as successful."
      />
      {parameters.requeue === "success" && (
        <p className="formMessage formMessageSuccess operationsNotice" role="status">
          The dead-letter occurrence was requeued and audited.
        </p>
      )}

      <section className="metricLedger operationsMetrics" aria-label="Queue health">
        <article className="metricCell">
          <span className="metricIndex">01</span>
          <ListRestart aria-hidden="true" size={20} />
          <strong>{formatNumber(metrics.pending + metrics.retrying)}</strong>
          <span>Ready or retrying</span>
          <small>Oldest: {duration(metrics.oldestReadyAgeSeconds)}</small>
        </article>
        <article className="metricCell">
          <span className="metricIndex">02</span>
          <CircleAlert aria-hidden="true" size={20} />
          <strong>{formatNumber(metrics.unresolvedDeadLetters)}</strong>
          <span>Unresolved dead letters</span>
          <small>{formatNumber(metrics.deadLetter)} outbox events</small>
        </article>
        <article className="metricCell">
          <span className="metricIndex">03</span>
          <Webhook aria-hidden="true" size={20} />
          <strong>{formatNumber(metrics.unprocessedWebhooks)}</strong>
          <span>Unprocessed webhooks</span>
          <small>Oldest: {duration(metrics.oldestUnprocessedWebhookAgeSeconds)}</small>
        </article>
        <article className="metricCell">
          <span className="metricIndex">04</span>
          <Activity aria-hidden="true" size={20} />
          <strong>{formatNumber(metrics.totalRetries)}</strong>
          <span>Recorded retries</span>
          <small>{formatNumber(metrics.totalAttempts)} total attempts</small>
        </article>
      </section>

      {readiness && (
        <section className="paperPanel providerPanel" aria-labelledby="operations-provider-heading">
          <div className="panelHeading">
            <div>
              <p className="eyebrow">Activation gates</p>
              <h2 id="operations-provider-heading">Integration configuration</h2>
            </div>
            <p className="panelNote">
              Configuration is checked here without network probes. Reachability and real-provider
              outcomes remain explicit activation gates.
            </p>
          </div>
          <div className="providerGrid">
            {readiness.providers.map((provider) => (
              <article className="providerCard" key={provider.provider}>
                <Clock3 aria-hidden="true" size={18} />
                <div>
                  <strong>{provider.provider}</strong>
                  <small>{provider.mode} · {provider.reason}</small>
                </div>
                <StatusBadge value={provider.configurationReady ? "configured" : "not configured"} />
              </article>
            ))}
          </div>
        </section>
      )}

      <section className="paperPanel tablePanel operationsPanel" aria-labelledby="outbox-heading">
        <div className="panelHeading">
          <div><p className="eyebrow">Transactional outbox</p><h2 id="outbox-heading">Source work</h2></div>
          <p className="panelNote">{formatNumber(metrics.dispatched)} dispatched · {formatNumber(metrics.dispatching)} dispatching</p>
        </div>
        <form className="filterBar" method="get">
          <label className="searchField">
            <Search aria-hidden="true" size={16} />
            <span className="srOnly">Filter outbox by exact topic</span>
            <input name="topic" defaultValue={topic} placeholder="Exact topic" />
          </label>
          <label className="selectField"><span>Status
            <select name="outbox_status" defaultValue={outboxStatus}>
              <option value="all">Any status</option>
              <option value="pending">Pending</option>
              <option value="dispatching">Dispatching</option>
              <option value="retrying">Retrying</option>
              <option value="dispatched">Dispatched</option>
              <option value="dead_letter">Dead letter</option>
            </select>
          </span></label>
          <input type="hidden" name="task_state" value={taskState} />
          <input type="hidden" name="task_name" value={taskName} />
          {includeRequeued && <input type="hidden" name="include_requeued" value="true" />}
          <button className="secondaryButton" type="submit">Apply filters</button>
          <span className="resultCount">Showing {outbox.items.length}{outbox.hasMore ? "+" : ""} events</span>
        </form>
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable outbox events">
          <table className="dataTable operationsTable">
            <thead><tr><th>Created / topic</th><th>Queue</th><th>Status</th><th>Attempts</th><th>Tenant / aggregate</th><th>Last error</th></tr></thead>
            <tbody>
              {outbox.items.map((event) => (
                <tr key={event.id}>
                  <td><span className="twoLine"><strong>{formatDateTime(event.createdAt)}</strong><small>{event.topic}</small></span></td>
                  <td className="monoCell">{event.queue}</td>
                  <td><StatusBadge value={event.status} /></td>
                  <td>{event.attemptCount} / {event.maxAttempts}</td>
                  <td><span className="twoLine"><strong>{event.schoolId ?? "Platform"}</strong><small>{event.aggregateType || "No aggregate"} {event.aggregateId ?? ""}</small></span></td>
                  <td className="operationsError">{errorSummary(event.lastErrorCode, event.lastErrorMessage)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {outbox.items.length === 0 && <p className="noResults">No outbox events match those filters.</p>}
        <DirectoryPagination
          nextCursor={outbox.nextCursor}
          hasMore={outbox.hasMore}
          cursorParameter="outbox_cursor"
          parameters={{
            ...preserved,
            task_cursor: parameters.task_cursor,
            dead_letter_cursor: parameters.dead_letter_cursor,
          }}
          label="Outbox events"
        />
      </section>

      <section className="paperPanel tablePanel operationsPanel" aria-labelledby="task-runs-heading">
        <div className="panelHeading">
          <div><p className="eyebrow">Celery execution</p><h2 id="task-runs-heading">Task runs</h2></div>
          <p className="panelNote">Oldest running: {duration(metrics.oldestRunningTaskAgeSeconds)}</p>
        </div>
        <form className="filterBar" method="get">
          <label className="searchField">
            <Search aria-hidden="true" size={16} />
            <span className="srOnly">Filter task runs by exact task name</span>
            <input name="task_name" defaultValue={taskName} placeholder="Exact task name" />
          </label>
          <label className="selectField"><span>State
            <select name="task_state" defaultValue={taskState}>
              <option value="all">Any state</option>
              <option value="received">Received</option>
              <option value="running">Running</option>
              <option value="succeeded">Succeeded</option>
              <option value="retrying">Retrying</option>
              <option value="failed">Failed</option>
              <option value="dead_letter">Dead letter</option>
            </select>
          </span></label>
          <input type="hidden" name="outbox_status" value={outboxStatus} />
          <input type="hidden" name="topic" value={topic} />
          {includeRequeued && <input type="hidden" name="include_requeued" value="true" />}
          <button className="secondaryButton" type="submit">Apply filters</button>
          <span className="resultCount">Showing {taskRuns.items.length}{taskRuns.hasMore ? "+" : ""} runs</span>
        </form>
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable task runs">
          <table className="dataTable operationsTable">
            <thead><tr><th>Created / task</th><th>Queue</th><th>State</th><th>Deliveries</th><th>Outbox event</th><th>Last error</th></tr></thead>
            <tbody>
              {taskRuns.items.map((run) => (
                <tr key={run.id}>
                  <td><span className="twoLine"><strong>{formatDateTime(run.createdAt)}</strong><small>{run.taskName}</small></span></td>
                  <td className="monoCell">{run.queue}</td>
                  <td><StatusBadge value={run.state} /></td>
                  <td>{formatNumber(run.deliveryCount)}</td>
                  <td className="monoCell">{run.outboxEventId ?? "—"}</td>
                  <td className="operationsError">{errorSummary(run.lastErrorCode, run.lastErrorMessage)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {taskRuns.items.length === 0 && <p className="noResults">No task runs match those filters.</p>}
        <DirectoryPagination
          nextCursor={taskRuns.nextCursor}
          hasMore={taskRuns.hasMore}
          cursorParameter="task_cursor"
          parameters={{
            ...preserved,
            outbox_cursor: parameters.outbox_cursor,
            dead_letter_cursor: parameters.dead_letter_cursor,
          }}
          label="Task runs"
        />
      </section>

      <section className="paperPanel tablePanel operationsPanel" aria-labelledby="dead-letters-heading">
        <div className="panelHeading">
          <div><p className="eyebrow">Recovery queue</p><h2 id="dead-letters-heading">Dead letters</h2></div>
          <p className="panelNote">Payloads are intentionally excluded. Review the recorded topic, digest and failure before requeueing.</p>
        </div>
        <form className="filterBar" method="get">
          <label className="checkboxField">
            <input
              type="checkbox"
              name="include_requeued"
              value="true"
              defaultChecked={includeRequeued}
            />
            Include previously requeued occurrences
          </label>
          <input type="hidden" name="outbox_status" value={outboxStatus} />
          <input type="hidden" name="topic" value={topic} />
          <input type="hidden" name="task_state" value={taskState} />
          <input type="hidden" name="task_name" value={taskName} />
          <button className="secondaryButton" type="submit">Apply filter</button>
          <span className="resultCount">Showing {deadLetters.items.length}{deadLetters.hasMore ? "+" : ""} failures</span>
        </form>
        <div className="tableScroll" tabIndex={0} aria-label="Scrollable dead letters">
          <table className="dataTable operationsTable">
            <thead><tr><th>Last failure / topic</th><th>Queue</th><th>Attempts</th><th>Reason</th><th>Digest / event</th><th>Recovery</th></tr></thead>
            <tbody>
              {deadLetters.items.map((record) => (
                <tr key={record.id}>
                  <td><span className="twoLine"><strong>{formatDateTime(record.lastFailedAt)}</strong><small>{record.topic}</small></span></td>
                  <td className="monoCell">{record.queue}</td>
                  <td>{formatNumber(record.attempts)}</td>
                  <td className="operationsError">{record.reasonCode} · {record.reasonMessage}</td>
                  <td><span className="twoLine monoCell"><strong>{record.payloadDigest}</strong><small>{record.outboxEventId}</small></span></td>
                  <td>
                    {record.requeuedAt
                      ? <span className="twoLine"><StatusBadge value="requeued" /><small>{formatDateTime(record.requeuedAt)}</small></span>
                      : hasPermission(viewer.permissions, "platform.jobs.manage")
                        ? (
                          <details className="inlineAction">
                            <summary>Review and requeue</summary>
                            <MutationForm
                              action={requeueDeadLetterAction}
                              className="inlineMutationForm"
                              submitLabel="Requeue reviewed failure"
                              pendingLabel="Requeueing…"
                            >
                              <input type="hidden" name="deadLetterId" value={record.id} />
                              <label className="fieldLabel">
                                Audit reason
                                <textarea
                                  name="reason"
                                  minLength={5}
                                  maxLength={1000}
                                  required
                                  placeholder="Provider recovery verified; safe to retry"
                                />
                              </label>
                              <label className="checkboxField">
                                <input type="checkbox" name="confirmed" required />
                                I reviewed this occurrence and confirm it is safe to requeue
                              </label>
                            </MutationForm>
                          </details>
                        )
                        : <span className="inlineHint">Read-only access</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {deadLetters.items.length === 0 && <p className="noResults">No dead-letter occurrences match that filter.</p>}
        <DirectoryPagination
          nextCursor={deadLetters.nextCursor}
          hasMore={deadLetters.hasMore}
          cursorParameter="dead_letter_cursor"
          parameters={{
            ...preserved,
            outbox_cursor: parameters.outbox_cursor,
            task_cursor: parameters.task_cursor,
          }}
          label="Dead letters"
        />
      </section>
    </>
  );
}
