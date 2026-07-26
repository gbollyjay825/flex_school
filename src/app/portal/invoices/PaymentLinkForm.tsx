"use client";

import { useActionState } from "react";

import {
  createPaymentLinkAction,
  type PaymentLinkActionState,
} from "@/app/portal/_actions/domain";
import styles from "@/components/portal/portal.module.css";

const INITIAL_STATE: PaymentLinkActionState = {};

export function PaymentLinkForm({
  invoiceId,
  mutationId,
}: {
  invoiceId: string;
  mutationId: string;
}) {
  const [state, action, pending] = useActionState(
    createPaymentLinkAction,
    INITIAL_STATE,
  );
  const absoluteUrl =
    state.paymentUrl && typeof window !== "undefined"
      ? new URL(state.paymentUrl, window.location.origin).toString()
      : "";

  return (
    <form action={action} className={styles.domainForm}>
      <input type="hidden" name="invoice_id" value={invoiceId} />
      <input type="hidden" name="mutation_id" value={mutationId} />
      <label>
        Link expires at
        <input name="expires_at" type="datetime-local" required />
      </label>
      <div className={styles.domainFormActions}>
        <button className={styles.domainButtonSecondary} disabled={pending} type="submit">
          {pending ? "Creating…" : "Create secure parent payment link"}
        </button>
      </div>
      {state.error ? (
        <div className={styles.domainError} role="alert">
          <strong>Link not created</strong>
          <span>{state.error}</span>
          {state.requestId ? <small>Request ID: {state.requestId}</small> : null}
        </div>
      ) : null}
      {absoluteUrl ? (
        <div className={styles.domainNotice} role="status">
          <strong>Share this private parent link</strong>
          <a href={absoluteUrl}>{absoluteUrl}</a>
        </div>
      ) : null}
    </form>
  );
}
