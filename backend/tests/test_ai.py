import json
import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import httpx2
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.ai.contracts import AIRequest, Operation, Outcome, ProviderResponse, TokenUsage
from app.ai.errors import AIAccountError, AIConfigurationError, AIInputError, AIProviderError, AIQuotaError
from app.ai.fake import FakeProvider
from app.ai.gemini import GeminiProvider
from app.ai.service import AIService, configured_provider
from app.auth.accounts import create_account
from app.core.config import Settings
from app.db.session import create_database_engine
from app.models.ai_usage import AIUsageEvent
from app.services.ai_usage import paid_equivalent
from postgres_fixture import fake_settings, migrated_schema

MODEL = "gemini-3.1-flash-lite"


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: str


REQUEST = AIRequest(Operation.SMOKE, "Private synthetic request marker", Destination)


class GeminiAdapterTests(unittest.TestCase):
    def call(self, handler):
        transport = httpx2.MockTransport(handler)
        provider = GeminiProvider(MODEL, SecretStr("synthetic-placeholder"), 1000, transport)
        return provider.generate(REQUEST.prompt, Destination.model_json_schema(), 64)

    def test_real_sdk_encodes_one_fixed_host_structured_request(self):
        observed = []

        def handler(request):
            observed.append(request)
            return httpx2.Response(200, json={
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"destination":"Kyoto"}'}]}}],
                "usageMetadata": {"promptTokenCount": 15, "candidatesTokenCount": 8, "thoughtsTokenCount": 2,
                                  "cachedContentTokenCount": 0, "toolUsePromptTokenCount": 0, "totalTokenCount": 25},
            })
        result = self.call(handler)
        request, = observed
        self.assertEqual(request.headers["X-Server-Timeout"], "1")
        self.assertEqual(request.extensions["timeout"], dict.fromkeys(("connect", "read", "write", "pool"), 1.0))
        self.assertEqual((request.url.scheme, request.url.host, request.url.path),
                         ("https", "generativelanguage.googleapis.com", f"/v1/models/{MODEL}:generateContent"))
        self.assertTrue(request.headers.get("x-goog-api-key") == "synthetic-placeholder")
        body = json.loads(request.content)
        config = body["generationConfig"]
        self.assertEqual(config["responseMimeType"], "application/json")
        self.assertEqual(config["maxOutputTokens"], 64)
        self.assertIn("destination", config["responseJsonSchema"]["properties"])
        self.assertEqual(config["thinkingConfig"]["thinking_level"], "MINIMAL")
        self.assertNotIn("tools", body)
        self.assertEqual(result.usage, TokenUsage(15, 8, 2, 0, 0, 25))
        self.assertEqual(Destination.model_validate_json(result.text).destination, "Kyoto")

    def test_no_retries_and_sanitized_provider_errors(self):
        for status, body, expected in (
            (400, {"status": "INVALID_ARGUMENT"}, Outcome.REQUEST_REJECTED),
            (429, {"status": "RESOURCE_EXHAUSTED"}, Outcome.PROVIDER_QUOTA),
            (503, {"status": "UNAVAILABLE"}, Outcome.PROVIDER_ERROR),
            (503, {"status": "private-marker-status"}, Outcome.PROVIDER_ERROR),
            (504, {"status": "DEADLINE_EXCEEDED"}, Outcome.TIMEOUT),
            (403, {"status": "PERMISSION_DENIED"}, Outcome.CREDENTIALS),
            (400, {"details": [{"reason": "API_KEY_INVALID"}]}, Outcome.CREDENTIALS),
        ):
            with self.subTest(status=status):
                calls = []

                def handler(request):
                    calls.append(request.url.host)
                    return httpx2.Response(status, json={"error": body | {"message": "private marker"}})

                with self.assertRaises(AIProviderError) as caught:
                    self.call(handler)
                self.assertEqual(calls, ["generativelanguage.googleapis.com"])
                self.assertEqual(caught.exception.outcome, expected)
                self.assertEqual(caught.exception.phase, "upstream_api")
                self.assertEqual(caught.exception.http_status, status)
                self.assertEqual(caught.exception.api_status,
                                 body.get("status") if body.get("status") != "private-marker-status" else None)
                self.assertNotIn("private marker", str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)

    def test_local_response_extraction_failure_has_no_upstream_error_fields(self):
        calls = []

        def handler(request):
            calls.append(request.method)
            return httpx2.Response(200, json={"candidates": [{"finishReason": "STOP",
                "content": {"parts": [{"text": '{"destination":"Kyoto"}'}]}}]})

        with patch("app.ai.gemini.extract_usage", side_effect=RuntimeError("private extraction detail")):
            with self.assertRaises(AIProviderError) as caught:
                self.call(handler)
        self.assertEqual(calls, ["POST"])
        self.assertEqual(caught.exception.outcome, Outcome.PROVIDER_ERROR)
        self.assertEqual(caught.exception.phase, "response_extraction")
        self.assertIsNone(caught.exception.http_status)
        self.assertIsNone(caught.exception.api_status)
        self.assertNotIn("private extraction detail", str(caught.exception))

    def test_transport_errors_are_classified_without_retry(self):
        for kind, expected in ((httpx2.ReadTimeout, Outcome.TIMEOUT), (httpx2.ConnectError, Outcome.CONNECTION)):
            with self.subTest(kind=kind):
                calls = []

                def handler(request):
                    calls.append(request.method)
                    raise kind("private marker", request=request)

                with self.assertRaises(AIProviderError) as caught:
                    self.call(handler)
                self.assertEqual(caught.exception.outcome, expected)
                self.assertEqual(calls, ["POST"])

    def test_provider_refusal_empty_truncated_and_partially_known_usage(self):
        for payload, expected in (
            ({"promptFeedback": {"blockReason": "SAFETY"}}, Outcome.REFUSED),
            ({"candidates": [{"finishReason": "SAFETY"}]}, Outcome.REFUSED),
            ({"candidates": [{"finishReason": "MAX_TOKENS"}]}, Outcome.TRUNCATED_OUTPUT),
            ({}, Outcome.EMPTY),
        ):
            with self.subTest(outcome=expected):
                with self.assertRaises(AIProviderError) as caught:
                    self.call(lambda _: httpx2.Response(200, json=payload | {"usageMetadata": {"promptTokenCount": 5}}))
                self.assertEqual(caught.exception.outcome, expected)
                self.assertEqual(caught.exception.usage.input_tokens, 5)
                self.assertIsNone(caught.exception.usage.output_tokens)

    def test_default_fake_missing_credentials_and_free_tier_guard(self):
        self.assertIsInstance(configured_provider(Settings(_env_file=None, ai_provider="fake")), FakeProvider)
        for values in ({"ai_gemini_api_key": None}, {"ai_gemini_api_key": "synthetic-placeholder", "ai_gemini_free_tier_confirmed": False}):
            with self.assertRaises(AIConfigurationError) as caught:
                configured_provider(Settings(_env_file=None, ai_provider="gemini", **values))
            self.assertNotIn("synthetic-placeholder", str(caught.exception))

    def test_sdk_failure_is_distinct_and_sanitized(self):
        with patch("app.ai.gemini.genai.Client", side_effect=ValueError("private SDK marker")):
            with self.assertRaises(AIProviderError) as caught:
                self.call(lambda _: self.fail("Must fail before making a request"))
        self.assertEqual(caught.exception.outcome, Outcome.SDK_ERROR)
        self.assertNotIn("private SDK marker", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)

    def test_decimal_paid_equivalent_and_unknown_fields(self):
        usage = TokenUsage(15, 8, 2, 0, 0, 25)
        self.assertEqual(paid_equivalent("gemini", MODEL, usage), Decimal("0.00001875"))
        self.assertIsNone(paid_equivalent("fake", "offline-fake", usage))
        self.assertIsNone(paid_equivalent("gemini", MODEL, TokenUsage(15, 8)))
        self.assertIsNone(paid_equivalent("gemini", MODEL, TokenUsage(15, 8, 2, 1, 0)))


