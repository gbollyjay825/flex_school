import "server-only";

import { z } from "zod";

import { DjangoApiError } from "./django-api";
import {
  portalApiRequest,
  type CursorCollection,
} from "./portal-api";
import { requirePortalContext } from "./portal-context";

const uuid = z.uuid();
const timestamp = z.string().min(1);
const nullableTimestamp = timestamp.nullable();
const kobo = z.number().int().nonnegative();

const allocationSchema = z.object({
  id: uuid,
  payment_id: uuid,
  invoice_id: uuid,
  reconciliation_case_id: uuid.nullable(),
  amount_kobo: kobo,
  active_amount_kobo: kobo,
  source: z.string(),
  created_by_id: uuid.nullable(),
  created_at: timestamp,
});

const paymentSchema = z.object({
  id: uuid,
  provider: z.string(),
  provider_transaction_id: z.number().int(),
  reference: z.string(),
  amount_kobo: kobo,
  currency: z.literal("NGN"),
  paid_at: timestamp,
  channel: z.string(),
  source: z.string(),
  allocated_amount_kobo: kobo,
  reversed_amount_kobo: kobo,
  available_amount_kobo: kobo,
  created_at: timestamp,
});

const paymentDetailSchema = paymentSchema.extend({
  allocations: z.array(allocationSchema),
});

const scanEventSchema = z.object({
  id: uuid,
  outcome: z.enum(["clean", "infected", "error"]),
  scanner: z.string(),
  signature_version: z.string(),
  detail_code: z.string(),
  created_at: timestamp,
});

const ocrSuggestionSchema = z.object({
  id: uuid,
  provider: z.string(),
  amount_kobo: kobo.nullable(),
  transaction_reference: z.string(),
  transaction_date: z.string().nullable(),
  confidence: z.number().min(0).max(1).nullable(),
  extracted_fields: z.unknown(),
  created_at: timestamp,
});

const receiptReviewSchema = z.object({
  id: uuid,
  suggestion_id: uuid.nullable(),
  decision: z.enum(["accept", "reject"]),
  confirmed_amount_kobo: kobo.nullable(),
  confirmed_reference: z.string(),
  confirmed_date: z.string().nullable(),
  notes: z.string(),
  reviewed_by_id: uuid,
  created_at: timestamp,
});

const receiptSchema = z.object({
  id: uuid,
  checksum_sha256: z.string(),
  byte_size: z.number().int().positive(),
  content_type: z.string(),
  status: z.enum([
    "uploaded",
    "scanning",
    "infected",
    "scan_failed",
    "ocr_pending",
    "ocr_ready",
    "ocr_failed",
    "reviewed",
    "rejected",
  ]),
  last_error_code: z.string(),
  scan_history: z.array(scanEventSchema),
  ocr_suggestions: z.array(ocrSuggestionSchema),
  reviews: z.array(receiptReviewSchema),
  created_at: timestamp,
  updated_at: timestamp,
});

const reconciliationDecisionSchema = z.object({
  id: uuid,
  kind: z.enum(["match", "escalate", "close"]),
  invoice_id: uuid.nullable(),
  allocation_id: uuid.nullable(),
  amount_kobo: kobo.nullable(),
  reason: z.string(),
  decided_by_id: uuid,
  created_at: timestamp,
});

const reconciliationCaseSchema = z.object({
  id: uuid,
  payment_id: uuid,
  payment: paymentSchema,
  reason_code: z.string(),
  amount_kobo: kobo,
  detail: z.string(),
  status: z.enum(["open", "partially_resolved", "resolved", "escalated"]),
  resolved_at: nullableTimestamp,
  decisions: z.array(reconciliationDecisionSchema),
  created_at: timestamp,
  updated_at: timestamp,
});

const settlementTransactionSchema = z.object({
  id: uuid,
  provider_transaction_id: z.number().int(),
  reference: z.string(),
  gross_amount_kobo: kobo,
  fees_kobo: kobo,
  net_amount_kobo: kobo,
  paid_at: nullableTimestamp,
  created_at: timestamp,
});

const settlementSchema = z.object({
  id: uuid,
  provider: z.string(),
  provider_settlement_id: z.number().int(),
  status: z.string(),
  currency: z.literal("NGN"),
  amount_kobo: kobo,
  fees_kobo: kobo,
  transaction_count: z.number().int().nonnegative(),
  settlement_date: nullableTimestamp,
  captured_at: timestamp,
  transactions: z.array(settlementTransactionSchema),
  created_at: timestamp,
});

