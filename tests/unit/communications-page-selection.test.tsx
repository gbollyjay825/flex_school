import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  getDeliveryAttempts: vi.fn(),
  getMessageJob: vi.fn(),
  getMessageJobPreview: vi.fn(),
  getMessageJobRecipients: vi.fn(),
  getMessageJobs: vi.fn(),
  getMessageTemplates: vi.fn(),
  getSuppressionEvents: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/communications-domain", () => ({
  getDeliveryAttempts: mocks.getDeliveryAttempts,
  getMessageJob: mocks.getMessageJob,
  getMessageJobPreview: mocks.getMessageJobPreview,
  getMessageJobRecipients: mocks.getMessageJobRecipients,
  getMessageJobs: mocks.getMessageJobs,
  getMessageTemplates: mocks.getMessageTemplates,
  getSuppressionEvents: mocks.getSuppressionEvents,
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/app/portal/actions/DeliveryOperations", () => ({
  DeliveryOperations: () => null,
}));
vi.mock("@/app/portal/actions/MessageJobs", () => ({
  MessageJobs: () => null,
}));
vi.mock("@/app/portal/actions/SuppressionRegistry", () => ({
  SuppressionRegistry: () => null,
}));
vi.mock("@/app/portal/actions/TemplateManagement", () => ({
  TemplateManagement: () => null,
}));

import CommunicationsPage from "@/app/portal/actions/page";

const CURRENT_PAGE_JOB_ID = "11111111-1111-4111-8111-111111111111";
const SELECTED_JOB_ID = "22222222-2222-4222-8222-222222222222";

function collection<T>(items: T[]) {
  return { has_more: false, items, next_cursor: null };
}

function messageJob(id: string) {
  return {
    id,
    status: "completed",
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: {
      permission_codes: ["school.messaging.read"],
      school: { id: "33333333-3333-4333-8333-333333333333" },
    },
    platformPermissionCodes: [],
  });
  mocks.getMessageTemplates.mockResolvedValue(collection([]));
  mocks.getMessageJobs.mockResolvedValue(
    collection([messageJob(CURRENT_PAGE_JOB_ID)]),
  );
  mocks.getDeliveryAttempts.mockResolvedValue(collection([]));
  mocks.getSuppressionEvents.mockResolvedValue(collection([]));
  mocks.getMessageJob.mockResolvedValue(messageJob(SELECTED_JOB_ID));
  mocks.getMessageJobPreview.mockResolvedValue({
    message_job_id: SELECTED_JOB_ID,
  });
  mocks.getMessageJobRecipients.mockResolvedValue(collection([]));
});

describe("communications selected job routing", () => {
  it("fetches the exact selected job when it is outside the current cursor page", async () => {
    await CommunicationsPage({
      searchParams: Promise.resolve({
        job_cursor: "current-page-cursor",
        recipient_cursor: "recipient-page-cursor",
        selected_job: SELECTED_JOB_ID,
      }),
    });

    expect(mocks.getMessageJobs).toHaveBeenCalledWith(
      expect.objectContaining({ cursor: "current-page-cursor" }),
    );
    expect(mocks.getMessageJob).toHaveBeenCalledOnce();
    expect(mocks.getMessageJob).toHaveBeenCalledWith(SELECTED_JOB_ID);
    expect(mocks.getMessageJobPreview).toHaveBeenCalledWith(SELECTED_JOB_ID);
    expect(mocks.getMessageJobRecipients).toHaveBeenCalledWith(
      SELECTED_JOB_ID,
      { cursor: "recipient-page-cursor" },
    );
  });
});
