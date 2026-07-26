import { expect, test } from "@playwright/test";

import {
  publicPaymentToken,
  readPublicInvoice,
} from "./support";

const FLEXFEES_URL = "https://flexfees.lsq.app/";

test("FlexFees disclosure and handoff are exact, private, idempotent, and non-financial", async ({
  page,
  request,
}, testInfo) => {
  const paymentPath = `/pay/${encodeURIComponent(publicPaymentToken)}`;
  await page.goto(paymentPath, { waitUntil: "domcontentloaded" });

  await expect(
    page.getByRole("heading", { name: "INV-GMC-E2E-0001" }),
  ).toBeVisible();
  const handoffLink = page.getByRole("link", { name: "Continue to FlexFees" });
  await expect(handoffLink).toHaveAttribute("href", `${paymentPath}/flexfees`);
  await expect(handoffLink).toHaveAttribute("target", "_blank");
  await expect(handoffLink).toHaveAttribute(
    "rel",
    "nofollow noopener noreferrer",
  );
  await expect(handoffLink).toHaveAttribute(
    "data-external-destination",
    FLEXFEES_URL,
  );
  await expect(page.getByText(/FlexFees is an external provider/i)).toContainText(
    "Application, eligibility, approval, disbursement, repayment, and loan servicing happen on FlexFees",
  );
  await expect(page.getByText(/FlexFees is an external provider/i)).toContainText(
    "FlexSchools does not submit an application for you",
  );

  const before = await readPublicInvoice(request);
  const browserNavigation = await request.get(`${paymentPath}/flexfees`, {
    maxRedirects: 0,
  });
  expect(browserNavigation.status()).toBe(303);
  expect(browserNavigation.headers().location).toBe(FLEXFEES_URL);

  const idempotencyKey = `playwright-${testInfo.project.name}-${Date.now()}`;
  const first = await request.post(`${paymentPath}/flexfees`, {
    headers: { "Idempotency-Key": idempotencyKey },
  });
  expect(first.status()).toBe(201);
  const firstBody = (await first.json()) as { url: string };
  expect(firstBody).toEqual({ url: FLEXFEES_URL });
  const destination = new URL(firstBody.url);
  expect(destination.search).toBe("");
  expect(destination.hash).toBe("");
  expect(destination.username).toBe("");
  expect(destination.password).toBe("");

  const replay = await request.post(`${paymentPath}/flexfees`, {
    headers: { "Idempotency-Key": idempotencyKey },
  });
  expect(replay.status()).toBe(201);
  await expect(replay.json()).resolves.toEqual({ url: FLEXFEES_URL });

  const after = await readPublicInvoice(request);
  expect(after).toMatchObject({
    invoice: {
      amount_due_kobo: (before.invoice as Record<string, unknown>)
        .amount_due_kobo,
      id: (before.invoice as Record<string, unknown>).id,
      state: (before.invoice as Record<string, unknown>).state,
    },
  });
});
