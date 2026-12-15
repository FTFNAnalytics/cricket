"""Unit tests for Wave 1-3 open-licensed & public-domain expansion adapters."""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from cricket_scrapers.adapters import (
    internet_archive_pd,
    wikidata_bulk,
    wikipedia_infobox,
    wikipedia_lists,
)
from cricket_scrapers.cache import SnapshotCache


class TestWikidataP106OnlyAndProseFallback(unittest.TestCase):
    def test_wikidata_p106_only_slice_captures_unindexed_cricketers_and_sitelinks(self) -> None:
        def _fake_sparql(query: str, cache: SnapshotCache, force: bool = False, **kwargs):
            if "FILTER NOT EXISTS { ?item wdt:P2697 [] . }" in query and "FILTER NOT EXISTS { ?item wdt:P2698 [] . }" in query:
                if "rdfs:label ?label" in query:
                    return [
                        {
                            "item": {"value": "http://www.wikidata.org/entity/Q777001"},
                            "gender": {"value": "http://www.wikidata.org/entity/Q6581072"},
                            "label": {"value": "Asha Kumari"},
                            "lang": {"value": "en"},
                        }
                    ]
                if "schema:isPartOf" in query:
                    return [
                        {
                            "item": {"value": "http://www.wikidata.org/entity/Q777001"},
                            "title": {"value": "Asha Kumari (cricketer)"},
                        }
                    ]
                if "wdt:P27 ?c" in query:
                    return [
                        {
                            "item": {"value": "http://www.wikidata.org/entity/Q777001"},
                            "c": {"value": "http://www.wikidata.org/entity/Q668"},
                        }
                    ]
            if "VALUES ?e" in query:
                return [{"e": {"value": "http://www.wikidata.org/entity/Q668"}, "eLabel": {"value": "India"}}]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=_fake_sparql):
                res = wikidata_bulk.fetch_bulk_cricketer_registry(cache=cache)

        by_qid = {p.external_ids["wikidata"]: p for p in res.people}
        self.assertIn("Q777001", by_qid)
        self.assertEqual(by_qid["Q777001"].full_name, "Asha Kumari")
        self.assertEqual(by_qid["Q777001"].gender, "women")
        self.assertEqual(by_qid["Q777001"].nationality, "India")
        self.assertEqual(res.p106_only_sitelink_count, 1)
        self.assertEqual(res.enwiki_sitelinks["Q777001"], "Asha Kumari (cricketer)")

    def test_wikipedia_prose_fallback_extracts_role_style_and_respects_infobox_precedence(self) -> None:
        stub_wk = "'''Arthur Jones''' (1880–1940) was an English cricketer who played as a wicket-keeper for Surrey."
        parsed_wk = wikipedia_infobox.parse_cricketer_page("Q99001", "Arthur Jones", stub_wk)
        self.assertIsNotNone(parsed_wk)
        assert parsed_wk is not None
        self.assertEqual(parsed_wk.enrichment.role, "wicketkeeper")
        self.assertEqual(parsed_wk.enrichment.nationality, "England")

        stub_bat = "'''Ravi Verma''' is an Indian cricketer. He is a left-handed batsman."
        parsed_bat = wikipedia_infobox.parse_cricketer_page("Q99002", "Ravi Verma", stub_bat)
        assert parsed_bat is not None
        self.assertEqual(parsed_bat.enrichment.role, "batter")
        self.assertEqual(parsed_bat.enrichment.batting_hand, "Left-hand bat")
        self.assertEqual(parsed_bat.enrichment.nationality, "India")

        stub_occ_wk = "'''Sam Patel''' is a right-handed batsman and occasional wicket-keeper who bowled right-arm offbreak."
        bat, bowl, role, _ = wikipedia_infobox._extract_prose_bio_hints(stub_occ_wk)
        self.assertEqual(bat, "Right-hand bat")
        self.assertEqual(bowl, "Right-arm offbreak")
        self.assertNotEqual(role, "wicketkeeper")


