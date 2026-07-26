"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { safePortalReturnPath } from "@/lib/navigation";
import { DjangoApiError } from "@/lib/server/django-api";
import {
  communicationChannelSchema,
  messageAudienceKindSchema,
  messageTemplatePurposeSchema,
  type MessageJob,
} from "@/lib/server/communications-domain";
import { portalApiRequest } from "@/lib/server/portal-api";
import { requirePortalContext } from "@/lib/server/portal-context";

const COMMUNICATIONS_PATH = "/portal/actions";
const mutationIdPattern = /^[A-Za-z0-9_-]{8,120}$/;
const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const scheduledAtPattern =
  /^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d$/;
const targetedAudiences = new Set([
  "class_guardians",
  "student_guardians",
  "invoice_guardian",
]);

function field(formData: FormData, name: string, maxLength = 500): string {
  const value = formData.get(name);
  if (typeof value !== "string") return "";
  return value.trim().slice(0, maxLength);
}

function requiredField(
  formData: FormData,
  name: string,
  maxLength = 500,
): string {
  const value = field(formData, name, maxLength);
  if (!value) {
    throw new Error(`${name.replaceAll("_", " ")} is required.`);
  }
  return value;
}

function uuidField(formData: FormData, name: string): string {
  const value = requiredField(formData, name, 36);
  if (!uuidPattern.test(value)) {
    throw new Error(`${name.replaceAll("_", " ")} must be a valid ID.`);
  }
  return value;
}

function reasonField(formData: FormData): string {
  const reason = requiredField(formData, "reason", 500);
  if (reason.length < 5) {
    throw new Error("reason must contain at least five characters.");
  }
  return reason;
}

function mutationKey(formData: FormData, suffix: string): string {
  const mutationId = requiredField(formData, "mutation_id", 120);
  if (!mutationIdPattern.test(mutationId)) {
    throw new Error("A valid mutation ID is required.");
  }
  return `${mutationId}-${suffix}`.slice(0, 200);
}

function returnPath(formData: FormData): string {
  const candidate = field(formData, "return_to", 1_500) || COMMUNICATIONS_PATH;
  const safe = safePortalReturnPath(candidate);
  const parsed = new URL(safe, "https://portal.flexschools.invalid");

  if (
    parsed.pathname !== COMMUNICATIONS_PATH &&
    parsed.pathname !== `${COMMUNICATIONS_PATH}/`
  ) {
    return COMMUNICATIONS_PATH;
  }

  parsed.searchParams.delete("notice");
  parsed.searchParams.delete("error");
  parsed.searchParams.delete("request_id");
  return `${COMMUNICATIONS_PATH}${parsed.search}`;
}

function resultLocation(
  returnTo: string,
  result: { error?: string; notice?: string; requestId?: string },
  extras: Record<string, string> = {},
): string {
  const parsed = new URL(returnTo, "https://portal.flexschools.invalid");
  if (result.error) parsed.searchParams.set("error", result.error.slice(0, 500));
  if (result.notice) parsed.searchParams.set("notice", result.notice);
  if (result.requestId) parsed.searchParams.set("request_id", result.requestId);
  for (const [key, value] of Object.entries(extras)) {
    parsed.searchParams.set(key, value);
  }
  return `${parsed.pathname}${parsed.search}`;
}

async function schoolMutation<T>(
  suffix: `/${string}`,
  options: {
    body?: BodyInit;
    idempotencyKey: string;
    method?: "PATCH" | "POST";
  },
): Promise<T> {
  const context = await requirePortalContext();
  return portalApiRequest<T>(
    `/schools/${context.activeMembership.school.id}${suffix}`,
    {
      body: options.body,
      idempotencyKey: options.idempotencyKey,
      method: options.method ?? "POST",
      requiredPermission: "school.messaging.manage",
    },
  );
}

