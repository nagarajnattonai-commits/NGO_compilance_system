# Setu — NGO Compliance Management

Setu is a working MVP derived from the three approved documents in `Development Documents`. It focuses on the operational core the requirements identify: organization profile → obligation → deadline → owner/task → evidence → review → completion → audit trail.

## Included

- Multi-organization portfolio dashboard and organization switcher
- Guided organization onboarding with duplicate checks and rule-driven compliance-plan generation
- Compliance register with search, status filters and detailed lifecycle drawer
- Server-validated compliance state transitions, reopening reasons and filing acknowledgement capture
- Task creation, assignment, compliance linking and completion updates
- Statutory deadline calendar
- Version-aware evidence/document library with immutable version-history records
- Notifications, portfolio reporting and recent audit activity
- Compliance comments, correction requests, exceptions and recovery-plan entries
- Configuration-driven SaaS plans with tenant subscriptions, audited operator assignment, usage limits and backend-enforced feature entitlements
- Versioned compliance catalogue entries evaluated against legal type and FCRA status
- Idempotent daily automation for overdue compliance, task reminders, document expiry and annual roll-forward
- Organization-scoped workspace access with real-user task assignment, comments, evidence links and notifications
- Impact portfolio modules for grants, donors, CSR projects and volunteers
- Provider-neutral integration registry for email, WhatsApp, calendars, cloud drives, digital signatures and OCR
- Tenant-grounded compliance assistant with record-level sources and a professional-review disclaimer
- Tenant-scoped FastAPI endpoints with SQLite persistence for local development
- Seed data for a consultant managing three Indian NGOs
- Responsive UI for desktop, tablet and mobile
- Docker setup and API isolation tests

The seeded regulatory items and onboarding rules are demonstrations only. As required by the source documents, statutory rules and dates must be validated by qualified legal/compliance experts before production use.

## Run locally

### 1. API

```powershell
cd apps/api
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive API docs are at `http://127.0.0.1:8000/docs`.

### 2. Web app

In a second terminal:

```powershell
cd apps/web
npm.cmd install
npm.cmd run dev
```

Open `http://localhost:3000`. Sign-up needs email verification; locally, start the API with `DEV_EMAIL_OUTBOX_DIR` set to a folder and the verification email is saved there as an HTML file instead of being sent (ignored outside development and rejected in production). On Windows, `scripts\start-setu.cmd` does all of this. For testing, `python -m app.seed_test_accounts --output dev-test-accounts.txt` (development only) creates the "Setu Test Foundation" organization with sample data and one sign-in for each kind of user (admin, platform operator, manager, contributor, viewer, consultant, CSR partner); the start script runs it and opens the file. The authenticated workspace requires the API; an unavailable API produces a recoverable error state and never substitutes unrelated demo data.

### 3. Scheduler and worker

After applying the additive automation migration, run the scheduler and worker in separate terminals:

```powershell
cd apps/api
.venv\Scripts\python.exe -m app.migrate_automation --apply
.venv\Scripts\python.exe -m app.migrate_notifications --apply
.venv\Scripts\python.exe -m app.migrate_phase8 --apply
.venv\Scripts\python.exe -m app.runtime_scheduler --loop --interval 60
.venv\Scripts\python.exe -m app.automation_worker --loop
.venv\Scripts\python.exe -m app.integration_worker --loop
```

See [the automation runbook](docs/AUTOMATION_RUNBOOK.md) for retry, dead-letter, recovery, and deployment guidance.
See [the notification automation runbook](docs/NOTIFICATION_AUTOMATION_RUNBOOK.md) for recipient rules, preferences, channel delivery, and provider recovery.
See [the tasks and organization access runbook](docs/PHASE8_TASKS_ACCESS.md) for the access cutover, task permissions, and migration procedure.

The root route is a public pre-login website explaining the platform, compliance workflow, Donor and Donation (D&D) services, audiences, security model, plans and provider-dependent capabilities. Authenticated application work is available at `/dashboard`; administrators can also use `/admin`.

### Docker

```powershell
docker compose up --build
```

## Verify

```powershell
cd apps/api
.venv\Scripts\python -m pytest

cd ..\web
npm.cmd run build
```

Every push and pull request to `main` also runs these API tests, frontend checks and Docker Compose validation through `.github/workflows/ci.yml`.

