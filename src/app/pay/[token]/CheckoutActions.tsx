"use client";

import { ExternalLink, LoaderCircle, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { PublicCheckout } from "@/lib/public-payment";

import styles from "./payment.module.css";

interface CheckoutActionsProps {
  initialCheckout: PublicCheckout | null;
  token: string;
}

function checkoutMessage(checkout: PublicCheckout | null): string {
  if (!checkout) return "";
  if (checkout.status === "succeeded") {
    return "Payment confirmed by FlexSchools after Paystack verification.";
  }
  if (checkout.status === "failed") {
    return "Paystack could not confirm this payment. No balance was changed.";
  }
  if (checkout.status === "expired") {
    return "This checkout expired. Start a new checkout to continue.";
  }
  return "Waiting for Paystack verification. This page does not trust browser callback parameters.";
}

export function CheckoutActions({
  initialCheckout,
  token,
}: CheckoutActionsProps) {
  const checkoutKey = useRef(crypto.randomUUID());
  const [checkout, setCheckout] = useState(initialCheckout);
  const [busy, setBusy] = useState<"checkout" | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (
      !checkout ||
      !["pending", "initialized"].includes(checkout.status)
    ) {
      return;
    }
    const interval = window.setInterval(async () => {
      try {
        const response = await fetch(
          `/pay/${encodeURIComponent(token)}/checkouts/${encodeURIComponent(checkout.reference)}`,
          { cache: "no-store" },
        );
        if (!response.ok) return;
        const next = (await response.json()) as PublicCheckout;
        setCheckout(next);
      } catch {
        // A transient polling failure does not change financial state.
      }
    }, 3_000);
    return () => window.clearInterval(interval);
  }, [checkout, token]);

  async function startCheckout() {
    setBusy("checkout");
    setError("");
    try {
      const response = await fetch(
        `/pay/${encodeURIComponent(token)}/checkout`,
        {
          method: "POST",
          headers: { "Idempotency-Key": checkoutKey.current },
        },
      );
      const body = (await response.json()) as
        | PublicCheckout
        | { error?: { message?: string } };
      if (!response.ok || !("authorization_url" in body)) {
        throw new Error(
          "error" in body
            ? body.error?.message
            : "Paystack checkout could not be started.",
        );
      }
      setCheckout(body);
      window.location.assign(body.authorization_url);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Paystack checkout could not be started.",
      );
      setBusy(null);
    }
  }

  return (
    <div className={styles.actions}>
      {checkout ? (
        <div
          className={styles.checkoutState}
          data-status={checkout.status}
          role="status"
        >
          <ShieldCheck aria-hidden="true" size={19} />
          <div>
            <strong>{checkout.status.replace("_", " ")}</strong>
            <p>{checkoutMessage(checkout)}</p>
            <small>Reference: {checkout.reference}</small>
          </div>
        </div>
      ) : null}
      {checkout?.status !== "succeeded" ? (
        <button
          type="button"
          className={styles.payButton}
          onClick={startCheckout}
          disabled={busy !== null}
        >
          {busy === "checkout" ? (
            <LoaderCircle className={styles.spinner} aria-hidden="true" />
          ) : (
            <ShieldCheck aria-hidden="true" size={18} />
          )}
          Pay securely with Paystack
        </button>
      ) : null}
      <div className={styles.divider} aria-hidden="true">
        <span>or</span>
      </div>
      <a
        className={styles.flexFeesButton}
        href={`/pay/${encodeURIComponent(token)}/flexfees`}
        target="_blank"
        rel="nofollow noopener noreferrer"
        data-external-destination="https://flexfees.lsq.app/"
      >
        <ExternalLink aria-hidden="true" size={18} />
        Continue to FlexFees
      </a>
      <p className={styles.disclosure}>
        FlexFees is an external provider. Application, eligibility, approval,
        disbursement, repayment, and loan servicing happen on FlexFees and are
        subject to its terms. FlexSchools does not submit an application for
        you.
      </p>
      {error ? (
        <p className={styles.error} role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
