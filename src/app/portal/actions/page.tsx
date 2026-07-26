import { PageNotice } from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import {
  firstSearchValue,
  portalReturnTo,
  type PageSearchParams,
} from "@/lib/search-params";
import { hasPortalPermission } from "@/lib/portal-permissions";
import {
  getDeliveryAttempts,
  getMessageJobPreview,
  getMessageJobRecipients,
  getMessageJob,
  getMessageJobs,
  getMessageTemplates,
  getSuppressionEvents,
} from "@/lib/server/communications-domain";
import { requirePortalContext } from "@/lib/server/portal-context";

import { DeliveryOperations } from "./DeliveryOperations";
import { MessageJobs } from "./MessageJobs";
import {
  allowedSearchValue,
  pageHref,
  validUuid,
} from "./presentation";
import { SuppressionRegistry } from "./SuppressionRegistry";
import { TemplateManagement } from "./TemplateManagement";

const communicationsPath = "/portal/actions";
const channels = ["email", "whatsapp"] as const;
const templateStatuses = ["draft", "approved", "retired"] as const;
const templatePurposes = ["general", "invoice_issued"] as const;
const audienceKinds = [
  "all_guardians",
  "class_guardians",
  "student_guardians",
  "outstanding_invoice_guardians",
  "invoice_guardian",
] as const;
const jobStatuses = [
  "draft",
  "scheduled",
  "queued",
  "processing",
  "completed",
  "partial_failure",
  "failed",
  "cancelled",
] as const;
const deliveryStatuses = [
  "queued",
  "processing",
  "submitted",
  "delivered",
  "read",
  "failed",
  "suppressed",
  "cancelled",
] as const;
const suppressionActions = ["suppress", "release"] as const;

