"""Tier 5 White-Box Adversarial Python Unit Tests (T5-DATA-01..T5-DATA-08)."""

from __future__ import annotations

from datetime import date
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cricket_scrapers.adapters.cricsheet_common import (
    _extract_season_year,
    aggregate_cricsheet_matches,
)
from cricket_scrapers.adapters.cricsheet_honors import extract_final_winners
from cricket_scrapers.adapters.u19_world_cups import _ingest_pageprops_payload
from cricket_scrapers.adapters.wikidata_bulk import (
    ClubAffiliation,
    GENERIC_VENUE_NAMES,
    build_club_affiliations_from_p54,
    match_venues_to_wikidata_countries,
)
from cricket_scrapers.adapters.wikidata_origins import build_wikidata_sparql
from cricket_scrapers.adapters.wikipedia_caps import resolve_titles_to_qids
from cricket_scrapers.adapters.wikipedia_infobox import (
    _parse_int_cell,
    _parse_pair_cell,
    _resolve_batch_pages,
    build_wikipedia_roster_competition_metas,
    parse_career_totals,
    parse_cricketer_page,
)
from cricket_scrapers.cache import SnapshotCache
from cricket_scrapers.loader import PostgresLoader
from cricket_scrapers.models import (
    InfoboxClubStintRecord,
    InternationalCapRecord,
    PersonRecord,
    PlayerSeasonAggregate,
)
from cricket_scrapers.resolver import ExistingPerson, ResolverIndex


class _FakeCopy:
    def __init__(self, sql: str, bucket: list[tuple[str, list[tuple]]]) -> None:
        self.sql = sql
        self.rows: list[tuple] = []
        self._bucket = bucket

    def write_row(self, row: tuple) -> None:
        self.rows.append(row)

    def __enter__(self) -> "_FakeCopy":
        return self

    def __exit__(self, *args: object) -> None:
        self._bucket.append((self.sql, self.rows))


class _FakeCursor:
    def __init__(self, executed: list[str], copies: list[tuple[str, list[tuple]]]) -> None:
        self.executed = executed
        self.copies = copies
        self.rowcount = 1

    def execute(self, sql: str, params: object = None) -> None:
        self.executed.append(sql)

    def fetchall(self) -> list[tuple]:
        return []

    def copy(self, sql: str) -> _FakeCopy:
        return _FakeCopy(sql, self.copies)

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        pass


class _FakeConn:
    def __init__(self, executed: list[str], copies: list[tuple[str, list[tuple]]]) -> None:
        self.executed = executed
        self.copies = copies
        self.committed = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.executed, self.copies)

    def commit(self) -> None:
        self.committed = True

    def __enter__(self) -> "_FakeConn":
        return self

    def __exit__(self, *args: object) -> None:
        pass


