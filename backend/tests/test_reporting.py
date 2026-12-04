from datetime import UTC, date, datetime
from decimal import Decimal
from os import environ
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.db.models import User
from app.main import app
from app.models.ai_usage import AIUsageEvent
from app.models.system_event import SystemEvent
from app.models.trip import Trip
from postgres_fixture import api_client, fake_settings, login_headers, migrated_schema, synthetic_accounts

ANALYTICS = "/api/v1/admin/analytics"
ACTIVITY = "/api/v1/admin/activity"
ORIGIN = "http://127.0.0.1:8000"


@skipUnless(environ.get("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL")
class AdminReportingTests(TestCase):
    def setUp(self):
        url = self.enterContext(migrated_schema())
        self.client = self.enterContext(api_client(fake_settings(url), origin=ORIGIN))
        self.password = uuid4().hex
        with synthetic_accounts(
            app.state.database_engine, self.password, ("operator@example.com", "admin"), ("traveler@example.com", "user"),
        ) as (admin, traveler):
            self.admin_id, self.traveler_id = admin.id, traveler.id
        self.admin = self.login("operator")
        self.traveler = self.login("traveler")

    def login(self, username):
        return login_headers(self.client, username + "@example.com", self.password, ORIGIN)

    def test_reporting_requires_administrator_and_has_private_cache_control(self):
        for endpoint in (ANALYTICS, ACTIVITY):
            self.assertEqual(self.client.get(endpoint).status_code, 401)
            denied = self.client.get(endpoint, headers=self.traveler)
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(denied.headers["cache-control"], "no-store")
            allowed = self.client.get(endpoint, headers=self.admin)
            self.assertEqual(allowed.status_code, 200, allowed.text)
            self.assertEqual(allowed.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get(ANALYTICS, headers=self.admin, params={"months": 13}).status_code, 422)

    def test_utc_aggregates_cover_year_boundary_and_preserve_unknown_values(self):
        boundary = datetime(2030, 1, 1, tzinfo=UTC)
        previous = datetime(2029, 12, 31, 23, 59, 59, tzinfo=UTC)
        now = datetime(2030, 1, 2, tzinfo=UTC)
        with Session(app.state.database_engine) as db:
            user = db.get(User, self.traveler_id)
            user.created_at = previous
            others = [create_account(db, f"other{i}@example.com", self.password, "user") for i in range(2)]
            for other in others:
                other.created_at = boundary
            for owner, destination, recorded_at in (
                (user, "Fixture Harbor", previous), (others[0], "FIXTURE HARBOR", boundary),
                (others[1], "Fixture Harbor", boundary), (user, "Private fixture itinerary", boundary),
            ):
                day = date(2030, 1, 2)
                db.add(Trip(owner_id=owner.id, destination=destination, start_date=day, end_date=day, travelers=1,
                            budget=Decimal("20.00"), currency="USD",
                            itinerary={"version": 1, "days": [{"title": "private fixture activity"}]},
                            created_at=recorded_at))
            db.add_all([
                AIUsageEvent(account_id=user.id, requested_at=previous, quota_date=previous.date(),
                             provider="gemini", model="synthetic", operation="itinerary", outcome="success",
                             input_tokens=10, output_tokens=4, total_tokens=14, estimated_paid_usd=Decimal("0.00001234")),
                AIUsageEvent(account_id=others[0].id, requested_at=boundary, quota_date=boundary.date(),
                             provider="gemini", model="synthetic", operation="assistant", outcome="timeout",
                             input_tokens=7),
                AIUsageEvent(account_id=others[1].id, requested_at=boundary, quota_date=boundary.date(),
                             provider="fake", model="synthetic", operation="itinerary", outcome="success"),
                AIUsageEvent(account_id=user.id, requested_at=now, quota_date=now.date(),
                             provider="gemini", model="synthetic", operation="itinerary", outcome="success"),
            ])
            db.commit()

        def fixed_clock(db):
            db.execute(text("SET LOCAL TIME ZONE 'America/Los_Angeles'"))
            return now

        with patch("app.services.analytics.utc_now", side_effect=fixed_clock):
            result = self.client.get(ANALYTICS, headers=self.admin, params={"months": 2})
            january = self.client.get(ANALYTICS, headers=self.admin, params={"months": 1}).json()
        self.assertEqual(result.status_code, 200, result.text)
        report = result.json()
        self.assertEqual(report["from_utc"], "2029-12-01")
        self.assertEqual(report["signups"], 3)
        self.assertEqual(report["saved_trips"], 4)
        self.assertEqual(report["generated_itineraries"], 2)
        self.assertEqual([(m["signups"], m["saved_trips"], m["generated_itineraries"])
                          for m in report["monthly"]], [(1, 1, 1), (2, 3, 1)])
        self.assertEqual(len(report["popular_destinations"]), 1)
        self.assertEqual(report["popular_destinations"][0]["name"].lower(), "fixture harbor")
        self.assertEqual(report["popular_destinations"][0]["saved_trips"], 3)
        self.assertNotIn("private fixture", result.text.lower())
        ai = report["ai"]
        self.assertEqual(ai["requests"], 3)
        self.assertEqual(ai["outcomes"], {"success": 2, "timeout": 1})
        self.assertEqual(ai["operations"], {"itinerary": 2, "assistant": 1})
        self.assertEqual(ai["active_accounts"], 3)
        self.assertEqual(ai["tokens"]["input"], {"total": 17, "recorded": 2})
        self.assertEqual(ai["tokens"]["output"], {"total": 4, "recorded": 1})
        self.assertEqual(ai["tokens"]["total"], {"total": 14, "recorded": 1})
        self.assertEqual(january["ai"]["tokens"]["total"], {"total": None, "recorded": 0})
        self.assertEqual(ai["monthly_cost"], [
            {"utc_start": "2029-12-01", "estimated_usd": "0.00001234", "priced_requests": 1, "provider_requests": 1},
            {"utc_start": "2030-01-01", "estimated_usd": None, "priced_requests": 0, "provider_requests": 1},
        ])
        self.assertEqual([(row["utc_start"], row["estimated_usd"]) for row in ai["daily_cost"][-3:]],
                         [("2029-12-31", "0.00001234"), ("2030-01-01", None), ("2030-01-02", None)])

    def test_activity_filters_redact_raw_error_data_and_use_utc_bounds(self):
        with patch("app.main.text", side_effect=SQLAlchemyError("private exception marker")):
            self.assertEqual(self.client.get("/health/ready?secret=private-query").status_code, 503)
        created = self.client.post("/api/v1/admin/destinations", headers=self.admin,
                                   json={"name": "private admin fixture", "recommendation": "private note"})
        self.assertEqual(created.status_code, 201)
        boundary = datetime(2030, 1, 1, tzinfo=UTC)
        with Session(app.state.database_engine) as db:
            db.add(AIUsageEvent(account_id=self.traveler_id, requested_at=boundary, quota_date=boundary.date(),
                                provider="gemini", model="private model marker", operation="assistant", outcome="timeout"))
            db.add(SystemEvent(occurred_at=boundary, component="private component", code="private code", http_status=500))
            db.commit()
        first = self.client.get(ACTIVITY, headers=self.admin, params={"limit": 1}).json()
        self.assertTrue(first["has_more"])
        self.assertEqual(first["items"][0]["kind"], "ai")
        rows = self.client.get(ACTIVITY, headers=self.admin, params={"offset": 1}).json()["items"]
        audit = next(row for row in rows if row["kind"] == "audit")
        self.assertEqual(audit["actor_id"], str(self.admin_id))
        self.assertEqual(audit["target_id"], created.json()["id"])
        system = next(row for row in rows if row["kind"] == "system")
        self.assertEqual((system["code"], system["component"], system["http_status"]), ("service_failure", "health", 503))
        filtered = self.client.get(ACTIVITY, headers=self.admin, params={
            "kind": "ai", "code": "timeout", "since": "2030-01-01", "before": "2030-01-02",
        })
        self.assertEqual(filtered.json()["items"], first["items"])
        self.assertIsNone(filtered.json()["items"][0]["actor_id"])
        self.assertEqual(self.client.get(ACTIVITY, headers=self.admin, params={
            "kind": "ai", "before": "2030-01-01",
        }).json()["items"], [])
        self.assertEqual(self.client.get(ACTIVITY, headers=self.admin, params={
            "since": "2030-01-02", "before": "2030-01-01",
        }).status_code, 422)
        unfiltered = self.client.get(ACTIVITY, headers=self.admin)
        self.assertNotIn("private", unfiltered.text)
