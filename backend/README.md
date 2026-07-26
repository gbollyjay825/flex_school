# FlexSchools Django API

The backend is a Python 3.12, Django 5.2 LTS and Django REST Framework service. It owns platform
identity, schools, memberships, tenant RBAC, immutable audit history, request idempotency, health,
OpenAPI, and the database security boundary. Auth0 establishes identity and MFA; every request reloads
user, school, membership, role, and permission state from PostgreSQL.

Public contract conventions are frozen in `../contracts/flexschools-api.md`.

## Runtime entrypoints

- Django settings: `flexschools.settings.production`
- WSGI: `flexschools.wsgi:application`
- ASGI: `flexschools.asgi:application`
- Celery app: `celery -A flexschools`
- HTTP listen address: `0.0.0.0:8000`
- Liveness: `/api/v1/health/live`
- Readiness: `/api/v1/health/ready`
- Version: `/api/v1/version`
- OpenAPI: `/api/v1/openapi.json`
- Protected Prometheus metrics: `/metrics`

The same image runs Gunicorn, Celery worker, Celery Beat, and controlled migration commands. The
default container process is Gunicorn. Worker and Beat commands are supplied by deployment manifests.
Gunicorn uses `flexschools.gunicorn`, which safely initializes `PROMETHEUS_MULTIPROC_DIR`, aggregates
all worker metric shards at scrape time, and marks dead workers so stale gauge series are removed.
Production database URLs are parsed structurally and must use exactly one
`sslmode=verify-full` plus one readable absolute `sslrootcert` CA path.
The single Nginx hop overwrites `X-Forwarded-For`; audit source addresses trust
that header only when Gunicorn's direct peer is inside the explicitly
configured `FLEXSCHOOLS_TRUSTED_PROXY_CIDRS`.

## Deterministic dependencies

`requirements.lock` contains the complete hashed production graph. `requirements-dev.lock` adds the
complete hashed test/type/lint graph. Both are generated under Python 3.12 with:

```bash
pip-compile pyproject.toml --generate-hashes --strip-extras --allow-unsafe \
  --resolver=backtracking \
  --output-file requirements.lock
pip-compile pyproject.toml --extra dev --generate-hashes --strip-extras --allow-unsafe \
  --resolver=backtracking \
  --output-file requirements-dev.lock
```

Install with hash verification:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.lock
```

The Docker build consumes only `requirements.lock` with `--require-hashes`.
Its native PDF/font libraries resolve from the dated Debian snapshot declared
in `Dockerfile`; updating that snapshot is an explicit reviewed change and the
resulting image must still pass the release vulnerability scan.

## Local stack

Copy `.env.example` to `.env`, configure an Auth0 development tenant, then run:

```bash
docker compose up --build
```

The compose stack starts PostgreSQL 17, Redis, a one-shot migration/bootstrap service, Django,
Celery worker, and Celery Beat. It does not enable test authentication or a mock provider.

For a host-run development server:

```bash
export DJANGO_SETTINGS_MODULE=flexschools.settings.local
python manage.py migrate
python manage.py bootstrap_rbac
python manage.py runserver 0.0.0.0:8000
```

Bootstrap the first Auth0-linked administrator once. Supply values through the process environment,
not command-line arguments or shell history:

```bash
export FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL=admin@your-domain.invalid
export FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT='auth0|redacted'
export FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME='Platform Administrator'
python manage.py bootstrap_rbac --with-admin
unset FLEXSCHOOLS_BOOTSTRAP_ADMIN_EMAIL
unset FLEXSCHOOLS_BOOTSTRAP_ADMIN_AUTH0_SUBJECT
unset FLEXSCHOOLS_BOOTSTRAP_ADMIN_FULL_NAME
```

The command is idempotent and never creates or stores a password.

## Authentication and authorization

Only Auth0 RS256 tokens are accepted. Django verifies signature, issuer, audience, expiry, issued-at,
and algorithm. A verified email can bind an invited record to its Auth0 subject exactly once.
Suspended users are rejected on the next request. The test-only subject header is disabled by default
and production settings refuse to start if it is enabled.

`GET /api/v1/auth/me` returns the exact nested user/platform/membership shape in the frozen contract.
Role names are display hints; stable permission codes remain authoritative. Non-active membership or
school state removes school permissions immediately without deleting history.

Invitation creation and resend requests are durable database records. Delivery requests remain
observable as `queued` until the jobs/provider layer claims them; no API response claims provider
delivery before a provider result is persisted.

## PostgreSQL row-level security

The security migration enables and forces RLS for every current tenant table. Policies use
transaction-local `flexschools.user_id`, `flexschools.school_id`, and
`flexschools.platform_access` settings established only by authenticated, authorized application
paths. Application query scoping remains mandatory; RLS is the second boundary.

Use three managed-database identities:

1. `flexschools_owner`: migration-only login/schema owner used only by controlled migration jobs.
2. `flexschools_api`: NOINHERIT application login without `BYPASSRLS`.
3. `flexschools_worker`: NOINHERIT worker login without `BYPASSRLS`.

Provision login roles and credentials through the managed PostgreSQL control plane. Then, while
connected as the schema owner, apply grants without creating or changing passwords:

```bash
python manage.py configure_database_roles \
  --api-role flexschools_api \
  --worker-role flexschools_worker
