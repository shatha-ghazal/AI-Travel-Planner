# AI Travel Planner implementation tasks

Total estimate is **128 hours**. Dependencies refer to task numbers. Estimates include task-level verification. Follow the approval and completion rules in [AGENTS.md](AGENTS.md).

## Foundation, database, and authentication

- [x] **1. Project skeleton · 3 h**

  **Dependencies** — —.

  **Files** — `.gitignore`, `.env.example`, `README.md`, `frontend/package.json`, `frontend/package-lock.json`, `backend/pyproject.toml`, `backend/app/main.py`.

  **Implementation** — Initialize local Git, scaffold Vite and FastAPI, establish reproducible dependency installs, and add `/health/live` and OpenAPI.

  **Testing** — Build frontend and smoke-test the API.

  **Acceptance** — Both start independently, `/docs` opens, and local environment files are ignored.

- [x] **2. PostgreSQL and migrations · 5 h**

  **Dependencies** — 1.

  **Files** — `backend/app/core/config.py`, `backend/app/db/`, `backend/alembic.ini`, `backend/migrations/`, `compose.yaml`.

  **Implementation** — Add typed configuration, database sessions and readiness, local PostgreSQL service, and initial users and sessions migration.

  **Testing** — Upgrade an empty PostgreSQL database, verify constraints, then downgrade and re-upgrade.

  **Acceptance** — Migration cycle succeeds and readiness reflects connectivity.

  **Verified November 26, 2026.** Compose started PostgreSQL 18.7 and reported it healthy on loopback port 55432. Both dedicated databases reached revision `0001`. All three backend tests passed, including constraints, indexes, and the downgrade and re-upgrade on the isolated test database. The live API returned HTTP 200 for liveness and readiness.

- [x] **3. Authentication and role enforcement · 7 h**

  **Dependencies** — 2.

  **Files** — `backend/app/api/auth.py`, `backend/app/auth/`, `backend/app/schemas/auth.py`, `backend/scripts/seed_admin.py`, `backend/tests/test_auth.py`.

  **Implementation** — Implement register, login, refresh, logout, and session lookup. Normalize emails, reject duplicates, throttle login and registration, rotate refresh tokens, and add active-user and admin dependencies.

  **Testing** — Test invalid and duplicate registration, login and logout, refresh expiry and replay, inactive accounts, role denial, and CLI seeding.

  **Acceptance** — Registration always grants regular role. Both roles use the same login API. Session revocation and admin policy work.

  **Verified November 26, 2026.** All 11 backend tests passed with zero skips. The isolated PostgreSQL suite confirmed regular-only registration, shared login, administrator seeding and policy, inactive-account denial, cookie and origin controls, rate limits, and token expiry, rotation, replay, and revocation. The project application database reached revision `0002` with no schema drift. The frontend build and live frontend, Swagger, OpenAPI, and API health checks passed.

- [x] **4. Responsive application shell · 3 h**

  **Dependencies** — 1.

  **Files** — `frontend/src/main.tsx`, `frontend/src/router.tsx`, `frontend/src/layout/`, `frontend/src/styles/`.

  **Implementation** — Add shared theme, layouts, sidebar, mobile drawer, status components, and accessible controls.

  **Testing** — Run Vite build and check focus, keyboard, drawer, and desktop navigation.

  **Acceptance** — Links and browser navigation reach the expected routes and layouts.

  **Verified November 26, 2026.** TypeScript and the production build passed. Edge desktop and mobile checks passed for sidebar and drawer navigation, browser history, direct and refreshed routes, the skip link, focus indicators, and drawer keyboard containment and restoration. The backend suite passed all 11 tests. Node.js 24 remains the approved baseline and runtime checks used installed Node.js 26.13.0 LTS.