class TestTier5Data01Redirects(unittest.TestCase):
    """T5-DATA-01: Section redirects (tofragment) & cross-QID target redirects."""

    def test_infobox_rejects_tofragment_section_redirects(self) -> None:
        chunk = [
            ("Q47308244", "Austin Waugh"),
            ("Q21872569", "Sadiq Kirmani"),
            ("Q735048", "Steve Waugh"),
        ]
        payload = {
            "query": {
                "redirects": [
                    {"from": "Austin Waugh", "to": "Steve Waugh", "tofragment": "Early and personal life"},
                    {"from": "Sadiq Kirmani", "to": "Syed Kirmani", "tofragment": "Family"},
                ],
                "pages": [
                    {
                        "title": "Steve Waugh",
                        "revisions": [
                            {"timestamp": "2026-01-01T00:00:00Z", "slots": {"main": {"content": "{{Infobox cricketer|name=Steve Waugh}}"}}}
                        ],
                    },
                    {
                        "title": "Syed Kirmani",
                        "revisions": [
                            {"timestamp": "2026-01-01T00:00:00Z", "slots": {"main": {"content": "{{Infobox cricketer|name=Syed Kirmani}}"}}}
                        ],
                    },
                ],
            }
        }
        resolved, miss_cnt, skip_cnt = _resolve_batch_pages(chunk, payload)
        self.assertEqual(miss_cnt, 0)
        self.assertEqual(skip_cnt, 2)
        self.assertEqual([r[0] for r in resolved], ["Q735048"])

    def test_infobox_rejects_cross_qid_target_redirect_but_allows_same_qid_redirect(self) -> None:
        chunk = [
            ("Q15730393", "Shukhtara Rahman"),
            ("Q15730198", "Ayasha Rahman"),
            ("Q999999", "Spelling Alias Player"),
        ]
        payload = {
            "query": {
                "redirects": [
                    {"from": "Shukhtara Rahman", "to": "Ayasha Rahman"},
                    {"from": "Spelling Alias Player", "to": "Canonical Spelling Player"},
                ],
                "pages": [
                    {
                        "title": "Ayasha Rahman",
                        "revisions": [
                            {"timestamp": "2026-01-01T00:00:00Z", "slots": {"main": {"content": "{{Infobox cricketer|name=Ayasha Rahman}}"}}}
                        ],
                    },
                    {
                        "title": "Canonical Spelling Player",
                        "revisions": [
                            {"timestamp": "2026-01-01T00:00:00Z", "slots": {"main": {"content": "{{Infobox cricketer|name=Canonical Spelling Player}}"}}}
                        ],
                    },
                ],
            }
        }
        owners = {
            "Shukhtara Rahman": "Q15730393",
            "Ayasha Rahman": "Q15730198",
            "Spelling Alias Player": "Q999999",
        }
        resolved, miss_cnt, skip_cnt = _resolve_batch_pages(chunk, payload, title_to_owner_qid=owners)
        self.assertEqual(miss_cnt, 0)
        self.assertEqual(skip_cnt, 1)
        self.assertEqual([r[0] for r in resolved], ["Q15730198", "Q999999"])

    def test_u19_pageprops_rejects_tofragment_section_redirect(self) -> None:
        payload = {
            "query": {
                "redirects": [
                    {"from": "Austin Waugh", "to": "Steve Waugh", "tofragment": "Early and personal life"},
                    {"from": "Valid Redirect Player", "to": "Canonical U19 Player"},
                    {"from": "Some Squad Link", "to": "2018 Under-19 Cricket World Cup squads"},
                ],
                "pages": {
                    "1": {"title": "Steve Waugh", "pageprops": {"wikibase_item": "Q735048"}},
                    "2": {"title": "Canonical U19 Player", "pageprops": {"wikibase_item": "Q123456"}},
                    "3": {"title": "2018 Under-19 Cricket World Cup squads", "pageprops": {"wikibase_item": "Q777777"}},
                },
            }
        }
        title_to_qid: dict[str, str] = {}
        _ingest_pageprops_payload(payload, title_to_qid)
        self.assertNotIn("Austin Waugh", title_to_qid)
        self.assertNotIn("Some Squad Link", title_to_qid)
        self.assertEqual(title_to_qid.get("Steve Waugh"), "Q735048")
        self.assertEqual(title_to_qid.get("Valid Redirect Player"), "Q123456")

    def test_wikipedia_caps_rejects_tofragment_section_redirect(self) -> None:
        payload = {
            "query": {
                "redirects": [
                    {"from": "Austin Waugh", "to": "Steve Waugh", "tofragment": "Early and personal life"},
                    {"from": "Clean Redirect", "to": "Steve Waugh"},
                ],
                "pages": [
                    {"title": "Steve Waugh", "pageprops": {"wikibase_item": "Q735048"}},
                ],
            }
        }
        with tempfile.TemporaryDirectory() as td:
            cache = SnapshotCache(td)
            with patch(
                "cricket_scrapers.adapters.wikipedia_caps.post_mediawiki_json_cached",
                return_value=payload,
            ):
                resolved, disambig, local_hits, api_hits = resolve_titles_to_qids(
                    ["Austin Waugh", "Clean Redirect"],
                    cache,
                    local_sitelinks={},
                    client=None,
                    pace_seconds=0.0,
                )
        self.assertNotIn("Austin Waugh", resolved)
        self.assertEqual(resolved.get("Clean Redirect"), "Q735048")
        self.assertEqual(api_hits, 1)
        self.assertEqual(local_hits, 0)
        self.assertEqual(len(disambig), 0)

    def test_non_infobox_redirect_to_team_or_match_article_does_not_overwrite_player_name(self) -> None:
        # T5-DATA-R2: Non-infobox fallback must reject team/club/match articles & surname mismatches
        rejected_cases = [
            ("Q16151146", "j-adlam-q16151146", "J. Adlam", "Rest of England cricket teams"),
            ("Q16153422", "g-e-baker-q16153422", "G. E. Baker", "The Bs"),
            ("Q16199012", "p-girton-q16199012", "P. Girton", "Suffolk county cricket team (1764–1863)"),
            ("Q16224347", "e-hogg-q16224347", "E. Hogg", "Norfolk county cricket team (1764–1875)"),
            ("Q16224610", "j-knill-q16224610", "J. Knill", "Left-Handed v Right-Handed"),
            ("Q16849785", "g-wright-q16849785", "G. Wright", "Surrey county cricket team (pre-1846)"),
            ("Q6712429", "m-balagalla-q6712429", "M. Balagalla", "Kalutara Town Club"),
            ("Q3780345", "f-roques-q3780345", "F. Roques", "Cricket at the 1900 Summer Olympics"),
            ("Q24266498", "l-green-q24266498", "L. Green", "Green (surname)"),
            ("Q6104864", "j-brooks-q6104864", "J. Brooks", "Brooks (surname)"),
            ("Q24266498", "l-green-q24266498", "L. Green", "Green"),
            ("Q999001", "j-smith-q999001", "J. Smith", "Smith (disambiguation)"),
            ("Q999002", "j-smith-q999002", "J. Smith", "John Smith (disambiguation)"),
            ("Q999003", "a-khan-q999003", "A. Khan", "Arjun (given name)"),
        ]
        for qid, slug, existing_name, target_title in rejected_cases:
            res = parse_cricketer_page(
                qid=qid,
                resolved_title=target_title,
                wikitext="'''Example article''' with no cricketer infobox or short description.",
                existing_ctx={"slug": slug, "full_name": existing_name},
            )
            self.assertIsNone(res, f"Expected None for {existing_name} -> {target_title}")

            # Even if a cricketer short description were present, full_name must remain None
            res_with_sd = parse_cricketer_page(
                qid=qid,
                resolved_title=target_title,
                wikitext="{{Short description|English cricketer}}\nExample stub.",
                existing_ctx={"slug": slug, "full_name": existing_name},
            )
            self.assertIsNotNone(res_with_sd)
            assert res_with_sd is not None
            self.assertIsNone(res_with_sd.enrichment.full_name)

        # Valid non-infobox expansions with matching surname token must still succeed
        for qid, slug, existing_name, target_title, expected_name in [
            ("Q100001", "w-h-taylor-q100001", "W. H. Taylor", "Walter H. Taylor", "Walter H. Taylor"),
            ("Q100002", "w-c-nock-q100002", "W. C. Nock", "William Nock", "William Nock"),
        ]:
            ok = parse_cricketer_page(
                qid=qid,
                resolved_title=target_title,
                wikitext="'''Biography stub''' without infobox.",
                existing_ctx={"slug": slug, "full_name": existing_name},
            )
            self.assertIsNotNone(ok, f"Expected valid expansion for {existing_name} -> {target_title}")
            assert ok is not None
            self.assertEqual(ok.enrichment.full_name, expected_name)

        for qid, slug, existing_name, target_title, expected_name in [
            ("Q100003", "james-harrold-q100003", "James Harrold", "Jimmy Harrold", "Jimmy Harrold"),
            ("Q100004", "henry-rawlinson-q100004", "Henry Rawlinson", "Elisha Rawlinson", "Elisha Rawlinson"),
        ]:
            ok_sd = parse_cricketer_page(
                qid=qid,
                resolved_title=target_title,
                wikitext="{{Short description|English cricketer}}\nStub bio.",
                existing_ctx={"slug": slug, "full_name": existing_name},
            )
            self.assertIsNotNone(ok_sd)
            assert ok_sd is not None
            self.assertEqual(ok_sd.enrichment.full_name, expected_name)
            self.assertEqual(ok_sd.enrichment.nationality, "England")


