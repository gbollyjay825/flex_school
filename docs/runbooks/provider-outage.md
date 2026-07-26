# Provider outage

## Triage

Identify the affected provider, first failed request ID, error class, latency,
HTTP status, webhook lag, retry count, and impacted schools. Confirm the
provider status through its authenticated console or official status channel.
Never paste credentials, message bodies containing personal data, or payment
payloads into incident chat.

## Behaviour by provider

- **Auth0:** preserve existing valid sessions where safe, reject new protected
  requests that cannot be verified, and do not introduce a local-password
  bypass.
- **Paystack:** stop new checkout initialization when readiness fails. Continue
  accepting and durably storing valid signed webhooks. Never mark a payment
  successful from browser state.
- **Resend or Meta:** retain delivery jobs in the outbox with bounded backoff.
  Expose delayed status; do not report delivery success.
- **Google Vision:** keep receipts private and pending review. Staff may enter
  reviewed extracted fields, but no OCR result may affect balances.
- **Object storage:** reject new uploads and PDF generation when durability
  cannot be guaranteed. Do not fall back to VM-local business storage.
- **Redis:** API reads that do not require the broker may continue only if
  operational policy permits. Queue-backed writes must retain source work in
  PostgreSQL and report delayed processing.

## Recovery

Remove any incident-specific dispatch pause, then replay only durable outbox
records through the normal idempotent task path. Start with a bounded sample,
verify provider and domain outcomes, and increase throughput while watching
rate limits and queue age. Reconciliation must compare Paystack state before
closing a payment incident.

Document provider timestamps, customer impact, suppressed/retried counts,
reconciliation evidence, and any credentials rotated during the incident.
