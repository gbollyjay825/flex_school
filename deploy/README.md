# FlexSchools production deployment

The production target is the existing FlexSchools VM at `146.190.76.23`.
Application containers bind only to loopback; Nginx is the sole public entry
point. PostgreSQL, Redis, and private object storage are managed services and
must not be replaced with VM-local data stores.

## Release invariants

- Images are built from the reviewed Git SHA and tagged
  `sha-<12-character SHA>` for discovery, then scanned and accompanied by
  provenance/SBOM attestations. Production release files must use the exact
  `ghcr.io/...@sha256:<64-hex-digest>` emitted for each scanned image; mutable
  tags are rejected to prevent a verification-to-pull race.
- The VM verifies exact-SHA CI/security check runs and GitHub attestations
  before pulling an image.
- Shared backend/provider settings live in `/etc/flexschools/backend.env`.
  Database credentials are further split across `/etc/flexschools/api.env`,
  `/etc/flexschools/worker.env`, and `/etc/flexschools/migration.env` for the
  `flexschools_api`, `flexschools_worker`, and `flexschools_owner` identities.
  Portal and admin each have a separate environment file. Every file is owned
  by root with mode `0600`; provider/storage credentials never enter a Next.js
  container, and the schema-owner credential never enters a long-running
  container.
- API, portal, and admin ports bind to `127.0.0.1`.
- Nginx overwrites `X-Forwarded-For` at the only public hop. Its structured
  access logs never include a URI or query string, and route-local error logs
  are discarded for public payment-link and Meta verification targets while
  status/latency/request-ID access events remain available.
- Every service-specific database URL is quoted and contains exactly one
  `sslmode=verify-full` and one readable absolute `sslrootcert`; the validator
  rejects weaker, duplicate, missing, or substring-lookalike parameters.
- Migrations run once through the `migrate` profile after a managed-database
  backup/PITR point is recorded.
- The isolated release-verification tenant is provisioned through that same
  short-lived, root-controlled schema-owner operations service; API and worker
  credentials cannot bootstrap RBAC or write audit rows directly.
- Nginx is tested with `nginx -t` before reload. A failed test or public smoke
  test restores the previous site target.
- The prior stack and the current static release remain available for at least
  24 hours. Schema rollback is never destructive; repairs move forward.

## Files

- `compose.production.yml`: parameterized blue/green runtime
- `release.env.example`: non-secret image, SHA, and loopback port inventory
- `backend.env.example`: shared Django/Celery provider and runtime inventory
- `api.env.example`, `worker.env.example`, `migration.env.example`:
  least-privilege, service-specific database identities
- `portal.env.example`, `admin.env.example`: isolated browser-runtime
  authentication inventories
- `nginx/flexschools-runtime.conf.template`: TLS reverse proxy and rate limits
- `nginx-flexschools.conf`: current static rollback configuration
- `scripts/validate-release-env.sh`: rejects missing, placeholder, mock, or
  unsafe production settings
- `scripts/validate-database-url.py`: parses service database URLs from stdin
  without exposing credentials in process arguments
- `scripts/preflight-vm.sh`: checks Python 3.12+, capacity, DNS, TLS SANs,
  Docker, ports, and the retained rollback release
- `scripts/render-nginx.sh`: renders only validated numeric loopback ports
- `scripts/capture-migration-plan.sh`: captures the exact plan produced by the
  immutable candidate API image
- `scripts/verify-backup-evidence.py`: rejects stale, release-mismatched, or
  non-PITR pre-migration backup evidence
- `scripts/deploy-release.sh`: fail-closed attestation, migration, authenticated
  live-provider probes, isolated provider-backed release-tenant provisioning,
  read-only candidate-loopback Auth0/RBAC verification, blue/green cutover,
  automatic Nginx restoration,
  public/authenticated/FlexFees/controlled-payment smoke, and an armed
  60-minute monitoring window
- `scripts/rollback-release.sh`: evidence-bound atomic Nginx restoration and
  graceful failed-stack stop without reversing migrations or deleting queues
- `scripts/smoke-public.sh`: public landing/admin/API/request-ID/error checks
- `scripts/smoke-flexfees.sh`: exact external URL and no-financial-mutation
  check; accepts only a root-owned token file and streams secret-bearing URLs
  to curl through stdin so the token never enters process arguments
- `scripts/smoke-candidate-authenticated.py`: read-only Auth0 identity, exact
  RBAC, tenant/family isolation, release-version, readiness, and authenticated
  portal/admin checks through candidate loopback ports before Nginx cutover
