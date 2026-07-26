# Production rollback

## Application rollback

Use application rollback when the database remains compatible with the prior
release.

1. Freeze further releases and announce an incident.
2. Capture the current release SHA, error window, queue depth, and relevant
   request IDs.
3. Atomically restore the previous Nginx site symlink and run `nginx -t`.
4. Reload Nginx and verify the public portal, admin, API liveness, and version.
5. Restore the previous compatible worker while preserving Redis queues and
   in-flight task identifiers.
6. Keep the failed stack stopped but intact for investigation.
7. Run external smoke tests and monitor for at least 30 minutes.

For an evidence-recorded container release, run:

```bash
/opt/flexschools/deploy/scripts/rollback-release.sh \
  /etc/flexschools/release-green.env \
  /var/lib/flexschools/deployments/<failed-sha>/deployment.json
```

The script refuses to act unless the current enabled Nginx symlink and failed
release SHA match the deployment evidence. It restores the previous site,
validates and reloads Nginx, verifies the public portal, then gracefully stops
the failed API, worker, Beat, portal, and admin containers while preserving
their state and all broker data.

Do not reverse a Django migration automatically. Database changes must remain
compatible for two releases, and repair normally proceeds through a new
forward-only migration.

## Data-integrity rollback

If an invariant has been violated, disable affected financial mutations at the
edge, preserve provider webhooks, and stop consumers that could extend the
damage. Never delete webhook, payment, allocation, settlement, audit, or
outbox records.

Restore the selected PITR point into a new database. Validate row counts,
tenant isolation, invoice balances, payment/allocation sums, settlement totals,
outbox continuity, and the latest provider references. Repoint services only
after two operators approve the validation evidence. Retain the original
database read-only for forensic comparison.

## Completion

Record the reason, operator, previous and restored SHAs, migration state,
customer impact, validation evidence, and follow-up owner. The failed release
cannot be retried until the incident action items and the original failing gate
are resolved.
