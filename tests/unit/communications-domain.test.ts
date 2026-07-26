import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  requirePortalContext: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/portal-api", () => ({
  portalApiRequest: mocks.apiRequest,
}));
vi.mock("@/lib/server/portal-context", () => ({
  requirePortalContext: mocks.requirePortalContext,
}));
vi.mock("@/lib/server/django-api", () => ({
  DjangoApiError: class DjangoApiError extends Error {
    code: string;
    details: unknown;
    requestId: string;
    status: number;

    constructor(options: {
      code: string;
      details?: unknown;
      message: string;
      requestId: string;
      status: number;
    }) {
      super(options.message);
      this.code = options.code;
      this.details = options.details;
      this.requestId = options.requestId;
      this.status = options.status;
    }
  },
}));

import { getMessageTemplates } from "@/lib/server/communications-domain";

const schoolId = "00000000-0000-4000-8000-000000000003";
const userId = "00000000-0000-4000-8000-000000000002";

function template(channel: "email" | "whatsapp" | "sms" = "email") {
  return {
    id: "00000000-0000-4000-8000-000000000004",
    family_id: "00000000-0000-4000-8000-000000000005",
    version: 1,
    previous_version_id: null,
    code: "overdue_notice",
    name: "Overdue notice",
    channel,
    purpose: "general",
    subject: channel === "email" ? "Fee reminder" : "",
    body_text: "Hello {{recipient_name}}",
    body_html: "",
    provider_template_name:
      channel === "whatsapp" ? "overdue_notice" : "",
    provider_language_code: "en",
    variable_names: ["recipient_name"],
    status: "approved",
    created_by_id: userId,
    approved_by_id: userId,
    approved_at: "2026-07-26T10:00:00Z",
    retired_by_id: null,
    retired_at: null,
    created_at: "2026-07-26T09:00:00Z",
    updated_at: "2026-07-26T10:00:00Z",
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.requirePortalContext.mockResolvedValue({
    activeMembership: { school: { id: schoolId } },
  });
});

describe("communications server data layer", () => {
  it("uses server authorization and forwards bounded filters", async () => {
    mocks.apiRequest.mockResolvedValue({
      items: [template()],
      next_cursor: "opaque-next",
      has_more: true,
    });

    const result = await getMessageTemplates({
      channel: "email",
      cursor: "opaque cursor",
      purpose: "general",
      status: "approved",
    });

    expect(result.items[0].channel).toBe("email");
    expect(mocks.apiRequest).toHaveBeenCalledWith(
      `/schools/${schoolId}/message-templates?channel=email&cursor=opaque+cursor&purpose=general&status=approved`,
      {
        method: "GET",
        requiredPermission: "school.messaging.read",
      },
    );
  });

  it("fails closed when Django returns an unsupported channel", async () => {
    mocks.apiRequest.mockResolvedValue({
      items: [template("sms")],
      next_cursor: null,
      has_more: false,
    });

    await expect(getMessageTemplates()).rejects.toMatchObject({
      code: "incompatible_api_response",
      status: 503,
    });
  });
});
