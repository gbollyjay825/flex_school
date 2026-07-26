# FlexSchools API contract

Status: **v1 frozen conventions; Django is the source of truth**

Base path: `/api/v1`

OpenAPI: `/api/v1/openapi.json`

Interactive documentation: `/api/v1/docs`

This document freezes the conventions shared by the school portal, platform
admin, Django API, background workers, and provider integrations. The generated
OpenAPI document is authoritative for endpoint schemas. TypeScript clients are
generated from the reviewed OpenAPI document and are never edited by hand.

## Authentication and authorization

- Auth0 performs authentication and MFA. Browser applications use
  authorization-code flow with PKCE and keep access/refresh tokens in
  encrypted, `HttpOnly`, `Secure`, `SameSite=Lax` server-side sessions.
- Django validates Auth0 access-token signature, issuer, audience, expiry, and
  algorithm. The token establishes identity only.
- Django reloads the user, school status, active membership, roles, and
  permissions for every protected request. Suspension or role revocation
  therefore takes effect on the next request.
- Proxy/middleware redirects are optimistic UX only. Every server-side read and
  mutation is authorized again by the frontend data-access layer and Django.
- Platform and tenant resource identifiers are opaque UUID strings. Possession
  of a UUID never grants access.
- Tenant records carry `school_id`. Application query scoping and forced
  PostgreSQL row-level security both enforce tenant isolation.

## Representation rules

- JSON field names use `snake_case`.
- Identifiers are UUID strings.
- Timestamps are RFC 3339 UTC values.
- Monetary values use integer `amount_kobo` fields and `currency: "NGN"`.
- Collections use stable cursor pagination:

  ```json
  {
    "items": [],
    "next_cursor": null,
    "has_more": false
  }
  ```

- Cursor order always includes a unique tie-breaker. A cursor is opaque and
  must not be parsed or constructed by clients.
- `Content-Type` is `application/json` except for file upload/download
  endpoints and provider webhooks.
- Issued invoices, payments, allocations, refunds, reversals, settlements, and
  audit events are append-only. Corrections create a new domain event.

## Request IDs and errors

Clients may provide `X-Request-ID` containing 1–100 printable, non-control
characters. Django generates a UUID when the value is missing or invalid. Every
response, including errors, carries `X-Request-ID`.

All API errors use this envelope:

```json
{
  "error": {
    "code": "permission_denied",
    "message": "You do not have permission to perform this action.",
    "details": {
      "required_permission": "school.invoices.issue"
    },
    "request_id": "2de4f458-6296-4e10-8548-20a78a633d52"
  }
}
```

Stable status semantics:

| Status | Meaning |
|---|---|
| `400` | Malformed request or unsupported operation |
| `401` | Missing, invalid, or expired authentication |
| `403` | Authenticated but not authorized |
| `404` | Resource absent or intentionally concealed across tenants |
| `409` | State, concurrency, stale preview, or idempotency conflict |
| `422` | Field or business-rule validation failure |
| `429` | Rate limit exceeded |
| `503` | Required dependency unavailable |

Validation details are machine-readable and never contain secrets, provider
credentials, access tokens, or raw exception traces.

## Idempotency and concurrency

- Every financial mutation and every batch-issue/confirmation mutation requires
  `Idempotency-Key`.
- Keys are scoped to the authenticated principal, school, method, and canonical
  route. The server stores a request-body digest and the completed response.
- Reuse with the same digest returns the original response. Reuse with a
  different digest returns `409 idempotency_key_reused`.
- Database constraints and row locks protect allocation, final-super-admin,
  import confirmation, and batch-issue invariants. UI disabling is never a
  concurrency control.

## Core operational endpoints

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| `GET` | `/health/live` | Public | Process liveness only |
| `GET` | `/health/ready` | Public | PostgreSQL, Redis, storage, and required runtime readiness |
| `GET` | `/version` | Public | Release SHA and build metadata, no secrets |
| `GET` | `/openapi.json` | Policy-controlled | Reviewed OpenAPI schema |
| `GET` | `/auth/me` | Auth0 | Current user, active memberships, roles, and permissions |

`GET /auth/me` has this stable response shape:

```json
{
  "user": {
    "id": "b2b75d43-f7bb-4841-816e-5ed20a06d184",
    "email": "owner@example.invalid",
    "full_name": "School Owner",
    "status": "active"
  },
  "platform": {
    "role_codes": [],
    "permission_codes": []
  },
  "memberships": [
    {
      "id": "1a5405ed-8efe-47fd-87dd-5f607a3f60a8",
      "status": "active",
      "school": {
        "id": "b449b666-65ce-4655-92ce-e3826407c644",
        "name": "Greenfield Model College",
        "slug": "greenfield-model-college",
        "status": "active"
      },
      "role_codes": ["school_owner"],
      "permission_codes": ["school.profile.read"]
    }
  ]
}
```

Only active assignments contribute role or permission codes. Membership records
remain visible to the current user for tenant-selection UX, but a non-active
membership has empty `role_codes` and `permission_codes`. Clients must not infer
authorization from a role name; permission codes are hints for UI and Django
remains authoritative on every operation.

