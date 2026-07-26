# G3 performance gate

## Purpose and pass criteria

This is a blocking release gate, not an exploratory benchmark. The exact
criteria are:

| Workload | Required result |
|---|---:|
| Authenticated API reads | p95 ≤ 500 ms |
| Authenticated API writes | p95 ≤ 1,000 ms |
| Combined API errors | < 1% |
| Concurrent staff identities | ≥ 100 |
| Mobile portal dashboard | LCP p75 ≤ 2,500 ms |
| Invoice issuance | exactly 5,000 invoices in ≤ 600 seconds |
| Invoice duplicates | 0 |

The release owner must preserve raw, release-bound evidence from all three
harnesses. Numeric values copied without immutable evidence references do not
satisfy the gate.

## Disposable staging preconditions

Do not run a performance harness until all of these statements are true:

1. The deployed portal, API, worker, and Beat images are the exact immutable
   release SHA under review.
2. Staging uses the production topology and representative service sizing:
   PostgreSQL, Redis, object storage, Nginx, Django/Gunicorn, Celery queues,
   standalone portal, and provider sandboxes.
3. The database, Redis namespace, object prefix, school, Auth0 applications,
   and provider sandbox data can be destroyed after the run.
4. All users, students, guardians, contacts, invoices, and messages are
   synthetic. No production PII, credentials, cookies, payment tokens, or
   provider live keys are present.
5. Monitoring is active for API latency/5xx, PostgreSQL saturation, Redis,
   queue age, worker failures, dead letters, and host resources.
6. No migrations, imports, deployments, backup jobs, or unrelated load tests
   overlap the measurement window.
7. The runner clock is synchronized, has the pinned repository dependencies
   installed, and has the pinned Playwright Chromium browser available.

The scripts reject the production hostnames, non-HTTPS remote targets, an
unrecognized staging hostname, insecure private files, and a missing explicit
disposable-environment acknowledgement. These checks are guardrails; the
release operator remains responsible for verifying isolation.

## Prepare the API workload

Create at least 100 distinct active Auth0 staging staff accounts. Give each an
active membership in the disposable school and only the permissions needed for
the selected read and write routes. Obtain a separate access token for each
identity. Reusing one staff member or one token does not satisfy the concurrency
criterion.

The default documented workload reads the real school dashboard and creates
real draft invoice batches. It therefore exercises authentication, tenant
selection, RBAC, database reads/writes, idempotency, and audit recording.
Provision a published fee schedule for the body template. The database will be
discarded after the gate, so application-level cleanup is neither required nor
appropriate.

Place the credential array and body template outside the repository. Make the
credential file `0600`. Run `performance/api_load.py` as shown in
[`performance/README.md`](../../performance/README.md). It executes synchronized
waves at the configured concurrency, uses a unique `Idempotency-Key` and request
ID per mutation, and treats transport errors or unexpected HTTP statuses as
errors. Read and write p95 values use nearest-rank calculation over all
requests, including failed request latency.

Exit code `0` means every threshold passed, `1` means measurements completed
but a threshold failed, and `2` means configuration or execution was invalid.
Any nonzero result blocks release.

## Measure authenticated mobile LCP

Create a fresh Playwright storage-state file using the normal Auth0 staging
login, callback, secure session, and tenant-selection flow. Verify that opening
`/portal` with that state renders the data-backed dashboard rather than a
login, configuration, forbidden, or error page.

`performance/mobile_lcp.mjs` uses a Pixel 7 browser profile, blocks service
workers, applies 150 ms network latency, 1.6 Mbps download, 750 Kbps upload, and
4× CPU slowdown. It discards warmups and requires at least 20 independent
measured browser contexts. The p75 is nearest-rank. A redirect to another
origin, HTTP failure, missing LCP entry, or p75 above 2,500 ms blocks release.

Run from a quiet, wired runner in the same region used for every release.
Changing the runner location or throttle profile invalidates comparisons and
requires a new baseline review.

## Issue and verify 5,000 invoices

Use a separate dedicated school or confirm that the selected disposable school
has zero invoices. It must have exactly 5,000 unique, active, eligible synthetic
students and one published fee schedule applicable to all of them. Ensure the
billing queue has live workers and outbox dispatch is healthy before starting.

`performance/invoice_batch_5000.py` first proves the school has no invoices.
It creates and previews a real batch for exactly the supplied 5,000 UUIDs. The
600-second timer starts immediately before the issue request and stops only
when the batch reaches a terminal status. A pass requires `completed`, all
batch counters at 5,000 issued and zero failed, and elapsed time at most 600
seconds.

After completion, the harness traverses the complete cursor-paginated invoice
collection. Because the school was empty at preflight, it can prove that the
run produced exactly 5,000 invoices. It compares the full student set and
checks uniqueness of invoice IDs, invoice numbers, and student IDs. A timeout,
partial failure, counter mismatch, missing/unexpected student, or any duplicate
blocks release.

Do not rerun the batch harness against the same school. Invoice records are
append-only and the preflight will reject the school. Reset the disposable
database or provision a fresh school.

## Archive and bind evidence

Each artifact is created once with mode `0600`, includes the release SHA and
staging origin, and refuses overwrite. Copy the artifacts to immutable,
access-controlled release evidence storage. Record durable object-version URIs
or CI artifact URLs.

Run `performance/verify_results.py` with the three local artifacts and their
three immutable references. The verifier independently rechecks all thresholds,
unique-staff count, sample count, exact recipient coverage, and release SHA. It
emits a `performance` object for the UAT document.

Merge that object into the UAT approval before the approval is signed. The
production verifier rejects:

- concurrency below 100;
- read p95 above 500 ms;
- write p95 above 1,000 ms;
- error rate equal to or above 1%;
- fewer than 20 LCP samples or LCP p75 above 2,500 ms;
- an invoice count other than exactly 5,000;
- batch duration above 600 seconds;
- any duplicate; or
- any empty evidence reference.

The boundary values are inclusive except for error rate, which is strictly
below 1%. The example UAT values illustrate the schema; they are not evidence.

## Teardown and incident handling

After artifacts, dashboards, and relevant logs are retained:

1. revoke the 100 Auth0 test sessions and credentials;
2. destroy the disposable school/database, Redis namespace, and object prefix;
3. remove local credential, storage-state, student-ID, and body-template files
   using the organization’s secure workstation procedure;
4. preserve evidence and observability links according to release retention
   policy; and
5. open a tracked performance defect for every failed threshold or invariant.

Do not tune the evidence, remove slow samples, rerun only failed requests, or
approve an exception in the JSON. A failed G3 gate requires remediation and a
complete new run on the same release candidate or a new release SHA.