```

The command rejects a shared API/worker identity and validates that both distinct roles are
`NOSUPERUSER`, `NOINHERIT`, `NOBYPASSRLS`, `NOCREATEROLE`, `NOCREATEDB`, and
`NOREPLICATION`. Runtime roles cannot participate on either side of a role-membership/`SET ROLE`
path, own database objects, or create objects in the public schema. The owner-managed registry
also enforces one runtime kind per database role. The command revokes inherited table defaults
and applies explicit API/worker write matrices, so it must be run after every schema migration. The RBAC
role/permission catalog, role assignments, audit events, and runtime-role registry remain runtime
read-only. Reviewed
`SECURITY DEFINER` functions owned by the schema owner are the only runtime write path for role
assignment creation/revocation and audit insertion; `PUBLIC` cannot execute them. The API function
binds a non-null audit actor to the request user and validates effective permission, role scope,
membership, school state, and target eligibility. The worker cannot assign general roles and can
write only allowlisted system lifecycle audit events backed by a matching terminal source row in
the same school. Worker-supplied audit metadata is discarded and rebuilt from that source state;
duplicate lifecycle audit insertion is rejected.

`DELETE` is revoked globally, then granted only to the API role for draft fee items and unissued
invoice-batch recipient previews, and to the worker role for student-import staging rows.
PostgreSQL RLS and state-aware triggers still reject deletion once those records become immutable.
The API and worker receive only a column-level `UPDATE(revoked_at)` privilege on role assignments
so Django can take a row lock; direct revocation cannot update the required fields and is also
rejected by the runtime mutation guard. A database advisory lock and trigger independently protect
the final active platform super administrator from revocation or suspension.

The tenant GUCs are an application-to-database context boundary, not cryptographic proof of the
Auth0 identity. A principal that steals a runtime database credential or can execute arbitrary SQL
through the application can set custom PostgreSQL GUCs. RLS therefore supplements input
authorization and scoped querysets; it does not make a compromised runtime credential safe. Alert
on direct database logins, rotate exposed credentials immediately, and restrict database network
access to the API/worker hosts.

## Production fail-closed checks

Importing `flexschools.settings.production` fails before serving traffic when any of these are true:

- environment is not `production`;
- database is not PostgreSQL;
- debug, test authentication, wildcard hosts, disabled/mock providers, or filesystem storage is used;
- application, Auth0, Redis, storage, release, or metrics secrets are absent, weak, or placeholders.
- `PROMETHEUS_MULTIPROC_DIR` is missing or is not a safe absolute path.

`python manage.py check --deploy` adds Django and FlexSchools security checks. Readiness verifies
PostgreSQL, Redis, and private object storage in production. Metrics require a separate bearer token
and expose only bounded method, route-pattern, status, latency, and dependency labels—never tenant,
user, invoice, or other PII identifiers.

## Quality gates

```bash
ruff check .
ruff format --check .
mypy apps flexschools
pytest
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py spectacular --validate --file /tmp/flexschools-openapi.yaml
```

CI must additionally run migrations and tenant-security tests on PostgreSQL 17, `check --deploy`,
dependency audit, secret scanning, Semgrep, image scanning, and SBOM generation.

## Operational rules

- UUIDs are opaque; tenant paths still re-authorize every access.
- Financial and batch mutations must use the idempotency service and `Idempotency-Key`.
- Audit events and issued financial facts are append-only.
- API and worker identities never run migrations.
- Production object data belongs in private, versioned object storage, never on the VM.
- The worker object-storage identity must support version-aware retention:
  list bucket versions and read/delete only the application-owned object
  versions (`s3:ListBucketVersions`, `s3:GetObjectVersion`, and
  `s3:DeleteObjectVersion` on an S3-compatible provider).
- Schema contractions wait for two compatible releases; rollback prefers application rollback and
  forward database repair.