- [x] **5. Account pages and profile · 5 h**

  **Dependencies** — 3, 4.

  **Files** — `frontend/src/features/auth/`, `frontend/src/features/profile/`, `frontend/vite.config.ts`, `backend/app/api/profile.py`, `backend/migrations/`.

  **Implementation** — Connect login and registration, session restore, route guards, and profile editing for name, interests, currency, lodging, and transport.

  **Testing** — Test valid and invalid submissions, reload, logout, profile isolation, persisted edits, and both sidebar variants.

  **Acceptance** — Sessions restore and expire correctly. Profile changes persist and only administrators see admin links.

  **Verified November 26, 2026.** All 12 backend tests, TypeScript, and the Vite production build passed. Desktop and mobile browser checks confirmed registration and login feedback, session restoration and serialized refresh, profile persistence, the two sidebar variants, direct administrator-route denial for regular users, and logout across tabs. Application migration `0003` applied with no schema drift. The migration cycle passed in a disposable test schema.

## Travel management and budgeting

- [x] **6. Trip domain and REST API · 5 h**

  **Dependencies** — 3.

  **Files** — `backend/app/api/trips.py`, `backend/app/models/trip.py`, `backend/app/schemas/trip.py`, `backend/app/services/trips.py`, `backend/migrations/`.

  **Implementation** — Implement owner-scoped create, list, read, edit, and delete. Validate trip inputs and itinerary days and revision-check updates.

  **Testing** — Test PostgreSQL CRUD, cross-account access for both roles, invalid dates and amounts, conflicts, and deletion.

  **Acceptance** — Only the owner sees private trips and stale writes return HTTP 409.

  **Verified November 26, 2026.** All 17 backend tests passed, including owner isolation for both roles, validated CRUD, database constraints, and concurrent edits with one HTTP 200 and one HTTP 409. The application database reached `0004` without changing existing account or profile rows. The migration cycle, TypeScript and Vite build, live Swagger, OpenAPI, and health checks passed.

  **Final acceptance.** The backend rerun passed all 17 tests with zero skips, and the user confirmed all nine manual Swagger checks. Task 6 is complete.

- [x] **7. Planner and My Trips · 8 h**

  **Dependencies** — 5, 6.

  **Files** — `frontend/src/features/planner/`, `frontend/src/features/trips/`, `frontend/src/router.tsx`.

  **Implementation** — Build form for destination, dates, travelers, budget, currency, interests, lodging, and transport. Prefill preferences. Add synthetic itinerary preview, trip list and detail, editing, and confirmed deletion.

  **Testing** — Check validation, save, reopen, edit, cancel, delete, and stale-edit recovery on desktop and mobile.

  **Acceptance** — Users can complete the synthetic planning and trip management flow.

  **Verification.** TypeScript, the Vite build, focused date and decimal checks, and all 17 backend tests passed. Desktop and mobile Edge checks passed for preference prefilling, synthetic preview and save, pagination, reload persistence, editing and cancellation, two-tab edit and delete conflicts, confirmed deletion, session refresh, owner isolation, keyboard navigation, and network retry.

  **Manual acceptance on November 27, 2026.** Task 7 was accepted. The initial stale-deletion attempt unexpectedly deleted the disposable trip. The retry correctly showed a conflict and **Reload saved trip**. The cause of the first outcome remains undetermined.

- [x] **8. Budget breakdown and dashboard · 5 h**

  **Dependencies** — 6, 7.

  **Files** — `backend/app/services/budget.py`, `backend/app/api/dashboard.py`, `frontend/src/features/dashboard/`, `frontend/src/features/trips/BudgetSummary.tsx`.

  **Implementation** — Calculate the five expense categories, daily estimates, total and remaining budget. Add editable estimates, chart, welcome message, saved and upcoming trips, and per-currency summaries.

  **Testing** — Verify decimal rounding, zero and over-budget cases, inclusive dates, mixed currencies, edits, and empty states.

  **Acceptance** — Summaries match server totals and chart values are available as text.

  **Verified November 27, 2026.** All 22 backend tests passed with zero skips. TypeScript and the Vite build passed, and Alembic reported revision `0004` with no drift. Desktop and mobile Edge checks confirmed currency-separated dashboard totals, chart/API agreement, expense editing and cancellation, persistence, keyboard navigation, owner isolation, and stale revision protection. The focused stale-deletion regression passed in the API and browser.

  **Manual acceptance on November 27, 2026.** The user accepted the dashboard, expense editing, exact estimates, currency separation, over-budget handling, stale-edit recovery, and mobile and keyboard checks. The initial dashboard loading issue cleared after restarting the existing FastAPI backend on port 8000. The restart alone resolved the issue.