@unittest.skipUnless(os.getenv("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL for PostgreSQL integration")
class AIServiceTests(unittest.TestCase):
    def setUp(self):
        url = self.enterContext(migrated_schema())
        self.settings = fake_settings(url, ai_provider="fake", ai_account_daily_limit=2, ai_app_daily_limit=3)
        engine = create_database_engine(self.settings.sqlalchemy_url())
        self.addCleanup(engine.dispose)
        self.sessions = sessionmaker(engine)
        password = secrets.token_urlsafe(24)
        with self.sessions.begin() as db:
            self.owner = create_account(db, "ai-owner@example.com", password, "user").id
            self.admin = create_account(db, "ai-admin@example.com", password, "admin").id
            inactive = create_account(db, "ai-inactive@example.com", password, "user")
            inactive.is_active = False
            self.inactive = inactive.id

    def all_events(self):
        with self.sessions() as db:
            return db.scalars(select(AIUsageEvent).order_by(AIUsageEvent.requested_at)).all()

    def test_assistant_deadline_is_independent_of_other_ai_operations(self):
        settings = self.settings.model_copy(update={
            "ai_provider": "gemini", "ai_gemini_free_tier_confirmed": True,
            "ai_gemini_api_key": SecretStr("synthetic-placeholder"),
            "ai_account_daily_limit": 4, "ai_app_daily_limit": 4,
        })
        calls = []

        def respond(request):
            calls.append((request.headers["X-Server-Timeout"], request.extensions["timeout"]["read"]))
            return httpx2.Response(200, json={"candidates": [{"finishReason": "STOP",
                "content": {"parts": [{"text": '{"destination":"Kyoto"}'}]}}]})

        def mocked_adapter(model, key, timeout_ms, **options):
            return GeminiProvider(model, key, timeout_ms, httpx2.MockTransport(respond), **options)

        operations = (Operation.EXTRACT, Operation.ITINERARY, Operation.ASSISTANT)
        with patch("app.ai.service.GeminiProvider", side_effect=mocked_adapter):
            for operation in operations:
                result = AIService(settings, self.sessions).run(self.owner, AIRequest(operation, "Synthetic", Destination))
                self.assertEqual(result.content.destination, "Kyoto")
        self.assertEqual(calls, [("15", 15.0), ("60", 60.0), ("25", 30.0)])
        self.assertEqual([(row.operation, row.outcome) for row in self.all_events()],
                         [(operation.value, "success") for operation in operations])

    def test_fake_success_unknown_usage_and_private_telemetry(self):
        result = AIService(self.settings, self.sessions).run(self.owner, REQUEST)
        self.assertEqual(result.content.destination, "Synthetic Kyoto")
        event, = self.all_events()
        self.assertEqual((event.id, event.account_id, event.outcome), (result.request_id, self.owner, "success"))
        self.assertFalse(event.usage_known)
        self.assertIsNone(event.input_tokens)
        self.assertIsNone(event.estimated_paid_usd)
        self.assertIsNotNone(event.duration_ms)
        values = repr({column.name: getattr(event, column.name) for column in event.__table__.columns})
        self.assertNotIn(REQUEST.prompt, values)
        self.assertNotIn(result.content.destination, values)
        self.assertNotIn(REQUEST.prompt, repr(REQUEST))
        self.assertNotIn(result.content.destination, repr(result))

    def test_invalid_empty_and_timed_out_attempts_consume_quota(self):
        settings = self.settings.model_copy(update={"ai_account_daily_limit": 5, "ai_app_daily_limit": 5, "ai_max_output_bytes": 256})
        examples = (
            (ProviderResponse('{"destination":17}'), Outcome.INVALID_OUTPUT),
            (ProviderResponse('{"destination":"x","extra":"private marker"}'), Outcome.INVALID_OUTPUT),
            (ProviderResponse('{"destination":"' + "x" * 300 + '"}'), Outcome.INVALID_OUTPUT),
            (ProviderResponse("   "), Outcome.EMPTY),
            (AIProviderError(Outcome.TIMEOUT), Outcome.TIMEOUT),
        )
        for fake, outcome in examples:
            with self.assertRaises(AIProviderError) as caught:
                AIService(settings, self.sessions, FakeProvider(fake)).run(self.owner, REQUEST)
            self.assertEqual(caught.exception.outcome, outcome)
            self.assertNotIn("private marker", str(caught.exception))
        with self.assertRaises(AIQuotaError):
            AIService(settings, self.sessions).run(self.owner, REQUEST)
        self.assertEqual([event.outcome for event in self.all_events()], [outcome.value for _, outcome in examples])

    def test_account_app_limits_and_inactive_account(self):
        service = AIService(self.settings, self.sessions)
        for account in (self.inactive, uuid4()):
            with self.assertRaises(AIAccountError):
                service.run(account, REQUEST)
        for _ in range(2):
            service.run(self.owner, REQUEST)
        with self.assertRaises(AIQuotaError) as caught:
            service.run(self.owner, REQUEST)
        self.assertEqual(caught.exception.scope, "account")
        service.run(self.admin, REQUEST)
        with self.assertRaises(AIQuotaError) as caught:
            service.run(self.admin, REQUEST)
        self.assertEqual(caught.exception.scope, "application")
        self.assertEqual([row.account_id for row in self.all_events()], [self.owner, self.owner, self.admin])

    def test_independent_workers_reserve_atomically(self):
        ready = Barrier(8, timeout=15)
        accounts = [self.owner, self.admin] * 4

        def attempt(account):
            ready.wait()
            try:
                AIService(self.settings, self.sessions).run(account, REQUEST)
                return account
            except AIQuotaError:
                return None

        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(attempt, accounts))
        self.assertEqual(len([account for account in results if account is not None]), 3)
        events = self.all_events()
        self.assertEqual(len(events), 3)
        self.assertTrue(all(sum(row.account_id == account for row in events) <= 2 for account in accounts))

    def test_approved_limits_preserve_usage_and_enforce_concurrent_boundaries(self):
        limits = Settings(_env_file=None, ai_provider="fake")
        self.assertEqual((limits.ai_account_daily_limit, limits.ai_app_daily_limit), (50, 300))
        settings = limits.model_copy(update={"database_url": self.settings.database_url})
        today = datetime(2030, 1, 2, 23, 59, 59, tzinfo=UTC)
        operations = (Operation.EXTRACT, Operation.ITINERARY, Operation.ASSISTANT)
        outcomes = (Outcome.SUCCESS, Outcome.INVALID_OUTPUT, Outcome.RESERVED)

        def row(account, timestamp, index):
            return AIUsageEvent(
                account_id=account, requested_at=timestamp, quota_date=timestamp.date(),
                provider="fake", model="offline-fake", operation=operations[index % 3].value,
                outcome=outcomes[index % 3].value,
            )

        password = secrets.token_urlsafe(24)
        with self.sessions.begin() as db:
            other_accounts = [create_account(db, f"quota-other-{i}@example.com", password, "user").id for i in range(5)]
            accounts = [(self.owner, 49), (self.admin, 49)] + [(account, 50) for account in other_accounts[:4]]
            db.add_all([row(account, today, index) for account, count in accounts for index in range(count)])
            db.add(row(self.owner, today - timedelta(days=1), 0))

        def snapshot():
            return {event.id: tuple(getattr(event, column.key) for column in AIUsageEvent.__table__.columns)
                    for event in self.all_events()}

        prior = snapshot()

        def race(accounts, operation):
            ready = Barrier(len(accounts), timeout=15)

            def attempt(account):
                ready.wait()
                try:
                    AIService(settings, self.sessions).run(account, AIRequest(operation, "Synthetic test", Destination))
                    return "success"
                except AIQuotaError as error:
                    return error.scope

            with ThreadPoolExecutor(max_workers=len(accounts)) as workers:
                return list(workers.map(attempt, accounts))

        with patch("app.services.ai_usage.utc_now", return_value=today):
            self.assertCountEqual(race([self.owner, self.owner], Operation.ITINERARY), ["success", "account"])
            self.assertCountEqual(race([self.admin, other_accounts[-1]], Operation.EXTRACT), ["success", "application"])
        events = self.all_events()
        self.assertEqual(sum(event.quota_date == today.date() and event.account_id == self.owner for event in events), 50)
        self.assertEqual(sum(event.quota_date == today.date() for event in events), 300)

        tomorrow = today + timedelta(seconds=1)
        with patch("app.services.ai_usage.utc_now", return_value=tomorrow):
            result = AIService(settings, self.sessions).run(
                self.owner, AIRequest(Operation.ASSISTANT, "Synthetic test", Destination),
            )
        current = snapshot()
        self.assertEqual({key: current[key] for key in prior}, prior)
        with self.sessions() as db:
            self.assertEqual(db.get(AIUsageEvent, result.request_id).quota_date, tomorrow.date())

    def test_utc_rollover_and_rejected_input_do_not_reuse_reservations(self):
        settings = self.settings.model_copy(update={"ai_account_daily_limit": 1, "ai_app_daily_limit": 1, "ai_max_input_bytes": 256})
        service = AIService(settings, self.sessions)
        with self.assertRaises(AIInputError):
            service.run(self.owner, AIRequest(Operation.SMOKE, "x" * 300, Destination))
        first = datetime(2030, 1, 1, 23, 59, 59, tzinfo=UTC)
        second = datetime(2030, 1, 2, tzinfo=UTC)
        with patch("app.services.ai_usage.utc_now", return_value=first):
            service.run(self.owner, REQUEST)
            with self.assertRaises(AIQuotaError):
                service.run(self.admin, REQUEST)
        with patch("app.services.ai_usage.utc_now", return_value=second):
            service.run(self.owner, REQUEST)
        self.assertEqual([row.quota_date for row in self.all_events()], [first.date(), second.date()])

    def test_interrupted_attempt_stays_counted(self):
        class Interrupted(FakeProvider):
            def generate(self, prompt, schema, max_output_tokens):
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            AIService(self.settings, self.sessions, Interrupted()).run(self.owner, REQUEST)
        row, = self.all_events()
        self.assertEqual(row.outcome, "interrupted")
        self.assertIsNone(row.estimated_paid_usd)

    def test_mocked_gemini_cost_is_persisted_without_raw_content(self):
        transport = httpx2.MockTransport(lambda _: httpx2.Response(200, json={
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"destination":"Kyoto"}'}]}}],
            "usageMetadata": {"promptTokenCount": 15, "candidatesTokenCount": 8, "thoughtsTokenCount": 2,
                              "cachedContentTokenCount": 0, "toolUsePromptTokenCount": 0},
        }))
        provider = GeminiProvider(MODEL, SecretStr("synthetic-placeholder"), 1000, transport)
        AIService(self.settings, self.sessions, provider).run(self.admin, REQUEST)
        row, = self.all_events()
        self.assertEqual(row.estimated_paid_usd, Decimal("0.00001875"))
        self.assertTrue(row.usage_known)
        self.assertEqual(row.thought_tokens, 2)
        self.assertIsNone(row.total_tokens)
