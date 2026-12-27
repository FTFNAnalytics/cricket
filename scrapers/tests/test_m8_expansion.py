"""Unit tests for Milestone M8 (F15 open expansion & pre-existing hygiene carry-overs)."""

from __future__ import annotations

from datetime import date
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cricket_scrapers.adapters import (
    u19_world_cups,
    wikidata_bulk,
    wikipedia_lists,
    wikipedia_multilingual,
    wikipedia_prose_teams,
)
from cricket_scrapers.cache import SnapshotCache
from cricket_scrapers.loader import PostgresLoader


class TestWikipediaProseTeamsGuards(unittest.TestCase):
    def test_blocks_tofragment_owner_pageprops_team_and_squad_redirects(self) -> None:
        targets = [
            {"qid": "Q129414887", "title": "Samit Dravid", "full_name": "Samit Dravid", "gender": "men", "nationality": "India", "birth_year": 2005},
            {"qid": "Q24266608", "title": "H. Sutcliffe", "full_name": "H. Sutcliffe", "gender": "men", "nationality": "England", "birth_year": None},
            {"qid": "Q25171882", "title": "John Harris", "full_name": "John Harris", "gender": "men", "nationality": "New Zealand", "birth_year": 1825},
            {"qid": "Q4665424", "title": "Abdul Jabbar", "full_name": "Abdul Jabbar", "gender": "men", "nationality": "Pakistan", "birth_year": None},
            {"qid": "Q61727007", "title": "Bernard Elgood", "full_name": "Bernard Elgood", "gender": "men", "nationality": "England", "birth_year": 1922},
        ]
        fake_payload = {
            "query": {
                "normalized": [],
                "redirects": [
                    {"from": "Samit Dravid", "to": "Rahul Dravid", "tofragment": "Family"},
                    {"from": "H. Sutcliffe", "to": "Herbert Sutcliffe"},
                    {"from": "John Harris", "to": "John Hyde Harris"},
                    {"from": "Abdul Jabbar", "to": "Kalat cricket team"},
                    {"from": "Bernard Elgood", "to": "Bruno Elgood"},
                ],
                "pages": [
                    {
                        "title": "Rahul Dravid",
                        "pageprops": {"wikibase_item": "Q470772"},
                        "revisions": [{"slots": {"main": {"content": "Rahul Dravid played for [[Canterbury cricket team|Canterbury]] in 2024."}}}],
                        "categories": [{"title": "Category:Indian cricketers"}],
                    },
                    {
                        "title": "Herbert Sutcliffe",
                        "revisions": [{"slots": {"main": {"content": "Herbert Sutcliffe played for [[Marylebone Cricket Club]] in 1920."}}}],
                        "categories": [{"title": "Category:English cricketers"}],
                    },
                    {
                        "title": "John Hyde Harris",
                        "pageprops": {"wikibase_item": "Q16065622"},
                        "revisions": [{"slots": {"main": {"content": "John Hyde Harris played for [[Otago cricket team|Otago]] in 1886."}}}],
                        "categories": [{"title": "Category:New Zealand cricketers"}],
                    },
                    {
                        "title": "Kalat cricket team",
                        "revisions": [{"slots": {"main": {"content": "Kalat played against [[National Bank of Pakistan cricket team]] in 1969."}}}],
                        "categories": [{"title": "Category:Pakistani cricket teams"}],
                    },
                    {
                        "title": "Bruno Elgood",
                        "pageprops": {"wikibase_item": "Q61727007"},
                        "revisions": [{"slots": {"main": {"content": "Bernard Elgood (1922–1997) played for [[Cambridge University Cricket Club]] in 1948."}}}],
                        "categories": [{"title": "Category:English cricketers"}],
                    },
                ],
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikipedia_prose_teams, "post_mediawiki_json_cached", return_value=fake_payload):
                res = wikipedia_prose_teams.run(
                    cache,
                    targets,
                    title_to_owner_qid={"Herbert Sutcliffe": "Q95847", "Rahul Dravid": "Q470772"},
                )
        self.assertEqual(res.redirects_to_lists_skipped, 4)
        self.assertEqual(res.pages_fetched, 1)
        self.assertEqual([s.wikidata_qid for s in res.player_seasons], ["Q61727007"])
        self.assertEqual(res.player_seasons[0].season_start_year, 1948)

    def test_rejects_death_year_as_career_season(self) -> None:
        wt_after = "'''Bernard Elgood''' (10 March 1922 – 10 July 1997) was an English cricketer who played for [[Services cricket team|Services]] during his career until 1998."
        comp_metas: dict = {}
        _, stints_after = wikipedia_prose_teams.parse_prose_page(
            "Q61727007",
            "Bruno Elgood",
            wt_after,
            ["Category:English cricketers"],
            player_name="Bernard Elgood",
            gender="men",
            existing_nationality="England",
            birth_year=1922,
            known_school_slug_by_name={},
            comp_metas=comp_metas,
        )
        self.assertEqual(stints_after, [])
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("died in 1997", birth_year=1922, death_year=1997))
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("in 1998", birth_year=1922, death_year=1997))
        self.assertEqual(wikipedia_prose_teams._extract_first_career_year("played in 1997", birth_year=1922, death_year=1997), 1997)
        self.assertEqual(wikipedia_prose_teams._extract_first_career_year("in 1948 and died 1997", birth_year=1922, death_year=1997), 1948)

    def test_m8_iter2_lead_lifespan_pre_year_and_tour_redirect_guards(self) -> None:
        self.assertIsNone(
            wikipedia_prose_teams._extract_death_year_from_lead(
                "'''Living Player''' (born 15 May 1965) is a cricketer who played for Foo (1985–1990) and Bar (1991–2002)."
            )
        )
        self.assertIsNone(
            wikipedia_prose_teams._extract_death_year_from_lead(
                "'''Modern Player''' (born 1970) coached the Under-19 side (2010–2015) after playing first-class cricket in 1995."
            )
        )
        self.assertEqual(
            wikipedia_prose_teams._extract_death_year_from_lead("'''Old Player''' (1713 – 1785) played for Kent in 1734."),
            1785,
        )
        self.assertEqual(
            wikipedia_prose_teams._extract_death_year_from_lead("'''Dotted''' (10 March 1922 – c. 1997) played for Services in 1997."),
            1997,
        )
        self.assertEqual(
            wikipedia_prose_teams._extract_death_year_from_lead("Robert Colchin (1713–1750) was an English cricketer."),
            1750,
        )
        self.assertIsNone(
            wikipedia_prose_teams._extract_first_career_year("for [[Kent county cricket team (pre-1839)|Kent]]", birth_year=1713, death_year=1750)
        )
        self.assertIsNone(
            wikipedia_prose_teams._extract_first_career_year("for Kent (pre-1839)", birth_year=1713, death_year=1750)
        )

        targets = [
            {"qid": "Q500001", "title": "Tour Redir", "full_name": "Tour Redir", "gender": "women", "nationality": "England", "birth_year": 1995},
            {"qid": "Q500002", "title": "Disambig Name", "full_name": "Disambig Name", "gender": "men", "nationality": "England", "birth_year": 1995},
        ]
        captured_forms: list[dict[str, str]] = []

        def fake_post(_cache, _ck, form_data, **_kw):
            captured_forms.append(dict(form_data))
            return {
                "query": {
                    "normalized": [],
                    "redirects": [
                        {"from": "Tour Redir", "to": "England women's cricket team in India in 2023"},
                    ],
                    "pages": [
                        {
                            "title": "England women's cricket team in India in 2023",
                            "revisions": [{"slots": {"main": {"content": "She played for [[Kent cricket team|Kent]] in 2023."}}}],
                            "categories": [{"title": "Category:English women cricketers"}],
                        },
                        {
                            "title": "Disambig Name",
                            "pageprops": {"disambiguation": ""},
                            "revisions": [{"slots": {"main": {"content": "Disambig Name played for [[Kent cricket team|Kent]] in 2020."}}}],
                            "categories": [{"title": "Category:English cricketers"}],
                        },
                    ],
                }
            }

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wikipedia_prose_teams, "post_mediawiki_json_cached", side_effect=fake_post):
                res = wikipedia_prose_teams.run(SnapshotCache(tmp), targets)
        self.assertIn("disambiguation", captured_forms[0]["ppprop"])
        self.assertEqual(res.player_seasons, [])
        self.assertEqual(res.redirects_to_lists_skipped, 2)



