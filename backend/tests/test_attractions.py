from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
import os
import secrets
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx2
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.main import app
from app.models.ai_usage import AIUsageEvent
from app.schemas.attractions import Admission, AttractionPhoto, ExchangeRate
from app.schemas.trip import TripCreate
from app.services.admission import VERIFIED, convert_admission, official_admission, reference_rates
from app.services.attraction_sources import AttractionSources, GeographicOutcome, COMMONS, ENTITY_BATCH, PhotoSourceError, MAX_BYTES, RATES, WIKIDATA, WIKIPEDIA, DIAGNOSTIC_PHOTO_REQUESTS, MAX_REQUESTS, cache, destination_key, remember, retry_after, start_date_rejection
from app.services.attractions import enrich_trip, lookup_photo, trusted_itinerary
from app.services.budget import calculate_budget, group_by_currency
from postgres_fixture import api_client, fake_settings, migrated_schema

TODAY = VERIFIED
ACTIVITY = {"title": "Acropolis Museum", "category": "attraction"}
SECRET = "synthetic-seal-key"


def trip_payload(days=1, currency="GBP", destination="Athens, Greece", activity=ACTIVITY):
    first = date(2030, 1, 1)
    return TripCreate.model_validate({
        "destination": destination, "start_date": first, "end_date": first + timedelta(days=days - 1),
        "travelers": 2, "currency": currency, "budget": "100.00",
        "itinerary": {"version": 1, "days": [{
            "date": first + timedelta(days=index), "morning": [activity], "afternoon": [activity], "evening": [],
            "expenses": {"activity": "5.00", "food": "10.00"},
        } for index in range(days)]},
    })


def rate(currency, value):
    return ExchangeRate(currency=currency, rate=Decimal(value), source="ECB via Frankfurter",
                        converted_on=TODAY, rate_date=TODAY)


def place(kind, *, label="", country=None, parent=None, iso=None):
    facts = {"P31": {"id": kind}}
    if country:
        facts["P17"] = {"id": country}
    if parent:
        facts["P131"] = {"id": parent}
    if iso:
        facts["P298"] = iso
    return {"labels": {"en": {"value": label}}, "claims": {
        key: [{"mainsnak": {"datavalue": {"value": value}}}] for key, value in facts.items()
    }}


def complex_destination_fixture(calls, *, ambiguous=False, with_image=True):
    def statement(value):
        return {"mainsnak": {"datavalue": {"value": value}}}

    places = {
        "Q1": place("Q515", country="Q20"),
        "Q20": place("Q6256", label="Greece"),
        "Q30": place("Q200", parent="Q1"),
        "Q31": place("Q200", parent="Q1"),
    }
    if with_image:
        places["Q30"]["claims"]["P18"] = [statement("Museum.jpg")]
    for index in range(7):
        places[f"Q{2 + index}"] = place(f"Q{100 + index}")
        parents = range(1000 + index * 8, 1008 + index * 8)
        places[f"Q{100 + index}"] = {
            "claims": {"P279": [statement({"id": f"Q{key}"}) for key in parents]},
        }
        for parent in parents:
            places[f"Q{parent}"] = {"claims": {"P279": [statement({"id": f"Q{parent + 100}"})]}}

    def handler(request):
        params = request.url.params
        calls.append((request.url.host, params["action"], params.get("ids")))
        if request.url.host == "commons.wikimedia.org":
            return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [{
                "mime": "image/jpeg",
                "thumburl": "https://upload.wikimedia.org/wikipedia/commons/a/aa/Museum.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Museum.jpg",
                "extmetadata": {"Artist": {"value": "Fixture photographer"}, "LicenseShortName": {"value": "CC BY"},
                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"}},
            }]}]}})
        if params["action"] == "wbsearchentities":
            name = params["search"]
            ids = [f"Q{value}" for value in range(1, 9)] if name == "Athens" else (
                ["Q30", "Q31"] if ambiguous else ["Q30"]
            )
            return httpx2.Response(200, json={"search": [{"id": key, "label": name} for key in ids]})
        return httpx2.Response(200, json={"entities": {
            key: places[key] for key in params["ids"].split("|")
        }})

    return handler


def expensive_geography_fixture(calls, advance, *, linked_failure=None):
    entities = {
        **{f"Q{i}": place("Q515", country=f"Q{20 + i}") for i in range(1, 9)},
        **{f"Q{20 + i}": place("Q6256", label="Greece" if i == 1 else f"Country {i}") for i in range(1, 9)},
        "Q80": place("Q200", parent="Q1"),
    }
    entities["Q80"]["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": "Museum.jpg"}}}]
    if linked_failure == "unfamiliar_type":
        entities["Q80"] = place("Q200", parent="Q81")
        entities["Q81"] = place("Q56061", parent="Q1")
        entities["Q1"] = place("Q201", country="Q21")
    elif linked_failure == "missing_qualifier":
        entities["Q21"] = place("Q6256", label="Hellenic Republic")

    def handler(request):
        advance()
        params = request.url.params
        calls.append((request.url.host, params["action"], params.get("ids")))
        if request.url.host == "commons.wikimedia.org":
            commons = complex_destination_fixture([])
            return commons(request)
        if params["action"] == "wbsearchentities":
            name = params["search"]
            ids = [f"Q{i}" for i in range(1, 9)] if name == "Athens" else ["Q80"]
            return httpx2.Response(200, json={"search": [{"id": key, "label": name} for key in ids]})
        ids = params["ids"].split("|")
        if len(ids) > 2 and {"Q3", "Q23"} & set(ids):
            return httpx2.Response(200, json={"padding": "x" * MAX_BYTES})
        return httpx2.Response(200, json={"entities": {key: entities[key] for key in ids}})

    return handler


def wikidata_start(timestamp="+1834-00-00T00:00:00Z", precision=9, **overrides):
    return [{"snaktype": "value", "datavalue": {"type": "time", "value": {
        "time": timestamp, "precision": precision, "before": 0, "after": 0, "timezone": 0,
        "calendarmodel": "http://www.wikidata.org/entity/Q1985727", **overrides,
    }}}]


def shared_country_fixture(calls, *, country_status=None, start=None):
    def claim(identifier, *, rank="normal", qualifier=None):
        result = {"rank": rank, "mainsnak": {"datavalue": {"value": {"id": identifier}}}}
        if qualifier:
            result["qualifiers"] = {qualifier: [{}]}
        return result

    countries = ["Q12544", "Q12560", "Q17765809", "Q209065", "Q2277", "Q334714",
                 "Q41", "Q528546", "Q844930"]
    entities = {
        "Q421084": place("Q33506", country="Q41", parent="Q1224979"),
        "Q1224979": place("Q1349648", country="Q41", parent="Q755177"),
        "Q2614281": place("Q123705", country="Q41", parent="Q1524"),
        "Q1524": place("Q1549591"),
        "Q41": place("Q6256", label="Hellenic Republic"),
    }
    attraction = entities["Q421084"]["claims"]
    attraction["P276"] = [claim("Q2614281")]
    attraction["P18"] = [{"mainsnak": {"datavalue": {"value": "Museum.jpg"}}}]
    preferred = claim("Q41", rank="preferred")
    preferred["qualifiers"] = {"P580": wikidata_start() if start is None else start}
    entities["Q1524"]["claims"]["P17"] = [
        preferred, *[claim(country, qualifier="P582") for country in countries if country not in ("Q41", "Q17765809")],
        claim("Q17765809"),
    ]
    entities["Q1524"]["claims"]["P131"] = [claim("Q1224979"), claim("Q204772")]
    entities["Q41"]["aliases"] = {"en": [{"value": "Greece"}]}
    if start is not None:
        del entities["Q1224979"]["claims"]["P17"]
    linked = entities["Q2614281"]["claims"]
    if country_status == "conflicting":
        linked["P17"] = [claim("Q41"), claim("Q30")]
    elif country_status == "historical":
        linked["P17"] = [claim("Q41", qualifier="P582")]
    elif country_status == "point_in_time":
        linked["P17"] = [claim("Q41", qualifier="P585")]
    elif country_status == "deprecated":
        linked["P17"] = [claim("Q41", rank="deprecated")]
    elif country_status == "missing":
        del linked["P17"]
    elif country_status == "destination_conflict":
        entities["Q1524"]["claims"]["P17"].append(claim("Q30", rank="preferred"))
    elif country_status == "same_name_other_country":
        entities["Q41"]["aliases"] = {}

    def handler(request):
        params = request.url.params
        calls.append((request.url.host, params["action"], params.get("ids")))
        if request.url.host == "commons.wikimedia.org":
            return complex_destination_fixture([])(request)
        if params["action"] == "wbsearchentities":
            name = params["search"]
            ids = ["Q1524", "Q203263", "Q25412596", "Q570807", "Q79439", "Q844930"] if name == "Athens" else ["Q421084"]
            return httpx2.Response(200, json={"search": [{"id": key, "label": name} for key in ids]})
        results = {key: entities.get(key, {}) for key in params["ids"].split("|")}
        if params["ids"] == "Q41":
            assert params["props"] == "labels|aliases"
            results["Q41"] = {key: entities["Q41"][key] for key in ("labels", "aliases")}
        return httpx2.Response(200, json={"entities": results})

    return handler


