export const PUBLIC_PAYMENT_TOKEN_PATTERN = /^[A-Za-z0-9_-]{32,512}$/;
export const PUBLIC_CHECKOUT_REFERENCE_PATTERN = /^FS-[A-F0-9]{32}$/;

export function publicCheckoutReturnCookieName(reference: string): string {
  if (!PUBLIC_CHECKOUT_REFERENCE_PATTERN.test(reference)) {
    throw new Error("Payment reference is invalid.");
  }
  return `flexschools_checkout_${reference}`;
}

export function publicCheckoutReturnPath(
  reference: string,
  token: string,
): string | null {
  if (
    !PUBLIC_CHECKOUT_REFERENCE_PATTERN.test(reference) ||
    !PUBLIC_PAYMENT_TOKEN_PATTERN.test(token)
  ) {
    return null;
  }
  return `/pay/${encodeURIComponent(token)}?reference=${encodeURIComponent(reference)}`;
}

export interface PublicCheckout {
  access_code: string;
  amount_kobo: number;
  authorization_url: string;
  currency: "NGN";
  initialized_at: string | null;
  reference: string;
  status: "pending" | "initialized" | "succeeded" | "failed" | "expired";
  succeeded_at: string | null;
}

export interface PublicInvoice {
  invoice: {
    amount_due_kobo: number;
    currency: "NGN";
    due_date: string;
    id: string;
    invoice_number: string;
    state: string;
  };
  school: {
    name: string;
  };
}
