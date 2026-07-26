"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { DjangoApiError } from "@/lib/server/django-api";
import { portalApiRequest } from "@/lib/server/portal-api";
import { requirePortalContext } from "@/lib/server/portal-context";

const mutationPattern = /^[A-Za-z0-9_-]{8,160}$/;
const RECEIPT_IMAGE_TYPES = new Set(["image/jpeg", "image/png"]);

function value(formData: FormData, name: string, maximum = 1_000): string {
  const raw = formData.get(name);
  return typeof raw === "string" ? raw.trim().slice(0, maximum) : "";
}

function required(formData: FormData, name: string, maximum = 1_000): string {
  const result = value(formData, name, maximum);
  if (!result) throw new Error(`${name.replaceAll("_", " ")} is required.`);
  return result;
}

function amountKobo(formData: FormData, name: string): number {
  const raw = required(formData, name, 32);
  if (!/^\d{1,12}(?:\.\d{1,2})?$/.test(raw)) {
    throw new Error(`${name.replaceAll("_", " ")} must be a valid naira amount.`);
  }
  const [naira, fraction = ""] = raw.split(".");
  const amount = Number(naira) * 100 + Number(fraction.padEnd(2, "0"));
  if (!Number.isSafeInteger(amount) || amount <= 0) {
    throw new Error(`${name.replaceAll("_", " ")} must be greater than zero.`);
  }
  return amount;
}

function idempotencyKey(formData: FormData, action: string): string {
  const supplied = value(formData, "mutation_id", 160);
  const mutationId = mutationPattern.test(supplied)
    ? supplied
    : crypto.randomUUID();
  if (mutationId !== supplied) formData.set("mutation_id", mutationId);
  return `${mutationId}-${action}`.slice(0, 200);
}

function retryMutationId(
  formData: FormData,
  error: unknown,
): Record<string, string> | undefined {
  const supplied = value(formData, "mutation_id", 160);
  if (!mutationPattern.test(supplied) || !(error instanceof DjangoApiError)) {
    return undefined;
  }
  const outcomeIsUncertain =
    error.status >= 500 ||
    [
      "api_unavailable",
      "idempotency_request_in_progress",
      "invalid_api_response",
    ].includes(error.code);
  return outcomeIsUncertain ? { retry_mutation_id: supplied } : undefined;
}

function returnTo(formData: FormData, fallback: string): string {
  const candidate = value(formData, "return_to", 1_500) || fallback;
  try {
    const parsed = new URL(candidate, "https://portal.flexschools.invalid");
    if (
      parsed.origin !== "https://portal.flexschools.invalid" ||
      !parsed.pathname.startsWith("/portal")
    ) {
      return fallback;
    }
    for (const key of [
      "notice",
      "error",
      "request_id",
      "retry_mutation_id",
    ]) {
      parsed.searchParams.delete(key);
    }
    return `${parsed.pathname}${parsed.search}`;
  } catch {
    return fallback;
  }
}

function location(
  destination: string,
  result: { error?: string; notice?: string; requestId?: string },
  extras?: Record<string, string>,
): string {
  const parsed = new URL(destination, "https://portal.flexschools.invalid");
  if (result.error) parsed.searchParams.set("error", result.error);
  if (result.notice) parsed.searchParams.set("notice", result.notice);
  if (result.requestId) parsed.searchParams.set("request_id", result.requestId);
  for (const [key, item] of Object.entries(extras ?? {})) {
    parsed.searchParams.set(key, item);
  }
  return `${parsed.pathname}${parsed.search}`;
}

async function mutate<T>(
  suffix: `/${string}`,
  options: {
    body?: BodyInit;
    formData: FormData;
    key: string;
    permission: string;
  },
): Promise<T> {
  const context = await requirePortalContext();
  return portalApiRequest<T>(
    `/schools/${context.activeMembership.school.id}${suffix}`,
    {
      method: "POST",
      body: options.body,
      idempotencyKey: idempotencyKey(options.formData, options.key),
      requiredPermission: options.permission,
    },
  );
}

