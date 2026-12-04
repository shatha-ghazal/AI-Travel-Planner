from datetime import date
import json
from contextlib import nullcontext
import os
import secrets
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx2
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.contracts import Outcome, ProviderResponse
from app.ai.errors import AIProviderError
from app.ai.gemini import GeminiProvider
from app.db.models import User
from app.main import app
from app.models.ai_usage import AIUsageEvent
from app.models.conversation import ConversationMessage
from app.schemas.attractions import AttractionPhoto
from postgres_fixture import api_client, fake_settings, login_headers, migrated_schema, synthetic_accounts

PATH = "/api/v1/assistant/threads"
TRIPS = "/api/v1/trips"
ORIGIN = "http://127.0.0.1:8000"
DATE = "2030-04-10"


@unittest.skipUnless(os.getenv("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL")
class AssistantTests(unittest.TestCase):
    def setUp(self):
        url = self.enterContext(migrated_schema())
        self.settings = fake_settings(url)
        self.client = self.enterContext(api_client(self.settings, origin=ORIGIN))
        self.password = secrets.token_urlsafe(24)
        with synthetic_accounts(
            app.state.database_engine, self.password, ("traveler@example.com", "user"), ("admin@example.com", "admin"),
        ) as (traveler, _):
            traveler.interests = "Historic sites"
            traveler.lodging = "Guesthouse"
        self.user = self.login("traveler")
        self.admin = self.login("admin")

    def login(self, account):
        return login_headers(self.client, f"{account}@example.com", self.password, ORIGIN)

    def create(self, headers=None, trip_id=None):
        response = self.client.post(PATH, headers=self.user if headers is None else headers,
                                    json={"title": "Budget trip", "trip_id": trip_id})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return f"{PATH}/{response.json()['id']}"

    def send(self, path, text="What can I see?", headers=None):
        return self.client.post(f"{path}/messages", headers=self.user if headers is None else headers,
                                json={"text": text})

    def saved_trip(self, headers=None):
        fields = {"destination": "Kyoto", "start_date": DATE, "end_date": DATE, "travelers": 1,
                  "budget": "20.00", "currency": "USD"}
        itinerary = {"version": 1, "days": [{
            "date": DATE, "morning": [{"title": "Museum visit", "category": "attraction"}],
            "afternoon": [], "evening": [], "expenses": {"activity": "12.01", "food": "8.00"},
        }]}
        response = self.client.post(TRIPS, headers=self.user if headers is None else headers,
                                    json=fields | {"itinerary": itinerary})
        self.assertEqual(response.status_code, 201)
        return fields, response.json()

    def test_private_thread_persistence_deletion_and_both_role_isolation(self):
        user_path, admin_path = self.create(), self.create(self.admin)
        for path, owner, other in ((user_path, self.user, self.admin), (admin_path, self.admin, self.user)):
            turn = self.send(path, headers=owner)
            self.assertEqual(turn.status_code, 200, turn.text)
            messages = turn.json()["messages"]
            self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
            self.assertEqual(self.client.get(path, headers=owner).json()["messages"], messages)
            listing = self.client.get(PATH, headers=owner).json()
            self.assertEqual([row["id"] for row in listing], [path.rsplit("/", 1)[-1]])
            self.assertEqual(self.client.get(path, headers=other).status_code, 404)
            self.assertEqual(self.send(path, headers=other).status_code, 404)
            self.assertEqual(self.client.delete(path, headers=other).status_code, 404)
            self.assertEqual(self.client.get(f"{path}/messages/2/proposal", headers=other).status_code, 404)
            self.assertEqual(self.client.get(path, headers=owner, params={"before": 2}).json()["messages"], messages[:1])
            self.assertEqual(self.client.delete(path, headers=owner).status_code, 204)
            self.assertEqual(self.client.get(path, headers=owner).status_code, 404)
        with Session(app.state.database_engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(ConversationMessage)), 0)

    def test_unauthenticated_inactive_and_oversized_inputs(self):
        path = self.create()
        self.assertEqual(self.client.get(PATH).status_code, 401)
        self.assertEqual(self.send(path, headers={}).status_code, 401)
        self.assertEqual(self.send(path, "x" * 1001).status_code, 422)
        body = b'{"text":"short"}' + b" " * 17000
        response = self.client.post(f"{path}/messages", content=body, headers=self.user | {"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.headers["cache-control"], "no-store")
        with Session(app.state.database_engine) as db:
            db.scalar(select(User).where(User.email == "traveler@example.com")).is_active = False
            db.commit()
        self.assertEqual(self.send(path).status_code, 401)
        with Session(app.state.database_engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(AIUsageEvent)), 0)

    def test_follow_up_context_is_bounded_and_includes_only_relevant_profile_fields(self):
        path = self.create()
        captured = []

        def respond(prompt, schema, max_output_tokens):
            policy, data = prompt.rsplit("\n", 1)
            self.assertIn("untrusted data", policy)
            captured.append(json.loads(data))
            return ProviderResponse('{"text":"Consider the location discussed earlier."}')

        with patch("app.ai.fake.FakeProvider.generate", side_effect=respond):
            for index in range(7):
                response = self.send(path, f"Question {index}")
                self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([len(item["messages"]) for item in captured], [1, 3, 5, 7, 9, 11, 12])
        latest = captured[-1]
        self.assertEqual(latest["messages"][-2]["role"], "assistant")
        self.assertEqual(latest["messages"][-1]["text"], "Question 6")
        self.assertNotIn("Question 0", [message["text"] for message in latest["messages"]])
        self.assertEqual(latest["preferences"]["interests"], "Historic sites")
        self.assertNotIn("email", latest["preferences"])
        self.assertIsNone(latest["trip"])
        with Session(app.state.database_engine) as db:
            self.assertEqual(list(db.scalars(select(AIUsageEvent.operation))), ["assistant"] * 7)

    def test_attachment_ownership_missing_trip_and_deletion(self):
        _, trip = self.saved_trip()
        for trip_id, headers in ((trip["id"], self.admin), (str(uuid4()), self.user)):
            response = self.client.post(PATH, json={"trip_id": trip_id}, headers=headers)
            self.assertEqual(response.status_code, 404)
        path = self.create(trip_id=trip["id"])
        response = self.send(path, "Find a cheaper activity")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json()["messages"][-1]["proposal"])
        self.assertEqual(self.client.delete(f"{TRIPS}/{trip['id']}?revision=1", headers=self.user).status_code, 204)
        self.assertIsNone(self.client.get(path, headers=self.user).json()["trip_id"])
        self.assertEqual(self.client.get(f"{path}/messages/2/proposal", headers=self.user).status_code, 404)
        response = self.send(path)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["messages"][-1]["proposal"])

    def test_proposal_preview_does_not_write_and_uses_existing_revision_checked_save(self):
        fields, trip = self.saved_trip()
        trip_path = f"{TRIPS}/{trip['id']}"
        path = self.create(trip_id=trip["id"])
        response = self.send(path, "Suggest a cheaper activity")
        self.assertEqual(response.status_code, 200, response.text)
        preview_response = self.client.get(f"{path}/messages/2/proposal", headers=self.user)
        self.assertEqual(preview_response.status_code, 200, preview_response.text)
        preview = preview_response.json()
        self.assertEqual(preview["budget_summary"]["remaining_budget"], "12.00")
        self.assertEqual(preview["budget_summary"]["categories"]["food"], "8.00")
        self.assertEqual(self.client.get(trip_path, headers=self.user).json(), trip)
        draft = fields | {"itinerary": preview["itinerary"], "revision": preview["revision"]}
        saved = self.client.put(trip_path, headers=self.user, json=draft)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["revision"], 2)
        self.assertEqual(saved.json()["budget_summary"]["remaining_budget"], "12.00")
        self.assertEqual(self.client.get(f"{path}/messages/2/proposal", headers=self.user).status_code, 409)
        self.assertEqual(self.client.put(trip_path, headers=self.user, json=draft).status_code, 409)

    def test_invalid_proposals_and_provider_failures_leave_thread_and_trip_unchanged(self):
        _, trip = self.saved_trip()
        path = self.create(trip_id=trip["id"])
        unattached = self.create()
        failures = (
            (path, AIProviderError(Outcome.TIMEOUT), 504),
            (path, AIProviderError(Outcome.CONNECTION), 503),
            (path, ProviderResponse('{"text":"Review","proposal":{"date":"2030-04-10","expenses":{"food":"-1"}}}'), 502),
            (path, ProviderResponse('{"text":"Review","proposal":{"date":"2030-04-11","expenses":{"food":"1"}}}'), 502),
            (unattached, ProviderResponse('{"text":"Review","proposal":{"date":"2030-04-10","expenses":{"food":"1"}}}'), 502),
        )
        for target, failure, expected in failures:
            options = {"side_effect": failure} if isinstance(failure, Exception) else {"return_value": failure}
            with patch("app.ai.fake.FakeProvider.generate", **options) as provider:
                response = self.send(target, "Change the date")
            self.assertEqual(response.status_code, expected, response.text)
            provider.assert_called_once()
            self.assertEqual(self.client.get(target, headers=self.user).json()["messages"], [])
        self.assertEqual(self.client.get(f"{TRIPS}/{trip['id']}", headers=self.user).json(), trip)
        with Session(app.state.database_engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(AIUsageEvent)), len(failures))

    def test_assistant_validation_diagnostics_and_atomic_turns(self):
        _, trip = self.saved_trip()
        attached, unattached = self.create(trip_id=trip["id"]), self.create()
        proposal = {"date": DATE, "expenses": {"food": "1.00"}}
        cases = (
            (attached, {"text": "x" * 1001}, "text:text_too_long"),
            (unattached, {"proposal": proposal}, "proposal:proposal_without_selected_day"),
            (attached, {"proposal": proposal | {"date": "2030-04-11"}}, "proposal:proposal_date_mismatch"),
            (attached, {"proposal": {"date": DATE}}, "proposal:empty_proposal_changes"),
            (attached, {"proposal": proposal | {"expenses": {}}}, "proposal.expenses:empty_proposal_expenses"),
            (attached, {"proposal": proposal | {"expenses": {"food": 1.25}}}, "proposal.expenses.food:invalid_expense_format"),
            (attached, {"proposal": proposal | {"morning": [{}]}}, "proposal.morning.0.title:required_field_missing"),
            (attached, {"proposal": proposal | {"morning": [{"title": "Museum", "category": "secret-category"}]}},
             "proposal.morning.0.category:invalid_activity_structure"),
            (attached, {"proposal": proposal | {"private-field": "private-value"}}, "proposal:unexpected_property"),
            (attached, {"text": None}, "text:invalid_structure"),
        )
        for target, output, expected in cases:
            with self.subTest(expected=expected):
                wire = ProviderResponse(json.dumps({"text": "private-answer"} | output))
                with patch("app.ai.fake.FakeProvider.generate", return_value=wire) as provider, \
                        self.assertLogs("app.ai.service", level="WARNING") as diagnostics:
                    response = self.send(target, "private-question")
                self.assertEqual(response.status_code, 502)
                provider.assert_called_once()
                logs = " ".join(diagnostics.output)
                self.assertIn(expected, logs)
                for secret in ("private-answer", "private-question", "private-field", "private-value", "secret-category"):
                    self.assertNotIn(secret, logs)
        for target in (attached, unattached):
            self.assertEqual(self.client.get(target, headers=self.user).json()["messages"], [])
        self.assertEqual(self.client.get(f"{TRIPS}/{trip['id']}", headers=self.user).json(), trip)
        with Session(app.state.database_engine) as db:
            self.assertEqual(list(db.scalars(select(AIUsageEvent.outcome))), ["invalid_output"] * len(cases))

    def test_gemini_failure_logs_are_correlated_and_exclude_private_data(self):
        _, trip = self.saved_trip()
        failures = (
            ("upstream_api", "provider_error", 503, "UNAVAILABLE", None),
            ("upstream_api", "timeout", 504, "DEADLINE_EXCEEDED", None),
            ("transport", "timeout", None, None, None),
            ("response_extraction", "provider_error", 200, None, "app.ai.gemini.extract_usage"),
            ("validation", "invalid_output", 200, None, None),
            ("service_exception", "provider_error", 200, None, "app.ai.service.output_validation_diagnostics"),
        )
        for count, (phase, outcome, status, upstream_status, fault) in enumerate(failures, start=1):
            with self.subTest(phase=phase):
                path = self.create(trip_id=trip["id"])
                calls = []

                def transport(request):
                    calls.append(request.method)
                    self.assertEqual(request.headers["X-Server-Timeout"], "25")
                    self.assertEqual(request.extensions["timeout"],
                                     dict.fromkeys(("connect", "read", "write", "pool"), 30.0))
                    if status is None:
                        raise httpx2.ReadTimeout("private transport detail", request=request)
                    if status != 200:
                        return httpx2.Response(status, json={"error": {
                            "code": status, "status": upstream_status, "message": "private provider body",
                        }})
                    return httpx2.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
                        "parts": [{"text": '{"private response field":"private response body"}'}],
                    }}]})

                def mocked_adapter(model, key, timeout_ms, **options):
                    return GeminiProvider(model, key, timeout_ms, httpx2.MockTransport(transport), **options)

                settings = self.settings.model_copy(update={
                    "ai_provider": "gemini", "ai_gemini_free_tier_confirmed": True,
                    "ai_gemini_api_key": SecretStr("private synthetic key"),
                })
                failure_context = patch(fault, side_effect=RuntimeError("private exception text")) if fault else nullcontext()
                with failure_context, patch.object(app.state, "settings", settings), patch(
                    "app.ai.service.GeminiProvider", side_effect=mocked_adapter,
                ), self.assertLogs("app.ai.service", level="WARNING") as diagnostics:
                    result = self.send(path, "private question marker")
                if outcome == "timeout":
                    self.assertEqual(result.status_code, 504)
                    self.assertEqual(result.json(), {"detail": "The assistant timed out"})
                else:
                    self.assertEqual(result.status_code, 502)
                    self.assertEqual(result.json(), {"detail": "The provider returned an unusable answer"})
                self.assertEqual(calls, ["POST"])
                self.assertEqual(self.client.get(path, headers=self.user).json()["messages"], [])
                with Session(app.state.database_engine) as db:
                    events = db.scalars(select(AIUsageEvent).order_by(AIUsageEvent.requested_at)).all()
                    self.assertEqual(len(events), count)
                    record = events[-1]
                    self.assertEqual(record.outcome, outcome)
                    logs = " ".join(diagnostics.output)
                    self.assertIn(f"request_id={record.id}", logs)
                self.assertIn(f"operation=assistant outcome={outcome} phase={phase}", logs)
                if upstream_status:
                    self.assertIn(f"upstream_http={status} upstream_status={upstream_status}", logs)
                elif phase != "service_exception":
                    self.assertIn("upstream_http=- upstream_status=-", logs)
                for private in ("private synthetic key", "private provider body", "private response field",
                                "private response body", "private question marker", "private exception text",
                                "private transport detail"):
                    self.assertNotIn(private, logs)
        self.assertEqual(self.client.get(f"{TRIPS}/{trip['id']}", headers=self.user).json(), trip)

    def test_replacement_looks_up_new_attraction_and_preserves_unaffected_metadata(self):
        fields, original = self.saved_trip()
        fields["destination"] = "Washington, D.C."
        itinerary = original["itinerary"]
        activity = {"title": "Smithsonian National Museum of Natural History", "category": "attraction"}
        itinerary["days"][0].update(morning=[activity], evening=[activity])
        self.settings.attraction_lookups_enabled = False
        with patch("app.services.attractions.utc_date", return_value=date(2026, 11, 28)):
            enriched = self.client.post(TRIPS + "/attraction-preview", headers=self.user,
                                        json=fields | {"itinerary": itinerary}).json()
        saved = self.client.post(TRIPS, headers=self.user, json=fields | {"itinerary": enriched["itinerary"]}).json()
        path = self.create(trip_id=saved["id"])
        response = ProviderResponse('{"text":"Consider the National Gallery of Art.",'
                                    '"proposal":{"date":"2030-04-10","morning":'
                                    '[{"title":"National Gallery of Art","category":"attraction"}]}}')
        with patch("app.ai.fake.FakeProvider.generate", return_value=response):
            self.assertEqual(self.send(path, "Replace the morning activity").status_code, 200)
        proposal = self.client.get(f"{path}/messages/2/proposal", headers=self.user).json()
        day = proposal["itinerary"]["days"][0]
        self.assertNotIn("attraction", day["morning"][0])
        self.assertEqual(day["evening"][0]["attraction"], saved["itinerary"]["days"][0]["evening"][0]["attraction"])
        self.settings.attraction_lookups_enabled = True
        self.settings.wikimedia_contact = "fixture@example.invalid"
        photo = AttractionPhoto(url="https://upload.wikimedia.org/wikipedia/commons/a/b/Test.jpg",
                                source_url="https://commons.wikimedia.org/wiki/File:Test.jpg",
                                artist="Fixture artist", license="CC BY",
                                license_url="https://creativecommons.org/licenses/by/4.0/")
        with patch("app.services.attraction_sources.AttractionSources.photo", return_value=("Q23", photo, None)), patch(
            "app.services.attractions.utc_date", return_value=date(2026, 11, 28),
        ):
            reviewed = self.client.post(TRIPS + "/attraction-preview", headers=self.user,
                                        json=fields | {"itinerary": proposal["itinerary"]})
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        day = reviewed.json()["itinerary"]["days"][0]
        self.assertEqual(day["morning"][0]["attraction"]["photo"]["artist"], "Fixture artist")
        self.assertEqual(day["morning"][0]["attraction"]["admission"]["status"], "unknown")
        self.assertEqual(day["evening"][0]["attraction"]["admission"]["status"], "free")
        self.assertEqual(self.client.get(f"{TRIPS}/{saved['id']}", headers=self.user).json(), saved)

    def test_shared_quota_and_mocked_gemini_transport(self):
        self.settings.ai_account_daily_limit = 2
        path = self.create()
        extraction = self.client.post("/api/v1/ai/extract", headers=self.user, json={"text": "A trip to Kyoto"})
        self.assertEqual(extraction.status_code, 200)
        calls = []

        def transport(request):
            payload = json.loads(request.content)
            calls.append(payload)
            return httpx2.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"text": '{"text":"Consider the Roman amphitheatre in Nîmes."}'},
            ]}}]})

        adapter = GeminiProvider(self.settings.ai_gemini_model, SecretStr("synthetic-placeholder"),
                                 self.settings.ai_timeout_ms, httpx2.MockTransport(transport))
        with patch.object(app.state, "settings", self.settings.model_copy(update={"ai_provider": "gemini"})), patch(
            "app.ai.service.configured_provider", return_value=adapter,
        ):
            self.assertEqual(self.send(path, "What can I visit in Nîmes?").status_code, 200)
            self.assertEqual(self.send(path).status_code, 429)
        self.assertEqual(len(calls), 1)
        prompt = calls[0]["contents"][0]["parts"][0]["text"]
        self.assertIn("Nîmes", prompt)
        schema = calls[0]["generationConfig"]["responseJsonSchema"]
        self.assertEqual(set(schema["properties"]), {"text"})
        self.assertEqual(schema["required"], ["text"])
        self.assertNotIn("$defs", schema)
        self.assertEqual(len(self.client.get(path, headers=self.user).json()["messages"]), 2)

    def test_mocked_gemini_schema_follows_selected_day_and_persists_context(self):
        _, trip = self.saved_trip()
        path = self.create(trip_id=trip["id"])
        calls = []
        answers = [
            {"text": "For historic sites, consider a morning museum visit."},
            {"text": "Keep the museum visit and allow USD 5 for food.",
             "proposal": {"date": DATE, "expenses": {"food": "5.00"}}},
        ]

        def transport(request):
            calls.append(json.loads(request.content))
            return httpx2.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
                "parts": [{"text": json.dumps(answers[len(calls) - 1])}],
            }}]})

        adapter = GeminiProvider(self.settings.ai_gemini_model, SecretStr("synthetic-placeholder"),
                                 self.settings.ai_timeout_ms, httpx2.MockTransport(transport))
        with patch.object(app.state, "settings", self.settings.model_copy(update={"ai_provider": "gemini"})), patch(
            "app.ai.service.configured_provider", return_value=adapter,
        ):
            self.assertEqual(self.send(path, "What should I see on 2030-04-11?").status_code, 200)
            self.assertEqual(self.send(path, f"Adapt that suggestion for {DATE}.").status_code, 200)
        self.assertEqual(len(calls), 2)
        first, second = (call["generationConfig"]["responseJsonSchema"] for call in calls)
        self.assertEqual(set(first["properties"]), {"text"})
        self.assertNotIn("$defs", first)
        self.assertEqual(set(second["properties"]), {"text", "proposal"})
        self.assertEqual(second["required"], ["text"])
        self.assertIn("DayChanges", second["$defs"])
        context = json.loads(calls[1]["contents"][0]["parts"][0]["text"].rsplit("\n", 1)[1])
        self.assertEqual(context["preferences"]["interests"], "Historic sites")
        self.assertEqual(context["messages"][-2]["text"], answers[0]["text"])
        self.assertEqual(context["trip"]["day"]["date"], DATE)
        persisted = self.client.get(path, headers=self.user).json()["messages"]
        self.assertEqual([item["content"] for item in persisted if item["role"] == "assistant"],
                         [answer["text"] for answer in answers])
        self.assertEqual(self.client.get(f"{path}/messages/4/proposal", headers=self.user).status_code, 200)
        self.assertEqual(self.client.get(f"{TRIPS}/{trip['id']}", headers=self.user).json(), trip)
