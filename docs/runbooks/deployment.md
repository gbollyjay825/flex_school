# Production deployment

## Preconditions

Deploy only an immutable Git SHA for which all required GitHub checks are green.
The `sha-<12>` tags are discovery labels only. Each of the three production
image references must use the exact scanned
`ghcr.io/...@sha256:<64-hex-digest>`, have a GitHub provenance attestation, and
have no high or critical image findings.

The release operator must have:

- a root-owned `0600` release environment file;
- root-owned `0600` backend, API-database, worker-database, schema-owner
  migration, portal, and admin environment files;
- a root-owned `0400` or `0600` UAT approval matching the full release SHA;
- a root-owned `0400` or `0600` authenticated-smoke configuration containing
  short-lived Auth0 access/session material, the exact Auth0 identities, a
  dedicated non-customer verified Paystack production subaccount, and
  release-bound synthetic tenant identifiers; never use an operational
  school's subaccount because provider references and settlement ownership are
  unique;
- release-bound G3 API, mobile LCP, and 5,000-invoice artifacts referenced by
  that signed UAT approval, produced under the
  [performance gate runbook](g3-performance-gate.md);
- a detached SSH signature over the UAT approval from an identity in the
  production UAT allowed-signers file;
- a verified managed-PostgreSQL backup/PITR reference created immediately
  before migration;
- confirmed DNS and TLS coverage for the portal, admin, and API names.

Never place provider credentials, database URLs, Auth0 secrets, or payment
tokens in the repository, command history, deployment logs, or Next.js public
environment variables. The generated public-payment token remains in its
root-owned `0400`/`0600` file; FlexFees and controlled-payment smoke tools read
that file directly. Secret-bearing payment URLs are sent to curl via stdin and
never appear in child-process arguments.

The database files must name distinct `flexschools_api`,
`flexschools_worker`, and `flexschools_owner` logins. The schema-owner file is
mounted only into the one-shot migration service; it must never be mounted into
API, worker, or Beat.

## Release

1. Run `deploy/scripts/preflight-vm.sh` with the release environment file.
2. Verify the UAT approval and signature. The approval verifier fails closed
   unless every G3 performance metric, monitoring policy/drill, and evidence
   reference passes.
3. Query GitHub and preserve evidence that every required CI and security check
   passed for the exact 40-character release SHA. Then verify each image
   attestation against `gbollyjay825/flex_school`.
4. Pull all images before changing any running service.
5. Render the candidate Nginx file to a release-specific path and run
   `nginx -t` without changing the active site.
6. Run `manage.py check --deploy` in the candidate API image.
7. Run `manage.py migrate --plan`; compare it with the reviewed migration plan.
   Stop if it includes an unreviewed destructive operation.
8. Record the managed backup/PITR reference in the deployment event.
9. Run one schema-owner migration container, apply the reviewed runtime grants
   to `flexschools_api` and `flexschools_worker`, idempotently bootstrap the
   RBAC catalog and first platform admin, and complete read-only authenticated
   probes against every live provider. Provision the isolated release tenant
   through the forced-RLS API database identity only after those probes pass;
   its dedicated non-customer Paystack account is provider-verified, its
   invoices and PDF are immutable, and its public payment token is generated
   inside a root-only release directory. Never run migrations in API startup
   commands.
10. Start API, worker, Beat, portal, and admin on the inactive loopback ports.
11. Verify container health and run the read-only authenticated candidate smoke
    directly through the inactive API, portal, and admin loopback ports using
    the production `Host` and `X-Forwarded-Proto: https` headers. It must verify
    the exact release SHA, readiness, Auth0 identities, exact school/support/
    parent roles, same-tenant and cross-tenant access, parent invoice scope, and
    authenticated portal/admin sessions before public cutover. Preserve its
    root-only evidence.
12. Atomically change the enabled Nginx site symlink, run `nginx -t`, and
    reload Nginx.
13. Run public smoke tests, the FlexFees no-mutation test using the root-owned
    token file, the full post-cutover authentication/RBAC tests, PDF and upload
    tests, a provider-sandbox journey, and the explicitly authorized low-value
    production payment.
14. Keep automatic Nginx rollback armed during a 60-minute elevated monitoring
    window. Recheck all five containers, public portal/admin/API, release SHA,
    dependency readiness, queue lag, dead letters, webhook lag, reconciliation,
    and stuck tasks every minute. Record the deployment as live only after the
    complete window passes.

The production operator runs the guarded workflow as root:

```bash
/opt/flexschools/deploy/scripts/deploy-release.sh \
  /etc/flexschools/release-green.env \
  /etc/flexschools/evidence/uat.json \
  /etc/flexschools/evidence/uat.json.sig \
  release-owner@example.com \
  /etc/flexschools/uat-allowed-signers \
  /etc/flexschools/evidence/backup.json \
  /etc/flexschools/evidence/reviewed-migration-plan.txt \
  /etc/flexschools/evidence/authenticated-smoke.json
```

All evidence files are regular, non-symlink, root-controlled files. The script
halts before migration if the candidate plan differs byte-for-byte from the
reviewed plan or if the managed backup/PITR evidence is over two hours old. If
Nginx validation, public/authenticated smoke, controlled payment, or any
one-minute monitoring sample that fails after cutover restores and reloads the
previous enabled site automatically.

The prior application stack and the static release symlink remain intact for
at least 24 hours. Do not prune their images or release directory during that
window.

## Abort conditions

Abort before cutover on any failed preflight, missing attestation, UAT mismatch,
unexpected migration, backup failure, unhealthy dependency, queue failure, or
synthetic-tenant failure. After cutover, invoke the rollback runbook for
authentication failures, incorrect tenant visibility, payment invariant
failure, sustained elevated 5xx rate, or data corruption.

## Evidence

Retain the release SHA, image digests, attestation verification output,
migration plan, backup reference, raw G3 performance artifacts, UAT approval
hash, exact-SHA GitHub check evidence, Nginx validation output, public,
authenticated, FlexFees, receipt/OCR, messaging and controlled-payment smoke
evidence, including the pre-cutover `candidate-authenticated-smoke.json`, every
60-minute monitoring sample, deployment timestamps, operator identity, and
monitoring links with the deployment event.
