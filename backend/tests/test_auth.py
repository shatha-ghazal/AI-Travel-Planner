import io
import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from typing import Annotated
from unittest.mock import patch

import jwt
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.auth import AUTH_PATH, COOKIE
from app.auth.dependencies import administrator
from app.auth.rate_limit import LOGIN_EMAIL_LIMIT, LOGIN_IP_LIMIT, REGISTRATION_LIMIT
from app.auth.security import refresh_digest
from app.core.config import Settings
from app.db.models import AuthRateLimit, AuthSession, UsedRefreshToken, User
from app.main import app
from postgres_fixture import api_client, fake_settings, migrated_schema
from scripts import seed_admin

ORIGIN = "https://travel.example.com"


@app.get(f"{AUTH_PATH}/test-admin-policy", include_in_schema=False)
def admin_policy(user: Annotated[User, Depends(administrator)]) -> dict:
    return {"role": user.role}


@unittest.skipUnless(os.getenv("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL for PostgreSQL integration")
class AuthenticationTests(unittest.TestCase):
    def setUp(self) -> None:
        url = self.enterContext(migrated_schema())
        self.secret = secrets.token_hex(32)
        self.settings = fake_settings(
            url, auth_jwt_secret=self.secret,
            auth_origins=(ORIGIN,), auth_cookie_secure=True,
        )
        self.client = self.enterContext(api_client(self.settings, origin=ORIGIN, headers={"Origin": ORIGIN}))
        self.password = secrets.token_urlsafe(24)

    def post(self, action, **kwargs):
        return self.client.post(f"{AUTH_PATH}/{action}", **kwargs)

    def session(self, token):
        return self.client.get(f"{AUTH_PATH}/session", headers={"Authorization": f"Bearer {token}"})

    def register(self, email="traveler@example.com"):
        return self.post("register", json={"email": email, "password": self.password})

    def login(self, email="traveler@example.com"):
        return self.post("login", json={"email": email, "password": self.password})

    def session_token(self, response):
        self.assertEqual(response.status_code, 200)
        return response.json()["access_token"]

    def call_seed(self, email, confirmation=None):
        with (
            patch("sys.argv", ["seed_admin", "--email", email]),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(seed_admin, "getpass", side_effect=[self.password, confirmation or self.password]),
            patch.object(seed_admin, "Settings", return_value=self.settings),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            return seed_admin.main()

    def test_registration_normalizes_and_rejects_invalid_duplicate_and_role(self):
        for payload in (
            {"email": "invalid", "password": self.password},
            {"email": "traveler@example.com", "password": "short"},
            {"email": "traveler@example.com", "password": self.password, "role": "admin"},
        ):
            response = self.post("register", json=payload)
            self.assertEqual(response.status_code, 422)
            self.assertTrue(response.json() == {"detail": "Invalid authentication input"})
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        response = self.register(" Traveler@EXAMPLE.COM ")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["email"], "traveler@example.com")
        self.assertEqual(response.json()["role"], "user")
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertEqual(self.register("TRAVELER@example.com").status_code, 409)
        with Session(app.state.database_engine) as db:
            self.assertTrue(db.scalar(select(User.password_hash)).startswith("$argon2id$"))

    def test_login_lookup_cookie_origin_and_logout(self):
        self.assertEqual(self.register().status_code, 201)
        self.assertEqual(self.post("login", headers={"Origin": "https://other.example.com"}, json={
            "email": "traveler@example.com", "password": self.password,
        }).status_code, 403)
        self.assertEqual(self.post("login", json={
            "email": "traveler@example.com", "password": "wrong",
        }).status_code, 401)
        response = self.login("TRAVELER@example.com")
        token = self.session_token(response)
        self.assertEqual(response.json()["expires_in"], 300)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        cookie = response.headers["Set-Cookie"].lower()
        for attribute in ("httponly", "secure", "samesite=lax", f"path={AUTH_PATH}"):
            self.assertTrue(attribute in cookie, f"Missing cookie attribute {attribute}")
        self.assertTrue(COOKIE not in response.json())
        self.assertEqual(self.session(token).status_code, 200)
        self.assertEqual(self.session(token).headers["Cache-Control"], "no-store")
        self.assertEqual(self.client.get(f"{AUTH_PATH}/session").status_code, 401)
        self.assertEqual(TestClient(app, base_url=ORIGIN).post(f"{AUTH_PATH}/refresh").status_code, 403)
        self.assertEqual(self.post("logout", headers={"Origin": "null"}).status_code, 403)
        self.assertEqual(self.session(token).status_code, 200)
        logged_out = self.post("logout")
        self.assertEqual(logged_out.status_code, 204)
        self.assertIn("Max-Age=0", logged_out.headers["Set-Cookie"])
        self.assertEqual(self.post("logout").status_code, 204)
        self.assertEqual(self.session(token).status_code, 401)
        self.assertEqual(self.post("refresh").status_code, 401)

    def test_refresh_rotates_and_replay_revokes_only_its_session(self):
        self.register()
        first = self.login()
        original = self.client.cookies.get(COOKIE)
        first_token = self.session_token(first)
        rotated_token = self.session_token(self.post("refresh"))
        rotated = self.client.cookies.get(COOKIE)
        self.assertTrue(rotated != original)
        self.assertTrue(rotated_token != first_token)
        with Session(app.state.database_engine) as db:
            self.assertTrue(db.scalar(select(AuthSession.token_hash)) == refresh_digest(rotated))
            self.assertTrue(db.scalar(select(UsedRefreshToken.token_hash)) == refresh_digest(original))
        independent_token = self.session_token(self.login())
        replay = self.post("refresh", headers={"Cookie": f"{COOKIE}={original}"})
        self.assertEqual(replay.status_code, 401)
        self.assertEqual(self.session(first_token).status_code, 401)
        self.assertEqual(self.session(rotated_token).status_code, 401)
        self.assertEqual(self.session(independent_token).status_code, 200)
        self.assertEqual(self.post("refresh", headers={"Cookie": f"{COOKIE}={rotated}"}).status_code, 401)

    def test_concurrent_refresh_rotates_once_and_revokes_on_reuse(self):
        self.register()
        original_token = self.session_token(self.login())
        cookie = self.client.cookies.get(COOKIE)

        def refresh():
            return self.post("refresh", headers={"Cookie": f"{COOKIE}={cookie}"})

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(lambda _: refresh(), range(2)))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 401])
        self.assertEqual(self.session(original_token).status_code, 401)
        with Session(app.state.database_engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(UsedRefreshToken)), 1)

    def test_access_and_refresh_expiration(self):
        self.register()
        token = self.session_token(self.login())
        claims = jwt.decode(token, self.secret, algorithms=["HS256"], audience="ai-travel-planner-api")
        claims["exp"] = datetime.now(UTC) - timedelta(seconds=1)
        expired = jwt.encode(claims, self.secret, algorithm="HS256")
        foreign = jwt.encode(claims | {"exp": datetime.now(UTC) + timedelta(minutes=1)}, secrets.token_hex(32), algorithm="HS256")
        self.assertEqual(self.session(expired).status_code, 401)
        self.assertEqual(self.session(foreign).status_code, 401)
        now = datetime.now(UTC)
        with Session(app.state.database_engine) as db:
            db.execute(update(AuthSession).values(created_at=now - timedelta(days=2), expires_at=now - timedelta(days=1)))
            db.commit()
        self.assertEqual(self.post("refresh").status_code, 401)
        self.assertEqual(self.session(token).status_code, 401)

    def test_personal_profile_update_and_isolation_for_both_roles(self):
        path = "/api/v1/profile"
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.register().status_code, 201)
        owner = {"Authorization": f"Bearer {self.session_token(self.login())}"}
        initial = self.client.get(path, headers=owner)
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.headers["Cache-Control"], "no-store")
        self.assertEqual(set(initial.json().values()), {None})

        data = {
            "name": "  Harper Traveler ", "interests": "Museums", "currency": "aed",
            "lodging": "Hotel", "transportation": "Rail",
        }
        expected = data | {"name": "Harper Traveler", "currency": "AED"}
        updated = self.client.patch(path, headers=owner, json=data)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json(), expected)

        self.assertEqual(self.register("other@example.com").status_code, 201)
        self.assertEqual(self.call_seed("admin@example.com"), 0)
        for email in ("other@example.com", "admin@example.com"):
            headers = {"Authorization": f"Bearer {self.session_token(self.login(email))}"}
            self.assertEqual(set(self.client.get(path, headers=headers).json().values()), {None})
            self.assertEqual(self.client.patch(path, headers=headers, json={"name": "Another account"}).status_code, 200)
            self.assertEqual(self.client.get(path, headers=owner).json(), expected)

        for invalid in ({"role": "admin"}, {"id": "another-user"}, {"is_active": False},
                        {"password_hash": "invalid"}, {"currency": "ZZZ"}, {"name": "a" * 101},
                        {"interests": ["Museums"]}, {"transportation": "rail\x00bus"}):
            response = self.client.patch(path, headers=owner, json=invalid)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.json(), {"detail": "Invalid profile input"})
        self.assertEqual(self.client.get(path, headers=owner).json(), expected)
        cleared = self.client.patch(path, headers=owner, json={"currency": " "})
        self.assertEqual(cleared.json(), expected | {"currency": None})

    def test_inactive_user_cannot_log_in_access_or_refresh(self):
        self.register()
        token = self.session_token(self.login())
        with Session(app.state.database_engine) as db:
            db.execute(update(User).values(is_active=False))
            db.commit()
        self.assertEqual(self.session(token).status_code, 401)
        self.assertEqual(self.login().status_code, 401)
        self.assertEqual(self.post("refresh").status_code, 401)
        with Session(app.state.database_engine) as db:
            self.assertIsNotNone(db.scalar(select(AuthSession.revoked_at)))

    def test_cli_and_database_backed_role_enforcement(self):
        self.register()
        self.assertEqual(self.call_seed("traveler@example.com"), 1)
        self.assertEqual(self.call_seed("admin@example.com", confirmation="different"), 2)
        self.assertEqual(self.call_seed(" Admin@EXAMPLE.COM "), 0)
        self.assertEqual(self.call_seed("admin@example.com"), 1)
        regular = self.session_token(self.login())
        self.assertEqual(self.session(regular).json()["role"], "user")
        admin = self.session_token(self.login("admin@example.com"))
        path = f"{AUTH_PATH}/test-admin-policy"
        self.assertEqual(self.client.get(path, headers={"Authorization": f"Bearer {regular}"}).status_code, 403)
        self.assertEqual(self.client.get(path, headers={"Authorization": f"Bearer {admin}"}).status_code, 200)
        with Session(app.state.database_engine) as db:
            db.execute(update(User).where(User.email == "admin@example.com").values(role="user"))
            db.commit()
        self.assertEqual(self.client.get(path, headers={"Authorization": f"Bearer {admin}"}).status_code, 403)

    def test_rate_limits_persist_and_reset(self):
        for index in range(REGISTRATION_LIMIT):
            self.assertEqual(self.register(f"person{index}@example.com").status_code, 201)
        self.assertEqual(self.register().status_code, 429)
        for _ in range(LOGIN_EMAIL_LIMIT):
            self.assertEqual(self.login().status_code, 401)
        other = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=("192.0.2.1", 1234))
        self.addCleanup(other.close)
        limited = other.post(f"{AUTH_PATH}/login", json={"email": "TRAVELER@example.com", "password": self.password})
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited.headers["Retry-After"]), 0)
        for index in range(LOGIN_IP_LIMIT - LOGIN_EMAIL_LIMIT):
            self.assertEqual(self.login(f"unknown{index}@example.com").status_code, 401)
        self.assertEqual(self.login("another@example.com").status_code, 429)
        with Session(app.state.database_engine) as db:
            db.execute(update(AuthRateLimit).values(window_end=datetime.now(UTC) - timedelta(seconds=1)))
            db.commit()
        self.assertEqual(self.register().status_code, 201)
        self.assertEqual(self.login().status_code, 200)
