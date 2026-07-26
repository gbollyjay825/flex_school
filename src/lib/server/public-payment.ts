import "server-only";

import { z } from "zod";

import { isExactFlexFeesHandoffUrl } from "@/lib/flexfees";
import {
  PUBLIC_CHECKOUT_REFERENCE_PATTERN,
  PUBLIC_PAYMENT_TOKEN_PATTERN,
  type PublicCheckout,
  type PublicInvoice,
} from "@/lib/public-payment";

import { djangoPublicApiRequest } from "./django-api";

const publicInvoiceSchema = z.object({
  invoice: z.object({
    id: z.uuid(),
    invoice_number: z.string().min(1),
    currency: z.literal("NGN"),
    amount_due_kobo: z.number().int().nonnegative(),
    due_date: z.iso.date(),
    state: z.string().min(1),
  }),
  school: z.object({
    name: z.string().min(1),
  }),
});

const paystackAuthorizationUrl = z.union([
  z.literal(""),
  z.url().refine((value) => {
    const url = new URL(value);
    return (
      url.protocol === "https:" &&
      url.username === "" &&
      url.password === "" &&
      url.hostname === "checkout.paystack.com"
    );
  }, "Paystack authorization URL is invalid"),
]);

const checkoutSchema = z
  .object({
    reference: z.string().regex(PUBLIC_CHECKOUT_REFERENCE_PATTERN),
    amount_kobo: z.number().int().positive(),
    currency: z.literal("NGN"),
    status: z.enum([
      "pending",
      "initialized",
      "succeeded",
      "failed",
      "expired",
    ]),
    authorization_url: paystackAuthorizationUrl,
    access_code: z.string(),
    initialized_at: z.iso.datetime().nullable(),
    succeeded_at: z.iso.datetime().nullable(),
  })
  .superRefine((checkout, context) => {
    if (
      ["initialized", "succeeded"].includes(checkout.status) &&
      (!checkout.authorization_url ||
        !checkout.access_code ||
        checkout.initialized_at === null)
    ) {
      context.addIssue({
        code: "custom",
        message: "Initialized Paystack checkout data is incomplete.",
      });
    }
    if (
      checkout.status === "succeeded" &&
      checkout.succeeded_at === null
    ) {
      context.addIssue({
        code: "custom",
        message: "Confirmed Paystack checkout data is incomplete.",
      });
    }
  });

const handoffSchema = z.object({
  url: z
    .url()
    .refine(isExactFlexFeesHandoffUrl, "FlexFees handoff URL is invalid"),
});

function safeToken(token: string): string {
  if (!PUBLIC_PAYMENT_TOKEN_PATTERN.test(token)) {
    throw new Error("Public payment token is invalid.");
  }
  return encodeURIComponent(token);
}

function safeReference(reference: string): string {
  if (!PUBLIC_CHECKOUT_REFERENCE_PATTERN.test(reference)) {
    throw new Error("Payment reference is invalid.");
  }
  return encodeURIComponent(reference);
}

export async function getPublicInvoice(token: string): Promise<PublicInvoice> {
  const payload = await djangoPublicApiRequest<unknown>(
    `/public/payment-links/${safeToken(token)}`,
    { method: "GET" },
  );
  return publicInvoiceSchema.parse(payload) satisfies PublicInvoice;
}

export async function initializePublicCheckout(
  token: string,
  idempotencyKey: string,
): Promise<PublicCheckout> {
  const payload = await djangoPublicApiRequest<unknown>(
    `/public/payment-links/${safeToken(token)}/paystack-checkouts`,
    {
      method: "POST",
      body: JSON.stringify({}),
      idempotencyKey,
    },
  );
  return checkoutSchema.parse(payload) satisfies PublicCheckout;
}

export async function getPublicCheckout(
  token: string,
  reference: string,
): Promise<PublicCheckout> {
  const payload = await djangoPublicApiRequest<unknown>(
    `/public/payment-links/${safeToken(token)}/paystack-checkouts/${safeReference(reference)}`,
    { method: "GET" },
  );
  return checkoutSchema.parse(payload) satisfies PublicCheckout;
}

export async function createFlexFeesHandoff(
  token: string,
  idempotencyKey: string,
): Promise<{ url: "https://flexfees.lsq.app/" }> {
  const payload = await djangoPublicApiRequest<unknown>(
    `/public/payment-links/${safeToken(token)}/flexfees-handoffs`,
    {
      method: "POST",
      body: JSON.stringify({}),
      idempotencyKey,
    },
  );
  return handoffSchema.parse(payload) as {
    url: "https://flexfees.lsq.app/";
  };
}
