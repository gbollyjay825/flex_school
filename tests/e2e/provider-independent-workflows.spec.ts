import { Buffer } from "node:buffer";

import {
  expect,
  test,
  type APIRequestContext,
  type APIResponse,
} from "@playwright/test";

import {
  apiUrl,
  expectJsonOk,
  openPortalRoute,
  ownerApiHeaders,
  schoolId,
} from "./support";

const SEEDED_STUDENT_ID = "10000000-0000-4000-8000-000000000005";

function testSuffix(project: string, title: string): string {
  return `${project}-${title}-${Date.now()}`
    .toLowerCase()
    .replace(/[^a-z0-9-]/g, "")
    .slice(-48);
}

function mutationHeaders(key: string): Record<string, string> {
  return {
    ...ownerApiHeaders(),
    "Content-Type": "application/json",
    "Idempotency-Key": key,
  };
}

function collectionItems(
  payload: Record<string, unknown>,
): Array<Record<string, unknown>> {
  expect(payload.items).toBeInstanceOf(Array);
  return payload.items as Array<Record<string, unknown>>;
}

async function getJson(
  request: APIRequestContext,
  path: `/${string}`,
): Promise<Record<string, unknown>> {
  return expectJsonOk(
    await request.get(apiUrl(path), { headers: ownerApiHeaders() }),
  );
}

async function postJson(
  request: APIRequestContext,
  path: `/${string}`,
  key: string,
  data: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return expectJsonOk(
    await request.post(apiUrl(path), {
      data,
      headers: mutationHeaders(key),
    }),
  );
}

async function expectCompletedJob(
  request: APIRequestContext,
  path: `/${string}`,
  expectedStatus: string,
): Promise<Record<string, unknown>> {
  await expect
    .poll(
      async () => String((await getJson(request, path)).status),
      { timeout: 15_000 },
    )
    .toBe(expectedStatus);
  return getJson(request, path);
}

function expectResponseRequestId(response: APIResponse): void {
  expect(response.headers()["x-request-id"]).toBeTruthy();
}