class TestTier5Data02CareerTotalsParsers(unittest.TestCase):
    """T5-DATA-02: Decimal-in-int rejection, slash-less 100s_50s, and cross-field sanity guards."""

    def test_parse_int_cell_rejects_decimals_preserves_dot_thousands(self) -> None:
        self.assertIsNone(_parse_int_cell("30.11"))
        self.assertIsNone(_parse_int_cell("34.88"))
        self.assertIsNone(_parse_int_cell("105.5"))
        self.assertIsNone(_parse_int_cell("19.00"))
        self.assertIsNone(_parse_int_cell("16,72"))
        self.assertIsNone(_parse_int_cell("1.234,56"))
        self.assertEqual(_parse_int_cell("6.055"), 6055)
        self.assertEqual(_parse_int_cell("11.454"), 11454)
        self.assertEqual(_parse_int_cell("1,234"), 1234)
        self.assertEqual(_parse_int_cell("0"), 0)

    def test_parse_pair_cell_100s_50s_rejects_slashless_scores(self) -> None:
        self.assertEqual(_parse_pair_cell("67*", require_slash=True), (None, None))
        self.assertEqual(_parse_pair_cell("122", require_slash=True), (None, None))
        self.assertEqual(_parse_pair_cell("0", require_slash=True), (0, 0))
        self.assertEqual(_parse_pair_cell("2/3", require_slash=True), (2, 3))
        self.assertEqual(_parse_pair_cell("14", require_slash=False), (14, None))
        self.assertEqual(_parse_pair_cell("14/2", require_slash=False), (14, 2))

    def test_parse_career_totals_nulls_mathematically_impossible_hauls_and_milestones(self) -> None:
        # Impossible row: five_for=30 on 9 wkts, ten_for=9 on 9 wkts, 100s_50s="67*" & 50s > runs/50
        bad_params = {
            "column1": "WODI",
            "matches1": "10",
            "runs1": "228",
            "100s_50s1": "67[[not out|*]]",
            "wickets1": "9",
            "five_for1": "30.11",
            "ten_for1": "9",
            "column2": "Test",
            "matches2": "5",
            "runs2": "400",
            "100s_50s2": "6/7",  # 6*100 > 400 -> hundreds nulled; 7*50=350 <= 400 and 7 <= 10 -> fifties kept
            "wickets2": "12",
            "five_for2": "3",  # 3*5 = 15 > 12 -> five_w nulled
            "ten_for2": "2",  # 2*10 = 20 > 12 -> ten_w nulled
            "column3": "FC",
            "matches3": "3",
            "runs3": "600",
            "100s_50s3": "4/4",  # 4+4=8 > 3*2=6 -> both nulled
        }
        recs, has_w = parse_career_totals("Q123", bad_params, "https://en.wikipedia.org/wiki/Test", None)
        self.assertTrue(has_w)
        self.assertEqual(len(recs), 3)
        r1, r2, r3 = recs
        self.assertIsNone(r1.hundreds)
        self.assertIsNone(r1.fifties)
        self.assertIsNone(r1.five_wickets)
        self.assertIsNone(r1.ten_wickets)

        self.assertIsNone(r2.hundreds)
        self.assertEqual(r2.fifties, 7)
        self.assertIsNone(r2.five_wickets)
        self.assertIsNone(r2.ten_wickets)

        self.assertIsNone(r3.hundreds)
        self.assertIsNone(r3.fifties)

        # Valid Don Bradman Test career preserved 100%
        bradman = {
            "column1": "Test",
            "matches1": "52",
            "runs1": "6,996",
            "bat_avg1": "99.94",
            "100s_50s1": "29/13",
            "top_score1": "334",
            "wickets1": "2",
            "five_for1": "0",
            "ten_for1": "0",
        }
        brecs, _ = parse_career_totals("Q313591", bradman, "https://en.wikipedia.org/wiki/Don_Bradman", None)
        self.assertEqual(len(brecs), 1)
        self.assertEqual(brecs[0].runs, 6996)
        self.assertEqual(brecs[0].hundreds, 29)
        self.assertEqual(brecs[0].fifties, 13)

    def test_parse_int_pair_comma_decimals_and_ten_wickets_pigeonhole_guard(self) -> None:
        # T5-DATA-R3: comma-thousands + decimal float rejection & _parse_pair_cell comma preservation
        self.assertIsNone(_parse_int_cell("1,234.56"))
        self.assertEqual(_parse_int_cell("1,234"), 1234)
        self.assertEqual(_parse_int_cell("6.055"), 6055)
        self.assertIsNone(_parse_int_cell("1.234,56"))
        self.assertIsNone(_parse_int_cell("1,2"))

        self.assertEqual(_parse_pair_cell("1,234/5", require_slash=True), (1234, 5))
        self.assertEqual(_parse_pair_cell("1,2/3,4", require_slash=True), (None, None))
        self.assertEqual(_parse_pair_cell("1,2/3,4", require_slash=False), (None, None))

        # Pigeonhole guard: ten_wickets > five_wickets (when five_wickets is not None) is impossible
        params = {
            "column1": "LA",
            "matches1": "74",
            "wickets1": "33",
            "five_for1": "0",
            "ten_for1": "1",
            "column2": "Test",
            "matches2": "20",
            "wickets2": "60",
            "five_for2": "2",
            "ten_for2": "3",
            "column3": "FC",
            "matches3": "20",
            "wickets3": "60",
            "five_for3": "2",
            "ten_for3": "2",
            "column4": "ODI",
            "matches4": "20",
            "wickets4": "60",
            "five_for4": "",
            "ten_for4": "1",
        }
        recs, _ = parse_career_totals("Q999", params, "https://en.wikipedia.org/wiki/Pigeonhole", None)
        by_fmt = {r.format: r for r in recs}
        self.assertEqual(by_fmt["list_a"].five_wickets, 0)
        self.assertIsNone(by_fmt["list_a"].ten_wickets)
        self.assertEqual(by_fmt["test"].five_wickets, 2)
        self.assertIsNone(by_fmt["test"].ten_wickets)
        self.assertEqual(by_fmt["first_class"].five_wickets, 2)
        self.assertEqual(by_fmt["first_class"].ten_wickets, 2)
        self.assertIsNone(by_fmt["odi"].five_wickets)
        self.assertEqual(by_fmt["odi"].ten_wickets, 1)


