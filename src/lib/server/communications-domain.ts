import "server-only";

import { z } from "zod";

import { DjangoApiError } from "./django-api";
import {
  portalApiRequest,
  type CursorCollection,
} from "./portal-api";
import { requirePortalContext } from "./portal-context";

const uuidSchema = z.uuid();
const timestampSchema = z.string().min(1);
const nullableTimestampSchema = timestampSchema.nullable();

export const communicationChannelSchema = z.enum(["email", "whatsapp"]);
export const messageTemplateStatusSchema = z.enum([
  "draft",
  "approved",
  "retired",
]);
export const messageTemplatePurposeSchema = z.enum([
  "general",
  "invoice_issued",
]);
export const messageAudienceKindSchema = z.enum([
  "all_guardians",
  "class_guardians",
  "student_guardians",
  "outstanding_invoice_guardians",
  "invoice_guardian",
]);
export const messageJobStatusSchema = z.enum([
  "draft",
  "scheduled",
  "queued",
  "processing",
  "completed",
  "partial_failure",
  "failed",
  "cancelled",
]);
export const deliveryStatusSchema = z.enum([
  "queued",
  "processing",
  "submitted",
  "delivered",
  "read",
  "failed",
  "suppressed",
  "cancelled",
]);
export const suppressionActionSchema = z.enum(["suppress", "release"]);

const messageTemplateSchema = z
  .object({
    id: uuidSchema,
    family_id: uuidSchema,
    version: z.number().int().positive(),
    previous_version_id: uuidSchema.nullable(),
    code: z.string(),
    name: z.string(),
    channel: communicationChannelSchema,
    purpose: messageTemplatePurposeSchema,
    subject: z.string(),
    body_text: z.string(),
    body_html: z.string(),
    provider_template_name: z.string(),
    provider_language_code: z.string(),
    variable_names: z.array(z.string()),
    status: messageTemplateStatusSchema,
    created_by_id: uuidSchema,
    approved_by_id: uuidSchema.nullable(),
    approved_at: nullableTimestampSchema,
    retired_by_id: uuidSchema.nullable(),
    retired_at: nullableTimestampSchema,
    created_at: timestampSchema,
    updated_at: timestampSchema,
  })
  .strict();

const messageJobSchema = z
  .object({
    id: uuidSchema,
    template_id: uuidSchema,
    template_version: z.number().int().positive(),
    channel: communicationChannelSchema,
    name: z.string(),
    audience_kind: messageAudienceKindSchema,
    target_id: uuidSchema.nullable(),
    source: z.enum(["portal", "invoice_delivery"]),
    status: messageJobStatusSchema,
    snapshot_at: timestampSchema,
    snapshot_checksum: z.string(),
    total_recipients: z.number().int().nonnegative(),
    queued_recipients: z.number().int().nonnegative(),
    submitted_recipients: z.number().int().nonnegative(),
    delivered_recipients: z.number().int().nonnegative(),
    failed_recipients: z.number().int().nonnegative(),
    suppressed_recipients: z.number().int().nonnegative(),
    scheduled_for: nullableTimestampSchema,
    started_at: nullableTimestampSchema,
    completed_at: nullableTimestampSchema,
    cancelled_at: nullableTimestampSchema,
    cancellation_reason: z.string(),
    created_by_id: uuidSchema,
    created_at: timestampSchema,
    updated_at: timestampSchema,
  })
  .strict();

const messageJobPreviewSchema = z
  .object({
    message_job_id: uuidSchema,
    channel: communicationChannelSchema,
    sample_recipient_name: z.string(),
    total_recipients: z.number().int().positive(),
    subject: z.string(),
    body_text: z.string(),
    body_html: z.string(),
    provider_template_name: z.string(),
    provider_language_code: z.string(),
  })
  .strict();

const messageRecipientSchema = z
  .object({
    id: uuidSchema,
    guardian_id: uuidSchema.nullable(),
    student_id: uuidSchema.nullable(),
    invoice_id: uuidSchema.nullable(),
    channel: communicationChannelSchema,
    destination_hint: z.string(),
    recipient_name: z.string(),
    latest_status: z.string(),
    attempt_count: z.number().int().nonnegative(),
    created_at: timestampSchema,
  })
  .strict();

const deliveryEventSchema = z
  .object({
    id: uuidSchema,
    status: deliveryStatusSchema,
    provider: z.string(),
    provider_event_id: z.string(),
    occurred_at: timestampSchema,
    failure_code: z.string(),
    detail: z.string(),
    event_metadata: z.record(z.string(), z.unknown()),
    created_at: timestampSchema,
  })
  .strict();

const deliveryAttemptSchema = z
  .object({
    id: uuidSchema,
    message_job_id: uuidSchema,
    recipient_id: uuidSchema,
    channel: communicationChannelSchema,
    destination_hint: z.string(),
    attempt_number: z.number().int().positive(),
    status: deliveryStatusSchema,
    provider: z.string(),
    provider_message_id: z.string(),
    failure_code: z.string(),
    failure_detail: z.string(),
    requested_by_id: uuidSchema.nullable(),
    started_at: nullableTimestampSchema,
    submitted_at: nullableTimestampSchema,
    finalized_at: nullableTimestampSchema,
    events: z.array(deliveryEventSchema),
    created_at: timestampSchema,
    updated_at: timestampSchema,
  })
  .strict();

const suppressionEventSchema = z
  .object({
    id: uuidSchema,
    channel: communicationChannelSchema,
    destination_digest: z.string(),
    action: suppressionActionSchema,
    source: z.enum([
      "manual",
      "provider_bounce",
      "provider_complaint",
      "provider_invalid",
    ]),
    reason: z.string(),
    actor_id: uuidSchema.nullable(),
    provider_event_id: z.string(),
    created_at: timestampSchema,
  })
  .strict();