## Identity, schools, and RBAC

The platform API supports user invitations and lifecycle, school creation and
onboarding, school activation/suspension/reactivation, membership lifecycle,
the read-only system role/permission catalog, assignments/revocations with a
reason, and immutable audit search/export.

Stable states:

- User: `invited`, `active`, `suspended`
- School: `draft`, `onboarding`, `active`, `suspended`
- Membership: `invited`, `active`, `suspended`, `revoked`

System role codes are stable identifiers:

| Role | Scope | Baseline |
|---|---|---|
| `platform_super_admin` | platform | Full platform administration |
| `support_admin` | platform | Read-only support visibility |
| `school_owner` | school | Full tenant administration |
| `school_admin` | school | Daily tenant administration |
| `bursar` | school | Billing and collection operations |
| `accountant` | school | Finance, reconciliation, audit |
| `teacher` | school | Relationship-filtered academic access |
| `parent` | school | Linked-child and finance access |

Role definitions are runtime read-only. Assignment and revocation records are
append-only. Revoking the final active platform super administrator is rejected
atomically.

## Academic resources

Academic years, terms, classes/year groups, students, guardians, relationships,
and annual enrolments are tenant scoped. Referenced records are archived rather
than deleted.

CSV imports follow a two-phase protocol:

1. Upload creates an immutable source object and asynchronous preview job.
2. Preview returns normalization, duplicate candidates, and row errors.
3. Confirmation requires `Idempotency-Key` and the preview version.
4. Confirmation persists all valid rows atomically or none.
5. A stale preview returns `409`.

Student numbers are unique within a school. Guardians are matched only on exact
normalized email or E.164 phone.

## Billing and documents

Fee schedules are versioned drafts. Publication freezes the version. Invoices
store immutable recipient and fee snapshots. Batch issue uses a snapshotted
recipient set, an idempotency key, and asynchronous progress with partial
failure export.

Invoice states are `draft`, `issued`, `part_paid`, `paid`, `overdue`, `void`,
and `delivery_failed`. Adjustments, voids, delivery retries, receipts, and
statements create history rather than rewriting issued facts. Server-generated
PDFs render from stored snapshots, are private, and have stable checksums.

Public payment links use opaque, revocable, expiring tokens. The public response
contains only fields required to identify and pay the intended invoice.

## Payments and settlement

Paystack initialization derives invoice identity and amount from the database.
Browser-supplied identity or amount is never authoritative. Signed webhooks are
stored before processing; provider event IDs, transaction references, and
idempotent projections make duplicate or out-of-order delivery harmless.

Payments, allocations, refunds, reversals, and provider-derived settlements are
append-only. Concurrent allocation may neither overpay an invoice nor allocate
more than the payment's unallocated balance.

Receipt uploads are private and validated for size, type, checksum, and malware.
Google Vision OCR creates review suggestions only. A human confirmation is
required before reconciliation, and OCR never changes a financial balance.

## Messaging

Approved templates, server-calculated audiences, recipient snapshots,
scheduling, cancellation, delivery attempts, suppression, and retry are
persisted. Resend email and Meta WhatsApp delivery events are accepted only
through verified provider webhooks. Unsupported SMS or in-app channels are
rejected; they are never simulated.

## FlexFees handoff

FlexSchools does not create or manage a loan application. For a live,
outstanding public invoice:

```http
POST /api/v1/public/payment-links/{token}/flexfees-handoffs
Idempotency-Key: <opaque client-generated value>
```

Successful response:

```json
{
  "url": "https://flexfees.lsq.app/"
}
```

Contract invariants:

- The returned URL is exactly `https://flexfees.lsq.app/`; it has no query
  string or fragment.
- No student, guardian, invoice, amount, phone, token, or school value appears
  in the URL.
- The recorded event contains only the internal opaque event/invoice/school
  references, timestamp, request ID, actor context, and destination origin
  needed for audit. It is not a loan application.
- The event cannot represent application, eligibility, approval, disbursement,
  repayment, a financing plan, or settlement.
- Handoff does not change invoice status, invoice balance, payment state, or
  settlement state.
- Application, eligibility, approval, and servicing occur on FlexFees and are
  subject to FlexFees terms.

Direct lender API integration is a separate future versioned epic requiring
provider documentation, explicit consent and data-sharing design, credentials,
sandbox certification, security review, and legal approval.

## Provider webhooks

Webhook endpoints verify signatures against the raw request bytes before JSON
parsing. They store the provider event ID and receipt timestamp transactionally,
respond quickly, and dispatch processing through the durable outbox. Duplicate
events return success after lookup. Failed processing remains observable and
replayable without bypassing signature or idempotency controls.

## Compatibility

- Additive response fields are non-breaking; clients ignore unknown fields.
- Removing/renaming fields, changing meaning, changing permission codes, or
  changing state transitions requires a new API version.
- Database migrations are forward compatible for at least two production
  releases before schema contraction.
