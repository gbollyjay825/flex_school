import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AuditEventDetails } from "./audit-event-details";

describe("AuditEventDetails", () => {
  it("presents every immutable audit field and full nested metadata accessibly", () => {
    const markup = renderToStaticMarkup(
      createElement(AuditEventDetails, {
        event: {
          id: "1ae4e030-7b74-42cb-a78b-dfba27a92c50",
          occurredAt: "2026-07-26T12:34:56Z",
          actorUserId: "e623476f-4444-46ce-82a7-ec2744b12708",
          schoolId: "8df909cf-7068-4667-b690-1ea53929fb03",
          action: "school.suspended",
          resourceType: "school",
          resourceId: "8df909cf-7068-4667-b690-1ea53929fb03",
          outcome: "success",
          sourceIp: "192.0.2.10",
          requestId: "request-verified-1042",
          metadata: {
            reason: "Incident INC-1042",
            immutable_snapshot: { previous_status: "active" },
          },
        },
      }),
    );

    expect(markup).toContain(
      "aria-label=\"View full details for audit event 1ae4e030-7b74-42cb-a78b-dfba27a92c50\"",
    );
    for (const label of [
      "Event ID",
      "Timestamp",
      "Actor user ID",
      "School ID",
      "Action",
      "Outcome",
      "Resource type",
      "Resource ID",
      "Request ID",
      "Source IP",
      "Immutable metadata",
    ]) {
      expect(markup).toContain(label);
    }
    expect(markup).toContain("request-verified-1042");
    expect(markup).toContain("immutable_snapshot");
    expect(markup).toContain("previous_status");
  });
});
