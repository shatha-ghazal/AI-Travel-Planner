"""Process-local safety controls for the regression and Edge runners."""

import os
import re
import sys
from contextlib import contextmanager
from io import StringIO
from unittest.mock import patch

from dotenv import dotenv_values
from sqlalchemy import event
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import ROOT_ENV, Settings

TEST_DATABASE = "ai_travel_planner_test"
PROJECT_DATABASE = "ai_travel_planner"
PROJECT_USER = "ai_travel_app"
PROJECT_PORT = 55432
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
SETTING_PREFIXES = ("AI_", "GEMINI_", "GOOGLE_", "AUTH_", "PG")
TEST_URL_MESSAGE = "Use the project test PostgreSQL database on loopback port 55432."


def project_url(raw_url: str, database: str = TEST_DATABASE) -> URL:
    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise ValueError(TEST_URL_MESSAGE) from None
    if (
        url.drivername not in ("postgresql", "postgresql+psycopg")
        or url.database != database or url.username != PROJECT_USER
        or url.host not in ("127.0.0.1", "localhost") or url.port != PROJECT_PORT or url.query
    ):
        raise ValueError(TEST_URL_MESSAGE)
    return url.set(drivername="postgresql+psycopg", host="127.0.0.1")


def resolve_test_url() -> str:
    if explicit := os.environ.get("TRAVEL_TEST_DATABASE_URL"):
        url = project_url(explicit)
    else:
        configured = os.environ.get("DATABASE_URL")
        if configured is None and ROOT_ENV.is_file():
            with ROOT_ENV.open(encoding="utf-8-sig") as source:
                for line in source:
                    if re.match(r"\s*(?:export\s+)?DATABASE_URL\s*=", line):
                        configured = dotenv_values(stream=StringIO(line), interpolate=False).get("DATABASE_URL")
                        break
        if not configured:
            raise ValueError("Set TRAVEL_TEST_DATABASE_URL or configure the local project DATABASE_URL.")
        url = project_url(configured, PROJECT_DATABASE).set(database=TEST_DATABASE)
    return url.render_as_string(hide_password=False)


def external_socket(event_name: str, args: tuple) -> bool:
    if event_name in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        host = args[0]
    elif event_name in {"socket.connect", "socket.sendto", "socket.sendmsg"}:
        address = args[-1]
        if not isinstance(address, tuple):
            return False
        host = address[0]
    else:
        return False
    return host is not None and host not in LOOPBACK


def unsafe_postgres_destination(parameters: dict) -> bool:
    return (
        parameters.get("dbname") != TEST_DATABASE
        or parameters.get("host") != "127.0.0.1"
        or str(parameters.get("port")) != str(PROJECT_PORT)
        or parameters.get("user") != PROJECT_USER
        or any(key in parameters for key in ("hostaddr", "service", "servicefile"))
    )


@contextmanager
def offline_environment(raw_url: str):
    """Allow only the pinned test database and loopback traffic in this runner."""
    test_url = project_url(raw_url).render_as_string(hide_password=False)
    blocked: list[str] = []
    active = True

    def audit(event_name, args):
        if active and external_socket(event_name, args):
            blocked.append("socket")
            raise RuntimeError("External networking is blocked in the regression runner.")

    def guard_connection(_dialect, _record, positional, parameters):
        if positional or unsafe_postgres_destination(parameters):
            blocked.append("database")
            raise RuntimeError(TEST_URL_MESSAGE)

    safe_env = {key: value for key, value in os.environ.items()
                if not key.upper().startswith(SETTING_PREFIXES)
                and key.upper() not in {"DATABASE_URL", "TRAVEL_TEST_DATABASE_URL", "WIKIMEDIA_CONTACT",
                                        "ATTRACTION_LOOKUPS_ENABLED"}}
    safe_env.update(TRAVEL_TEST_DATABASE_URL=test_url, AI_PROVIDER="fake",
                    AI_GEMINI_FREE_TIER_CONFIRMED="false", ATTRACTION_LOOKUPS_ENABLED="false")
    sys.addaudithook(audit)
    event.listen(Engine, "do_connect", guard_connection)
    try:
        with patch.dict(os.environ, safe_env, clear=True), patch.dict(Settings.model_config, {"env_file": None}):
            yield blocked
    finally:
        active = False
        event.remove(Engine, "do_connect", guard_connection)
