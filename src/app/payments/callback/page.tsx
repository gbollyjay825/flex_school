import type { Metadata } from "next";
import { cookies } from "next/headers";
import Link from "next/link";
import { redirect } from "next/navigation";

import { SchoolMark } from "@/components/brand";
import {
  publicCheckoutReturnCookieName,
  publicCheckoutReturnPath,
} from "@/lib/public-payment";

import styles from "../../pay/[token]/payment.module.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Return from Paystack | FlexSchools",
  robots: { index: false, follow: false },
};

export default async function PaymentCallbackPage({
  searchParams,
}: {
  searchParams: Promise<{
    reference?: string | string[];
    trxref?: string | string[];
  }>;
}) {
  const query = await searchParams;
  const rawReference = query.reference ?? query.trxref;
  const reference =
    typeof rawReference === "string" ? rawReference : rawReference?.[0] ?? "";

  let returnPath: string | null = null;
  try {
    const token = (await cookies()).get(
      publicCheckoutReturnCookieName(reference),
    )?.value;
    returnPath = token ? publicCheckoutReturnPath(reference, token) : null;
  } catch {
    returnPath = null;
  }

  if (returnPath) {
    redirect(returnPath);
  }

  return (
    <main className={styles.page}>
      <section className={styles.card}>
        <header className={styles.header}>
          <SchoolMark size={38} />
          <div>
            <span>FlexSchools secure payment</span>
            <strong>Payment return</strong>
          </div>
        </header>
        <div className={styles.invoice}>
          <p>Return link unavailable</p>
          <h1>Open your original invoice link</h1>
          <p>
            This callback does not prove that a payment succeeded. Reopen the
            secure invoice link you used before Paystack so FlexSchools can
            display the provider-confirmed status.
          </p>
        </div>
        <Link className={styles.payButton} href="/">
          Return to FlexSchools
        </Link>
        <footer>
          FlexSchools never changes an invoice balance from browser callback
          parameters.
        </footer>
      </section>
    </main>
  );
}