export default async function CommunicationsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const context = await requirePortalContext();
  const canManageMessaging = hasPortalPermission(
    context,
    "school.messaging.manage",
  );
  const templateFilters = {
    status: allowedSearchValue(
      firstSearchValue(params, "template_status"),
      templateStatuses,
    ),
    channel: allowedSearchValue(
      firstSearchValue(params, "template_channel"),
      channels,
    ),
    purpose: allowedSearchValue(
      firstSearchValue(params, "template_purpose"),
      templatePurposes,
    ),
  };
  const jobFilters = {
    status: allowedSearchValue(
      firstSearchValue(params, "job_status"),
      jobStatuses,
    ),
    channel: allowedSearchValue(
      firstSearchValue(params, "job_channel"),
      channels,
    ),
    audienceKind: allowedSearchValue(
      firstSearchValue(params, "job_audience"),
      audienceKinds,
    ),
  };
  const deliveryFilters = {
    status: allowedSearchValue(
      firstSearchValue(params, "delivery_status"),
      deliveryStatuses,
    ),
    channel: allowedSearchValue(
      firstSearchValue(params, "delivery_channel"),
      channels,
    ),
    messageJobId: validUuid(firstSearchValue(params, "delivery_job")),
  };
  const suppressionFilters = {
    action: allowedSearchValue(
      firstSearchValue(params, "suppression_action"),
      suppressionActions,
    ),
    channel: allowedSearchValue(
      firstSearchValue(params, "suppression_channel"),
      channels,
    ),
  };
  const approvedTemplateCode = firstSearchValue(
    params,
    "approved_template_code",
  );

  const [
    templates,
    approvedTemplates,
    jobs,
    deliveryAttempts,
    suppressions,
  ] = await Promise.all([
    getMessageTemplates({
      ...templateFilters,
      cursor: firstSearchValue(params, "template_cursor"),
    }),
    getMessageTemplates({
      code: approvedTemplateCode,
      cursor: firstSearchValue(params, "approved_template_cursor"),
      status: "approved",
    }),
    getMessageJobs({
      ...jobFilters,
      cursor: firstSearchValue(params, "job_cursor"),
    }),
    getDeliveryAttempts({
      ...deliveryFilters,
      cursor: firstSearchValue(params, "delivery_cursor"),
    }),
    getSuppressionEvents({
      ...suppressionFilters,
      cursor: firstSearchValue(params, "suppression_cursor"),
    }),
  ]);

  const selectedJobId = validUuid(firstSearchValue(params, "selected_job"));
  const selectedJob =
    jobs.items.find((job) => job.id === selectedJobId) ??
    (selectedJobId ? await getMessageJob(selectedJobId) : null);
  const [preview, recipientPage] = selectedJob
    ? await Promise.all([
        getMessageJobPreview(selectedJob.id),
        getMessageJobRecipients(selectedJob.id, {
          cursor: firstSearchValue(params, "recipient_cursor"),
        }),
      ])
    : [null, null];

  const returnTo = portalReturnTo(communicationsPath, params);
  const mutationId = crypto.randomUUID();
  const jobLinks = Object.fromEntries(
    [
      ...new Set([
        ...jobs.items.map((job) => job.id),
        ...deliveryAttempts.items.map((attempt) => attempt.message_job_id),
      ]),
    ].map((jobId) => [
      jobId,
      pageHref(communicationsPath, params, {
        selected_job: jobId,
        recipient_cursor: null,
      }),
    ]),
  );

  const scheduledCount = jobs.items.filter((job) =>
    ["scheduled", "queued"].includes(job.status),
  ).length;
  const failedAttemptCount = deliveryAttempts.items.filter(
    (attempt) => attempt.status === "failed",
  ).length;

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />

      <section className={styles.actionsHero}>
        <div>
          <div className={styles.eyebrow}>Provider-backed communications</div>
          <h2>Govern content, freeze audiences, and verify delivery</h2>
          <p>
            Email is delivered through Resend and WhatsApp through Meta. Every
            audience is calculated by Django, every mutation is idempotent, and
            browser success never substitutes for provider confirmation.
          </p>
        </div>
        <div className={styles.actionsStats} aria-label="Loaded communication data">
          <div>
            <strong>{approvedTemplates.items.length}</strong>
            <span>approved templates loaded</span>
          </div>
          <div>
            <strong>{scheduledCount}</strong>
            <span>scheduled or queued jobs loaded</span>
          </div>
          <div>
            <strong>{failedAttemptCount}</strong>
            <span>failed attempts loaded</span>
          </div>
        </div>
      </section>

      <TemplateManagement
        canManage={canManageMessaging}
        filters={templateFilters}
        mutationId={mutationId}
        nextHref={
          templates.has_more && templates.next_cursor
            ? pageHref(communicationsPath, params, {
                template_cursor: templates.next_cursor,
              })
            : undefined
        }
        returnTo={returnTo}
        templates={templates.items}
      />

      <MessageJobs
        approvedTemplateCode={approvedTemplateCode}
        approvedTemplates={approvedTemplates.items}
        canManage={canManageMessaging}
        filters={jobFilters}
        jobLinks={jobLinks}
        jobs={jobs.items}
        mutationId={mutationId}
        nextJobsHref={
          jobs.has_more && jobs.next_cursor
            ? pageHref(communicationsPath, params, {
                job_cursor: jobs.next_cursor,
              })
            : undefined
        }
        nextTemplatesHref={
          approvedTemplates.has_more && approvedTemplates.next_cursor
            ? pageHref(communicationsPath, params, {
                approved_template_cursor: approvedTemplates.next_cursor,
              })
            : undefined
        }
        nextRecipientsHref={
          recipientPage?.has_more && recipientPage.next_cursor
            ? pageHref(communicationsPath, params, {
                recipient_cursor: recipientPage.next_cursor,
              })
            : undefined
        }
        preview={preview}
        recipients={recipientPage?.items ?? []}
        returnTo={returnTo}
        selectedJob={selectedJob}
      />

      <DeliveryOperations
        attempts={deliveryAttempts.items}
        canManage={canManageMessaging}
        filters={deliveryFilters}
        jobLinks={jobLinks}
        mutationId={mutationId}
        nextHref={
          deliveryAttempts.has_more && deliveryAttempts.next_cursor
            ? pageHref(communicationsPath, params, {
                delivery_cursor: deliveryAttempts.next_cursor,
              })
            : undefined
        }
        returnTo={returnTo}
      />

      <SuppressionRegistry
        canManage={canManageMessaging}
        events={suppressions.items}
        filters={suppressionFilters}
        mutationId={mutationId}
        nextHref={
          suppressions.has_more && suppressions.next_cursor
            ? pageHref(communicationsPath, params, {
                suppression_cursor: suppressions.next_cursor,
              })
            : undefined
        }
        returnTo={returnTo}
      />
    </div>
  );
}
