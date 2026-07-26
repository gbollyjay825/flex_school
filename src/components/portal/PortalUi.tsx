import type { ReactNode } from "react";

import styles from "./portal.module.css";

export const cn = (...classes: Array<string | false | null | undefined>) =>
  classes.filter(Boolean).join(" ");

export function StatusPill({ status }: { status: string }) {
  const normalized = status.toLowerCase().replaceAll("_", "-");
  return (
    <span className={styles.domainStatus} data-status={normalized}>
      {status.replaceAll("_", " ")}
    </span>
  );
}

export function PageNotice({
  error,
  notice,
  requestId,
}: {
  error?: string;
  notice?: string;
  requestId?: string;
}) {
  if (!error && !notice) return null;
  return (
    <div
      className={error ? styles.domainError : styles.domainNotice}
      role={error ? "alert" : "status"}
    >
      <strong>{error ? "Action not completed" : "Saved"}</strong>
      <span>{error ?? notice}</span>
      {requestId ? <small>Request ID: {requestId}</small> : null}
    </div>
  );
}

export function EmptyState({
  action,
  children,
  title,
}: {
  action?: ReactNode;
  children: ReactNode;
  title: string;
}) {
  return (
    <div className={styles.domainEmpty}>
      <strong>{title}</strong>
      <p>{children}</p>
      {action}
    </div>
  );
}

export function PaginationLinks({
  basePath,
  cursorParam = "cursor",
  hasMore,
  nextCursor,
  query,
}: {
  basePath: string;
  cursorParam?: string;
  hasMore: boolean;
  nextCursor: string | null;
  query?: Record<string, string | undefined>;
}) {
  if (!hasMore || !nextCursor) return null;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value) params.set(key, value);
  }
  params.set(cursorParam, nextCursor);
  return (
    <div className={styles.domainPagination}>
      <a href={`${basePath}?${params.toString()}`}>Load the next page</a>
    </div>
  );
}
