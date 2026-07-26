# Jobs integration contract

The `jobs` app is the durable boundary for background work and live providers. An
outbox row is committed in the same database transaction as its source change.
Celery delivery happens through `transaction.on_commit`; a periodic sweep recovers
work if broker publication fails. Handlers must be idempotent because Celery and
provider webhooks are both at-least-once delivery systems.

## Required Django integration

Add `"apps.jobs"` to `INSTALLED_APPS` after `apps.core`, and include
`path("api/v1/", include("apps.jobs.urls"))` in the root URL configuration.
Add these stable permission catalog entries:

```python
"platform.jobs.manage": "Retry and recover durable background work",
```

`platform.dashboard.read` protects read-only queue, task-run, and dead-letter
diagnostics. `platform.providers.read` protects the configuration-only provider
inventory. It never performs or implies a live reachability probe; production
activation runs `check_providers --probe` explicitly after credentials arrive.
`platform.jobs.manage` protects dead-letter requeue and must not be assigned to
the read-only `support_admin` role.

Configure Celery Beat to run:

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

The worker must import each domain module that registers handlers with
`apps.jobs.registry.job_handler`. Handler registration is exact-topic and rejects
conflicting registrations.

## Database roles and RLS

Migration `0002_postgres_security` forces row-level security on every jobs table.
The API role sees school rows only after the existing tenant middleware sets
`flexschools.school_id`; platform-authorised requests use
`flexschools.platform_access=on`. Unmapped, verified webhook receipts have
`school_id=NULL` and are visible only to platform access and the worker.

The all-tenant worker role is deliberately fixed to the dedicated
`flexschools_worker` login. The worker connection must use that exact role and
the role must remain `NOBYPASSRLS`, `NOINHERIT`. Grant it only `SELECT`,
`INSERT`, and `UPDATE` on runtime tables. Do not grant `DELETE`. API and worker
connections must not use the schema-owner credential.

Webhook source facts, outbox source facts, task identity, and dead-letter
occurrence facts are protected by PostgreSQL triggers. Webhook lifecycle fields
may move to failed or processed. A dead-letter occurrence permits one audited
requeue. Deletes are rejected even for privileged runtime identities.

Known-tenant provider events must pass `school_id` to
`ingest_verified_webhook`. A signed event that cannot yet be mapped may be
inserted with platform context and `school_id=NULL`; it must never be exposed
through a tenant endpoint. Verify the raw provider signature before activating
that privileged ingress path. The jobs admin APIs never expose webhook or outbox
payloads.

## Required live settings

- `FLEXSCHOOLS_PROVIDER_MODE=live`
- `FLEXSCHOOLS_PAYSTACK_SECRET_KEY`
- `FLEXSCHOOLS_RESEND_API_KEY`
- `FLEXSCHOOLS_RESEND_WEBHOOK_SECRET`
- `FLEXSCHOOLS_RESEND_FROM_EMAIL`
- `FLEXSCHOOLS_META_ACCESS_TOKEN`
- `FLEXSCHOOLS_META_PHONE_NUMBER_ID`
- `FLEXSCHOOLS_META_APP_SECRET`
- `FLEXSCHOOLS_META_VERIFY_TOKEN`
- `FLEXSCHOOLS_META_GRAPH_VERSION`
- `FLEXSCHOOLS_STORAGE_ACCESS_KEY`
- `FLEXSCHOOLS_STORAGE_SECRET_KEY`
- `FLEXSCHOOLS_STORAGE_BUCKET`
- `FLEXSCHOOLS_STORAGE_ENDPOINT_URL`
- `FLEXSCHOOLS_STORAGE_REGION`
- `FLEXSCHOOLS_GOOGLE_VISION_SERVICE_ACCOUNT_JSON`

Production checks reject disabled providers, non-live Paystack keys, unofficial
provider origins, non-S3 storage, or Google Vision API-key authentication. Run
`manage.py check_providers --probe` during deployment to perform read-only
credential probes. No mock provider implementation exists in this app.

## Financial retry rule

Transaction initialization uses a caller-supplied stable Paystack reference.
Refund initiation treats any unconfirmed HTTP/network outcome as
`paystack_refund_outcome_unknown` and does not automatically retry. BE-5 must
reconcile by transaction/refund records and provider events before deciding
whether another refund request is safe. Settlement and settlement-transaction
methods return provider data and pagination without deriving or mutating
settlement amounts.

## Release commands

Run the following before starting workers:

```text
python manage.py migrate --plan
python manage.py migrate
python manage.py check --deploy
python manage.py check_providers --probe
python manage.py dispatch_outbox --limit 500
```

Queue health is available at `/api/v1/admin/jobs/metrics`; readiness is available
at `/api/v1/admin/providers/readiness`.