- `scripts/smoke-authenticated.py`: release-bound Auth0 sessions, tenant RBAC,
  parent scope, PDF, receipt malware/OCR, messaging webhook, provider, and
  queue checks
- `scripts/smoke-controlled-payment.py`: operator-completed, webhook-confirmed,
  capped low-value Paystack payment
- `scripts/monitor-release.py`: one-hour fail-closed service and operational
  signal sampling while Nginx rollback remains armed
- `scripts/verify-github-release-gates.py`: exact-release-SHA CI and security
  check verification and evidence
- `scripts/verify-uat-approval.py`: enforces soak, UAT, security, provider,
  restore, exact G3 performance thresholds/evidence, and controlled-payment
  authorization gates
- `scripts/verify-uat-signature.sh`: binds the UAT approval to an authorized
  SSH signing identity and the exact release SHA
- `backup-evidence.example.json`: schema for the fresh managed-database
  backup/PITR evidence required immediately before migration
- `authenticated-smoke.example.json`: schema for the root-only, release-bound
  Auth0 identities/sessions, verified Paystack subaccount, and exact synthetic
  tenant artifacts used by `provision_release_smoke`
- `monitoring/flexschools-alerts.yml`: required application, queue/provider,
  database, disk, certificate, and backup alert policies

## Blue/green ports

| Stack | Portal | Admin | API |
|---|---:|---:|---:|
| blue | 3110 | 3111 | 3112 |
| green | 3120 | 3121 | 3122 |

Port `8001` is reserved by an unrelated service and must never be used by
FlexSchools.

## Production prerequisites

1. `flexschools.ng`, `admin.flexschools.ng`, and `api.flexschools.ng` resolve to
   `146.190.76.23`.
2. One certificate covers all three names and has at least 30 days remaining.
3. Python 3.12+, Docker Engine with Compose v2, and GitHub CLI attestation
   verification are installed.
4. GHCR authentication permits pulling the three release images.
5. Auth0 production applications/callbacks, Paystack live account/webhooks,
   Resend, Meta WhatsApp, Google Vision, managed PostgreSQL, managed Redis,
   private object storage, and monitoring are configured.
   The private object-storage bucket must have versioning enabled. The worker
   credential must be able to list bucket versions and read/delete the exact
   object versions owned by FlexSchools (the S3-compatible permissions include
   `s3:ListBucketVersions`, `s3:GetObjectVersion`, and
   `s3:DeleteObjectVersion`) so retention jobs can purge expired exports
   without granting public access or bucket-wide administration.
   Release verification uses a dedicated, non-customer Paystack production
   subaccount. Never reuse a school's operational subaccount: provider
   references are unique and settlement must remain isolated from customer
   funds.
6. Managed PostgreSQL PITR meets the 15-minute RPO and two-hour RTO, and the
   referenced restore drill has passed.
7. The release has passed CI, the executable
   [G3 performance gate](../docs/runbooks/g3-performance-gate.md), a 24-hour
   staging soak, UAT, independent security review with zero open high/critical
   findings, and provider sandbox journeys.

## Current VM inventory

Read-only preflight on 2026-07-26 confirmed:

- pinned SSH host/client fingerprints passed;
- host Python 3.14.4 satisfies the Python 3.12+ deployment-tooling gate;
- Nginx is active and `nginx -t` succeeds;
- approximately 21 GiB disk and 7.2 GiB available memory;
- the static rollback points to
  `/var/www/flexschools/releases/20260718100126`;
- an unrelated service owns `127.0.0.1:8001`.

The same preflight also found conditions that deliberately block deployment:

- Docker/Compose and GitHub CLI are not installed on the VM;
- `admin.flexschools.ng` and `api.flexschools.ng` do not resolve;
- the current certificate covers only `flexschools.ng` and
  `www.flexschools.ng`;
- live managed-service/provider credentials and signed UAT evidence have not
  been supplied to the repository (and must never be committed).

`scripts/preflight-vm.sh` will continue to fail until these conditions are
resolved. This prevents the existing public static release from being replaced
by a partially configured system.

Operational procedures live in:

- `../docs/runbooks/production-activation-checklist.md`
- `../docs/runbooks/deployment.md`
- `../docs/runbooks/rollback.md`
- `../docs/runbooks/provider-outage.md`
- `../docs/runbooks/webhook-replay.md`
- `../docs/runbooks/worker-recovery.md`
- `../docs/runbooks/data-restoration.md`