## AI integration

- [x] **9. Provider interface, limits, and usage accounting · 7 h**

  **Dependencies** — 2, 3 and explicit AI provider approval.

  **Files** — `backend/app/ai/`, `backend/app/models/ai_usage.py`, `backend/app/services/ai_usage.py`, `backend/migrations/`.

  **Implementation** — Add provider interface, offline fake, approved adapter, limits, timeouts, and normalized usage. Reserve shared quota atomically at 50 requests per account and 300 application-wide per UTC day by default. Disable automatic retries.

  **Testing** — Test success, timeout, refusal, invalid output, missing usage, and concurrent reservations. Run one authorized live synthetic smoke test.

  **Acceptance** — CI runs offline and real adapter passes live smoke. Limits and unknown usage reporting work.

  **Offline verification on November 27, 2026.** The user approved Gemini `gemini-3.1-flash-lite` on the free tier. All 35 backend tests passed with zero skips, including 22 existing tests and 13 new tests using the fake provider and mocked Gemini SDK transport. TypeScript, the Vite build, API health, Swagger, and OpenAPI passed. Additive revision `0005` had no schema drift and preserved existing data.

  **Final acceptance on November 27, 2026.** The user confirmed the single authorized live synthetic smoke passed with usage available on the Free tier. The local and effective settings were verified in offline mode with the free-tier confirmation flag off.

- [x] **10. Natural-language trip extraction · 5 h**

  **Dependencies** — 7, 9.

  **Files** — `backend/app/api/ai.py`, `backend/app/ai/prompts/extract.py`, `backend/app/schemas/ai.py`, `frontend/src/features/planner/`.

  **Implementation** — Add `/ai/extract` and reviewed planner prefill for destination, dates or duration, budget, currency, traveler count, and preferences when present.

  **Testing** — Check complete, incomplete, ambiguous, and failed extraction.

  **Acceptance** — Missing fields remain blank, duration alone leaves date selection to the user, and failures preserve input.

  **Final acceptance.** All 41 backend tests passed with zero skips. TypeScript and the Vite build passed. Alembic remained at `0005` with no schema drift and both health endpoints returned HTTP 200. The user confirmed duration-only extraction, dismissal, ambiguity, invalid-budget handling, mobile layout, and keyboard navigation. Automated API and prior browser checks verified complete extraction, preservation of planner values, and the synthetic preview and save flow.

