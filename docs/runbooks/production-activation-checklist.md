# Production activation checklist

This checklist separates completed, credential-free release work from the
operator-owned steps that require live infrastructure, provider accounts, or
production secrets. Missing credentials do not justify mock providers,
placeholder secrets, disabled checks, or a partial production cutover.

The repository can be built, tested, scanned, migrated against disposable
PostgreSQL, and packaged without these values. Production activation begins
only after every item below has real evidence for the exact release SHA.

## Handoff rules

- Transfer secrets through the production secret manager or directly into the
  root-owned files under `/etc/flexschools`; never send them in chat, tickets,
  shell history, CI logs, or Git.
- `/etc/flexschools/*.env` must be regular, non-symlink files owned by root with
  mode `0600`. The signed UAT files may use mode `0400` or `0600`.
- Keep the schema-owner database URL only in
  `/etc/flexschools/migration.env`. It must never enter a long-running API,
  worker, Beat, portal, or admin container.
- Portal and admin Auth0 client credentials and session secrets must be
  distinct. Provider and database credentials must be production credentials,
  not examples, sandbox substitutions, or values shared with another service.
- Record only secret references, provider account identifiers, timestamps, and
  verification evidence in the release record. Never record secret values.

## Infrastructure and edge

- [ ] Install and verify Docker Engine, Compose v2, and GitHub CLI on the VM.
- [ ] Authorize the VM to pull the three exact digest-pinned GHCR images and to
      verify their GitHub attestations.
- [ ] Point `flexschools.ng`, `admin.flexschools.ng`, and
      `api.flexschools.ng` at `146.190.76.23`.
- [ ] Issue one valid TLS certificate covering all three names with at least
      30 days remaining.
- [ ] Confirm the API container is reachable only through the host's
      loopback-published port and Nginx; record the private Docker bridge
      CIDR(s) in `FLEXSCHOOLS_TRUSTED_PROXY_CIDRS`.
- [ ] Preserve `/var/www/flexschools/releases/20260718100126` and the current
      Nginx upstream as the rollback target for at least 24 hours after cutover.

Acceptance:

- `deploy/scripts/preflight-vm.sh` passes without exclusions.
- `nginx -t` passes before and after rendering the candidate configuration.
- Nginx overwrites `X-Forwarded-For` with its observed client address, and the
  URI-free log-canary deployment tests pass for payment-link and Meta
  verification secrets.
- Image references use `ghcr.io/...@sha256:<64 hex characters>` and their
  attestations bind them to the exact 40-character release SHA.

## Auth0

The identity owner supplies:

- [ ] Production tenant domain, API audience, issuer, and issuer-origin
      `/.well-known/jwks.json` URL.
- [ ] Separate regular-web-app client IDs and client secrets for the portal and
      platform admin.
- [ ] Separate 32-byte-or-longer portal and admin session secrets.
- [ ] Exact callback, logout, and allowed-web-origin configuration for
      `https://flexschools.ng` and `https://admin.flexschools.ng`.
- [ ] MFA policy and production test identities for support admin, school
      admin, staff, and parent journeys.
- [ ] Bootstrap super-admin Auth0 subject, email, and full name.
- [ ] Short-lived authenticated smoke material created specifically for the
      release window and revoked after verification.

Acceptance:

- Only RS256 tokens with the exact issuer and audience are accepted.
- Suspended users and revoked memberships lose access on the next request.
- Portal and admin callbacks reject non-allowlisted return paths.
- Candidate-loopback and public authenticated smoke tests pass for the exact
  release SHA.

## Managed PostgreSQL 17

The database owner supplies:

- [ ] Identity-verified TLS database URLs for distinct `flexschools_owner`,
      `flexschools_api`, and `flexschools_worker` login roles. Each quoted URL
      must contain exactly one `sslmode=verify-full` and one `sslrootcert`
      pointing to an existing readable absolute trusted-CA file available in
      both the operator and container environments.
- [ ] Network rules limiting database access to approved application and
      operator sources.
- [ ] PITR configuration meeting the 15-minute RPO and two-hour RTO.
- [ ] A successful restore-drill reference and a fresh pre-migration backup/PITR
      reference.

Acceptance:

- API and worker roles are distinct, `NOINHERIT`, `NOBYPASSRLS`, hold no role
      memberships in either direction, own no database objects, cannot create
      objects in the public schema, and have no unrestricted `DELETE`
      privilege.
- `sslmode=require`, `sslmode=disable`, duplicate TLS parameters, substring
  lookalikes, missing CA files, and relative CA paths are rejected before any
  release container starts.
- `configure_database_roles` installs only the reviewed grants and protected
  security-definer functions.
- Fresh migrations, RBAC bootstrap, tenant RLS tests, append-only tests, and
  final-super-admin concurrency tests pass on PostgreSQL 17.
- `migrate --plan` matches the reviewed release artifact before the one
  controlled migration job runs.

## Managed Redis

The infrastructure owner supplies:

- [ ] A private TLS Redis URL and authentication material for the production
      namespace.
- [ ] Capacity, eviction, persistence, and availability settings appropriate
      for Celery broker/result use.

Acceptance:

- API readiness, worker/Beat startup, queue round-trip, retry, and dead-letter
  probes pass.
- Broker restart testing shows source work is retained by the transactional
  outbox and duplicate delivery remains harmless.

## Private object storage and malware scanning

The storage owner supplies:

- [ ] Private S3-compatible endpoint, region, bucket, access key, and secret
      key.
- [ ] Bucket versioning and server-side encryption (`AES256`) enabled.
- [ ] Least-privileged worker permissions including version-aware read and
      deletion for FlexSchools-owned objects.
- [ ] Private ClamAV host, port, and network access from the worker.

Acceptance:

- Public access is disabled and signed/private retrieval works only through an
  authorized Django request.
- Upload size/type/checksum controls, malware-positive rejection, clean receipt
  review, PDF generation, export retention, version-aware cleanup, and restore
  checks pass.

## Paystack

The payments owner supplies:

- [ ] Live secret key and the registered callback
      `https://flexschools.ng/payments/callback`.
- [ ] Signed webhook configuration targeting the production API.
- [ ] A provider-verified, dedicated non-customer subaccount for the controlled
      low-value release smoke test.
- [ ] A sandbox account for staging journeys.

Acceptance:

- Checkout amount and invoice identity are derived only from current server
  state.
- Signed duplicate and out-of-order webhooks do not duplicate payments.
- Reconciliation, refund/reversal, allocation concurrency, receipt, and
  provider-derived settlement journeys pass.
- The controlled production payment is capped, explicitly authorized, and
  reconciles through a signed provider event before release acceptance.

## Resend

The communications owner supplies:

- [ ] Live API key, webhook signing secret, and verified
      `billing@flexschools.ng` sender/domain.
- [ ] A sandbox/test path for staging delivery confirmation.

Acceptance:

- Approved templates, server-calculated audience snapshots, delivery attempts,
  suppression, retry, cancellation, and signed webhook status updates pass.
- The UI never reports delivery before a provider-confirmed result is
  persisted.

## Meta WhatsApp Cloud API

The communications owner supplies:

- [ ] Production access token, phone-number ID, app secret, verify token, and
      approved message templates.
- [ ] Registered production callback and staging verification path.

Acceptance:

- Webhook verification and signature validation pass.
- Approved-template send, delivery update, suppression, retry, and provider
  failure journeys pass.
- Unsupported SMS and in-app channels remain rejected.

## Google Vision

The provider owner supplies:

- [ ] A least-privileged service-account JSON credential delivered as one
      secret value, with Vision API access and restricted project controls.

Acceptance:

- A clean synthetic receipt produces an OCR suggestion.
- OCR output never changes invoice, payment, allocation, or settlement state
  without explicit authorized human confirmation.
- Provider failure leaves the private receipt reviewable and the financial
  ledger unchanged.

## Monitoring and operational evidence

The operations owner supplies:

- [ ] A high-entropy metrics token, private metrics ingestion, dashboard URL,
      and alert-policy references.
- [ ] Tested alerts for readiness, 5xx rate, latency, queue lag, dead letters,
      webhooks, reconciliation drift, database saturation, disk, certificates,
      and backups.
- [ ] Independent security-review reference with zero unresolved critical or
      high findings.
- [ ] Raw G3 performance artifacts, a complete 24-hour staging soak, and signed
      UAT bound to the exact release SHA.

Acceptance:

- `deploy/scripts/verify-backup-evidence.py`,
  `deploy/scripts/verify-uat-approval.py`, and
  `deploy/scripts/verify-uat-signature.sh` all pass on root-owned evidence.
- API and mobile performance targets pass with no skipped blocking scenario.
- Alerts are deliberately fired and routed before approval.

## FlexFees

FlexFees needs no credential in this release. The only allowed destination is
exactly `https://flexfees.lsq.app/`.

Acceptance:

- The URL has an empty query string and contains no student, guardian, invoice,
  amount, school, phone, token, or other PII.
- FlexSchools records only the outbound handoff event.
- The disclosure and `rel="noopener noreferrer"` behavior pass browser tests.
- The handoff does not mutate any invoice, payment, allocation, settlement, or
  lending state.

## Activation sequence

1. Complete the handoff above and install the root-owned environment/evidence
   files using the templates in `deploy/`.
2. Publish the exact-SHA images only after CI, security scans, SBOM generation,
   and provenance attestations pass.
3. Run `deploy/scripts/preflight-vm.sh` and
   `deploy/scripts/validate-release-env.sh`.
4. Complete provider sandbox qualification, PostgreSQL restore evidence, the
   G3 performance run, the 24-hour staging soak, independent security review,
   and signed UAT.
5. Run `manage.py check_providers --probe` with the live activation inventory.
   The admin provider view is intentionally configuration-only and must never
   be used as evidence of reachability.
6. Run `deploy/scripts/deploy-release.sh` for the green stack. Do not bypass any
   failed check.
7. Keep automatic rollback armed through the 60-minute production monitoring
   window and retain the prior stack for at least 24 hours.

Production is activated only when the deployment script reports the exact
release SHA live after the required monitoring window. Before that point the
release is a prepared candidate, not a live provider-qualified deployment.
