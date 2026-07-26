## Outcome

Describe the persisted or provider-confirmed user outcome.

## Scope

- Epic/story:
- API/permission codes affected:
- Tenant and financial invariants affected:

## Verification

- [ ] Portal lint, typecheck, tests, and production build
- [ ] Admin lint, typecheck, tests, and production build
- [ ] Django Ruff, mypy, deploy check, migrations check, and pytest
- [ ] PostgreSQL migration exercised from a fresh database
- [ ] OpenAPI validates and generated clients have no drift
- [ ] Positive, negative, authorization, validation, conflict, and retry paths
- [ ] Playwright verifies persisted outcomes
- [ ] Axe has no serious or critical findings
- [ ] Secret, dependency, SAST, image, and SBOM gates pass

## Operations and rollback

- Observability/alerts:
- Migration compatibility:
- Rollback or forward-repair notes:

## FlexFees (when applicable)

- [ ] Destination is exactly `https://flexfees.lsq.app/`
- [ ] URL contains no query string, fragment, PII, token, invoice, or amount
- [ ] Handoff disclosure and `noopener noreferrer` are verified
- [ ] Invoice/payment/settlement state is unchanged by handoff