- [x] **11. Itinerary generation and regeneration · 9 h**

  **Dependencies** — 8, 9.

  **Files** — `backend/app/ai/prompts/itinerary.py`, `backend/app/services/itineraries.py`, `backend/app/api/ai.py`, `frontend/src/features/planner/`, `frontend/src/features/trips/`.

  **Implementation** — Add `/ai/itineraries` for 1–30 inclusive days with morning, afternoon, and evening activities, named destination-specific attractions, dining, transport, daily estimates, and server totals. Regenerate from saved inputs and apply through edit after review.

  **Testing** — Test durations of 1, 7, 8, 14, 21, 29, 30, and 31 days, named attractions, personalization, offline destination limits, incomplete provider output, budget math, quotas, and save conflicts.

  **Acceptance** — Gemini accepts free-text destinations worldwide, including towns, islands, and regions. The five deterministic destination fixtures apply only to offline development and testing. New generation and saved-trip regeneration support 1–30 inclusive days. Accepted previews persist and failures preserve existing trips. Named suggestions and estimates are labeled for independent verification.

  **Final acceptance on November 28, 2026.** All 55 backend tests passed with zero skips. Offline 30-day generation, saving, regeneration, and cancellation passed. The user reported successful live generation for Rome, Barcelona, and Rodez, plus regeneration, editing, budget recalculation, saving, and persistence. The sanitized ledger confirmed 11 successful Gemini itinerary operations. The user waived independent database verification of the saved Rodez itinerary and the saved 30-day trip. Neither record was independently verified. The exact cause of earlier intermittent Gemini validation failures remains undetermined.

  **Related admission enhancement** — Add official-source admission details with USD per-person and group display. Persist conversion provenance, preserve selected-currency budgets without double counting, and enrich assistant replacements separately. The acceptance below covers worldwide photograph reliability.

  **Manual activity editing** — Add, change, replace, or remove entries in any period of manual drafts, AI reviews, and saved-trip edits. Enforce the eight-entry limit, clear stale attraction details, and keep saving explicit and revision-checked. Estimate four enhancement hours separately from the original project estimate.

  **Worldwide photograph reliability accepted with limitations on November 30, 2026** — All 131 backend regression tests passed with zero failures and zero skips. Automatic worldwide photograph discovery uses geographic verification, verified destination caching, identity corroboration, attribution and licensing safeguards. Tokyo National Museum passed the latest controlled positive control (`e0082a69`). Senso-ji lookup `8e8702d1` returned HTTP 200 with a null photograph and website. The final diagnostic logs were not reviewed because the user elected to discontinue photograph testing. Complete worldwide coverage is not guaranteed. Unverified or ambiguous attractions retain their placeholders. No photograph verification remains for acceptance. The enhancement is separate from the original project estimate.

  **AI generation reliability, pending live verification** — Require the exact daily attraction, transport, and dining categories in the prompt and report missing categories with sanitized day indexes. Cover invalid output and timeouts separately with mocked Gemini. Estimate 3–5 incremental enhancement hours for prompt, diagnostics, and new regression work. The existing browser and photo verification scope is reused.

  **Attraction photograph corrective follow-up accepted December 4, 2026.** The user accepted automated and controlled live evidence and waived full signed-in browser photo verification. Worldwide coverage is not guaranteed. Ambiguous identities, unconfirmed geography, and lookup deadlines can leave placeholders. The missing diagnostic lookup ID remains unresolved.