class TestTier5Data03FormatAndLoader(unittest.TestCase):
    """T5-DATA-03, T5-DATA-04, T5-DATA-05: Format parity, ID validation, NaN clamp, blank names."""

    def test_ireland_interpro_cup_p54_and_wikipedia_meta_format_is_list_a(self) -> None:
        _, p54_metas, _ = build_club_affiliations_from_p54(
            {"Q1001": [("Q16958650", "Leinster Lightning")]}
        )
        interpro_p54 = [m for m in p54_metas if m.competition_slug == "ireland-inter-provincial-cup"]
        self.assertEqual(len(interpro_p54), 1)
        self.assertEqual(interpro_p54[0].format, "list_a")
        self.assertEqual(interpro_p54[0].gender, "men")

        wiki_metas = build_wikipedia_roster_competition_metas(
            [
                InfoboxClubStintRecord(
                    wikidata_qid="Q1001",
                    team_slug="leinster-lightning",
                    team_name="Leinster Lightning",
                    team_type="domestic_state",
                    country="Ireland",
                    competition_slug="ireland-inter-provincial-cup",
                    start_year=2018,
                    source_url="https://en.wikipedia.org/wiki/Example",
                )
            ]
        )
        self.assertEqual(len(wiki_metas), 1)
        self.assertEqual(wiki_metas[0].format, "list_a")

    def test_loader_apply_club_affiliations_and_upsert_player_seasons_enforce_competition_format(self) -> None:
        executed: list[str] = []
        copies: list[tuple[str, list[tuple]]] = []
        loader = PostgresLoader("postgresql://unused")

        with patch.object(loader, "_connect", return_value=_FakeConn(executed, copies)):
            loader.apply_club_affiliations(
                [
                    ClubAffiliation(
                        cricinfo_id=None,
                        team_slug="leinster-lightning",
                        team_name="Leinster Lightning",
                        team_type="domestic_state",
                        country="Ireland",
                        competition_slug="ireland-inter-provincial-cup",
                        wikidata_qid="Q1001",
                    )
                ],
                [],
            )
            loader.upsert_player_seasons(
                [
                    PlayerSeasonAggregate(
                        cricsheet_id="12345678",
                        player_name="Test Player",
                        competition_slug="ireland-inter-provincial-cup",
                        team_slug="leinster-lightning",
                        team_name="Leinster Lightning",
                        team_type="domestic_state",
                        team_country="Ireland",
                        season_label="2024",
                        season_start_year=2024,
                        format="first_class",  # intentionally wrong incoming format
                        matches=1,
                        source_id="cricsheet",
                    )
                ]
            )

        aff_sql = next(s for s in executed if "WITH resolved_aff AS" in s)
        self.assertIn("DO UPDATE SET", aff_sql)
        self.assertIn("format = EXCLUDED.format", aff_sql)
        self.assertIn("WHERE player_seasons.format IS DISTINCT FROM EXCLUDED.format", aff_sql)

        ps_sql = next(s for s in executed if "INSERT INTO player_seasons" in s and "_stg_player_seasons" in s)
        self.assertIn("s.season_label, s.season_start_year, c.format, s.matches", ps_sql)
        self.assertIn("format = EXCLUDED.format", ps_sql)

    def test_person_record_and_loader_reject_invalid_cricsheet_hex_and_wikidata_qid(self) -> None:
        bad = PersonRecord(
            full_name="Test Bad IDs",
            source_id="wikidata",
            cricsheet_id="NOT_A_HEX",
            external_ids={"wikidata": "BAD_QID", "cricinfo_key": "12345"},
            extra_external_ids=[("cricsheet", "zzzzzzzz"), ("wikidata", "Q0"), ("wikidata", "Q12345")],
        )
        ext = bad.iter_external_ids()
        self.assertEqual(ext, [("cricinfo_key", "12345"), ("wikidata", "Q12345")])

        executed: list[str] = []
        copies: list[tuple[str, list[tuple]]] = []
        loader = PostgresLoader("postgresql://unused")
        with patch.object(loader, "_connect", return_value=_FakeConn(executed, copies)):
            loader.upsert_people([bad])

        ext_copy = next(rows for sql, rows in copies if "_stg_person_ext_ids" in sql)
        staged_pairs = {(row[1], row[2]) for row in ext_copy}
        self.assertIn(("cricinfo_key", "12345"), staged_pairs)
        self.assertIn(("wikidata", "Q12345"), staged_pairs)
        self.assertNotIn(("cricsheet", "not_a_hex"), staged_pairs)
        self.assertNotIn(("wikidata", "BAD_QID"), staged_pairs)

        ext_insert_sql = next(s for s in executed if "INSERT INTO person_external_ids" in s)
        self.assertIn("s.external_id !~ '^[0-9a-f]{8}$'", ext_insert_sql)
        self.assertIn("s.external_id !~ '^Q[1-9][0-9]*$'", ext_insert_sql)

    def test_loader_clamp_numeric_rejects_nan_inf_negative_and_overflow(self) -> None:
        self.assertIsNone(PostgresLoader._clamp_numeric(float("nan"), 99999.99))
        self.assertIsNone(PostgresLoader._clamp_numeric(float("inf"), 99999.99))
        self.assertIsNone(PostgresLoader._clamp_numeric(float("-inf"), 99999.99))
        self.assertIsNone(PostgresLoader._clamp_numeric(-0.01, 99999.99))
        self.assertIsNone(PostgresLoader._clamp_numeric(100000.0, 99999.99))
        self.assertEqual(PostgresLoader._clamp_numeric(0.0, 99999.99), 0.0)
        self.assertEqual(PostgresLoader._clamp_numeric(99999.99, 99999.99), 99999.99)

    def test_resolver_rejects_blank_and_punctuation_only_new_person_names(self) -> None:
        idx = ResolverIndex([])
        for raw_name, qid in [("", "Q900001"), ("   ", "Q900002"), ("---", "Q900003")]:
            rec = PersonRecord(full_name=raw_name, source_id="wikidata", external_ids={"wikidata": qid})
            dec = idx.resolve_one(rec)
            self.assertEqual(dec.action, "queue_review")
            self.assertEqual(dec.reason, "invalid_blank_name")

        batch_res = idx.resolve_batch(
            [
                PersonRecord(full_name="   ", source_id="wikidata", external_ids={"wikidata": "Q900004"}),
                PersonRecord(full_name="---", source_id="wikidata", external_ids={"wikidata": "Q900005"}),
            ]
        )
        self.assertEqual(len(batch_res.inserts), 0)
        self.assertEqual(len(batch_res.queue_items), 2)
        self.assertTrue(all(q.reason == "invalid_blank_name" for q in batch_res.queue_items))

    def test_loader_apply_venue_countries_and_upsert_cap_honors_boundaries(self) -> None:
        executed: list[str] = []
        copies: list[tuple[str, list[tuple]]] = []
        loader = PostgresLoader("postgresql://unused")

        with patch.object(loader, "_connect", return_value=_FakeConn(executed, copies)):
            # Blank slug / blank country skipped -> 0 DB calls
            self.assertEqual(loader.apply_venue_countries({"": ("England", "London"), "lords": ("", "London")}), 0)
            self.assertEqual(len(executed), 0)

            loader.apply_venue_countries({"lords-london": ("England", "London")})
            v_sql = next(s for s in executed if "UPDATE venues v" in s)
            self.assertIn("v.country IS DISTINCT FROM s.country", v_sql)

            # Cap honors: cap_number <= 0 skipped; debut_year 1876 & 2028 nulled
            loader.upsert_cap_honors(
                [
                    InternationalCapRecord(
                        wikidata_qid="Q100",
                        honor_type="test_cap",
                        team_or_nation="England",
                        gender="men",
                        cap_number=0,
                        debut_year=1990,
                    ),
                    InternationalCapRecord(
                        wikidata_qid="Q101",
                        honor_type="test_cap",
                        team_or_nation="England",
                        gender="men",
                        cap_number=1,
                        debut_year=1876,
                    ),
                    InternationalCapRecord(
                        wikidata_qid="Q102",
                        honor_type="test_cap",
                        team_or_nation="England",
                        gender="men",
                        cap_number=2,
                        debut_year=2028,
                    ),
                    InternationalCapRecord(
                        wikidata_qid="Q103",
                        honor_type="test_cap",
                        team_or_nation="England",
                        gender="men",
                        cap_number=3,
                        debut_year=1877,
                    ),
                ]
            )
            cap_rows = next(rows for sql, rows in copies if "_stg_caps" in sql)
            by_q = {r[0]: r for r in cap_rows}
            self.assertNotIn("Q100", by_q)
            self.assertIsNone(by_q["Q101"][7])
            self.assertIsNone(by_q["Q102"][7])
            self.assertEqual(by_q["Q103"][7], 1877)


