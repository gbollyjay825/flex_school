# Communications integration contract

The communications app sends only approved email and WhatsApp templates. Audience
membership is calculated from tenant-owned Academics and Billing rows. API callers
cannot supply recipient addresses or recipient lists. Every message job stores an
immutable recipient snapshot before it can be scheduled.

## Django registration

Register the app after Billing and Jobs so its exact-topic outbox handlers load:

```python
INSTALLED_APPS = [
    # ...
    "apps.jobs",
    "apps.academics",
    "apps.billing",
    "apps.communications",
]
```

Include its routes once, before the API catch-all:

```python
path("api/v1/", include("apps.communications.urls")),
```

Add the dedicated provider callback throttle. The webhook views intentionally
use only this scope so ordinary anonymous-user limits cannot throttle a large
invoice run:

```python
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["webhooks"] = "6000/min"
```

The existing `school.messaging.read` and `school.messaging.manage` permissions
protect every tenant API. Webhook routes are anonymous but accept content only
after raw-body signature verification.

## Live provider configuration

```text
FLEXSCHOOLS_PROVIDER_MODE=live
FLEXSCHOOLS_RESEND_API_KEY=...
FLEXSCHOOLS_RESEND_WEBHOOK_SECRET=whsec_...
FLEXSCHOOLS_RESEND_FROM_EMAIL=...
FLEXSCHOOLS_RESEND_BASE_URL=https://api.resend.com
FLEXSCHOOLS_META_ACCESS_TOKEN=...
FLEXSCHOOLS_META_PHONE_NUMBER_ID=...
FLEXSCHOOLS_META_APP_SECRET=...
FLEXSCHOOLS_META_VERIFY_TOKEN=...
FLEXSCHOOLS_META_GRAPH_VERSION=v23.0
FLEXSCHOOLS_META_GRAPH_BASE_URL=https://graph.facebook.com
```

Configure provider callbacks to:

```text
https://api.flexschools.ng/api/v1/webhooks/resend
https://api.flexschools.ng/api/v1/webhooks/meta
```

Resend uses its Svix ID, timestamp, and signature headers. Meta uses
`X-Hub-Signature-256` HMAC-SHA256 and the subscription verification token.
Signature verification always covers the exact raw request body.

## Worker and Beat

Workers must consume `communications` and `webhooks` in addition to `default`.
No communications-specific periodic task is required. Scheduled jobs use the
durable Jobs outbox `available_at` timestamp and the existing recovery sweeps:

```python
CELERY_BEAT_SCHEDULE = {
    "jobs-sweep-outbox": {
        "task": "jobs.sweep_outbox",
        "schedule": 15.0,
        "options": {"queue": "operations"},
    },
    "jobs-recover-stale-outbox": {
        "task": "jobs.recover_stale_outbox",
        "schedule": 60.0,
        "options": {"queue": "operations"},
    },
}
```

Example worker queue list:

```text
celery -A flexschools worker -Q default,operations,webhooks,communications,imports,billing,exports,payments,receipts
```

The queue payload contains only tenant and aggregate UUIDs. Recipient names,
addresses, template context, invoice facts, and message bodies stay in the
tenant-protected database.

## Invoice delivery setup

Before issuing invoices, each school must have one approved `invoice_issued`
template for every enabled delivery channel. A missing template creates an
append-only failed Billing delivery event and a non-retryable dead-letter
diagnostic. Retire the active channel template before approving its replacement.

Invoice communication creates only delivery evidence. It never changes issued
invoice snapshots, balances, payment state, financing state, or FlexFees state.

## Operations and rollback

Run before release:

```text
python manage.py migrate --plan
python manage.py migrate
python manage.py check --deploy
python manage.py check_providers --probe
python manage.py spectacular --validate --file openapi.json
python manage.py dispatch_outbox --limit 500
```

Monitor queue age, dead letters, provider webhook lag, failed/suppressed delivery
counts, and callback signature failures. Resend retries reuse a stable provider
idempotency key. Meta transport failures are deliberately marked for audited
manual retry because Meta does not expose an equivalent idempotency key.

The schema is additive. Roll back application traffic and workers to the prior
compatible release without reversing the migration or deleting outbox work.
Queued jobs remain durable. Schema removal may occur only after a later
compatible release has stopped all reads and writes.