- [x] **12. Contextual travel assistant · 7 h**

  **Dependencies** — 6, 9, 11.

  **Files** — `backend/app/api/assistant.py`, `backend/app/models/conversation.py`, `backend/app/ai/prompts/assistant.py`, `backend/migrations/`, `frontend/src/features/assistant/`.

  **Implementation** — Store private threads and answer travel questions with destination, activity, and lower-cost alternatives. Use recent context and explicitly attached owned trips. Propose revisions for explicit acceptance.

  **Testing** — Check follow-up context, thread isolation, optional attachment, missing and deleted trips, provider failures, and application of valid edits.

  **Acceptance** — Context stays owner-scoped and proposed edits use the revision-checked trip API.

  **Status** — Implemented. All 62 backend tests and desktop and mobile Edge checks passed. Migration 0006 was applied after disposable testing. The user completed the [offline assistant checklist](README.md#task-12-manual-verification) and formally accepted Task 12 on November 30, 2026. Task 13 awaits separate approval.
  **Live Gemini follow-up** — Stage 2E uses an answer-only response schema unless a valid trip day is selected, keeps the 1,000-character local limit, and classifies validation failures using fixed codes and allowlisted field paths. Stage 2F confirmed live Gemini recovery with five validated replies and one separately accounted timeout. Longer answers and further advanced capability testing are optional future improvements. Task 13 awaits separate approval.

## Administration and PDF export

- [x] **13. Admin user and destination management · 12 h**

  **Dependencies** — 5, 6.

  **Files** — `backend/app/api/admin/`, `backend/app/models/destination.py`, `backend/app/models/audit.py`, `backend/migrations/`, `frontend/src/features/admin/`.

  **Implementation** — Build paginated user search and filters, activation and deactivation, destination CRUD, and planner recommendations. Audit changes and block self-deactivation.

  **Testing** — Test regular-role denial, search and filters, session revocation, audit records, and catalog edits and deletion.

  **Acceptance** — Recommendations reflect the catalog and saved trips survive catalog deletion.

  **Status** — Accepted on November 30, 2026. All 140 backend tests, two frontend queue tests, TypeScript, Vite, and desktop and mobile Edge checks passed. Revision 0007 was applied after disposable testing. Alembic found no drift and existing application records were preserved. The user accepted Task 13 using the manual checks they completed and the automated results. Individual manual outcomes were not supplied, and remaining manual checks were intentionally skipped. The live attraction photo spot check remains outstanding and is outside Task 13 acceptance.

- [x] **14. Admin analytics and system activity · 7 h**

  **Dependencies** — 8, 9, 11, 13.

  **Files** — `backend/app/api/admin/`, `backend/app/services/analytics.py`, `backend/app/core/logging.py`, `frontend/src/features/admin/`.

  **Implementation** — Report registrations, saved and generated counts, popular destinations, monthly trips and sign-ups, application usage, AI successes and failures, available tokens, and daily and monthly estimated costs. Display sanitized audit and error events.

  **Testing** — Use synthetic fixtures to check counts, UTC boundaries, unknown cost coverage, filtering, and role enforcement.

  **Acceptance** — Charts and APIs expose aggregated trip data, sanitized events, and clear unknown-cost indicators.

  **Status** — Accepted on November 30, 2026. All 143 backend tests, two frontend photo queue tests, TypeScript, Vite, and offline desktop and mobile Edge checks passed. Revision 0008 passed populated test migration before application migration. Alembic found no drift, and all ten pre-existing application tables matched their pre-migration snapshots. The user confirmed backend startup and health checks, both admin reporting pages, and administrator access restrictions. The user accepted automated evidence for mobile responsiveness and the remaining detailed checks, which were not repeated manually.

  **Dashboard follow-up** — Accepted on November 30, 2026. The user verified the dashboard and all four quick navigation links. The user accepted automated mobile, administrator access, and detailed verification without repeating those checks manually.

- [x] **15. PDF export · 9 h**

  **Dependencies** — 8, 11.

  **Files** — `backend/app/services/pdf.py`, `backend/app/api/trips.py`, `backend/app/assets/fonts/`, `frontend/src/features/trips/`.

  **Implementation** — Build owner-scoped ReportLab downloads in a compact portrait layout. Include attraction names and descriptions, morning, afternoon, and evening activities, transport, daily expenses, total expenses, and remaining budget. Show per-person and calculable group admission in USD with clickable official admission URLs and verification dates and statuses. Distinguish verified admission from estimates and state that prices may change. Exclude attraction photographs. Bundle a redistributable font and document supported scripts.

  **Testing** — Verify ownership, PDF headers and filename, portrait layout, wrapping, multiple pages, international text, USD admission and group formatting, clickable links, verification dates and labels, budget totals, and photo exclusion.

  **Acceptance** — The saved-trip download opens as a legible PDF with accurate totals and estimate labels.

  **Status** — Accepted on December 1, 2026. All 147 backend tests with zero skips, two frontend queue tests, TypeScript, Vite, and offline Edge passed. One-day and 30-day PDFs were visually inspected. Alembic remains at 0008 without drift. The user confirmed backend startup, PDF download and opening, itinerary content, and budget figures. The user accepted the automated and visual evidence for long itineraries, page breaks, mobile downloads, ownership restrictions, and admission links without repeating those checks manually.

## Verification, containerization, and release

- [x] **16. Automated regression suite · 6 h**

  **Dependencies** — 10–15.

  **Files** — `backend/tests/conftest.py`, `backend/tests/`, `frontend/src/**/*.test.tsx`, `frontend/e2e/`.

  **Implementation** — Consolidate pytest fixtures around migrated PostgreSQL and fake AI. Add focused frontend and browser coverage for account, trip, assistant, admin, and PDF flows.

  **Testing** — Exercise role and owner matrix, failed AI calls, quota concurrency, budget math, admin reports, and PDF download.

  **Acceptance** — Suite passes on a clean test database without a provider key.

  **Status** — The user accepted the automated results on December 1, 2026 without rerunning the commands manually. 156 backend tests and 261 subtests passed with zero failures or skips. Both frontend tests, TypeScript, Vite, dependency compatibility checks, and desktop and mobile Edge passed. Test database isolation and external networking safeguards passed. No application database records changed. No live Gemini requests were made and no Gemini quota was consumed. The application database URL was rejected before collection, and no real provider key was required.

- [x] **17. Full Docker Compose environment · 8 h**

  **Dependencies** — 2, 15, 16.

  **Files** — `frontend/Dockerfile`, `backend/Dockerfile`, `compose.yaml`, `.dockerignore`, `README.md`.

  **Implementation** — Package both services, add health checks and named storage, run one-shot migration before API startup, route local API requests, and inject secrets at runtime.

  **Testing** — Build and start from a fresh checkout, then check migration order, browser API requests, restart persistence, and synthetic demo.

  **Acceptance** — Full stack runs through Compose with persistent data and credentials outside images.

  **Accepted December 4, 2026.** The user verified isolated Docker startup, login, Dubai itinerary generation with fake AI, explicit saving, and persistence after refresh. The original Vite site on port 5173 also worked. The user accepted the remaining automated evidence. Live Gemini and live photograph rendering in Docker were outside the verification. The existing application has not been cut over.

- [x] **18. GitHub Actions CI · 5 h**

  **Dependencies** — 16, 17.

  **Files** — `.github/workflows/ci.yml`, `.github/scripts/ci_guard.py`, `README.md`.

  **Implementation** — Run PostgreSQL-backed tests and migration checks, frontend type checks and build, tests and browser smoke, and Docker builds. Document default-branch checks.

  **Testing** — Verify a clean pass and confirm a deliberate failure blocks release eligibility.

  **Acceptance** — CI is repeatable using isolated credentials and fake AI. Any remote verification follows push approval.

  **Accepted December 4, 2026.** Application regression, complete hosted browser smoke with Playwright Core 1.65.2 and paired Chromium, both Docker builds, and Release eligibility passed on `main` at `732b4477c15b2c7c3f8f05d29be6831de6fd1a72`. The run took 3 minutes 30 seconds. The user also accepted the earlier gate failures as evidence that failed prerequisites block eligibility. The exact cause of the previous Chrome port-file timeout remains undetermined.

- [ ] **19. Cloud configuration and release workflow · 5 h**

  **Dependencies** — 18.

  **Files** — `frontend/vercel.json`, `render.yaml`, `.github/workflows/release.yml`, `README.md`.

  **Implementation** — Configure Vercel API and SPA rewrites, Render startup and readiness, Neon URLs, and gated manual release. Check CI for the selected commit, run migrations via the direct URL, deploy API and frontend from that commit, and disable automatic production deploys.

  **Testing** — Validate workflow and configuration syntax, rehearse migration order on disposable PostgreSQL, and review secrets and rollback documentation.

  **Acceptance** — Manual workflow is ready for approved use. Migrations precede deployment without requiring Render's paid pre-deploy hook.

  **Implemented and verified locally.** Provider schema validation, workflow lint, mocked CI and deploy guards, full regression, and disposable migration-before-readiness rehearsal passed. Cloud accounts, credentials, workflow dispatch, and actual deployment remain pending separate approval. Task 19 awaits acceptance.

- [ ] **20. Approved cloud launch and portfolio handoff · 7 h**

  **Dependencies** — 19 and explicit provisioning and deployment approval.

  **Files** — `README.md`, `PROGRESS.md`, `TASKS.md`.

  **Implementation** — Provision services, migrate Neon, configure secrets, seed the private admin and synthetic demo data, deploy, and document live links, screenshots, setup, architecture, and demo steps.

  **Testing** — Verify HTTPS, session refresh and logout, deep links, private trip access, admin reports, one authorized live AI flow, PDF, health, and release logs.

  **Acceptance** — Hosted smoke tests pass and actual results and outstanding issues are recorded.