class AttractionTests(unittest.TestCase):
    def setUp(self):
        cache.clear()
        retry_after.clear()
        self.enterContext(patch("app.services.attractions.utc_date", return_value=TODAY))
        self.enterContext(patch("app.services.attraction_sources.utc_date", return_value=TODAY))
        self.enterContext(patch("app.services.attraction_sources.sleep"))

    def test_official_admission_states_and_unsupported_destination(self):
        paid = official_admission("Athens, Greece", "Acropolis Museum", TODAY)
        self.assertEqual((paid.status, paid.original_amount, paid.original_currency), ("fixed", Decimal("20.00"), "EUR"))
        self.assertEqual(paid.verified_on, TODAY)
        free = official_admission("Washington, D.C.", "Smithsonian National Museum of Natural History", TODAY)
        self.assertEqual(free.status, "free")
        self.assertEqual(official_admission("Athens, Georgia", "Acropolis Museum", TODAY).status, "unknown")
        old = official_admission("Athens", "Acropolis Museum", TODAY + timedelta(days=91))
        self.assertEqual(old.status, "unknown")
        self.assertEqual(old.source_url, paid.source_url)
        self.assertIsNone(old.original_amount)
        self.assertIsNone(official_admission("Kyoto", "Local park", TODAY).original_amount)
        with self.assertRaises(ValidationError):
            Admission(status="unknown", source_url="javascript:alert(1)")

    def test_rounding_group_total_free_and_missing_exchange_rates(self):
        sample = Admission(status="fixed", original_amount="0.01", original_currency="EUR")
        converted = convert_admission(sample, "GBP", 2, TODAY, lambda *_: {"USD": rate("USD", "1.5")})
        self.assertEqual(converted.usd_per_person, Decimal("0.02"))
        self.assertEqual(converted.usd_group_total, Decimal("0.03"))
        self.assertIsNone(converted.budget_rate)
        missing = convert_admission(sample, "EUR", 2, TODAY, lambda *_: {})
        self.assertIsNone(missing.usd_per_person)
        self.assertEqual(missing.budget_rate.source, "Same currency")
        free = convert_admission(Admission(status="free", original_amount="0.00", original_currency="EUR"),
                                 "JPY", 4, TODAY, lambda *_: self.fail("Free admission must not need a rate"))
        self.assertEqual(free.usd_group_total, Decimal("0.00"))
        self.assertIsNone(convert_admission(Admission(status="variable"), "USD", 2, TODAY, lambda *_: {}).usd_per_person)
        self.assertEqual(convert_admission(sample.model_copy(update={"status": "starting"}), "EUR", 2, TODAY,
                                           lambda *_: {}).status, "starting")

    def test_reference_feed_rejects_stale_wrong_negative_and_nan_rates(self):
        payload = [
            {"base": "EUR", "quote": "USD", "rate": "1.23456789", "date": TODAY.isoformat()},
            {"base": "EUR", "quote": "GBP", "rate": "0.9", "date": (TODAY - timedelta(days=8)).isoformat()},
            {"base": "USD", "quote": "JPY", "rate": "150", "date": TODAY.isoformat()},
            {"base": "EUR", "quote": "CAD", "rate": "NaN", "date": TODAY.isoformat()},
            {"base": "EUR", "quote": "CHF", "rate": "-1", "date": TODAY.isoformat()},
        ]
        rates = reference_rates(payload, "EUR", {"USD", "GBP", "JPY", "CAD", "CHF"}, TODAY)
        self.assertEqual(set(rates), {"USD"})
        self.assertEqual(rates["USD"].rate, Decimal("1.23456789"))
        self.assertEqual(rates["USD"].converted_on, TODAY)

    def test_photo_match_attribution_caching_and_budget_floor_for_30_days(self):
        calls = []

        def item(value):
            return [{"mainsnak": {"datavalue": {"value": value}}}]

        def reply(request):
            calls.append(str(request.url))
            params = request.url.params
            if request.url.host == "api.frankfurter.dev":
                self.assertEqual(params["providers"], "ECB")
                return httpx2.Response(200, json=[
                    {"base": "EUR", "quote": "USD", "rate": "1.10", "date": TODAY.isoformat()},
                    {"base": "EUR", "quote": "GBP", "rate": "0.85", "date": TODAY.isoformat()},
                ])
            if params["action"] == "wbsearchentities":
                if params["search"] == "Athens":
                    return httpx2.Response(200, json={"search": [
                        {"id": "Q1", "label": "Athens", "description": "Capital of Greece"},
                        {"id": "Q8", "label": "Athens", "description": "City in Georgia"},
                    ]})
                return httpx2.Response(200, json={"search": [
                    {"id": "Q2", "label": "Acropolis Museum"}, {"id": "Q3", "label": "Acropolis Museum"},
                ]})
            if params["action"] == "wbgetentities":
                if params["ids"] != "Q2|Q3":
                    places = {
                        "Q1": {"claims": {"P31": item({"id": "Q515"}), "P17": item({"id": "Q9"})}},
                        "Q8": {"claims": {"P31": item({"id": "Q515"})}},
                        "Q9": {"labels": {"en": {"value": "Greece"}}},
                    }
                    return httpx2.Response(200, json={"entities": {
                        key: places[key] for key in params["ids"].split("|")
                    }})
                return httpx2.Response(200, json={"entities": {
                    "Q2": {"claims": {"P131": item({"id": "Q1"}), "P18": item("Museum trial.jpg")}},
                    "Q3": {"claims": {"P131": item({"id": "Q8"}), "P17": item({"id": "Q99"}), "P18": item("Wrong.jpg")}},
                }})
            self.assertEqual(params["titles"], "File:Museum trial.jpg")
            return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [{
                "mime": "image/jpeg",
                "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/aa/Test.jpg/480px-Test.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Test.jpg",
                "extmetadata": {"Artist": {"value": "<b>Example photographer</b>"},
                                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"}},
            }]}]}})

        payload = trip_payload(30)
        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client, patch(
            "app.services.attraction_sources.utc_date", return_value=TODAY,
        ):
            itinerary = enrich_trip(payload, SECRET, AttractionSources(client, "test@example.invalid"))
            initial_calls = len(calls)
            enrich_trip(payload, SECRET, AttractionSources(client, "test@example.invalid"))
        self.assertEqual(len(calls), initial_calls)
        self.assertEqual(initial_calls, 8)
        details = itinerary.days[0].morning[0].attraction
        self.assertEqual(details.identity, "Q2")
        self.assertEqual(details.photo.artist, "Example photographer")
        self.assertEqual(details.admission.usd_per_person, Decimal("22.00"))
        self.assertEqual(details.admission.usd_group_total, Decimal("44.00"))
        budget = calculate_budget("GBP", payload.budget, itinerary, 2)
        self.assertEqual(len(itinerary.days), 30)
        self.assertEqual(budget.daily_estimates[0].categories.activity, Decimal("34.00"))
        self.assertEqual(budget.total_estimated_expenses, Decimal("1320.00"))
        self.assertEqual(calculate_budget("USD", payload.budget, itinerary, 2).categories.activity, Decimal("150.00"))
        day = itinerary.days[0]
        day.expenses.activity = Decimal("50.00")
        self.assertEqual(calculate_budget("GBP", payload.budget, itinerary, 2).daily_estimates[0].categories.activity,
                         Decimal("50.00"))
        day.morning[0].title = "Different attraction"
        self.assertIsNone(trusted_itinerary(itinerary, payload.destination, SECRET).days[0].morning[0].attraction)

    def test_destination_candidates_use_types_and_geographic_qualifiers(self):
        # Synthetic identifiers keep this replay independent of Wikimedia search ordering.
        names = {
            "Athens": ("Q1", "Q2", "Q3", "Q25"), "Barcelona": ("Q4", "Q5"),
            "Paris": ("Q6", "Q7"), "Hallstatt": ("Q8",), "Skye": ("Q9",),
        }
        entities = {
            "Q1": place("Q1549591", country="Q11", parent="Q25"),
            "Q2": place("Q515", country="Q12", parent="Q21"),
            "Q3": place("Q100", country="Q11"),
            "Q4": place("Q515", country="Q13"),
            "Q5": place("Q515", country="Q17"),
            "Q6": place("Q515", country="Q14"),
            "Q7": place("Q3957", country="Q12", parent="Q22"),
            "Q8": place("Q101", parent="Q23"),
            "Q9": place("Q23442", country="Q16", parent="Q24"),
            "Q11": place("Q6256", label="Greece"),
            "Q12": place("Q6256", label="United States of America", iso="USA"),
            "Q13": place("Q6256", label="Spain"),
            "Q14": place("Q6256", label="France"),
            "Q15": place("Q6256", label="Austria"),
            "Q16": place("Q6256", label="United Kingdom"),
            "Q17": place("Q6256", label="Venezuela"),
            "Q20": place("Q56061", label="Attica", country="Q11"),
            "Q25": place("Q56061", label="Athens", country="Q11", parent="Q20"),
            "Q21": place("Q56061", label="Georgia"),
            "Q22": place("Q56061", label="Texas"),
            "Q23": place("Q56061", label="Upper Austria", country="Q15"),
            "Q24": place("Q56061", label="Scotland"),
            "Q100": {"claims": {}},
            "Q101": {"claims": {"P279": [{"mainsnak": {"datavalue": {"value": {"id": "Q532"}}}}]}},
        }

        def handler(request):
            self.assertEqual(request.url.host, "www.wikidata.org")
            params = request.url.params
            if params["action"] == "wbsearchentities":
                name = params["search"]
                return httpx2.Response(200, json={"search": [
                    {"id": key, "label": name, "description": "Entry associated with Greece"}
                    for key in names.get(name, ())
                ]})
            return httpx2.Response(200, json={"entities": {
                key: entities.get(key, {}) for key in params["ids"].split("|")
            }})

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            for destination, expected in {
                "Athens, Greece": "Q1", "Athens, Georgia, USA": "Q2",
                "Barcelona, Spain": "Q4", "Paris, France": "Q6", "Paris, Texas, USA": "Q7",
                "Hallstatt, Upper Austria, Austria": "Q8", "Skye, Scotland, United Kingdom": "Q9",
            }.items():
                with self.subTest(destination=destination):
                    self.assertEqual(AttractionSources(client, "fixture@example.invalid").destination_entity(destination),
                                     expected)
            for destination, reason in {
                "Athens": "ambiguous_destination",
                "Paris, Texas, France": "destination_context_not_matched",
                "Unknown place": "destination_not_matched",
            }.items():
                sources = AttractionSources(client, "fixture@example.invalid")
                with self.assertRaises(PhotoSourceError) as error:
                    sources.destination_entity(destination)
                self.assertEqual(error.exception.reason, reason)

    def test_linked_geography_avoids_large_namesake_batches(self):
        calls = []
        clock = 100.0

        def advance():
            nonlocal clock
            clock += 0.8

        with httpx2.Client(transport=httpx2.MockTransport(expensive_geography_fixture(calls, advance))) as client, patch(
            "app.services.attraction_sources.monotonic", side_effect=lambda: clock,
        ):
            sources = AttractionSources(client, "fixture@example.invalid")
            identity, photo, _ = sources.photo("Athens, Greece", "Acropolis Museum")
            self.assertEqual(identity, "Q80")
            self.assertEqual(photo.artist, "Fixture photographer")
            self.assertEqual(len(calls), 6)
            self.assertNotIn("destination_entities", sources.photo_timings)
            self.assertNotIn("destination_geography", sources.photo_timings)
            self.assertEqual([ids for _, _, ids in calls if ids], ["Q80", "Q1", "Q21"])

    def test_shared_country_validates_observed_eleven_id_context(self):
        calls = []
        with httpx2.Client(transport=httpx2.MockTransport(shared_country_fixture(calls))) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            identity, photo, _ = sources.photo("Athens, Greece", "Acropolis Museum")
        self.assertEqual(identity, "Q421084")
        self.assertEqual(photo.artist, "Fixture photographer")
        self.assertEqual(photo.source_url, "https://commons.wikimedia.org/wiki/File:Museum.jpg")
        self.assertEqual(photo.license_url, "https://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(len(calls), 7)
        self.assertEqual(sources.shortcut_decision, "accepted")
        self.assertEqual(calls[-2], ("www.wikidata.org", "wbgetentities", "Q41"))
        self.assertNotIn("destination_entities", sources.photo_timings)
        self.assertNotIn("destination_geography", sources.photo_timings)

    def test_shared_country_declines_inconsistent_or_insufficient_evidence(self):
        for status, reason in {
            "conflicting": "linking_country_conflict",
            "historical": "linking_country_missing",
            "point_in_time": "linking_country_missing",
            "deprecated": "linking_country_missing",
            "missing": "linking_country_missing",
            "destination_conflict": "destination_country_conflict",
            "same_name_other_country": "country_qualifier_mismatch",
        }.items():
            with self.subTest(status=status):
                cache.clear()
                calls = []
                with httpx2.Client(transport=httpx2.MockTransport(shared_country_fixture(
                    calls, country_status=status,
                ))) as client:
                    sources = AttractionSources(client, "fixture@example.invalid")
                    # The independent bounded resolver cannot identify this destination in the fixture.
                    with patch.object(sources, "destination_entity", side_effect=PhotoSourceError(
                        "ambiguous_destination"
                    )) as fallback:
                        self.assertIsNone(sources.photo("Athens, Greece", "Acropolis Museum"))
                    fallback.assert_called_once_with("Athens, Greece")
                    self.assertEqual(sources.shortcut_decision, reason)
                    self.assertEqual(sources.photo_status, "ambiguous_destination")
                    self.assertTrue(all(host == "www.wikidata.org" for host, *_ in calls))

    def test_wikidata_start_requires_entire_gregorian_period_to_have_elapsed(self):
        cases = (
            ("past day", wikidata_start("+2026-11-27T00:00:00Z", 11), None),
            ("present day", wikidata_start("+2026-11-28T00:00:00Z", 11), "start_date_not_elapsed"),
            ("future day", wikidata_start("+2026-11-29T00:00:00Z", 11), "start_date_future"),
            ("invalid day", wikidata_start("+2026-02-30T00:00:00Z", 11), "start_date_invalid"),
            ("past month", wikidata_start("+2026-10-00T00:00:00Z", 10), None),
            ("present month", wikidata_start("+2026-11-00T00:00:00Z", 10), "start_date_not_elapsed"),
            ("past year", wikidata_start("+2025-00-00T00:00:00Z"), None),
            ("present year", wikidata_start("+2026-00-00T00:00:00Z"), "start_date_not_elapsed"),
            ("decade", wikidata_start(precision=8), "start_precision_unsupported"),
            ("other calendar", wikidata_start(calendarmodel="http://www.wikidata.org/entity/Q1985786"),
             "start_calendar_unsupported"),
            ("uncertainty", wikidata_start(after=1), "start_date_uncertain"),
            ("multiple starts", wikidata_start() * 2, "start_date_invalid"),
        )
        for label, start, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(start_date_rejection(start, TODAY), expected)

    def test_temporal_shortcut_rejection_reports_reason_and_preserves_placeholder(self):
        calls = []
        future = wikidata_start("+2027-00-00T00:00:00Z")
        with httpx2.Client(transport=httpx2.MockTransport(shared_country_fixture(calls, start=future))) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            with patch.object(sources, "rates", return_value={}), self.assertLogs(
                "app.services.attractions", "WARNING",
            ) as captured:
                itinerary = enrich_trip(trip_payload(), SECRET, sources)
        self.assertIsNone(itinerary.days[0].morning[0].attraction.photo)
        self.assertEqual(sources.shortcut_decision, "start_date_future")
        diagnostic = " ".join(captured.output)
        self.assertIn("start_date_future", diagnostic)
        self.assertNotIn("2027", diagnostic)
        self.assertNotIn("Q41", diagnostic)
        self.assertFalse(any(host == "commons.wikimedia.org" for host, *_ in calls))

    def test_two_linked_geography_calls_do_not_identify_fallback_reason(self):
        for reason, linked_batches in (
            ("unfamiliar_type", ["Q81", "Q1"]),
            ("missing_qualifier", ["Q1", "Q21"]),
        ):
            with self.subTest(reason=reason):
                cache.clear()
                calls = []
                clock = 100.0

                def advance():
                    nonlocal clock
                    clock += 0.72

                transport = httpx2.MockTransport(expensive_geography_fixture(calls, advance, linked_failure=reason))
                with httpx2.Client(transport=transport) as client, patch(
                    "app.services.attraction_sources.monotonic", side_effect=lambda: clock,
                ):
                    sources = AttractionSources(client, "fixture@example.invalid")
                    self.assertIsNone(sources.photo("Athens, Greece", "Acropolis Museum"))
                self.assertEqual(sources.photo_timings["linked_geography"]["calls"], 2)
                self.assertEqual([batch for _, _, batch in calls[3:5]], linked_batches)
                self.assertGreaterEqual(sources.photo_timings["destination_entities"]["calls"], 5)
                self.assertEqual((sources.photo_stage, sources.photo_status), ("destination_geography", "preview_deadline"))
                self.assertTrue(all(host == "www.wikidata.org" for host, *_ in calls))

    def test_complex_namesakes_skip_the_unrelated_class_graph(self):
        calls = []
        with httpx2.Client(transport=httpx2.MockTransport(complex_destination_fixture(calls))) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            identity, photo, _ = sources.photo("Athens, Greece", "Acropolis Museum")
            self.assertEqual(identity, "Q30")
            self.assertEqual(photo.artist, "Fixture photographer")
            self.assertNotIn("destination_types", sources.photo_timings)
            self.assertEqual(len(calls), 6)
            self.assertEqual(calls[0][:2], ("www.wikidata.org", "wbsearchentities"))
            self.assertEqual(calls[1][2], "Q30")

    def test_ambiguous_or_missing_images_skip_commons(self):
        for ambiguous, with_image, outcome in (
            (True, True, "ambiguous_attraction"), (False, False, "photo_unavailable"),
        ):
            with self.subTest(outcome=outcome):
                cache.clear()
                calls = []
                with httpx2.Client(transport=httpx2.MockTransport(complex_destination_fixture(
                    calls, ambiguous=ambiguous, with_image=with_image,
                ))) as client:
                    sources = AttractionSources(client, "fixture@example.invalid")
                    result = sources.photo("Athens, Greece", "Acropolis Museum")
                    self.assertIsNone(result if ambiguous else result[1])
                    self.assertEqual(sources.photo_status, outcome)
                    self.assertTrue(all(host == "www.wikidata.org" for host, *_ in calls))

    def test_geographic_frontier_is_batched_cached_and_bounded(self):
        batches = []

        def handler(request):
            ids = request.url.params["ids"].split("|")
            batches.append(ids)
            self.assertLessEqual(len(ids), ENTITY_BATCH)
            return httpx2.Response(200, json={"entities": {identifier: {} for identifier in ids}})

        def roots(count):
            return {f"Q{100 + root}": {"claims": {"P131": [
                {"mainsnak": {"datavalue": {"value": {"id": f"Q{200 + root * 10 + index}"}}}}
                for index in range(10)
            ]}} for root in range(count)}

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            paths, _ = sources.geographic_paths(roots(3), ("P131",), with_names=True)
            self.assertEqual(len(set().union(*paths.values())), 30)
            self.assertEqual(sum(map(len, batches)), 30)
            sources.geographic_paths(roots(3), ("P131",), with_names=True)
            self.assertEqual(sum(map(len, batches)), 30)
            with self.assertRaises(PhotoSourceError) as exc:
                sources.geographic_paths(roots(7), ("P131",), with_names=True)
            self.assertEqual(exc.exception.reason, "geographic_entity_limit")

    def test_rates_reuse_pairs_fallback_and_expire_by_reference_date(self):
        clock = 100.0
        today = TODAY
        calls = []

        def handler(request):
            calls.append(request.url.params["quotes"])
            if len(calls) > 1:
                raise httpx2.ReadTimeout("private diagnostics", request=request)
            return httpx2.Response(200, json=[
                {"base": "EUR", "quote": "USD", "rate": "1.0957", "date": TODAY.isoformat()},
            ])

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client, patch(
            "app.services.attraction_sources.utc_date", side_effect=lambda: today,
        ), patch("app.services.attraction_sources.monotonic", side_effect=lambda: clock):
            sources = AttractionSources(client)
            # Rate conversion gets its own deadline and requests even after photo lookup is exhausted.
            sources.deadline = clock - 1
            self.assertEqual(sources.rates("EUR", {"USD"})["USD"].rate, Decimal("1.0957"))
            self.assertEqual(sources.rates("EUR", {"USD", "AED"})["USD"].rate_date, TODAY)
            self.assertEqual(sources.rate_outcomes, {"AED": "unsupported_currency"})
            self.assertEqual(calls, ["USD"])
            clock += 3601
            today += timedelta(days=1)
            sources = AttractionSources(client)
            cached_rate = sources.rates("EUR", {"USD"})["USD"]
            self.assertEqual((cached_rate.rate_date, cached_rate.converted_on), (TODAY, today))
            self.assertEqual(sources.rate_outcomes, {"USD": "network_timeout"})
            self.assertIn("USD", sources.rates("EUR", {"USD"}))
            self.assertEqual(calls, ["USD", "USD"])
            today += timedelta(days=7)
            clock += 121
            self.assertEqual(AttractionSources(client).rates("EUR", {"USD"}), {})

    def test_rate_diagnostics_and_incomplete_budget_preserve_known_charge(self):
        for response, reason in ((httpx2.Response(503), "source_http_503"),
                                 (httpx2.Response(200, json=[]), "invalid_rate_response")):
            with self.subTest(reason=reason):
                cache.clear()
                retry_after.clear()
                with httpx2.Client(transport=httpx2.MockTransport(lambda _: response)) as client:
                    sources = AttractionSources(client)
                    payload = trip_payload(currency="USD")
                    with self.assertLogs("app.services.attractions", "WARNING") as logs:
                        itinerary = enrich_trip(payload, SECRET, sources)
                    self.assertTrue(any(reason in line for line in logs.output))
                    self.assertNotIn("Acropolis Museum", " ".join(logs.output))
                admission = itinerary.days[0].morning[0].attraction.admission
                self.assertEqual((admission.original_currency, admission.original_amount), ("EUR", Decimal("20.00")))
                self.assertIsNone(admission.usd_per_person)
                totals = calculate_budget("USD", payload.budget, itinerary, 2)
                self.assertEqual(totals.total_estimated_expenses, Decimal("15.00"))
                self.assertEqual(totals.unconverted_admissions, 1)
                self.assertIsNone(totals.remaining_budget)
                self.assertEqual(totals.daily_estimates[0].unconverted_admissions, 1)
                self.assertEqual(group_by_currency([totals, totals])[0].unconverted_admissions, 2)
                self.assertEqual(calculate_budget("EUR", payload.budget, itinerary, 2).unconverted_admissions, 0)

        def disconnected(request):
            raise httpx2.ConnectError("private diagnostics", request=request)

        cache.clear()
        retry_after.clear()
        with httpx2.Client(transport=httpx2.MockTransport(disconnected)) as client:
            sources = AttractionSources(client)
            self.assertEqual(sources.rates("EUR", {"USD"}), {})
            self.assertEqual(sources.rate_outcomes, {"USD": "network_error"})

    def test_photo_timeout_stages_distinguish_connection_read_and_preview_deadline(self):
        for failure_stage, action, error_type, outcome in (
            ("destination_search", "wbsearchentities", httpx2.ConnectTimeout, "connect_timeout"),
            ("destination_entities", "wbgetentities", httpx2.ReadTimeout, "read_timeout"),
            ("destination_geography", "wbgetentities", None, "preview_deadline"),
        ):
            with self.subTest(stage=failure_stage):
                cache.clear()
                clock = 100.0

                def handler(request):
                    nonlocal clock
                    if sources.photo_stage != failure_stage:
                        params = request.url.params
                        if params["action"] == "wbsearchentities":
                            identifier = "Q1" if params["search"] == "Athens" else "Q3"
                            return httpx2.Response(200, json={"search": [
                                {"id": identifier, "label": params["search"]},
                            ]})
                        entities = {"Q1": place("Q515", country="Q2"), "Q3": place("Q100", parent="Q1")}
                        return httpx2.Response(200, json={"entities": {
                            identifier: entities[identifier] for identifier in params["ids"].split("|")
                        }})
                    self.assertEqual(request.url.params["action"], action)
                    self.assertEqual(request.extensions["timeout"]["connect"], 2.0)
                    self.assertEqual(request.extensions["timeout"]["read"], 3.5)
                    clock += 11.0 if error_type is None else (2.0 if error_type is httpx2.ConnectTimeout else 3.5)
                    if error_type is not None:
                        raise error_type("private marker", request=request)
                    return httpx2.Response(200, json={"entities": {}})

                with httpx2.Client(transport=httpx2.MockTransport(handler)) as client, patch(
                    "app.services.attraction_sources.monotonic", side_effect=lambda: clock,
                ):
                    sources = AttractionSources(client, "fixture@example.invalid")
                    with patch.object(sources, "linked_candidates", return_value=[]):
                        self.assertIsNone(sources.photo("Athens, Greece", "Acropolis Museum"))
                        self.assertEqual((sources.photo_stage, sources.photo_status), (failure_stage, outcome))
                        calls = sources.requests
                        self.assertIsNone(sources.photo("Athens, Greece", "Acropolis Museum"))
                        self.assertEqual((sources.photo_stage, sources.photo_status, sources.requests),
                                         ("destination_cache", outcome, calls))
                    self.assertEqual(sources.photo_timings[failure_stage]["calls"], 1)
                    self.assertGreaterEqual(sources.photo_timings[failure_stage]["max_ms"], 2000)

    def test_commons_timeout_allows_partial_results_and_recovery_in_next_preview(self):
        calls = []
        clock = 100.0

        def handler(request):
            nonlocal clock
            params = request.url.params
            filename = params["titles"]
            calls.append(filename)
            if calls.count("File:First.jpg") == 1 and filename == "File:First.jpg":
                clock += 3.5
                raise httpx2.ReadTimeout("private response details", request=request)
            return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [{
                "mime": "image/jpeg",
                "thumburl": "https://upload.wikimedia.org/wikipedia/commons/a/aa/Test.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Test.jpg",
                "extmetadata": {"Artist": {"value": "Fixture photographer"}, "LicenseShortName": {"value": "CC BY"},
                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"}},
            }]}]}})

        def fixture(sources):
            self.enterContext(patch.object(sources, "linked_candidates", return_value=[]))
            self.enterContext(patch.object(sources, "destination_entity", return_value="Q1"))
            self.enterContext(patch.object(sources, "search", side_effect=lambda name, language="en", *, city="": [
                "Q2" if name == "First" else "Q3"
            ]))
            values = {}
            for identifier, filename in (("Q2", "First.jpg"), ("Q3", "Second.jpg")):
                entity = place("Q100", parent="Q1")
                entity["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": filename}}}]
                values[identifier] = entity
            self.enterContext(patch.object(sources, "entities", side_effect=lambda ids: {
                identifier: values[identifier] for identifier in ids
            }))

        payload = trip_payload(activity={"title": "First", "category": "attraction"})
        payload.itinerary.days[0].afternoon[0].title = "Second"
        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client, patch(
            "app.services.attraction_sources.monotonic", side_effect=lambda: clock,
        ):
            first = AttractionSources(client, "fixture@example.invalid")
            fixture(first)
            with self.assertLogs("app.services.attractions", "WARNING") as logs:
                itinerary = enrich_trip(payload, SECRET, first)
            day = itinerary.days[0]
            self.assertIsNone(day.morning[0].attraction)
            self.assertEqual(day.afternoon[0].attraction.photo.artist, "Fixture photographer")
            diagnostic = " ".join(logs.output)
            for token in ("commons_metadata", "read_timeout", "3500", "preview_elapsed_ms"):
                self.assertIn(token, diagnostic)
            for token in ("First.jpg", "fixture@example.invalid", "private response details"):
                self.assertNotIn(token, diagnostic)
            second = AttractionSources(client, "fixture@example.invalid")
            fixture(second)
            recovered = enrich_trip(payload, SECRET, second)
            second.search.assert_not_called()
            self.assertIsNotNone(recovered.days[0].morning[0].attraction.photo)
            self.assertEqual(calls, ["File:First.jpg", "File:Second.jpg", "File:First.jpg"])

    def test_oversized_singleton_uses_property_projection_and_reuses_destination(self):
        searches = {"Unseen Island": "Q501", "Lagoon Museum": "Q502", "Harbor Museum": "Q503"}
        places = {
            "Q501": place("Q23442", label="Unseen Island"),
            "Q502": place("Q33506", parent="Q501"),
            "Q503": place("Q33506", parent="Q501"),
        }
        calls = []

        def reply(request):
            params = request.url.params
            action = params["action"]
            calls.append((action, params.get("ids"), params.get("property"), params.get("props")))
            if action == "wbsearchentities":
                term = params["search"]
                return httpx2.Response(200, json={"search": [{"id": searches[term], "label": term}]})
            if action == "wbgetclaims":
                prop = params["property"]
                return httpx2.Response(200, json={"claims": {prop: places[params["entity"]]["claims"].get(prop, [])}})
            identifiers = params["ids"].split("|")
            if identifiers == ["Q501"] and "claims" in params["props"]:
                return httpx2.Response(200, json={"padding": "x" * MAX_BYTES})
            entities = {identifier: places[identifier] for identifier in identifiers}
            if params["props"] == "labels|aliases":
                entities = {identifier: {"labels": entity["labels"]} for identifier, entity in entities.items()}
            return httpx2.Response(200, json={"entities": entities})

        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
            first = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(first.photo("Unseen Island", "Lagoon Museum"), ("Q502", None, None))
            self.assertEqual({prop for action, _, prop, _ in calls if action == "wbgetclaims"},
                             {"P31", "P131", "P17"})
            count = len(calls)
            second = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(second.photo("Unseen Island", "Harbor Museum"), ("Q503", None, None))
            self.assertEqual(len(calls) - count, 2)

    def test_multilingual_and_wrapped_titles_require_exact_candidate_evidence(self):
        queries = []

        def reply(request):
            term, language = (request.url.params[key] for key in ("search", "language"))
            queries.append((term, language))
            rows = {
                ("Museo del Valle", "en"): [{"id": "Q600", "label": "Valley Museum",
                                              "match": {"text": "Museo del Valle"}}],
                ("あおの資料館", "ja"): [{"id": "Q601", "label": "あおの資料館"}],
            }.get((term, language), [{"id": "Q602", "label": "Similar Museum"}])
            return httpx2.Response(200, json={"search": rows})

        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(sources.attraction_candidates("Visit the Museo del Valle"), ["Q600"])
            self.assertEqual(sources.attraction_candidates("あおの資料館"), ["Q601"])
            self.assertEqual(sources.attraction_candidates("Visit an imaginary museum"), [])
            count = len(queries)
            self.assertEqual(sources.attraction_candidates("Explore a local neighborhood"), [])
            self.assertEqual(len(queries), count)
            self.assertIn(("あおの資料館", "ja"), queries)

    def test_destination_timeout_cooldown_recovers_without_changing_lookup_limits(self):
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected network"))) as client:
            destination = "Unseen Village, Example Region"
            key = ("unseen village", "example region")
            for instant, outcome in ((100, "timeout"), (114, "cached"), (116, "recovered")):
                with patch("app.services.attraction_sources.monotonic", return_value=instant):
                    sources = AttractionSources(client, "fixture@example.invalid")
                    with patch.object(sources, "destination_entity") as resolver:
                        if outcome == "timeout":
                            resolver.side_effect = PhotoSourceError("preview_deadline")
                        else:
                            resolver.return_value = "Q600"
                        if outcome == "recovered":
                            self.assertEqual(sources.shared_destination(destination, key), "Q600")
                            resolver.assert_called_once()
                        else:
                            with self.assertRaises(PhotoSourceError) as error:
                                sources.shared_destination(destination, key)
                            self.assertEqual(error.exception.reason, "preview_deadline")
                            self.assertEqual(resolver.call_count, int(outcome == "timeout"))

    def test_same_photo_requests_share_one_in_flight_lookup(self):
        from app.services.attractions import PhotoDelivery

        entered, waiting, release = Event(), Event(), Event()

        class TrackingFuture(Future):
            def result(self, timeout=None):
                waiting.set()
                return super().result(timeout)

        result = (None, "https://example.invalid/museum")

        def fetch(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            return PhotoDelivery(*result)

        with patch("app.services.attractions.Future", TrackingFuture), patch(
            "app.services.attractions.fetch_visible_photo", side_effect=fetch,
        ) as lookup, ThreadPoolExecutor(max_workers=2) as workers:
            def request():
                return lookup_photo("Unseen Village", "Village Museum", uuid4(), True, "fixture@example.invalid")

            first = workers.submit(request)
            try:
                self.assertTrue(entered.wait(2))
                second = workers.submit(request)
                self.assertTrue(waiting.wait(2))
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2), result)
            self.assertEqual(second.result(timeout=2), result)
            lookup.assert_called_once()

    def test_busy_slot_still_serves_cached_photos_and_classifies_uncached_requests(self):
        from app.services.attractions import lookup_photo_result, lookup_slot

        destination, title = "Fixture City", "Fixture Museum"
        photo = AttractionPhoto(url="https://thumb.wikimedia.org/fixture.jpg",
                                source_url="https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                                artist="Fixture", license="CC BY-SA 4.0",
                                license_url="https://creativecommons.org/licenses/by-sa/4.0/")
        remember(("photo", destination_key(destination), "fixture museum"), ("Q1", photo, None), 60)
        with lookup_slot, patch("app.services.attractions.httpx2.Client") as transport:
            found = lookup_photo_result(destination, title, uuid4(), True, "fixture@example.invalid")
            busy = lookup_photo_result(destination, "Other Museum", uuid4(), True, "fixture@example.invalid")
            recover = lookup_photo_result(destination, title, uuid4(), True, "fixture@example.invalid", exclude_url=photo.url)
            self.assertEqual((found.photo, found.outcome), (photo, "available"))
            self.assertEqual((busy.outcome, busy.retry_after), ("busy", 10))
            self.assertEqual(recover.outcome, "busy")
            transport.assert_not_called()

    def test_failed_url_recovery_uses_another_verified_candidate(self):
        first = AttractionPhoto(url="https://thumb.wikimedia.org/old.jpg",
                                source_url="https://commons.wikimedia.org/wiki/File:Old.jpg",
                                artist="Fixture", license="CC BY-SA 4.0",
                                license_url="https://creativecommons.org/licenses/by-sa/4.0/")
        second = first.model_copy(update={"url": "https://thumb.wikimedia.org/new.jpg"})
        source = AttractionSources(None, "fixture@example.invalid")
        with patch.object(source, "match_attraction", return_value=("Q1", ["Old.jpg", "New.jpg"], None)), patch.object(
            source, "commons_photo", side_effect=[first, second],
        ) as metadata:
            self.assertEqual(source.photo("Fixture City", "Fixture Museum", exclude_url=first.url)[1], second)
            self.assertEqual([call.args[0] for call in metadata.call_args_list], ["Old.jpg", "New.jpg"])

    def test_latency_controlled_shared_geography_for_visible_cards(self):
        places = {
            "Q800": place("Q23442", country="Q801", label="Unseen Island"),
            "Q801": place("Q6256", label="Fixture Country"),
            "Q810": place("Q56061", parent="Q811", country="Q801"),
            "Q811": place("Q56061", parent="Q800", country="Q801"),
            "Q820": place("Q33506", parent="Q810", country="Q801"),
            "Q821": place("Q33506", parent="Q810", country="Q801"),
            "Q822": place("Q33506", parent="Q811", country="Q802"),
            "Q823": place("Q33506"),
            "Q824": place("Q33506", parent="Q811", country="Q801"),
        }
        titles = {
            "Unseen Island": ["Q800"], "Harbor Museum": ["Q820"],
            "Island Gallery": ["Q821", "Q822"], "Unresolved Gallery": ["Q821", "Q823"],
            "Ambiguous Gallery": ["Q821", "Q824"], "Foreign Gallery": ["Q822"],
        }
        for entity in ("Q820", "Q821", "Q822", "Q824"):
            places[entity]["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": f"{entity}.jpg"}}}]
        calls = []
        clock = 100.0

        def reply(request):
            nonlocal clock
            clock += 0.65
            params = request.url.params
            calls.append((request.url.host, params["action"], params.get("ids"), params.get("property")))
            if request.url.host == "commons.wikimedia.org":
                self.assertIn(params["titles"], {"File:Q820.jpg", "File:Q821.jpg"})
                return complex_destination_fixture([])(request)
            if params["action"] == "wbsearchentities":
                title = params["search"]
                return httpx2.Response(200, json={"search": [{"id": key, "label": title} for key in titles[title]]})
            if params["action"] == "wbgetclaims":
                prop = params["property"]
                return httpx2.Response(200, json={"claims": {prop: places[params["entity"]]["claims"].get(prop, [])}})
            ids = params["ids"].split("|")
            if "Q810" in ids and "claims" in params["props"]:
                return httpx2.Response(200, json={"padding": "x" * MAX_BYTES})
            return httpx2.Response(200, json={"entities": {key: places[key] for key in ids}})

        payload = trip_payload(30, destination="Unseen Island, Fixture Country",
                               activity={"title": "Harbor Museum", "category": "attraction"})
        payload.itinerary.days[-1].morning[0].title = "Island Gallery"
        visible_cards = (payload.itinerary.days[0].morning[0], payload.itinerary.days[-1].morning[0])
        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client, patch(
            "app.services.attraction_sources.monotonic", side_effect=lambda: clock,
        ):
            first = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(first.photo(payload.destination, visible_cards[0].title)[0], "Q820")
            cold_calls = first.requests
            self.assertEqual(cold_calls, 12)
            self.assertEqual(first.diagnostics["destination_resolutions"], 1)
            second = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(second.photo(payload.destination, visible_cards[1].title)[0], "Q821")
            self.assertEqual(second.requests, 3)
            self.assertEqual(second.diagnostics["destination_hit"], 1)
            self.assertEqual(second.diagnostics["contradictory_candidates"], 1)
            self.assertNotIn("linked_geography", second.photo_timings)
            self.assertFalse(any(entry[0] == "commons.wikimedia.org" and entry[2] == "Q822" for entry in calls))
            for title, outcome in (("Unresolved Gallery", "ambiguous_attraction"),
                                   ("Ambiguous Gallery", "ambiguous_attraction"),
                                   ("Foreign Gallery", "attraction_not_matched")):
                lookup = AttractionSources(client, "fixture@example.invalid")
                start = len(calls)
                self.assertIsNone(lookup.photo(payload.destination, title))
                self.assertEqual(lookup.photo_status, outcome)
                self.assertTrue(all(host == "www.wikidata.org" for host, *_ in calls[start:]))

    def test_successful_properties_survive_a_later_timeout(self):
        calls = []

        def reply(request):
            prop = request.url.params["property"]
            calls.append(prop)
            if prop == "P131" and calls.count("P131") == 1:
                raise httpx2.ReadTimeout("fixture", request=request)
            return httpx2.Response(200, json={"claims": {prop: []}})

        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
            first = AttractionSources(client, "fixture@example.invalid")
            with self.assertRaises(PhotoSourceError):
                first.load_projection("Q810", False)
            second = AttractionSources(client, "fixture@example.invalid")
            second.load_projection("Q810", False)
            self.assertEqual(calls, ["P31", "P131", "P131", "P17"])

    def test_concurrent_qualified_destination_resolution_is_coalesced(self):
        entered, waiting, release = Event(), Event(), Event()

        class TrackingFuture(Future):
            def result(self, timeout=None):
                waiting.set()
                return super().result(timeout)

        def resolve(destination):
            entered.set()
            self.assertTrue(release.wait(2))
            return "Q800"

        key = ("unseen town", "fixture country")
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected network"))) as client:
            first = AttractionSources(client)
            second = AttractionSources(client)
            with patch.object(first, "destination_entity", side_effect=resolve) as upstream, patch(
                "app.services.attraction_sources.Future", TrackingFuture,
            ), ThreadPoolExecutor(max_workers=2) as pool:
                owner = pool.submit(first.shared_destination, "Unseen Town, Fixture Country", key)
                try:
                    self.assertTrue(entered.wait(2))
                    follower = pool.submit(second.shared_destination, "Unseen Town, Fixture Country", key)
                    self.assertTrue(waiting.wait(2))
                finally:
                    release.set()
                self.assertEqual(owner.result(timeout=2), "Q800")
                self.assertEqual(follower.result(timeout=2), "Q800")
                self.assertEqual(second.diagnostics["destination_coalesced"], 1)
                upstream.assert_called_once()

    def article_fixture(self, title, article, city, country, *, problem=None):
        calls = []

        def claim(value):
            return [{"mainsnak": {"datavalue": {"value": value}}}]

        entities = {
            "Q101": place("Q33506", label=article, country="Q200", parent="Q110"),
            "Q102": place("Q33506", country="Q999"),
            "Q103": place("Q33506", country="Q999"),
            "Q110": place("Q56061", parent="Q111"),
            "Q111": place("Q56061", parent="Q150"),
            "Q150": place("Q515", label=city, country="Q200"),
            "Q200": place("Q6256", label=country),
            "Q999": place("Q6256", label="Conflicting country"),
        }
        entities["Q101"]["claims"]["P18"] = claim("Verified fixture.jpg")
        if problem == "cycle":
            entities["Q111"] = place("Q56061", parent="Q110")
        elif problem == "country_only":
            entities["Q111"] = place("Q56061", parent="Q200")
        elif problem == "wrong_country":
            entities["Q101"]["claims"]["P17"] = claim({"id": "Q999"})
        elif problem == "foreign_city":
            entities["Q150"]["claims"]["P17"] = claim({"id": "Q999"})
        elif problem == "missing_attraction_country":
            del entities["Q101"]["claims"]["P17"]
        elif problem == "ambiguous":
            entities["Q102"] = place("Q33506", country="Q200", parent="Q150")
        elif problem == "shared_parents":
            entities["Q102"] = place("Q33506", country="Q200", parent="Q110")
        elif problem == "missing_rival":
            entities["Q103"] = place("Q33506")

        def handler(request):
            params = request.url.params
            calls.append((request.url.host, params["action"], params.get("entity"), params.get("property")))
            if request.url.host == "en.wikipedia.org":
                self.assertIn(city.casefold(), params["gsrsearch"])
                pages = [{"title": article, "pageprops": {"wikibase_item": "Q101"}, "pageimage": "Unverified.jpg"}]
                if problem in {"ambiguous", "namesakes", "shared_parents", "missing_rival"}:
                    pages.append({"title": article, "pageprops": {"wikibase_item": "Q102"}})
                if problem in {"namesakes", "missing_rival"}:
                    pages.append({"title": article, "pageprops": {"wikibase_item": "Q103"}})
                return httpx2.Response(200, json={"query": {"pages": pages}})
            if request.url.host == "commons.wikimedia.org":
                self.assertEqual(params["titles"], "File:Verified fixture.jpg")
                if problem == "unlicensed":
                    return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [{
                        "mime": "image/jpeg", "thumburl": "https://thumb.wikimedia.org/Museum.jpg",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Museum.jpg",
                        "extmetadata": {"Artist": {"value": "Fixture"}},
                    }]}]}})
                return complex_destination_fixture([])(request)
            if params["action"] == "wbsearchentities":
                name = params["search"]
                if problem in {"search_error", "maxlag"} and name.casefold() != city.casefold():
                    return httpx2.Response(200, json={"error": {
                        "code": "badlanguage" if problem == "search_error" else "maxlag",
                        "info": "private fixture must not appear in diagnostics",
                    }})
                ids = ["Q150"] if name.casefold() == city.casefold() else ["Q101", "Q102", "Q103"]
                return httpx2.Response(200, json={"search": [{"id": qid, "label": name} for qid in ids]})
            if params["action"] == "wbgetclaims":
                identifier, prop = params["entity"], params["property"]
                if identifier == "Q111" and problem == "timeout":
                    raise httpx2.ReadTimeout("fixture", request=request)
                if identifier == "Q111" and problem == "oversized":
                    return httpx2.Response(200, json={"oversized": "x" * MAX_BYTES})
                return httpx2.Response(200, json={"claims": {prop: entities[identifier]["claims"].get(prop, [])}})
            ids = params["ids"].split("|")
            if params["props"] != "labels|aliases" and {"Q102", "Q103"} & set(ids):
                return httpx2.Response(200, json={"oversized": "x" * MAX_BYTES})
            return httpx2.Response(200, json={"entities": {identifier: entities.get(identifier, {}) for identifier in ids}})

        return calls, httpx2.MockTransport(handler)

    def test_destination_qualified_articles_and_selective_neighborhood_path(self):
        examples = (
            ("Sagrada Familia", "Sagrada Família", "Barcelona", "Spain"),
            ("Picasso Museum", "Museu Picasso", "Barcelona", "Spain"),
            ("Barri Gotic", "Barri Gòtic", "Barcelona", "Spain"),
            ("Park Guell", "Park Güell", "Barcelona", "Spain"),
            ("Dubai Museum", "Dubai Museum", "Dubai", "United Arab Emirates"),
            ("Jumeirah Mosque", "Jumeirah Mosque", "Dubai", "United Arab Emirates"),
            ("Acropolis Museum", "Acropolis Museum", "Athens", "Greece"),
            ("Musée Carnavalet", "Musée Carnavalet", "Paris", "France"),
            ("Island Gallery", "Island Gallery", "Unseen Island", "Fixture Country"),
            ("Village Museum", "Village Museum", "Unseen Village", "Fixture Country"),
            ("Regional Park", "Regional Park", "Unseen Region", "Fixture Country"),
            ("Town Museum", "Town Museum", "Unseen Town", "Fixture Country"),
        )
        for title, article, city, country in examples:
            with self.subTest(title=title):
                cache.clear()
                calls, transport = self.article_fixture(title, article, city, country)
                with httpx2.Client(transport=transport) as client:
                    sources = AttractionSources(client, "fixture@example.invalid")
                    identity, photo, _ = sources.photo(f"{city}, {country}", title)
                    self.assertEqual(identity, "Q101")
                    self.assertEqual(photo.artist, "Fixture photographer")
                    self.assertEqual(photo.license_url, "https://creativecommons.org/licenses/by/4.0/")
                    self.assertEqual(sources.diagnostics["article_verified"], 1)
                self.assertEqual(len(calls), 11)
                self.assertEqual([qml for host, _, qml, prop in calls if prop == "P131"],
                                 ["Q101", "Q110", "Q111"])
                self.assertFalse(any(qid in {"Q102", "Q103"} for _, _, qid, _ in calls))

    def test_article_geography_and_license_fail_closed(self):
        for problem in ("cycle", "country_only", "wrong_country", "foreign_city", "ambiguous", "timeout",
                        "oversized", "unlicensed", "missing_attraction_country"):
            with self.subTest(problem=problem):
                cache.clear()
                calls, transport = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country", problem=problem)
                with httpx2.Client(transport=transport) as client:
                    sources = AttractionSources(client, "fixture@example.invalid")
                    if problem == "unlicensed":
                        self.assertEqual(sources.photo("Unseen City, Fixture Country", "Museum"), ("Q101", None, None))
                        self.assertEqual(sources.photo_status, "license_or_attribution_unavailable")
                    elif problem == "missing_attraction_country":
                        self.assertEqual(sources.photo("Unseen City, Fixture Country", "Museum")[0], "Q101")
                        self.assertEqual(sources.photo_status, "photo_available")
                    elif problem == "ambiguous":
                        self.assertIsNone(sources.photo("Unseen City, Fixture Country", "Museum"))
                        self.assertEqual(sources.photo_status, "ambiguous_attraction")
                    else:
                        result = sources.article_match("Unseen City, Fixture Country", "Museum", ["Q101", "Q102", "Q103"])
                        self.assertIsNone(result)
                        if problem in {"cycle", "country_only", "wrong_country", "foreign_city", "ambiguous"}:
                            self.assertIsNone(AttractionSources(client, "fixture@example.invalid").photo(
                                "Unseen City, Fixture Country", "Museum",
                            ))
                if problem not in {"unlicensed", "missing_attraction_country"}:
                    self.assertFalse(any(host == "commons.wikimedia.org" for host, *_ in calls))
                if problem == "cycle":
                    self.assertEqual(sum(prop == "P131" and qid == "Q110" for _, _, qid, prop in calls), 1)

    def test_article_reuses_qualified_destination_hierarchy_and_commons_file(self):
        calls, transport = self.article_fixture("Sagrada Familia", "Sagrada Familia", "Barcelona", "Spain")
        with httpx2.Client(transport=transport) as client:
            first = AttractionSources(client, "fixture@example.invalid")
            second = AttractionSources(client, "fixture@example.invalid")
            self.assertIsNotNone(first.photo("Barcelona, Spain", "Sagrada Familia")[1])
            marker = len(calls)
            self.assertIsNotNone(second.photo("Barcelona, Spain", "Visit the Sagrada Familia")[1])
            self.assertEqual(len(calls) - marker, 2)
            self.assertTrue(all(prop is None and host != "commons.wikimedia.org"
                                for host, _, _, prop in calls[marker:]))

    def test_tokyo_localized_controls_share_verified_destination(self):
        examples = (
            ("Senso-ji", "浅草寺"), ("Meiji Jingu", "明治神宮"),
            ("Tokyo National Museum", "東京国立博物館"),
            ("Shinjuku Gyoen National Garden", "新宿御苑"),
        )
        for title, localized in examples:
            for warm, expected in ((False, 11), (True, 8)):
                with self.subTest(title=title, warm=warm):
                    cache.clear()
                    if warm:
                        remember(("destination", ("tokyo", "japan")), ("Q150", ("Q200",), None), 3600)
                    calls, transport = self.article_fixture(title, localized, "Tokyo", "Japan")
                    with httpx2.Client(transport=transport) as client:
                        sources = AttractionSources(client, "fixture@example.invalid", request_limit=12)
                        self.assertIsNotNone(sources.photo("Tokyo, Japan", title)[1])
                    self.assertEqual(len(calls), expected)

    def test_destination_language_guides_han_and_localized_article_discovery(self):
        seen = []
        native = "浅草寺"
        _, upstream = self.article_fixture("Senso-ji", native, "Tokyo", "Japan")

        def reply(request):
            params = request.url.params
            if params.get("action") == "wbsearchentities":
                seen.append(params["language"])
                return httpx2.Response(200, json={"search": []})
            if request.url.host == "ja.wikipedia.org":
                return httpx2.Response(200, json={"query": {"pages": [
                    {"title": native, "pageprops": {"wikibase_item": "Q101"}},
                ]}})
            if request.url.host == "en.wikipedia.org":
                return httpx2.Response(200, json={"query": {"pages": []}})
            if params.get("props") == "labels|aliases" and params.get("ids") == "Q101":
                return httpx2.Response(200, json={"entities": {"Q101": {
                    "labels": {"ja": {"value": native}}, "aliases": {"en": [{"value": "Senso-ji"}]},
                }}})
            return upstream.handle_request(request)

        with patch.dict("app.services.attraction_sources.COUNTRY_LANGUAGES", clear=True), httpx2.Client(
            transport=httpx2.MockTransport(reply),
        ) as client:
            baseline = AttractionSources(client, "fixture@example.invalid", request_limit=12)
            self.assertIsNone(baseline.photo("Tokyo, Japan", native))
            self.assertEqual((seen, baseline.requests), (["en", "zh"], 3))

        for name, expected in ((native, 9), ("Senso-ji", 10)):
            with self.subTest(name=name):
                cache.clear()
                seen.clear()
                remember(("destination", ("tokyo", "japan")), ("Q150", ("Q200",), None), 3600)
                with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
                    sources = AttractionSources(client, "fixture@example.invalid", request_limit=12)
                    result = sources.photo("Tokyo, Japan", name)
                self.assertEqual(seen, ["en", "ja"])
                self.assertEqual(sources.diagnostics["article_language_ja"], 1)
                self.assertIsNotNone(result[1])
                self.assertEqual(sources.requests, expected)
                self.assertEqual(sources.diagnostics["article_localized_alias_verified"], int(name != native))

    def test_destination_scope_does_not_accept_parent_membership_as_city_membership(self):
        _, upstream = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country",
                                           problem="country_only")
        remember(("destination", ("unseen city", "fixture country")), ("Q150", ("Q200",), None), 3600)
        remember(("geographic_fact", "Q150", "P131"), [
            {"mainsnak": {"datavalue": {"value": {"id": "Q200"}}}},
        ], 3600)
        with httpx2.Client(transport=upstream) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            self.assertIsNone(sources.article_match("Unseen City, Fixture Country", "Museum", ["Q101"]))
            self.assertEqual(sources.destination_context.parents, frozenset({"Q200"}))
            sources.prepare_destination("Another Village, Fixture Country")
            self.assertIsNone(sources.destination_context)
        self.assertEqual(sources.diagnostics["commons_transport_attempts"], 0)

    def test_article_prunes_foreign_namesakes_under_diagnostic_cap(self):
        calls, transport = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country",
                                                 problem="namesakes")
        remember(("destination", destination_key("Unseen City, Fixture Country")), ("Q150", ("Q200",), None), 3600)
        with httpx2.Client(transport=transport) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=DIAGNOSTIC_PHOTO_REQUESTS)
            self.assertIsNotNone(sources.photo("Unseen City, Fixture Country", "Museum")[1])
            self.assertEqual(sources.diagnostics["article_candidates"], 3)
            self.assertEqual(sources.diagnostics["article_contradictory_country"], 2)
            self.assertFalse(any(qid in {"Q102", "Q103"} and prop == "P131" for _, _, qid, prop in calls))
            self.assertEqual(len(calls), 10)
            self.assertEqual(sources.diagnostics["article_destination_reused"], 1)
            self.assertEqual(sources.diagnostics["commons_transport_attempts"], 1)
            self.assertEqual(calls[-1][0], "commons.wikimedia.org")

    def test_cold_article_budget_and_missing_rival(self):
        cases = (
            ("missing_rival", 0.45, 12, "article_geography_unconfirmed", 8),
            ("missing_rival", 0.45, 32, "article_geography_unconfirmed", 8),
            ("namesakes", 0.45, 12, "commons_capacity_reserved", 11),
            ("namesakes", 0.45, 32, "article_request_limit", 11),
            ("namesakes", 0.95, 32, "preview_deadline", 11),
        )
        for problem, latency, limit, status, count in cases:
            with self.subTest(problem=problem, latency=latency, limit=limit):
                cache.clear()
                calls, upstream = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country",
                                                       problem=problem)
                clock = [100.0]

                def delayed(request):
                    clock[0] += latency
                    return upstream.handle_request(request)

                with patch("app.services.attraction_sources.monotonic", side_effect=lambda: clock[0]), httpx2.Client(
                    transport=httpx2.MockTransport(delayed),
                ) as client:
                    sources = AttractionSources(client, "fixture@example.invalid", request_limit=limit)
                    self.assertIsNone(sources.photo("Unseen City, Fixture Country", "Museum"))
                self.assertEqual(sources.photo_status, status)
                self.assertEqual(len(calls), count)
                self.assertEqual(sum(stage["calls"] for stage in sources.photo_timings.values()), count)
                self.assertEqual(sources.diagnostics["destination_miss"], 1)
                self.assertFalse(any(host == "commons.wikimedia.org" for host, *_ in calls))
                self.assertEqual(sources.diagnostics["article_unresolved_candidates"], int(problem == "missing_rival"))

    def test_commons_license_normalization_and_verified_alternative(self):
        from app.services.attraction_sources import canonical_photo_license

        canonical = "https://creativecommons.org/licenses/by-sa/4.0/"
        self.assertEqual(canonical_photo_license("CC BY-SA 4.0",
                         "http://www.creativecommons.org/licenses/by-sa/4.0/deed.ja"), canonical)
        for label, url, reason in (
            ("CC BY-SA 4.0", None, "license_url:missing"),
            ("CC BY-SA 4.0", "malformed", "license_url:unsafe"),
            ("CC BY-SA 4.0", "https://creativecommons.org.example/licenses/by-sa/4.0/", "license_url:unsafe"),
            ("CC BY-SA 4.0", "https://creativecommons.org/unknown/", "license_url:unrecognized"),
            ("CC BY-SA 3.0", canonical, "license:conflicting"),
            ("CC BY 4.0", canonical, "license:conflicting"),
        ):
            with self.subTest(label=label, url=url), self.assertRaisesRegex(PhotoSourceError, reason):
                canonical_photo_license(label, url)

        calls = []

        def reply(request):
            calls.append(request.url.params["titles"])
            image = {
                "mime": "image/jpeg", "thumburl": "https://thumb.wikimedia.org/Fixture.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                "extmetadata": {"Artist": {"value": "Fixture artist"},
                                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                "LicenseUrl": {"value": canonical if len(calls) == 2
                                               else "https://creativecommons.org/unknown/"}},
            }
            return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [image]}]}})

        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=12)
            with patch.object(sources, "match_attraction", return_value=("Q101", ["First.jpg", "Second.jpg"], None)):
                photo = sources.photo("Unseen City, Fixture Country", "Museum")[1]
        self.assertEqual(calls, ["File:First.jpg", "File:Second.jpg"])
        self.assertEqual(photo.license_url, canonical)
        self.assertEqual(photo.artist, "Fixture artist")

    def test_cached_identity_signals_require_specific_evidence(self):
        def fact(identifier, prop, value):
            remember(("geographic_fact", identifier, prop), value, 3600)

        official = "https://museum.example/branches/city"
        fact("Q101", "names", {"aliases": {"ca": [{"value": "Museu Hist\u00f2ric"}]}})
        fact("Q101", "P856", [{"mainsnak": {"datavalue": {"value": official}}}])
        fact("Q102", "P856", [{"mainsnak": {"datavalue": {"value": "https://museum.example/branches/other"}}}])
        fact("Q102", "P31", [{"mainsnak": {"datavalue": {"value": {"id": "Q33506"}}}}])
        fact("Q103", "P31", [{"mainsnak": {"datavalue": {"value": {"id": "Q4167410"}}}}])
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected network"))) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(sources.cached_article_identity("Q101", "Museu Historic", official), (True, 2))
            self.assertEqual(sources.cached_article_identity("Q102", "Museu Historic", official), (True, 0))
            self.assertEqual(sources.cached_article_identity("Q103", "Museu Historic", official), (False, 0))
            self.assertEqual(sources.requests, 0)

    def test_second_identity_venue_evidence_across_caps_and_cache_states(self):
        destination = "Unseen City, Fixture Country"

        def claim(identifier, qualifiers=None):
            return {"mainsnak": {"datavalue": {"value": {"id": identifier}}},
                    "qualifiers": qualifiers or {}}

        for limit in (12, 32):
            for scenario in ("warm_foreign", "cold_foreign", "ambiguous", "historical", "conflicting", "direct_conflict", "missing"):
                with self.subTest(limit=limit, scenario=scenario):
                    cache.clear()
                    if scenario != "cold_foreign":
                        remember(("destination", destination_key(destination)), ("Q150", ("Q200",), None), 3600)
                        remember(("geographic_fact", "Q900", "P17"), [claim("Q999")], 3600)
                    _, upstream = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country",
                                                        problem="missing_rival")
                    sent = []
                    venues = {
                        "ambiguous": [claim("Q900"), claim("Q901")],
                        "historical": [claim("Q900", {"P582": []})],
                        "conflicting": [claim("Q900")],
                        "missing": [],
                    }.get(scenario, [claim("Q900")])

                    def reply(request):
                        sent.append(request.url.host)
                        params = request.url.params
                        key = (params.get("entity"), params.get("property"))
                        if key == ("Q103", "P131") and scenario == "direct_conflict":
                            return httpx2.Response(200, json={"claims": {"P131": [claim("Q150"), claim("Q901")]}})
                        if key == ("Q103", "P276"):
                            return httpx2.Response(200, json={"claims": {"P276": venues}})
                        if key == ("Q103", "P17") and scenario == "conflicting":
                            return httpx2.Response(200, json={"claims": {"P17": [claim("Q200")]}})
                        if key == ("Q900", "P17"):
                            return httpx2.Response(200, json={"claims": {"P17": [claim("Q999")]}})
                        return upstream.handle_request(request)

                    with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
                        sources = AttractionSources(client, "fixture@example.invalid", request_limit=limit)
                        result = sources.photo(destination, "Museum")
                    self.assertEqual(sources.diagnostics["article_second_identity_attempted"], int(scenario != "direct_conflict"))
                    self.assertEqual(sources.requests, len(sent))
                    self.assertEqual(sum(stage["calls"] for stage in sources.photo_timings.values()), len(sent))
                    if scenario == "warm_foreign":
                        self.assertEqual(result[0], "Q101")
                        self.assertEqual(result[1].artist, "Fixture photographer")
                        self.assertEqual(len(sent), 12)
                        self.assertEqual(sent[-1], "commons.wikimedia.org")
                    elif scenario == "cold_foreign":
                        self.assertIsNone(result)
                        self.assertEqual(len(sent), 11)
                        self.assertEqual(sources.photo_status, "commons_capacity_reserved" if limit == 12
                                         else "article_request_limit")
                    else:
                        self.assertIsNone(result)
                        self.assertEqual(sources.photo_status, "article_geography_unconfirmed")
                        if scenario == "direct_conflict":
                            self.assertEqual(sources.diagnostics["article_geography_conflicting"], 1)
                            self.assertEqual(sources.diagnostics["article_venue_conflicting_or_unresolved_direct_geography"], 1)
                        else:
                            self.assertEqual(sources.diagnostics["article_venue_rejected"], 1)
                        self.assertNotIn("commons.wikimedia.org", sent)

    def test_cached_destination_failure_allows_only_independent_linked_verification(self):
        destination = "Unseen City, Fixture Country"
        remember(("destination", destination_key(destination)), (None, (), "preview_deadline"), 15)
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected network"))) as client:
            for matches in (["Q101"], []):
                with self.subTest(matches=matches):
                    sources = AttractionSources(client, "fixture@example.invalid")
                    attraction = place("Q33506", parent="Q150")
                    with patch.object(sources, "attraction_candidates", return_value=["Q101"]), patch.object(
                        sources, "entities", return_value={"Q101": attraction},
                    ), patch.object(sources, "linked_candidates", return_value=matches) as linked, patch.object(
                        sources, "shared_destination",
                    ) as broad:
                        if matches:
                            self.assertEqual(sources.match_attraction(destination, "Museum")[0], "Q101")
                        else:
                            with self.assertRaisesRegex(PhotoSourceError, "preview_deadline"):
                                sources.match_attraction(destination, "Museum")
                        linked.assert_called_once()
                        broad.assert_not_called()
                        self.assertEqual(sources.diagnostics["linked_during_destination_cooldown"], 1)

    def test_article_reuses_parent_decisions_and_rejects_shared_geographic_ambiguity(self):
        calls, transport = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country",
                                                 problem="shared_parents")
        with httpx2.Client(transport=transport) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            self.assertIsNone(sources.photo("Unseen City, Fixture Country", "Museum"))
        self.assertEqual(sources.photo_status, "ambiguous_attraction")
        self.assertEqual(sources.diagnostics["article_shared_parent_decisions"], 2)
        self.assertEqual(sources.diagnostics["article_destination_resolutions"], 1)
        self.assertEqual(sources.diagnostics["destination_miss"], 1)
        self.assertEqual(sum(prop == "P131" and qid == "Q110" for _, _, qid, prop in calls), 1)
        self.assertFalse(any(host == "commons.wikimedia.org" for host, *_ in calls))

    def test_search_parameter_error_uses_one_article_path_and_backoff_does_not(self):
        for problem in ("search_error", "maxlag"):
            with self.subTest(problem=problem):
                cache.clear()
                retry_after.clear()
                calls, transport = self.article_fixture("Museum", "Museum", "Unseen City", "Fixture Country",
                                                         problem=problem)
                with httpx2.Client(transport=transport) as client:
                    sources = AttractionSources(client, "fixture@example.invalid", request_limit=DIAGNOSTIC_PHOTO_REQUESTS)
                    result = sources.photo("Unseen City, Fixture Country", "Museum")
                    article_calls = sum(host == "en.wikipedia.org" for host, *_ in calls)
                    if problem == "search_error":
                        self.assertIsNotNone(result[1])
                        self.assertEqual(article_calls, 1)
                        self.assertEqual(sources.diagnostics["mediawiki_error_language"], 1)
                    else:
                        self.assertIsNone(result)
                        self.assertEqual(article_calls, 0)
                        self.assertEqual(sources.diagnostics["mediawiki_error_maxlag"], 1)
                        self.assertGreater(retry_after[WIKIDATA], 0)
                    self.assertEqual(sources.diagnostics["search_language_en"], 1 if problem == "maxlag" else 2)
                    self.assertNotIn("private fixture", str(sources.diagnostics))

    def test_diagnostic_cap_covers_article_fallback_traversal_and_commons(self):
        hosts = []
        failures = []

        def reply(request):
            hosts.append(request.url.host)
            if len(hosts) == 4:
                raise httpx2.ReadTimeout("private fixture", request=request)
            return httpx2.Response(200, json={})

        with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=DIAGNOSTIC_PHOTO_REQUESTS)
            candidate = {"claims": {"P131": [{"mainsnak": {"datavalue": {"value": {"id": "Q2"}}}}],
                                     "P18": [{"mainsnak": {"datavalue": {"value": "Fixture.jpg"}}}]}}

            def attraction_candidates(_):
                sources.mediawiki(WIKIDATA, action="wbsearchentities")
                return ["Q1", "Q3", "Q4"]

            def article_candidate(*_):
                sources.mediawiki(WIKIPEDIA, action="query")
                return ["Q1"]

            def article_location(*_):
                for _ in range(7):
                    try:
                        sources.mediawiki(WIKIDATA, action="wbgetclaims")
                    except PhotoSourceError as failure:
                        failures.append(failure.reason)
                return GeographicOutcome.INSUFFICIENT

            def fetch_entities(_):
                sources.mediawiki(WIKIDATA, action="wbgetentities")
                return {"Q1": candidate}

            def shared_destination(*_):
                sources.mediawiki(WIKIDATA, action="wbgetclaims")
                return "Q2"

            with patch.object(sources, "attraction_candidates", side_effect=attraction_candidates), patch.object(
                sources, "article_candidate", side_effect=article_candidate,
            ), patch.object(sources, "article_location", side_effect=article_location), patch.object(
                sources, "article_country", return_value=set(),
            ), patch.object(
                sources, "entities", side_effect=fetch_entities,
            ), patch.object(sources, "linked_candidates", return_value=[]), patch.object(
                sources, "shared_destination", side_effect=shared_destination,
            ):
                result = sources.photo("Fixture City, Fixture Country", "Fixture Museum")
            self.assertEqual(result, ("Q1", None, None))
            self.assertEqual(sources.photo_status, "photo_unavailable")
            self.assertEqual(sources.photo_stage, "commons_metadata")
            self.assertEqual(failures, ["read_timeout"])
            self.assertEqual(sources.requests, 12)
            self.assertEqual(len(hosts), 12)
            self.assertEqual(hosts[1], "en.wikipedia.org")
            self.assertEqual(hosts[-1], "commons.wikimedia.org")
            self.assertIsNone(sources.get(WIKIPEDIA, {}))
            self.assertEqual(len(hosts), 12)
            self.assertEqual(sum(stage["calls"] for stage in sources.photo_timings.values()), sources.requests)
            self.assertEqual(sum(stage["blocked"] for stage in sources.photo_timings.values()), 1)

    def test_discovery_preserves_commons_slot_and_counts_blocked_call_separately(self):
        transport = httpx2.MockTransport(lambda _: httpx2.Response(200, json={}))
        with httpx2.Client(transport=transport) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=DIAGNOSTIC_PHOTO_REQUESTS)

            def match(*_):
                for _ in range(12):
                    sources.mediawiki(WIKIDATA, action="wbgetclaims")

            with patch.object(sources, "match_attraction", side_effect=match):
                self.assertIsNone(sources.photo("Unseen City, Fixture Country", "Fixture Museum"))
            self.assertEqual(sources.photo_status, "commons_capacity_reserved")
            self.assertEqual(sources.requests, 11)
            self.assertEqual(sources.photo_timings["destination_search"]["calls"], 11)
            self.assertEqual(sources.photo_timings["destination_search"]["blocked"], 1)

    def test_total_request_caps_count_failed_attempts_and_keep_normal_default(self):
        for limit in (DIAGNOSTIC_PHOTO_REQUESTS, MAX_REQUESTS):
            with self.subTest(limit=limit):
                attempts = []

                def reply(request):
                    attempts.append(request.url.host)
                    return httpx2.Response(500, json={})

                with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
                    kwargs = {"request_limit": limit} if limit != MAX_REQUESTS else {}
                    sources = AttractionSources(client, "fixture@example.invalid", **kwargs)
                    for index in range(limit + 2):
                        self.assertIsNone(sources.get((WIKIPEDIA, WIKIDATA, COMMONS)[index % 3], {}))
                    self.assertEqual(len(attempts), limit)
                    self.assertEqual(sources.requests, limit)
                    self.assertEqual(sources.failure, sources.request_limit_code)
                    self.assertFalse(sources.available)
                    for invalid in (False, 0, 11, 13, 33, "12"):
                        with self.assertRaises(ValueError):
                            AttractionSources(client, request_limit=invalid)

    def test_diagnostic_destination_failure_does_not_poison_normal_cache(self):
        key = ("fixture town", "fixture country")
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected upstream request"))) as client:
            limited = AttractionSources(client, request_limit=DIAGNOSTIC_PHOTO_REQUESTS)
            normal = AttractionSources(client)
            with patch.object(limited, "destination_entity", side_effect=PhotoSourceError("diagnostic_request_limit")):
                with self.assertRaises(PhotoSourceError):
                    limited.shared_destination("Fixture Town, Fixture Country", key)
            with patch.object(normal, "destination_entity", return_value="Q42") as lookup:
                self.assertEqual(normal.shared_destination("Fixture Town, Fixture Country", key), "Q42")
                lookup.assert_called_once()
            self.assertEqual(limited.cached_destination(key), "Q42")
            self.assertEqual(limited.requests, 0)

    def test_diagnostic_coalescing_only_joins_the_same_request_cap(self):
        from app.services.attractions import PhotoDelivery

        started, waiting, release = Event(), Event(), Event()
        limited_result = (None, "https://example.invalid/diagnostic")
        normal_result = (None, "https://example.invalid/normal")

        class TrackingFuture(Future):
            def result(self, timeout=None):
                waiting.set()
                return super().result(timeout)

        def fetch(*args, request_limit, **kwargs):
            if request_limit == MAX_REQUESTS:
                return PhotoDelivery(*normal_result)
            started.set()
            self.assertTrue(release.wait(2))
            return PhotoDelivery(*limited_result)

        def lookup(limit):
            return lookup_photo("Fixture Town", "Fixture Museum", uuid4(), True, "fixture@example.invalid",
                                lookup_id="fixture", request_limit=limit)

        with patch("app.services.attractions.Future", TrackingFuture), patch(
            "app.services.attractions.fetch_visible_photo", side_effect=fetch,
        ) as upstream, ThreadPoolExecutor(max_workers=3) as pool:
            owner = pool.submit(lookup, DIAGNOSTIC_PHOTO_REQUESTS)
            try:
                self.assertTrue(started.wait(2))
                follower = pool.submit(lookup, DIAGNOSTIC_PHOTO_REQUESTS)
                self.assertTrue(waiting.wait(2))
                normal = pool.submit(lookup, MAX_REQUESTS)
                self.assertEqual(normal.result(timeout=2), normal_result)
            finally:
                release.set()
            self.assertEqual(owner.result(timeout=2), limited_result)
            self.assertEqual(follower.result(timeout=2), limited_result)
            self.assertEqual([call.kwargs["request_limit"] for call in upstream.call_args_list], [12, 32])

    def test_external_redirects_oversize_and_unsafe_photo_urls_fail_closed(self):
        seen = []

        def response(request):
            seen.append(request.url.host)
            return httpx2.Response(302, headers={"Location": "http://127.0.0.1:8000"})
        with httpx2.Client(transport=httpx2.MockTransport(response), follow_redirects=True) as client:
            sources = AttractionSources(client, "test@example.invalid")
            self.assertIsNone(sources.get("https://127.0.0.1/", {}))
            self.assertIsNone(sources.get(WIKIDATA, {}))
        self.assertEqual(seen, ["www.wikidata.org"])
        too_large = httpx2.Response(200, headers={"Content-Type": "application/json"}, content=b"x" * (MAX_BYTES + 1))
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: too_large)) as client:
            self.assertIsNone(AttractionSources(client).get(RATES, {}))
        with self.assertRaises(ValidationError):
            AttractionPhoto(url="https://127.0.0.1/photo.jpg", source_url="https://commons.wikimedia.org/",
                            artist="Fixture", license="CC BY", license_url="https://creativecommons.org/licenses/by/4.0/")

    def test_mismatched_or_missing_photo_does_not_block_itinerary(self):
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: httpx2.Response(503))) as client:
            sources = AttractionSources(client, "test@example.invalid")
            self.assertIsNone(sources.photo("Athens", "Acropolis Museum"))
            self.assertIsNone(sources.commons_photo("Unsafe\nphoto.jpg"))
            self.assertIn(WIKIDATA, retry_after)
        itinerary = enrich_trip(trip_payload(currency="EUR"), SECRET, None)
        detail = itinerary.days[0].morning[0].attraction
        self.assertIsNone(detail.photo)
        self.assertIsNone(detail.admission.usd_per_person)
        self.assertEqual(detail.admission.budget_rate.currency, "EUR")

    def test_photo_status_distinguishes_missing_contact_ambiguity_and_network_errors(self):
        def exchange_only(request):
            self.assertEqual(request.url.host, "api.frankfurter.dev")
            return httpx2.Response(200, json=[])

        with httpx2.Client(transport=httpx2.MockTransport(exchange_only)) as client:
            sources = AttractionSources(client)
            with self.assertLogs("app.services.attractions", "WARNING") as logs:
                enrich_trip(trip_payload(currency="EUR"), SECRET, sources)
            self.assertIn("wikimedia_contact_missing", logs.output[0])
            self.assertNotIn("Acropolis Museum", logs.output[0])
        def ambiguous(request):
            if request.url.params["action"] == "wbsearchentities":
                return httpx2.Response(200, json={"search": [
                    {"id": "Q1", "label": "Athens"}, {"id": "Q2", "label": "Athens"},
                ]})
            return httpx2.Response(200, json={"entities": {
                key: place("Q515") for key in ("Q1", "Q2")
            }})

        with httpx2.Client(transport=httpx2.MockTransport(ambiguous)) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            with self.assertRaises(PhotoSourceError) as error:
                sources.destination_entity("Athens")
            self.assertEqual(error.exception.reason, "ambiguous_destination")

        def disconnected(request):
            raise httpx2.ConnectError("private network marker", request=request)

        with httpx2.Client(transport=httpx2.MockTransport(disconnected)) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            self.assertIsNone(sources.photo("Athens, Greece", "Acropolis Museum"))
            self.assertEqual(sources.photo_status, "network_error")

    def test_commons_license_failure_and_small_original_fallback(self):
        def handler(request):
            self.assertIn("size", request.url.params["iiprop"])
            image = {
                "mime": "image/jpeg", "width": 400,
                "url": "https://upload.wikimedia.org/wikipedia/commons/a/aa/Test.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Test.jpg",
                "extmetadata": {"Artist": {"value": "Fixture photographer"},
                                "LicenseShortName": {"value": "CC BY 4.0"}},
            }
            if request.url.params["titles"] == "File:Usable.jpg":
                image["extmetadata"]["LicenseUrl"] = {"value": "//creativecommons.org/licenses/by/4.0/"}
            return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [image]}]}})

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            self.assertIsNone(sources.commons_photo("Missing license.jpg"))
            self.assertEqual(sources.photo_status, "license_or_attribution_unavailable")
            with patch.object(sources, "destination_entity", return_value="Q1"), patch.object(
                sources, "search", return_value=["Q2"],
            ), patch.object(
                sources, "entities", return_value={"Q2": {"claims": {
                    "P131": [{"mainsnak": {"datavalue": {"value": {"id": "Q1"}}}}],
                    "P18": [{"mainsnak": {"datavalue": {"value": filename}}}
                            for filename in ("Missing license.jpg", "Usable.jpg")],
                }}},
            ):
                match = sources.photo("Athens, Greece", "Acropolis Museum")
            self.assertEqual(sources.photo_status, "photo_available")
            self.assertEqual(match[1].url, "https://upload.wikimedia.org/wikipedia/commons/a/aa/Test.jpg")
            self.assertEqual(match[1].license_url, "https://creativecommons.org/licenses/by/4.0/")

    def test_commons_thumbnail_host_and_metadata_diagnostics(self):
        filename = "View of the Acropolis Museum from the Acropolis in Athens.jpg"
        thumbnail = "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/aa/Museum.jpg/480px-Museum.jpg"
        original = "https://upload.wikimedia.org/wikipedia/commons/a/aa/Museum.jpg"
        source_url = "https://commons.wikimedia.org/wiki/File:View_of_the_Acropolis_Museum_from_the_Acropolis_in_Athens.jpg"

        def lookup(**overrides):
            image = {
                "mime": "image/jpeg", "width": 2400, "thumburl": thumbnail, "url": original,
                "descriptionurl": source_url,
                "extmetadata": {
                    "Artist": {"value": '<a href="/wiki/User:Fixture">Fixture &amp; photographer</a>'},
                    "Credit": {"value": "Fixture work"},
                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
                },
            } | overrides

            def handler(request):
                self.assertEqual(request.url.host, "commons.wikimedia.org")
                self.assertEqual(request.url.params["titles"], "File:" + filename)
                return httpx2.Response(200, json={"query": {"pages": [{"imageinfo": [image]}]}})

            with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                sources = AttractionSources(client, "fixture@example.invalid")
                photo = sources.commons_photo(filename)
                return photo, sources.metadata_rejections

        photo, reasons = lookup()
        self.assertEqual(reasons, ())
        self.assertEqual((photo.url, photo.source_url), (thumbnail, source_url))
        self.assertEqual(photo.artist, "Fixture & photographer")
        self.assertEqual(photo.license, "CC BY-SA 4.0")
        self.assertEqual(photo.license_url, "https://creativecommons.org/licenses/by-sa/4.0/")
        self.assertEqual(lookup(thumburl=None, width=400)[0].url, original)

        for url in (
            "https://thumb.wikimedia.org.example.invalid/a.jpg", "https://evil.thumb.wikimedia.org/a.jpg",
            "https://thumb-wikimedia.org/a.jpg", "https://thumb.wikimedia.org./a.jpg",
            "https://user:password@thumb.wikimedia.org/a.jpg", "https://@thumb.wikimedia.org/a.jpg",
            "https://thumb.wikimedia.org:443/a.jpg", "https://thumb.wikimedia.org:/a.jpg",
            "https://thumb.wikimedia.org:not-a-port/a.jpg", "http://thumb.wikimedia.org/a.jpg",
            "//thumb.wikimedia.org/a.jpg", "https://thumb.wikimedia.org/a b.jpg",
            "https://thumb.wikimedia.org/a\x01b.jpg",
        ):
            with self.subTest(url=url):
                self.assertEqual(lookup(thumburl=url), (None, ("url:value_error",)))
        self.assertEqual(lookup(thumburl=thumbnail + "a" * 1500), (None, ("url:string_too_long",)))
        self.assertEqual(lookup(descriptionurl="https://thumb.wikimedia.org/a.jpg"), (None, ("source_url:value_error",)))
        self.assertEqual(lookup(descriptionurl=None), (None, ("source_url:missing",)))
        self.assertEqual(lookup(extmetadata={
            "LicenseShortName": {"value": "CC BY-SA 4.0"},
            "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
        }), (None, ("artist:missing_or_invalid",)))
        self.assertEqual(lookup(extmetadata={
            "Artist": {"value": "Fixture photographer"},
            "LicenseShortName": {"value": "CC BY-SA 4.0"},
            "LicenseUrl": {"value": "https://creativecommons.org.example.invalid/not-a-license"},
        }), (None, ("license_url:unsafe",)))

    def test_commons_failure_preserves_the_matched_official_website(self):
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected network"))) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            entity = {"claims": {
                key: [{"mainsnak": {"datavalue": {"value": value}}}]
                for key, value in (("P131", {"id": "Q1"}), ("P18", "Museum.jpg"),
                                   ("P856", "https://example.invalid/museum"))
            }}
            with patch.object(sources, "destination_entity", return_value="Q1"), patch.object(
                sources, "search", return_value=["Q2"],
            ), patch.object(
                sources, "entities", return_value={"Q2": entity},
            ), patch.object(sources, "commons_photo", side_effect=PhotoSourceError("source_http_503")):
                self.assertEqual(sources.photo("Athens, Greece", "Acropolis Museum"),
                                 ("Q2", None, "https://example.invalid/museum"))
            self.assertEqual(sources.photo_status, "source_http_503")

    def test_failed_photo_with_identity_is_not_cached_as_success(self):
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected network"))) as client:
            sources = AttractionSources(client, "fixture@example.invalid")
            with patch.object(sources, "photo", return_value=("Q1", None, None)) as photo, patch.object(
                sources, "rates", return_value={},
            ):
                for _ in range(2):
                    with self.assertLogs("app.services.attractions", "WARNING"):
                        enrich_trip(trip_payload(currency="USD"), SECRET, sources)
                self.assertEqual(photo.call_count, 2)


