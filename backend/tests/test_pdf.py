from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from os import environ
from unittest import TestCase, skipUnless
from uuid import uuid4

from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.main import app
from app.models.ai_usage import AIUsageEvent
from app.schemas.trip import TripDetail
from app.services.pdf import render_trip_pdf
from postgres_fixture import api_client, fake_settings, migrated_schema

TRIPS = "/api/v1/trips"
ORIGIN = "http://127.0.0.1:8000"
START = date(2030, 4, 10)
SOURCE = "https://example.org/admission?adult=1&group=2"


def trip_payload(days: int = 1) -> dict:
    return {
        "destination": "Kyoto \u4eac\u90fd and Qu\u00e9bec",
        "start_date": START.isoformat(),
        "end_date": (START + timedelta(days=days - 1)).isoformat(),
        "travelers": 2,
        "currency": "EUR",
        "budget": "200.00",
        "transportation": "Rail and local buses",
        "itinerary": {"version": 1, "days": [{
            "date": (START + timedelta(days=index)).isoformat(),
            "morning": [{"title": f"Museum stop {index + 1}", "category": "attraction",
                         "description": "Visit local historic exhibits. \u5e73\u5b89\u795e\u5bae \u0391\u03b8\u03ae\u03bd\u03b1 \u041a\u0438\u0457\u0432."}],
            "afternoon": [{"title": "City tram", "category": "transport", "description": "Take the tram to the market."}],
            "evening": [],
            "expenses": {"accommodation": "5.00", "food": "8.00", "transport": "2.00", "activity": "4.00", "other": "1.00"},
        } for index in range(days)]},
    }


def fixture_trip(days: int = 1, *, convertible: bool = True) -> TripDetail:
    body = trip_payload(days)
    activity = body["itinerary"]["days"][0]["morning"][0]
    activity["attraction"] = {
        "identity": "Fixture Museum", "seal": "0" * 64,
        "photo": {"url": "https://upload.wikimedia.org/photo.jpg", "source_url": "https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                  "artist": "Fixture photographer", "license": "CC BY-SA 4.0",
                  "license_url": "https://creativecommons.org/licenses/by-sa/4.0/"},
        "admission": {"status": "fixed", "source_url": SOURCE, "verified_on": "2026-11-30",
                      "original_currency": "EUR" if convertible else "JPY",
                      "original_amount": "20.00", "usd_per_person": "21.91" if convertible else None,
                      "usd_group_total": "43.83" if convertible else None, "group_travelers": 2},
    }
    now = datetime(2026, 11, 30, tzinfo=UTC)
    return TripDetail.model_validate(body | {"id": uuid4(), "revision": 1, "created_at": now, "updated_at": now})


