"use client";

import { useEffect } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

import styles from "@/components/portal/portal.module.css";

export default function PortalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Portal route failed", {
      digest: error.digest,
      message: error.message,
    });
  }, [error]);

  return (
    <main className={styles.accessState}>
      <section className={styles.accessStateCard} role="alert">
        <span className={styles.accessStateIcon}>
          <AlertTriangle aria-hidden="true" size={24} />
        </span>
        <p className={styles.accessStateEyebrow}>SOMETHING WENT WRONG</p>
        <h1>We could not complete that request</h1>
        <p>
          Nothing was confirmed as successful. Retry the request, or contact
          support with the reference below if the problem continues.
        </p>
        {error.digest ? (
          <p className={styles.accessStateRequestId}>
            Reference: <code>{error.digest}</code>
          </p>
        ) : null}
        <div className={styles.accessStateActions}>
          <button type="button" onClick={reset}>
            <RefreshCw aria-hidden="true" size={16} />
            Try again
          </button>
        </div>
      </section>
    </main>
  );
}