test("CSV preview confirms atomically, persists once, and safely replays", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name, "student-import");
  const studentNumber = `IMP-${suffix.slice(-32).toUpperCase()}`;
  const guardianEmail = `guardian-${suffix}@example.invalid`;
  const csv = [
    [
      "student_number",
      "first_name",
      "middle_name",
      "last_name",
      "date_of_birth",
      "gender",
      "academic_year",
      "class_code",
      "enrolled_on",
      "guardian_name",
      "guardian_email",
      "guardian_phone",
      "relationship",
      "is_primary_contact",
      "is_billing_contact",
      "is_pickup_authorized",
    ].join(","),
    [
      studentNumber,
      "E2E",
      "",
      "Imported",
      "2015-04-18",
      "female",
      "2026/27",
      "jss-1-gold",
      "2026-09-01",
      "E2E Guardian",
      guardianEmail,
      "",
      "mother",
      "true",
      "true",
      "true",
    ].join(","),
  ].join("\n");

  await openPortalRoute(page, "/portal/imports", "CSV imports");
  await page.getByLabel("CSV file").setInputFiles({
    name: `students-${suffix}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(`${csv}\n`, "utf8"),
  });
  await page.getByRole("button", { name: "Upload and validate" }).click();
  await expect(page.getByRole("status")).toContainText(
    "CSV accepted. Preview processing has started.",
  );

  const importId = new URL(page.url()).searchParams.get("import_id");
  expect(importId).toMatch(
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
  );
  const importPath =
    `/schools/${schoolId}/student-imports/${importId}` as const;
  const preview = await expectCompletedJob(
    request,
    importPath,
    "preview_ready",
  );
  expect(preview).toMatchObject({
    error_rows: 0,
    total_rows: 1,
    valid_rows: 1,
  });
  const previewVersion = String(preview.preview_version);

  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Confirm atomic import" }).click();
  await expect(page.getByRole("status")).toContainText(
    "CSV import confirmation queued.",
  );

  const completed = await expectCompletedJob(request, importPath, "completed");
  expect(completed.confirmation_result).toMatchObject({
    import_id: importId,
    preview_version: previewVersion,
    processed_rows: 1,
    status: "completed",
    students: 1,
  });

  const replayKey = `e2e-import-replay-${suffix}`;
  const replayOne = await postJson(
    request,
    `${importPath}/confirm`,
    replayKey,
    { preview_version: previewVersion },
  );
  const replayTwo = await postJson(
    request,
    `${importPath}/confirm`,
    replayKey,
    { preview_version: previewVersion },
  );
  expect(replayTwo).toEqual(replayOne);
  expect(replayOne).toEqual(completed.confirmation_result);

  const students = collectionItems(
    await getJson(
      request,
      `/schools/${schoolId}/students?q=${encodeURIComponent(studentNumber)}`,
    ),
  ).filter((student) => student.student_number === studentNumber);
  expect(students).toHaveLength(1);
  expect(students[0]).toMatchObject({
    first_name: "E2E",
    last_name: "Imported",
    student_number: studentNumber,
  });
});

test("publishing fees and issuing a batch persists an immutable invoice", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name, "invoice-batch");
  const scheduleName = `E2E Publish ${suffix}`;
  const batchName = `E2E Issue ${suffix}`;
  const schedule = await postJson(
    request,
    `/schools/${schoolId}/fee-schedules`,
    `e2e-fee-create-${suffix}`,
    {
      description: "Provider-independent Playwright fee publication.",
      items: [
        {
          amount_kobo: 1_234_500,
          code: `TUITION-${suffix}`.slice(0, 50),
          description: "Immutable E2E tuition item.",
          mandatory: true,
          name: "E2E Tuition",
          sort_order: 1,
        },
      ],
      name: scheduleName,
      scope: "school",
    },
  );
  const scheduleId = String(schedule.id);

  await openPortalRoute(
    page,
    `/portal/fees?q=${encodeURIComponent(scheduleName)}`,
    "Fee schedules",
  );
  const scheduleRow = page
    .getByRole("row")
    .filter({ hasText: scheduleName });
  await scheduleRow.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Fee schedule published.",
  );
  await expect(
    scheduleRow.getByRole("button", { name: "Create new version" }),
  ).toBeVisible();

  const published = await getJson(
    request,
    `/schools/${schoolId}/fee-schedules/${scheduleId}`,
  );
  expect(published).toMatchObject({
    id: scheduleId,
    status: "published",
    total_amount_kobo: 1_234_500,
    version: 1,
  });

  await openPortalRoute(
    page,
    "/portal/invoices?student_q=GMC-E2E-001",
    "Invoices",
  );
  await page.getByLabel("Published fee schedule").selectOption(scheduleId);
  await page.getByLabel("Batch name").fill(batchName);
  await page.getByLabel("Due date").fill("2031-01-31");
  await page.getByLabel("Notes").fill(
    "Provider-independent Playwright invoice issue.",
  );
  await page
    .getByLabel(/Adaeze Nwosu \(GMC-E2E-001\)/)
    .check();
  await page
    .getByRole("button", { name: "Preview and queue batch" })
    .click();
  await expect(page.getByRole("status")).toContainText(
    "Invoice batch queued from an authoritative recipient preview.",
  );

  const batchItems = collectionItems(
    await getJson(
      request,
      `/schools/${schoolId}/invoice-batches?q=${encodeURIComponent(batchName)}`,
    ),
  );
  const batch = batchItems.find((item) => item.name === batchName);
  expect(batch).toBeDefined();
  const batchId = String(batch?.id);
  const completedBatch = await expectCompletedJob(
    request,
    `/schools/${schoolId}/invoice-batches/${batchId}`,
    "completed",
  );
  expect(completedBatch).toMatchObject({
    failed_recipients: 0,
    fee_schedule_id: scheduleId,
    fee_schedule_version: 1,
    issued_recipients: 1,
    processed_recipients: 1,
    subtotal_kobo: 1_234_500,
    total_recipients: 1,
  });

  const invoiceList = collectionItems(
    await getJson(
      request,
      `/schools/${schoolId}/invoices?student_id=${SEEDED_STUDENT_ID}`,
    ),
  );
  let issuedInvoice: Record<string, unknown> | undefined;
  for (const invoice of invoiceList) {
    const detail = await getJson(
      request,
      `/schools/${schoolId}/invoices/${String(invoice.id)}`,
    );
    if (detail.batch_id === batchId) {
      issuedInvoice = detail;
      break;
    }
  }
  expect(issuedInvoice).toMatchObject({
    balance_kobo: 1_234_500,
    batch_id: batchId,
    fee_schedule_id_snapshot: scheduleId,
    fee_schedule_version: 1,
    original_amount_kobo: 1_234_500,
    state: "issued",
  });
  expect(issuedInvoice?.fee_snapshot).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        amount_kobo: 1_234_500,
        name: "E2E Tuition",
      }),
    ]),
  );
});

test("a frozen message audience can be scheduled and cancelled without a provider", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name, "scheduled-message");
  const jobName = `E2E Scheduled ${suffix}`;
  const scheduledFor = new Date(Date.now() + 48 * 60 * 60 * 1_000);
  scheduledFor.setUTCSeconds(0, 0);
  const scheduledInput = scheduledFor.toISOString().slice(0, 16);
  const cancellationReason = `E2E cancellation ${suffix}`;
  const template = await postJson(
    request,
    `/schools/${schoolId}/message-templates`,
    `${suffix}-template-create`,
    {
      body_html:
        "<p>Hello {{recipient_name}}. This is a reminder from {{school_name}}.</p>",
      body_text:
        "Hello {{recipient_name}}. This is a reminder from {{school_name}}.",
      channel: "email",
      code: `e2e-${suffix}`,
      name: `E2E reminder ${suffix}`,
      provider_language_code: "en",
      provider_template_name: "",
      purpose: "general",
      subject: "School reminder",
    },
  );
  const approvedTemplate = await postJson(
    request,
    `/schools/${schoolId}/message-templates/${String(template.id)}/approve`,
    `${suffix}-template-approve`,
    {},
  );
  expect(approvedTemplate.status).toBe("approved");

  await openPortalRoute(page, "/portal/actions", "Communications");
  await page.getByLabel("Job name").fill(jobName);
  await page
    .getByLabel("Approved template")
    .selectOption(String(approvedTemplate.id));
  await page
    .getByLabel("Server-calculated audience")
    .selectOption("all_guardians");
  await page
    .getByRole("button", { name: "Calculate and freeze audience" })
    .click();
  await expect(page.getByRole("status")).toContainText(
    "Recipient snapshot created.",
  );

  const jobId = new URL(page.url()).searchParams.get("selected_job");
  expect(jobId).toBeTruthy();
  const jobPath = `/schools/${schoolId}/message-jobs/${jobId}` as const;
  const draft = await getJson(request, jobPath);
  expect(draft).toMatchObject({
    audience_kind: "all_guardians",
    channel: "email",
    name: jobName,
    status: "draft",
  });
  expect(Number(draft.total_recipients)).toBeGreaterThan(0);
  expect(String(draft.snapshot_checksum)).toMatch(/^[0-9a-f]{64}$/);

  const recipients = collectionItems(
    await getJson(request, `${jobPath}/recipients`),
  );
  expect(recipients).not.toHaveLength(0);
  expect(recipients[0].destination_hint).not.toContain(
    "chiamaka.nwosu@example.invalid",
  );

  await page
    .getByLabel("Schedule date and time (UTC)")
    .fill(scheduledInput);
  await page.getByRole("button", { name: "Schedule delivery" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Message job scheduled.",
  );
  const scheduled = await getJson(request, jobPath);
  expect(scheduled.status).toBe("scheduled");
  expect(new Date(String(scheduled.scheduled_for)).toISOString()).toBe(
    scheduledFor.toISOString(),
  );

  await page.getByLabel("Cancellation reason").fill(cancellationReason);
  await page.getByRole("button", { name: "Cancel message job" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Message job cancelled.",
  );
  const cancelled = await getJson(request, jobPath);
  expect(cancelled).toMatchObject({
    cancellation_reason: cancellationReason,
    status: "cancelled",
  });
  expect(cancelled.cancelled_at).toBeTruthy();
});

test("report export reaches a persisted completed state and downloads privately", async ({
  page,
  request,
}, testInfo) => {
  const suffix = testSuffix(testInfo.project.name, "report-export");
  const before = new Set(
    collectionItems(
      await getJson(request, `/schools/${schoolId}/reports/exports`),
    ).map((item) => String(item.id)),
  );

  await openPortalRoute(page, "/portal/reports", "Exports");
  await page.getByLabel("Report").selectOption("students");
  await page.getByLabel("From date").fill("2020-01-01");
  await page.getByLabel("To date").fill("2035-12-31");
  await page.getByRole("button", { name: "Queue CSV export" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Report export queued.",
  );

  let exportRecord: Record<string, unknown> | undefined;
  await expect
    .poll(
      async () => {
        const items = collectionItems(
          await getJson(request, `/schools/${schoolId}/reports/exports`),
        );
        exportRecord = items.find((item) => !before.has(String(item.id)));
        return String(exportRecord?.status ?? "");
      },
      { timeout: 15_000 },
    )
    .toBe("completed");

  expect(exportRecord).toMatchObject({
    content_type: "text/csv; charset=utf-8",
    download_ready: true,
    failure_code: "",
    report_type: "students",
    status: "completed",
  });
  expect(Number(exportRecord?.row_count)).toBeGreaterThan(0);
  expect(Number(exportRecord?.size_bytes)).toBeGreaterThan(0);
  expect(String(exportRecord?.checksum_sha256)).toMatch(/^[0-9a-f]{64}$/);

  const exportId = String(exportRecord?.id);
  const download = await request.get(
    apiUrl(`/schools/${schoolId}/reports/exports/${exportId}/download`),
    {
      headers: {
        ...ownerApiHeaders(),
        Accept: "*/*",
        "X-E2E-Export-Reference": suffix,
      },
    },
  );
  expect(download.status()).toBe(200);
  expectResponseRequestId(download);
  expect(download.headers()["content-type"]).toContain("text/csv");
  expect(download.headers()["cache-control"]).toContain("no-store");
  const csv = await download.text();
  expect(csv).toContain("student_number");
  expect(csv).toContain("GMC-E2E-001");
});