class PdfRenderingTests(TestCase):
    def test_compact_portrait_content_links_and_no_images(self):
        reader = PdfReader(BytesIO(render_trip_pdf(fixture_trip())))
        self.assertEqual(len(reader.pages), 1)
        page = reader.pages[0]
        self.assertLess(page.mediabox.width, page.mediabox.height)
        extracted = page.extract_text()
        for expected in ("Kyoto \u4eac\u90fd and Qu\u00e9bec", "\u5e73\u5b89\u795e\u5bae", "\u0391\u03b8\u03ae\u03bd\u03b1", "\u041a\u0438\u0457\u0432",
                         "Rail and local buses", "Morning", "Afternoon", "Evening", "Take the tram to the market.",
                         "$21.91 USD per person", "$43.83 USD", "verified fixed price", "2026-11-30",
                         "Total estimated expenses", "Daily estimated expenses: EUR 56.00", "Remaining budget",
                         "EUR 144.00", "Official admission prices may change"):
            self.assertIn(expected, extracted)
        self.assertNotIn("Fixture photographer", extracted)
        self.assertEqual(len(page.images), 0)
        self.assertEqual([ref.get_object()["/A"]["/URI"] for ref in page["/Annots"]], [SOURCE])

    def test_long_itinerary_wraps_and_keeps_all_days(self):
        trip = fixture_trip(30)
        trip.itinerary.days[0].morning[0].description = '<img src="file:///private-file.jpg"/> ' + 'Longtext' * 50
        reader = PdfReader(BytesIO(render_trip_pdf(trip)))
        self.assertGreater(len(reader.pages), 2)
        extracted = "\n".join(page.extract_text() for page in reader.pages)
        self.assertIn('<img src="file:///private-file.jpg"/>', extracted)
        self.assertIn("Museum stop 30", extracted)
        for index in range(30):
            self.assertIn((START + timedelta(days=index)).isoformat(), extracted)
        self.assertTrue(all(len(page.images) == 0 for page in reader.pages))

    def test_admission_unknown_free_variable_starting_and_incomplete_budget(self):
        trip = fixture_trip(convertible=False)
        day = trip.itinerary.days[0]
        template = day.morning[0]
        for status in ("free", "variable", "starting", "unknown"):
            admission = template.attraction.admission.model_copy(update={"status": status})
            if status == "starting":
                admission = admission.model_validate(admission.model_dump() | {"usd_per_person": "5.00", "usd_group_total": "10.00"})
            day.evening.append(template.model_copy(update={
                "title": status.title() + " admission stop", "description": None,
                "attraction": template.attraction.model_copy(update={"admission": admission}),
            }))
        extracted = "\n".join(page.extract_text() for page in PdfReader(BytesIO(render_trip_pdf(trip))).pages)
        for expected in ("USD price unavailable", "Free \u2014 $0.00 USD per person", "price varies (verified source)",
                         "From $5.00 USD per person", "Group minimum (2): $10.00 USD",
                         "Admission: not verified.", "Unavailable - incomplete estimate", "conversion."):
            self.assertIn(expected, " ".join(extracted.split()))
        self.assertNotIn("JPY 20.00", extracted)


@skipUnless(environ.get("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL")
class PdfApiTests(TestCase):
    def test_owner_download_for_both_roles_headers_and_read_only(self):
        url = self.enterContext(migrated_schema())
        settings = fake_settings(url, ai_provider="fake", auth_jwt_secret=uuid4().hex * 2)
        client = self.enterContext(api_client(settings, origin=ORIGIN))
        password = uuid4().hex
        with Session(app.state.database_engine) as db:
            create_account(db, "operator@example.com", password, "admin")
            create_account(db, "traveler@example.com", password, "user")
            db.commit()
        headers = []
        for email in ("operator@example.com", "traveler@example.com"):
            login = client.post("/api/v1/auth/login", headers={"Origin": ORIGIN}, json={"email": email, "password": password})
            self.assertEqual(login.status_code, 200)
            headers.append({"Authorization": "Bearer " + login.json()["access_token"]})
        for owner, other in (headers, headers[::-1]):
            created = client.post(TRIPS, headers=owner, json=trip_payload())
            self.assertEqual(created.status_code, 201, created.text)
            trip = created.json()
            path = TRIPS + "/" + trip["id"]
            self.assertEqual(client.get(path + "/pdf").status_code, 401)
            self.assertEqual(client.get(path + "/pdf", headers=other).status_code, 404)
            result = client.get(path + "/pdf", headers=owner)
            self.assertEqual(result.status_code, 200, result.text if result.status_code != 200 else "")
            self.assertEqual(result.headers["content-type"], "application/pdf")
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(result.headers["x-content-type-options"], "nosniff")
            self.assertIn('attachment; filename="Kyoto-and-Quebec-2030-04-10.pdf"', result.headers["content-disposition"])
            self.assertIn("filename*=UTF-8''Kyoto-%E4%BA%AC%E9%83%BD-and-Qu%C3%A9bec", result.headers["content-disposition"])
            self.assertTrue(result.content.startswith(b"%PDF-"))
            self.assertEqual(client.get(path, headers=owner).json(), trip)
        with Session(app.state.database_engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(AIUsageEvent)), 0)