class TestWikidataBulkM8(unittest.TestCase):
    def test_museum_gallery_excluded_while_hospital_cathedral_schools_preserved(self) -> None:
        self.assertIsNotNone(wikidata_bulk._NON_SCHOOL_NAME_RE.search("Holburne Museum"))
        self.assertIsNotNone(wikidata_bulk._NON_SCHOOL_NAME_RE.search("National Gallery"))
        self.assertIsNotNone(wikidata_bulk._NON_SCHOOL_NAME_RE.search("British Museums Trust"))
        self.assertIsNone(wikidata_bulk._NON_SCHOOL_NAME_RE.search("Christ's Hospital"))
        self.assertIsNone(wikidata_bulk._NON_SCHOOL_NAME_RE.search("Cathedral School"))
        self.assertIsNone(wikidata_bulk._NON_SCHOOL_NAME_RE.search("King's College London"))

    def test_fetch_bulk_schools_skips_museum(self) -> None:
        def fake_sparql(query: str, **_: object) -> list[dict]:
            if "wdt:P2697" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q6522714"}, "cid": {"value": "999"}, "school": {"value": "http://www.wikidata.org/entity/Q5878811"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q6522714"}, "cid": {"value": "999"}, "school": {"value": "http://www.wikidata.org/entity/Q6410897"}},
                ]
            if "VALUES ?school" in query:
                self.assertIn("wd:Q33506", query)
                return [
                    {"school": {"value": "http://www.wikidata.org/entity/Q5878811"}, "schoolLabel": {"value": "Holburne Museum"}, "countryLabel": {"value": "United Kingdom"}},
                    {"school": {"value": "http://www.wikidata.org/entity/Q6410897"}, "schoolLabel": {"value": "King's College London"}, "countryLabel": {"value": "United Kingdom"}},
                ]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=fake_sparql):
                links = wikidata_bulk.fetch_bulk_schools(SnapshotCache(tmp))
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].school_name, "King's College London")

    def test_known_vandalized_label_override_for_q6847225(self) -> None:
        self.assertEqual(wikidata_bulk.KNOWN_VANDALIZED_WIKIDATA_LABELS.get("Q6847225"), "Mike Hesson")
        fake_ent = {"labels": {"en": {"value": "Luke Ronchi"}}, "sitelinks": {"enwiki": {"title": "Mike Hesson"}}}
        self.assertEqual(wikidata_bulk._delta_pick_latin_name("Q6847225", fake_ent), "Mike Hesson")

    def test_targeted_delta_filters_non_players_and_queues_dups(self) -> None:
        fake_entities = {
            "Q1001": {
                "labels": {"en": {"value": "Clean Young Player"}},
                "descriptions": {"en": {"value": "cricketer"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P2697": [{"mainsnak": {"datavalue": {"value": "999001"}}}],
                    "P21": [{"mainsnak": {"datavalue": {"value": {"id": "Q6581097"}}}}],
                },
            },
            "Q1002": {
                "labels": {"en": {"value": "Some Umpire"}},
                "descriptions": {"en": {"value": "cricket umpire"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P2697": [{"mainsnak": {"datavalue": {"value": "999002"}}}],
                },
            },
            "Q1003": {
                "labels": {"fr": {"value": "Aravinda de Silva"}},
                "descriptions": {"en": {"value": "Sri Lankan cricketer"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}],
                    "P569": [{"mainsnak": {"datavalue": {"value": {"time": "+1965-10-17T00:00:00Z", "precision": 11}}}}],
                },
            },
            "Q1004": {
                "labels": {"en": {"value": "Surgeon Person"}},
                "descriptions": {"en": {"value": "English surgeon"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                },
            },
        }

        def fake_sparql(query: str, **_: object) -> list[dict]:
            if "P2697 ?cid" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q1001"}, "cid": {"value": "999001"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q1002"}, "cid": {"value": "999002"}},
                ]
            if "LANG(?label)" in query:
                return [{"item": {"value": "http://www.wikidata.org/entity/Q1003"}}]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(wikidata_bulk, "_fetch_infobox_cricketer_new_titles", return_value=["Surgeon Person"]),
                mock.patch.object(wikidata_bulk, "_resolve_enwiki_titles_to_qids", side_effect=[{"Surgeon Person": "Q1004"}, {}]),
                mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=fake_sparql),
                mock.patch.object(wikidata_bulk, "_fetch_delta_entities", return_value=fake_entities),
                mock.patch.object(wikidata_bulk, "_fetch_entity_labels", return_value={}),
            ):
                res = wikidata_bulk.fetch_targeted_wikidata_delta(
                    cache,
                    existing_qids=set(),
                    existing_cricinfo_ids=set(),
                    existing_ca_ids=set(),
                    existing_norm_dobs={("aravinda de silva", "1965-10-17"): ["00000000-0000-0000-0000-000000000001"]},
                )
        self.assertEqual([p.external_ids["wikidata"] for p in res.people], ["Q1001"])
        self.assertEqual(len(res.erq_candidates), 1)
        self.assertEqual(res.erq_candidates[0]["external_id"], "Q1003")
        self.assertEqual(res.stats.get("p2697_no_p106_rej_desc"), 1)
        self.assertEqual(res.stats.get("infobox_new_rej_no_player_signal"), 1)
        self.assertFalse(wikidata_bulk.is_clean_p2697_delta_description("English statistician"))
        self.assertFalse(wikidata_bulk.is_clean_p2697_delta_description("Australian sports heckler (1878-1942)"))
        self.assertFalse(wikidata_bulk.is_clean_p2697_delta_description("English mathematician (1942-2020)"))
        self.assertFalse(wikidata_bulk.is_clean_p2697_delta_description("British businessman"))
        self.assertFalse(wikidata_bulk.is_clean_p2697_delta_description("Jamaican athletics competitor"))
        self.assertIn("Q2143894", wikidata_bulk._NON_PLAYER_DELTA_P106_QIDS)

    def test_p2697_no_p106_splits_p106_and_desc_counters(self) -> None:
        fake_entities = {
            "Q2001": {
                "labels": {"en": {"value": "Non Player P106"}},
                "descriptions": {"en": {"value": "cricketer"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P2697": [{"mainsnak": {"datavalue": {"value": "888001"}}}],
                    "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q2143894"}}}}],
                },
            },
            "Q2002": {
                "labels": {"en": {"value": "Bad Desc Only"}},
                "descriptions": {"en": {"value": "cricket umpire"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P2697": [{"mainsnak": {"datavalue": {"value": "888002"}}}],
                },
            },
        }

        def fake_sparql(query: str, **_: object) -> list[dict]:
            if "P2697 ?cid" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q2001"}, "cid": {"value": "888001"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q2002"}, "cid": {"value": "888002"}},
                ]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(wikidata_bulk, "_fetch_infobox_cricketer_new_titles", return_value=[]),
                mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=fake_sparql),
                mock.patch.object(wikidata_bulk, "_fetch_delta_entities", return_value=fake_entities),
                mock.patch.object(wikidata_bulk, "_fetch_entity_labels", return_value={}),
            ):
                res = wikidata_bulk.fetch_targeted_wikidata_delta(
                    SnapshotCache(tmp),
                    existing_qids=set(),
                    existing_cricinfo_ids=set(),
                    existing_ca_ids=set(),
                    existing_norm_dobs={},
                )
        self.assertEqual(res.people, [])
        self.assertEqual(res.stats.get("p2697_no_p106_rej_p106"), 1)
        self.assertEqual(res.stats.get("p2697_no_p106_rej_desc"), 1)


class TestWikipediaMultilingualM8(unittest.TestCase):
    def test_punjabi_digits_and_country_tokens(self) -> None:
        self.assertIn("pa", wikipedia_multilingual.MULTILINGUAL_WIKIS)
        self.assertIn("de", wikipedia_multilingual.ALIAS_ONLY_WIKIS)
        self.assertEqual(wikipedia_multilingual.translate_native_digits("੧੯੯੮-੦੫-੧੨"), "1998-05-12")
        self.assertEqual(wikipedia_multilingual.canonicalize_multilingual_country("ਭਾਰਤ"), "India")
        self.assertEqual(wikipedia_multilingual.canonicalize_multilingual_country("ਪਾਕਿਸਤਾਨ"), "Pakistan")

    def test_alias_only_langs_never_create_new_people(self) -> None:
        def fake_sparql(query: str, **_: object) -> list[dict]:
            if "de.wikipedia.org" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q1"}, "title": {"value": "Bekannte Spielerin"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q99999"}, "title": {"value": "Pirat Dupe"}},
                ]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(wikipedia_multilingual, "_run_sparql", side_effect=fake_sparql),
                mock.patch.object(wikipedia_multilingual, "_fetch_wikidata_entities_batch") as mock_fetch,
            ):
                res = wikipedia_multilingual.run(
                    SnapshotCache(tmp),
                    existing_qids={"Q1"},
                    langs=(),
                    alias_only_langs=("de",),
                )
        mock_fetch.assert_not_called()
        self.assertEqual(res.new_qids_discovered, 0)
        self.assertEqual(res.new_people, [])
        self.assertEqual([(a.wikidata_qid, a.alias_name) for a in res.aliases], [("Q1", "Bekannte Spielerin")])


