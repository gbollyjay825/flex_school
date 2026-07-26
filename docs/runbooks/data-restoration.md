# Managed data restoration

## Scope

Production business data lives in managed PostgreSQL and private,
versioned object storage. VM disks are not a backup. Target recovery objectives
are a 15-minute RPO and a two-hour RTO.

## PostgreSQL

1. Select a PITR time before the damaging transaction and record its UTC value.
2. Restore into a new isolated database; never overwrite the active database.
3. Apply the expected schema-owner/runtime/worker grants and forced RLS policy.
4. Validate migration history and application startup checks.
5. Compare per-school counts and verify that runtime identities cannot read a
   second tenant.
6. Validate invoice snapshot totals, balances, payment/allocation/refund/
   reversal sums, settlement references, audit continuity, provider webhook
   identities, and outbox/task continuity.
7. Reconcile Paystack events after the restore point before enabling financial
   writes.
8. Obtain two-person approval, repoint the green stack, and run full smoke
   tests before cutover.

## Object storage

Restore only versioned objects whose database references require them. Verify
bucket privacy, object checksum, content type, malware-scan state, encryption,
and tenant ownership. Never make receipts, statements, invoices, or import
files public to simplify recovery.

The worker credential must retain version-aware least-privilege access for
normal retention and recovery: list bucket versions and read/delete the exact
FlexSchools object versions. Test this with a dedicated non-production object;
do not probe by deleting a production document.

Run and document a production-equivalent restore drill at least quarterly and
before the first public launch.