## Architecture

### Reference-based admin theme

The administrative interface follows the supplied `ngo.codexa.co.in.zip` screenshots: a full-height slate sidebar, green active navigation and actions, gradient dashboard cards, white statistics panels, and striped registers. Existing compliance workflows are preserved; the reference site's unrelated donation, membership and public CMS features are not implied by this visual update.

The theme is maintained in `apps/web/app/reference-theme.css`, loaded after the base workflow styles. It uses system fonts, supports mobile navigation and reduced motion, and keeps all dashboard figures derived from workspace data. The compliance register includes search, status filtering, page size and previous/next controls. Reference PNGs are stored in `design-reference/` for comparison only and are not served as application assets.

```text
apps/web   Next.js App Router + TypeScript presentation layer
apps/api   FastAPI modular API + tenant-scoped persistence
```

The API derives tenant context for domain queries from authenticated server-side sessions and authorized workspace memberships. The existing development demo remains available separately; it does not grant access to authenticated APIs. Documents currently store metadata and immutable version records only. The production path should use private S3-compatible object storage, signed URLs and malware scanning as specified in the architecture document.

The implementation coverage map is maintained in `docs/feature-coverage.md`. It separates working product behavior from provider or infrastructure readiness so optional features are not represented as production integrations before credentials, contracts and regulatory validation exist.

### Localization

The UI uses `next-intl` with module-split dictionaries for `en-IN`, `hi-IN`, `kn-IN` and `mr-IN`. English is the safe fallback. Authenticated users can store locale, timezone and 12/24-hour preferences independently; administrators can configure enabled/default languages and order at `/settings/localization`, and can manage tenant-scoped translation overrides at `/settings/localization/translations`. Internal status, role, priority and workflow values remain language-neutral.

The public website uses the same module-split dictionaries, including service
cards, FAQs, navigation, accessibility labels and localized example dates/numbers.
Languages render on the server before hydration. Public language selection saves
the existing authenticated user's preference without changing timezone or time
format, and respects tenant-enabled languages, display names and order. Tenant
overrides are applied to request-local dictionary copies, never shared imports.
Run `npm run test:white-label` in `apps/web` for the isolated public localization,
menu layering, responsive and white-label regression tests.

Translation edits preserve ICU variable names and plural formats. Invalid or
unknown overrides are ignored by both server and client rendering with key-only
warnings; the editor rejects malformed text before saving. Resetting an override
refreshes the canonical active-language dictionary immediately. Disabled saved
preferences cannot cause reload loops, and explicit language cookies still work
when browser storage is blocked. All selectors share tenant ordering and names.

## Production roadmap

### White-label branding

Tenant administrators can configure branding at `/settings/white-label`; approved
platform operators manage access at `/admin/white-label`. The implementation uses
the existing tenancy, authentication, localization, and audit model with explicit
entitlements, immutable draft/published versions, validated image assets, theme
tokens, verified custom domains, branded reset emails, and printable reports.
See [white-label operations](docs/WHITE_LABEL.md) for permissions, lifecycle,
security controls, test commands, and the opt-in PostgreSQL/S3/Caddy deployment.

Before deployment, replace the local identity fallback and SQLite with managed OIDC and PostgreSQL, add Redis-backed scheduled workers, connect S3-compatible document storage, configure an email provider, and migrate the validated compliance catalogue into versioned rules. These are intentionally isolated behind the current API boundaries.

### Integrations and developer API

Platform operators manage providers, connections, credentials, recorded health,
logs and tenant access at /admin/integrations; API metadata is at /admin/developers.
Tenant administrators use /settings/integrations and /settings/developers.
Provider credentials remain server-side; API keys appear once and are hashed.
Local environment credentials are read-only. Writable credentials/webhooks use
AWS Secrets Manager.

See [integration architecture and operations](docs/INTEGRATIONS_IMPLEMENTATION.md)
for migration, APIs, permissions, entitlements, worker/vault setup and limitations.

## Authentication

User and platform-admin authentication now use separate routes with shared design tokens. See [authentication setup and implementation](docs/AUTHENTICATION_IMPLEMENTATION.md) for email verification, Google OAuth, operator provisioning, schema migration and deployment requirements.
