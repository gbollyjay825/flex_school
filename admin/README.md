# FlexSchools Admin

The platform-operator application is a standalone Next.js 16 Node service. It
uses Auth0 for authentication and MFA, then calls Django `/api/v1/auth/me` on
every protected render or mutation so active platform roles and permissions
remain authoritative in Django.

## Local setup

```bash
npm ci
cp .env.example .env.local
npm run dev -- --port 3001
```

Populate every blank Auth0 value with a dedicated **Regular Web Application**
and API configuration. Register:

- callback: `http://localhost:3001/auth/callback`
- logout: `http://localhost:3001`

Use the production equivalents for `https://admin.flexschools.ng`. The
application has no mock adapter or password grant. Login, callback, logout,
rolling sessions and refresh-token handling are provided by the official Auth0
Next.js SDK.

## Security boundary

- Auth0 access and refresh tokens remain inside encrypted, `HttpOnly`,
  `SameSite=Lax` session cookies. `/auth/access-token` is disabled.
- `FLEXSCHOOLS_API_BASE_URL` and credentials are server-only and must never be
  prefixed with `NEXT_PUBLIC_`.
- `src/proxy.ts` only performs optimistic session redirects and refresh
  persistence. `src/lib/auth/session.ts`, every Server Action, and Django
  authorize again.
- Directory filters and opaque cursors are forwarded to Django. The UI neither
  parses cursors nor filters capped client-side datasets.
- Production/staging environment validation rejects missing credentials,
  insecure URLs, public API variables and malformed secrets. Production builds
  therefore require a real credentialed environment.
- System roles are read-only. Every school, user, membership, invitation and
  role mutation is re-authorized in its Server Action and again by Django.
- Material lifecycle and access changes require a reason and explicit
  confirmation. API conflicts (including final-super-admin protection) are
  displayed with the Django request ID.
- Audit CSV downloads are streamed through an authenticated server route; API
  tokens and the internal API origin never reach browser code.

## Operator workflows

- Schools: create, edit, onboard, activate, suspend and reactivate; manage
  memberships and invitation delivery.
- Users: create invited identities, suspend/reactivate accounts, inspect
  memberships, and review active or revoked role assignments.
- Access: inspect the immutable system-role matrix, search server-side for an
  exact identity/scope, then assign or revoke a role with an audit reason.
- Audit: filter by search text, outcome, exact action, actor UUID or school UUID
  and export the same filtered result when authorized.
- Overview: live reporting metrics, onboarding queue, recent audit events and
  the provider configuration inventory. Live reachability remains an explicit
  activation probe.

The school detail contract currently exposes `settlement_readiness` but not the
provider subaccount reference. The UI therefore does not guess
`payment_account_ready`; Django validates the complete prerequisite set during
activation.

## Checks

```bash
npm test
npm run lint
npm run typecheck
npm run build
npm run test:e2e
```

The browser command starts an isolated migrated Django database and the real
admin service. It seeds fixed platform-super-admin and support-admin identities,
then verifies persisted school changes, direct Django outcomes, read-only
authorization boundaries, and desktop/mobile accessibility. The test-only
authentication transport is accepted only for a loopback
`FLEXSCHOOLS_DEPLOYMENT_ENV=test` stack; it still calls Django `/auth/me` and
every API with one of the two fixed subjects. It cannot be enabled in staging or
production.

To run the same non-skippable suite against a disposable staging environment:

```bash
ADMIN_E2E_BASE_URL=https://admin-staging.flexschools.ng \
ADMIN_E2E_API_BASE_URL=https://api-staging.flexschools.ng/api/v1 \
ADMIN_E2E_API_TOKEN=... \
ADMIN_E2E_SUPPORT_API_TOKEN=... \
ADMIN_E2E_SCHOOL_ID=... \
ADMIN_E2E_STORAGE_STATE=/secure/path/admin-storage-state.json \
ADMIN_E2E_SUPPORT_STORAGE_STATE=/secure/path/support-storage-state.json \
FLEXSCHOOLS_E2E_ALLOW_MUTATIONS=1 \
npm run test:e2e:staging
```

External mode requires HTTPS, both authenticated browser states, both API
tokens, a known live school and explicit mutation opt-in. Missing configuration
fails Playwright startup; credentialed tests are never skipped.

For an isolated build test, inject an explicit `FLEXSCHOOLS_DEPLOYMENT_ENV=test`
configuration. Such a build is not a production release. A production image
must be built with `FLEXSCHOOLS_DEPLOYMENT_ENV=production`, HTTPS URLs and live
Auth0/API configuration.
