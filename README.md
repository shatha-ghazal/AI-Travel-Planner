# AI Travel Planner

A React and FastAPI portfolio project for planning, budgeting, and managing trips. The frontend provides a responsive navigation shell. The API provides authentication, health checks, and interactive documentation.

## Local setup on Windows

The project targets Node.js 24 LTS and Python 3.12. Run the frontend and backend in separate PowerShell windows. The frontend, Swagger, and liveness check run without PostgreSQL. Readiness requires a reachable project database.

### Frontend

```powershell
Set-Location 'C:\path\to\AI-Travel-Planner\frontend'
npm.cmd ci
npm.cmd run build
npm.cmd run dev
```

Open [the frontend](http://127.0.0.1:5173/) and verify the **AI Travel Planner** heading. The build type-checks the TypeScript and writes the production assets to `frontend/dist/`.

### Frontend routes and manual checks

| Route | Page |
| --- | --- |
| `/`, `/dashboard` | Personal dashboard with saved and upcoming trips and per-currency budgets |
| `/planner`, `/trips`, `/trips/:tripId` | Trip planner, paginated My trips, and saved trip details |
| `/assistant`, `/profile` | Contextual Travel assistant and editable personal profile |
| `/login`, `/register` | Sign in and Register |
| `/admin/users`, `/admin/destinations` | Administrator user and destination management |
| `/admin/analytics`, `/admin/activity` | Administrator usage analytics and sanitized system activity |
| `/admin` | Administrator overview and quick links |
| Other paths | Page not found with a link back to the dashboard |

Workspace routes open the sign-in page for unauthenticated visitors and return them to the requested route after sign-in. Administrators retain the workspace links and see additional administration links. Regular users who open an administrator URL return to the dashboard.

On desktop, follow sidebar links, use Back and Forward, and reload a nested URL such as `/trips`. Press Tab to reach the skip link and Enter to move focus into the main content. On a narrow viewport, open **Menu**, verify focus starts on **Close**, and use Tab and Shift+Tab to cycle within the drawer. Escape or **Close** returns focus to **Menu**. Selecting a link closes the drawer and moves focus to the destination heading.

Task 4 passed TypeScript and the Vite production build on installed Node.js 26.13.0 LTS. The locked Node engine ranges accept both 26.13.0 and the approved Node.js 24.22.3 LTS baseline. Runtime checks used 26.13.0. The production preview passed Edge desktop and mobile emulation checks at 1440×900, 390×844, and 320×640. Static hosting will require SPA fallback for direct route loads.

### Backend

```powershell
Set-Location 'C:\path\to\AI-Travel-Planner\backend'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs), select `GET /health/live`, and use **Try it out** and **Execute**. Expect HTTP 200 with `{"status":"ok"}`. The same contract is available from [OpenAPI JSON](http://127.0.0.1:8000/openapi.json).

Run these checks in another PowerShell window while the servers are running.

```powershell
(Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:5173/').StatusCode
Invoke-RestMethod 'http://127.0.0.1:8000/health/live'
(Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8000/docs').StatusCode
(Invoke-RestMethod 'http://127.0.0.1:8000/openapi.json').paths.PSObject.Properties.Name
```

Stop each server with **Ctrl+C**. Install frontend dependencies from `frontend/package-lock.json` with `npm.cmd ci` and backend dependencies from `backend/requirements.lock` with pip. Keep real credentials in ignored local files or hosting secrets. Browser-facing Vite variables are public.

## PostgreSQL setup and migrations

Task 2 verified Docker Desktop 4.100.1, Docker Engine 29.9.3, Docker Compose 5.7.1, and PostgreSQL 18.7 on November 26, 2026. Compose reported the project service healthy at `127.0.0.1:55432`. Both project databases started empty and reached the initial Alembic revision `0001`. The migration cycle and both API health checks passed.

### Docker Desktop prerequisites on Windows

Use a Windows release within Microsoft's servicing window. In Task Manager under **Performance → CPU**, confirm that virtualization is enabled. If firmware virtualization or Windows features need changes, obtain separate approval before proceeding. First-time WSL setup requires an administrator. From an elevated PowerShell window, run `wsl --install --no-distribution` after approval and restart only after separate approval. In a normal PowerShell window, verify `wsl --version` reports WSL 2.1.5 or later and `wsl --status` succeeds.

Download the official x86-64 Docker Desktop installer, select **Per-user** and the **WSL 2** backend, then start Docker Desktop and review its subscription terms. Verify the engine and bundled Compose plugin with `docker version`, `docker compose version`, and `docker info --format '{{.OSType}}'`. The engine must report `linux`. [Docker Desktop Windows setup](https://docs.docker.com/desktop/setup/install/windows-install/) · [Microsoft WSL setup](https://learn.microsoft.com/windows/wsl/install)

Use the project Compose service after Docker and database provisioning have been approved. It binds only to loopback port 55432 and stores its data in a project volume. Initialization creates `ai_travel_planner` and an empty `ai_travel_planner_test`, both owned by the project login `ai_travel_app`. This login has no superuser, role creation, or database creation privileges. Use the test database exclusively for the migration cycle.

From the project root in PowerShell, generate project-only passwords and save them in the ignored root `.env`. Run this setup once. Keep the file for subsequent starts so the passwords match the existing project volume.

```powershell
Set-Location 'C:\path\to\AI-Travel-Planner'
if (Test-Path -LiteralPath '.env') { throw 'Reuse the existing .env file and skip credential generation.' }
git check-ignore --quiet -- .env
if ($LASTEXITCODE -ne 0) { throw '.env must be ignored by Git.' }
$travelAdminPassword = python -c "import secrets; print(secrets.token_hex(32))"
if ($LASTEXITCODE -ne 0 -or -not $travelAdminPassword) { throw 'Admin password generation failed.' }
$travelAppPassword = python -c "import secrets; print(secrets.token_hex(32))"
if ($LASTEXITCODE -ne 0 -or -not $travelAppPassword) { throw 'Application password generation failed.' }
@(
    "TRAVEL_POSTGRES_ADMIN_PASSWORD=$travelAdminPassword"
    "TRAVEL_POSTGRES_APP_PASSWORD=$travelAppPassword"
    "DATABASE_URL=postgresql+psycopg://ai_travel_app:${travelAppPassword}@127.0.0.1:55432/ai_travel_planner"
) | Set-Content -LiteralPath '.env' -Encoding ascii
Remove-Variable travelAdminPassword,travelAppPassword
```

From the same project root, validate the configuration without printing it and start the service.

```powershell
docker compose config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Compose configuration failed validation.' }
docker compose up -d --wait postgres
```

The database initialization script runs on a fresh volume. Keep the dedicated passwords consistent when reusing a project volume. The backend also accepts `DATABASE_URL` from an ignored root `.env` copied from `.env.example`. Keep the URL percent-encoded.

### Full Docker Compose environment

The original `docker compose up -d --wait postgres` command and the separate Vite and Uvicorn workflow still work. Add `compose.full.yaml` to run the static frontend, API, and one-shot migration service in containers. PostgreSQL becomes healthy before Alembic runs. The API starts after Alembic exits successfully, and the frontend starts after the API passes readiness. Nginx serves deep links and proxies `/api/` to the API on the Compose network.

Task 17 was accepted on December 4, 2026. The user verified the isolated Docker site, login, Dubai itinerary generation with fake AI, saving, and persistence after refresh. The original site on port 5173 also worked. The user accepted the remaining automated checks. Live Gemini and live photograph rendering inside Docker were unverified, and the existing application has not been cut over. Accepted project progress is 17 of 20 tasks (85%), with 111 of 128 original estimated hours complete and 17 remaining.

For separately authorized live use, set `AI_PROVIDER=gemini`, `AI_GEMINI_FREE_TIER_CONFIRMED=true`, and the existing Free-tier key as `AI_GEMINI_API_KEY` in the ignored runtime environment. Compose defaults to `gemini-3.1-flash-lite` and preserves the application quotas of 50 requests per account and 300 application-wide per UTC day. Set `ATTRACTION_LOOKUPS_ENABLED=true` and a compliant `WIKIMEDIA_CONTACT` to enable live attraction lookups. Only the backend receives these settings. Keep verification on fake AI with attraction lookups disabled.

For an isolated first run, create the ignored file `.env.compose-test` with fresh, unrelated PostgreSQL passwords, a random signing secret, and the following entries. Replace every placeholder. Use the same app password in both places and percent-encode it in the URL.

```dotenv
TRAVEL_POSTGRES_ADMIN_PASSWORD=REPLACE_TEST_ADMIN_PASSWORD
TRAVEL_POSTGRES_APP_PASSWORD=REPLACE_TEST_APP_PASSWORD
TRAVEL_COMPOSE_DATABASE_URL=postgresql+psycopg://ai_travel_app:REPLACE_TEST_APP_PASSWORD@postgres:5432/ai_travel_planner
AUTH_JWT_SECRET=REPLACE_WITH_AT_LEAST_32_RANDOM_BYTES
TRAVEL_WEB_PORT=18080
TRAVEL_API_PORT=18001
TRAVEL_POSTGRES_PORT=55433
AI_PROVIDER=fake
AI_GEMINI_FREE_TIER_CONFIRMED=false
ATTRACTION_LOOKUPS_ENABLED=false
```

From the project root, use a shell without production environment overrides. The explicit process settings below also prevent a previously exported Gemini setting from taking precedence over the test file.

```powershell
$env:AI_PROVIDER = 'fake'
$env:AI_GEMINI_FREE_TIER_CONFIRMED = 'false'
$env:ATTRACTION_LOOKUPS_ENABLED = 'false'
$testCompose = @('--env-file','.env.compose-test','-p','travel-compose-test','-f','compose.yaml','-f','compose.full.yaml')
docker compose @testCompose config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Compose configuration failed validation.' }
docker compose @testCompose up --build -d --wait
docker compose @testCompose ps -a
Invoke-RestMethod http://127.0.0.1:18001/health/live
Invoke-RestMethod http://127.0.0.1:18001/health/ready
```

In a private browser window, open `http://127.0.0.1:18080`, create a synthetic traveler, sign in, generate a Kyoto trip, and explicitly save it. Refresh directly on that saved trip URL and verify it loads. Restart the test PostgreSQL service with `docker compose @testCompose restart postgres`, wait for readiness, then reload the saved trip. The test project has its own volume. Stop its services with `docker compose @testCompose stop` when finished. Refresh cookies are scoped to host and path, so use a separate browser profile when switching between the test stack and the existing application on loopback.

For an intentional cutover on this workstation, first confirm that the healthy existing PostgreSQL service still uses `ai-travel-planner_travel_pgdata` and take a database backup. Keep the current project name and PostgreSQL port. In the ignored root `.env`, add `TRAVEL_COMPOSE_DATABASE_URL` using the existing app role, database and percent-encoded password with host `postgres:5432`. Keep the existing signing secret and set the desired provider explicitly. The original loopback `DATABASE_URL` is still used by non-Docker development.

```powershell
$appCompose = @('-p','ai-travel-planner','-f','compose.yaml','-f','compose.full.yaml')
docker compose @appCompose config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Compose configuration failed validation.' }
docker compose @appCompose up --build --no-recreate -d --wait
docker compose @appCompose ps -a
```

Use `http://127.0.0.1:8080` for the site and `http://127.0.0.1:8001/docs` for Swagger. The local Compose ports are bound to loopback. For rollback, stop only the containerized API and frontend, then resume the original Vite and Uvicorn commands. Preserve the existing volume and avoid `down -v`. The PostgreSQL initialization script will not change passwords on a populated volume. Compose credentials are available to trusted Docker operators at runtime. Image builds do not include them.

### Migrations for the non-Docker backend


```powershell
Set-Location 'C:\path\to\AI-Travel-Planner\backend'
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Project database migration failed.' }
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Complete offline regression suite

Keep the project PostgreSQL container running on loopback port 55432. From `backend`, install the locked dependencies if needed and run pytest. The runner accepts a process-local `TRAVEL_TEST_DATABASE_URL` for the dedicated test database. Otherwise it derives that URL in memory from the local project's `DATABASE_URL`. It rejects other databases, roles, hosts, ports, and URL options before collection.

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -B -m pytest -q
```

The runner migrates and cleans up disposable schemas inside `ai_travel_planner_test`. It pins PostgreSQL connections to the test database, disables the settings dotenv loader, clears provider credentials from the test environment, enables fake AI, and blocks unexpected external networking. Provider adapter tests use synthetic credentials and mocked transport. No real provider key is required.

From `frontend`, run the queue tests and the TypeScript and Vite build:

```powershell
npm.cmd test
npm.cmd run build
```

Then return to `backend` and run the browser regression. The combined runner starts a disposable API and a local browser fixture. Ports 8004 and 5184 must be free. The pinned Playwright driver uses installed Edge on Windows. On Ubuntu, run `npx --no-install playwright-core install --with-deps --only-shell chromium` from `frontend` first. Set `EDGE_BINARY` to use a different installed Chromium executable. Playwright manages a fresh browser profile and connects over a pipe without opening a DevTools port.

```powershell
.\.venv\Scripts\python.exe -B tests/run_itinerary_browser.py
```

The offline checks cover authentication, owner and role denial, itinerary and budget editing, the assistant, admin management and reports, and PDF downloads. The browser uses desktop and mobile emulation and local data. Live provider availability, external attraction data, real devices, and other browser engines are outside this run. Code coverage percentages were not measured.

The user accepted the automated results on December 1, 2026 without rerunning the commands manually. 156 backend tests and 261 subtests passed with zero failures or skips. Both frontend tests, TypeScript, Vite, dependency compatibility checks, and desktop and mobile Edge passed. Test database isolation and external networking safeguards passed. No application database records changed. No live Gemini requests were made and no Gemini quota was consumed. Accepted progress is 16 of 20 tasks (80%), with 103 of 128 original estimated hours completed and 25 remaining.

### GitHub Actions checks

The [CI workflow](.github/workflows/ci.yml) runs for pushes to `main` and pull requests targeting `main`. It uses one Ubuntu regression job for Alembic, backend tests, frontend tests and build, and the offline browser harness with Chrome. PostgreSQL runs on the runner with fresh masked credentials and the existing restricted test role. The backend and browser fixtures block external networking, and verification uses fake AI with attraction lookups disabled. No repository secrets are needed.

The workflow validates nonempty backend and frontend JUnit reports and rejects skipped, failed, and errored tests. Docker builds follow a successful regression run. The **Release eligibility** check requires successful results from both jobs. A failed, canceled, or skipped required job cannot produce an eligible result. This check reports CI eligibility. Deployment enforcement belongs to Task 19.

CI installs the Chromium headless shell paired with the locked Playwright driver. On startup failure, the harness reports known diagnostic categories, Chromium source locations and any available process exit status from a bounded section of the launch log. It keeps raw stderr and full system paths out of CI logs. Normal runs use the Chromium sandbox. The isolated Linux CI job permits one startup retry without the sandbox only when the first launch reports a recognized sandbox error. External request blocking and the loopback-only fixture remain active.

Run the regression commands above to reproduce the application checks locally. The CI Docker commands are `docker build --tag travel-ci-backend ./backend` and `docker build --tag travel-ci-frontend ./frontend`. To verify the decision script without GitHub, run these commands from the project root. The first exits successfully and the second must exit nonzero.

```powershell
python .github/scripts/ci_guard.py eligible success success
python .github/scripts/ci_guard.py eligible failure skipped
```

Task 18 was accepted on December 4, 2026. [GitHub-hosted CI run 47330323075](https://github.com/shatha-ghazal/AI-Travel-Planner/actions/runs/47330323075) passed **Application regression**, **Docker image builds**, and **Release eligibility** on `main` at `732b4477c15b2c7c3f8f05d29be6831de6fd1a72`. It ran in **3 minutes 30 seconds**, with **21 seconds** for the complete hosted browser smoke suite. Playwright Core 1.65.2 uses its paired Chromium over a pipe and preserves desktop, mobile, keyboard, and PDF download checks. CI uses fake AI, disabled attraction lookups, masked synthetic database credentials, and read-only repository permissions.

The user accepted the two earlier failed runs as evidence that the eligibility gate rejects failed prerequisites. The exact cause of their Chrome port-file timeout remains undetermined. Accepted project progress is **18 of 20 tasks (90%)**, with **116 of 128 original estimated hours completed** and **12 remaining**.

### Cloud release preparation

The cloud files are prepared for review. Cloud account setup, credentials, and deployment require separate approval. Keep using the existing local or Compose instructions for development. Do not copy local account, itinerary, conversation, or test database data into the portfolio deployment.

The manual workflow builds the approved frontend, verifies the free Render and unlinked Hobby Vercel targets, migrates Neon over a direct TLS connection, deploys the approved SHA to Render, and waits for its readiness response. It then publishes only the built frontend assets and rendered routing configuration to Vercel. The workflow checks Render's deployed commit, Vercel's deployment metadata and public release marker, a direct SPA link, and the protected API route through the same-origin proxy. The frontend contains no database, signing, Gemini, or deployment secrets.

#### Setup after approval

1. **Check billing first.** Use a personal, non-commercial Vercel Hobby project, a Render Free web service, and Neon Free. Confirm remaining limits and payment settings in each dashboard. Keep paid plans, add-ons, paid compute, and paid overages disabled. Use the included service domains. Render counts outbound traffic and build minutes. Its Free service sleeps after 15 idle minutes and may take about a minute to wake. The first request can time out or receive a loading page. Wait for readiness before retrying. Render disk changes are ephemeral. [Vercel Hobby](https://vercel.com/docs/plans/hobby) · [Render Free](https://render.com/docs/free) · [Neon Free](https://neon.com/blog/neon-free-plan-1-gb-per-project)
2. **Vercel.** In your Hobby scope, create an empty project without importing or linking Git. The [Create Project API](https://vercel.com/docs/rest-api/projects/create-a-new-project) also supports creating an unlinked project by supplying its name and team without a Git repository. Keep its root directory empty. In **Settings → Domains**, assign and verify the intended `.vercel.app` production domain. Confirm it belongs to this project before using it as an auth origin. If the dashboard cannot verify a domain before the first release, stop and resolve that setup before starting Render. Record the project and Hobby team IDs and the exact HTTPS origin.
3. **Neon.** Create a new Free project and database for the cloud application. Use the **Connect** dialog to copy the direct connection for the migration owner, then the pooled connection for a separate application login. Confirm both hosts point to the same project branch and database. Add `sslmode=verify-full&sslrootcert=system&channel_binding=require` to both URLs, replacing any weaker SSL options. Use the direct URL only for Alembic. Grant the application role connect access, schema usage, and the required SELECT, INSERT, UPDATE, and DELETE access on application tables, plus sequence usage. Use migration-owner default privileges for future tables and sequences. Create the runtime role without schema ownership or DDL rights. Enter credentials privately and URL-encode special characters.
4. **First Render creation.** Render starts an initial deploy when a new web service is created, even with later auto-deploys disabled. After separate approval of this first deployment, confirm successful main CI for the selected SHA and run the migration commands below against the new direct Neon URL before creating the service. Create a Docker **Free** web service linked to the approved repository on `main` at that same SHA. Use [render.yaml](render.yaml) as the settings template, with Docker context `backend`, Dockerfile `backend/Dockerfile`, port 8000, and health path `/health/ready`. Keep **Auto-Deploy → Off** and avoid ongoing automatic Blueprint sync or preview services. Set `DATABASE_CONNECTION_MODE=neon_pooled`, the pooled `DATABASE_URL`, a fresh `AUTH_JWT_SECRET`, `AUTH_COOKIE_SECURE=true`, and `AUTH_ORIGINS=["https://YOUR-PROJECT.vercel.app"]` in the Render dashboard. Keep fake AI and attraction lookups disabled for initial checks. Existing Gemini Free-tier and application quota rules apply if separately authorized later. [Render first deploy](https://render.com/docs/your-first-deploy)
5. **GitHub.** In **Settings → Environments**, create `production` when authorized. Restrict deployment to `main` and use required reviewers where available. Set environment variables `RENDER_SERVICE_ID`, `VERCEL_PROJECT_ID`, `VERCEL_TEAM_ID`, and `VERCEL_ORIGIN`. Add environment secrets `NEON_DIRECT_DATABASE_URL`, `RENDER_API_KEY`, and `VERCEL_TOKEN`. Use a dedicated Render workspace credential with the narrowest available deployment and read scope, and an expiring Vercel token scoped to the Hobby team. Do not add these values to repository files or frontend environment settings. Render holds the runtime credentials separately.
6. **Release.** After the selected commit has successful push CI on `main`, open **Actions → Manual production release → Run workflow** on `main`. Supply the full approved SHA and confirm the release only after reviewing free tiers and schema compatibility. The workflow checks the latest CI attempt for that SHA and all three required job conclusions. One production release runs at a time. Avoid concurrent dashboard deploys. Verify the final Render and Vercel timestamps and commit marker, then smoke-test login, refresh, direct navigation, and an authenticated API action with synthetic data.

For separately approved initial provisioning, use the approved checkout in `backend` with the direct cloud URL already set in a private shell. Set `DATABASE_CONNECTION_MODE=neon_direct`, then run:

```powershell
python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Migration failed' }
python -m alembic current --check-heads
if ($LASTEXITCODE -ne 0) { throw 'Unexpected schema revision' }
python -m alembic check
if ($LASTEXITCODE -ne 0) { throw 'Schema drift detected' }
```

#### Failure handling and rollback

- If CI fails, is canceled, or skips a required check, the release cannot enter the deployment job. Fix CI and obtain approval for the next SHA.
- If migration fails, inspect it privately and confirm the database revision. No deployment step will start. The workflow deliberately limits public migration logs to command outcomes.
- If Render fails or times out, inspect its deployment state and readiness before another attempt. The workflow stops before Vercel. If Vercel fails after Render goes live, the frontend and backend may temporarily be on different versions. Inspect both deployment IDs and the production marker before retrying. A canceled workflow does not cancel an already accepted provider deployment.
- Record the previously live deployment IDs and database revision before releasing. Keep migrations compatible with the previous application while the new version starts. Current revision `0008` adds a system-event table and index to `0007`. This task adds no schema revision. Future migrations that drop, rename, or tighten fields need an expand-and-contract plan or an explicitly approved recovery plan. Roll back the two app deployments only after confirming the previous versions can use the migrated schema. Keep the database revision in place and fix forward if compatibility is uncertain. Database downgrade or restore requires separate approval because it can remove data.

In another window, verify connectivity and liveness.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/health/live'
Invoke-RestMethod 'http://127.0.0.1:8000/health/ready'
```

Expect `ok` and `ready`. To simulate a connection failure, stop the API and start it from a separate PowerShell window with an unreachable test URL.

```powershell
Set-Location 'C:\path\to\AI-Travel-Planner\backend'
$env:DATABASE_URL = 'postgresql+psycopg://127.0.0.1:1/ai_travel_planner_test'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The liveness URL still returns HTTP 200. [Readiness](http://127.0.0.1:8000/health/ready) returns HTTP 503 and `{"status":"unavailable"}`. Close the test shell when finished to discard its environment override.

## Authentication

Set `AUTH_JWT_SECRET` in the ignored root `.env` before using authentication. Generate at least 32 random bytes and store the result directly in the file. The default allowed origins are `http://127.0.0.1:5173` and `http://127.0.0.1:8000`. For an HTTPS environment, set `AUTH_COOKIE_SECURE=true` and set `AUTH_ORIGINS` to a JSON array of exact HTTPS browser origins with no trailing slash. Auth version `0002` adds refresh-token history and rate limiting.

| Method and path | Behavior |
| --- | --- |
| `POST /api/v1/auth/register` | Accepts email and a 12–128-character password. Returns HTTP 201 and a regular account. Duplicate email returns 409. |
| `POST /api/v1/auth/login` | Accepts email and password for either role. Returns a five-minute JWT and sets an HttpOnly refresh cookie. |
| `POST /api/v1/auth/refresh` | Exchanges the cookie for a new JWT and rotates the cookie. Reusing an earlier cookie revokes that session. |
| `POST /api/v1/auth/logout` | Revokes the cookie's session, clears the cookie, and returns HTTP 204. |
| `GET /api/v1/auth/session` | Accepts an `Authorization: Bearer` access token and returns the active account's ID, email, and current role. |

Login, refresh, and logout require an allowed `Origin`. Auth responses use `Cache-Control: no-store`. The frontend stores access tokens in memory and restores the session from the HttpOnly cookie. Requests in one tab share a pending refresh. Web Locks serialize cookie changes across tabs on the same origin, and BroadcastChannel signals sign-in and sign-out without sending credentials. Use one frontend origin per browser profile during local development because cookies on the same host can be shared across ports while Web Locks are origin-scoped.

Sessions expire seven days after login. Within a 15-minute window, PostgreSQL limits registration to 5 attempts per IP and login to 20 attempts per IP and 10 per normalized email. A throttled request returns HTTP 429 with `Retry-After`. Behind a proxy, configure trusted forwarded client addresses so the IP limit uses the correct client.

To create an administrator intentionally, run the one-off command from `backend` in an interactive terminal after applying migrations. Enter and confirm the password at the hidden prompts. An existing email is refused.

```powershell
.\.venv\Scripts\python.exe -m scripts.seed_admin --email admin@example.com
```

Use the isolated integration suite to exercise authentication and the CLI with synthetic accounts. Swagger at `/docs` lists the auth routes. The automated suite checks database constraints, role and inactive-account enforcement, token expiry, concurrent refresh and replay, cookie controls, and the migration cycle.

### Profile API and manual account checks

Run the frontend at `http://127.0.0.1:5173` and FastAPI at `http://127.0.0.1:8000`. Vite forwards `/api` to FastAPI while preserving the browser origin. Apply migration `0003` before testing. Use a browser with Web Locks and BroadcastChannel on loopback or HTTPS. [Vite proxy configuration](https://vite.dev/config/server-options#server-proxy)

Send a bearer token to `GET /api/v1/profile` to view the current account’s profile, or to `PATCH /api/v1/profile` to update any of `name`, `interests`, `currency`, `lodging`, and `transportation`. Use `null` or a blank value to clear a field. Both roles can access only their own profile. The API rejects account identifiers, role changes, and security fields.

1. Open `/profile` in a fresh browser session and verify it redirects to Sign in. Choose Register, enter a synthetic email address and a 12–128-character password, and submit. Verify the success message. Try the same email again to check duplicate handling.
2. Sign in with the new account. Open Profile, edit the preferences, select **Save profile**, and reload. Confirm the saved values return and the session restores.
3. Open `/admin/users` as the regular account. Confirm it returns to the dashboard and the sidebar has no administration links.
4. Select **Sign out** from the sidebar or mobile drawer. Reopen `/profile` and confirm it requires sign-in. For cross-tab behavior, open the site in a second tab before signing out and verify it also returns to Sign in.
5. For the administrator check, use an already approved administrator account on the same sign-in page. Confirm it can open both Profile and `/admin/users`. The test suite also exercises administrator access with a synthetic account in a disposable schema.

Task 5 verification passed on November 26, 2026. All 12 backend tests passed. Alembic reported `0003` with no drift, and Swagger, OpenAPI, liveness, and readiness responded successfully. TypeScript and the Vite build passed. Desktop Edge and mobile emulation verified registration, profile persistence, page access by role, reload restoration, concurrent refresh, and logout across tabs.

## AI itinerary generation and regeneration

The authenticated `POST /api/v1/ai/itineraries` accepts either `{"trip": {...}}` with the planner fields or `{"trip_id": "...", "revision": 1}` for an owned saved trip. Both active roles can generate and regenerate their own trips. The endpoint returns a version-1 itinerary and a server-calculated budget summary. Saving a draft uses the existing trip API and saved revision. A stale saved revision returns HTTP 409 so the user can reload and review the current trip.

Generated days must cover the complete inclusive date range in order and include activities in all three periods. Each day must use the exact categories `attraction`, `transport`, and `dining` across those arrays and supply all five expense categories as decimal strings. A structurally valid response that omits a required daily category returns HTTP 502. Internal logs report `missing_daily_categories` with the day index and missing enum values. Timeouts return HTTP 504 and are accounted for separately. The backend computes all totals and rounds the daily average to cents. Over-budget drafts remain saveable. AI generation and saved-trip regeneration support 1–30 inclusive days. Use the manual synthetic preview for longer trips.

The planner accepts free-text destinations worldwide. Live Gemini generation and regeneration use the requested destination and trip preferences for 1–30 inclusive days in cities, towns, islands, regions, and other destinations. The prompt asks for real named places, local dining and transport, and clearly qualified alternatives when the model is uncertain. Verify AI-generated suggestions, estimated expenses, admission, availability, and opening hours independently.

Keep `AI_PROVIDER=fake` and `AI_GEMINI_FREE_TIER_CONFIRMED=false` in the ignored local environment for development and testing. The offline demo has deterministic fixtures for London, Paris, Kyoto, Dubai, and Abu Dhabi. This fixture coverage applies only to the fake provider. Other destinations can still use manual planning in offline mode. Live Gemini use requires separate approval.

A generation attempt uses one provider call and one atomic quota reservation. The shared daily limits are 50 per account and 300 application-wide and reset at midnight UTC. The shared 24,000-byte prompt and schema cap remains in effect. Itinerary-only settings default to 16,384 output tokens, a 128,000-byte validated response cap, and a 60-second provider transport timeout. Extraction retains its 2,048-token, 32,000-byte, 15-second defaults. A missing date, malformed day, truncation, or capacity failure yields an error and preserves existing drafts and saved trips. No live Gemini verification was performed for 30-day output.

### Gemini itinerary diagnostics

The itinerary request sends a smaller Gemini-compatible JSON schema. The server still validates complete date coverage, activity periods, and all five decimal expense amounts before returning a draft. The sanitized usage ledger distinguishes `request_rejected`, `sdk_error`, `truncated_output`, and `invalid_output`. Historical `provider_error` entries lack the detail needed to distinguish a provider API rejection from other failures.

The approved Rome retest reached Gemini and returned token usage. The backend rejected the returned content under invalid_output. The original record does not distinguish invalid JSON, schema validation, encoding, or the output byte cap. The backend now logs only a ledger request ID, fixed validation reason codes, and bounded allowlisted itinerary field paths. Paths use zero-based indices. For example, days.0.expenses.food:money_string_required identifies the field and the decimal-string rule. Unexpected field names and raw values are excluded. The configured 60-second SDK transport timeout is not a wall-clock request deadline.

After separate approval for a live retest, confirm the existing AI Studio project still shows Free tier and has available quota. Restart the local backend to load the updated code, then submit the original three-day Rome itinerary once. Review all dates and the EUR expense totals before saving. If it fails, inspect the newest sanitized outcome and token counts before requesting another attempt.

The user subsequently reported successful live Gemini generation for Rome, Barcelona, and Rodez, plus explicit save, reload persistence, regeneration, edits, and budget recalculation. The final review found no saved Rodez itinerary or 30-day trip in the configured application database. The sanitized ledger confirmed 11 successful Gemini itinerary operations and does not identify the destination or distinguish generation from regeneration. The user accepted Task 11 and waived independent database verification of the saved Rodez itinerary and the saved 30-day trip. Neither saved record was independently verified. The exact cause of earlier intermittent validation failures remains undetermined.

### Manual verification

1. Run the local FastAPI and frontend servers using the setup above. If an older local API process is running, restart that project process so it loads the itinerary endpoint. Keep the provider in offline mode. Sign in and open **Trip planner**.
2. Enter London, April 10 through May 9, 2030, one traveler, a USD budget of `100.00`, and an interest in gardens. Check that **Preview itinerary** still opens the manual synthetic example. Return to the form and choose **Generate AI itinerary**. Check the offline label, Hyde Park and other named places, all three periods on the first and last dates, the expense estimates, and the over-budget warning. Change the end date to May 10 and check the 31-day rejection. Reset the end date to May 9, try Rome, and check the offline coverage message. Return to the London draft to continue.
3. Use **Back to form** and **Return to AI draft** to review the same draft. Choose **Save trip** when ready, then refresh the saved details. Check the itinerary, budget summary, and offline label. To abandon a preview, choose **Discard AI draft**.
4. Open the saved trip, choose **Edit trip**, and select **Regenerate from saved trip**. Cancel and review the saved itinerary. Regenerate again, expand **Edit activity** or the daily expense controls, make a change, and choose **Save changes**. Refresh and verify the approved changes persisted.
5. Open the same saved trip in two tabs. Generate a draft in the first tab, then save a change in the second. Try **Save changes** in the first tab. Verify the conflict message and **Reload saved trip**, then check that the second tab's update is visible. Repeat the planner flow using Tab and Enter at desktop and narrow mobile widths.

### Automated verification

The worldwide destination regression used the real Gemini adapter with a mocked HTTP transport. It verified that Rome, Istanbul, Tokyo, Singapore, Barcelona, Amsterdam, Cairo, Sydney, the Isle of Skye, and Bath reached Gemini's structured request with their trip preferences intact. Sydney exercised all 30 days. The full backend suite passed 52 tests with zero skips, and TypeScript and the Vite build passed. No live Gemini requests were made.

The 30-day revision passed 51 backend tests with zero skips. Durations of 1, 7, 8, 14, 21, 29, and 30 days passed. A 31-day trip was rejected for generation and regeneration. TypeScript, Vite, `npm ls --depth=0`, and `pip check` passed. Swagger, OpenAPI, liveness, and readiness returned HTTP 200. Alembic remained at `0005` with no schema drift. Edge verified the offline workflow at 1440×900, 390×844, and 320×640, including 30-day generation, saved-trip regeneration, and cancellation. The tests used disposable PostgreSQL schemas.

Final acceptance used the latest 55 passing backend tests with zero skips and the user's reported live checks. Offline 30-day generation, saving, regeneration, and cancellation passed. Accepted project progress is 11 of 20 tasks (55%), with 62 of 128 original estimated hours completed and 66 remaining.

Use the [complete offline regression suite](#complete-offline-regression-suite) to rerun the combined Edge checks.

## Trip API

Migration `0004` adds the PostgreSQL `trips` table. It stores the trip and owner UUIDs, destination text, travel dates, traveler count, decimal budget, currency, interests, lodging, transportation, versioned JSONB itinerary, revision, and creation and update timestamps. The owner/date/ID index supports account-scoped listing. The owner foreign key cascades if the account is deleted.

Verified on November 26, 2026. All 17 backend tests passed. The application reached `0004` with unchanged account and profile rows and no schema drift. The upgrade, downgrade, and re-upgrade passed in a disposable test schema. The frontend build and live health, Swagger, and OpenAPI checks passed.

Final acceptance confirmed all 17 backend tests passed again and all nine manual Swagger checks passed, including expired authentication (401), stale revisions (409), and retrieval after deletion (404).

### Planner and My trips manual checks

1. Sign in and save a currency, interests, lodging, and transportation preference in **Profile**. Open **Trip planner** and check the defaults. Edit any prefilled field and confirm the form keeps your edit.
2. Try an end date before the start date or a budget with three decimal places. Confirm the form explains the error and moves focus to the first invalid field. Correct the input and choose **Preview itinerary**. Check the synthetic label and the morning, afternoon, and evening entries for each date. Choose **Save trip** only after reviewing.
3. Open **My trips**, reopen the synthetic trip, then reload or sign out and in to check persistence. If you have more than ten saved trips, use **Next** and **Previous**. Open **Edit trip**, change a field, and choose **Cancel edits**. Reopen editing, review and save a change, then verify it appears on the detail page.
4. Open the same synthetic trip in two tabs. Save a change in one tab, then try saving or deleting the stale copy from the other. Confirm the conflict message and choose **Reload saved trip**. Review the latest saved version before retrying. Reloading discards the unsaved draft.
5. Open **Delete trip** for the synthetic trip. Press Escape or choose **Keep trip** to cancel once, then reopen and choose **Confirm deletion**. Verify the trip disappears from the list. Repeat the navigation and form checks at a mobile width using the drawer and keyboard.

Task 7 automated verification passed in Edge at 1440×900, 390×844, and 320×640 using disposable PostgreSQL schemas. Checks included profile preference prefilling and stale-deletion protection. TypeScript, the Vite production build, and all 17 backend tests passed. Alembic reported `0004` with no drift.

Task 7 passed manual acceptance on November 27, 2026. The initial stale-deletion attempt unexpectedly deleted the disposable test trip. A subsequent attempt showed the expected conflict and **Reload saved trip** option. The cause of the initial outcome remains undetermined.

## Dashboard and expense estimates

`GET /api/v1/dashboard?timezone=Asia%2FDubai` requires an active bearer session. It returns the current profile name, local date, saved and upcoming trip counts and lists, and budget groups by currency. The browser sends its IANA time zone. The API defaults to UTC and returns 422 for an invalid zone. A trip is upcoming when its start date is on or after the local date. Both roles see only trips owned by the signed-in account.

Trip detail responses from create, retrieve, and update include an additive `budget_summary` field with the budget, five category totals, daily estimates, total estimated expenses, average daily expenses, remaining budget, and inclusive day count. Dashboard budget groups contain the same aggregate totals plus the trip count. The average divides total estimated expenses by the inclusive trip-day count and rounds half up to two decimal places. All monetary response values are decimal strings. Negative remaining amounts indicate overspending. Each currency is calculated separately.

To check Task 8 manually, use synthetic trips you can safely edit.

1. Set your name in **Profile**, then open **Dashboard**. Verify the welcome, links to saved trips, and counts of saved and upcoming trips.
2. Open a saved two-day trip, select **Edit trip**, set its budget to `2.00`, then select **Review changes**. Open each day under **Daily expense estimates**. Enter first-day amounts of `0.10`, `0.20`, `0.30`, `0.40`, and `0.50` in category order, with only `0.01` under **Other expenses** on day two. Try entering `0.251` once and verify validation prevents saving it.
3. Cancel once and verify the saved values remain. Repeat and save the valid amounts. Verify daily totals of `1.50` and `0.01`, a trip total of `1.51`, an average of `0.76`, and remaining budget of `0.49`. Reload and confirm the chart values match the table and itinerary activities are still present.
4. Save a second trip in a different currency and verify the dashboard shows a separate budget group. Try a zero budget with a positive estimate and verify the **Over budget** label.
5. Open the synthetic trip in two tabs. Save an expense edit in one tab, then try submitting the older draft in the other. Verify it offers **Reload saved trip** and shows the latest figures after you reload. Repeat the navigation and daily disclosure checks at a mobile width using the keyboard.

Task 8 passed automated and manual acceptance on November 27, 2026. All 22 backend tests passed with zero skips. TypeScript and the Vite production build passed, and Edge desktop and mobile emulation matched chart and table values to the API. Alembic reported `0004` with no drift, and both health endpoints returned HTTP 200.

Manual acceptance confirmed the personalized welcome, empty state, saved and upcoming trip counts, expense editing and persistence, rejection of `0.251`, cancellation, stale-edit recovery, and mobile and keyboard checks. All five expense category totals matched. The sample AED 2.00 budget had daily totals of AED 1.50 and AED 0.01, totaling AED 1.51, with an AED 0.76 daily average and AED 0.49 remaining. Separate AED and USD groups, zero budgets, negative remaining budgets, and the over-budget warning passed.

Restarting the existing FastAPI backend on port 8000 resolved the initial dashboard loading issue without code changes. The Task 7 stale-deletion observation remains unresolved. Task 8's automated and browser regression checks returned the expected conflict and preserved the trip.

## Task 9 AI provider and quotas

On November 27, 2026, the user approved Google Gemini `gemini-3.1-flash-lite` on the free tier. Google lists this model as stable with structured text output and free standard text input and output. The official Python SDK `google-genai==3.6.1` is pinned and was verified on Python 3.12 using mocked transport. Actual availability and quota for a particular project remain to be checked in Google AI Studio. [Model](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite) · [Pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) · [SDK release](https://pypi.org/project/google-genai/3.6.1/)

The internal service receives an authenticated account ID, a typed operation, a prompt, and a Pydantic response schema. The offline fake is the default. The Gemini adapter sends structured JSON requests to the fixed Gemini Developer API HTTPS host and validates returned content locally. It sets one transport attempt and disables redirects, automatic function calling, and SDK request recording. Timeout, input bytes including the schema, output bytes, and output token limits are configurable. Application defaults are 15 seconds for transport I/O, 24,000 request bytes, 32,000 response bytes, and 2,048 output tokens.

Revision `0005` adds `ai_usage_events`. Before provider work begins, a PostgreSQL transaction atomically reserves one request against both limits of 50 per active account and 300 across the application per UTC day by default. Regular users and administrators share this policy. Extraction, itinerary generation, regeneration, and assistant messages draw from the same allowance. Previously consumed requests still count. The settings are AI_ACCOUNT_DAILY_LIMIT and AI_APP_DAILY_LIMIT. Restart the backend after changing these settings or updating the defaults. The database clock determines the reservation day. A committed reservation remains counted for success, failure, timeout, and interruption. A process stopped before finalization may leave a `reserved` record. Preflight rejections do not reserve quota. Google separately applies project-level model limits such as RPM, input TPM, and RPD. Google's daily limit resets at midnight Pacific time. Check the actual project limits in AI Studio before any live request. [Google rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)

The ledger stores account and request IDs, provider, model, operation, UTC timestamp, duration, outcome, and available token counts. It excludes prompt text, responses, credentials, and raw provider errors. Missing counts remain null. When complete applicable text-token metadata is available, the ledger estimates paid-tier equivalence at USD 0.25 per million input tokens and USD 1.50 per million output and thinking tokens. Missing counts or unsupported token categories leave the estimate unknown. The paid equivalent is informational. A request eligible for the approved free tier is expected to cost USD 0.00. The service cannot inspect a key's billing status, so project-tier confirmation is required before activating the adapter. Google may use free-tier content to improve its products. Use only synthetic data for the smoke. [Google pricing and data use](https://ai.google.dev/gemini-api/docs/pricing)

### Verified live smoke and local configuration

The user ran the authorized synthetic smoke once with `gemini-3.1-flash-lite`. The CLI reported `Gemini smoke passed. Usage is available.` The user confirmed that this project's Google AI Studio Free tier allowed 15 requests per minute, 250,000 input tokens per minute, and 500 requests per day at acceptance. The user confirmed paid billing was neither authorized nor enabled. The current application limits are 50 requests per account and 300 application-wide per UTC day. Recheck project-specific Google limits before any future approved run.

For routine local development keep `AI_PROVIDER=fake` and `AI_GEMINI_FREE_TIER_CONFIRMED=false`. Both local and effective backend settings were verified at acceptance. Keep any Gemini key in the Git-ignored root `.env` or hosting secrets.

1. After separate authorization for one live request, use Google AI Studio to choose a project on the **Free** tier without linked billing. Confirm the exact model is available with a remaining request under its project RPM, input TPM, and RPD limits. Create a Gemini API key for that project and store it directly in the ignored root `.env`. [Google AI Studio API keys](https://ai.google.dev/gemini-api/docs/api-key) · [Active project limits](https://aistudio.google.com/rate-limit)
2. Set `AI_PROVIDER=gemini`, `AI_GEMINI_FREE_TIER_CONFIRMED=true`, and `AI_GEMINI_API_KEY` in the ignored local `.env`. Use the normal local registration flow to create the dedicated synthetic account `gemini-smoke@example.com`. The one-shot script uses that account's ordinary application quotas and records sanitized metadata.
3. The exact prompt is `Return a JSON object with destination "Kyoto" for a fictional two-day trip.` The response schema has one required string field, `destination`. The cap is **64 output tokens**. Expected cost is **USD 0.00** on the verified free tier. From `backend`, authorize and run one invocation with `./.venv/Scripts/python.exe -m scripts.gemini_smoke --approved-live-smoke`. Expect a success status and whether usage was available. Avoid rerunning a failed invocation without separate authorization for another request.
4. Restore `AI_PROVIDER=fake` and `AI_GEMINI_FREE_TIER_CONFIRMED=false` after the smoke.

Task 9 passed final acceptance on November 27, 2026. All 35 backend tests passed with zero skips in prior offline verification. TypeScript and the Vite build passed. The application database reached revision `0005` with no drift and preserved existing rows. Liveness, readiness, Swagger, and OpenAPI returned HTTP 200.

## Natural-language trip extraction

`POST /api/v1/ai/extract` accepts an active account's bearer token and a JSON body with a nonblank `text` field up to 2,000 characters. The response has `fields` and `ambiguous_fields`. Missing values are null, dates use ISO format, and budgets are decimal strings. The result is a suggestion for the planner. The request reserves Task 9 quota and records sanitized metadata.

The offline fake recognizes common explicit English constructions, including ISO dates, fully specified English calendar dates, day counts, named preference fields, and budgets with currency codes. The extraction service constrains provider suggestions to recognized evidence in the request. Relative dates, currency symbols without explicit codes, and competing values can require manual review. Unrecognized phrasing may leave fields unspecified. Duration alone leaves both dates blank.

1. With the backend and frontend running in offline mode, sign in and open **Trip planner**. Enter a manual interest and note your profile-backed lodging or currency.
2. Enter `Trip to Kyoto from 2030-04-10 to 2030-04-12 for three days with two travelers. Budget 950.10 USD.` and select **Extract trip details**. Verify the review and confirm the planner values stay as entered until you select **Apply extracted details**. Lodging should be unspecified in the review, and applying should keep the planner's existing lodging and interests.
3. Try `Three days.` and confirm the duration is shown with start and end dates unspecified. Dismiss the suggestions and confirm the request text and planner values are still present.
4. Try `Trip to Kyoto or Osaka next week. Budget $500.` and confirm the destination, dates, and currency require manual review. Try an invalid budget such as `Budget 2.001 USD` and confirm the error leaves your input intact.
5. Check the flow at a narrow viewport using the keyboard. Continue to the synthetic itinerary preview and verify saving is still a separate action.

Task 10 passed final acceptance. All 41 backend tests passed with zero skips. TypeScript and the Vite production build passed. Prior verification passed `pip check` and confirmed the authenticated endpoint in Swagger and OpenAPI. Liveness and readiness returned HTTP 200, and Alembic remained at `0005` with no drift. Effective configuration remained offline, the application ledger contained zero Gemini extraction records, and automated test writes used disposable schemas.

The user manually confirmed duration-only extraction, dismissal, ambiguous requests, invalid-budget handling, mobile responsiveness, and keyboard navigation. Complete extraction, preservation of existing planner values, and synthetic preview and save were verified by automated API and prior Edge browser checks at 1440×900, 390×844, and 320×640. Those flows had no independent manual confirmation.

| Method and path | Successful response |
| --- | --- |
| `POST /api/v1/trips` | HTTP 201 with the full trip, revision 1, and a `Location` header. |
| `GET /api/v1/trips?limit=20&offset=0` | HTTP 200 with the caller’s trip summaries ordered by start date and ID. Itineraries are available from the detail endpoint. |
| `GET /api/v1/trips/{trip_id}` | HTTP 200 with the full trip and itinerary. |
| `PUT /api/v1/trips/{trip_id}` | HTTP 200 with the full replacement and the incremented revision. Include the current `revision` in the request body. |
| `DELETE /api/v1/trips/{trip_id}?revision=1` | HTTP 204 with an empty body. Supply the current revision. |

An active bearer session is required. Both roles have the same ownership rules. Missing and non-owned trips return 404. Stale edits and deletes return 409. Reload the trip before deciding whether to retry. Invalid inputs return 422 without changing the stored trip.

Trips accept 1–100 travelers and 1–366 inclusive ISO calendar dates. Currency uses the profile currency list and is normalized to uppercase. Budgets and expense estimates are nonnegative JSON strings with up to two fractional digits, such as `"1500.10"`. The maximum is `"9999999999.99"`. Version 1 requires one itinerary day for each travel date, in order. Each day has morning, afternoon, and evening activity arrays. Daily expense estimates use `accommodation`, `food`, `transport`, `activity`, and `other`, with omitted amounts defaulting to `"0.00"`.

### Manual Swagger check

1. With migrations applied and FastAPI running at `127.0.0.1:8000`, open [Swagger UI](http://127.0.0.1:8000/docs). Use `POST /api/v1/auth/login` with an approved synthetic traveler account. Copy the returned access token into **Authorize** in your browser. If it expires, sign in again.
2. Use **Try it out** on `POST /api/v1/trips` and submit the example below. Expect 201. Copy the returned trip ID and note revision 1.
3. Run `GET /api/v1/trips` and `GET /api/v1/trips/{trip_id}`. Confirm the list includes the trip and the detail includes its itinerary.
4. Run `PUT /api/v1/trips/{trip_id}` with the same example, change the destination, and add `"revision": 1` at the top level. Expect revision 2. Repeat the same request and expect 409, then retrieve the trip to confirm the saved destination.
5. Delete only the synthetic trip you just created using `DELETE /api/v1/trips/{trip_id}` with revision 2. Expect 204 and then 404 on retrieval. Clear Swagger authorization when finished.

```json
{
  "destination": "Osaka, Japan",
  "start_date": "2030-04-10",
  "end_date": "2030-04-10",
  "travelers": 2,
  "budget": "1500.10",
  "currency": "JPY",
  "interests": "Museums",
  "lodging": "Hotel",
  "transportation": "Rail",
  "itinerary": {
    "version": 1,
    "days": [
      {
        "date": "2030-04-10",
        "morning": [{"title": "Visit the city museum", "category": "attraction"}],
        "afternoon": [],
        "evening": [],
        "expenses": {"activity": "12.10", "transport": "0.20"}
      }
    ]
  }
}
```

## Task 12 contextual travel assistant

Open **Travel assistant** from the workspace navigation. Conversations and messages are private to the owning account for both roles. To attach trip context, choose an owned saved trip when starting a conversation. If the trip is deleted, the thread remains available and its old proposals can no longer be opened.

The assistant uses the new question and up to 11 recent messages, with earlier message excerpts bounded to 500 UTF-8 bytes each. It uses the existing Gemini adapter and shared 50-per-account and 300-application-wide UTC daily quotas. The offline provider gives deterministic demonstration answers and can suggest a change to a daily estimate.

An assistant proposal can replace activity periods or update individual expenses for one day. Include an ISO date such as 2030-04-10 to target that date. The assistant uses the first travel day when the question omits a date. Review recalculates the proposed totals on the server. The trip editor allows changes before explicitly saving with the existing revision-checked trip API. Verify suggested attractions and estimated expenses independently.

| Authenticated endpoint | Operation |
| --- | --- |
| POST /api/v1/assistant/threads | Create a conversation with an optional owned trip ID |
| GET /api/v1/assistant/threads?offset=0 | List up to 50 owned conversations |
| GET /api/v1/assistant/threads/{id}?before={position} | Read up to 50 owned messages and optionally page backward |
| POST /api/v1/assistant/threads/{id}/messages | Send a question of up to 1,000 characters and append the answer after successful validation |
| GET /api/v1/assistant/threads/{id}/messages/{position}/proposal | Review an owned proposal at its saved trip revision |
| DELETE /api/v1/assistant/threads/{id} | Delete an owned conversation and its messages |

Alembic revision 0006 adds assistant_conversations and assistant_messages. The local application database is at 0006 with no schema drift. To prepare an existing local database, run the normal project migration command from backend. The schema uses foreign keys to clear attachments when trips are deleted and cascade message deletion when conversations are removed.

### Task 12 manual verification

1. Use a separately started offline verification instance with process-local `AI_PROVIDER=fake`, `AI_GEMINI_FREE_TIER_CONFIRMED=false`, and `ATTRACTION_LOOKUPS_ENABLED=false`. Use test accounts and a disposable saved trip. Sign in and open **Travel assistant**.
2. Start a private conversation without a trip and ask a question followed by a contextual follow-up. Refresh and reopen the thread to verify persistence. Sign in as a second account and confirm it cannot list or open the thread or access its proposal.
3. Start a thread, choose **Load saved trips**, and attach an owned disposable trip. Ask for a cheaper activity on one of its dates. Open the proposal, note the server-calculated estimates, then choose **Cancel edits** and verify the original trip.
4. Review the proposal again, edit an activity or expense and choose **Save changes**. Reopen the attached trip and confirm its revised totals. Try reopening the old proposal to check the stale revision message. Delete the conversation and confirm the trip is still available.
5. On disposable records, verify that deleting an attached trip leaves its thread available and makes its old proposal unavailable. Repeat the core send, review, cancel, and save flow at a narrow viewport using the keyboard. Record each result before requesting formal acceptance.

### Automated verification

All 62 backend tests passed with zero skips and provider networking blocked. TypeScript, Vite, npm dependency inspection, and pip check passed. The combined Edge workflow passed at 1440x900, 390x844, and 320x640. Liveness, readiness, Swagger, and OpenAPI returned HTTP 200, and assistant endpoints require bearer authentication. The application migration followed disposable migration tests, and read-only snapshots confirmed existing records were preserved. The user formally accepted Task 12 on November 30, 2026 after offline manual verification. Private conversation persistence, account isolation, owned-trip attachment, budget recalculation, cancellation, explicit saving, stale proposals and deletion behavior passed. The keyboard workflow passed at 390 x 844 with visible focus, reachable controls, no horizontal overflow and no keyboard traps. The fake provider returns deterministic answers. The manual run verified follow-up storage and did not exercise live Gemini. Accepted project progress is 12 of 20 tasks (60%), with 69 of 128 original estimated hours completed and 59 remaining.

### Live Gemini assistant recovery

Stage 2E sends an answer-only response schema unless a valid saved trip day is selected. Local validation keeps the 1,000-character answer limit, rejects unexpected proposals, and logs fixed diagnostic codes and allowlisted field paths. Proposals still require review and an explicit revision-checked save. The assistant uses the existing Gemini model with a 25-second upstream deadline, 30-second transport timeout, and a single attempt without automatic retries or model fallback.

Stage 2F verified five successful `gemini-3.1-flash-lite` assistant reservations and one timeout reservation. The first Dubai answer passed validation and was stored as a complete turn in an unattached conversation without a proposal. It addressed the travel constraints and stayed within the AED 150 group ceiling under either interpretation of the item estimates. The reply could have stated the per-person or group basis explicitly. The user confirmed relevant answers to different questions. Longer answers in the 4,000–6,000-character range and broader capability testing are optional future work. The original roadmap continues with Task 13 after approval.

## Task 13 administration and destination catalog

**Users** provides paginated search and role and status filters. Deactivation revokes sessions and records an audit event in the same transaction. Reactivation requires a fresh sign-in. The API blocks self-deactivation.

**Destinations and recommendations** manages catalog entries with unique names and required recommendation text. Both signed-in roles can use the catalog to fill the editable planner destination. Editing or deleting an entry preserves existing saved trips.

### Task 13 manual verification

1. Restart the local backend with its existing settings. As an administrator, find a disposable traveler in **Users**. Try the role and status filters and verify that your own row has no deactivate action.
2. Sign in as the traveler in a separate browser profile. Cancel one deactivation and then confirm another. Refresh the traveler workspace to verify the old session loses access. Reactivate the traveler and sign in again.
3. Add a disposable destination. In the traveler planner, open **Destination recommendations**, select the entry, and save a disposable trip using the manual preview. Edit and then delete the catalog entry. Reopen the planner after each change and verify the saved trip retains its destination and itinerary.
4. As a traveler, open `/admin/users` and `/admin/destinations` directly. Both should return to the dashboard. Repeat the administrative form workflow at a narrow viewport using the keyboard.

All 140 backend tests, two frontend queue tests, TypeScript, Vite, and offline desktop and mobile Edge checks passed. Revision 0007 was verified in a populated disposable schema before application migration. Alembic found no schema drift, and all eight existing application tables matched their pre-migration snapshots. The user accepted Task 13 using the manual checks they completed and the automated results. Individual manual outcomes were not supplied, and remaining manual checks were intentionally skipped. The live attraction photo spot check remains outstanding and is outside Task 13 acceptance. Accepted progress is 13 of 20 tasks (65%), with 81 of 128 original estimated hours completed and 47 remaining.

## Task 14 admin analytics and system activity

**Analytics** reads `GET /api/v1/admin/analytics?months=6`. Select a period to view UTC monthly trends, aggregate saved trips and registrations, sign-in sessions, AI quota reservations, outcomes, and token coverage. Successful AI itinerary operations count generation and regeneration. Saved-trip trends use currently retained records. Popular destinations require at least three distinct owners.

Daily and monthly USD figures estimate paid-rate equivalents for live-provider requests with known pricing. The page shows the number of priced requests and marks missing totals as unavailable. These figures do not measure actual charges. Daily estimates cover up to 30 days within the selected period.

**System and audit activity** reads `GET /api/v1/admin/activity`. Filter by `kind`, `code`, `since` (inclusive), or `before` (exclusive). Filters use UTC dates. Both reporting endpoints require an active administrator session. Revision 0008 stores fixed system failure codes and HTTP status values. Historical audit and AI failure records appear from their existing tables. System failures are captured from the time the updated backend starts, while the database is available.

### Administrator dashboard follow-up

**Admin dashboard** uses the existing analytics API for the current UTC month and the activity API for the five latest events. It shows account and trip counts, AI usage and reservations, today's and this month's estimated USD costs with coverage, and privacy-filtered popular destinations. Each request can be retried independently. Quick links open the four detailed administration pages.

The follow-up passed 143 backend tests, two frontend queue tests, TypeScript, Vite, and desktop and mobile Edge checks. The user accepted it on November 30, 2026 after verifying the dashboard and all four quick links. Mobile responsiveness, administrator access restrictions, and the remaining detailed checks were accepted on the automated evidence.

### Task 14 manual verification

1. Restart the backend using its existing configuration. Sign in as an administrator and open **Analytics**. Change the reporting period and check the KPI cards and monthly charts. Expand both cost sections and verify the USD estimate wording and coverage counts.
2. Open **System and audit activity**. Filter by **Administrative audit** and one catalog or account action. Apply a UTC date window and try a filter with no matches. Use existing events for the check.
3. Sign in as a traveler and open `/admin/analytics` and `/admin/activity` directly. Both should return to the dashboard. As an administrator, repeat both pages at desktop and mobile widths using the keyboard.

Offline checks passed 143 backend tests with zero skips, two frontend queue tests, TypeScript, Vite, and Edge at 1440 × 900, 390 × 844, and 320 × 640. The 0008 migration passed in a populated disposable schema before application migration. Alembic found no drift, and all ten pre-existing application tables matched their pre-migration snapshots. Task 14 was accepted on November 30, 2026. The user confirmed backend startup and health checks, both admin reporting pages, and administrator access restrictions. The user accepted automated evidence for mobile responsiveness and the remaining detailed checks, which were not repeated manually. Accepted progress is 14 of 20 tasks (70%), with 88 of 128 original estimated hours completed and 40 remaining.

## Attraction photographs and USD admission

The December 1 corrective follow-up lets a locale-specific destination article fall back to a bounded alternate edition when the first article does not establish a supported place type. Country qualifiers also recognize compact forms of explicitly published dotted aliases. Exact article identity can distinguish candidates with different structured types, but the selected attraction still needs independent locality evidence. Unresolved identities retain their placeholders.

Controlled live resolver checks returned licensed photos for Burj Khalifa, Sagrada Família, Park Güell, Gothic Quarter, Acropolis Museum, and Tokyo National Museum. All six thumbnails loaded in isolated Edge. Existing cards without stored photos can request enrichment without itinerary regeneration.

The delivery follow-up serves positive cache hits before the Wikimedia lookup slot. Photo responses expose a fixed `X-Photo-Outcome` and a `Retry-After` header for busy, throttled, or upstream backoff outcomes. A visible card retries once for guidance up to ten seconds. Longer backoff periods suppress automatic retry. A failed stored image permits one lookup excluding that URL from the verified candidates. Generic, unresolved, and unsuccessful replacements retain placeholders.

The December 4 corrective follow-up uses independently verified destination context to compare accented, apostrophized and city-qualified names. A bounded qualified search can supplement localized and article discovery. Geographic checks include current administrative and direct-location claims. Shared country or a broader administrative region alone cannot prove exact locality.

When a verified attraction has no usable Wikidata image, the visible-card resolver can query at most two Commons candidates by exact structured depicts (P180) entity ID. The resolver checks the candidate's own depicts statement and the Commons file page ID before applying the same image, attribution and license validation as for P18. It stays within existing time, request, backoff and response-size limits. Coverage depends on public identity and media evidence. Ambiguous identities and missing licensed matches still show a placeholder.

The user accepted the corrective follow-up on December 4, 2026 based on the automated regression and controlled live evidence. Full signed-in browser photo verification was skipped at their request. Worldwide coverage is not guaranteed. Ambiguous identities, unconfirmed geographic evidence, and lookup deadlines can leave placeholders. The missing diagnostic lookup ID remains unresolved.

For signed-in local verification, open the saved trip from a loopback URL and inspect visible attraction cards without regenerating or saving. Set `sessionStorage.setItem('attraction-photo-diagnostics', '1')` in the same browser tab before reloading. Check that the photo request actually sends `X-Photo-Diagnostics: 1` and record the response's `X-Photo-Lookup-Id` and `X-Photo-Outcome` in DevTools Network. Correlate the lookup ID with the backend terminal. The diagnostics gate requires both the request host and peer to be loopback.

The itinerary displays admission and budget enrichment from `POST /api/v1/trips/attraction-preview?include_photos=false`. Visible attraction cards request optional photographs independently from `POST /api/v1/trips/attraction-photo`. Both routes require an active session. The legacy combined preview remains available by omitting the query flag. Generated and regenerated drafts, saved trip views, and assistant proposal review all use the same card. Progressive photos are display-only and can be fetched again when a trip is reopened. Previously saved photo metadata can still be displayed.

Select **Preview itinerary** for a manual draft, or **Edit trip → Review changes** for a saved trip. Each morning, afternoon, and evening period has **Add activity** and each entry has a collapsible **Edit activity** panel. Edit the title, description, or category there, or select **Remove activity**. Each period can have zero to eight entries. Changes remain in the draft until you select **Save trip** or **Save changes**. For a live browser check after approval, create an Athens, Greece manual draft, name an activity **Acropolis Museum**, set its category to **Attraction**, and scroll its card into view. Verify the photograph, credit, Commons and license links, per-person and group admission, and the activity budget. Changing the title or category clears the old attraction details. The editor applies enrichment only to the matching draft and recalculates the budget with current expenses.

For the offline Edge regression on Windows, build the frontend and run `.\.venv\Scripts\python.exe -B tests/run_itinerary_browser.py` from `backend`. It uses ports 5184, 8004, and 9226, a disposable test schema, fake AI, and mocked attraction photos.

Each progressive photo request starts by acquiring shared qualified destination evidence before searching for the attraction. The cold selective path resolves an exact Wikipedia article or explicit redirect, checks current Wikidata place and country claims, and retains administrative containment separately. Independent attraction-linked verification remains available when the shared check cannot resolve the destination. Different cards reuse successfully verified scope through the existing bounded cache. Wikidata searches for the exact attraction name or alias. For qualified destinations, it checks whether the already-linked city or region matches an exact-name destination candidate. A single country qualifier can be verified from that country's labels and aliases when the attraction, linking location, and destination agree. The attraction and linking location must independently provide undated evidence. The destination may corroborate it with a preferred start-only claim when the entire represented Gregorian day, month, or year has passed in UTC. Deprecated, ended, point-in-time, and unverified start dates do not qualify. The bounded resolver handles inconclusive paths and additional qualifiers. A photograph requires a unique attraction with structured location evidence. Use a qualified destination such as Athens, Greece or Paris, Texas, USA when names are shared. Commons supplies the image file, photographer credit, source, and license. Ambiguous matches, incomplete records, missing credits, and unavailable images use a placeholder.

Enable Wikimedia lookups by setting WIKIMEDIA_CONTACT to a real operator email or public contact URL in the ignored local environment before starting the backend. ATTRACTION_LOOKUPS_ENABLED=false disables external lookups. Calls use fixed HTTPS endpoints, no redirects, bounded response sizes and time budgets, per-process caching, and throttling. Only explicit trip saves persist the signed attraction metadata. Existing saved itinerary views can show transient enrichment until a user saves their edits.

There is no general free official admission feed. The initial catalog contains source-checked admission for the Acropolis Museum in Athens and the Smithsonian National Museum of Natural History in Washington, D.C. Catalog entries retain their verification date and expire after 90 days pending another check. Other attractions show Entrance price not verified. A resolved Wikidata official website can be shown separately. Variable admissions are not presented as fixed amounts.

Entrance prices and group costs are displayed in USD. The record preserves the original amount and currency, the exchange rate and source, its reference date, and the conversion date. ECB reference rates through Frankfurter are used when available. Missing USD rates are labeled USD price unavailable. Free admission is shown as Free — $0.00 USD per person. The group estimate applies standard admission to every traveler and rounds after multiplication.

The trip budget stays in its selected currency. Known fixed admission converted into that currency sets a daily activity minimum. The estimate and minimum are compared, so tickets already included in the estimate are not added twice. Repeated copies of the same admission are counted once per day. Unknown or unconvertible charges can make a budget incomplete. This enhancement adds no migration or dependencies.

### Photograph enhancement acceptance

Formally accepted on November 30, 2026 with documented limitations. All 131 backend regression tests passed with zero failures and zero skips. Automatic worldwide attraction photograph discovery uses geographic verification, verified destination caching, identity corroboration, attribution and licensing safeguards. Tokyo National Museum passed the latest controlled positive control (`e0082a69`). Senso-ji lookup `8e8702d1` returned HTTP 200 with a null photograph and website. The final Senso-ji diagnostic logs were not reviewed because the user elected to discontinue photograph testing. Complete worldwide coverage is not guaranteed. Unverified or ambiguous attractions retain their placeholders. No further photograph testing is required for this acceptance.

Photo enrichment uses batches of up to eight Wikidata IDs and reuses searches and entity results during each preview. Validated destinations, matched attraction identities, and licensed Commons metadata are cached in process. A later preview can retry Commons without repeating identity resolution. Each geographic traversal is limited to four hops and 64 entities. One preview at a time per backend process can make external calls. Within a preview, Wikimedia requests are sequential and spaced at least 200 ms apart. The photo lookup budget is 32 requests and a ten-second elapsed-time cutoff. Connections allow up to two seconds and reads up to 3.5 seconds per I/O operation, clipped to the budget remaining when a request starts. A synchronous I/O operation already in progress can finish after the cutoff.

Photo image URLs require HTTPS and the exact hostname `thumb.wikimedia.org` or `upload.wikimedia.org`. Source links require `commons.wikimedia.org`, and license links require an approved Creative Commons hostname. The backend rejects invalid metadata and logs field and validation codes without logging returned URLs, names, or attribution text.

An oversized Wikidata singleton is retried using the claim properties required by its current lookup stage and a separate labels-and-aliases request when needed. The backend remembers oversized entities and caches the resulting projections. It also shares destination candidates, qualified destination results, and in-flight photo requests within the process. Failed destination resolutions and completed browser photo misses have a short cooldown. Exact name and geographic checks still gate Commons. Recognized activity prefixes and bounded multilingual searches supply alternate name candidates. AI drafts request proper names in attraction titles and put visit suggestions in descriptions. This applies to destinations worldwide without registration.

Photo lookups check the qualified destination cache before traversing attraction geography. Independent destination resolution is coalesced, and successful Wikidata facts are shared by entity and property for one hour in a bounded process cache. A failed follow-up request leaves the successfully retrieved facts available. A cached destination failure reports the cache stage and preserves the original reason. Verified current country evidence can eliminate contradictory candidates. Competing unresolved candidates keep the placeholder.

For qualified destinations with a single country qualifier, a crowded or empty Wikidata name search can use one bounded Wikipedia article search scoped to the attraction and destination. Country hints can select a localized search when English Wikidata discovery misses. Japanese Han-script requests use Japanese for a Japanese destination. Country hints guide discovery without restricting destination coverage. A sole localized search result can be checked against exact Wikidata labels or aliases before geographic verification. Eligible Wikidata query or language errors can take the same path once. MediaWiki overload and rate-limit responses trigger backoff. Article titles and Wikidata-verified aliases allow Latin accent variants. When multiple articles qualify, the resolver resolves qualified destination evidence once, batches missing country labels and aliases, and shares selective claims and administrative parent decisions across candidates. The geographic check distinguishes verified membership, contradictory evidence, and insufficient evidence. An unresolved rival leaves the placeholder and can end the lookup before expensive traversal of other candidates. It accepts a photograph only after verifying a unique attraction and its administrative path to the destination. It keeps the placeholder for unresolved competing candidates. Only images associated with the verified entity are eligible for Commons lookup. The resolver validates the license identifier and version against a recognized Creative Commons path and canonicalizes supported legacy URLs. It may try another associated image within the same request budget. Discovery leaves one upstream request available for Commons and shares the existing overall counter and ten-second deadline.

If a plausible rival lacks usable direct administrative evidence, the resolver can check one current, unambiguous Wikidata venue link using existing cached evidence first. A venue still needs independently verified geography. Conflicting current claims and unresolved plausible candidates keep the placeholder. Cached localized names and exact reviewed source URL matches help order checks. Only explicitly incompatible entity types can rule out a candidate on type evidence. A cached broad destination failure still permits independent linked-location verification.

For local diagnostics, set `sessionStorage.setItem('attraction-photo-diagnostics', '1')` in the loopback site's browser console. In DevTools Network, open an authenticated `attraction-photo` request and match its `X-Photo-Lookup-Id` response header to the backend log. The opt-in log includes cache counters, candidate decisions, destination reuse, shared administrative parents, unresolved rivals, Commons reservation outcomes, batch sizes, property codes, traversal depth, timings, fixed search-language tags, and allowlisted MediaWiki error classifications. Stage `calls` count transport attempts and reconcile with the overall request count. Stage `blocked` records attempts stopped locally before transport. Clear the setting with `sessionStorage.removeItem('attraction-photo-diagnostics')`.

For a controlled lookup after separate live approval, use an authenticated local API client to send one `POST /api/v1/trips/attraction-photo` with `X-Photo-Diagnostics: 1` and `X-Photo-Request-Limit: 12`. The cap header is accepted only over HTTP loopback in the local cookie configuration, and 12 is its only supported value. Confirm the response echoes `X-Photo-Request-Limit: 12` and use `X-Photo-Lookup-Id` to find the matching backend log. The single counter covers failed requests, article discovery, Wikidata fallback, and Commons. The deadline is still ten seconds. An exhausted diagnostic returns the normal photo placeholder and logs `diagnostic_request_limit`. Completed caches can reduce the request count, and in-flight lookups only coalesce with the same cap. Requests without the cap header retain the normal 32-request limit.

The captured Japanese Wikipedia response for the English title Tokyo redirected to TOKYO, a disambiguation page. Greek Wikipedia returned a missing page for Athens. After an unusable article response, the resolver can try one exact title in an alternate edition selected from the input script and destination language hints. It does not try another edition after a successful article, network failure, API error, or backoff. Both editions share the five-attempt destination allowance. A usable result still requires independent geographic verification. The shared path can fall back to the attraction-linked resolver. Alternate-edition success remains unverified live. All 128 backend tests passed with zero skips, both frontend queue tests passed, and TypeScript, Vite, offline Edge and Alembic checks passed.

When a sole alias match fails locality verification, the resolver can check descriptor-bearing candidates from the same search response against the verified destination. With one verified geographic match and unresolved rivals, a bounded exact Wikipedia article check can corroborate the same entity when Wikidata independently provides the exact name or alias. Multiple geographic matches or an article mismatch retain the placeholder. The article check uses the existing request budget and does not substitute for locality evidence. Current administrative traversal excludes ended, future, deprecated and invalid claims while retaining eligible preferred and normal links. This follow-up passed all 131 backend tests, both frontend queue tests, TypeScript, Vite and offline Edge. Alembic remains at revision 0006 with no schema drift. Live Senso-ji photo availability remains unconfirmed.

The shared-destination follow-up replays the observed Tokyo scope conflict, Paris response-size limits, and Picasso rate limit with sanitized fixtures. In synthetic Tokyo and Paris attraction links, the progressive path used 8 cold requests and 3 for a different card sharing the same destination. The selective stage accounts for up to five requests inside the existing photo lookup budget. Observed evidence covers the destination records; the attraction links, images and English-to-Japanese redirect in the success fixtures are synthetic. Picasso structured identity remains unverified. All 123 backend tests passed with zero skips, along with both frontend queue tests, TypeScript, Vite and offline Edge at 1440x900, 390x844 and 320x640. Alembic was at revision 0006 with no schema drift.

Photo and admission requests can finish independently. The cards distinguish loading, unavailable information, and verified results. Known generic suggestions and titles being edited do not request photos. Missing Wikimedia evidence or an exhausted lookup budget still leaves a placeholder. Verified admission coverage remains limited to reviewed sources.

The website renders the itinerary before enrichment. A serial browser queue deduplicates visible photo requests and aborts work when the final visible subscriber leaves or edits the activity. The browser discards late results for changed activities. An upstream request already running in the synchronous backend can finish within its lookup budget after the browser cancels. The backend admits one Wikimedia lookup per process at a time. Busy or failed requests can leave placeholders until a later view. Photo diagnostics report fixed stages and reasons, lookup call counts, elapsed milliseconds, and an overall request count. ECB exchange-rate requests have a separate two-second budget. Successful pairs are cached in process, refreshed after one hour, and can be reused after a failed refresh for up to seven UTC calendar days from the published rate date.

When a fixed admission charge cannot be converted to the trip currency, the budget response reports `unconverted_admissions`, the known expense subtotal, and a null `remaining_budget`. The website labels the expense estimate as partial and retains the original official admission amount and currency. Currency diagnostics record reason codes and counts.

### Task 15 PDF export

From **My trips**, open an owned saved trip and select **Download PDF**. The owner-scoped endpoint is `GET /api/v1/trips/{id}/pdf`. Both account roles can download their own trips. The A4 portrait export includes the saved daily activities and transportation, daily and total estimated expenses, and remaining budget. Stored admission includes USD per-person and group prices where available, verification dates and statuses, and clickable official links. Budget totals use the trip currency. A known unconverted admission marks the estimate incomplete. Prices can change. The PDF excludes attraction photographs and uses no live enrichment or AI.

Included fonts cover Latin, Greek, Cyrillic, and Japanese. Other scripts may have missing glyphs or incorrect shaping. See the [bundled font and license notes](backend/app/assets/fonts/README.md).

**Manual verification** — Restart the backend using its current settings after installing the updated dependency lockfile if needed. Download one short saved trip and one longer trip. Open the PDFs and check the filename, wrapping, page breaks, daily activities and budget totals against the saved trip. If verified admission is stored, check the USD labels, date, and official link. Use the keyboard to download at a mobile width. With another account, verify the PDF endpoint returns 404 for a trip it does not own.

All 147 backend tests passed with zero skips, along with the frontend queue suite, TypeScript, Vite, pip check, and offline Edge. A one-day and a 30-day synthetic export were visually inspected. Task 15 was accepted on December 1, 2026. The user confirmed backend startup, PDF download and opening, itinerary content, and budget figures. The user accepted the automated and visual evidence for long itineraries, page breaks, mobile downloads, ownership restrictions, and admission links without repeating those checks manually. Accepted progress is 15 of 20 tasks (75%), with 97 of 128 original estimated hours completed and 31 remaining.

### Verification

All 70 backend tests passed with zero skips, including all 62 previous cases. External provider networking was blocked. The browser fixture verified the free and group USD labels, unavailable-rate fallback, official links, and existing itinerary and assistant workflows at desktop and mobile widths. TypeScript, Vite, dependencies, API health, and the unchanged Alembic revision 0006 passed.

Source references are [Acropolis Museum admission](https://www.theacropolismuseum.gr/en/plan-your-visit), [Smithsonian admission](https://naturalhistory.si.edu/visit), [Frankfurter rate documentation](https://frankfurter.dev/), and the [Wikimedia User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:User-Agent_policy).
