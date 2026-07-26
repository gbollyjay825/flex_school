import { AlertTriangle, LockKeyhole, RefreshCw } from "lucide-react";

import styles from "./portal.module.css";

interface PortalAccessStateProps {
  message: string;
  requestId?: string;
  state: "api_unavailable" | "forbidden";
}

export function PortalAccessState({
  message,
  requestId,
  state,
}: PortalAccessStateProps) {
  const unavailable = state === "api_unavailable";
  const Icon = unavailable ? AlertTriangle : LockKeyhole;

  return (
    <main className={styles.accessState}>
      <section className={styles.accessStateCard} aria-live="polite">
        <span className={styles.accessStateIcon}>
          <Icon aria-hidden="true" size={24} />
        </span>
        <p className={styles.accessStateEyebrow}>
          {unavailable ? "SERVICE UNAVAILABLE" : "ACCESS RESTRICTED"}
        </p>
        <h1>
          {unavailable
            ? "We could not load your school workspace"
            : "You cannot access this school workspace"}
        </h1>
        <p>{message}</p>
        {requestId ? (
          <p className={styles.accessStateRequestId}>
            Request ID: <code>{requestId}</code>
          </p>
        ) : null}
        <div className={styles.accessStateActions}>
          {unavailable ? (
            <a href="/portal">
              <RefreshCw aria-hidden="true" size={16} />
              Try again
            </a>
          ) : null}
          <a href="/auth/logout">Sign out</a>
        </div>
      </section>
    </main>
  );
}