class TestTier5Data07And08AdversarialBoundaries(unittest.TestCase):
    """T5-DATA-07 & T5-DATA-08: Venues, SPARQL injection, season year, resolver/cache/cricsheet boundaries."""

    def test_venue_matching_generic_denylist_diacritics_punctuation_and_tie_rejection(self) -> None:
        self.assertIn("memorial ground", GENERIC_VENUE_NAMES)
        self.assertIn("station road", GENERIC_VENUE_NAMES)

        db_venues = [
            {"slug": "memorial-ground", "name": "Memorial Ground", "city": None, "cricinfo_venue_id": None},
            {"slug": "station-road", "name": "Station Road", "city": None, "cricinfo_venue_id": None},
            {"slug": "malmo-cg", "name": "Malmo Cricket Ground, Malmo", "city": "Malmo", "cricinfo_venue_id": None},
            {"slug": "lords", "name": "Lord's Cricket Ground, London", "city": "London", "cricinfo_venue_id": None},
            {"slug": "conflict-p3572", "name": "Conflict Unique Arena", "city": None, "cricinfo_venue_id": "99999"},
            {"slug": "tie-ground-city", "name": "Twin Oval, Springfield", "city": "Springfield", "cricinfo_venue_id": None},
            {"slug": "singapore-loc", "name": "Kallang Cricket Ground", "city": None, "cricinfo_venue_id": "88888"},
        ]
        bindings = [
            {"groundLabel": {"value": "Memorial Ground"}, "countryLabel": {"value": "England"}},
            {"groundLabel": {"value": "Station Road"}, "countryLabel": {"value": "England"}},
            {"groundLabel": {"value": "Malmö Cricket Ground"}, "locLabel": {"value": "Malmö"}, "countryLabel": {"value": "Sweden"}},
            {"groundLabel": {"value": "Lord’s Cricket Ground"}, "locLabel": {"value": "London"}, "countryLabel": {"value": "England"}},
            {"cid": {"value": "99999"}, "groundLabel": {"value": "Conflict Unique Arena"}, "countryLabel": {"value": "India"}},
            {"cid": {"value": "99999"}, "groundLabel": {"value": "Conflict Unique Arena"}, "countryLabel": {"value": "Australia"}},
            {"groundLabel": {"value": "Twin Oval"}, "locLabel": {"value": "Springfield"}, "countryLabel": {"value": "Australia"}},
            {"groundLabel": {"value": "Twin Oval"}, "locLabel": {"value": "Springfield"}, "countryLabel": {"value": "United States"}},
            {"cid": {"value": "88888"}, "groundLabel": {"value": "Kallang Cricket Ground"}, "locLabel": {"value": "Singapore"}, "countryLabel": {"value": "Singapore"}},
        ]
        updates = match_venues_to_wikidata_countries(db_venues, bindings)
        self.assertNotIn("memorial-ground", updates)
        self.assertNotIn("station-road", updates)
        self.assertEqual(updates.get("malmo-cg"), ("Sweden", None))  # existing city preserved as None update
        self.assertEqual(updates.get("lords"), ("England", None))
        self.assertNotIn("conflict-p3572", updates)  # conflicting P3572 must NOT fall through
        self.assertNotIn("tie-ground-city", updates)  # multi-country tie rejected
        self.assertEqual(updates.get("singapore-loc"), ("Singapore", None))  # loc == country suppressed

    def test_sparql_injection_guard_and_extract_season_year_safety(self) -> None:
        sparql = build_wikidata_sparql(["Q123 } UNION { ?a ?b ?c", "q42", "Q0", "bad", "Q999"])
        self.assertIn("wd:Q42", sparql)
        self.assertIn("wd:Q999", sparql)
        self.assertNotIn("UNION", sparql)
        self.assertNotIn("Q123", sparql)
        self.assertNotIn("Q0", sparql)

        self.assertEqual(_extract_season_year("bad", ["not-a-date"]), 2024)
        self.assertEqual(_extract_season_year("bad", ["2019-07-14"]), 2019)
        self.assertEqual(_extract_season_year("2023/24", ["2024-01-01"]), 2023)

    def test_resolver_boundary_paths_self_conflict_twins_era_and_slug_suffixes(self) -> None:
        # 1. Step 0a merging two records with same cricsheet hex but conflicting QIDs -> Guard 0
        idx = ResolverIndex([])
        r1 = PersonRecord(full_name="Test Player", source_id="wikidata", cricsheet_id="abcdef12", external_ids={"wikidata": "Q111"})
        r2 = PersonRecord(full_name="Test Player", source_id="wikidata", cricsheet_id="abcdef12", external_ids={"wikidata": "Q222"})
        res_conflict = idx.resolve_batch([r1, r2])
        self.assertEqual(len(res_conflict.inserts), 0)
        self.assertEqual(len(res_conflict.queue_items), 1)
        self.assertEqual(res_conflict.queue_items[0].reason, "conflicting_self_anchors")

        # 2. Twin / same-name + same-DOB two-candidate DB pool -> queue_review
        twin_a = ExistingPerson(
            person_id="pid-a",
            full_name="John Smith",
            normalized_name="john smith",
            birth_date=date(1990, 5, 1),
            birth_year=1990,
            nationality="England",
            gender="men",
            slug="john-smith-1",
        )
        twin_b = ExistingPerson(
            person_id="pid-b",
            full_name="John Smith",
            normalized_name="john smith",
            birth_date=date(1990, 5, 1),
            birth_year=1990,
            nationality="England",
            gender="men",
            slug="john-smith-2",
        )
        idx_twins = ResolverIndex([twin_a, twin_b])
        dec_twin = idx_twins.resolve_one(
            PersonRecord(full_name="John Smith", source_id="wikidata", birth_date=date(1990, 5, 1))
        )
        self.assertEqual(dec_twin.action, "queue_review")

        # 3. Step 3 birth_year +/- 1 boundary (diff=1 matches, diff=2 queues)
        cand = ExistingPerson(
            person_id="pid-c",
            full_name="Alex Brown",
            normalized_name="alex brown",
            birth_date=None,
            birth_year=1995,
            nationality="Australia",
            gender="men",
            team_seasons={("nsw", 2018)},
            slug="alex-brown",
        )
        idx_step3 = ResolverIndex([cand])
        self.assertEqual(
            idx_step3.resolve_one(
                PersonRecord(full_name="Alex Brown", source_id="wikidata", birth_year=1996),
                incoming_team_seasons={("nsw", 2018)},
            ).action,
            "matched",
        )
        self.assertEqual(
            idx_step3.resolve_one(
                PersonRecord(full_name="Alex Brown", source_id="wikidata", birth_year=1997),
                incoming_team_seasons={("nsw", 2018)},
            ).action,
            "queue_review",
        )

        # 4. Era guard boundary (age_at_debut = 9 / 66 distinct, 10 / 65 ambiguous)
        era_cand = ExistingPerson(
            person_id="pid-era",
            full_name="Sam Jones",
            normalized_name="sam jones",
            birth_date=None,
            birth_year=None,
            nationality="England",
            gender="men",
            first_season_year=2000,
            slug="sam-jones",
        )
        idx_era = ResolverIndex([era_cand])
        self.assertEqual(
            idx_era.resolve_one(PersonRecord(full_name="Sam Jones", source_id="wikidata", birth_date=date(1991, 1, 1), external_ids={"wikidata": "Q501"})).action,
            "create_new",  # age 9 < 10 -> provably distinct
        )
        self.assertEqual(
            idx_era.resolve_one(PersonRecord(full_name="Sam Jones", source_id="wikidata", birth_date=date(1990, 1, 1), external_ids={"wikidata": "Q502"})).action,
            "queue_review",  # age 10 -> plausible
        )
        self.assertEqual(
            idx_era.resolve_one(PersonRecord(full_name="Sam Jones", source_id="wikidata", birth_date=date(1935, 1, 1), external_ids={"wikidata": "Q503"})).action,
            "queue_review",  # age 65 -> plausible
        )
        self.assertEqual(
            idx_era.resolve_one(PersonRecord(full_name="Sam Jones", source_id="wikidata", birth_date=date(1934, 1, 1), external_ids={"wikidata": "Q504"})).action,
            "create_new",  # age 66 > 65 -> provably distinct
        )

        # 5. Slug suffix allocation (-2, -3)
        used = ExistingPerson(
            person_id="pid-s1",
            full_name="Unique Name",
            normalized_name="unique name",
            birth_date=None,
            birth_year=None,
            nationality="India",
            gender="men",
            slug="unique-name-q888",
        )
        used2 = ExistingPerson(
            person_id="pid-s2",
            full_name="Unique Name",
            normalized_name="unique name",
            birth_date=None,
            birth_year=None,
            nationality="India",
            gender="men",
            slug="unique-name-q888-2",
        )
        idx_slug = ResolverIndex([used, used2])
        slug3 = idx_slug._allocate_slug(
            PersonRecord(full_name="Unique Name", source_id="wikidata", external_ids={"wikidata": "Q888"})
        )
        self.assertEqual(slug3, "unique-name-q888-3")

    def test_snapshot_cache_detects_bit_flip_and_malformed_meta(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = SnapshotCache(td)
            url = "https://example.org/payload.json"
            payload = b'{"ok": true}'
            cache.put(url, payload, suffix=".json")
            self.assertEqual(cache.get(url, suffix=".json"), payload)

            # Flip 1 byte in data file -> SHA-256 mismatch -> returns None
            dpath = cache.data_path(url, suffix=".json")
            corrupted = bytearray(dpath.read_bytes())
            corrupted[0] ^= 0x01
            dpath.write_bytes(bytes(corrupted))
            self.assertIsNone(cache.get(url, suffix=".json"))

            # Restore payload, corrupt .meta.json -> returns None
            dpath.write_bytes(payload)
            cache.meta_path(url).write_text("{not valid json", encoding="utf-8")
            self.assertIsNone(cache.get(url, suffix=".json"))

    def test_cricsheet_common_and_honors_adversarial_edge_cases(self) -> None:
        # Build synthetic 2-innings match testing: super_over exclusion, non_boundary all-run 4s/6s,
        # retired hurt vs retired out, sub fielder catch exclusion, shared PoM, split-bowler non-maiden,
        # and 10-wicket match haul.
        reg = {
            "Bat1": "aaaa1111",
            "Bat2": "aaaa2222",
            "Bowl1": "bbbb1111",
            "Bowl2": "bbbb2222",
            "SubF": "cccc1111",
        }

        def _delivery(batter: str, bowler: str, runs_b: int = 0, non_boundary: bool = False, wicket: dict | None = None) -> dict:
            d: dict = {
                "batter": batter,
                "bowler": bowler,
                "non_striker": "Bat2" if batter == "Bat1" else "Bat1",
                "runs": {"batter": runs_b, "extras": 0, "total": runs_b},
            }
            if non_boundary:
                d["runs"]["non_boundary"] = True
            if wicket:
                d["wickets"] = [wicket]
            return d

        # 5 wickets by Bowl1 in inns 1 + 5 wickets in inns 2 = 10-wicket match haul
        inns1_wickets = [
            _delivery("Bat1", "Bowl1", wicket={"kind": "bowled", "player_out": "Bat1"}),
            _delivery("Bat1", "Bowl1", wicket={"kind": "lbw", "player_out": "Bat1"}),
            _delivery("Bat1", "Bowl1", wicket={"kind": "caught", "player_out": "Bat1", "fielders": [{"name": "SubF", "substitute": True}]}),
            _delivery("Bat1", "Bowl1", wicket={"kind": "bowled", "player_out": "Bat1"}),
            _delivery("Bat1", "Bowl1", wicket={"kind": "bowled", "player_out": "Bat1"}),
            _delivery("Bat2", "Bowl1", runs_b=4, non_boundary=True),  # all-run 4 must NOT count as four
        ]
        # Split-bowler 0-run over (3 balls Bowl1 + 3 balls Bowl2) -> neither gets a maiden
        split_over = [
            _delivery("Bat2", "Bowl1", 0),
            _delivery("Bat2", "Bowl1", 0),
            _delivery("Bat2", "Bowl1", 0),
            _delivery("Bat2", "Bowl2", 0),
            _delivery("Bat2", "Bowl2", 0),
            _delivery("Bat2", "Bowl2", 0),
        ]
        # Retired hurt (not out) vs retired out (out)
        ret_over = [
            _delivery("Bat2", "Bowl2", wicket={"kind": "retired hurt", "player_out": "Bat2"}),
            _delivery("Bat1", "Bowl2", wicket={"kind": "retired out", "player_out": "Bat1"}),
        ]
        inns2_wickets = [
            _delivery("Bat1", "Bowl1", wicket={"kind": "bowled", "player_out": "Bat1"})
            for _ in range(5)
        ] + [_delivery("Bat2", "Bowl1", 0)]

        match = {
            "info": {
                "season": "2024",
                "dates": ["2024-06-01"],
                "teams": ["Alpha", "Beta"],
                "players": {"Alpha": ["Bat1", "Bat2"], "Beta": ["Bowl1", "Bowl2", "SubF"]},
                "registry": {"people": reg},
                "player_of_match": ["Bat1", "Bowl1"],
                "balls_per_over": 6,
            },
            "innings": [
                {"team": "Alpha", "overs": [{"over": 0, "deliveries": inns1_wickets}, {"over": 1, "deliveries": split_over}, {"over": 2, "deliveries": ret_over}]},
                {"team": "Alpha", "overs": [{"over": 0, "deliveries": inns2_wickets}]},
                {"team": "Alpha", "super_over": True, "overs": [{"over": 0, "deliveries": [_delivery("Bat2", "Bowl1", 6)]}]},
            ],
        }
        _, seasons = aggregate_cricsheet_matches(
            [match],
            competition_slug="test-comp",
            competition_name="Test Comp",
            short_name="TC",
            cricket_format="first_class",
            gender="men",
            tier_level=2,
            country="Global",
            governing_body="ICC",
            team_type="domestic_state",
            source_url="https://cricsheet.org",
        )
        by_hex = {s.cricsheet_id: s for s in seasons}
        self.assertEqual(by_hex["aaaa2222"].runs, 4)  # super_over 6 excluded!
        self.assertEqual(by_hex["aaaa2222"].advanced_stats["fours"], 0)  # non_boundary 4 excluded!
        self.assertEqual(by_hex["aaaa2222"].advanced_stats["not_outs"], 2)  # retired hurt (inns 1) + unbeaten (inns 2)
        self.assertEqual(by_hex["aaaa1111"].advanced_stats["not_outs"], 0)  # retired out (inns 1) + bowled (inns 2)
        self.assertEqual(by_hex["cccc1111"].catches, 0)  # substitute fielder catch excluded
        self.assertEqual(by_hex["bbbb1111"].wickets, 10)
        self.assertEqual(by_hex["bbbb1111"].advanced_stats["ten_wickets"], 1)
        self.assertEqual(by_hex["bbbb1111"].advanced_stats["maidens"], 1)  # 1 from inns2 6-ball 0-run over; split over NOT counted
        self.assertEqual(by_hex["bbbb2222"].advanced_stats["maidens"], 0)
        self.assertEqual(by_hex["aaaa1111"].advanced_stats["player_of_match"], 1)
        self.assertEqual(by_hex["bbbb1111"].advanced_stats["player_of_match"], 1)

        # The Hundred 5-ball over overs calculation
        hnd_match = {
            "info": {
                "season": "2024",
                "dates": ["2024-08-01"],
                "teams": ["Alpha", "Beta"],
                "players": {"Alpha": ["Bat1"], "Beta": ["Bowl1"]},
                "registry": {"people": reg},
                "balls_per_over": 5,
            },
            "innings": [
                {"team": "Alpha", "overs": [{"over": 0, "deliveries": [_delivery("Bat1", "Bowl1", 0) for _ in range(5)]}]},
            ],
        }
        _, hnd_seasons = aggregate_cricsheet_matches(
            [hnd_match],
            competition_slug="the-hundred",
            competition_name="The Hundred",
            short_name="HND",
            cricket_format="franchise_t20",
            gender="men",
            tier_level=1,
            country="England",
            governing_body="ECB",
            team_type="franchise",
            source_url="https://cricsheet.org",
        )
        hnd_bowl = next(s for s in hnd_seasons if s.cricsheet_id == "bbbb1111")
        self.assertEqual(hnd_bowl.advanced_stats["balls_per_over"], 5)
        self.assertEqual(hnd_bowl.overs_bowled, 1.0)

        # cricsheet_honors: draw / no result / shared tie / semi-final -> 0 honors; tie + eliminator / bowl_out -> winner
        base_players = {"A": ["Bat1"], "B": ["Bowl1"]}
        non_decisive = [
            {"info": {"dates": ["2024-05-01"], "season": "2024", "event": {"stage": "Final"}, "outcome": {"result": "draw"}, "players": base_players, "registry": {"people": reg}}},
            {"info": {"dates": ["2024-05-02"], "season": "2024", "event": {"stage": "Final"}, "outcome": {"result": "no result"}, "players": base_players, "registry": {"people": reg}}},
            {"info": {"dates": ["2024-05-03"], "season": "2024", "event": {"stage": "Final"}, "outcome": {"result": "tie"}, "players": base_players, "registry": {"people": reg}}},
            {"info": {"dates": ["2024-05-04"], "season": "2024", "event": {"stage": "Semi Final"}, "outcome": {"winner": "A"}, "players": base_players, "registry": {"people": reg}}},
        ]
        self.assertEqual(extract_final_winners(non_decisive, "franchise_title", "Cup"), [])

        decisive_ties = [
            {"info": {"dates": ["2023-05-01"], "season": "2023", "event": {"stage": "Final"}, "outcome": {"result": "tie", "eliminator": "A"}, "players": base_players, "registry": {"people": reg}}},
            {"info": {"dates": ["2024-05-01"], "season": "2024", "event": {"stage": "Grand Final"}, "outcome": {"result": "tie", "bowl_out": "B"}, "players": base_players, "registry": {"people": reg}}},
        ]
        honors = extract_final_winners(decisive_ties, "franchise_title", "Cup")
        self.assertEqual(len(honors), 2)
        self.assertEqual({(h.cricsheet_id, h.team_or_nation) for h in honors}, {("aaaa1111", "A"), ("bbbb1111", "B")})


if __name__ == "__main__":
    unittest.main()