async function completeMutation<T>(
  formData: FormData,
  options: {
    extras?: (result: T) => Record<string, string>;
    notice: string;
    task: () => Promise<T>;
  },
): Promise<never> {
  const returnTo = returnPath(formData);
  let extras: Record<string, string> = {};
  let result: { error?: string; notice?: string; requestId?: string };

  try {
    const value = await options.task();
    extras = options.extras?.(value) ?? {};
    result = { notice: options.notice };
  } catch (error) {
    result = {
      error:
        error instanceof Error
          ? error.message
          : "The requested communication action could not be completed.",
      requestId:
        error instanceof DjangoApiError ? error.requestId : undefined,
    };
  }

  revalidatePath(COMMUNICATIONS_PATH);
  redirect(resultLocation(returnTo, result, extras));
}

function supportedChannel(formData: FormData): "email" | "whatsapp" {
  const parsed = communicationChannelSchema.safeParse(
    requiredField(formData, "channel", 32).toLowerCase(),
  );
  if (!parsed.success) {
    throw new Error("Only email and WhatsApp channels are supported.");
  }
  return parsed.data;
}

function targetForAudience(
  formData: FormData,
  audienceKind: string,
): string | null {
  const supplied = field(formData, "target_id", 36);
  if (targetedAudiences.has(audienceKind)) {
    if (!uuidPattern.test(supplied)) {
      throw new Error(
        "A valid class, student, or invoice target ID is required for this audience.",
      );
    }
    return supplied;
  }
  if (supplied) {
    throw new Error("This audience does not accept a target ID.");
  }
  return null;
}

function scheduledFor(formData: FormData): string | null {
  const value = field(formData, "scheduled_for", 16);
  if (!value) return null;
  if (!scheduledAtPattern.test(value)) {
    throw new Error("scheduled for must be a valid UTC date and time.");
  }

  const parsed = new Date(`${value}:00Z`);
  if (Number.isNaN(parsed.getTime()) || parsed.getTime() <= Date.now()) {
    throw new Error("Scheduled delivery must be in the future.");
  }
  return parsed.toISOString();
}

export async function createMessageTemplateAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Message template draft created.",
    task: () => {
      const channel = supportedChannel(formData);
      const purpose = messageTemplatePurposeSchema.safeParse(
        requiredField(formData, "purpose", 32),
      );
      if (!purpose.success) {
        throw new Error("Template purpose is invalid.");
      }
      return schoolMutation("/message-templates", {
        idempotencyKey: mutationKey(formData, "template-create"),
        body: JSON.stringify({
          code: requiredField(formData, "code", 80),
          name: requiredField(formData, "name", 200),
          channel,
          purpose: purpose.data,
          subject: field(formData, "subject", 300),
          body_text: requiredField(formData, "body_text", 100_000),
          body_html: field(formData, "body_html", 250_000),
          provider_template_name: field(
            formData,
            "provider_template_name",
            512,
          ),
          provider_language_code:
            field(formData, "provider_language_code", 20) || "en",
        }),
      });
    },
  });
}

export async function updateMessageTemplateAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Message template draft updated.",
    task: () => {
      const templateId = uuidField(formData, "template_id");
      return schoolMutation(
        `/message-templates/${encodeURIComponent(templateId)}`,
        {
          method: "PATCH",
          idempotencyKey: mutationKey(
            formData,
            `template-update-${templateId}`,
          ),
          body: JSON.stringify({
            name: requiredField(formData, "name", 200),
            subject: field(formData, "subject", 300),
            body_text: requiredField(formData, "body_text", 100_000),
            body_html: field(formData, "body_html", 250_000),
            provider_template_name: field(
              formData,
              "provider_template_name",
              512,
            ),
            provider_language_code:
              field(formData, "provider_language_code", 20) || "en",
          }),
        },
      );
    },
  });
}

export async function createMessageTemplateVersionAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "A new editable template version was created.",
    task: () => {
      const templateId = uuidField(formData, "template_id");
      return schoolMutation(
        `/message-templates/${encodeURIComponent(templateId)}/versions`,
        {
          idempotencyKey: mutationKey(
            formData,
            `template-version-${templateId}`,
          ),
        },
      );
    },
  });
}