async function complete(
  formData: FormData,
  options: {
    fallback: string;
    notice: string;
    paths: string[];
    task: () => Promise<unknown>;
  },
): Promise<never> {
  const destination = returnTo(formData, options.fallback);
  let result: { error?: string; notice?: string; requestId?: string };
  let extras: Record<string, string> | undefined;
  try {
    await options.task();
    result = { notice: options.notice };
  } catch (error) {
    result = {
      error:
        error instanceof Error
          ? error.message
          : "The payment action could not be completed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
    extras = retryMutationId(formData, error);
  }
  for (const path of options.paths) revalidatePath(path);
  redirect(location(destination, result, extras));
}

export async function uploadReceiptAction(formData: FormData) {
  const destination = returnTo(formData, "/portal/reconciliation");
  let result: { error?: string; notice?: string; requestId?: string };
  let receiptId = "";
  try {
    const upload = formData.get("file");
    if (!(upload instanceof File) || upload.size === 0) {
      throw new Error("Choose a PNG or JPEG receipt image.");
    }
    if (!RECEIPT_IMAGE_TYPES.has(upload.type.toLowerCase())) {
      throw new Error("Receipt images must be genuine PNG or JPEG files.");
    }
    const body = new FormData();
    body.set("file", upload);
    const receipt = await mutate<{ id: string }>("/receipts", {
      body,
      formData,
      key: "receipt-upload",
      permission: "school.payments.manage",
    });
    receiptId = receipt.id;
    result = {
      notice:
        "Receipt uploaded. Malware scanning and OCR are running before review.",
    };
  } catch (error) {
    result = {
      error:
        error instanceof Error ? error.message : "Receipt upload failed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
  }
  revalidatePath("/portal/reconciliation");
  redirect(
    location(
      destination,
      result,
      receiptId ? { receipt_id: receiptId } : undefined,
    ),
  );
}

export async function reviewReceiptAction(formData: FormData) {
  return complete(formData, {
    fallback: "/portal/reconciliation",
    notice:
      "Receipt review recorded. Invoice balances remain unchanged until a payment is confirmed.",
    paths: ["/portal/reconciliation"],
    task: () => {
      const receiptId = required(formData, "receipt_id", 36);
      const decision = required(formData, "decision", 12);
      const body: Record<string, unknown> = {
        decision,
        notes: value(formData, "notes", 2_000),
      };
      if (decision === "accept") {
        body.suggestion_id = required(formData, "suggestion_id", 36);
        body.confirmed_amount_kobo = amountKobo(formData, "confirmed_amount_naira");
        body.confirmed_reference = value(formData, "confirmed_reference", 160);
        body.confirmed_date = value(formData, "confirmed_date", 10) || null;
      }
      return mutate(`/receipts/${encodeURIComponent(receiptId)}/reviews`, {
        body: JSON.stringify(body),
        formData,
        key: "receipt-review",
        permission: "school.payments.manage",
      });
    },
  });
}

export async function decideReconciliationAction(formData: FormData) {
  return complete(formData, {
    fallback: "/portal/reconciliation",
    notice: "Reconciliation decision recorded.",
    paths: ["/portal/reconciliation", "/portal", "/portal/invoices"],
    task: () => {
      const caseId = required(formData, "case_id", 36);
      const kind = required(formData, "kind", 20);
      const body: Record<string, unknown> = {
        kind,
        reason: required(formData, "reason", 1_000),
      };
      if (kind === "match") {
        body.invoice_id = required(formData, "invoice_id", 36);
        body.amount_kobo = amountKobo(formData, "amount_naira");
      }
      return mutate(
        `/reconciliation-cases/${encodeURIComponent(caseId)}/decisions`,
        {
          body: JSON.stringify(body),
          formData,
          key: `reconciliation-${kind}`,
          permission: "school.payments.manage",
        },
      );
    },
  });
}

export async function requestRefundAction(formData: FormData) {
  return complete(formData, {
    fallback: "/portal/reconciliation",
    notice: "Refund request queued for provider processing.",
    paths: ["/portal/reconciliation", "/portal", "/portal/invoices"],
    task: () => {
      const paymentId = required(formData, "payment_id", 36);
      return mutate(`/payments/${encodeURIComponent(paymentId)}/refunds`, {
        body: JSON.stringify({
          amount_kobo: amountKobo(formData, "amount_naira"),
          reason: required(formData, "reason", 1_000),
        }),
        formData,
        key: "refund",
        permission: "school.payments.manage",
      });
    },
  });
}

export async function reverseAllocationAction(formData: FormData) {
  return complete(formData, {
    fallback: "/portal/reconciliation",
    notice: "Allocation reversal recorded.",
    paths: ["/portal/reconciliation", "/portal", "/portal/invoices"],
    task: () => {
      const allocationId = required(formData, "allocation_id", 36);
      return mutate(
        `/payment-allocations/${encodeURIComponent(allocationId)}/reversals`,
        {
          body: JSON.stringify({
            amount_kobo: amountKobo(formData, "amount_naira"),
            reason: required(formData, "reason", 1_000),
          }),
          formData,
          key: "allocation-reversal",
          permission: "school.payments.manage",
        },
      );
    },
  });
}

export async function refreshPaymentReadinessAction(formData: FormData) {
  return complete(formData, {
    fallback: "/portal/settlements",
    notice: "Paystack payment-account readiness refreshed.",
    paths: ["/portal/settlements"],
    task: () =>
      mutate("/payment-account/readiness", {
        body: JSON.stringify({}),
        formData,
        key: "readiness",
        permission: "school.payments.manage",
      }),
  });
}
