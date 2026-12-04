# AI Travel Planner architecture and roadmap

The portfolio app lets users privately plan, save, edit, budget, and export trips. Administrators use the same site with additional management and aggregate reporting features. The [20-task roadmap](TASKS.md) estimates 128 development hours, or about 16 eight-hour workdays, including verification and documentation. Approval pauses and account provisioning are outside the estimate.

## Application architecture

| Area | Approved design |
| --- | --- |
| Frontend | `frontend/` uses React, TypeScript, semantic HTML, CSS, Vite, and React Router. Public routes provide separate login and registration pages. Signed-in routes cover dashboard, profile, planner, trips, and assistant. Admin routes extend the shared sidebar. On mobile, use a keyboard-accessible drawer. |
| Backend | `backend/` uses FastAPI, Pydantic, SQLAlchemy, psycopg, Alembic, and PostgreSQL. Separate routers, schemas, models, authentication, business services, and AI adapters. Serve versioned REST at `/api/v1`, publish Swagger/OpenAPI, and use consistent validation, authorization, and provider error responses. |
| Authentication | Argon2id password hashes. Short-lived JWT access tokens held in React memory. Use opaque rotating refresh tokens, stored as hashes in PostgreSQL and sent in HttpOnly cookies with Secure enabled in production. Proxy `/api` through Vite and Vercel for same-origin browser requests. Check origin on cookie-authenticated endpoints and set `Cache-Control: no-store` on private responses. Resolve active status and role from the database on protected requests. Logout revokes the session. Deactivation revokes sessions and immediately blocks protected access. |
| Authorization | Public registration grants only the regular role. A one-off command creates an administrator from securely supplied credentials and refuses to promote an existing account. Both roles use owner-scoped trip, PDF, and assistant routes. Admin APIs enforce RBAC and return sanitized aggregates, account metadata, and audit events. |
| Persistence | Use relational records for accounts, refresh sessions, destinations, trips, assistant threads and messages, AI request events, and administrative and system events. Store validated, versioned itinerary JSONB on the trip. Use Alembic from the initial schema. Preserve saved trip destination text independently from catalog entries. |
| Budgets | Use one currency per trip and decimal arithmetic. Trip dates are inclusive. The server sums five expense categories by day and subtracts the total from the budget. Negative remaining amounts indicate overspending. Dashboard aggregates are grouped by currency. Upcoming trips start on or after today in the user's local calendar. |
| UI theme | Deep navy `#14283F` navigation, teal `#0F766E` primary actions, off-white `#F7FAFC` background, and amber `#F4B04F` highlights with dark text. Use Inter, visible focus, and chart text labels. Apply the same theme to both roles. Mark costs as estimated and hours, recommendations, and suggestions as unverified in the UI and PDF. |

## Attraction information and PDF

- Enrich itinerary displays separately from AI using location-matched Wikidata entities and attributed Wikimedia Commons media. Use bounded, cached HTTPS lookups to fixed endpoints and fall back when reliable data is unavailable.
- Verify admission from reviewed official sources. Store the original amount and currency, source and verification date, and dated reference-rate conversions in optional version-1 itinerary metadata. Show per-person and group admission in USD. Calculate trip budgets in their selected currency.
- Task 15 exports a compact portrait itinerary with USD admission, clickable official source links, verification dates and statuses, and budget summaries. Attraction photographs stay on the website.

## AI contracts and data flow

- The provider interface takes an operation, prompt, and response schema, and returns content and normalized usage metadata. An offline fake supports local development and CI. Implement one real adapter after explicit approval before Task 9. Gemini 3.1 Flash-Lite remains the recommendation for its structured outputs and text pricing. OpenAI remains an alternative. [Gemini structured outputs](https://ai.google.dev/gemini-api/docs/structured-output) · [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)
- Use separate prompts and Pydantic schemas for `POST /api/v1/ai/extract`, `POST /api/v1/ai/itineraries`, and assistant messages. Validate itinerary shape, date coverage, and amounts in the application. Leave missing extraction fields blank and show ambiguities for user review. Compute authoritative totals on the server.
- Keep trip previews separate from saved records. Saving a generated itinerary, applying regeneration, or accepting an assistant edit requires an explicit action and write-time validation. Trip revisions reject stale edits with HTTP 409.
- Persist private assistant threads. Include the latest 12 messages and attach saved trip context only after an explicit choice and ownership check.
- Default to shared configurable limits of 50 requests per account and 300 across the app per UTC day for extraction, itinerary generation and regeneration, and the planned assistant. Reserve quota atomically, bound prompt and output size, set finite timeouts, and disable automatic provider retries. Record request ID, operation, provider, model, outcome, available tokens, rate and estimated USD cost. Represent missing token or pricing data as unknown. Keep secrets, raw prompts and responses, and private itineraries out of telemetry.

## Delivery and release

- Local Compose runs frontend, API, and PostgreSQL with persistent storage and a one-shot migration service. Use an isolated database or container for this project. The installed PostgreSQL service belongs to another project. Python 3.12 and Node.js 24 LTS are the planned development, CI, and build baselines. Verify tools and request approval before changing any installation.
- GitHub Actions runs backend and frontend checks, migrations, browser smoke tests, and Docker builds. Routine tests use disposable PostgreSQL and fake AI. A live synthetic provider check uses a separately authorized key.
- Vercel hosts the SPA and orders the external API rewrite before its SPA fallback. Render hosts the API. Neon uses encrypted connections with a pooled runtime URL and direct migration URL. The manual, gated release workflow verifies CI for the selected commit, migrates the database, and deploys the API and frontend from that commit. Keep automatic production deployment disabled. [Vercel Vite deployment](https://vercel.com/docs/frameworks/frontend/vite) · [Vercel external rewrites](https://vercel.com/docs/routing/rewrites) · [Render deploys](https://render.com/docs/deploys) · [Neon connection patterns](https://neon.com/blog/building-301-pro-multi-cloud-with-neon-postgres)
- Confirm service tiers and charges before provisioning. After approved deployment, run smoke checks and inspect readiness and sanitized logs. Restore the last known-good application version if it is compatible with the migrated schema. For schema incompatibilities, fix forward or obtain approval for database recovery.

## Phases

| Phase | Tasks | Estimate |
| --- | --- | --- |
| Foundation, database, authentication, and frontend shell | 1–5 | 23 h |
| Travel management and budgeting | 6–8 | 18 h |
| AI integration | 9–12 | 28 h |
| Administration and PDF export | 13–15 | 28 h |
| Testing, Docker, CI/CD, and cloud deployment | 16–20 | 31 h |
