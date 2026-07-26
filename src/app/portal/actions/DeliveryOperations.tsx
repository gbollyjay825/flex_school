import { retryMessageDeliveryAction } from "@/app/portal/_actions/communications";
import {
  EmptyState,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import type {
  CommunicationChannel,
  DeliveryAttempt,
  DeliveryStatus,
} from "@/lib/server/communications-domain";

import { formatUtcTimestamp } from "./presentation";

interface DeliveryOperationsProps {
  attempts: DeliveryAttempt[];
  canManage: boolean;
  filters: {
    channel?: CommunicationChannel;
    messageJobId?: string;
    status?: DeliveryStatus;
  };
  jobLinks: Record<string, string>;
  mutationId: string;
  nextHref?: string;
  returnTo: string;
}

export function DeliveryOperations({
  attempts,
  canManage,
  filters,
  jobLinks,
  mutationId,
  nextHref,
  returnTo,
}: DeliveryOperationsProps) {
  return (
    <section
      className={styles.domainPanel}
      aria-labelledby="delivery-operations-title"
    >
      <div className={styles.domainPanelHeader}>
        <div>
          <h2 id="delivery-operations-title">Delivery operations</h2>
          <p>
            Provider-confirmed attempts and append-only event history. Retry is
            available only after a terminal failure.
          </p>
        </div>
      </div>

      <form className={styles.domainFilter} method="get">
        <label>
          Delivery status
          <select name="delivery_status" defaultValue={filters.status ?? ""}>
            <option value="">All statuses</option>
            <option value="queued">Queued</option>
            <option value="processing">Processing</option>
            <option value="submitted">Submitted</option>
            <option value="delivered">Delivered</option>
            <option value="read">Read</option>
            <option value="failed">Failed</option>
            <option value="suppressed">Suppressed</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </label>
        <label>
          Channel
          <select name="delivery_channel" defaultValue={filters.channel ?? ""}>
            <option value="">All channels</option>
            <option value="email">Email</option>
            <option value="whatsapp">WhatsApp</option>
          </select>
        </label>
        <label>
          Message job ID
          <input
            name="delivery_job"
            defaultValue={filters.messageJobId ?? ""}
            maxLength={36}
            placeholder="Optional UUID"
          />
        </label>
        <button className={styles.domainButtonSecondary} type="submit">
          Apply delivery filters
        </button>
      </form>

      {attempts.length === 0 ? (
        <EmptyState title="No delivery attempts">
          Attempts appear only after a message job reaches its dispatch time.
        </EmptyState>
      ) : (
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Destination</th>
                <th>Provider</th>
                <th>Attempt</th>
                <th>Status</th>
                <th>Timeline</th>
                <th>Recovery</th>
              </tr>
            </thead>
            <tbody>
              {attempts.map((attempt) => {
                const retryable = [
                  "failed",
                  "suppressed",
                  "cancelled",
                ].includes(attempt.status);
                return (
                  <tr key={attempt.id}>
                    <td>
                      <strong>{attempt.destination_hint}</strong>
                      <br />
                      <small>{attempt.channel}</small>
                    </td>
                    <td>
                      {attempt.provider}
                      {attempt.provider_message_id ? (
                        <>
                          <br />
                          <small>{attempt.provider_message_id}</small>
                        </>
                      ) : null}
                    </td>
                    <td>
                      #{attempt.attempt_number}
                      <br />
                      <a href={jobLinks[attempt.message_job_id]}>Open job</a>
                    </td>
                    <td>
                      <StatusPill status={attempt.status} />
                      {attempt.failure_code ? (
                        <>
                          <br />
                          <small>
                            {attempt.failure_code}: {attempt.failure_detail}
                          </small>
                        </>
                      ) : null}
                    </td>
                    <td>
                      <details>
                        <summary>{attempt.events.length} events</summary>
                        <ol>
                          {attempt.events.map((event) => (
                            <li key={event.id}>
                              <strong>{event.status}</strong> ·{" "}
                              {formatUtcTimestamp(event.occurred_at)} UTC
                              {event.detail ? ` · ${event.detail}` : ""}
                            </li>
                          ))}
                        </ol>
                      </details>
                    </td>
                    <td>
                      {canManage && retryable ? (
                        <form
                          action={retryMessageDeliveryAction}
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
                            name="attempt_id"
                            value={attempt.id}
                          />
                          <input
                            name="reason"
                            required
                            minLength={5}
                            maxLength={500}
                            aria-label={`Reason to retry attempt ${attempt.attempt_number}`}
                            placeholder={
                              attempt.status === "suppressed"
                                ? "Release suppression first"
                                : "Retry reason"
                            }
                          />
                          <button
                            className={styles.domainButtonSecondary}
                            type="submit"
                          >
                            Retry delivery
                          </button>
                        </form>
                      ) : retryable ? (
                        "Read only"
                      ) : (
                        "No action required"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {nextHref ? (
        <div className={styles.domainPagination}>
          <a href={nextHref}>Load more delivery attempts</a>
        </div>
      ) : null}
    </section>
  );
}
