"""Sanitized projections of the approved Wikimedia diagnostics.

Claim subsets below use observed public facts. Padding models response sizes;
attraction membership and image responses used by integration tests are synthetic.
"""

from concurrent.futures import Future, ThreadPoolExecutor
import json
from threading import Event
import unittest
from unittest.mock import patch

import httpx2

from app.services.attraction_sources import AttractionPhoto, AttractionSources, PhotoSourceError, WIKIPEDIA, cache, related, remember, retry_after


def claim(value, rank="normal", *, start=None, end=None, julian=()):
    statement = {"rank": rank, "mainsnak": {"datavalue": {"value": {"id": value}}}}
    if start or end:
        statement["qualifiers"] = {
            prop: [{"snaktype": "value", "datavalue": {"type": "time", "value": {
                    "time": date, "precision": 9 if "-00-00" in date else 11,
                    "before": 0, "after": 0, "timezone": 0,
                    "calendarmodel": "http://www.wikidata.org/entity/"
                    + ("Q1985786" if prop in julian else "Q1985727")}}}]
            for prop, date in (("P580", start), ("P582", end)) if date
        }
    return statement


def entity(label, types=(), country=(), parents=()):
    return {"labels": {"en": {"value": label}}, "claims": {
        "P31": [claim(value) for value in types], "P17": list(country), "P131": list(parents),
    }}


TOKYO = {
    "Q1490": entity("Tokyo", ("Q124313007", "Q1549591"), [claim("Q17")],
                    [claim("Q17"), claim("Q132480", "deprecated")]),
    "Q7473516": entity("Tokyo", ("Q129319205", "Q515"), [claim("Q17")], [claim("Q1490")]),
    "Q7813796": entity("Tokyo", ("Q134556",)),
}
PARIS = {
    "Q90": entity("Paris", ("Q1549591",), [
        claim("Q142", "preferred", start="+1944-08-25T00:00:00Z"),
        claim("Q70972", start="+0987-00-00T00:00:00Z", end="+1792-00-00T00:00:00Z", julian=("P580",)),
        claim("Q146246", start="+0508-00-00T00:00:00Z", end="+0843-00-00T00:00:00Z",
              julian=("P580", "P582")),
        claim("Q142", start="+1815-07-07T00:00:00Z", end="+1940-06-21T00:00:00Z"),
        claim("Q2748708", start="+1940-06-22T00:00:00Z", end="+1944-08-24T00:00:00Z"),
        claim("Q71084", start="+1804-12-02T00:00:00Z", end="+1815-07-07T00:00:00Z"),
        claim("Q58296", start="+1792-09-21T00:00:00Z", end="+1804-12-02T00:00:00Z"),
    ], [claim("Q16665915", "preferred", start="+2016-01-01T00:00:00Z")]),
    "Q830149": entity("Paris", ("Q1093829",), [claim("Q30")]),
    "Q3181341": entity("Paris", ("Q1093829",), [claim("Q30")]),
    "Q18331346": entity("Paris", ("Q101352", "Q17143070")),
    "Q162121": entity("Paris", ("Q16521",)),
    "Q1158980": entity("Paris", ("Q3409032",)),
}
PARIS["Q90"]["claims"]["P31"] += [
    claim("Q484170", end="+2018-12-31T00:00:00Z"),
    claim("Q22923920", "preferred", start="+2019-01-01T00:00:00Z"),
    claim("Q200250", "preferred"), claim("Q208511", "preferred"),
    claim("Q51929311", "preferred"), claim("Q108178728", "preferred"), claim("Q174844", "preferred"),
]
PICASSO_ARTICLES = [
    ("Musée Picasso Paris", "Q743206"), ("Museu Picasso", "Q1050032"),
    ("Picasso Museum", "Q397812"), ("Barbier-Mueller Museum", "Q3329082"),
    ("Blanquita Suárez", "Q3944837"),
]
PICASSO_EXACT = ["Q743206", "Q1050032", "Q1368360", "Q5332477"]
PICASSO_SEARCH = [
    ("Q743206", "Musée Picasso", "alias", "Picasso Museum"),
    ("Q1050032", "Museu Picasso", "alias", "Picasso Museum"),
    ("Q1368360", "Picasso Museum", "label", "Picasso Museum"),
    ("Q1368396", "Museo Picasso Málaga", "alias", "Picasso Museum (Malaga)"),
    ("Q397812", "Picasso museums", "label", "Picasso museums"),
    ("Q5332477", "Picasso-museum", "label", "Picasso-museum"),
]


def response(data, size=None):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    if size:
        raw += b" " * (size - len(raw))
    return httpx2.Response(200, headers={"content-type": "application/json"}, content=raw)


