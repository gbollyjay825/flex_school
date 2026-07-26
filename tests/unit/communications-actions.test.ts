import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  redirect: vi.fn((location: string) => {
    throw new Error(`REDIRECT:${location}`);
  }),
  revalidatePath: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/cache", () => ({
  revalidatePath: mocks.revalidatePath,
}));
vi.mock("next/navigation", () => ({
  redirect: mocks.redirect,
}));
vi.mock("@/lib/server/portal-api", () => ({
  portalApiRequest: mocks.apiRequest,
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {
    requestId = "request-test";
  },
}));

import {
  changeMessageSuppressionAction,
  createMessageJobAction,
  createMessageTemplateAction,
  dispatchMessageJobAction,
  retryMessageDeliveryAction,
} from "@/app/portal/_actions/communications";

const schoolId = "00000000-0000-4000-8000-000000000003";
const templateId = "00000000-0000-4000-8000-000000000004";
const jobId = "00000000-0000-4000-8000-000000000005";
const attemptId = "00000000-0000-4000-8000-000000000006";

function form(values: Record<string, string>): FormData {
  const data = new FormData();
  data.set("mutation_id", "communications-test-mutation");
  data.set("return_to", "/portal/actions");
  for (const [name, value] of Object.entries(values)) data.set(name, value);
  return data;
}

async function expectRedirect(task: Promise<unknown>): Promise<string> {
  await expect(task).rejects.toThrow(/^REDIRECT:/);
  const lastCall = mocks.redirect.mock.calls.at(-1);
  expect(lastCall).toBeDefined();
  return lastCall?.[0] ?? "";
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
  mocks.apiRequest.mockResolvedValue({ id: templateId });
});

describe("communications Server Actions", () => {
  it("creates an email template through the authorized API with idempotency", async () => {
    const redirectTo = await expectRedirect(
      createMessageTemplateAction(
        form({
          code: "overdue_notice",
          name: "Overdue notice",
          channel: "email",
          purpose: "general",
          subject: "Balance reminder",
          body_text: "Hello {{recipient_name}}",
          body_html: "<p>Hello {{recipient_name}}</p>",
          provider_template_name: "",
          provider_language_code: "en",
        }),
      ),
    );

    expect(mocks.apiRequest).toHaveBeenCalledOnce();
    const [path, options] = mocks.apiRequest.mock.calls[0];
    expect(path).toBe(`/schools/${schoolId}/message-templates`);
    expect(options).toMatchObject({
      method: "POST",
      idempotencyKey:
        "communications-test-mutation-template-create",
      requiredPermission: "school.messaging.manage",
    });
    expect(JSON.parse(options.body)).toEqual({
      code: "overdue_notice",
      name: "Overdue notice",
      channel: "email",
      purpose: "general",
      subject: "Balance reminder",
      body_text: "Hello {{recipient_name}}",
      body_html: "<p>Hello {{recipient_name}}</p>",
      provider_template_name: "",
      provider_language_code: "en",
    });
    expect(new URL(redirectTo, "https://portal.invalid").searchParams.get("notice"))
      .toBe("Message template draft created.");
  });

  it("rejects unsupported channels before any API request", async () => {
    const redirectTo = await expectRedirect(
      createMessageTemplateAction(
        form({
          code: "sms_notice",
          name: "SMS notice",
          channel: "sms",
          purpose: "general",
          body_text: "Unsupported",
        }),
      ),
    );

    expect(mocks.apiRequest).not.toHaveBeenCalled();
    expect(new URL(redirectTo, "https://portal.invalid").searchParams.get("error"))
      .toBe("Only email and WhatsApp channels are supported.");
  });

  it("sends only a server audience descriptor when freezing recipients", async () => {
    mocks.apiRequest.mockResolvedValue({ id: jobId });
    const data = form({
      template_id: templateId,
      name: "Outstanding balances",
      audience_kind: "outstanding_invoice_guardians",
      target_id: "",
    });
    data.append("recipients", "attacker@example.com");

    const redirectTo = await expectRedirect(createMessageJobAction(data));
    const [path, options] = mocks.apiRequest.mock.calls[0];
    expect(path).toBe(`/schools/${schoolId}/message-jobs`);
    expect(options.idempotencyKey).toBe(
      "communications-test-mutation-message-job-create",
    );
    expect(JSON.parse(options.body)).toEqual({
      template_id: templateId,
      name: "Outstanding balances",
      audience_kind: "outstanding_invoice_guardians",
      target_id: null,
    });
    expect(new URL(redirectTo, "https://portal.invalid").searchParams.get("selected_job"))
      .toBe(jobId);
  });

  it("serializes scheduled delivery as an explicit UTC instant", async () => {
    const localUtc = new Date(Date.now() + 3_600_000)
      .toISOString()
      .slice(0, 16);

    await expectRedirect(
      dispatchMessageJobAction(
        form({
          job_id: jobId,
          scheduled_for: localUtc,
        }),
      ),
    );

    const [, options] = mocks.apiRequest.mock.calls[0];
    expect(options.idempotencyKey).toBe(
      `communications-test-mutation-message-dispatch-${jobId}`,
    );
    expect(JSON.parse(options.body)).toEqual({
      scheduled_for: new Date(`${localUtc}:00Z`).toISOString(),
    });
  });

  it("always idempotently authorizes retry and suppression mutations", async () => {
    await expectRedirect(
      retryMessageDeliveryAction(
        form({
          attempt_id: attemptId,
          reason: "Provider outage resolved",
        }),
      ),
    );
    expect(mocks.apiRequest).toHaveBeenLastCalledWith(
      `/schools/${schoolId}/delivery-attempts/${attemptId}/retry`,
      expect.objectContaining({
        idempotencyKey:
          `communications-test-mutation-delivery-retry-${attemptId}`,
        requiredPermission: "school.messaging.manage",
      }),
    );

    vi.clearAllMocks();
    mocks.requirePortalContext.mockResolvedValue({
      activeMembership: { school: { id: schoolId } },
    });
    mocks.apiRequest.mockResolvedValue({ id: attemptId });

    await expectRedirect(
      changeMessageSuppressionAction(
        form({
          action: "release",
          channel: "whatsapp",
          destination: "+2348012345678",
          reason: "Guardian opted back in",
        }),
      ),
    );
    const [, options] = mocks.apiRequest.mock.calls[0];
    expect(options.idempotencyKey).toBe(
      "communications-test-mutation-suppression-release-whatsapp",
    );
    expect(options.requiredPermission).toBe("school.messaging.manage");
    expect(JSON.parse(options.body)).toEqual({
      action: "release",
      channel: "whatsapp",
      destination: "+2348012345678",
      reason: "Guardian opted back in",
    });
  });
});
