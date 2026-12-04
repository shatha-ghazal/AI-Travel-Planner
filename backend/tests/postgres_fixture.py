import os
import secrets
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.core.config import Settings
from app.db.session import create_database_engine
from regression_environment import PROJECT_USER, TEST_DATABASE, project_url

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
ORIGIN = "http://127.0.0.1:8000"


@contextmanager
def isolated_schema(raw_url: str | None = None):
    url = project_url(raw_url if raw_url is not None else os.environ["TRAVEL_TEST_DATABASE_URL"])
    schema = f"travel_test_{uuid4().hex}"
    engine = create_database_engine(url)
    try:
        with engine.begin() as connection:
            identity = connection.execute(text("SELECT current_database(), current_user")).one()
            if identity != (TEST_DATABASE, PROJECT_USER):
                raise RuntimeError("Connected PostgreSQL identity does not match the test database.")
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        try:
            isolated_url = url.update_query_dict({"options": f"-csearch_path={schema}"})
            yield isolated_url.render_as_string(hide_password=False)
        finally:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    finally:
        engine.dispose()


@contextmanager
def migrated_schema():
    with isolated_schema() as url:
        with patch.dict(os.environ, {"DATABASE_URL": url}):
            command.upgrade(Config(str(ALEMBIC_INI)), "head")
        yield url


def fake_settings(database_url: str, **overrides) -> Settings:
    defaults = {
        "database_url": database_url, "auth_jwt_secret": secrets.token_hex(32),
        "ai_provider": "fake", "ai_gemini_api_key": None,
        "ai_gemini_free_tier_confirmed": False, "attraction_lookups_enabled": False,
    }
    return Settings(_env_file=None, **(defaults | overrides))


@contextmanager
def api_client(settings: Settings, *, origin: str = ORIGIN, **options):
    from app.main import app

    with patch("app.main.Settings", return_value=settings), TestClient(app, base_url=origin, **options) as client:
        yield client


@contextmanager
def synthetic_accounts(engine, password: str, *accounts):
    with Session(engine) as db:
        users = [create_account(db, email, password, role) for email, role in accounts]
        if any(user is None for user in users):
            raise RuntimeError("Synthetic test accounts must be unique.")
        yield users
        db.commit()


def login_headers(client: TestClient, email: str, password: str, origin: str = ORIGIN) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", headers={"Origin": origin},
                           json={"email": email, "password": password})
    if response.status_code != 200:
        raise AssertionError(f"Synthetic account login returned HTTP {response.status_code}.")
    return {"Authorization": "Bearer " + response.json()["access_token"]}