class DestinationScopeTests(unittest.TestCase):
    def setUp(self):
        cache.clear()
        retry_after.clear()
        self.enterContext(patch("app.services.attraction_sources.sleep"))

    def test_qualified_identity_keeps_only_the_verified_city_qualifier(self):
        from app.services.attraction_sources import VerifiedDestination

        data = {"search": [
            {"id": "Q239560", "label": "St. Martin’s Cathedral, Bratislava"},
            {"id": "Q936545", "label": "St. Martin's Cathedral, Utrecht"},
            {"id": "Q1433289", "label": "St Martin's Cathedral"},
        ]}
        with httpx2.Client(transport=httpx2.MockTransport(lambda request: response(data))) as client:
            source = AttractionSources(client, "fixture@example.invalid")
            self.assertEqual(source.attraction_candidates("St. Martin's Cathedral"), ["Q1433289"])
            source.destination_context = VerifiedDestination("Q1780", {"Q214"}, requested_scope=("bratislava", "slovakia"))
            self.assertEqual(source.attraction_candidates("St. Martin's Cathedral"), ["Q239560", "Q1433289"])

    def test_article_direct_location_requires_exact_city_country_and_consistent_parent(self):
        from app.services.attraction_sources import ArticleGeography, GeographicOutcome

        for location, country, administrative, expected in (
            ("Q612", {"Q878"}, "Q613", GeographicOutcome.MATCH),
            ("Q613", {"Q878"}, "Q613", GeographicOutcome.INSUFFICIENT),
            ("Q612", {"Q29"}, "Q613", GeographicOutcome.CONTRADICTION),
            ("Q612", {"Q878"}, "Q1492", GeographicOutcome.INSUFFICIENT),
        ):
            with self.subTest(location=location, country=country, administrative=administrative):
                source = AttractionSources(None)
                statements = {
                    ("Q117599013", "P131"): [claim(administrative)],
                    ("Q117599013", "P276"): [claim(location)],
                }
                context = ArticleGeography(("dubai", "uae"), "uae", "Q612", {"Q878"}, {"Q612"})
                with patch.object(source, "load_property", side_effect=lambda qid, prop: statements.get((qid, prop), [])), patch.object(
                    source, "cached_parents", return_value={"Q613"},
                ):
                    self.assertEqual(source.article_location("Q117599013", country, context), expected)

    def test_commons_depiction_requires_exact_claim_and_metadata_page(self):
        for depicts, metadata_page, expected in (("Q99", 10, True), ("Q88", 10, False), ("Q99", 11, False)):
            with self.subTest(depicts=depicts, metadata_page=metadata_page):
                cache.clear()
                actions = []

                def handler(request):
                    params = request.url.params
                    if params.get("list") == "search":
                        actions.append("search")
                        self.assertEqual(params["srsearch"], "haswbstatement:P180=Q99 filetype:bitmap")
                        return response({"query": {"search": [{"pageid": 10, "title": "File:Fixture.jpg"}]}})
                    if params["action"] == "wbgetentities":
                        actions.append("claims")
                        return response({"entities": {"M10": {"statements": {"P180": [claim(depicts)]}}}})
                    actions.append("metadata")
                    return response({"query": {"pages": [{"pageid": metadata_page, "imageinfo": [{
                        "mime": "image/jpeg", "thumburl": "https://thumb.wikimedia.org/Fixture.jpg",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                        "extmetadata": {"Artist": {"value": "Fixture author"}, "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"}},
                    }]}]}})

                with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                    source = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
                    with patch.object(source, "match_attraction", return_value=("Q99", [], None)):
                        result = source.photo("Fixture City", "Fixture Landmark")
                    self.assertEqual(bool(result and result[1]), expected)
                    self.assertEqual(actions, ["search", "claims"] + (["metadata"] if depicts == "Q99" else []))
                    source.requests = 10
                    self.assertIsNone(source.commons_depiction("Q99", [], None))
                    self.assertEqual(source.requests, 10)

    def test_wrong_scope_localized_article_allows_bounded_validated_alternate(self):
        # The live article and P31 distinction is captured. Only the returned claim subset is retained.
        for qualifier, expected in (("UAE", "Q612"), ("Other Country", None)):
            with self.subTest(qualifier=qualifier):
                cache.clear()

                def handler(request):
                    params = request.url.params
                    if request.url.host == "ar.wikipedia.org":
                        return response({"query": {"redirects": [{"from": "Dubai", "to": "Dubai Emirate"}],
                                                   "pages": [{"title": "Dubai Emirate", "pageprops": {"wikibase_item": "Q613"}}]}})
                    if request.url.host == "en.wikipedia.org":
                        return response({"query": {"pages": [{"title": "Dubai", "pageprops": {"wikibase_item": "Q612"}}]}})
                    if params["action"] == "wbgetclaims":
                        self.assertEqual((params["entity"], params["property"]), ("Q613", "P31"))
                        return response({"claims": {"P31": [claim("Q19833031")]}})
                    if params["ids"] == "Q612":
                        return response({"entities": {"Q612": entity("Dubai", ("Q515",), [claim("Q878")], [claim("Q613")])}})
                    country = entity("United Arab Emirates")
                    country["aliases"] = {"en": [{"value": "U.A.E."}]}
                    return response({"entities": {"Q878": country}})

                with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                    source = AttractionSources(client, "fixture@example.invalid", destination_first=True)
                    source.destination_languages = ("ar",)
                    if expected:
                        self.assertEqual(source.selective_destination("Dubai, " + qualifier), expected)
                    else:
                        with self.assertRaisesRegex(PhotoSourceError, "destination_context_not_matched"):
                            source.selective_destination("Dubai, " + qualifier)
                    self.assertEqual(source.requests, 5)
                    self.assertEqual(source.diagnostics["destination_article_scope_alternate"], 1)

    def test_two_candidate_exact_article_keeps_locality_and_ambiguity_guards(self):
        for article, verified, rival_type, expected in (
            ("Q212867", ["Q212867", "Q11938096"], "Q33506", "Q212867"),
            ("Q212867", ["Q11938096"], "Q33506", None),
            ("Q11938096", ["Q212867"], "Q33506", None),
            ("Q212867", ["Q212867", "Q11938096"], "Q22698", None),
            ("Q212867", ["Q212867", "Q11938096"], None, None),
        ):
            with self.subTest(article=article, verified=verified, rival_type=rival_type):
                started = []

                def handler(request):
                    started.append(request.url.host)
                    self.assertEqual(request.url.params["titles"], "Park Guell")
                    return response({"query": {"redirects": [{"from": "Park Guell", "to": "Park G\u00fcell"}],
                                               "pages": [{"title": "Park G\u00fcell", "pageprops": {"wikibase_item": article}}]}})

                with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                    source = AttractionSources(client, "fixture@example.invalid", request_limit=12)
                    identifiers = ["Q212867", "Q11938096"]
                    with patch.object(source, "load_property", side_effect=lambda identifier, _: (
                        [claim("Q22698")] if identifier == "Q212867" else [claim(rival_type)] if rival_type else []
                    )):
                        self.assertEqual(source.two_candidate_article("Park Guell", identifiers, verified), expected)
                        self.assertLessEqual(len(started), 1)
                        source.requests = 11
                        self.assertIsNone(source.two_candidate_article("Park Guell", identifiers, verified))
                        self.assertEqual(source.requests, 11)

    def test_named_article_does_not_accept_geographically_unverified_subject(self):
        source = AttractionSources(None, "fixture@example.invalid", destination_first=True)
        source.article_exact_titles.add("Q48435")
        candidates = ["Q2470217", "Q2548808", "Q48435"]

        def discovered(*_):
            source.article_exact_titles.add("Q48435")
            return candidates

        from app.services.attraction_sources import GeographicOutcome
        with patch.object(source, "article_candidate", side_effect=discovered), patch.object(
            source, "distinct_article_subject", return_value=True,
        ), patch.object(source, "article_destination"), patch.object(
            source, "cached_article_identity", return_value=(True, 1),
        ), patch.object(source, "article_country", return_value={"Q29"}), patch.object(
            source, "article_location", return_value=GeographicOutcome.INSUFFICIENT,
        ) as locality, patch.object(source, "load_property") as image_claims:
            self.assertIsNone(source.article_match("Barcelona, Spain", "Sagrada Familia", candidates))
        self.assertEqual(locality.call_args.args[0], "Q48435")
        image_claims.assert_not_called()

    def test_baseline_tokyo_reports_ambiguity_even_with_related_scopes(self):
        def handler(request):
            params = request.url.params
            if params["action"] == "wbsearchentities":
                return response({"search": [{"id": qid, "label": "Tokyo"} for qid in TOKYO]})
            ids = params["ids"].split("|")
            facts = {**TOKYO, "Q17": entity("Japan", ("Q6256",))}
            return response({"entities": {qid: facts.get(qid, {}) for qid in ids}},
                            348959 if set(ids) == TOKYO.keys() else None)

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=12)
            with self.assertRaisesRegex(PhotoSourceError, "ambiguous_destination"):
                sources.destination_entity("Tokyo, Japan")
        self.assertEqual(sources.photo_stage, "destination_types")

    def test_baseline_paris_whole_record_hits_size_and_reservation(self):
        sizes = []

        def handler(request):
            params = request.url.params
            if params["action"] == "query":
                return response({})
            if params["action"] == "wbsearchentities":
                return response({"search": [{"id": qid, "label": "Paris"} for qid in PARIS]})
            if params["action"] == "wbgetclaims":
                value = PARIS.get(params["entity"], {}).get("claims", {}).get(params["property"], [])
                return response({"claims": {params["property"]: value}})
            ids = params["ids"].split("|")
            size = (593107 if set(ids) == PARIS.keys() else 419055 if "Q90" in ids else None
                    ) if "claims" in params["props"] else None
            if size:
                sizes.append(size)
            return response({"entities": {qid: PARIS.get(qid, {}) for qid in ids}}, size)

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=12)
            sources.reserve_commons = True
            # Synthetic preceding article/attraction work within the same lookup budget.
            for _ in range(3):
                sources.mediawiki(WIKIPEDIA, action="query")
            with self.assertRaisesRegex(PhotoSourceError, "commons_capacity_reserved"):
                sources.destination_entity("Paris, France")
        self.assertIn(593107, sizes)
        self.assertIn(419055, sizes)
        self.assertEqual(sources.requests, 11)

    def test_picasso_search_and_rate_limit_without_missing_claims_fixture(self):
        def handler(request):
            if request.url.host == "en.wikipedia.org":
                return response({"query": {"pages": [
                    {"title": name, "pageprops": {"wikibase_item": qid}} for name, qid in PICASSO_ARTICLES
                ]}})
            if request.url.params["action"] == "wbsearchentities":
                return response({"search": [
                    {"id": qid, "label": label, "match": {"type": kind, "text": text}}
                    for qid, label, kind, text in PICASSO_SEARCH
                ]})
            return httpx2.Response(429, headers={"Retry-After": "10"})

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=12)
            exact = sources.search("Picasso Museum")
            self.assertEqual(exact, PICASSO_EXACT)
            candidates = sources.article_candidate("Picasso Museum", "Barcelona, Spain", exact)
            self.assertEqual(candidates, ["Q1050032", "Q397812", "Q743206"])
            with self.assertRaisesRegex(PhotoSourceError, "source_http_429"):
                sources.article_country("Q1050032")
            with self.assertRaisesRegex(PhotoSourceError, "source_backoff"):
                sources.article_country("Q1050032")
        self.assertEqual(sources.requests, 3)

    def test_reported_disambiguation_result_cannot_be_an_attraction_or_destination(self):
        def handler(request):
            params = request.url.params
            self.assertIn("disambiguation", params["ppprop"])
            return response({"query": {"pages": [{
                "title": "Museum", "pageprops": {"wikibase_item": "Q397812", "disambiguation": ""},
            }]}})

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            sources = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
            self.assertEqual(sources.article_candidate("Museum", "Unseen City, Fixture Country", []), [])
            with self.assertRaisesRegex(PhotoSourceError, "disambiguation"):
                sources.selective_destination("Museum, Fixture Country")
        self.assertEqual(sources.requests, 2)

    def test_captured_article_responses_and_synthetic_alternates(self):
        captured = {
            "Tokyo": ("ja", {"query": {"redirects": [{"from": "Tokyo", "to": "TOKYO"}], "pages": [
                {"title": "TOKYO", "pageprops": {"disambiguation": "", "wikibase_item": "Q396867"}},
            ]}}, "disambiguation"),
            "Athens": ("el", {"query": {"pages": [{"title": "Athens", "missing": True}]}}, "missing_page"),
        }
        for title, destination, nation, country in (
            ("Tokyo", "Tokyo, Japan", "Q17", "Japan"), ("Athens", "Athens, Greece", "Q41", "Greece"),
        ):
            lang, actual, reason = captured[title]
            for mode in ("success", "contradictory", "ambiguous", "missing", "429", "timeout"):
                with self.subTest(title=title, mode=mode):
                    cache.clear()
                    retry_after.clear()
                    hosts = []
                    if mode == "ambiguous":
                        remember(("destination_names", title.lower()), ["Q9001", "Q9009"], 3600)
                        remember(("geographic_fact", "Q9009", "P17"), [claim(nation)], 3600)
                        remember(("geographic_fact", "Q9009", "P31"), [claim("Q515")], 3600)

                    def handler(request):
                        params = request.url.params
                        hosts.append(request.url.host)
                        if request.url.host == f"{lang}.wikipedia.org":
                            if mode == "429":
                                return httpx2.Response(429, headers={"Retry-After": "30"})
                            if mode == "timeout":
                                raise httpx2.ReadTimeout("synthetic fixture", request=request)
                            return response(actual)
                        if request.url.host == "en.wikipedia.org":
                            # The alternate success is synthetic; captured live evidence ends with the primary.
                            self.assertEqual(params["titles"], title)
                            return response({"query": {"pages": [
                                {"title": title, "missing": True} if mode == "missing"
                                else {"title": title, "pageprops": {"wikibase_item": "Q9001"}},
                            ]}})
                        if params["action"] == "wbgetclaims":
                            prop = params["property"]
                            self.assertIn(prop, {"P31", "P17"})
                            return response({"claims": {prop: [claim("Q515" if prop == "P31" else nation)]}})
                        return response({"entities": {nation: entity("Other Country" if mode == "contradictory" else country)}})

                    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                        source = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
                        if mode in {"ambiguous", "429", "timeout", "contradictory", "missing"}:
                            source.destination_languages = (lang,)
                            expected = {"ambiguous": "ambiguous_destination", "429": "source_http_429",
                                        "timeout": "read_timeout", "contradictory": "destination_context_not_matched",
                                        "missing": "missing_page"}[mode]
                            with self.assertRaisesRegex(PhotoSourceError, expected):
                                source.selective_destination(destination)
                        else:
                            source.prepare_destination(destination)
                            self.assertEqual(source.destination_context.identifier, "Q9001")
                            warm = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
                            warm.prepare_destination(destination)
                            self.assertEqual(warm.requests, 0)
                            self.assertEqual(warm.destination_context.country, {nation})
                    expected_count = 1 if mode in {"429", "timeout"} else 2 if mode == "missing" else 5
                    self.assertEqual(source.requests, len(hosts))
                    self.assertEqual(source.requests, expected_count)
                    self.assertEqual(hosts.count("en.wikipedia.org"), int(mode not in {"429", "timeout"}))
                    self.assertGreaterEqual(source.diagnostics["destination_article_" + reason],
                                            int(mode not in {"429", "timeout"}))

    def test_rejected_athens_articles_leave_linked_attraction_fallback_available(self):
        def handler(request):
            self.assertIn(request.url.host, {"el.wikipedia.org", "en.wikipedia.org"})
            return response({"query": {"pages": [{"title": "Athens", "missing": True}]}})

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            source = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
            attraction = entity("Acropolis Museum", ("Q33506",), [claim("Q41")], [claim("Q1524")])
            attraction["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": "Fixture.jpg"}}}]
            photo = AttractionPhoto(url="https://thumb.wikimedia.org/Fixture.jpg",
                                    source_url="https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                                    artist="Fixture artist", license="CC BY-SA 4.0",
                                    license_url="https://creativecommons.org/licenses/by-sa/4.0/")
            with patch.object(source, "attraction_candidates", return_value=["Q421084"]), patch.object(
                source, "entities", return_value={"Q421084": attraction},
            ), patch.object(source, "linked_candidates", return_value=["Q421084"]) as linked, patch.object(
                source, "commons_photo", return_value=photo,
            ):
                self.assertEqual(source.photo("Athens, Greece", "Acropolis Museum")[1], photo)
            linked.assert_called_once()
            self.assertEqual(source.requests, 2)
            self.assertIsNone(source.destination_context)

    def test_destination_article_uses_input_script_with_country_context(self):
        source = AttractionSources(None, "fixture@example.invalid")
        source.destination_languages = ("ja",)
        self.assertEqual(source.destination_article_languages("Tokyo"), ("ja", "en"))
        self.assertEqual(source.destination_article_languages("\u6771\u4eac"), ("ja", "en"))
        source.destination_languages = ("fr",)
        self.assertEqual(source.destination_article_languages("\u041f\u0430\u0440\u0438\u0436"), ("ru", "fr"))

    def test_captured_alias_and_descriptor_results_require_exact_locality(self):
        # Search names and the rejected alias path are public observations.
        # Descriptor candidates' geography and photograph are synthetic.
        search = [
            ("Q615183", "Sensō-ji Temple", "label", "Sensō-ji Temple"),
            ("Q11458439", "Sensō-ji Temple", "label", "Sensō-ji Temple"),
            ("Q137670367", "Tōzen-ji Temple", "alias", "Sensō-ji"),
            ("Q107045289", "Sensō-ji Sutra", "label", "Sensō-ji Sutra"),
            ("Q109362059", "Sensōji Hospital", "label", "Sensō-ji Hospital"),
            ("Q134534637", "Senso-ji Temple", "label", "Senso-ji Temple"),
            ("Q113074444", "Sensō-ji Collection of Goryeo Water-Moon Avalokiteshvara Painting Creating Copy Restoration through Coloring Contemplation",
             "label", "Sensō-ji Collection of Goryeo Water-Moon Avalokiteshvara Painting Creating Copy Restoration through Coloring Contemplation"),
        ]
        article_modes = {"corroborated", "article_mismatch", "article_disambiguation", "article_missing"}
        for mode in ("local", "ambiguous", "unresolved_rival", "parent_only", "exact_label", "reserved",
                     *sorted(article_modes)):
            with self.subTest(mode=mode):
                cache.clear()
                requested = []
                countries = [claim("Q17")]
                foreign = [claim("Q30")]
                facts = {
                    "Q17": entity("Japan", ("Q6256",)),
                    "Q137670367": entity("Tōzen-ji Temple", country=countries, parents=[claim("Q122499926")]),
                    "Q122499926": entity("Take", country=countries, parents=[claim("Q200578")]),
                    "Q200578": entity("Yokosuka", country=countries, parents=[
                        claim("Q127513", "preferred"),
                        claim("Q1203937", start="+1889-04-01T00:00:00Z", end="+1907-02-15T00:00:00Z"),
                    ]),
                    "Q127513": entity("Kanagawa Prefecture", country=countries, parents=[claim("Q17")]),
                    "Q615183": entity("Synthetic local temple", country=countries,
                                      parents=[claim("Q17" if mode == "parent_only" else "Q1490")]),
                    "Q11458439": entity("Synthetic rival",
                                        country=countries if mode in {"ambiguous", "unresolved_rival"} | article_modes else foreign,
                                        parents=[claim("Q1490")] if mode == "ambiguous" else []),
                    "Q134534637": entity("Synthetic foreign temple", country=foreign),
                    "Q9001": entity("Another Museum", country=countries, parents=[claim("Q1490")]),
                }
                # The English article redirect, Japanese names and Q615183 alias were observed.
                # Geography used to exercise these decisions is synthetic.
                for qid, name in (("Q615183", "\u6d45\u8349\u5bfa"), ("Q11458439", "\u5c02\u60f3\u5bfa"),
                                  ("Q134534637", "\u6cc9\u5009\u5bfa")):
                    facts[qid]["labels"]["ja"] = {"value": name}
                if mode in article_modes or mode == "ambiguous":
                    facts["Q615183"]["aliases"] = {"en": [{"value": "Senso-ji"}]}
                for qid, filename in (("Q615183", "First.jpg"), ("Q9001", "Second.jpg")):
                    facts[qid]["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": filename}}}]
                remember(("destination", ("tokyo", "japan")), ("Q1490", ("Q17",), None), 3600)

                def handler(request):
                    params = request.url.params
                    action = params["action"]
                    requested.append((action, params.get("ids")))
                    if action == "query":
                        self.assertEqual(request.url.host, "en.wikipedia.org")
                        self.assertEqual((params["titles"], params["redirects"]), ("Senso-ji", "1"))
                        properties = {} if mode == "article_missing" else {
                            "wikibase_item": "Q11458439" if mode == "article_mismatch" else "Q615183",
                        }
                        if mode == "article_disambiguation":
                            properties["disambiguation"] = ""
                        return response({"query": {"redirects": [{"from": "Senso-ji", "to": "Sens\u014d-ji"}],
                            "pages": [{"title": "Sens\u014d-ji", "pageprops": properties}]}})
                    if action == "wbsearchentities":
                        rows = search if params["search"] == "Senso-ji" else [
                            ("Q9001", "Another Museum", "label", "Another Museum"),
                        ]
                        return response({"search": [
                            {"id": qid, "label": text if mode == "exact_label" and kind == "alias" else label,
                             "match": {"type": kind, "text": text}}
                            for qid, label, kind, text in rows
                        ]})
                    return response({"entities": {qid: facts[qid] for qid in params["ids"].split("|")}})

                licensed_photo = AttractionPhoto(
                    url="https://thumb.wikimedia.org/Fixture.jpg",
                    source_url="https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                    artist="Fixture artist", license="CC BY-SA 4.0",
                    license_url="https://creativecommons.org/licenses/by-sa/4.0/",
                )
                with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                    source = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
                    if mode == "reserved":
                        source.requests = 6
                    with patch.object(source, "commons_photo", return_value=licensed_photo) as commons:
                        result = source.photo("Tokyo, Japan", "Senso-ji")
                    self.assertEqual(source.requests, len(requested) + (6 if mode == "reserved" else 0))
                    self.assertLessEqual(source.requests, 12)
                    self.assertFalse(any("Q1203937" in (ids or "") for _, ids in requested))
                    if mode in {"local", "corroborated"}:
                        self.assertEqual(result[0], "Q615183")
                        self.assertEqual(result[1], licensed_photo)
                        self.assertEqual(source.requests, 7 if mode == "corroborated" else 6)
                        commons.assert_called_once_with("First.jpg")
                        if mode == "corroborated":
                            self.assertEqual(requested[-1][0], "query")
                            self.assertEqual(source.diagnostics["attraction_exact_article_accepted"], 1)
                        warm = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
                        with patch.object(warm, "commons_photo", return_value=licensed_photo):
                            self.assertEqual(warm.photo("Tokyo, Japan", "Another Museum")[0], "Q9001")
                        self.assertEqual(warm.requests, 2)
                        self.assertEqual(warm.diagnostics["destination_hit"], 1)
                    else:
                        self.assertIsNone(result)
                        commons.assert_not_called()
                        self.assertEqual(source.photo_status, "ambiguous_attraction" if mode in {
                            "ambiguous", "unresolved_rival",
                        } | article_modes else "attraction_not_matched")
                        self.assertEqual(source.diagnostics["attraction_descriptor_candidates"],
                                         0 if mode in {"exact_label", "reserved"} else 3)
                    expected_matches = 2 if mode == "ambiguous" else int(mode in {"local", "unresolved_rival"} | article_modes)
                    expected_rivals = int(mode in {"unresolved_rival", "parent_only"} | article_modes)
                    self.assertEqual(source.diagnostics["attraction_descriptor_geographic_matches"], expected_matches)
                    self.assertEqual(source.diagnostics["attraction_descriptor_unresolved_rivals"], expected_rivals)
                    self.assertEqual(source.diagnostics["attraction_descriptor_multiple_geographic_matches"], int(mode == "ambiguous"))
                    self.assertEqual(source.diagnostics["attraction_exact_article_attempted"], int(mode in article_modes))
                    self.assertEqual(source.diagnostics["attraction_exact_article_rejected"],
                                     int(mode in {"unresolved_rival"} | (article_modes - {"corroborated"})))
                    if mode == "article_mismatch":
                        self.assertEqual(source.diagnostics["attraction_exact_article_mismatch"], 1)
                    if mode == "article_disambiguation":
                        self.assertEqual(source.diagnostics["attraction_exact_article_disambiguation"], 1)
                    if mode == "article_missing":
                        self.assertEqual(source.diagnostics["attraction_exact_article_missing_or_invalid_entity_id"], 1)


    def test_exact_article_corroboration_respects_capacity_deadline_and_backoff(self):
        for mode, reason in (("capacity", "insufficient_capacity"), ("deadline", "deadline"),
                             ("backoff", "source_backoff")):
            with self.subTest(mode=mode):
                retry_after.clear()
                with httpx2.Client(transport=httpx2.MockTransport(lambda _: self.fail("Unexpected transport"))) as client:
                    source = AttractionSources(client, "fixture@example.invalid", request_limit=12)
                    if mode == "capacity":
                        source.requests = 11
                    elif mode == "deadline":
                        source.deadline = 0
                    else:
                        retry_after[WIKIPEDIA] = float("inf")
                    self.assertFalse(source.corroborate_descriptor("Fixture", "Q9001", entity("Fixture")))
                    self.assertEqual(source.diagnostics["attraction_exact_article_" + reason], 1)
                    self.assertEqual(source.requests, 11 if mode == "capacity" else 0)
                    self.assertEqual(sum(stage["calls"] for stage in source.photo_timings.values()), 0)
                retry_after.clear()

    def test_administrative_frontier_keeps_eligible_preferred_and_normal_links(self):
        fixture = entity("Synthetic place", parents=[
            claim("Q9001", "preferred"),
            claim("Q9002", start="+2010-01-01T00:00:00Z"),
            claim("Q9003", end="+1907-02-15T00:00:00Z"),
            claim("Q9004", start="+2100-01-01T00:00:00Z"),
            claim("Q9005", start="+2010-99-01T00:00:00Z"),
            claim("Q9006", "deprecated"),
            claim("Q9007", start="+2010-01-01T00:00:00Z", end="+2100-01-01T00:00:00Z"),
        ])
        self.assertEqual(related(fixture, ("P131",)), {"Q9001", "Q9002", "Q9007"})

    def test_article_rejection_guards_and_redirects(self):
        cases = (
            ({"pages": []}, "unexpected_page_count"),
            ({"pages": [{"title": "Town"}, {"title": "Town"}]}, "unexpected_page_count"),
            ({"pages": [{"title": "Town", "invalid": True}]}, "invalid_page"),
            ({"pages": [{"title": "Town"}]}, "missing_or_invalid_entity_id"),
            ({"pages": [{"title": "Town", "pageprops": {"wikibase_item": "Q-invalid"}}]},
             "missing_or_invalid_entity_id"),
            ({"pages": [{"title": "Other", "pageprops": {"wikibase_item": "Q9001"}}],
              "redirects": [{"from": "Unrelated", "to": "Other"}]}, "title_mismatch"),
            ({"normalized": [{"from": "Old_Town", "to": "Old Town"}],
              "redirects": [{"from": "Old Town", "to": "New Town"}],
              "pages": [{"title": "New Town", "pageprops": {"wikibase_item": "Q9001"}}]}, None),
        )
        for query, reason in cases:
            with self.subTest(reason=reason):
                with httpx2.Client(transport=httpx2.MockTransport(lambda _: response({"query": query}))) as client:
                    source = AttractionSources(client, "fixture@example.invalid")
                    if reason:
                        with self.assertRaisesRegex(PhotoSourceError, reason):
                            source.destination_article("Town", "en")
                    else:
                        self.assertEqual(source.destination_article("Old_Town", "en"), "Q9001")
                    self.assertEqual(source.requests, 1)

    def test_article_alternative_stays_within_transport_limits(self):
        for case in ("ceiling", "commons", "deadline"):
            with self.subTest(case=case):
                sent = []
                def handler(request):
                    sent.append(request.url.host)
                    return response({"query": {"pages": [{"title": "Athens", "missing": True}]}})
                with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                    source = AttractionSources(client, "fixture@example.invalid", request_limit=12)
                    source.destination_languages = ("el",)
                    source.reserve_commons = True
                    if case == "commons":
                        source.requests = 10
                        with self.assertRaisesRegex(PhotoSourceError, "missing_page"):
                            source.selective_destination("Athens, Greece")
                        self.assertEqual(source.requests, 11)
                        self.assertEqual(len(sent), 1)
                    elif case == "deadline":
                        source.deadline = 0
                        with self.assertRaisesRegex(PhotoSourceError, "preview_deadline"):
                            source.selective_destination("Athens, Greece")
                        self.assertEqual(sent, [])
                    else:
                        with patch("app.services.attraction_sources.MAX_SHARED_DESTINATION_REQUESTS", 1):
                            with self.assertRaisesRegex(PhotoSourceError, "shared_destination_request_limit"):
                                source.selective_destination("Athens, Greece")
                        self.assertEqual(len(sent), 1)

    def test_selective_destination_coalesces_without_extra_upstream_work(self):
        started, joined, release = Event(), Event(), Event()
        key = ("unseen city", "fixture country")
        with httpx2.Client(transport=httpx2.MockTransport(lambda _: response({}))) as client:
            owner = AttractionSources(client, "fixture@example.invalid", request_limit=12)
            waiter = AttractionSources(client, "fixture@example.invalid", request_limit=12)

            def selective(_):
                owner.mediawiki(WIKIPEDIA, action="query")
                started.set()
                self.assertTrue(release.wait(3))
                return "Q9001"

            class JoinedFuture(Future):
                def result(self, timeout=None):
                    joined.set()
                    return super().result(timeout)

            with patch.object(owner, "selective_destination", side_effect=selective), patch(
                "app.services.attraction_sources.Future", JoinedFuture,
            ), ThreadPoolExecutor(max_workers=2) as worker:
                first = worker.submit(owner.shared_destination, "Unseen City, Fixture Country", key, selective=True)
                try:
                    self.assertTrue(started.wait(3))
                    second = worker.submit(waiter.shared_destination, "Unseen City, Fixture Country", key, selective=True)
                    self.assertTrue(joined.wait(3))
                finally:
                    release.set()
                self.assertEqual((first.result(), second.result()), ("Q9001", "Q9001"))
        self.assertEqual((owner.requests, waiter.requests), (1, 0))

    def test_exact_article_distinguishes_parent_from_competing_namesake(self):
        def handler(request):
            params = request.url.params
            if params["action"] == "query":
                return response({"query": {"pages": [
                    {"title": "Tokyo", "pageprops": {"wikibase_item": "Q7473516"}},
                ]}})
            if params["action"] == "wbgetclaims":
                prop = params["property"]
                return response({"claims": {prop: TOKYO["Q7473516"]["claims"][prop]}})
            return response({"entities": {"Q17": entity("Japan")}})

        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            for sibling in ("Q1490", "Q9009"):
                cache.clear()
                remember(("destination_names", "tokyo"), ["Q7473516", sibling], 3600)
                remember(("geographic_fact", sibling, "P17"), [claim("Q17")], 3600)
                remember(("geographic_fact", sibling, "P31"), [claim("Q515")], 3600)
                sources = AttractionSources(client, "fixture@example.invalid", request_limit=12, destination_first=True)
                if sibling == "Q1490":
                    sources.prepare_destination("Tokyo, Japan")
                    self.assertEqual(sources.destination_context.parents, {"Q1490"})
                else:
                    with self.assertRaisesRegex(PhotoSourceError, "ambiguous_destination"):
                        sources.prepare_destination("Tokyo, Japan")
                self.assertEqual(sources.requests, 5)

    def test_selective_destination_precedes_discovery_and_is_shared_across_cards(self):
        for city, country, language, target, nation, parents, observed in (
            ("Tokyo", "Japan", "ja", "Q7473516", "Q17", {"Q1490"}, TOKYO),
            ("Paris", "France", "fr", "Q90", "Q142", {"Q16665915"}, PARIS),
            ("Unseen Island", "Fixture Country", "en", "Q9001", "Q9002", set(),
             {"Q9001": entity("Unseen Island", ("Q23442",), [claim("Q9002")])}),
        ):
            for limit in (12, 32):
                with self.subTest(city=city, limit=limit):
                    cache.clear()
                    calls = []
                    # Attraction claims, image records and the localized redirect are synthetic.
                    facts = {**observed, nation: entity(country, ("Q6256",))}
                    for qid, title in (("Q9003", "First Museum"), ("Q9004", "Second Museum")):
                        facts[qid] = entity(title, ("Q33506",), [claim(nation)], [claim(target)])
                        facts[qid]["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": title + ".jpg"}}}]

                    def handler(request):
                        params = request.url.params
                        calls.append((request.url.host, params["action"]))
                        if request.url.host == f"{language}.wikipedia.org":
                            self.assertEqual(params["titles"], city)
                            self.assertEqual(params["redirects"], "1")
                            article = "東京" if city == "Tokyo" else city
                            return response({"query": {
                                "redirects": [{"from": city, "to": article}] if article != city else [],
                                "pages": [{"title": article, "pageprops": {"wikibase_item": target}}],
                            }})
                        if request.url.host == "commons.wikimedia.org":
                            return response({"query": {"pages": [{"imageinfo": [{
                                "mime": "image/jpeg", "thumburl": "https://thumb.wikimedia.org/Fixture.jpg",
                                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Fixture.jpg",
                                "extmetadata": {"Artist": {"value": "Fixture artist"},
                                                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"}},
                            }]}]}})
                        if params["action"] == "wbsearchentities":
                            title = params["search"]
                            qid = {"First Museum": "Q9003", "Second Museum": "Q9004"}[title]
                            return response({"search": [{"id": qid, "label": title}]})
                        if params["action"] == "wbgetclaims":
                            prop = params["property"]
                            return response({"claims": {prop: facts[params["entity"]]["claims"][prop]}})
                        ids = params["ids"].split("|")
                        if "claims" in params["props"]:
                            self.assertTrue(set(ids) <= {"Q9003", "Q9004"})
                        return response({"entities": {qid: facts[qid] for qid in ids}})

                    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
                        for title, expected_count in (("First Museum", 8), ("Second Museum", 3)):
                            offset = len(calls)
                            sources = AttractionSources(client, "fixture@example.invalid", request_limit=limit,
                                                        destination_first=True)
                            result = sources.photo(f"{city}, {country}", title)
                            self.assertIsNotNone(result, (sources.photo_status, sources.diagnostics, calls))
                            self.assertIsNotNone(result[1], sources.photo_status)
                            self.assertEqual(sources.destination_context.identifier, target)
                            self.assertEqual(sources.destination_context.parents, parents)
                            self.assertEqual(sources.requests, expected_count)
                            self.assertEqual(len(calls) - offset, expected_count)
                            self.assertEqual(sum(stage["calls"] for stage in sources.photo_timings.values()),
                                             expected_count)
                            if offset == 0:
                                self.assertEqual(calls[:5], [
                                    (f"{language}.wikipedia.org", "query"),
                                    ("www.wikidata.org", "wbgetclaims"),
                                    ("www.wikidata.org", "wbgetclaims"),
                                    ("www.wikidata.org", "wbgetentities"),
                                    ("www.wikidata.org", "wbgetclaims"),
                                ])
                                self.assertEqual(calls[5][1], "wbsearchentities")