class TestWikipediaListsAdapter(unittest.TestCase):
    def test_classify_list_page_team_and_exclusions(self) -> None:
        yorks = wikipedia_lists.classify_list_page_team("List of Yorkshire County Cricket Club players")
        self.assertIsNotNone(yorks)
        assert yorks is not None
        self.assertEqual(yorks.team_slug, "yorkshire")
        self.assertEqual(yorks.competition_slug, "county-championship")
        self.assertEqual(yorks.country, "England")
        self.assertEqual(yorks.gender, "men")

        vic = wikipedia_lists.classify_list_page_team("List of Victoria first-class cricketers")
        assert vic is not None
        self.assertEqual(vic.team_slug, "victoria")
        self.assertEqual(vic.competition_slug, "sheffield-shield")

        # Exclude international cap lists and records/centuries
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of England Test cricketers"))
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of Test cricket triple centuries"))

    def test_historical_name_validator_rejects_places_and_noise(self) -> None:
        self.assertTrue(wikipedia_lists.is_valid_historical_person_name("E. Scriven"))
        self.assertTrue(wikipedia_lists.is_valid_historical_person_name("Thomas Snow"))
        self.assertTrue(wikipedia_lists.is_valid_historical_person_name("T. P. Kesavan"))
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("Eden Gardens"))
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("The Canberra Times"))
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("Yorkshire County Cricket Club"))
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("1924 Season"))

    def test_parse_list_wikitext_bullets_and_wikitables(self) -> None:
        spec = wikipedia_lists.classify_list_page_team("List of Yorkshire County Cricket Club players")
        sample = """
* [[Herbert Sutcliffe]] (1919–1945)
* [[Missing Historical Cricketer]] (1884–1889)
* E. Scriven (1893)
{| class="wikitable"
|-
| {{sortname|Len|Hutton}} || 1934–1955
|}
"""
        rows = wikipedia_lists.parse_list_wikitext("List of Yorkshire County Cricket Club players", sample, spec, True)
        names = [r.display_name for r in rows]
        self.assertIn("Herbert Sutcliffe", names)
        self.assertIn("Missing Historical Cricketer", names)
        self.assertIn("E. Scriven", names)
        self.assertIn("Len Hutton", names)


class TestInternetArchivePdOcrAdapter(unittest.TestCase):
    def test_ocr_name_hygiene_rejects_corrupted_and_non_person_tokens(self) -> None:
        self.assertEqual(internet_archive_pd.clean_and_validate_ocr_name("T.   B.   King"), "T. B. King")
        self.assertEqual(internet_archive_pd.clean_and_validate_ocr_name("W. N, Morice"), "W. N. Morice")
        self.assertEqual(internet_archive_pd.clean_and_validate_ocr_name("Geo. H. Casey"), "Geo H. Casey")
        # Reject OCR Roman numeral II, digits, consonant soup, stopwords, places, and OCR typos
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("E. II. Bohlen"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("J. 5mith"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("A. Grtk"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("Batting Averages"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("Germantown Club"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("E. S. Cadburv"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("F. J. V. Ilopley"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("Rideau Hall"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("Warten Street"))

    def test_parse_ocr_text_extracts_all_three_verified_patterns(self) -> None:
        sample = """
BATTING AVERAGES 1898
T. B. King, Belmont
J. A. Lester, Merion
BOWLING AVERAGES 1898
P. H. Clark, Germantown
SCORES
A. Cadogan, lbw. b Saxon
H. Best, c Shearing, b Redman
1 Henry, W. A. 19 34 0 879
2 Saunders, D. W. 16 28 2 613
"""
        extracted = internet_archive_pd.parse_ocr_text(sample, "spaldingsofficia08flan", 1898, "United States")
        by_name = {p.full_name: p for p in extracted}
        self.assertIn("T. B. King", by_name)
        self.assertTrue(by_name["T. B. King"].club_verified)
        self.assertEqual(by_name["T. B. King"].team_slug, "belmont-cricket-club")
        self.assertEqual(by_name["T. B. King"].role_hint, "batter")
        self.assertIn("P. H. Clark", by_name)
        self.assertEqual(by_name["P. H. Clark"].team_slug, "germantown-cricket-club")
        self.assertEqual(by_name["P. H. Clark"].role_hint, "bowler")
        self.assertIn("A. Cadogan", by_name)
        self.assertFalse(by_name["A. Cadogan"].club_verified)
        self.assertIn("H. Best", by_name)
        self.assertIn("W. A. Henry", by_name)
        self.assertIn("D. W. Saunders", by_name)

    def test_run_emits_roster_only_and_respects_homonym_era_guard(self) -> None:
        sample = """
BATTING AVERAGES 1898
T. B. King, Belmont
J. A. Lester, Merion
SCORES
G. Typo, b Smith
R. Repeat, b Smith
R. Repeat, c Jones b Brown
"""
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", return_value=sample):
                res = internet_archive_pd.run(
                    cache=cache,
                    existing_norm_names={"john lester": [1895]},  # First-initial + surname collision within 60y -> skip!
                    volumes=[("spaldingsofficia08flan", 1898, "United States", "Spalding 1898")],
                )
        names = [p.full_name for p in res.people]
        self.assertEqual(names, ["R. Repeat", "T. B. King"])
        self.assertTrue(all(ps.matches == 0 for ps in res.player_seasons))
        self.assertEqual(res.competition_seasons[0].coverage_status, "roster_only")


if __name__ == "__main__":
    unittest.main()