class TestWikipediaListsM8(unittest.TestCase):
    def test_world_cup_squads_allowed_and_noise_excluded(self) -> None:
        self.assertFalse(wikipedia_lists._is_excluded_list_title("2024 Men's T20 World Cup squads"))
        self.assertFalse(wikipedia_lists._is_excluded_list_title("2023 Cricket World Cup squads"))
        self.assertFalse(wikipedia_lists._is_excluded_list_title("2025 ICC Under-19 Women's T20 World Cup squads"))
        self.assertTrue(wikipedia_lists._is_excluded_list_title("2024 Blind T20 World Cup squads"))
        self.assertTrue(wikipedia_lists._is_excluded_list_title("1999 Rugby World Cup squads"))
        self.assertTrue(wikipedia_lists._is_excluded_list_title("2022 FIFA World Cup squads"))
        self.assertTrue(wikipedia_lists._is_excluded_list_title("History of the T20 World Cup"))
        self.assertTrue(wikipedia_lists._is_excluded_list_title("Nepal at the Men's T20 World Cup"))

    def test_bpl_and_ipl_captains_return_none(self) -> None:
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of Bangladesh Premier League captains"))
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of Indian Premier League captains"))

    def test_unlinked_table_guard_and_blue_link_preservation(self) -> None:
        self.assertTrue(wikipedia_lists.is_candidate_player_link("TV Kumar"))
        self.assertTrue(wikipedia_lists.is_candidate_player_link("Robert Gregory (RFC officer)"))
        self.assertFalse(wikipedia_lists.is_valid_unlinked_table_person_name("Southampton F.C."))
        self.assertFalse(wikipedia_lists.is_valid_unlinked_table_person_name("Darlington FC"))
        self.assertFalse(wikipedia_lists.is_valid_unlinked_table_person_name("Cardiff A. F. C."))
        self.assertFalse(wikipedia_lists.is_valid_unlinked_table_person_name("Holburne Museum"))
        self.assertFalse(wikipedia_lists.is_valid_unlinked_table_person_name("Manchester United"))
        self.assertFalse(wikipedia_lists.is_valid_unlinked_table_person_name("Trinity College"))
        self.assertTrue(wikipedia_lists.is_valid_unlinked_table_person_name("George Freeman"))

    def test_unlinked_non_t20i_wikitable_and_pre1801_parsing(self) -> None:
        spec = wikipedia_lists.classify_list_page_team("List of English cricketers (1701–1786)")
        self.assertIsNotNone(spec)
        wt = """
* John Small (1765–1798)
* Sentinel Dummy (1800–1800)
{| class="wikitable"
! No. !! Player !! Career
|-
|| 1 || William Beldham || 1782–1821
|-
|| 2 || Holburne Museum || 1785–1790
|-
|| 3 || Southampton F.C. || 1785–1790
|}
==References==
* {{cite book |title=Scores (1744–1826) |publisher=[[Frederick Lillywhite]]}}
"""
        rows = wikipedia_lists.parse_list_wikitext("List of English cricketers (1701–1786)", wt, spec, is_track_a=True)
        names_yrs = [(r.display_name, r.start_year) for r in rows]
        self.assertIn(("John Small", 1765), names_yrs)
        self.assertIn(("William Beldham", 1782), names_yrs)
        self.assertNotIn(("Sentinel Dummy", 1800), names_yrs)
        self.assertNotIn(("Holburne Museum", 1785), names_yrs)
        self.assertNotIn(("Southampton F.C.", 1785), names_yrs)
        self.assertNotIn(("Frederick Lillywhite", 1744), names_yrs)
        self.assertIsNotNone(wikipedia_lists.classify_list_page_team("List of Leeds/Bradford MCCU players"))
        self.assertEqual(
            wikipedia_lists._parse_year_span(
                "Trevor Jesty<ref>{{cite web|url=https://cricketarchive.com/1715.html|accessdate=2010-12-17}}</ref> || 1969 || 1984"
            ),
            (1969, 1969),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span(
                "[[Aravinda de Silva]]<ref>{{cite web|url=https://stats.cricinfo.com/?captain_involve=1762}}</ref> || 1996–2000"
            ),
            (1996, 2000),
        )

    def test_known_mislinked_t20i_cap_links_byte_identical(self) -> None:
        expected = frozenset(
            {
                ("Q21621685", "Nepal"),
                ("Q2508461", "Afghanistan"),
                ("Q3348188", "United Arab Emirates"),
                ("Q3535071", "United Arab Emirates"),
                ("Q27050125", "Bangladesh"),
            }
        )
        self.assertEqual(wikipedia_lists.KNOWN_MISLINKED_T20I_CAP_LINKS, expected)


class TestU19AndLoaderM8(unittest.TestCase):
    def test_u19_1988_table_header_parser(self) -> None:
        wt = """
==Squads==
{| class="wikitable" width="100%"
|-
! width=25% | {{cr19|AUS}}<ref>ref</ref>
! width=25% | ICC Associates
|-
|valign=top|
* [[Geoff Parker (cricketer)|Geoff Parker]] (c)
* [[Darren Berry]]
* [[Stuart Law]]
* [[Alan Mullally]]
* [[Joe Scuderi]]
|valign=top|
* {{flagicon|ZIM}} [[Trevor Penney]] (c)
* {{flagicon|NED}} [[Tim de Leede]]
* {{flagicon|BAN}} [[Aminul Islam (cricketer, born 1968)|Aminul Islam]]
* {{flagicon|BER}} [[Kyle Lightbourne]]
* {{flagicon|CAN}} [[Nicholas Ifill]]
|}
===Semi-finals===
* [[Player A]]
* [[Player B]]
* [[Player C]]
* [[Player D]]
* [[Player E]]
===Final===
* [[Player A]]
* [[Player B]]
* [[Player C]]
* [[Player D]]
* [[Player E]]
"""
        squads = u19_world_cups.extract_u19_squad_links_from_wikitext(wt)
        self.assertIn("Australia", squads)
        self.assertIn("ICC Associates", squads)
        self.assertNotIn("Semi-finals", squads)
        self.assertNotIn("Final", squads)
        self.assertEqual(len(squads["Australia"]), 5)
        self.assertEqual(len(squads["ICC Associates"]), 5)
        self.assertEqual(squads["ICC Associates"][0], ("Trevor Penney", "Trevor Penney"))
        self.assertTrue(any(p.year == 1988 for p in u19_world_cups.U19_PAGES))

    def test_loader_recompute_players_tracked(self) -> None:
        cur = mock.MagicMock()
        cur.rowcount = 42
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cur
        loader = PostgresLoader("postgresql://unused")
        with mock.patch.object(loader, "_connect", return_value=conn):
            updated = loader.recompute_competition_season_players_tracked()
        self.assertEqual(updated, 42)
        sql = cur.execute.call_args[0][0]
        self.assertIn("COUNT(DISTINCT ps.person_id)", sql)
        self.assertIn("IS DISTINCT FROM a.cnt", sql)
        conn.commit.assert_called_once()


