import asyncio
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi import Request, Response
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError

from postgres_fixture import isolated_schema

from app.core.config import Settings
from app.db.session import create_database_engine
from app.main import app, lifespan, liveness, readiness


class HealthTests(unittest.IsolatedAsyncioTestCase):
    async def check_unavailable(self, settings: Settings) -> None:
        response = Response()
        with patch("app.main.Settings", return_value=settings):
            async with lifespan(app):
                result = await asyncio.to_thread(readiness, Request({"type": "http", "app": app}), response)
                self.assertEqual(result.status, "unavailable")
                self.assertEqual(response.status_code, 503)
                self.assertEqual((await liveness()).status, "ok")

    async def test_unconfigured_database(self) -> None:
        await self.check_unavailable(Settings(database_url=None, _env_file=None))

    async def test_unreachable_database(self) -> None:
        with patch("app.main.create_database_engine") as engine:
            engine.return_value.connect.side_effect = OperationalError(None, None, RuntimeError("Simulated outage"))
            await self.check_unavailable(
                Settings(database_url="postgresql+psycopg://127.0.0.1:55432/ai_travel_planner_test", _env_file=None)
            )


@unittest.skipUnless(os.getenv("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL for PostgreSQL integration")
class MigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_migration_cycle(self) -> None:
        raw_url = self.enterContext(isolated_schema(os.environ["TRAVEL_TEST_DATABASE_URL"]))
        url = make_url(raw_url)
        engine = create_database_engine(url)
        self.addCleanup(engine.dispose)

        with engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT current_database()")).scalar_one(), url.database)
            self.assertEqual(connection.execute(text("SELECT current_user")).scalar_one(), url.username)
            self.assertFalse(inspect(connection).get_table_names(), "Use a fresh, empty test database")

        with patch.dict(os.environ, {"DATABASE_URL": raw_url}):
            config = Config("alembic.ini")
            command.upgrade(config, "0001")
            previous_user = uuid4()
            previous_session = uuid4()
            with engine.begin() as connection:
                connection.execute(
                    text("INSERT INTO users (id, email, password_hash) VALUES (:id, 'legacy@example.invalid', 'synthetic')"),
                    {"id": previous_user},
                )
                connection.execute(
                    text("INSERT INTO auth_sessions (id, user_id, token_hash, expires_at) "
                         "VALUES (:id, :user_id, 'legacy-hash', now() + interval '1 hour')"),
                    {"id": previous_session, "user_id": previous_user},
                )
            command.upgrade(config, "0003")
            with engine.begin() as connection:
                connection.execute(text("UPDATE users SET name = 'Synthetic traveler' WHERE id = :id"), {"id": previous_user})
            command.upgrade(config, "head")
            self.assertIn("trips", inspect(engine).get_table_names())
            self.assertIn("ai_usage_events", inspect(engine).get_table_names())
            command.downgrade(config, "0004")
            self.assertNotIn("ai_usage_events", inspect(engine).get_table_names())
            self.assertIn("trips", inspect(engine).get_table_names())
            command.upgrade(config, "head")
            self.assertIn("ai_usage_events", inspect(engine).get_table_names())
            command.downgrade(config, "0003")
            self.assertNotIn("trips", inspect(engine).get_table_names())
            command.upgrade(config, "head")
            command.check(config)
            with engine.begin() as connection:
                self.assertEqual(tuple(connection.execute(text("SELECT id, name FROM users")).one()), (previous_user, "Synthetic traveler"))
                self.assertEqual(connection.scalar(text("SELECT id FROM auth_sessions")), previous_session)
                connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": previous_user})
            self.assertTrue({"used_refresh_tokens", "auth_rate_limits"}.issubset(inspect(engine).get_table_names()))
            self.check_schema(engine)
            async with lifespan(app):
                response = Response()
                self.assertEqual(readiness(Request({"type": "http", "app": app}), response).status, "ready")
                self.assertEqual(response.status_code, 200)
            command.downgrade(config, "base")
            self.assertEqual(set(inspect(engine).get_table_names()), {"alembic_version"})
            command.upgrade(config, "head")
            self.check_schema(engine)

    def check_schema(self, engine: Engine) -> None:
        inspector = inspect(engine)
        self.assertTrue({"users", "auth_sessions"}.issubset(inspector.get_table_names()))
        self.assertEqual(
            {index["name"] for index in inspector.get_indexes("auth_sessions") if not index["unique"]},
            {"ix_auth_sessions_user_id", "ix_auth_sessions_expires_at"},
        )
        for table in ("users", "auth_sessions"):
            self.assertEqual(inspector.get_pk_constraint(table)["constrained_columns"], ["id"])

        with engine.connect() as connection:
            users = text("INSERT INTO users (id, email, password_hash) VALUES (:id, :email, 'synthetic')")
            owner = uuid4()
            connection.execute(users, {"id": owner, "email": "test@example.invalid"})
            self.assertEqual(tuple(connection.execute(text("SELECT role, is_active FROM users")).one()), ("user", True))
            for email in ("test@example.invalid", "UPPER@example.invalid"):
                with self.assertRaises(IntegrityError), connection.begin_nested():
                    connection.execute(users, {"id": uuid4(), "email": email})
            with self.assertRaises(IntegrityError), connection.begin_nested():
                connection.execute(text("UPDATE users SET role = 'invalid'"))

            sessions = text(
                "INSERT INTO auth_sessions (id, user_id, token_hash, expires_at) "
                "VALUES (:id, :owner, 'synthetic-token-hash', now() + make_interval(secs => :delay))"
            )
            for invalid_owner, delay in ((uuid4(), 60), (owner, -60)):
                with self.assertRaises(IntegrityError), connection.begin_nested():
                    connection.execute(sessions, {"id": uuid4(), "owner": invalid_owner, "delay": delay})
            connection.execute(sessions, {"id": uuid4(), "owner": owner, "delay": 60})
            with self.assertRaises(IntegrityError), connection.begin_nested():
                connection.execute(sessions, {"id": uuid4(), "owner": owner, "delay": 60})
            connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})
            self.assertEqual(connection.execute(text("SELECT count(*) FROM auth_sessions")).scalar_one(), 0)