function cursorCollectionSchema<T>(itemSchema: z.ZodType<T>) {
  return z
    .object({
      items: z.array(itemSchema),
      next_cursor: z.string().nullable(),
      has_more: z.boolean(),
    })
    .strict();
}

const messageTemplateCollectionSchema =
  cursorCollectionSchema(messageTemplateSchema);
const messageJobCollectionSchema = cursorCollectionSchema(messageJobSchema);
const messageRecipientCollectionSchema =
  cursorCollectionSchema(messageRecipientSchema);
const deliveryAttemptCollectionSchema =
  cursorCollectionSchema(deliveryAttemptSchema);
const suppressionEventCollectionSchema =
  cursorCollectionSchema(suppressionEventSchema);

export type CommunicationChannel = z.infer<
  typeof communicationChannelSchema
>;
export type MessageTemplate = z.infer<typeof messageTemplateSchema>;
export type MessageTemplateStatus = z.infer<
  typeof messageTemplateStatusSchema
>;
export type MessageTemplatePurpose = z.infer<
  typeof messageTemplatePurposeSchema
>;
export type MessageAudienceKind = z.infer<
  typeof messageAudienceKindSchema
>;
export type MessageJob = z.infer<typeof messageJobSchema>;
export type MessageJobStatus = z.infer<typeof messageJobStatusSchema>;
export type MessageJobPreview = z.infer<typeof messageJobPreviewSchema>;
export type MessageRecipient = z.infer<typeof messageRecipientSchema>;
export type DeliveryStatus = z.infer<typeof deliveryStatusSchema>;
export type DeliveryAttempt = z.infer<typeof deliveryAttemptSchema>;
export type SuppressionAction = z.infer<typeof suppressionActionSchema>;
export type SuppressionEvent = z.infer<typeof suppressionEventSchema>;

type QueryValue = boolean | number | string | null | undefined;

function queryString(values: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

function parseResponse<T>(
  schema: z.ZodType<T>,
  raw: unknown,
  resource: string,
): T {
  const parsed = schema.safeParse(raw);
  if (parsed.success) return parsed.data;

  throw new DjangoApiError({
    code: "incompatible_api_response",
    details: {
      resource,
      issue_count: parsed.error.issues.length,
    },
    message: `The school service returned incompatible ${resource} data.`,
    requestId: crypto.randomUUID(),
    status: 503,
  });
}

async function schoolGet<T>(
  suffix: `/${string}`,
  options: {
    query?: Record<string, QueryValue>;
    resource: string;
    schema: z.ZodType<T>;
  },
): Promise<T> {
  const context = await requirePortalContext();
  const query = queryString(options.query ?? {});
  const raw = await portalApiRequest<unknown>(
    `/schools/${context.activeMembership.school.id}${suffix}${query}`,
    {
      method: "GET",
      requiredPermission: "school.messaging.read",
    },
  );
  return parseResponse(options.schema, raw, options.resource);
}

export function getMessageTemplates(
  options: {
    channel?: CommunicationChannel;
    code?: string;
    cursor?: string;
    purpose?: MessageTemplatePurpose;
    status?: MessageTemplateStatus;
  } = {},
): Promise<CursorCollection<MessageTemplate>> {
  return schoolGet("/message-templates", {
    query: options,
    resource: "message template",
    schema: messageTemplateCollectionSchema,
  });
}

export function getMessageJobs(
  options: {
    audienceKind?: MessageAudienceKind;
    channel?: CommunicationChannel;
    cursor?: string;
    status?: MessageJobStatus;
  } = {},
): Promise<CursorCollection<MessageJob>> {
  return schoolGet("/message-jobs", {
    query: {
      audience_kind: options.audienceKind,
      channel: options.channel,
      cursor: options.cursor,
      status: options.status,
    },
    resource: "message job",
    schema: messageJobCollectionSchema,
  });
}

export function getMessageJob(jobId: string): Promise<MessageJob> {
  return schoolGet(`/message-jobs/${encodeURIComponent(jobId)}`, {
    resource: "message job",
    schema: messageJobSchema,
  });
}

export function getMessageJobPreview(
  jobId: string,
): Promise<MessageJobPreview> {
  return schoolGet(`/message-jobs/${encodeURIComponent(jobId)}/preview`, {
    resource: "message preview",
    schema: messageJobPreviewSchema,
  });
}

export function getMessageJobRecipients(
  jobId: string,
  options: { cursor?: string } = {},
): Promise<CursorCollection<MessageRecipient>> {
  return schoolGet(`/message-jobs/${encodeURIComponent(jobId)}/recipients`, {
    query: { cursor: options.cursor },
    resource: "message recipient",
    schema: messageRecipientCollectionSchema,
  });
}

export function getDeliveryAttempts(
  options: {
    channel?: CommunicationChannel;
    cursor?: string;
    messageJobId?: string;
    status?: DeliveryStatus;
  } = {},
): Promise<CursorCollection<DeliveryAttempt>> {
  return schoolGet("/delivery-attempts", {
    query: {
      channel: options.channel,
      cursor: options.cursor,
      message_job_id: options.messageJobId,
      status: options.status,
    },
    resource: "delivery attempt",
    schema: deliveryAttemptCollectionSchema,
  });
}

export function getSuppressionEvents(
  options: {
    action?: SuppressionAction;
    channel?: CommunicationChannel;
    cursor?: string;
  } = {},
): Promise<CursorCollection<SuppressionEvent>> {
  return schoolGet("/message-suppressions", {
    query: options,
    resource: "suppression event",
    schema: suppressionEventCollectionSchema,
  });
}
