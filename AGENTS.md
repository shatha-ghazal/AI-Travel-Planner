# AI Travel Planner project instructions

Build a full-stack GitHub portfolio application that demonstrates Python, frontend and backend development, generative AI, and DevOps. Read [PLAN.md](PLAN.md) for architecture, [TASKS.md](TASKS.md) for implementation and acceptance criteria, and [PROGRESS.md](PROGRESS.md) for current status.

## Technology stack

- Frontend — React, TypeScript, semantic HTML, CSS, Vite, and React Router.
- Backend — Python 3.12, FastAPI, versioned REST, Pydantic, SQLAlchemy, psycopg, Alembic, and Swagger/OpenAPI.
- Data and security — PostgreSQL, JWT access tokens, Argon2id password hashing, session revocation, RBAC, owner-scoped resources, and environment-managed secrets.
- AI — one explicitly approved OpenAI or Gemini adapter behind a provider interface. Demonstrate LLM inference, prompt engineering, natural-language extraction, conversational context, structured JSON, response validation, error handling, throttling, and usage and cost estimates.
- Delivery and testing — ReportLab, pytest, frontend and browser checks, Docker, Docker Compose, Git, GitHub, and GitHub Actions. Approved hosting targets are Vercel, Render, and Neon.

## Product requirements

- Regular users and administrators share the login page and visual theme. Registration always assigns the regular role. Create administrator accounts through a secure one-off seed command.
- Users can register, log in and out, edit their personal details and travel preferences, and see a welcome message, saved and upcoming trips, and budget summaries.
- The planner accepts destination, start and end dates, traveler count, total budget, currency, interests, lodging, and transport preferences. It also extracts available trip details from ordinary sentences and presents them for review.
- Generate day-by-day plans with morning, afternoon, and evening activities, attractions, dining, transport, and daily and total estimates. Users can save, view, edit, delete, and regenerate their own itineraries.
- Display accommodation, food, transport, activity, and other expenses, total estimated expenses, and remaining budget with an accessible visualization. Export trip details, daily activities, and budget summaries as a PDF.
- The contextual assistant answers travel questions, recommends destinations and alternative activities, suggests lower-cost options, and proposes modifications to a trip for explicit user approval.
- Administrators retain regular features and can search and filter accounts, activate or deactivate users, manage destinations and recommendations, and view saved and generated trip counts, popular destinations, monthly trips, sign-ups, application usage, AI outcomes and token usage, and daily and monthly estimated AI costs. Show administrative audit activity, system errors, and AI failures.
- Enforce permissions in the API. Hide admin links from regular users. Expose aggregated trip statistics to administrators and keep personal itineraries private.
- Provide connected navigation, separate login and registration pages, regular and admin dashboards, a left sidebar and mobile drawer, form validation, loading indicators, success and error feedback, and accessible keyboard interaction.

- Display source-checked attraction admission in USD on the website and in the future PDF, while retaining original currency and reference-rate provenance. Use attributed Wikimedia photos on the website when confidently matched. Keep the PDF portrait, compact, and free of photos, and include clickable official admission links and verification dates.

## Restrictions

- Exclude Google Maps, interactive maps, GPS, live navigation, reported-content management, real flight and hotel bookings, and payments.
- Label AI-generated costs as estimates and AI-generated opening hours, recommendations, and suggestions as unverified in the UI and PDFs. Use synthetic demo data.
- Keep provider keys, database credentials, and production administrator passwords out of code, logs, and the frontend. Apply shared AI limits of 50 requests per account and 300 application-wide per UTC day. Keep prompts and private trip content out of operational telemetry.
- Use hosted inference. PyTorch, TensorFlow, and custom model training are outside scope.

## Development workflow

1. Work on one explicitly approved implementation task at a time. Before each task, read all four root project documents, review relevant code, and explain the implementation approach.
2. Verify existing installations before proposing any development-tool installation or change. Request approval before making it. Preserve the existing local PostgreSQL instance and other projects' data. Obtain explicit provider approval before starting Task 9.
3. Keep frontend and backend separate. Reuse shared components and services, preserve existing behavior, and keep changes within the active task.
4. Run the required checks and fix task-related failures. Report changed files, programming concepts, manual verification steps, and unresolved issues. Update TASKS.md and PROGRESS.md. Check off a task only when all its required tests and acceptance criteria pass.
5. Stop after each task and wait for approval of the next task. Obtain explicit separate authorization before committing, pushing, or deploying.
