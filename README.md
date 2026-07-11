# Flex School — frontend demo

High-fidelity frontend implementation of the frozen Flex School V1 handoff.
It contains the public marketing landing page and the Greenfield Model College
school portal in one statically exportable Next.js application.

## Scope

- Public landing page at `/`
- School portal dashboard at `/portal`
- Invoices, fees setup, reconciliation, students, and settlements routes
- Responsive desktop, tablet, and mobile layouts
- Realistic typed demo fixtures and device-local editable state
- No API, database, server actions, payment processing, lending decisioning, or
  production authentication
- Parent mobile app is intentionally outside this repository

## Run locally

```bash
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Quality checks

```bash
npm run typecheck
npm run lint
npm run test:run
npx playwright install chromium # first time only
npm run test:e2e
npm run build
```

`npm run build` creates the portable static site in `out/`.

## Frontend architecture

- Next.js App Router, React, and strict TypeScript
- Tailwind CSS plus scoped CSS modules and shared CSS design tokens
- Radix UI primitives for accessible overlays and controls
- Zustand for portal demo state; editable preferences persist in localStorage
- React Hook Form and Zod for structured wizard/form state
- Vitest, Testing Library, Playwright, and axe for verification

All monetary values are stored as numbers and rendered through the shared
Naira formatter. Satoshi font files are bundled locally to avoid a runtime font
dependency.
