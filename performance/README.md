# G3 staging performance gates

These tools create release-bound JSON evidence for the three blocking G3
performance criteria:

- `api_load.py`: at least 100 unique, concurrent staff identities; read p95 at
  most 500 ms, write p95 at most 1,000 ms, and total error rate strictly below
  1%;
- `mobile_lcp.mjs`: authenticated mobile portal dashboard LCP p75 at most
  2,500 ms over at least 20 measured samples;
- `invoice_batch_5000.py`: exactly 5,000 issued invoices within 600 seconds,
  with exact recipient coverage and zero duplicate IDs, invoice numbers, or
  students;
- `verify_results.py`: revalidates all three artifacts and produces the
  `performance` section that must be merged into the signed UAT approval.

Run the tools from the repository root. They use real staging APIs and real
persisted outcomes; there is no mock or dry-run mode.

## Mandatory safety controls

Every live runner rejects the production FlexSchools hostnames. A remote target
must use HTTPS and have `stage`, `staging`, or `stg` as a hostname label. For a
different staging hostname, set its exact hostname in the comma-separated
`FLEXSCHOOLS_PERF_STAGING_HOST_ALLOWLIST`.

After independently checking that the environment contains only synthetic data
and can be destroyed in full, set:

```bash
export FLEXSCHOOLS_PERF_CONFIRM_DISPOSABLE_STAGING=I_ACKNOWLEDGE_THIS_IS_DISPOSABLE_STAGING
```

Credential, Auth0 storage-state, and student-ID files must be regular,
non-symlink files owned by the current operator with mode `0400` or `0600`.
Evidence files are created with mode `0600` and are never overwritten.

The complete preparation, execution, evidence, and teardown procedure is in
[`docs/runbooks/g3-performance-gate.md`](../docs/runbooks/g3-performance-gate.md).

## API workload inputs

The private credentials file is an array with at least the selected concurrency
count. Each entry represents a different active staff member and uses an opaque
label:

```json
[
  {
    "staff_id": "staff-001",
    "school_id": "00000000-0000-4000-8000-000000000001",
    "access_token": "AUTH0_STAGING_ACCESS_TOKEN"
  }
]
```

All selected `staff_id` values and access tokens must be unique. The body
template is ordinary JSON. String values may use `${staff_id}`, `${school_id}`,
`${iteration}`, `${request_id}`, and `${idempotency_key}`. A useful persisted
write workload is creation of disposable draft invoice batches:

```json
{
  "fee_schedule_id": "STAGING_PUBLISHED_FEE_SCHEDULE_UUID",
  "name": "G3 ${staff_id} ${iteration} ${request_id}",
  "due_date": "2027-01-31",
  "notes": "Disposable G3 API write workload"
}
```

Run:

```bash
python3 -m performance.api_load \
  --base-url https://api.staging.flexschools.ng \
  --release-sha "$RELEASE_SHA" \
  --credentials-file /secure/g3/staff-credentials.json \
  --read-path-template '/api/v1/schools/${school_id}/dashboard' \
  --write-path-template '/api/v1/schools/${school_id}/invoice-batches' \
  --write-body-template-file /secure/g3/write-body.json \
  --concurrency 100 \
  --iterations 5 \
  --output /secure/g3/api-load.json
```

## Mobile dashboard input

Generate a fresh authenticated Playwright storage-state file through the normal
staging Auth0 login and tenant-selection journey. It must identify a real
staging staff membership and must not contain production cookies.

```bash
node performance/mobile_lcp.mjs \
  --base-url https://staging.flexschools.ng \
  --release-sha "$RELEASE_SHA" \
  --storage-state /secure/g3/portal-storage-state.json \
  --path /portal \
  --samples 20 \
  --warmups 2 \
  --output /secure/g3/mobile-lcp.json
```

## Invoice-batch inputs

Use a dedicated school with exactly 5,000 synthetic, eligible students, a
published school-wide fee schedule, and zero existing invoices. The private
credential file is:

```json
{
  "access_token": "AUTH0_STAGING_ACCESS_TOKEN",
  "school_id": "00000000-0000-4000-8000-000000000001",
  "fee_schedule_id": "00000000-0000-4000-8000-000000000002"
}
```

The student file is either an array of exactly 5,000 unique UUIDs or
`{"student_ids": [...]}`.

```bash
python3 -m performance.invoice_batch_5000 \
  --base-url https://api.staging.flexschools.ng \
  --release-sha "$RELEASE_SHA" \
  --credentials-file /secure/g3/batch-credential.json \
  --student-ids-file /secure/g3/student-ids.json \
  --due-date 2027-01-31 \
  --output /secure/g3/invoice-batch.json
```

## UAT evidence section

Archive each raw artifact in immutable release evidence storage, then use those
artifact URIs or CI run references—not local temporary paths—as references:

```bash
python3 -m performance.verify_results \
  --release-sha "$RELEASE_SHA" \
  --api-evidence /secure/g3/api-load.json \
  --api-reference s3://release-evidence/$RELEASE_SHA/api-load.json \
  --mobile-evidence /secure/g3/mobile-lcp.json \
  --mobile-reference s3://release-evidence/$RELEASE_SHA/mobile-lcp.json \
  --batch-evidence /secure/g3/invoice-batch.json \
  --batch-reference s3://release-evidence/$RELEASE_SHA/invoice-batch.json \
  --output /secure/g3/uat-performance-section.json
```

Merge the resulting `performance` object into `deploy/uat-approval.example.json`,
complete the other approvals, and sign only after
`deploy/scripts/verify-uat-approval.py` succeeds.

The `Release evidence tooling` CI job lint-checks, type-checks, and tests these
tools and the signed-UAT verifier. CI does not run live load against staging;
only release operators run the three guarded harnesses after staging is ready.
