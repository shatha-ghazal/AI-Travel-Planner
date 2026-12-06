# AI Travel Planner – Full-Stack AI-Powered Web Application

**Live website:** [AI Travel Planner](https://ai-travel-planner-sooty-three.vercel.app)



## Project description

A personal full-stack AI-powered travel planning application designed, developed, and deployed to help travelers create personalized itineraries based on destinations, budgets, interests, and preferences. It combines a contextual AI Travel Assistant, expense management, attraction recommendations and optional photographs, saved trips, PDF export, secure authentication, and administrative analytics.


## User Types

The application supports two types of users:

- **Regular User:** Can register and log in to generate personalized travel itineraries, use the AI Travel Assistant, manage budgets, save trips, and export itineraries as PDF documents.
- **Administrator:** Has additional access to user management, destination management, administrative analytics, and system monitoring.

Administrator login credentials are kept private for security purposes. Administrator demonstrations are available upon request.

## Key features

- Personalized AI itinerary generation and regeneration for trips of up to 30 days.
- Natural-language trip detail extraction and contextual travel conversations.
- Reviewable AI suggestions and explicit approval before saving trip changes.
- Daily expense estimates, multi-currency budget summaries, and overspending warnings.
- Attraction photographs with attribution and license links where available, and source-checked admission information for supported attractions.
- Private saved trips, editable profiles, and downloadable PDF itineraries.
- Role-based authentication, administrator user and destination management, analytics, and audit activity.
- Responsive desktop and mobile interfaces, automated regression testing, and controlled cloud releases.



## Programming languages, technologies, and tools

| Category | Technologies |
| --- | --- |
| Frontend | React, TypeScript, HTML, CSS, Vite |
| Backend | Python, FastAPI, REST APIs, Uvicorn, Pydantic |
| Database | PostgreSQL, SQL, SQLAlchemy, Alembic |
| Artificial intelligence | Google Gemini API, Gemini 3.1 Flash Lite, LLM integration, structured AI responses |
| External integrations | Wikimedia, Wikipedia, Wikidata, Wikimedia Commons, Frankfurter currency exchange API |
| Security | JWT, Argon2, HttpOnly cookies, role-based access control, rate limiting |
| DevOps | Docker, Docker Compose, Nginx, Git, GitHub, GitHub Actions (CI/CD) |
| Cloud deployment | Vercel, Render, Neon |
| Testing and API documentation | pytest, Playwright, Swagger UI, OpenAPI |
| PDF export | ReportLab |
| Development tools | Visual Studio Code, OpenAI Codex |

## Skills learned

- Full-stack web development and responsive UI development.
- Generative AI, large language model (LLM) integration, prompt engineering, and contextual AI assistant development.
- REST API design, integration, and structured response validation.
- Database design, SQL, schema migrations, and data persistence.
- Authentication, authorization, secure configuration, and application security.
- Software architecture, debugging, automated unit, integration, regression, and browser testing.
- Containerization, version control, CI/CD pipelines, cloud deployment, and release management.
- Administrative analytics, AI quota monitoring, audit logging, and technical documentation.
- AI-assisted software development.

## System architecture

The React and TypeScript frontend is hosted on Vercel and communicates with the FastAPI backend on Render through a same-origin API proxy. The backend uses PostgreSQL on Neon for persistent storage and integrates Gemini for AI operations and Wikimedia for optional attraction enrichment. GitHub Actions runs automated checks and a manually approved, migration-first production release workflow. Docker Compose supports local development and isolated verification.

## Deployment and verification status

The production website and backend have been deployed. Both backend health endpoints returned successful responses after the Gemini and Wikimedia configuration deployments. Local live Gemini checks and controlled Wikimedia photo checks were previously completed, as documented below. The production Gemini smoke tests were skipped, and signed-in production attraction photo rendering has not yet been confirmed. Attraction coverage is not guaranteed; unresolved photographs use placeholders. AI recommendations and expense estimates should be independently verified.

Visitors can register a traveler account to explore the application. Administrator access is restricted. Administrator accounts are provisioned privately.

## Local development

Requirements: Node.js 24 LTS, Python 3.12, Docker Desktop and PostgreSQL.

1. Configure the ignored root `.env` using `.env.example`, with project-specific database credentials and a random `AUTH_JWT_SECRET`. Keep secrets out of Git.
2. Start PostgreSQL from the project root: `docker compose up -d --wait postgres`.
3. In `backend`, create a virtual environment, install `requirements.lock`, run Alembic migrations (`alembic upgrade head`), and start `uvicorn app.main:app --host 127.0.0.1 --port 8000` using the virtual environment.
4. In `frontend`, run `npm ci` and `npm run dev`.

Local frontend: http://127.0.0.1:5173 · API documentation: http://127.0.0.1:8000/docs

For offline development, use `AI_PROVIDER=fake`, `AI_GEMINI_FREE_TIER_CONFIRMED=false`, and `ATTRACTION_LOOKUPS_ENABLED=false`. Live integrations require private provider configuration. The application also supports a full Docker Compose stack using `compose.yaml` and `compose.full.yaml`.

## Testing and deployment

- Backend: `python -m pytest -q` using the dedicated local test database and virtual environment.
- Frontend: `npm test` and `npm run build`.
- Browser regression: `python -B tests/run_itinerary_browser.py` from `backend` after building the frontend.
- GitHub Actions runs regression tests, Docker builds and release eligibility checks. Production releases require successful CI and run database migrations before deploying the backend and frontend.

Keep the original technical README separately for detailed setup, test isolation, migration, deployment and rollback instructions.
