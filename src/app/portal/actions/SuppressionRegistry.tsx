import { changeMessageSuppressionAction } from "@/app/portal/_actions/communications";
import {
  EmptyState,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import type {
  CommunicationChannel,
  SuppressionAction,
  SuppressionEvent,
} from "@/lib/server/communications-domain";

import { formatUtcTimestamp } from "./presentation";

interface SuppressionRegistryProps {
  canManage: boolean;
  events: SuppressionEvent[];
  filters: {
    action?: SuppressionAction;
    channel?: CommunicationChannel;
  };
  mutationId: string;
  nextHref?: string;
  returnTo: string;
}

export function SuppressionRegistry({
  canManage,
  events,
  filters,
  mutationId,
  nextHref,
  returnTo,
}: SuppressionRegistryProps) {
  return (
    <section
      className={styles.domainPanel}
      aria-labelledby="suppression-registry-title"
    >
      <div className={styles.domainPanelHeader}>
        <div>
          <h2 id="suppression-registry-title">Suppression registry</h2>
          <p>
            Suppress or release one email address or E.164 phone number.
            Historical entries store only a keyed destination digest.
          </p>
        </div>
      </div>

      {canManage ? (
        <form
          action={changeMessageSuppressionAction}
          className={styles.domainForm}
        >
        <input type="hidden" name="mutation_id" value={mutationId} />
        <input type="hidden" name="return_to" value={returnTo} />
        <label>
          Channel
          <select name="channel" defaultValue="email" required>
            <option value="email">Email</option>
            <option value="whatsapp">WhatsApp</option>
          </select>
        </label>
        <label>
          Action
          <select name="action" defaultValue="suppress" required>
            <option value="suppress">Suppress future delivery</option>
            <option value="release">Release suppression</option>
          </select>
        </label>
        <label>
          Destination
          <input
            name="destination"
            required
            maxLength={320}
            autoComplete="off"
            placeholder="Email address or E.164 phone"
          />
        </label>
        <label>
          Reason
          <input name="reason" required minLength={5} maxLength={500} />
        </label>
        <div className={styles.domainFormActions}>
          <button className={styles.domainButton} type="submit">
            Record suppression event
          </button>
        </div>
        </form>
      ) : null}

      <form className={styles.domainFilter} method="get">
        <label>
          Channel
          <select
            name="suppression_channel"
            defaultValue={filters.channel ?? ""}
          >
            <option value="">All channels</option>
            <option value="email">Email</option>
            <option value="whatsapp">WhatsApp</option>
          </select>
        </label>
        <label>
          Action
          <select
            name="suppression_action"
            defaultValue={filters.action ?? ""}
          >
            <option value="">All actions</option>
            <option value="suppress">Suppress</option>
            <option value="release">Release</option>
          </select>
        </label>
        <button className={styles.domainButtonSecondary} type="submit">
          Apply suppression filters
        </button>
      </form>

      {events.length === 0 ? (
        <EmptyState title="No suppression events">
          Provider bounces, complaints, invalid recipients, and manual changes
          will appear here.
        </EmptyState>
      ) : (
        <div className={styles.domainTableWrap}>
          <table className={styles.domainTable}>
            <thead>
              <tr>
                <th>Channel</th>
                <th>Destination digest</th>
                <th>Action</th>
                <th>Source</th>
                <th>Reason</th>
                <th>Recorded</th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td>{event.channel}</td>
                  <td>
                    <code>{event.destination_digest}</code>
                  </td>
                  <td>
                    <StatusPill status={event.action} />
                  </td>
                  <td>{event.source.replaceAll("_", " ")}</td>
                  <td>{event.reason}</td>
                  <td>{formatUtcTimestamp(event.created_at)} UTC</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {nextHref ? (
        <div className={styles.domainPagination}>
          <a href={nextHref}>Load more suppression events</a>
        </div>
      ) : null}
    </section>
  );
}