class TestM8Iter2Hardening(unittest.TestCase):
    def test_wikipedia_lists_parse_year_span_and_layout_hardening(self) -> None:
        self.assertEqual(
            wikipedia_lists._parse_year_span("'''Bare Cite''' {{cite web|url=https://example.com/1715.html|date=2010-12-17}}"),
            (None, None),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("'''Bare Cite 2''' {{cite web|url=https://example.com/page|access-date=17 December 2010}} 1950–1960"),
            (1950, 1960),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("'''Bare AccessDate Only''' {{cite web|url=https://example.com/page|accessdate=2010-12-17}}"),
            (None, None),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("'''Died Ref''' (died 1999) <ref>1950–1960</ref>"),
            (None, None),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("'''Unpaired Ref Tag''' <ref>2010"),
            (None, None),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("* [[Edwin Stead]] (1724–1731){{sfn|Underdown|2000|pp=42–43}}"),
            (1724, 1731),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("* [[Charles Andrew (cricketer)|Charles Andrew]] ([[Sussex county cricket team (pre-1839)|Sussex]], 1814–1824)"),
            (1814, 1824),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("* [[James Ladbroke]] (1800–1802) : J. W. Ladbroke ([[Sussex county cricket team (pre-1839)|Sussex]])"),
            (None, None),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("* [[William Quarles (cricketer)|William Quarles]] (Norfolk/[[Suffolk county cricket team (1764–1863)|Suffolk]], 1820–1830)"),
            (1820, 1830),
        )
        self.assertEqual(wikipedia_lists._detect_player_column_index("! No. !!  !! Player !! Career"), 2)
        self.assertEqual(wikipedia_lists._detect_player_column_index("! No.\n! \n! Player\n! Career"), 2)
        self.assertEqual(wikipedia_lists._detect_player_column_index('! colspan="2" | Match !! Player !! Career'), 2)
        self.assertEqual(wikipedia_lists._clean_unlinked_wikitable_cell("{{nowrap|{{flagicon|ENG}} Bob Nested}}"), "Bob Nested")
        self.assertEqual(wikipedia_lists._clean_unlinked_wikitable_cell("Thomas Remington<br />''aka'' Rimmington"), "Thomas Remington")
        self.assertFalse(wikipedia_lists.is_candidate_player_link("not out"))
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of Burmese first-class cricketers"))

        spec = wikipedia_lists.classify_list_page_team("List of English cricketers (1701–1786)")
        wt = """
* {{sortname|FC|Barcelona|nolink=1}} (1750–1752)
* FC Barcelona (1750–1752)
* Guy's Hospital (1750–1752)
* [[Thomas Lord]] (1787)
{| class="wikitable"
! colspan="2" | Match !! Player !! Career
|-
|| 1 || A || {{nowrap|{{flagicon|ENG}} Bob Nested}} || 1755–1760
|-
|| 2 || B || {{sortname|FC|Barcelona|nolink=1}} || 1755–1760
|}
=== Bibliography ===
* John Smith (1750–1760)
* Arthur Haygarth (1750–1760)
"""
        rows = wikipedia_lists.parse_list_wikitext("List of English cricketers (1701–1786)", wt, spec, is_track_a=True)
        names = [r.display_name for r in rows]
        self.assertIn("Bob Nested", names)
        self.assertNotIn("FC Barcelona", names)
        self.assertNotIn("Guy's Hospital", names)
        self.assertNotIn("Thomas Lord", names)
        self.assertNotIn("John Smith", names)
        self.assertNotIn("Arthur Haygarth", names)

        cap_spec = wikipedia_lists.classify_list_page_team("List of England cricket captains")
        cap_wt = f"""
==Men's cricket==
===Test match captains===
* [[Ben Stokes]] (2022–{date.today().year})
==Youth cricket==
===Youth One Day International captains===
* Jack Carney (2023)
==Women's cricket==
* Jane Example (2023)
"""
        cap_rows = wikipedia_lists.parse_list_wikitext("List of England cricket captains", cap_wt, cap_spec, is_track_a=True)
        cap_names = [r.display_name for r in cap_rows]
        self.assertIn("Ben Stokes", cap_names)
        self.assertNotIn("Jack Carney", cap_names)
        self.assertNotIn("Jane Example", cap_names)

    def test_blocked_collision_qid_in_wikipedia_lists_and_resolver(self) -> None:
        from cricket_scrapers.models import PersonRecord
        from cricket_scrapers.resolver import ExistingPerson, ResolverIndex

        spec = wikipedia_lists.ListTeamSpec("kent", "Kent", "county", "England", "county-championship", "first_class", "men")
        parsed = [
            wikipedia_lists.ParsedListRow("Blocked Player", "Blocked Player", "List of Kent players", 2020, 2020, spec, True),
            wikipedia_lists.ParsedListRow("Allowed Player", "Allowed Player", "List of Kent players", 2020, 2020, spec, True),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(wikipedia_lists, "_discover_category_pages", return_value=["List of Kent players"]),
                mock.patch.object(wikipedia_lists, "_discover_squad_pages", return_value=[]),
                mock.patch.object(wikipedia_lists, "_fetch_wikitext_batches", return_value={"List of Kent players": "stub"}),
                mock.patch.object(wikipedia_lists, "classify_list_page_team", return_value=spec),
                mock.patch.object(wikipedia_lists, "parse_list_wikitext", return_value=parsed),
                mock.patch.object(
                    wikipedia_lists,
                    "_resolve_pageprops_batches",
                    return_value=({"Blocked Player": ("Q42324541", "Blocked Player"), "Allowed Player": ("Q99999999", "Allowed Player")}, set()),
                ),
                mock.patch.object(wikipedia_lists, "_fetch_wikidata_entities_batch", return_value={}),
            ):
                res = wikipedia_lists.run(
                    SnapshotCache(tmp),
                    existing_qids={"Q42324541", "Q99999999"},
                    blocked_collision_qids={"Q42324541"},
                )
        self.assertEqual([s.wikidata_qid for s in res.player_seasons], ["Q99999999"])

        cand = ExistingPerson(
            person_id="p-abdul",
            full_name="Abdul Malik",
            normalized_name="abdul malik",
            slug="abdul-malik-b3218c80",
            cricsheet_id="b3218c80",
            wikidata_qid=None,
            external_ids={("cricsheet", "b3218c80"), ("cricinfo_key", "1059030")},
        )
        idx = ResolverIndex([cand], blocked_collision_qids={"Q42324541"})
        inc = PersonRecord(
            full_name="Abdul Malik Khan",
            source_id="wikidata",
            external_ids={"wikidata": "Q42324541", "cricinfo_key": "1059030"},
        )
        dec = idx.resolve_one(inc)
        self.assertEqual(dec.action, "queue_review")
        self.assertEqual(dec.reason, "blocked_collision_qid")
        self.assertEqual(dec.candidate_ids, ["p-abdul"])

    def test_cli_partial_and_failed_infobox_runs_skip_global_role_clobber_and_no_p106_drift(self) -> None:
        import json
        from types import SimpleNamespace
        from cricket_scrapers import cli

        def _run_ib_cli(infobox_limit: int, batches_failed: int) -> mock.MagicMock:
            fake_loader = mock.MagicMock()
            fake_loader.fetch_qid_enrichment_context.return_value = {}
            fake_loader.apply_infobox_enrichment.return_value = {}
            fake_loader.upsert_career_totals.return_value = {}
            fake_loader.apply_infobox_clubs.return_value = {}
            fake_loader.enrich_persons_from_stints.return_value = {}
            fake_loader.recompute_competition_season_players_tracked.return_value = 0
            fake_ib_res = SimpleNamespace(
                enrichments=[],
                career_totals=[],
                club_stints=[],
                competition_seasons=[],
                explicit_role_qids={"Q1"},
                pages_requested=1,
                pages_fetched=1,
                pages_with_infobox=1,
                pages_missing=0,
                pages_skipped_redirect=0,
                batches_failed=batches_failed,
            )
            with tempfile.TemporaryDirectory() as tmp:
                argv = [
                    "wikipedia-infobox",
                    "--cache-dir",
                    tmp,
                    "--database-url",
                    "postgresql://unused",
                    "--infobox-limit",
                    str(infobox_limit),
                ]
                with (
                    mock.patch.object(cli, "PostgresLoader", return_value=fake_loader),
                    mock.patch.object(cli.wikipedia_infobox, "run", return_value=fake_ib_res),
                ):
                    rc = cli.main(argv)
            self.assertEqual(rc, 0)
            return fake_loader

        ld_partial = _run_ib_cli(infobox_limit=25, batches_failed=0)
        ld_partial.derive_roles_from_stats.assert_not_called()

        ld_failed = _run_ib_cli(infobox_limit=0, batches_failed=1)
        ld_failed.derive_roles_from_stats.assert_not_called()

        ld_full = _run_ib_cli(infobox_limit=0, batches_failed=0)
        ld_full.derive_roles_from_stats.assert_called_once_with(exclude_qids={"Q1"}, skip_wikipedia_enriched=False)

        # wikidata-delta repeat run must NOT increment p106_only_count for already-present sitelink keys
        with tempfile.TemporaryDirectory() as tmp:
            sl_path = Path(tmp) / "wikidata_enwiki_sitelinks.json"
            sl_path.write_text(
                json.dumps({"p2697_count": 10, "p2698_only_count": 2, "p106_only_count": 5, "sitelinks": {"Q1": "One"}}),
                encoding="utf-8",
            )
            fake_loader = mock.MagicMock()
            fake_loader.fetch_all_wikidata_qids.return_value = {"Q1"}
            fake_loader.fetch_all_external_ids.return_value = set()
            fake_loader.fetch_existing_norm_dob_keys.return_value = {}
            fake_loader.recompute_competition_season_players_tracked.return_value = 0
            fake_delta = SimpleNamespace(
                people=[],
                erq_candidates=[],
                new_enwiki_sitelinks={"Q1": "One", "Q2": "Two"},
                stats={},
            )
            argv = [
                "wikidata-delta",
                "--cache-dir",
                tmp,
                "--database-url",
                "postgresql://unused",
            ]
            with (
                mock.patch.object(cli, "PostgresLoader", return_value=fake_loader),
                mock.patch.object(cli.wikidata_bulk, "fetch_targeted_wikidata_delta", return_value=fake_delta),
            ):
                rc = cli.main(argv)
            self.assertEqual(rc, 0)
            updated_sl = json.loads(sl_path.read_text(encoding="utf-8"))
            self.assertEqual(updated_sl["p106_only_count"], 6)

    def test_u19_logs_age_outlier_warning_without_dropping_player(self) -> None:
        import json

        fake_parse = json.dumps(
            {
                "parse": {
                    "wikitext": {
                        "*": "==Pakistan==\n* [[Mushtaq Ahmed (cricketer)|Mushtaq Ahmed]]\n* [[A]]\n* [[B]]\n* [[C]]\n* [[D]]\n"
                    }
                }
            }
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(u19_world_cups, "fetch_bytes", return_value=fake_parse),
                mock.patch.object(
                    u19_world_cups,
                    "resolve_wiki_titles_to_qids",
                    return_value={"Mushtaq Ahmed (cricketer)": "Q3528074"},
                ),
                self.assertLogs("cricket_scrapers.adapters.u19_world_cups", level="WARNING") as cm,
            ):
                res, _ = u19_world_cups.run_wikimedia_u19(
                    SnapshotCache(tmp),
                    qid_to_cricsheet={"Q3528074": "0d08cbcb"},
                    years=[1988],
                    qid_to_birth_year={"Q3528074": 1986},
                )
        self.assertEqual([s.cricsheet_id for s in res.player_seasons], ["0d08cbcb"])
        self.assertTrue(any("age=2" in msg and "Q3528074" in msg for msg in cm.output))

    def test_m8_iter3_parser_and_redirect_hardening(self) -> None:
        from cricket_scrapers.models import PersonRecord
        from cricket_scrapers.resolver import ExistingPerson, resolve_person

        # 1. sortname dab=cricketer, born YYYY + inline born/d.
        bh_spec = wikipedia_lists.classify_list_page_team("List of Bhutan Twenty20 International cricketers")
        bh_rows = wikipedia_lists.parse_list_wikitext(
            "List of Bhutan Twenty20 International cricketers",
            '{| class="wikitable"\n|-\n!scope="row"| {{sortname|Ugyen|Dorji|dab=cricketer, born 2007|nolink=1}} || 2024–2025\n|}',
            bh_spec,
            is_track_a=True,
        )
        self.assertEqual([(r.display_name, r.start_year, r.end_year) for r in bh_rows], [("Ugyen Dorji", 2024, 2025)])
        self.assertEqual(
            wikipedia_lists._parse_year_span("{{sortname|Mohammad|Ishaq|dab=cricketer, born 1963|nolink=1}} || 1994–1996"),
            (1994, 1996),
        )
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith born 1950 d. 1999"), (None, None))

        # 2. [[File:...]] / [[Image:...]] nested captions, {{cr|...}}, {{refn}}, {{note}}, {{cn}}, {{citation needed}}, {{cite_web}}
        self.assertEqual(
            wikipedia_lists._parse_year_span(
                "[[Andrew Stoddart]]<br />[[File:Ranji 1897 page 213.jpg|100px|caption [[link]] 2024]] || 1893"
            ),
            (1893, 1893),
        )
        self.assertEqual(wikipedia_lists._parse_year_span("Mujeeb || {{cr|AFG|2013}} || 2018 || 2018"), (2018, 2018))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{refn|group=a|1999}} || 1920"), (1920, 1920))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{note|1999}}"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{cn|date=May 2010}}"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{citation needed|date=May 2010}}"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{cite_web|url=http://x/1715.html}}"), (None, None))

        # 3. Tail section variants + optional HTML comments + {{nowrap|1=...}}
        self.assertIsNotNone(wikipedia_lists._TAIL_SECTION_RE.match("== Notes and references =="))
        self.assertIsNotNone(wikipedia_lists._TAIL_SECTION_RE.match("== References and notes =="))
        self.assertIsNotNone(wikipedia_lists._TAIL_SECTION_RE.match("=== Bibliography === <!-- stop -->"))
        self.assertEqual(wikipedia_lists._clean_unlinked_wikitable_cell("{{nowrap|1=Bob Equals}}"), "Bob Equals")

        # 4. _resolve_pageprops_batches rejects List-of redirects & #Family / #A alpha fragment redirects
        fake_pp = {
            "query": {
                "redirects": [
                    {"from": "David Alers", "to": "List of Eastern Province representative cricketers", "tofragment": "A"},
                    {"from": "Sadiq Kirmani", "to": "Syed Kirmani", "tofragment": "Family"},
                ],
                "pages": {
                    "1": {"title": "List of Eastern Province representative cricketers", "pageprops": {"wikibase_item": "Q104424018"}},
                    "2": {"title": "Syed Kirmani", "pageprops": {"wikibase_item": "Q2725984"}},
                    "3": {"title": "Ben Stokes", "pageprops": {"wikibase_item": "Q4886511"}},
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wikipedia_lists, "post_mediawiki_json_cached", return_value=fake_pp):
                resolved, _ = wikipedia_lists._resolve_pageprops_batches(
                    ["David Alers", "Sadiq Kirmani", "Ben Stokes"],
                    SnapshotCache(tmp),
                )
        self.assertEqual(resolved, {"Ben Stokes": ("Q4886511", "Ben Stokes")})

        # 5. wikipedia_prose_teams: no-paren living leads, relative deaths, bare {{cite}}/{{sfn}}
        self.assertIsNone(
            wikipedia_prose_teams._extract_death_year_from_lead(
                "'''John Smith''' is an English cricketer who played for Kent (1985–1990)."
            )
        )
        self.assertIsNone(
            wikipedia_prose_teams._extract_death_year_from_lead(
                "'''No Paren Short''' played for Kent (1985–1990) and Essex (1991–1995)."
            )
        )
        self.assertIsNone(
            wikipedia_prose_teams._extract_death_year_from_lead(
                "No Bold Living is a cricketer who played for Kent (1985–1990)."
            )
        )
        self.assertIsNone(
            wikipedia_prose_teams._extract_death_year_from_lead(
                "'''Alive Player''' (born 1980) is a cricketer. His father died in 1995."
            )
        )
        self.assertEqual(
            wikipedia_prose_teams._extract_death_year_from_lead("'''Dead Player''' (1910–1985) was an English cricketer."),
            1985,
        )
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year(" {{cite web|url=https://x/1950.html}}"))
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year(" {{sfn|Bloggs|2000}}"))
        self.assertEqual(wikipedia_prose_teams._extract_first_career_year(" in 1955 {{sfn|Bloggs|2000}}"), 1955)

        # 6. resolve_person forwards blocked_collision_qids
        cand = ExistingPerson(
            person_id="p-abdul",
            full_name="Abdul Malik",
            normalized_name="abdul malik",
            slug="abdul-malik-b3218c80",
            cricsheet_id="b3218c80",
            wikidata_qid=None,
            external_ids={("cricsheet", "b3218c80"), ("cricinfo_key", "1059030")},
        )
        dec = resolve_person(
            PersonRecord(full_name="Abdul Malik Khan", source_id="wikidata", external_ids={"wikidata": "Q42324541", "cricinfo_key": "1059030"}),
            [cand],
            blocked_collision_qids={"Q42324541"},
        )
        self.assertEqual(dec.action, "queue_review")
        self.assertEqual(dec.reason, "blocked_collision_qid")

    def test_m8_iter4_sortname_dab_link_and_positional_precedence(self) -> None:
        cases = [
            # Empty first + dab= (the 3 live DB corruptions + Rakibul Hasan)
            ("{{sortname||Imran Khan|dab=cricketer, born 1988}}", ("Imran Khan (cricketer, born 1988)", "Imran Khan")),
            ("{{sortname||Rameez Raja|dab=cricketer, born 1987}}", ("Rameez Raja (cricketer, born 1987)", "Rameez Raja")),
            ("{{sortname||Shahadat Hossain|dab=cricketer, born 2002}}", ("Shahadat Hossain (cricketer, born 2002)", "Shahadat Hossain")),
            ("{{sortname||Rakibul Hasan|dab=cricketer, born 2002}}", ("Rakibul Hasan (cricketer, born 2002)", "Rakibul Hasan")),
            # Other KNOWN_MISLINKED_T20I_CAP_LINKS triggers
            ("{{sortname|Zahir|Khan|dab=Afghan cricketer}}", ("Zahir Khan (Afghan cricketer)", "Zahir Khan")),
            ("{{sortname||Rashid Khan|dab=Nepalese cricketer}}", ("Rashid Khan (Nepalese cricketer)", "Rashid Khan")),
            ("{{sortname||Mohammad Shahzad|dab=Emirati cricketer}}", ("Mohammad Shahzad (Emirati cricketer)", "Mohammad Shahzad")),
            ("{{sortname|Junaid|Siddique|dab=Emirati cricketer}}", ("Junaid Siddique (Emirati cricketer)", "Junaid Siddique")),
            # Standard dab=, spaces around =, nolink=, empty dab=, bare
            ("{{sortname|John|Smith|dab=cricketer}}", ("John Smith (cricketer)", "John Smith")),
            ("{{sortname|Arthur|Duncan|dab = English cricketer}}", ("Arthur Duncan (English cricketer)", "Arthur Duncan")),
            ("{{sortname|Ugyen|Dorji|dab=cricketer, born 2007|nolink=1}}", (None, "Ugyen Dorji")),
            ("{{sortname|Shashikala|Prakas|nolink=1h}}", (None, "Shashikala Prakas")),
            ("{{sortname|A|B|dab=}}", ("A B", "A B")),
            ("{{sortname|Len|Hutton}}", ("Len Hutton", "Len Hutton")),
            # Module:Sort precedence: pos[3] > link= > dab= > disp
            ("{{sortname|John|Smith|Explicit Target (cricketer)|dab=cricketer}}", ("Explicit Target (cricketer)", "John Smith")),
            ("{{sortname|Sukhdeep|Singh|dab=cricketer|nolink=|link=Sukhdeep Singh (cricketer)}}", ("Sukhdeep Singh (cricketer)", "Sukhdeep Singh")),
            ("{{sortname|John Wallace|Allen|link=Wallace Allen (cricketer)}}", ("Wallace Allen (cricketer)", "John Wallace Allen")),
            ("{{sortname|Abhishek|Anand|link=Abhishek Anand (cricketer)}}", ("Abhishek Anand (cricketer)", "Abhishek Anand")),
            ("{{sortname|Amna|Tariq|link=Amna Sharif Tariq}}", ("Amna Sharif Tariq", "Amna Tariq")),
            # Empty positional slot 3 with sortkey in slot 4
            ("{{sortname|Ahsan|Malik|dab=cricketer||Jamil, Malik}}", ("Ahsan Malik (cricketer)", "Ahsan Malik")),
            ("{{sortname|Steve|O'Shaughnessy||Oshaughnessy, Steve|dab=footballer}}", ("Steve O'Shaughnessy (footballer)", "Steve O'Shaughnessy")),
            ("{{sortname|Adam|Le Fondre||Lefondre, Adam}}", ("Adam Le Fondre", "Adam Le Fondre")),
            # Numbered / named parameters
            ("{{sortname|1=David|2=Warner|3=David Warner (cricketer)}}", ("David Warner (cricketer)", "David Warner")),
            ("{{sortname|1=Chris|2=Gayle}}", ("Chris Gayle", "Chris Gayle")),
            ("{{sortname|first=John|last=Doe|dab=cricketer}}", ("John Doe (cricketer)", "John Doe")),
            # Whitespace after sortname & empty last + dab=
            ("{{sortname ||Vaibhav Sooryavanshi}}", ("Vaibhav Sooryavanshi", "Vaibhav Sooryavanshi")),
            ("{{sortname|Shahidullah||dab=cricketer}}", ("Shahidullah (cricketer)", "Shahidullah")),
            ("{{sortname|Misbah-ul-Haq|}}", ("Misbah-ul-Haq", "Misbah-ul-Haq")),
            # Missing-delimiter nolink in arg 2 (China women T20I)
            ("{{sortname|Wu Ruoruo|nolink=1}}", (None, "Wu Ruoruo")),
        ]
        for raw, expected in cases:
            m = wikipedia_lists._SORTNAME_RE.search(raw)
            self.assertIsNotNone(m, f"Failed to match {raw!r}")
            self.assertEqual(wikipedia_lists._parse_sortname_match(m), expected, f"Mismatch for {raw!r}")

        # Verify end-to-end parse_list_wikitext emits disambiguated targets & keeps Shahadat Sr bare
        bd_spec = wikipedia_lists.classify_list_page_team("List of Bangladesh Twenty20 International cricketers")
        bd_rows = wikipedia_lists.parse_list_wikitext(
            "List of Bangladesh Twenty20 International cricketers",
            '{| class="wikitable"\n|-\n!scope="row"| {{sortname|Shahadat|Hossain}}\n| 2006 || 2013\n|-\n!scope="row"| {{sortname||Shahadat Hossain|dab=cricketer, born 2002}}\n| 2023 || 2023\n|}',
            bd_spec,
            is_track_a=True,
        )
        self.assertEqual(
            [(r.wiki_target, r.display_name, r.start_year) for r in bd_rows],
            [
                ("Shahadat Hossain", "Shahadat Hossain", 2006),
                ("Shahadat Hossain (cricketer, born 2002)", "Shahadat Hossain", 2023),
            ],
        )
        self.assertFalse(wikipedia_lists.is_candidate_player_link("David Shepherd (umpire)"))

    def test_m8_iter4_cell_scoping_and_vice_captain_strip(self) -> None:
        # 1. Shammi Iqbal -> Asif Iqbal Notes-column hijack
        kent_spec = wikipedia_lists.classify_list_page_team("List of Kent Cricket Board List A players")
        kent_wt = """
{| class="wikitable"
! Name !! Years !! Matches !! Notes
|-
| Shammi Iqbal || style="text-align: center;"|1999–2003 || style="text-align: center;"|8 || The son of Pakistan Test cricketer [[Asif Iqbal (Pakistani cricketer)|Asif Iqbal]], who played for [[Kent County Cricket Club]].
|}
"""
        kent_rows = wikipedia_lists.parse_list_wikitext("List of Kent Cricket Board List A players", kent_wt, kent_spec, is_track_a=True)
        self.assertEqual([(r.wiki_target, r.display_name, r.start_year) for r in kent_rows], [(None, "Shammi Iqbal", 1999)])

        # 2. Nuzhat Hussain -> Nayyar Hussain Notes-column hijack
        paf_spec = wikipedia_lists.classify_list_page_team("List of Pakistan Air Force cricketers")
        paf_wt = """
{| class="wikitable"
! Player !! Seasons !! Matches !! Notes
|-
| Nuzhat Hussain || 1970/71 || 2 || Two brothers, [[Nayyar Hussain]] and [[Sabahat Hussain]] both played first-class cricket.
|}
"""
        paf_rows = wikipedia_lists.parse_list_wikitext("List of Pakistan Air Force cricketers", paf_wt, paf_spec, is_track_a=True)
        self.assertEqual([(r.wiki_target, r.display_name, r.start_year) for r in paf_rows], [(None, "Nuzhat Hussain", 1970)])

        # 3. {{dagger}} Robinson -> [[Tom Faulkner's XI]] & {{dagger}} Shock White -> [[Thomas White ...]]
        eng_spec = wikipedia_lists.classify_list_page_team("List of English cricketers (1701–1786)")
        eng_wt = """
{| class="wikitable"
! Name !! Club(s) !! Season(s) !! Notes
|-
| {{dagger}} Robinson
| align="center" | [[Tom Faulkner's XI]]
| align="center" | 1749
| Played once.
|-
| {{dagger}} Shock White
| align="center" | Brentford
| align="center" | 1761
| Confused with [[Thomas White (cricketer, born c. 1740)|Thomas "Daddy" White]].
|-
| [[Thomas White (cricketer, born c. 1740)|Thomas White]]
| align="center" | Chertsey and Surrey
| align="center" | 1771
| Legitimate player row.
|}
"""
        eng_rows = wikipedia_lists.parse_list_wikitext("List of English cricketers (1701–1786)", eng_wt, eng_spec, is_track_a=True)
        eng_tuples = [(r.wiki_target, r.display_name, r.start_year) for r in eng_rows]
        self.assertNotIn(("Tom Faulkner's XI", "Tom Faulkner's XI", 1749), eng_tuples)
        self.assertNotIn(("Thomas White (cricketer, born c. 1740)", 'Thomas "Daddy" White', 1761), eng_tuples)
        self.assertIn(("Thomas White (cricketer, born c. 1740)", "Thomas White", 1771), eng_tuples)
        self.assertIn((None, "Shock White", 1761), eng_tuples)

        # 4. SA women T20I stale rowspan="2" on row 2 of header must NOT drop Susan Benade (2007)
        saw_spec = wikipedia_lists.classify_list_page_team("List of South Africa women Twenty20 International cricketers")
        saw_wt = """
{| class="wikitable"
! rowspan="2" | Cap !! rowspan="2" | Name !! rowspan="2" | First !! rowspan="2" | Last !! colspan="2" | Batting
|-
! rowspan="2" | Mat !! rowspan="2" | Runs
|-
| 1 || {{sortname|Susan|Benade}} || 2007 || 2013 || 19 || 274
|}
"""
        saw_rows = wikipedia_lists.parse_list_wikitext(
            "List of South Africa women Twenty20 International cricketers",
            saw_wt,
            saw_spec,
            is_track_a=True,
        )
        self.assertEqual([(r.wiki_target, r.display_name, r.start_year) for r in saw_rows], [("Susan Benade", "Susan Benade", 2007)])

        # 5. ! scope="row" with {{sortname||Asghar Afghan}} still emitted on T20I cap list
        afg_spec = wikipedia_lists.classify_list_page_team("List of Afghanistan Twenty20 International cricketers")
        afg_wt = """
{| class="wikitable"
! Cap !! Name !! First !! Last
|-
| 1 || ! scope="row" | {{sortname||Asghar Afghan}} || 2010 || 2021
|}
"""
        afg_rows = wikipedia_lists.parse_list_wikitext(
            "List of Afghanistan Twenty20 International cricketers",
            afg_wt,
            afg_spec,
            is_track_a=True,
        )
        self.assertEqual([(r.wiki_target, r.display_name, r.start_year) for r in afg_rows], [("Asghar Afghan", "Asghar Afghan", 2010)])

        # 6. _strip_ignored_sections strips === Test match vice-captains === on captain lists, keeps Test & ODI captains
        aus_spec = wikipedia_lists.classify_list_page_team("List of Australia national cricket captains")
        aus_wt = """
== Men's cricket ==
=== Test match captains ===
* [[Ian Chappell]] (1970–1975)
=== Test match vice-captains ===
* [[Mark Waugh]] (1999)
* [[Rodney Hogg]] (1984)
=== One Day International captains ===
* [[Shane Warne]] (1998–1999)
"""
        aus_rows = wikipedia_lists.parse_list_wikitext("List of Australia national cricket captains", aus_wt, aus_spec, is_track_a=True)
        aus_names = [r.display_name for r in aus_rows]
        self.assertIn("Ian Chappell", aus_names)
        self.assertIn("Shane Warne", aus_names)
        self.assertNotIn("Mark Waugh", aus_names)
        self.assertNotIn("Rodney Hogg", aus_names)

    def test_m8_iter4_exp3_hardening(self) -> None:
        today_yr = date.today().year

        # 1. _TAIL_SECTION_RE matches Footnotes & Notes and sources
        self.assertIsNotNone(wikipedia_lists._TAIL_SECTION_RE.match("== Footnotes =="))
        self.assertIsNotNone(wikipedia_lists._TAIL_SECTION_RE.match("=== Footnotes ==="))
        self.assertIsNotNone(wikipedia_lists._TAIL_SECTION_RE.match("== Notes and sources =="))

        # 2. Per-hop fragment guard rejects A#Career -> B#Family, A#Family -> B#Career, #Squad, #Squads
        fake_pp = {
            "query": {
                "redirects": [
                    {"from": "Hop1", "to": "HopMid", "tofragment": "Career"},
                    {"from": "HopMid", "to": "TargetFam", "tofragment": "Family"},
                    {"from": "HopFam", "to": "HopMid2", "tofragment": "Family"},
                    {"from": "HopMid2", "to": "TargetCar", "tofragment": "Career"},
                    {"from": "Abhinandan Singh", "to": "Royal Challengers Bengaluru", "tofragment": "Squad"},
                    {"from": "Charles Trott", "to": "2018 ICC World Cricket League Division Four", "tofragment": "Squads"},
                ],
                "pages": {
                    "1": {"title": "TargetFam", "pageprops": {"wikibase_item": "Q111"}},
                    "2": {"title": "TargetCar", "pageprops": {"wikibase_item": "Q222"}},
                    "3": {"title": "Royal Challengers Bengaluru", "pageprops": {"wikibase_item": "Q333"}},
                    "4": {"title": "2018 ICC World Cricket League Division Four", "pageprops": {"wikibase_item": "Q444"}},
                    "5": {"title": "Legit Bio", "pageprops": {"wikibase_item": "Q555"}},
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wikipedia_lists, "post_mediawiki_json_cached", return_value=fake_pp):
                resolved, _ = wikipedia_lists._resolve_pageprops_batches(
                    ["Hop1", "HopFam", "Abhinandan Singh", "Charles Trott", "Legit Bio"],
                    SnapshotCache(tmp),
                )
        self.assertEqual(resolved, {"Legit Bio": ("Q555", "Legit Bio")})

        # 3. Em-dash & dynamic current_year rollover
        self.assertEqual(wikipedia_lists._extract_list_year_bounds("List of English cricketers (1701—1786)"), (1701, 1786))
        self.assertEqual(wikipedia_lists._extract_list_year_bounds("List of MCC players (1978–present)"), (1978, today_yr))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith 1950—1955"), (1950, 1955))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith 2020–present"), (2020, today_yr))

        # 4. flagathlete, circa, b. 1950–1999, [[File :, [[Image :, wrapper depth/lang/params, unclosed tails
        self.assertEqual(wikipedia_lists._parse_year_span("{{flagathlete|[[John Smith]]|AFG|2013}} || 2018"), (2018, 2018))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith born circa 1950"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith b. circa 1950"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith b. 1950–1999"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith (b. 1950) 1970–1975"), (1970, 1975))
        self.assertEqual(wikipedia_lists._parse_year_span("[[File :Old 1901.png|thumb|1902]] || 1925"), (1925, 1925))
        self.assertEqual(wikipedia_lists._parse_year_span("[[Image :Old 1901.png|thumb|1902]] || 1926"), (1926, 1926))
        self.assertEqual(
            wikipedia_lists._clean_unlinked_wikitable_cell("{{nowrap|{{nowrap|{{nowrap|{{nowrap|{{nowrap|Bob Deep}}}}}}}}}}"),
            "Bob Deep",
        )
        self.assertEqual(wikipedia_lists._clean_unlinked_wikitable_cell("{{lang|en|1=Bob Lang Eq}}"), "Bob Lang Eq")
        self.assertEqual(wikipedia_lists._clean_unlinked_wikitable_cell("{{lang|en|italic=no|Bob Italic}}"), "Bob Italic")
        self.assertEqual(wikipedia_lists._clean_unlinked_wikitable_cell("{{small|2=(note)}} Bob"), "(note) Bob")
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{cite web|url=https://x/1999"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{sfn|Smith|1999"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("John Smith {{refn|unclosed 1999"), (None, None))
        self.assertEqual(wikipedia_lists._parse_year_span("{{cn|date=May 2010}} in 1988"), (1988, 1988))
        self.assertEqual(
            wikipedia_lists._parse_year_span("{{sortname|William|Abell|William Abell (cricketer)}} || {{center|{{flagicon|Australia}}}} || 1902–03"),
            (1902, 1903),
        )

        # 5. wikipedia_prose_teams verbs, relative death prefix (+ negative "son of" guard), cn/dead link, unclosed tail
        for verb_lead in (
            "'''John Smith''' represents Kent (2015–2020).",
            "'''John Smith''' led Kent (1985–1990).",
            "'''John Smith''' won County Championship (1985–1990).",
            "'''John Smith''' scored runs (1985–1990).",
            "'''John Smith''' bowled legspin (1985–1990).",
            "'''Alive Player''' (born 1980) is a cricketer. His father, John Sr., died in 1995.",
            "'''Alive Player''' (born 1980) is a cricketer. His teammate Bob died in 1995.",
            "'''Alive Player''' (born 1980) is a cricketer. His father had died in 1995.",
            "'''Alive Player''' (born 1980) is a cricketer. His mother, Mary Jane, had died in 1995.",
        ):
            self.assertIsNone(wikipedia_prose_teams._extract_death_year_from_lead(verb_lead), verb_lead)
        self.assertEqual(
            wikipedia_prose_teams._extract_death_year_from_lead("'''Dead Player''', son of John Smith, died in 1995."),
            1995,
        )
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("in London {{cite web|url=https://x/1950.html"))
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("in London {{sfn|Unclosed 1999"))
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("in London {{cn|May 2010}}"))
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("in London {{cn|{{date|2010}}}}"))
        self.assertIsNone(wikipedia_prose_teams._extract_first_career_year("in London {{dead link|date=May 2010}}"))
        self.assertEqual(wikipedia_prose_teams._extract_first_career_year(" {{cn|date=May 2010}} in 1988"), 1988)

    def test_m8_iter5_bullet_citation_stripping(self) -> None:
        # 1. Three live-confirmed {{efn}} bullet-line hijack repros (m8_iter4_chal2 Challenge 1)
        auk_spec = wikipedia_lists.classify_list_page_team("List of Auckland representative cricketers")
        lynch_wt = (
            "* Robert Lynch, 2001/02–2002/03{{efn|The brother of "
            "[[Stephen Lynch (New Zealand cricketer)|Stephen Lynch]], Robert Lynch played age-group cricket for Auckland.}}"
        )
        lynch_rows = wikipedia_lists.parse_list_wikitext(
            "List of Auckland representative cricketers", lynch_wt, auk_spec, is_track_a=True
        )
        self.assertEqual(
            [(r.wiki_target, r.display_name, r.start_year) for r in lynch_rows],
            [(None, "Robert Lynch", 2001)],
        )

        essex_spec = wikipedia_lists.classify_list_page_team("List of Essex County Cricket Club players")
        essex_wt = (
            "* Alexander Meston (1926–1927) : A. H. Meston{{efn|The brother of [[Sam Meston]], "
            "Alexander Meston played 12 first-class matches for the county.}}\n"
            "* Dale Womersley (1910) : L. D. Womersley{{efn|Womersley, whose father "
            "[[Dale Womersley (tennis)|also named Dale]] played [[lawn tennis]] competitively, played once in 1910.}}"
        )
        essex_rows = wikipedia_lists.parse_list_wikitext(
            "List of Essex County Cricket Club players", essex_wt, essex_spec, is_track_a=True
        )
        self.assertEqual(
            [(r.wiki_target, r.display_name, r.start_year) for r in essex_rows],
            [(None, "Alexander Meston", 1926), (None, "Dale Womersley", 1910)],
        )

        # 2. <ref>, unpaired <ref>, {{refn}}, unclosed {{efn}}, and [[File:...]] on bullet lines
        mixed_wt = (
            "* Thomas Baker (1930–1932)<ref>Not [[Sam Meston|Other Player]] who played later.</ref>\n"
            "* [[Genuine Cricketer]] (1950–1952)<ref>Brother of [[Wrong Target]].</ref>\n"
            "* Arthur Unpaired (1935)<ref>Unclosed ref mentioning [[Wrong Target]].\n"
            "* Harold Refn (1940–1941){{refn|group=a|Mentioning [[Wrong Refn Target]].}}\n"
            "* George Unclosed (1945){{efn|Unclosed note mentioning [[Wrong Efn Target]].\n"
            "* [[File:Photo 1955.jpg|thumb|caption [[Wrong Caption Target]]]] [[Media Test Player]] (1960)"
        )
        mixed_rows = wikipedia_lists.parse_list_wikitext(
            "List of Essex County Cricket Club players", mixed_wt, essex_spec, is_track_a=True
        )
        self.assertEqual(
            [(r.wiki_target, r.display_name, r.start_year) for r in mixed_rows],
            [
                (None, "Thomas Baker", 1930),
                ("Genuine Cricketer", "Genuine Cricketer", 1950),
                (None, "Arthur Unpaired", 1935),
                (None, "Harold Refn", 1940),
                (None, "George Unclosed", 1945),
                ("Media Test Player", "Media Test Player", 1960),
            ],
        )

    def test_m8_iter6_html_comments_and_xi_club_links(self) -> None:
        # 1. Both live Sanjeewa Silva HTML-comment hijack lines -> wiki_target=None
        auk_spec = wikipedia_lists.classify_list_page_team("List of Auckland representative cricketers")
        cd_spec = wikipedia_lists.classify_list_page_team("List of Central Districts representative cricketers")
        auk_wt = (
            "* Sanjeewa Silva, 2001/02<!--not the cricketer that [[Sanjeewa Silva]] links to-->"
            "{{efn|Born at [[Colombo]] in 1970 and played as a medium-paced bowler.}}"
        )
        cd_wt = (
            "* Sanjeewa Silva, 2000/01<!--not the cricketer that [[Sanjeewa Silva]] links to-->"
            "{{efn|Born at [[Colombo]] in 1970 and played as a medium-paced bowler.}}"
        )
        self.assertEqual(
            [
                (r.wiki_target, r.display_name, r.start_year)
                for r in wikipedia_lists.parse_list_wikitext(
                    "List of Auckland representative cricketers", auk_wt, auk_spec, is_track_a=True
                )
            ],
            [(None, "Sanjeewa Silva", 2001)],
        )
        self.assertEqual(
            [
                (r.wiki_target, r.display_name, r.start_year)
                for r in wikipedia_lists.parse_list_wikitext(
                    "List of Central Districts representative cricketers", cd_wt, cd_spec, is_track_a=True
                )
            ],
            [(None, "Sanjeewa Silva", 2000)],
        )

        # 2. Leading HTML comment (James Logan) & unclosed HTML comment
        eur_spec = wikipedia_lists.classify_list_page_team("List of Europeans first-class cricketers")
        eur_wt = (
            "* <!--redirect from James Logan (Europeans cricketer)-->James Logan"
            "{{efn|Played in [[British India]].}} (1917/18) : J. F. Logan\n"
            "* Arthur Unclosed (1922) <!-- [[Wrong Player]]"
        )
        self.assertEqual(
            [
                (r.wiki_target, r.display_name, r.start_year)
                for r in wikipedia_lists.parse_list_wikitext(
                    "List of Europeans first-class cricketers", eur_wt, eur_spec, is_track_a=True
                )
            ],
            [(None, "James Logan", 1917), (None, "Arthur Unclosed", 1922)],
        )

        # 3. Direct helper comment stripping: _extract_player_from_cell and _parse_year_span
        self.assertEqual(
            wikipedia_lists._extract_player_from_cell(
                "Sanjeewa Silva <!-- not [[Sanjeewa Silva]] -->", allow_unlinked_name=True
            ),
            (None, "Sanjeewa Silva"),
        )
        self.assertEqual(
            wikipedia_lists._extract_player_from_cell(
                "Real Name {{efn|unclosed [[Wrong Player]]", allow_unlinked_name=True
            ),
            (None, "Real Name"),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("John Doe <!-- played 1999 --> 1920"),
            (1920, 1920),
        )
        self.assertEqual(
            wikipedia_lists._parse_year_span("John Doe <!-- 1999"),
            (None, None),
        )

        # 4. 's XI and Club non-person link rejection
        self.assertFalse(wikipedia_lists.is_candidate_player_link("Sir Horatio Mann's XI"))
        self.assertFalse(wikipedia_lists.is_candidate_player_link("White Conduit Club"))
        self.assertFalse(wikipedia_lists.is_candidate_player_link("Lord Frederick Beauclerk's XI"))
        self.assertFalse(wikipedia_lists.is_candidate_player_link("Charles Lennox's XI"))
        eng_spec = wikipedia_lists.classify_list_page_team("List of English cricketers (1787–1825)")
        eng_wt = (
            "* {{dagger}} Abbott ([[Lord Frederick Beauclerk's XI|Lord F. Beauclerk's XI]], 1802–1804)\n"
            "* {{dagger}} Soane ([[Charles Lennox's XI]], 1795)"
        )
        eng_rows = wikipedia_lists.parse_list_wikitext(
            "List of English cricketers (1787–1825)", eng_wt, eng_spec, is_track_a=True
        )
        self.assertEqual(eng_rows, [])
        self.assertTrue(all(r.wiki_target is None for r in eng_rows))

        # 5. Leading-year and title captain lines preserved
        yorks_spec = wikipedia_lists.classify_list_page_team("List of Yorkshire cricket captains")
        baroda_spec = wikipedia_lists.classify_list_page_team("List of Baroda cricketers")
        self.assertEqual(
            [
                (r.wiki_target, r.display_name, r.start_year)
                for r in wikipedia_lists.parse_list_wikitext(
                    "List of Yorkshire cricket captains", "* 1873–1873 [[Joseph Rowbotham]]", yorks_spec, is_track_a=True
                )
            ],
            [("Joseph Rowbotham", "Joseph Rowbotham", 1873)],
        )
        self.assertEqual(
            [
                (r.wiki_target, r.display_name, r.start_year)
                for r in wikipedia_lists.parse_list_wikitext(
                    "List of Baroda cricketers",
                    "* Maharaja of Baroda [[Fatehsinghrao Gaekwad]], 1946/47-1957/58",
                    baroda_spec,
                    is_track_a=True,
                )
            ],
            [("Fatehsinghrao Gaekwad", "Fatehsinghrao Gaekwad", 1946)],
        )

        # 6. {{flagathlete}}, {{cref}}, and media-before-unclosed-template stripping
        essex_spec = wikipedia_lists.classify_list_page_team("List of Essex County Cricket Club players")
        tpl_wt = (
            "* {{flagathlete|[[Wrong Flag]]|IND}} [[Right Flag]] (1960)\n"
            "* John Cref (1932){{cref|a|See [[Wrong Cref]]}}\n"
            "* [[File:Test.jpg|thumb|{{efn|unclosed]] [[Real Media Player]] (1955)"
        )
        self.assertEqual(
            [
                (r.wiki_target, r.display_name, r.start_year)
                for r in wikipedia_lists.parse_list_wikitext(
                    "List of Essex County Cricket Club players", tpl_wt, essex_spec, is_track_a=True
                )
            ],
            [
                ("Right Flag", "Right Flag", 1960),
                (None, "John Cref", 1932),
                ("Real Media Player", "Real Media Player", 1955),
            ],
        )


if __name__ == "__main__":
    unittest.main()