export async function approveMessageTemplateAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Message template approved and locked.",
    task: () => {
      const templateId = uuidField(formData, "template_id");
      return schoolMutation(
        `/message-templates/${encodeURIComponent(templateId)}/approve`,
        {
          idempotencyKey: mutationKey(
            formData,
            `template-approve-${templateId}`,
          ),
        },
      );
    },
  });
}

export async function retireMessageTemplateAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Message template retired.",
    task: () => {
      const templateId = uuidField(formData, "template_id");
      return schoolMutation(
        `/message-templates/${encodeURIComponent(templateId)}/retire`,
        {
          idempotencyKey: mutationKey(
            formData,
            `template-retire-${templateId}`,
          ),
          body: JSON.stringify({ reason: reasonField(formData) }),
        },
      );
    },
  });
}

export async function createMessageJobAction(formData: FormData) {
  return completeMutation<MessageJob>(formData, {
    notice: "Recipient snapshot created. Review the preview before dispatch.",
    extras: (job) => ({ selected_job: job.id }),
    task: () => {
      const audience = messageAudienceKindSchema.safeParse(
        requiredField(formData, "audience_kind", 48),
      );
      if (!audience.success) {
        throw new Error("The requested audience is not supported.");
      }
      return schoolMutation<MessageJob>("/message-jobs", {
        idempotencyKey: mutationKey(formData, "message-job-create"),
        body: JSON.stringify({
          template_id: uuidField(formData, "template_id"),
          name: requiredField(formData, "name", 200),
          audience_kind: audience.data,
          target_id: targetForAudience(formData, audience.data),
        }),
      });
    },
  });
}

export async function dispatchMessageJobAction(formData: FormData) {
  return completeMutation(formData, {
    notice: field(formData, "scheduled_for", 16)
      ? "Message job scheduled."
      : "Message job queued for delivery.",
    task: () => {
      const jobId = uuidField(formData, "job_id");
      return schoolMutation(
        `/message-jobs/${encodeURIComponent(jobId)}/dispatch`,
        {
          idempotencyKey: mutationKey(formData, `message-dispatch-${jobId}`),
          body: JSON.stringify({ scheduled_for: scheduledFor(formData) }),
        },
      );
    },
  });
}

export async function cancelMessageJobAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Message job cancelled.",
    task: () => {
      const jobId = uuidField(formData, "job_id");
      return schoolMutation(
        `/message-jobs/${encodeURIComponent(jobId)}/cancel`,
        {
          idempotencyKey: mutationKey(formData, `message-cancel-${jobId}`),
          body: JSON.stringify({ reason: reasonField(formData) }),
        },
      );
    },
  });
}

export async function retryMessageDeliveryAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Delivery retry queued.",
    task: () => {
      const attemptId = uuidField(formData, "attempt_id");
      return schoolMutation(
        `/delivery-attempts/${encodeURIComponent(attemptId)}/retry`,
        {
          idempotencyKey: mutationKey(formData, `delivery-retry-${attemptId}`),
          body: JSON.stringify({ reason: reasonField(formData) }),
        },
      );
    },
  });
}

export async function changeMessageSuppressionAction(formData: FormData) {
  return completeMutation(formData, {
    notice: "Suppression registry event recorded.",
    task: () => {
      const action = field(formData, "action", 16);
      if (action !== "suppress" && action !== "release") {
        throw new Error("Suppression action is invalid.");
      }
      return schoolMutation("/message-suppressions", {
        idempotencyKey: mutationKey(
          formData,
          `suppression-${action}-${supportedChannel(formData)}`,
        ),
        body: JSON.stringify({
          channel: supportedChannel(formData),
          destination: requiredField(formData, "destination", 320),
          action,
          reason: reasonField(formData),
        }),
      });
    },
  });
}
