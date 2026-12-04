import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Thread
from time import monotonic
from unittest.mock import patch

import uvicorn
from sqlalchemy import func, select
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from postgres_fixture import fake_settings, migrated_schema
from regression_environment import offline_environment, resolve_test_url
from app.auth.accounts import create_account
from app.main import app
from app.models.ai_usage import AIUsageEvent
from app.models.system_event import SystemEvent


@app.get("/__itinerary_browser_fixture", include_in_schema=False)
def fixture():
    with Session(app.state.database_engine) as session:
        reservations = session.scalar(select(func.count()).select_from(AIUsageEvent))
    return {"fixture": "itinerary-browser-test", "reservations": reservations}


def run_edge(server: uvicorn.Server) -> int:
    worker = Thread(target=server.run)
    worker.start()
    try:
        deadline = monotonic() + 15
        while not server.started:
            if not worker.is_alive() or monotonic() >= deadline:
                raise RuntimeError("Browser fixture backend failed to start on port 8004.")
            worker.join(timeout=0.05)
        password = secrets.token_urlsafe(24)
        with Session(app.state.database_engine) as session:
            create_account(session, "operator@example.com", password, "admin")
            session.add(SystemEvent(component="health", code="service_failure", http_status=503))
            session.commit()
        browser_env = {key: value for key, value in os.environ.items() if key != "TRAVEL_TEST_DATABASE_URL"}
        browser_env["TRAVEL_BROWSER_OPERATOR_PASSWORD"] = password
        return subprocess.run(
            ["node", "scripts/check-itinerary.mjs"], cwd=BACKEND.parent / "frontend", env=browser_env,
            timeout=240, check=False,
        ).returncode
    finally:
        server.should_exit = True
        worker.join()


def main(*, serve_only: bool = False) -> int:
    try:
        url = resolve_test_url()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    with offline_environment(url) as blocked, migrated_schema() as schema:
        settings = fake_settings(schema, auth_origins=("http://127.0.0.1:5184",))
        with patch("app.main.Settings", return_value=settings):
            server = uvicorn.Server(uvicorn.Config(
                app, host="127.0.0.1", port=8004, access_log=False, log_level="warning",
            ))
            if serve_only:
                server.run()
                result = 0
            else:
                result = run_edge(server)
    if blocked:
        print(f"Blocked unexpected database or network attempts: {len(blocked)}", file=sys.stderr)
        return 1
    return result


if __name__ == "__main__":
    raise SystemExit(main())
