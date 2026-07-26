import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SchoolMark } from "@/components/brand";
import { formatKobo } from "@/lib/format";
import {
  PUBLIC_CHECKOUT_REFERENCE_PATTERN,
  type PublicCheckout,
} from "@/lib/public-payment";
import { DjangoApiError } from "@/lib/server/django-api";
import {
  getPublicCheckout,
  getPublicInvoice,
} from "@/lib/server/public-payment";

import { CheckoutActions } from "./CheckoutActions";
import styles from "./payment.module.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Pay school invoice | FlexSchools",
  robots: { index: false, follow: false },
};

interface PaymentPageProps {
  params: Promise<{ token: string }>;
  searchParams: Promise<{ reference?: string | string[] }>;
}

export default async function PaymentPage({
  params,
  searchParams,
}: PaymentPageProps) {
  const { token } = await params;
  let payment;
  try {
    payment = await getPublicInvoice(token);
  } catch (error) {
    if (
      (error instanceof DjangoApiError && error.status === 404) ||
      (error instanceof Error && error.message.includes("token"))
    ) {
      notFound();
    }
    throw error;
  }

  const rawReference = (await searchParams).reference;
  const reference =
    typeof rawReference === "string" ? rawReference : rawReference?.[0];
  let checkout: PublicCheckout | null = null;
  if (reference && PUBLIC_CHECKOUT_REFERENCE_PATTERN.test(reference)) {
    try {
      checkout = await getPublicCheckout(token, reference);
    } catch (error) {
      if (!(error instanceof DjangoApiError && error.status === 404)) {
        throw error;
      }
    }
  }

  return (
    <main className={styles.page}>
      <section className={styles.card}>
        <header className={styles.header}>
          <SchoolMark size={38} />
          <div>
            <span>FlexSchools secure payment</span>
            <strong>{payment.school.name}</strong>
          </div>
        </header>
        <div className={styles.invoice}>
          <p>Invoice</p>
          <h1>{payment.invoice.invoice_number}</h1>
          <dl>
            <div>
              <dt>Amount due</dt>
              <dd>{formatKobo(payment.invoice.amount_due_kobo)}</dd>
            </div>
            <div>
              <dt>Due date</dt>
              <dd>
                {new Intl.DateTimeFormat("en-NG", {
                  dateStyle: "long",
                }).format(new Date(`${payment.invoice.due_date}T00:00:00Z`))}
              </dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>{payment.invoice.state.replace("_", " ")}</dd>
            </div>
          </dl>
        </div>
        <CheckoutActions
          token={token}
          initialCheckout={checkout}
        />
        <footer>
          Amount and invoice identity are loaded directly from FlexSchools.
          Browser-entered amounts are never accepted.
        </footer>
      </section>
    </main>
  );
}
