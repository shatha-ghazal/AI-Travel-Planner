import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import delete, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.db.models import User
from app.main import app
from app.models.trip import Trip
from postgres_fixture import api_client, fake_settings, login_headers, migrated_schema

PATH = "/api/v1/trips"
ORIGIN = "http://127.0.0.1:8000"


def trip_payload() -> dict:
    return {
        "destination": "Osaka, Japan", "start_date": "2030-04-10", "end_date": "2030-04-10",
        "travelers": 2, "budget": "1500.10", "currency": "jpy",
        "interests": "Museums", "lodging": "Hotel", "transportation": "Rail",
        "itinerary": {"version": 1, "days": [{
            "date": "2030-04-10",
            "morning": [{"title": "City museum", "category": "attraction"}],
            "afternoon": [], "evening": [],
            "expenses": {"activity": "12.10", "transport": "0.20"},
        }]},
    }


@unittest.skipUnless(os.getenv("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL for PostgreSQL integration")
class TripTests(unittest.TestCase):
    def setUp(self) -> None:
        url = self.enterContext(migrated_schema())
        settings = fake_settings(url, auth_jwt_secret=secrets.token_hex(32))
        self.client = self.enterContext(api_client(settings, origin=ORIGIN))
        self.password = secrets.token_urlsafe(24)
        with Session(app.state.database_engine) as db:
            owner = create_account(db, "trip-owner@example.com", self.password, "user")
            self.owner_id = owner.id
            db.commit()

    def log_in(self, email="trip-owner@example.com") -> dict:
        return login_headers(self.client, email, self.password, ORIGIN)

    def create(self, headers, payload=None):
        response = self.client.post(PATH, headers=headers, json=payload if payload is not None else trip_payload())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        trip = response.json()
        self.assertEqual(response.headers["Location"], f"{PATH}/{trip['id']}")
        return trip

    def test_crud_pagination_and_decimal_persistence(self):
        owner = self.log_in()
        self.assertEqual(self.client.get(PATH, headers=owner).json(), [])
        first = self.create(owner)
        days = trip_payload()["itinerary"]["days"]
        two_days = days + [dict(days[0], date="2030-04-11")]
        second = self.create(owner, trip_payload() | {
            "destination": " Kyoto, Japan ", "end_date": "2030-04-11", "budget": "0",
            "itinerary": {"version": 1, "days": two_days},
        })
        self.assertEqual(second["destination"], "Kyoto, Japan")
        self.assertEqual(second["budget"], "0.00")
        self.assertEqual(first["revision"], 1)
        self.assertEqual(first["currency"], "JPY")
        self.assertEqual(first["budget"], "1500.10")
        self.assertEqual(first["itinerary"]["days"][0]["expenses"]["transport"], "0.20")
        res = self.client.get(PATH, headers=owner)
        self.assertEqual(res.status_code, 200)
        trips = res.json()
        self.assertEqual({trip["id"] for trip in trips}, {first["id"], second["id"]})
        self.assertTrue(all("itinerary" not in trip and "owner_id" not in trip for trip in trips))
        self.assertEqual(self.client.get(PATH + "?limit=1&offset=1", headers=owner).json(), trips[1:])
        path = f"{PATH}/{first['id']}"
        self.assertEqual(self.client.get(path, headers=owner).json(), first)

        changes = trip_payload() | {"destination": "Tokyo", "budget": "0.01", "revision": 1}
        result = self.client.put(path, headers=owner, json=changes)
        self.assertEqual(result.status_code, 200)
        changed = result.json()
        self.assertEqual(changed["revision"], 2)
        with Session(app.state.database_engine) as db:
            stored = db.get(Trip, UUID(first["id"]))
            self.assertEqual((stored.owner_id, stored.destination, stored.revision), (self.owner_id, "Tokyo", 2))
            self.assertEqual(stored.budget, Decimal("0.01"))
            self.assertEqual(stored.itinerary, changed["itinerary"])
        self.assertEqual(self.client.put(path, headers=owner, json=changes).status_code, 409)
        self.assertEqual(self.client.delete(path + "?revision=1", headers=owner).status_code, 409)
        self.assertEqual(self.client.get(path, headers=owner).json(), changed)
        deleted = self.client.delete(path + "?revision=2", headers=owner)
        self.assertEqual((deleted.status_code, deleted.content), (204, b""))
        self.assertEqual(self.client.get(path, headers=owner).status_code, 404)

    def test_unauthenticated_inactive_and_cross_account_requests(self):
        owner = self.log_in()
        original = self.create(owner)
        path = f"{PATH}/{original['id']}"

        def request_matrix(headers, status):
            self.assertEqual(self.client.get(path, headers=headers).status_code, status)
            self.assertEqual(self.client.put(path, headers=headers, json=trip_payload() | {"revision": 1}).status_code, status)
            self.assertEqual(self.client.delete(path + "?revision=1", headers=headers).status_code, status)

        request_matrix({}, 401)
        self.assertEqual(self.client.get(PATH).status_code, 401)
        self.assertEqual(self.client.post(PATH, json=trip_payload()).status_code, 401)
        with Session(app.state.database_engine) as db:
            create_account(db, "trip-other@example.com", self.password, "user")
            create_account(db, "trip-admin@example.com", self.password, "admin")
            db.commit()
        for email in ("trip-other@example.com", "trip-admin@example.com"):
            headers = self.log_in(email)
            self.assertEqual(self.client.get(PATH, headers=headers).json(), [])
            request_matrix(headers, 404)
            theirs = self.create(headers)
            self.assertEqual(self.client.get(PATH, headers=owner).json()[0]["id"], original["id"])
            self.assertEqual(self.client.get(f"{PATH}/{theirs['id']}", headers=owner).status_code, 404)
            self.assertEqual(self.client.get(f"{PATH}/{theirs['id']}", headers=headers).status_code, 200)
        self.assertEqual(self.client.get(path, headers=owner).json(), original)
        with Session(app.state.database_engine) as db:
            db.execute(update(User).where(User.id == self.owner_id).values(is_active=False))
            db.commit()
        request_matrix(owner, 401)
        self.assertEqual(self.client.get(PATH, headers=owner).status_code, 401)
        self.assertEqual(self.client.post(PATH, headers=owner, json=trip_payload()).status_code, 401)

    def test_validation_errors_preserve_existing_trip(self):
        owner = self.log_in()
        initial = self.create(owner)
        path = f"{PATH}/{initial['id']}"
        bad_inputs = [
            {"owner_id": str(uuid4())}, {"destination": "   "}, {"destination": "x" * 201},
            {"destination": "bad\x00text"}, {"unrecognized": "synthetic"}, {"travelers": 0},
            {"travelers": 101}, {"travelers": True}, {"budget": "-0.01"}, {"budget": "1.001"},
            {"budget": 1.10}, {"budget": "10000000000"}, {"budget": "NaN"}, {"currency": "ZZZ"},
            {"start_date": "2030-02-30"}, {"start_date": "2030-04-10T00:00:00"},
            {"end_date": "2030-04-09"}, {"end_date": "2032-04-10"}, {"interests": "x" * 501},
            {"transportation": ["Rail"]}, {"lodging": "x" * 201},
        ]
        for changes in bad_inputs:
            with self.subTest(changes=tuple(changes)):
                response = self.client.put(path, headers=owner, json=trip_payload() | changes | {"revision": 1})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {"detail": "Invalid trip input"})
                self.assertEqual(response.headers["Cache-Control"], "no-store")

        valid = trip_payload()["itinerary"]
        for itinerary in (
            valid | {"version": True}, valid | {"version": 2}, valid | {"days": []},
            valid | {"days": valid["days"] * 2},
            valid | {"days": [valid["days"][0] | {"date": "2030-04-11"}]},
            valid | {"days": [valid["days"][0] | {"expenses": {"food": "0.001"}}]},
            valid | {"days": [valid["days"][0] | {"evening": [{"title": "Dinner", "category": "booking"}]}]},
            valid | {"days": [valid["days"][0] | {"evening": [{"title": "Dinner", "category": "dining", "extra": 1}]}]},
        ):
            response = self.client.post(PATH, headers=owner, json=trip_payload() | {"itinerary": itinerary})
            self.assertEqual(response.status_code, 422)
        reversed_days = [dict(valid["days"][0], date="2030-04-11"), deepcopy(valid["days"][0])]
        result = self.client.put(path, headers=owner, json=trip_payload() | {
            "end_date": "2030-04-11", "itinerary": valid | {"days": reversed_days}, "revision": 1,
        })
        self.assertEqual(result.status_code, 422)
        self.assertEqual(self.client.get(PATH + "?limit=101", headers=owner).status_code, 422)
        self.assertEqual(self.client.get(PATH + "?owner_id=other", headers=owner).status_code, 422)
        self.assertEqual(self.client.delete(path, headers=owner).status_code, 422)
        self.assertEqual(self.client.get(path, headers=owner).json(), initial)

    def test_concurrent_updates_have_one_winner(self):
        owner = self.log_in()
        original = self.create(owner)
        path = f"{PATH}/{original['id']}"
        ready = Barrier(2, timeout=10)

        def write(destination):
            ready.wait()
            return self.client.put(path, headers=owner, json=trip_payload() | {
                "destination": destination, "revision": original["revision"],
            })

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, ("Kyoto", "Tokyo")))
        self.assertEqual(sorted(result.status_code for result in results), [200, 409])
        winner = next(result.json() for result in results if result.status_code == 200)
        self.assertEqual(winner["revision"], 2)
        self.assertEqual(self.client.get(path, headers=owner).json(), winner)

    def test_database_constraints_indexes_and_foreign_key(self):
        original = self.create(self.log_in())
        trip_id = UUID(original["id"])
        engine = app.state.database_engine
        inspector = inspect(engine)
        self.assertEqual(inspector.get_pk_constraint("trips")["constrained_columns"], ["id"])
        self.assertIn(["owner_id", "start_date", "id"], [row["column_names"] for row in inspector.get_indexes("trips")])
        owner_fk = next(row for row in inspector.get_foreign_keys("trips") if row["name"] == "fk_trips_owner_id")
        self.assertEqual((owner_fk["referred_table"], owner_fk["options"]["ondelete"]), ("users", "CASCADE"))
        with Session(engine) as db:
            for values, name in (
                ({"destination": "    "}, "ck_trips_destination"),
                ({"end_date": date(2030, 4, 9)}, "ck_trips_dates"),
                ({"travelers": 0}, "ck_trips_travelers"),
                ({"budget": Decimal("-0.01")}, "ck_trips_budget"),
                ({"budget": Decimal("NaN")}, "ck_trips_budget"),
                ({"currency": "ZZZ"}, "ck_trips_currency"),
                ({"revision": 0}, "ck_trips_revision"),
                ({"itinerary": {"version": 1}}, "ck_trips_itinerary"),
                ({"itinerary": {"version": 2, "days": [{}]}}, "ck_trips_itinerary"),
                ({"itinerary": {"version": 1, "days": []}}, "ck_trips_itinerary"),
                ({"owner_id": uuid4()}, "fk_trips_owner_id"),
            ):
                with self.subTest(constraint=name):
                    with self.assertRaises(IntegrityError) as error, db.begin_nested():
                        db.execute(update(Trip).where(Trip.id == trip_id).values(**values))
                    self.assertEqual(error.exception.orig.diag.constraint_name, name)
            db.execute(delete(User).where(User.id == self.owner_id))
            self.assertIsNone(db.scalar(select(Trip.id).where(Trip.id == trip_id)))

    def test_dashboard_currency_groups_local_dates_and_owner_isolation(self):
        dashboard = "/api/v1/dashboard"
        self.assertEqual(self.client.get(dashboard).status_code, 401)
        with Session(app.state.database_engine) as db:
            db.get(User, self.owner_id).name = "Synthetic traveler"
            create_account(db, "budget-other@example.com", self.password, "user")
            create_account(db, "budget-admin@example.com", self.password, "admin")
            db.commit()
        owner = self.log_in()
        self.assertEqual(self.client.get(dashboard, headers=owner).json()["saved_trip_count"], 0)
        today = self.create(owner)
        yesterday = trip_payload()
        yesterday["start_date"] = yesterday["end_date"] = yesterday["itinerary"]["days"][0]["date"] = "2030-04-09"
        yesterday["currency"] = "USD"
        self.create(owner, yesterday)
        self.assertEqual(self.client.get(dashboard + "?timezone=invalid", headers=owner).status_code, 422)
        with patch("app.api.dashboard.datetime") as clock:
            clock.now.side_effect = lambda zone: datetime(2030, 4, 9, 21, tzinfo=UTC).astimezone(zone)
            result = self.client.get(dashboard + "?timezone=Asia/Dubai", headers=owner)
            utc = self.client.get(dashboard, headers=owner).json()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        data = result.json()
        self.assertEqual((data["name"], data["local_date"]), ("Synthetic traveler", "2030-04-10"))
        self.assertEqual((data["saved_trip_count"], data["upcoming_trip_count"]), (2, 1))
        self.assertEqual([trip["id"] for trip in data["upcoming_trips"]], [today["id"]])
        self.assertEqual(utc["upcoming_trip_count"], 2)
        self.assertEqual([group["currency"] for group in data["budgets"]], ["JPY", "USD"])
        self.assertEqual(data["budgets"][0]["total_estimated_expenses"], today["budget_summary"]["total_estimated_expenses"])
        for email in ("budget-other@example.com", "budget-admin@example.com"):
            result = self.client.get(dashboard, headers=self.log_in(email)).json()
            self.assertEqual((result["saved_trips"], result["upcoming_trips"], result["budgets"]), ([], [], []))

    def test_expense_edit_persistence_and_stale_delete_regression(self):
        owner = self.log_in()
        original = self.create(owner)
        path = f"{PATH}/{original['id']}"
        self.assertEqual(self.client.get(path, headers=owner).json()["revision"], 1)
        changes = trip_payload() | {"revision": 1}
        changes["itinerary"]["days"][0]["expenses"]["food"] = "0.15"
        result = self.client.put(path, headers=owner, json=changes)
        self.assertEqual(result.status_code, 200)
        saved = result.json()
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(saved["budget_summary"]["total_estimated_expenses"], "12.45")
        self.assertEqual(saved["itinerary"]["days"][0]["morning"], original["itinerary"]["days"][0]["morning"])
        self.assertEqual(saved["itinerary"]["days"][0]["expenses"]["transport"], "0.20")
        self.assertEqual(self.client.delete(path + "?revision=1", headers=owner).status_code, 409)
        self.assertEqual(self.client.get(path, headers=owner).json(), saved)
        self.assertEqual(self.client.put(path, headers=owner, json=changes).status_code, 409)
        self.assertEqual(self.client.get(path, headers=owner).json(), saved)
