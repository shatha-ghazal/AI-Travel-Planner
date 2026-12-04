from os import environ
from unittest import TestCase, skipUnless
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuthSession
from app.main import app
from app.models.audit import AdminAuditEvent
from postgres_fixture import api_client, fake_settings, login_headers, migrated_schema, synthetic_accounts

ORIGIN = "http://127.0.0.1:8000"
ORIGIN_HEADERS = {"Origin": ORIGIN}
AUTH = "/api/v1/auth"
ADMIN = "/api/v1/admin"
CATALOG = "/api/v1/destinations"


@skipUnless(environ.get("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL")
class AdministrationTests(TestCase):
    def setUp(self):
        url = self.enterContext(migrated_schema())
        self.client = self.enterContext(api_client(fake_settings(url), origin=ORIGIN))
        self.password = uuid4().hex
        with synthetic_accounts(
            app.state.database_engine, self.password, ("operator@example.com", "admin"),
            ("traveler@example.com", "user"), ("other@example.com", "user"),
        ) as (admin, traveler, _):
            self.admin_id = admin.id
            self.traveler_id = traveler.id
            traveler.name = "Example 100% Traveler"
        self.admin = self.login("operator")
        self.traveler = self.login("traveler")

    def login(self, username):
        return login_headers(self.client, username + "@example.com", self.password, ORIGIN)

    def test_administrator_routes_reject_regular_users_and_anonymous_access(self):
        entry = f"{ADMIN}/destinations/{uuid4()}"
        users = f"{ADMIN}/users"
        for method, path, body in (
            ("GET", users, None), ("PATCH", f"{users}/{self.admin_id}/status", {"is_active": False}),
            ("GET", ADMIN + "/destinations", None), ("GET", entry, None),
            ("POST", ADMIN + "/destinations", {"name": "Example", "recommendation": "Visit the square."}),
            ("PUT", entry, {"name": "Example", "recommendation": "Visit the square."}),
            ("DELETE", entry, None),
        ):
            with self.subTest(method=method, path=path):
                args = {"json": body} if body is not None else {}
                self.assertEqual(self.client.request(method, path, headers=self.traveler, **args).status_code, 403)
                self.assertEqual(self.client.request(method, path, **args).status_code, 401)
        self.assertEqual(self.client.get(CATALOG).status_code, 401)
        self.assertEqual(self.client.get(CATALOG, headers=self.traveler).json(), {"items": [], "has_more": False})

    def test_account_search_filters_pagination_and_redaction(self):
        path = ADMIN + "/users"
        page = self.client.get(path, headers=self.admin, params={"role": "user", "limit": 1})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertTrue(page.json()["has_more"])
        self.assertEqual(page.json()["items"][0]["email"], "other@example.com")
        next_page = self.client.get(path, headers=self.admin, params={"role": "user", "limit": 1, "offset": 1}).json()
        self.assertFalse(next_page["has_more"])
        account = next_page["items"][0]
        self.assertEqual(set(account), {"id", "email", "name", "role", "is_active", "created_at"})
        self.assertEqual(account["email"], "traveler@example.com")
        for term in ("ExAmPlE 100%", "%", "TRAVELER@"):
            result = self.client.get(path, headers=self.admin, params={"q": term, "is_active": True}).json()
            self.assertEqual(result["items"], [account])
        self.assertEqual(self.client.get(path, headers=self.admin, params={"is_active": False}).json()["items"], [])
        self.assertEqual(self.client.get(path, headers=self.admin, params={"limit": 51}).status_code, 422)

    def test_deactivation_revokes_access_and_refresh_and_records_only_state_changes(self):
        self.assertEqual(self.client.patch(f"{ADMIN}/users/{self.admin_id}/status", headers=self.admin,
                                          json={"is_active": False}).status_code, 409)
        other_session = self.login("traveler")
        target = f"{ADMIN}/users/{self.traveler_id}/status"
        self.assertEqual(self.client.patch(target, headers=self.admin, json={"is_active": "false"}).status_code, 422)
        for active in (False, False, True):
            result = self.client.patch(target, headers=self.admin, json={"is_active": active})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["is_active"], active)
            for headers in (self.traveler, other_session):
                self.assertEqual(self.client.get(AUTH + "/session", headers=headers).status_code, 401)
        self.assertEqual(self.client.post(AUTH + "/refresh", headers=ORIGIN_HEADERS).status_code, 401)
        with Session(app.state.database_engine) as db:
            sessions = db.scalars(select(AuthSession).where(AuthSession.user_id == self.traveler_id)).all()
            self.assertEqual(len(sessions), 2)
            self.assertTrue(all(row.revoked_at is not None for row in sessions))
            history = db.scalars(select(AdminAuditEvent).order_by(AdminAuditEvent.created_at)).all()
            self.assertEqual([row.action for row in history], ["account_deactivated", "account_activated"])
            self.assertTrue(all(row.actor_id == self.admin_id and row.target_id == self.traveler_id for row in history))
        self.assertEqual(self.client.get(AUTH + "/session", headers=self.login("traveler")).status_code, 200)

    def test_catalog_validation_audit_and_saved_trip_independence(self):
        path = ADMIN + "/destinations"
        fields = {"name": "  Example Harbor  ", "recommendation": " Explore the waterfront. "}
        self.assertEqual(self.client.post(path, headers=self.admin, json=fields | {"unexpected": "private"}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=self.admin, json=fields | {"name": " "}).status_code, 422)
        created = self.client.post(path, headers=self.admin, json=fields)
        self.assertEqual(created.status_code, 201, created.text)
        row = created.json()
        self.assertEqual(row["name"], "Example Harbor")
        self.assertEqual(row["recommendation"], "Explore the waterfront.")
        self.assertEqual(self.client.post(path, headers=self.admin, json=fields | {"name": "EXAMPLE HARBOR"}).status_code, 409)
        self.assertEqual(self.client.get(CATALOG, headers=self.traveler).json()["items"], [row])
        entry = f"{path}/{row['id']}"
        self.assertEqual(self.client.get(entry, headers=self.admin).json(), row)
        day = "2030-01-01"
        trip = self.client.post("/api/v1/trips", headers=self.traveler, json={
            "destination": row["name"], "start_date": day, "end_date": day, "travelers": 1, "budget": "50",
            "currency": "USD", "itinerary": {"version": 1, "days": [
                {"date": day, "morning": [], "afternoon": [], "evening": []},
            ]},
        })
        self.assertEqual(trip.status_code, 201, trip.text)
        updated = self.client.put(entry, headers=self.admin,
                                  json={"name": "Example Port", "recommendation": "Walk through the market."})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(self.client.get(CATALOG, headers=self.traveler).json()["items"], [updated.json()])
        self.assertEqual(self.client.delete(entry, headers=self.admin).status_code, 204)
        self.assertEqual(self.client.get(entry, headers=self.admin).status_code, 404)
        self.assertEqual(self.client.get(CATALOG, headers=self.traveler).json()["items"], [])
        stored = self.client.get(f"/api/v1/trips/{trip.json()['id']}", headers=self.traveler)
        self.assertEqual(stored.json(), trip.json())
        with Session(app.state.database_engine) as db:
            audit = db.scalars(select(AdminAuditEvent).order_by(AdminAuditEvent.created_at)).all()
            self.assertEqual([event.action for event in audit],
                             ["destination_created", "destination_updated", "destination_deleted"])
            self.assertTrue(all(event.actor_id == self.admin_id and str(event.target_id) == row["id"] for event in audit))