@unittest.skipUnless(os.getenv("TRAVEL_TEST_DATABASE_URL"), "Set TRAVEL_TEST_DATABASE_URL")
class AttractionEndpointTests(unittest.TestCase):
    def test_preview_is_read_only_and_explicit_save_preserves_verified_metadata(self):
        url = self.enterContext(migrated_schema())
        settings = fake_settings(url, ai_provider="fake", attraction_lookups_enabled=False,
                            auth_jwt_secret=secrets.token_hex(32))
        self.enterContext(patch("app.services.attractions.utc_date", return_value=TODAY))
        client = self.enterContext(api_client(settings, client=("127.0.0.1", 12345)))
        password = secrets.token_urlsafe(24)
        with Session(app.state.database_engine) as db:
            create_account(db, "attraction-test@example.com", password, "user")
            db.commit()
        login = client.post("/api/v1/auth/login", headers={"Origin": "http://127.0.0.1:8000"},
                            json={"email": "attraction-test@example.com", "password": password})
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        payload = trip_payload(currency="EUR").model_dump(mode="json")
        path = "/api/v1/trips"
        self.assertEqual(client.post(path + "/attraction-preview", json=payload).status_code, 401)
        photo_input = {"destination": "Athens, Greece", "title": "Acropolis Museum"}
        photo_path = path + "/attraction-photo"
        self.assertEqual(client.post(photo_path, json=photo_input).status_code, 401)
        response = client.post(photo_path, headers=headers, json=photo_input)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"photo": None, "website": None})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn("X-Photo-Lookup-Id", response.headers)
        with self.assertLogs("app.services.attractions", "INFO") as logs:
            traced = client.post(photo_path, headers={**headers, "X-Photo-Diagnostics": "1"}, json=photo_input)
        lookup_id = traced.headers["X-Photo-Lookup-Id"]
        self.assertRegex(lookup_id, r"^[0-9a-f]{8}$")
        self.assertIn(lookup_id, logs.output[0])
        self.assertNotIn(photo_input["title"], logs.output[0])
        request_headers = {**headers, "X-Photo-Diagnostics": "1", "X-Photo-Request-Limit": "12"}
        with self.assertLogs("app.services.attractions", "INFO"):
            capped = client.post(photo_path, headers=request_headers, json=photo_input)
        self.assertEqual(capped.status_code, 200)
        self.assertEqual(capped.headers["X-Photo-Request-Limit"], "12")
        self.assertRegex(capped.headers["X-Photo-Lookup-Id"], r"^[0-9a-f]{8}$")
        for invalid in ("0", "11", "13", "32", "999", "12, 12", "twelve"):
            with self.subTest(limit=invalid):
                invalid_response = client.post(photo_path, headers={**request_headers, "X-Photo-Request-Limit": invalid},
                                               json=photo_input)
                self.assertEqual(invalid_response.status_code, 422)
        self.assertEqual(client.post(photo_path, headers={**headers, "X-Photo-Request-Limit": "12"}, json=photo_input).status_code, 403)
        self.assertEqual(client.post(photo_path, headers={**request_headers, "Host": "example.invalid"}, json=photo_input).status_code, 403)
        self.assertEqual(client.post(photo_path, headers={"X-Photo-Diagnostics": "1", "X-Photo-Request-Limit": "12"},
                                     json=photo_input).status_code, 401)
        with patch.object(app.state, "settings", settings.model_copy(update={"auth_cookie_secure": True})):
            self.assertEqual(client.post(photo_path, headers=request_headers, json=photo_input).status_code, 403)
        with patch("app.services.attraction_sources.AttractionSources.photo", side_effect=AssertionError("photo lookup")):
            admission_only = client.post(path + "/attraction-preview?include_photos=false", headers=headers, json=payload)
        self.assertEqual(admission_only.json()["budget_summary"]["categories"]["activity"], "40.00")
        response = client.post(path + "/attraction-preview", headers=headers, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(client.get(path, headers=headers).json(), [])
        enriched = response.json()
        self.assertEqual(enriched["budget_summary"]["categories"]["activity"], "40.00")
        payload["itinerary"] = enriched["itinerary"]
        saved = client.post(path, headers=headers, json=payload)
        self.assertEqual(saved.status_code, 201, saved.text)
        trip = saved.json()
        self.assertEqual(trip["budget_summary"]["categories"]["activity"], "40.00")
        self.assertEqual(client.get(f"{path}/{trip['id']}", headers=headers).json()["itinerary"], enriched["itinerary"])
        payload["itinerary"]["days"][0]["morning"][0]["attraction"]["admission"]["original_amount"] = "999.00"
        updated = client.put(f"{path}/{trip['id']}", headers=headers, json=payload | {"revision": 1})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertNotIn("attraction", updated.json()["itinerary"]["days"][0]["morning"][0])
        with Session(app.state.database_engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(AIUsageEvent)), 0)
