import { describe, expect, it, vi } from "vitest";
import type { ApiRequest } from "./client";

vi.mock("server-only", () => ({}));

describe("HTTP admin adapter authorization mapping", () => {
  it("uses /auth/me platform permission codes as the UI authorization source", async () => {
    const request = vi.fn(async (path: string) => {
      if (path === "/auth/me") {
        return {
          user: {
            id: "86e4ed66-b5cf-40ed-9e68-e2cdb34f24e6",
            email: "operator@example.invalid",
            full_name: "Platform Operator",
            status: "active",
          },
          platform: {
            role_codes: ["support_admin"],
            permission_codes: ["platform.schools.read", "unknown.permission"],
          },
          memberships: [],
        };
      }
      if (path === "/admin/roles?page_size=100") {
        return [{
          id: "257c7545-a5fc-490f-a24b-97c367c897e7",
          code: "support_admin",
          name: "Support Admin",
          description: "Read-only platform support.",
          scope: "platform",
          is_system: true,
          permission_codes: ["platform.schools.read"],
        }];
      }
      throw new Error(`Unexpected path ${path}`);
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    const viewer = await createHttpAdminApi(request).getViewer();

    expect(viewer?.roleCodes).toEqual(["support_admin"]);
    expect(viewer?.permissions).toEqual(["platform.schools.read"]);
  });

  it("denies identities without an active platform role", async () => {
    const request = vi.fn(async () => ({
      user: {
        id: "86e4ed66-b5cf-40ed-9e68-e2cdb34f24e6",
        email: "school@example.invalid",
        full_name: "School User",
        status: "active",
      },
      platform: { role_codes: [], permission_codes: [] },
      memberships: [],
    })) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    await expect(createHttpAdminApi(request).getViewer())
      .rejects.toMatchObject({ status: 403, code: "platform_access_required" });
  });
});

describe("HTTP admin adapter contract mapping", () => {
  const school = {
    id: "cf576ce7-b8e1-4e0b-ad6a-4fc4ce7051bf",
    name: "Greenfield Academy",
    slug: "greenfield-academy",
    legal_name: "Greenfield Academy Limited",
    registration_number: "RC-123",
    contact_email: "admin@greenfield.example",
    contact_phone: "+2348012345678",
    address: "1 School Road",
    city: "Lagos",
    state: "Lagos",
    country_code: "NG",
    timezone: "Africa/Lagos",
    plan_code: "standard",
    status: "onboarding",
    onboarding_step: "finance",
    onboarding_completed_at: null,
    activated_at: null,
    suspended_at: null,
    suspension_reason: "",
    settlement_readiness: "pending",
    created_at: "2026-07-26T08:00:00Z",
    updated_at: "2026-07-26T09:00:00Z",
  };

  it("maps only authoritative school fields instead of fabricating directory metrics", async () => {
    const request = vi.fn(async (path: string) => {
      expect(path).toBe("/schools?page_size=25");
      return { items: [school], next_cursor: null, has_more: false };
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    const result = await createHttpAdminApi(request).listSchools();

    expect(result.items[0]).toMatchObject({
      slug: "greenfield-academy",
      contactEmail: "admin@greenfield.example",
      settlementReadiness: "pending",
    });
    expect(result.items[0]).not.toHaveProperty("students");
    expect(result.items[0]).not.toHaveProperty("collectionRate");
    expect(result.items[0]?.paymentAccountReady).toBeNull();
  });

  it("uses the school membership API that embeds the authoritative user", async () => {
    const request = vi.fn(async (path: string) => {
      expect(path).toBe(`/schools/${school.id}/memberships?page_size=20`);
      return {
        items: [{
          id: "db6aa82c-b57c-4ba4-b858-5d30bc0808d4",
          school: { id: school.id, name: school.name, slug: school.slug, status: school.status },
          user: {
            id: "181697d0-a5d9-489e-991e-38be7b010ed1",
            email: "bursar@example.invalid",
            full_name: "School Bursar",
            status: "active",
            last_seen_at: null,
            last_active_at: null,
            created_at: "2026-07-26T08:00:00Z",
            updated_at: "2026-07-26T08:00:00Z",
          },
          status: "active",
          title: "Bursar",
          activated_at: "2026-07-26T08:00:00Z",
          suspended_at: null,
          revoked_at: null,
          status_reason: "",
          created_at: "2026-07-26T08:00:00Z",
          updated_at: "2026-07-26T08:00:00Z",
        }],
        next_cursor: null,
        has_more: false,
      };
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    const result = await createHttpAdminApi(request).listSchoolMemberships(school.id, { pageSize: 20 });

    expect(result.items[0]).toMatchObject({
      userName: "School Bursar",
      userEmail: "bursar@example.invalid",
      scopeLabel: "Greenfield Academy",
    });
  });

  it("sends lifecycle reasons to the exact Django endpoint", async () => {
    const request = vi.fn().mockResolvedValue(school) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    await createHttpAdminApi(request).suspendSchool(school.id, "Incident INC-1042");

    expect(request).toHaveBeenCalledWith(`/schools/${school.id}/suspend`, {
      method: "POST",
      body: JSON.stringify({ reason: "Incident INC-1042" }),
    });
  });

  it("links a Paystack account without exposing its provider identifier", async () => {
    const request = vi.fn().mockResolvedValue({
      payment_account_ready: true,
      active: true,
      is_verified: true,
      currency: "NGN",
      settlement_schedule: "auto",
      checked_at: "2026-07-26T10:00:00Z",
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    const result = await createHttpAdminApi(request).linkSchoolPaymentAccount(
      school.id,
      "ACCT_A1B2C3D4",
      "Verified mandate",
      "0cb3fd1d-a178-4ed8-81af-1671354dd6bb",
    );

    expect(request).toHaveBeenCalledWith(
      `/platform/schools/${school.id}/payment-account`,
      {
        method: "POST",
        headers: {
          "Idempotency-Key": "0cb3fd1d-a178-4ed8-81af-1671354dd6bb",
        },
        body: JSON.stringify({
          subaccount_code: "ACCT_A1B2C3D4",
          reason: "Verified mandate",
        }),
      },
    );
    expect(result).toEqual({
      paymentAccountReady: true,
      active: true,
      isVerified: true,
      currency: "NGN",
      settlementSchedule: "auto",
      checkedAt: "2026-07-26T10:00:00Z",
    });
    expect(result).not.toHaveProperty("providerReference");
  });

  it("maps the paginated contact history and preserves archive state", async () => {
    const request = vi.fn(async (path: string) => {
      expect(path).toBe(`/schools/${school.id}/contacts?include_archived=true&page_size=20`);
      return {
        items: [{
          id: "ec790cd5-95e8-4cf4-b83c-6467e393bb8e",
          school_id: school.id,
          name: "Ada Obi",
          email: "ada@example.com",
          phone: "+2348012345678",
          job_title: "School owner",
          is_primary: false,
          is_archived: true,
          archived_at: "2026-07-26T11:00:00Z",
          archive_reason: "Contact left the school",
          created_at: "2026-07-26T08:00:00Z",
          updated_at: "2026-07-26T11:00:00Z",
        }],
        next_cursor: "opaque-contact-cursor",
        has_more: true,
      };
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    const result = await createHttpAdminApi(request).listSchoolContacts(
      school.id,
      { includeArchived: true, pageSize: 20 },
    );

    expect(result).toEqual({
      items: [{
        id: "ec790cd5-95e8-4cf4-b83c-6467e393bb8e",
        schoolId: school.id,
        name: "Ada Obi",
        email: "ada@example.com",
        phone: "+2348012345678",
        jobTitle: "School owner",
        isPrimary: false,
        isArchived: true,
        archivedAt: "2026-07-26T11:00:00Z",
        archiveReason: "Contact left the school",
        createdAt: "2026-07-26T08:00:00Z",
        updatedAt: "2026-07-26T11:00:00Z",
      }],
      nextCursor: "opaque-contact-cursor",
      hasMore: true,
    });
  });

  it("sends contact updates and archives to the exact Django endpoints", async () => {
    const contact = {
      id: "ec790cd5-95e8-4cf4-b83c-6467e393bb8e",
      school_id: school.id,
      name: "Ada Obi",
      email: "ada@example.com",
      phone: "+2348012345678",
      job_title: "Owner",
      is_primary: true,
      is_archived: false,
      archived_at: null,
      archive_reason: "",
      created_at: "2026-07-26T08:00:00Z",
      updated_at: "2026-07-26T08:00:00Z",
    };
    const request = vi.fn().mockResolvedValue(contact) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");
    const api = createHttpAdminApi(request);

    await api.updateSchoolContact(school.id, contact.id, {
      isPrimary: true,
      reason: "Ownership contact changed",
    });
    await api.archiveSchoolContact(
      school.id,
      contact.id,
      "Contact left the school",
    );

    expect(request).toHaveBeenNthCalledWith(
      1,
      `/schools/${school.id}/contacts/${contact.id}`,
      {
        method: "PATCH",
        body: JSON.stringify({
          name: undefined,
          email: undefined,
          phone: undefined,
          job_title: undefined,
          is_primary: true,
          reason: "Ownership contact changed",
        }),
      },
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      `/schools/${school.id}/contacts/${contact.id}/archive`,
      {
        method: "POST",
        body: JSON.stringify({ reason: "Contact left the school" }),
      },
    );
  });

  it("preserves audit date filters across cursor pages and CSV export", async () => {
    const csv = new TextEncoder().encode("id,event_metadata\n1,{}\n").buffer;
    const requestMock = vi.fn(async (_path: string, options?: { responseType?: string }) =>
      options?.responseType === "arrayBuffer"
        ? csv
        : { items: [], next_cursor: null, has_more: false }
    );
    const request = requestMock as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");
    const api = createHttpAdminApi(request);
    const range = {
      occurredFrom: "2026-07-01T00:00:00.000Z",
      occurredBefore: "2026-07-27T00:00:00.000Z",
    };

    await api.listAuditEvents({
      ...range,
      q: "school.suspended",
      cursor: "opaque+/audit==",
      pageSize: 50,
    });
    await api.exportAuditEvents({ ...range, q: "school.suspended" });

    const listUrl = new URL(requestMock.mock.calls[0]![0], "https://admin.invalid");
    expect(listUrl.pathname).toBe("/admin/audit-logs");
    expect(listUrl.searchParams.get("cursor")).toBe("opaque+/audit==");
    expect(listUrl.searchParams.get("q")).toBe("school.suspended");
    expect(listUrl.searchParams.get("occurred_from")).toBe(range.occurredFrom);
    expect(listUrl.searchParams.get("occurred_before")).toBe(range.occurredBefore);
    expect(listUrl.searchParams.get("page_size")).toBe("50");

    const exportUrl = new URL(requestMock.mock.calls[1]![0], "https://admin.invalid");
    expect(exportUrl.pathname).toBe("/admin/audit-logs/export");
    expect(exportUrl.searchParams.has("cursor")).toBe(false);
    expect(exportUrl.searchParams.get("q")).toBe("school.suspended");
    expect(exportUrl.searchParams.get("occurred_from")).toBe(range.occurredFrom);
    expect(exportUrl.searchParams.get("occurred_before")).toBe(range.occurredBefore);
    expect(exportUrl.searchParams.get("page_size")).toBe("25");
  });

  it("maps configuration readiness without treating it as provider reachability", async () => {
    const request = vi.fn().mockResolvedValue({
      configuration_ready: true,
      probe_performed: false,
      probe_checked_at: null,
      providers: [{
        provider: "paystack",
        configured: true,
        configuration_ready: true,
        reachable: null,
        mode: "live",
        reason: "configured",
      }],
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    const result = await createHttpAdminApi(request).getProviderReadiness();

    expect(request).toHaveBeenCalledWith("/admin/providers/readiness");
    expect(result).toEqual({
      configurationReady: true,
      probePerformed: false,
      probeCheckedAt: null,
      providers: [{
        provider: "paystack",
        configured: true,
        configurationReady: true,
        reachable: null,
        mode: "live",
        reason: "configured",
      }],
    });
    expect(result.providers[0]).not.toHaveProperty("ready");
  });

  it("maps live operations metrics and preserves independent cursor filters", async () => {
    const request = vi.fn(async (path: string) => {
      if (path === "/admin/jobs/metrics") {
        return {
          pending: 2,
          dispatching: 1,
          retrying: 3,
          dispatched: 40,
          dead_letter: 4,
          unresolved_dead_letters: 2,
          unprocessed_webhooks: 1,
          total_attempts: 50,
          total_retries: 6,
          oldest_ready_age_seconds: 90,
          oldest_unprocessed_webhook_age_seconds: 45,
          oldest_running_task_age_seconds: null,
          task_states: { running: 1, succeeded: 20 },
          webhook_lag_seconds: { paystack: 45 },
        };
      }
      if (path.startsWith("/admin/jobs/outbox?")) {
        return {
          items: [{
            id: "ab9d013e-fe5b-478e-aa07-60c9a3345cff",
            topic: "payments.verify",
            queue: "payments",
            school_id: school.id,
            aggregate_type: "payment",
            aggregate_id: null,
            payload_digest: "a".repeat(64),
            status: "retrying",
            available_at: "2026-07-26T12:00:00Z",
            attempt_count: 2,
            max_attempts: 8,
            locked_at: null,
            dispatched_at: null,
            dead_lettered_at: null,
            first_failed_at: "2026-07-26T11:58:00Z",
            last_error_code: "provider_unavailable",
            last_error_message: "Provider unavailable.",
            created_at: "2026-07-26T11:55:00Z",
            updated_at: "2026-07-26T11:58:00Z",
          }],
          next_cursor: "next-outbox",
          has_more: true,
        };
      }
      throw new Error(`Unexpected path ${path}`);
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");
    const api = createHttpAdminApi(request);

    const metrics = await api.getQueueMetrics();
    const outbox = await api.listOutboxEvents({
      cursor: "opaque+/outbox==",
      status: "retrying",
      topic: " payments.verify ",
      pageSize: 500,
    });

    expect(metrics).toMatchObject({
      deadLetter: 4,
      unresolvedDeadLetters: 2,
      oldestReadyAgeSeconds: 90,
      taskStates: { running: 1, succeeded: 20 },
    });
    const outboxUrl = new URL(
      vi.mocked(request).mock.calls[1]![0],
      "https://admin.invalid",
    );
    expect(outboxUrl.pathname).toBe("/admin/jobs/outbox");
    expect(outboxUrl.searchParams.get("cursor")).toBe("opaque+/outbox==");
    expect(outboxUrl.searchParams.get("status")).toBe("retrying");
    expect(outboxUrl.searchParams.get("topic")).toBe("payments.verify");
    expect(outboxUrl.searchParams.get("page_size")).toBe("100");
    expect(outbox.items[0]).toMatchObject({
      topic: "payments.verify",
      status: "retrying",
      schoolId: school.id,
      attemptCount: 2,
      lastErrorCode: "provider_unavailable",
    });
  });

  it("requeues an exact dead-letter occurrence with the reviewed reason", async () => {
    const deadLetterId = "c810eb40-c070-4605-9948-e0262a8fdcdb";
    const request = vi.fn().mockResolvedValue({
      id: "ab9d013e-fe5b-478e-aa07-60c9a3345cff",
      topic: "payments.verify",
      payload_digest: "a".repeat(64),
      available_at: "2026-07-26T12:00:00Z",
      created_at: "2026-07-26T11:55:00Z",
      updated_at: "2026-07-26T12:00:00Z",
    }) as unknown as ApiRequest;
    const { createHttpAdminApi } = await import("./http-adapter");

    await createHttpAdminApi(request).requeueDeadLetter(
      deadLetterId,
      "Provider recovery was verified",
    );

    expect(request).toHaveBeenCalledWith(
      `/admin/jobs/dead-letters/${deadLetterId}/requeue`,
      {
        method: "POST",
        body: JSON.stringify({ reason: "Provider recovery was verified" }),
      },
    );
  });
});