const readinessSchema = z
  .object({
    id: uuid,
    active: z.boolean(),
    is_verified: z.boolean(),
    currency: z.string(),
    settlement_schedule: z.string(),
    settlement_ready: z.boolean(),
    checked_at: timestamp,
  })
  .passthrough()
  .transform((value) => ({
    id: value.id,
    active: value.active,
    is_verified: value.is_verified,
    currency: value.currency,
    settlement_schedule: value.settlement_schedule,
    settlement_ready: value.settlement_ready,
    checked_at: value.checked_at,
  }));

function collectionSchema<T>(item: z.ZodType<T>) {
  return z.object({
    items: z.array(item),
    next_cursor: z.string().nullable(),
    has_more: z.boolean(),
  });
}

export type Payment = z.infer<typeof paymentSchema>;
export type PaymentDetail = z.infer<typeof paymentDetailSchema>;
export type ReceiptUpload = z.infer<typeof receiptSchema>;
export type ReconciliationCase = z.infer<typeof reconciliationCaseSchema>;
export type Settlement = z.infer<typeof settlementSchema>;
export type PaymentAccountReadiness = z.infer<typeof readinessSchema>;

type QueryValue = string | number | boolean | null | undefined;

function queryString(values: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

function parse<T>(schema: z.ZodType<T>, payload: unknown, resource: string): T {
  const result = schema.safeParse(payload);
  if (result.success) return result.data;
  throw new DjangoApiError({
    code: "incompatible_api_response",
    details: { resource, issue_count: result.error.issues.length },
    message: `The school service returned incompatible ${resource} data.`,
    requestId: crypto.randomUUID(),
    status: 503,
  });
}

async function schoolGet<T>(
  suffix: `/${string}`,
  options: {
    permission: string;
    query?: Record<string, QueryValue>;
    resource: string;
    schema: z.ZodType<T>;
  },
): Promise<T> {
  const context = await requirePortalContext();
  const payload = await portalApiRequest<unknown>(
    `/schools/${context.activeMembership.school.id}${suffix}${queryString(options.query ?? {})}`,
    {
      method: "GET",
      requiredPermission: options.permission,
    },
  );
  return parse(options.schema, payload, options.resource);
}

export function getPayments(options: {
  channel?: string;
  cursor?: string;
  query?: string;
}): Promise<CursorCollection<Payment>> {
  return schoolGet("/payments", {
    permission: "school.payments.read",
    query: { channel: options.channel, cursor: options.cursor, q: options.query },
    resource: "payment",
    schema: collectionSchema(paymentSchema),
  });
}

export function getPayment(paymentId: string): Promise<PaymentDetail> {
  return schoolGet(`/payments/${encodeURIComponent(paymentId)}`, {
    permission: "school.payments.read",
    resource: "payment detail",
    schema: paymentDetailSchema,
  });
}

export function getReceipts(options: {
  cursor?: string;
  status?: string;
}): Promise<CursorCollection<ReceiptUpload>> {
  return schoolGet("/receipts", {
    permission: "school.payments.read",
    query: options,
    resource: "receipt",
    schema: collectionSchema(receiptSchema),
  });
}

export function getReceipt(receiptId: string): Promise<ReceiptUpload> {
  return schoolGet(`/receipts/${encodeURIComponent(receiptId)}`, {
    permission: "school.payments.read",
    resource: "receipt detail",
    schema: receiptSchema,
  });
}

export function getReconciliationCases(options: {
  cursor?: string;
  reasonCode?: string;
  status?: string;
}): Promise<CursorCollection<ReconciliationCase>> {
  return schoolGet("/reconciliation-cases", {
    permission: "school.payments.read",
    query: {
      cursor: options.cursor,
      reason_code: options.reasonCode,
      status: options.status,
    },
    resource: "reconciliation case",
    schema: collectionSchema(reconciliationCaseSchema),
  });
}

export function getSettlements(options: {
  cursor?: string;
  status?: string;
}): Promise<CursorCollection<Settlement>> {
  return schoolGet("/settlements", {
    permission: "school.settlements.read",
    query: options,
    resource: "settlement",
    schema: collectionSchema(settlementSchema),
  });
}

export function getSettlement(settlementId: string): Promise<Settlement> {
  return schoolGet(`/settlements/${encodeURIComponent(settlementId)}`, {
    permission: "school.settlements.read",
    resource: "settlement detail",
    schema: settlementSchema,
  });
}

export async function getPaymentAccountReadiness(): Promise<PaymentAccountReadiness | null> {
  try {
    return await schoolGet("/payment-account/readiness", {
      permission: "school.settlements.read",
      resource: "payment account readiness",
      schema: readinessSchema,
    });
  } catch (error) {
    if (error instanceof DjangoApiError && error.status === 404) return null;
    throw error;
  }
}
