import { expect, test } from "@playwright/test";
import { ADMIN_E2E_ROLES } from "../src/lib/auth/e2e-contract";
import { apiAuthHeaders, apiBaseUrl } from "./support";

const seededDeadLetterId = "40000000-0000-4000-8000-000000000002";

test("super-admin reviews and requeues one dead letter with persisted audit evidence", async ({
  page,
  request,
}) => {
  const metricsResponse = await request.get(`${apiBaseUrl}/admin/jobs/metrics`, {
    headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin),
  });
  expect(metricsResponse.status(), await metricsResponse.text()).toBe(200);
  const metrics = await metricsResponse.json() as {
    unresolved_dead_letters: number;
    dead_letter: number;
  };
  expect(metrics.unresolved_dead_letters).toBeGreaterThan(0);
  expect(metrics.dead_letter).toBeGreaterThan(0);

  await page.goto("/operations");
  await expect(page.getByRole("heading", { level: 1, name: "Operations" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Provider readiness" })).toBeVisible();
  const deadLetterSection = page.locator(
    'section[aria-labelledby="dead-letters-heading"]',
  );
  await expect(
    deadLetterSection.getByText("e2e.operations.failure", { exact: true }),
  ).toBeVisible();
  await expect(page.locator("body")).not.toContainText(/mock provider|simulated provider result/i);

  const row = deadLetterSection.locator("tr").filter({
    has: page.getByText("e2e.operations.failure", { exact: true }),
  });
  await row.getByText("Review and requeue", { exact: true }).click();
  const form = row.locator("form");
  const reason = "Credential-free E2E recovery review completed";
  await form.getByLabel("Audit reason").fill(reason);
  await form.getByLabel(/confirm it is safe to requeue/i).check();
  await form.getByRole("button", { name: "Requeue reviewed failure" }).click();
  await expect(page.getByText("The dead-letter occurrence was requeued and audited."))
    .toBeVisible();

  const deadLettersResponse = await request.get(
    `${apiBaseUrl}/admin/jobs/dead-letters?include_requeued=true&page_size=100`,
    { headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin) },
  );
  expect(deadLettersResponse.status(), await deadLettersResponse.text()).toBe(200);
  const deadLetters = await deadLettersResponse.json() as {
    items: Array<{
      id: string;
      requeued_at: string | null;
      requeue_reason: string;
    }>;
  };
  expect(deadLetters.items.find((record) => record.id === seededDeadLetterId))
    .toMatchObject({
      requeue_reason: reason,
    });
  expect(
    deadLetters.items.find((record) => record.id === seededDeadLetterId)?.requeued_at,
  ).toBeTruthy();

  const auditResponse = await request.get(
    `${apiBaseUrl}/admin/audit-logs?action=jobs.dead_letter.requeued&page_size=100`,
    { headers: apiAuthHeaders(ADMIN_E2E_ROLES.superAdmin) },
  );
  expect(auditResponse.status(), await auditResponse.text()).toBe(200);
  const audit = await auditResponse.json() as {
    items: Array<{
      action: string;
      event_metadata: {
        dead_letter_record_id?: string;
        reason?: string;
      };
    }>;
  };
  expect(audit.items).toContainEqual(expect.objectContaining({
    action: "jobs.dead_letter.requeued",
    event_metadata: expect.objectContaining({
      dead_letter_record_id: seededDeadLetterId,
      reason,
    }),
  }));
});
