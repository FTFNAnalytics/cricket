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

    def test_m7_wikipedia_lists_exclusions_and_known_guards(self) -> None:
        leaked = [
            "List of Southampton F.C. players (1–24 appearances)",
            "List of Darlington F.C. players (25–99 appearances)",
            "List of Cardiff City F.C. players (1–24 appearances)",
            "List of museums in Somerset",
            "List of British Pakistanis",
            "List of British Muslims",
            "List of people from Northumberland",
            "List of people from Yorkshire",
            "List of University of Kent people",
            "List of 2020 Indian Premier League personnel changes",
            "List of 2008 Indian Premier League auctions and personnel signings",
            "List of Australian rules footballers and cricketers",
            "List of presidents of Surrey County Cricket Club",
        ]
        for title in leaked:
            self.assertIsNone(wikipedia_lists.classify_list_page_team(title), f"Expected exclusion for {title!r}")
            self.assertTrue(wikipedia_lists._is_excluded_list_title(title), f"Expected squad exclusion for {title!r}")

        self.assertFalse(wikipedia_lists._is_excluded_list_title("2024 Indian Premier League squads"))
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("Exmoor Classic Car Museum"))
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("Montacute TV Radio Toy Museum"))

        cs = wikipedia_lists.classify_list_page_team("List of Combined Services cricketers")
        self.assertIsNotNone(cs)
        assert cs is not None
        self.assertEqual(cs.team_slug, "combined-services-cricket-team")
        self.assertEqual(cs.country, "England")
        self.assertEqual(cs.competition_slug, "english-university-and-mcc-cricket")

        self.assertEqual(
            wikipedia_lists.KNOWN_MISLINKED_T20I_CAP_LINKS,
            frozenset(
                {
                    ("Q21621685", "Nepal"),
                    ("Q2508461", "Afghanistan"),
                    ("Q3348188", "United Arab Emirates"),
                    ("Q3535071", "United Arab Emirates"),
                    ("Q27050125", "Bangladesh"),
                }
            ),
        )

    def test_m7_ia_pd_volume_list_stopwords_blurbs_and_country_scoping(self) -> None:
        idents = {v[0] for v in internet_archive_pd.PUBLIC_DOMAIN_VOLUMES}
        self.assertNotIn("page0009", idents)
        self.assertGreaterEqual(len(internet_archive_pd.PUBLIC_DOMAIN_VOLUMES), 45)

        rejected = [
            "Baden Gardens", "Burmese Pagoda", "Bell Phone", "Bulletin Building",
            "Evening Telegram", "Foot Ball", "General Electrics", "Junior Coach",
            "Pall Mall", "Pratt Institute", "Ridewu Hall", "Western Market",
            "Publication Office", "Christ Church",
        ]
        for name in rejected:
            self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name(name), f"Should reject {name!r}")

        blurbs = """
Melville E. Stone, New York, General Manager Associated Press: — "Great book"
Joseph H. Vila, New York Sun : — "I have read"
George C. Rice, Chicago Journal: — "I have read"
Robert Adamson, New York, writing from the office of Mayor Gaynor, says: — "Giants"
W. W. Armstrong, Victoria 48
83 Pall Mall, London, S. W.
H. Gillespie, Victoria vs. Albion, at Victoria, B. C.
T. Bolitho, Oxford University
F. Morcom, Cambridge University
"""
        us_rows = {p.full_name: p for p in internet_archive_pd.parse_ocr_text(blurbs, "spaldingsofficia06flan", 1896, "United States")}
        for bad in ("Melville E. Stone", "Joseph H. Vila", "George C. Rice", "Robert Adamson", "W. W. Armstrong", "Pall Mall"):
            self.assertNotIn(bad, us_rows)
        self.assertEqual(us_rows["H. Gillespie"].team_slug, "victoria-bc-cricket-club")
        self.assertEqual(us_rows["H. Gillespie"].country, "Canada")
        self.assertEqual(us_rows["T. Bolitho"].team_slug, "oxford-university-cricket-club")
        self.assertEqual(us_rows["F. Morcom"].team_slug, "cambridge-university-cricket-club")

        eng_rows = {
            p.full_name: p
            for p in internet_archive_pd.parse_ocr_text("H. F. Boyle, Victoria.", "cricketwgg00gracuoft", 1891, "England")
        }
        self.assertEqual(eng_rows["H. F. Boyle"].country, "Australia")
        self.assertEqual(eng_rows["H. F. Boyle"].team_slug, "victoria")

        for kept in ("C. Zug", "R. Zug", "G. C. B. Llewellyn", "Archie Gunn", "Montgomery Harris", "Spencer Meade"):
            self.assertIsNotNone(internet_archive_pd.clean_and_validate_ocr_name(kept), f"Should accept {kept!r}")

    def test_m7_hocr_per_occurrence_gate_and_fuzzy_collapse(self) -> None:
        sample_hocr = """
<span class='ocr_line' id='l1'>
  <span class='ocrx_word' title='bbox 1 1 2 2; x_wconf 88'>F.</span>
  <span title='bbox 3 1 5 2; x_wconf 56' class='ocrx_word'>Driscoll,</span>
  <span class='ocrx_word' title='bbox 6 1 9 2; x_wconf 80'>Belmont</span>
</span>
<span class='ocr_line' id='l2'>
  <span class='ocrx_word' title='bbox 1 1 2 2; x_wconf 88'>F.</span>
  <span class='ocrx_word' title='bbox 3 1 5 2; x_wconf 11'>Drlsooll,</span>
  <span class='ocrx_word' title='bbox 6 1 9 2; x_wconf 80'>Belmont</span>
</span>
<span class='ocr_line' id='l3'>
  <span class='ocrx_word' title='bbox 1 1 2 2; x_wconf 90'>H.</span>
  <span class='ocrx_word' title='bbox 3 1 4 2; x_wconf 90'>T.</span>
  <span class='ocrx_word' title='bbox 5 1 8 2; x_wconf 31'>Why,</span>
  <span class='ocrx_word' title='bbox 9 1 12 2; x_wconf 80'>Merion</span>
</span>
<span class='ocr_line' id='l4'>
  <span class='ocrx_word' title='bbox 1 1 5 2; x_wconf 56'>why</span>
</span>
"""
        hlines = internet_archive_pd.parse_hocr_lines(sample_hocr)
        self.assertEqual(len(hlines), 4)
        parsed = internet_archive_pd.parse_ocr_text("", "spaldingsofficia05flan", 1895, "United States", hocr_lines=hlines)
        names = [p.full_name for p in parsed]
        self.assertEqual(names, ["F. Driscoll"])

        def _mk(nm: str, norm: str, yr: int, occ: int, csum: float, ccnt: int) -> internet_archive_pd.OcrExtractedPlayer:
            return internet_archive_pd.OcrExtractedPlayer(
                full_name=nm, normalized_name=norm, team_slug="belmont-cricket-club", team_name="Belmont",
                country="United States", season_year=yr, role_hint="batter", source_identifier="x", source_url="u",
                club_verified=True, occurrences=occ, conf_sum=csum, conf_count=ccnt,
            )

        collapsed = internet_archive_pd.collapse_ocr_near_duplicates(
            {
                "m hitchen": _mk("M. Hitchen", "m hitchen", 1895, 5, 350.0, 5),
                "m hltchen": _mk("M. Hltchen", "m hltchen", 1895, 1, 20.0, 1),
                "j r vetterlein": _mk("J. R. Vetterlein", "j r vetterlein", 1892, 4, 240.0, 4),
                "j r betterlein": _mk("J. R. Betterlein", "j r betterlein", 1892, 1, 25.0, 1),
                "a e smith": _mk("A. E. Smith", "a e smith", 1895, 3, 210.0, 3),
                "a b smith": _mk("A. B. Smith", "a b smith", 1895, 3, 210.0, 3),
                "c zug": _mk("C. Zug", "c zug", 1915, 2, 140.0, 2),
                "c bug": _mk("C. Bug", "c bug", 1915, 1, 70.0, 1),
            }
        )
        self.assertEqual(
            set(collapsed.keys()),
            {"m hitchen", "j r vetterlein", "a e smith", "a b smith", "c zug", "c bug"},
        )


class TestM7Iter2Regressions(unittest.TestCase):
    def _mk_player(
        self,
        nm: str,
        norm: str,
        *,
        country: str = "United States",
        yr: int = 1895,
        occ: int = 1,
        mean_conf: float = 90.0,
        conf_count: int | None = None,
        club_verified: bool = True,
    ) -> internet_archive_pd.OcrExtractedPlayer:
        cc = occ if conf_count is None else conf_count
        csum = float(cc * mean_conf) if cc > 0 else 0.0
        return internet_archive_pd.OcrExtractedPlayer(
            full_name=nm,
            normalized_name=norm,
            team_slug="belmont-cricket-club",
            team_name="Belmont",
            country=country,
            season_year=yr,
            role_hint="batter",
            source_identifier="x",
            source_url="u",
            club_verified=club_verified,
            occurrences=occ,
            conf_sum=csum,
            conf_count=cc,
        )

    def test_collapse_preserves_distinct_contemporaries_and_country_year_boundaries(self) -> None:
        distinct = {
            "j clark": self._mk_player("J. Clark", "j clark", occ=5, mean_conf=92),
            "j clarke": self._mk_player("J. Clarke", "j clarke", occ=4, mean_conf=91),
            "r walker": self._mk_player("R. Walker", "r walker", occ=3, mean_conf=95),
            "r walter": self._mk_player("R. Walter", "r walter", occ=2, mean_conf=94),
            "j a smith": self._mk_player("J. A. Smith", "j a smith", occ=5, mean_conf=90),
            "j smith": self._mk_player("J. Smith", "j smith", occ=3, mean_conf=90),
            "john martin": self._mk_player("John Martin", "john martin", occ=4, mean_conf=90),
            "james marten": self._mk_player("James Marten", "james marten", occ=3, mean_conf=90),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(distinct)), set(distinct))

        # Cross-country and >10 year gap must not collapse even with 1x low-conf typo
        cross_country = {
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", country="England", occ=5, mean_conf=90),
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", country="United States", occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(cross_country)), set(cross_country))

        gap_11 = {
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", yr=1890, occ=5, mean_conf=90),
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", yr=1901, occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(gap_11)), set(gap_11))

        gap_10 = {
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", yr=1890, occ=5, mean_conf=90),
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", yr=1900, occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(gap_10)), {"m hitchen"})

    def test_collapse_chain_triple_bridge_safety_and_djvu_vs_hocr_ranking(self) -> None:
        chain = {
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", occ=3, mean_conf=90),
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", occ=2, mean_conf=45),
            "m hitehcn": self._mk_player("M. Hitehcn", "m hitehcn", occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(chain)), {"m hitchen"})

        # Bridge typo (ed=1 to both high-conf players) must NOT merge two distinct high-conf players
        bridge = {
            "j clark": self._mk_player("J. Clark", "j clark", occ=5, mean_conf=92),
            "j clask": self._mk_player("J. Clask", "j clask", occ=4, mean_conf=91),
            "j clsrk": self._mk_player("J. Clsrk", "j clsrk", occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(bridge)), {"j clark", "j clask"})

        # Unmeasured djvu.txt default (50.0, conf_count=0) must NOT outrank measured hOCR (49.0, conf_count=1)
        djvu_vs_hocr = {
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", occ=1, mean_conf=50.0, conf_count=0),
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", occ=3, mean_conf=49.0, conf_count=3),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(djvu_vs_hocr)), {"m hitchen"})

        equal_occ = {
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", occ=1, mean_conf=50.0, conf_count=0),
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", occ=1, mean_conf=49.0, conf_count=1),
        }
        ordered_keys = list(internet_archive_pd.collapse_ocr_near_duplicates(equal_occ).keys())
        self.assertEqual(ordered_keys[0], "m hitchen")

    def test_hocr_parser_nested_tags_multiclass_caption_and_missing_wconf(self) -> None:
        html_doc = """
<div class='ocr_page'>
  <p class='ocr_par'>
    <span class='ocr_line ocr_header'>
      <span class='ocrx_word' title='bbox 1 1 2 2; x_wconf 90'><b>F.</b></span>
      <span class='ocrx_word' title='bbox 3 1 5 2; x_wconf 70'><em><span class='ocrx_cinfo'>Driscoll,</span></em></span>
      <span class='ocrx_word' title='bbox 6 1 9 2; x_wconf 85'><strong>Belmont</strong></span>
    </span>
    <span class='ocr_caption'>
      <span class='ocrx_word' title='bbox 1 3 5 4; x_wconf 95'>Caption</span>
    </span>
    <span class='ocr_line'>
      <span class='ocrx_word' title='bbox 1 5 2 6'>A.</span>
      <span class='ocrx_word' title='bbox 3 5 4 6; x_wconf 90'>B.</span>
      <span class='ocrx_word' title='bbox 5 5 8 6; x_wconf 90'>Smith,</span>
      <span class='ocrx_word' title='bbox 9 5 12 6; x_wconf 85'>Yorkshire</span>
    </span>
    <span class='ocr_line'>
      <span class='ocrx_word' title='bbox 1 7 2 8; x_wconf 90'>C.</span>
      <span class='ocrx_word' title='bbox 3 7 6 8'>Jones,</span>
      <span class='ocrx_word' title='bbox 7 7 10 8; x_wconf 85'>Surrey</span>
    </span>
  </p>
</div>
"""
        lines = internet_archive_pd.parse_hocr_lines(html_doc)
        self.assertEqual(len(lines), 3)
        self.assertNotIn("Caption", lines[0][0])
        self.assertEqual(lines[0][0], "F. Driscoll, Belmont")
        self.assertEqual(lines[1][1][0], ("A.", -1))
        self.assertEqual(lines[2][1][1], ("Jones,", -1))

        parsed = internet_archive_pd.parse_ocr_text("", "annalscricketar00readgoog", 1895, "England", hocr_lines=lines)
        by_name = {p.full_name: p for p in parsed}
        self.assertIn("F. Driscoll", by_name)
        # Missing x_wconf on initial preserves "A." instead of mutating to "B. Smith"
        self.assertIn("A. B. Smith", by_name)
        self.assertNotIn("B. Smith", by_name)
        # Missing x_wconf (-1) on matched surname fails closed
        self.assertNotIn("C. Jones", by_name)

        # Unclosed ocr_line followed immediately by sibling ocr_caption must not bleed Caption
        unclosed = (
            "<span class='ocr_line'><span class='ocrx_word' title='x_wconf 90'>J.</span>"
            "<span class='ocrx_word' title='x_wconf 80'>Smith,</span>"
            "<span class='ocrx_word' title='x_wconf 85'>Yorkshire</span>"
            "<span class='ocr_caption'><span class='ocrx_word' title='x_wconf 95'>Caption</span></span>"
        )
        u_lines = internet_archive_pd.parse_hocr_lines(unclosed)
        self.assertEqual(len(u_lines), 1)
        self.assertEqual(u_lines[0][0], "J. Smith, Yorkshire")

    def test_surname_hocr_conf_same_line_collision_split_and_fail_closed(self) -> None:
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "T. Why", [("why", 90), ("T.", 90), ("Why,", 31), ("Yorkshire", 90)]
            ),
            31,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Smith", [("J.", 90), ("Smith", 90), ("and", 90), ("T.", 90), ("Smith,", 31)]
            ),
            31,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "F. Driscoll", [("F.", 90), ("Dris", 10), ("coll,", 10), ("Belmont", 80)]
            ),
            10,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "A. O'Brien", [("A.", 90), ("O'", 90), ("Brien,", 31), ("Yorkshire", 90)]
            ),
            31,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Smith-Jones", [("J.", 90), ("Smith-", 85), ("Jones,", 25), ("Surrey", 90)]
            ),
            25,
        )

        # Span-exact check for "J. Bell, Bell Club" (player surname vs repeated club word)
        bell_low_sur = internet_archive_pd.parse_ocr_text(
            "",
            "annalscricketar00readgoog",
            1895,
            "England",
            hocr_lines=[("J. Bell, Yorkshire", [("J.", 90), ("Bell,", 10), ("Yorkshire", 90)])],
        )
        self.assertEqual(bell_low_sur, [])

        # Split surname passed with joined text & missing/unresolvable conf fail closed when hocr_lines is active
        split_and_unmapped = [
            ("F. Driscoll, Belmont", [("F.", 90), ("Dris", 10), ("coll,", 10), ("Belmont", 80)]),
            ("A. O'Brien, Yorkshire", [("A.", 90), ("O'", 90), ("Brien,", 31), ("Yorkshire", 90)]),
            ("J. Smith-Jones, Surrey", [("J.", 90), ("Smith-", 85), ("Jones,", 25), ("Surrey", 90)]),
            ("G. Unmapped, Kent", [("G.", 90), ("Other", 90), ("Kent", 90)]),
            ("H. Good, Surrey", []),
        ]
        parsed = internet_archive_pd.parse_ocr_text(
            "", "annalscricketar00readgoog", 1895, "England", hocr_lines=split_and_unmapped
        )
        self.assertEqual(parsed, [])

        # Direct span-exact test distinguishing player "Bell," from club "Bell"
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Bell",
                [("J.", 90), ("Bell,", 31), ("Bell", 90), ("Club", 90)],
                surname_span=(3, 7),
                line_text="J. Bell, Bell Club",
            ),
            31,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Bell",
                [("J.", 90), ("Bell,", 90), ("Bell", 10), ("Club", 90)],
                surname_span=(3, 7),
                line_text="J. Bell, Bell Club",
            ),
            90,
        )

    def test_oxford_cambridge_scoping_street_press_and_symmetric_role_upgrade(self) -> None:
        self.assertEqual(internet_archive_pd.parse_ocr_text("W. Smith, Oxford Street", "x", 1895, "England"), [])
        self.assertEqual(internet_archive_pd.parse_ocr_text("W. Smith, Cambridge Rd.", "x", 1895, "England"), [])
        self.assertEqual(internet_archive_pd.parse_ocr_text("Clarendon Press, Oxford", "x", 1895, "England"), [])
        self.assertEqual(internet_archive_pd.parse_ocr_text("J. Welch, Cambridge 5 0 30 53", "americancricketa01flan", 1892, "United States"), [])
        self.assertEqual(internet_archive_pd.parse_ocr_text("A. Smith, Cambridge.", "canadiancrickete00phil", 1876, "Canada"), [])

        eng_ox = internet_archive_pd.parse_ocr_text("H. Smith, Oxford", "annalscricketar00readgoog", 1895, "England")
        self.assertEqual(eng_ox[0].team_slug, "oxford-university-cricket-club")
        eng_cam = internet_archive_pd.parse_ocr_text("H. Jones, Cambridge", "annalscricketar00readgoog", 1895, "England")
        self.assertEqual(eng_cam[0].team_slug, "cambridge-university-cricket-club")

        us_ox_u = internet_archive_pd.parse_ocr_text("T. Bolitho, Oxford University", "spaldingsofficia02flan", 1892, "United States")
        self.assertEqual(us_ox_u[0].team_slug, "oxford-university-cricket-club")
        ca_cam_u = internet_archive_pd.parse_ocr_text("F. Morcom, Cambridge University", "canadiancrickete00phil", 1876, "Canada")
        self.assertEqual(ca_cam_u[0].team_slug, "cambridge-university-cricket-club")

        # Bowler volume followed by batter volume must upgrade symmetrically to all_rounder
        vol_bowl = "BOWLING AVERAGES 1895\nH. Symm, Yorkshire\n"
        vol_bat = "BATTING AVERAGES 1896\nH. Symm, Yorkshire\n"
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", side_effect=[vol_bowl, vol_bat]):
                res = internet_archive_pd.run(
                    cache=cache,
                    volumes=[
                        ("vol1", 1895, "England", "Vol 1"),
                        ("vol2", 1896, "England", "Vol 2"),
                    ],
                )
        self.assertEqual(len(res.people), 1)
        self.assertEqual(res.people[0].role, "all_rounder")

    def test_wikipedia_lists_iter2_exclusions_t20i_link_filter_and_unseen_mislink_guard(self) -> None:
        rejected_titles = [
            "List of England cricket team coaches",
            "List of Australia cricket team selectors",
            "List of India cricket team managers",
            "List of England cricket team physiotherapists",
            "List of India national field hockey team captains",
            "List of Australia women's soccer captains",
            "List of captains of England",
            "List of Liverpool captains",
            "List of Chelsea captains",
            "List of Scottish Premiership captains",
            "List of A. F. C. Bournemouth players",
            "List of AFC Wimbledon players",
            "List of FC Barcelona players",
            "List of Lancashire County Cricket Club presidents",
            "List of Surrey County Cricket Club chairmen",
            "List of 2025 Indian Premier League auctions",
            "List of field hockey players and cricketers",
            "List of Olympic athletes and cricketers",
            "List of classic car collectors and cricketers",
        ]
        for title in rejected_titles:
            self.assertIsNone(wikipedia_lists.classify_list_page_team(title), f"Expected None for {title!r}")
            self.assertFalse(wikipedia_lists._is_cricket_list_title(title), f"Expected False for {title!r}")

        accepted_titles = [
            "List of Yorkshire County Cricket Club players",
            "List of Cumberland County Cricket Club List A players",
            "List of Victoria first-class cricketers",
            "List of England Twenty20 International cricketers",
            "List of England T20I cricketers",
            "List of India women's Twenty20 International cricketers",
            "List of England T20I cricket captains",
            "List of Combined Services cricketers",
            "List of Combined Services (India) cricketers",
            "List of Derbyshire County Cricket Club captains",
        ]
        for title in accepted_titles:
            self.assertIsNotNone(wikipedia_lists.classify_list_page_team(title), f"Expected spec for {title!r}")
        # National Test/ODI captain lists are handled by wikipedia_caps.py and must NOT emit bogus domestic specs
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of England Test cricket captains"))
        self.assertTrue(wikipedia_lists._is_cricket_list_title("List of Indian Premier League captains"))
        self.assertFalse(wikipedia_lists._is_excluded_list_title("2024 Indian Premier League squads"))

        t20i_spec = wikipedia_lists.classify_list_page_team("List of England T20I cricketers")
        assert t20i_spec is not None
        self.assertEqual(t20i_spec.competition_slug, "icc-t20i-caps-archive")
        self.assertEqual(t20i_spec.format, "t20i")
        self.assertEqual(t20i_spec.gender, "men")

        cs_eng = wikipedia_lists.classify_list_page_team("List of Combined Services cricketers")
        assert cs_eng is not None
        self.assertEqual(cs_eng.country, "England")
        cs_ind = wikipedia_lists.classify_list_page_team("List of Combined Services (India) cricketers")
        assert cs_ind is not None
        self.assertEqual(cs_ind.country, "India")

        # Option 1 (recall-first): reject unambiguous club shapes in the pre-filter (unspaced AFC/RFC/A.F.C./R.F.C.,
        # trailing F.C./F. C./FC, hyphenated FC-, glued F.C.<Letter>). Exact shape collisions like
        # "FC Muniz" vs "FC Barcelona", "F.C. Holland" vs "F.C. Porto", and "A. F. C. Tollemache" vs
        # "A. F. C. Bournemouth" cannot be split by a stateless regex without hardcoding names; list titles
        # remain blocked by _EXCLUDED_LIST_TITLE_RE and links are semantically gated by Wikidata Q5+Q12299841.
        for bad_link in ("AFC Wimbledon", "Sheffield F.C.", "RFC Liege", "FC-Barcelona", "A.F.C.Bournemouth"):
            self.assertFalse(wikipedia_lists.is_candidate_player_link(bad_link), f"Should reject {bad_link!r}")

        # Track B coach list must NOT promote to Track A, and unseen Q21621685 on Nepal T20I must NOT emit PersonRecord
        nepal_title = "List of Nepal Twenty20 International cricketers"
        coach_title = "List of England cricket team coaches"
        wikitexts = {
            nepal_title: "* [[Rashid Khan]] (2019–2020)\n* [[Legit Nepal Player]] (2019–2020)\n",
            coach_title: "* [[Duncan Fletcher]] (1999–2007)\n",
        }
        resolved = {
            "Rashid Khan": ("Q21621685", "Rashid Khan"),
            "Legit Nepal Player": ("Q99999991", "Legit Nepal Player"),
            "Duncan Fletcher": ("Q99999994", "Duncan Fletcher"),
        }
        wd_ents = {
            "Q21621685": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Rashid Khan"}}},
            "Q99999991": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Legit Nepal Player"}}},
            "Q99999994": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Duncan Fletcher"}}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(wikipedia_lists, "_discover_category_pages", return_value=[nepal_title]),
                mock.patch.object(wikipedia_lists, "_discover_squad_pages", return_value=[coach_title]),
                mock.patch.object(wikipedia_lists, "_fetch_wikitext_batches", return_value=wikitexts),
                mock.patch.object(wikipedia_lists, "_resolve_pageprops_batches", return_value=(resolved, set())),
                mock.patch.object(
                    wikipedia_lists,
                    "_fetch_wikidata_entities_batch",
                    side_effect=lambda qids, *a, **kw: {q: wd_ents[q] for q in qids if q in wd_ents},
                ),
            ):
                res = wikipedia_lists.run(cache=cache, existing_qids=set())

        emitted_qids = {p.external_ids.get("wikidata") for p in res.people}
        self.assertNotIn("Q21621685", emitted_qids)
        self.assertIn("Q99999991", emitted_qids)
        self.assertEqual(res.track_a_lists_parsed, 1)
        self.assertEqual(res.track_b_squads_parsed, 1)
        self.assertEqual({ps.team_slug for ps in res.player_seasons}, {"nepal"})
        self.assertNotIn("Q21621685", res.new_enwiki_sitelinks)


class TestM7Iter3Regressions(unittest.TestCase):
    def _mk_player(
        self,
        nm: str,
        norm: str,
        *,
        country: str = "United States",
        yr: int = 1895,
        occ: int = 1,
        mean_conf: float = 90.0,
        conf_count: int | None = None,
        club_verified: bool = True,
    ) -> internet_archive_pd.OcrExtractedPlayer:
        cc = occ if conf_count is None else conf_count
        csum = float(cc * mean_conf) if cc > 0 else 0.0
        return internet_archive_pd.OcrExtractedPlayer(
            full_name=nm,
            normalized_name=norm,
            team_slug="philadelphia-cricket-club",
            team_name="Philadelphia Cricket Club",
            country=country,
            season_year=yr,
            role_hint="batter",
            source_identifier="x",
            source_url="u",
            club_verified=club_verified,
            occurrences=occ,
            conf_sum=csum,
            conf_count=cc,
        )

    def test_restored_db_lists_demonyms_and_international_from_lists(self) -> None:
        expected = [
            (
                "List of Cambridge UCCE & MCCU players",
                "cambridge-mcc-university",
                "England",
                "english-university-and-mcc-cricket",
            ),
            (
                "List of Jamaican representative cricketers",
                "jamaican",
                "West Indies",
                "west-indies-first-class-championship",
            ),
            (
                "List of Rhodesian representative cricketers",
                "rhodesian",
                "Zimbabwe",
                "zimbabwe-logan-cup",
            ),
            (
                "List of South Australian representative cricketers",
                "south-australian",
                "Australia",
                "sheffield-shield",
            ),
            (
                "List of Tasmanian representative cricketers",
                "tasmanian",
                "Australia",
                "sheffield-shield",
            ),
            (
                "List of international cricketers from Barbados",
                "barbados",
                "West Indies",
                "west-indies-first-class-championship",
            ),
            (
                "List of international cricketers from Guyana",
                "guyana",
                "West Indies",
                "west-indies-first-class-championship",
            ),
            (
                "List of international cricketers from Hampshire",
                "hampshire",
                "England",
                "county-championship",
            ),
            (
                "List of international cricketers from Jamaica",
                "jamaica",
                "West Indies",
                "west-indies-first-class-championship",
            ),
            (
                "List of international cricketers from Trinidad and Tobago",
                "trinidad-and-tobago",
                "West Indies",
                "west-indies-first-class-championship",
            ),
        ]
        for title, team_slug, country, comp_slug in expected:
            self.assertFalse(wikipedia_lists._is_excluded_list_title(title), title)
            self.assertTrue(wikipedia_lists._is_cricket_list_title(title), title)
            spec = wikipedia_lists.classify_list_page_team(title)
            self.assertIsNotNone(spec, f"Expected spec for {title!r}")
            assert spec is not None
            self.assertEqual((spec.team_slug, spec.country, spec.competition_slug), (team_slug, country, comp_slug))

        # Word-boundary demonyms must NOT resurrect Comilla Victorians->Australia or IPL captains->ranji-trophy
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of Comilla Victorians cricketers"))
        self.assertIsNone(wikipedia_lists.classify_list_page_team("List of Indian Premier League captains"))

    def test_club_abbr_option1_preserves_real_players_and_gates_clubs_in_titles_and_wikidata(self) -> None:
        must_accept = [
            "E. F. C. Hampson",
            "FC Bertwistle",
            "F. C. Brewster",
            "FC Ellingworth",
            "F. C. Gautier",
            "FC Muniz",
            "F. C. Sharpless",
            "F. C. Smith",
            "W. F. C. Sellers",
            "F. C. Toone",
            "F. C. Holland",
            "F. C. Cobden",
            "F. C. Hayes",
            "A. F. C. Tollemache",
            "A. F. C. Luxmoore",
            "John F. C. Smith",
            "G. F. C. Smith",
            "R. F. C. Taylor",
            "F.C. Holland",
            "Robert Gregory (RFC officer)",
        ]
        for name in must_accept:
            self.assertTrue(wikipedia_lists.is_candidate_player_link(name), f"Should accept {name!r}")

        must_reject = [
            "AFC Wimbledon",
            "A.F.C. Fylde",
            "R.F.C. Liège",
            "Sheffield F.C.",
            "FC-Barcelona",
            "A.F.C.Bournemouth",
            "Leeds F. C.",
            "RFC Liege",
            "Arsenal F.C.",
            "Liverpool F.C.",
            "AFC Ajax",
            "AFC Sudbury",
        ]
        for bad in must_reject:
            self.assertFalse(wikipedia_lists.is_candidate_player_link(bad), f"Should reject {bad!r}")

        # Ambiguous-shape club names remain strictly excluded as list titles and rejected by run()'s Q5+Q12299841 gate
        for club in ("A. F. C. Bournemouth", "AFC Wimbledon", "FC Barcelona", "F.C. Porto", "R. F. C. Liège"):
            self.assertTrue(wikipedia_lists._is_excluded_list_title(f"List of {club} players"), club)

        title = "List of Yorkshire County Cricket Club players"
        wikitext = "* [[FC Barcelona]] (2020)\n* [[A. F. C. Bournemouth]] (2020)\n* [[FC Muniz]] (2020)\n"
        resolved = {
            "FC Barcelona": ("Q7156", "FC Barcelona"),
            "A. F. C. Bournemouth": ("Q19568", "A. F. C. Bournemouth"),
            "FC Muniz": ("Q99999992", "FC Muniz"),
        }
        wd_ents = {
            "Q7156": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q476028"}}}}]}, "labels": {"en": {"value": "FC Barcelona"}}},
            "Q19568": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q476028"}}}}]}, "labels": {"en": {"value": "A. F. C. Bournemouth"}}},
            "Q99999992": {
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}],
                },
                "labels": {"en": {"value": "FC Muniz"}},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(wikipedia_lists, "_discover_category_pages", return_value=[title]),
                mock.patch.object(wikipedia_lists, "_discover_squad_pages", return_value=[]),
                mock.patch.object(wikipedia_lists, "_fetch_wikitext_batches", return_value={title: wikitext}),
                mock.patch.object(wikipedia_lists, "_resolve_pageprops_batches", return_value=(resolved, set())),
                mock.patch.object(
                    wikipedia_lists,
                    "_fetch_wikidata_entities_batch",
                    side_effect=lambda qids, *a, **kw: {q: wd_ents[q] for q in qids if q in wd_ents},
                ),
            ):
                res = wikipedia_lists.run(cache=cache, existing_qids=set())
        self.assertEqual({p.external_ids.get("wikidata") for p in res.people}, {"Q99999992"})

    def test_dated_mens_womens_t20i_captains_and_unseen_mislink_guard(self) -> None:
        dated_nepal = wikipedia_lists.classify_list_page_team("List of Nepal T20I cricketers (2014–2024)")
        assert dated_nepal is not None
        self.assertEqual((dated_nepal.team_slug, dated_nepal.competition_slug, dated_nepal.format, dated_nepal.gender), ("nepal", "icc-t20i-caps-archive", "t20i", "men"))

        dated_nepal_long = wikipedia_lists.classify_list_page_team("List of Nepal Twenty20 International cricketers (2014–2024)")
        assert dated_nepal_long is not None
        self.assertEqual((dated_nepal_long.team_slug, dated_nepal_long.format), ("nepal", "t20i"))

        eng_m = wikipedia_lists.classify_list_page_team("List of England men's T20I cricketers")
        assert eng_m is not None
        self.assertEqual((eng_m.team_slug, eng_m.competition_slug, eng_m.format, eng_m.gender), ("england", "icc-t20i-caps-archive", "t20i", "men"))

        aus_m = wikipedia_lists.classify_list_page_team("List of Australia men's Twenty20 International cricketers")
        assert aus_m is not None
        self.assertEqual((aus_m.team_slug, aus_m.competition_slug, aus_m.format, aus_m.gender), ("australia", "icc-t20i-caps-archive", "t20i", "men"))

        eng_w = wikipedia_lists.classify_list_page_team("List of England women's T20I cricketers (2004–2024)")
        assert eng_w is not None
        self.assertEqual((eng_w.team_slug, eng_w.competition_slug, eng_w.format, eng_w.gender), ("england", "icc-womens-t20i-caps-archive", "t20i", "women"))

        eng_t20i_cap = wikipedia_lists.classify_list_page_team("List of England T20I captains")
        assert eng_t20i_cap is not None
        self.assertEqual((eng_t20i_cap.team_slug, eng_t20i_cap.competition_slug, eng_t20i_cap.format), ("england", "icc-t20i-caps-archive", "t20i"))

        eng_wt20i_cap = wikipedia_lists.classify_list_page_team("List of England women's T20I captains")
        assert eng_wt20i_cap is not None
        self.assertEqual((eng_wt20i_cap.team_slug, eng_wt20i_cap.competition_slug, eng_wt20i_cap.format, eng_wt20i_cap.gender), ("england", "icc-womens-t20i-caps-archive", "t20i", "women"))

        for intl_cap in (
            "List of England Test cricket captains",
            "List of England Test captains",
            "List of India ODI captains",
            "List of Australia One Day International captains",
        ):
            self.assertIsNone(wikipedia_lists.classify_list_page_team(intl_cap), intl_cap)

        # Unseen Q21621685 on dated Nepal T20I list must stay blocked from people, player_seasons, and sitelinks
        title = "List of Nepal T20I cricketers (2014–2024)"
        wt = "* [[Rashid Khan]] (2019–2020)\n* [[Legit Nepal Player]] (2019–2020)\n"
        resolved = {
            "Rashid Khan": ("Q21621685", "Rashid Khan"),
            "Legit Nepal Player": ("Q99999991", "Legit Nepal Player"),
        }
        wd_ents = {
            "Q21621685": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Rashid Khan"}}},
            "Q99999991": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Legit Nepal Player"}}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(wikipedia_lists, "_discover_category_pages", return_value=[title]),
                mock.patch.object(wikipedia_lists, "_discover_squad_pages", return_value=[]),
                mock.patch.object(wikipedia_lists, "_fetch_wikitext_batches", return_value={title: wt}),
                mock.patch.object(wikipedia_lists, "_resolve_pageprops_batches", return_value=(resolved, set())),
                mock.patch.object(
                    wikipedia_lists,
                    "_fetch_wikidata_entities_batch",
                    side_effect=lambda qids, *a, **kw: {q: wd_ents[q] for q in qids if q in wd_ents},
                ),
            ):
                res = wikipedia_lists.run(cache=cache, existing_qids=set())
        self.assertNotIn("Q21621685", {p.external_ids.get("wikidata") for p in res.people})
        self.assertNotIn("Q21621685", {ps.wikidata_qid for ps in res.player_seasons})
        self.assertNotIn("Q21621685", res.new_enwiki_sitelinks)
        self.assertIn("Q99999991", {p.external_ids.get("wikidata") for p in res.people})

    def test_iter3_exclusions_squad_discovery_and_presidents_xi(self) -> None:
        excluded = [
            "List of England cricket team captains (association football)",
            "List of Surrey County Cricket Club players (football)",
            "List of England cricketers and football players",
            "List of England cricket team head coach",
            "List of England cricket team bowling coach",
            "List of England cricket team doctor",
            "List of Australia netball players",
            "List of England baseball players",
            "List of India women's netball cricketers",
            "List of England cricketers who played baseball",
            "List of cricketers from England",
            "List of cricketers born in India",
            "List of India cricketers born in Pakistan",
            "List of England cricket team secretary",
            "List of England cricket team analyst",
            "List of England cricket team treasurer",
            "List of England cricket team president",
        ]
        for title in excluded:
            self.assertTrue(wikipedia_lists._is_excluded_list_title(title), f"Expected exclusion: {title!r}")
            self.assertIsNone(wikipedia_lists.classify_list_page_team(title), f"Expected None: {title!r}")

        self.assertFalse(wikipedia_lists._is_excluded_list_title("List of President's XI cricketers"))
        self.assertTrue(wikipedia_lists._is_cricket_list_title("List of President's XI cricketers"))

        fake_search = {
            "query": {
                "search": [
                    {"title": "2024 Indian Premier League squads"},
                    {"title": "List of England cricket team head coach"},
                    {"title": "List of England cricket team bowling coach"},
                    {"title": "List of England cricket team doctor"},
                    {"title": "List of Australia netball players"},
                    {"title": "List of England baseball players"},
                ]
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikipedia_lists, "post_mediawiki_json_cached", return_value=fake_search):
                discovered = wikipedia_lists._discover_squad_pages(cache, ["q"])
        self.assertEqual(discovered, ["2024 Indian Premier League squads"])

    def test_ia_collapse_preserves_full_first_name_blocks_drift_bridge_and_equal_singletons(self) -> None:
        # Both djvu.txt (conf_count=0) and hOCR modes must preserve Montgomery Harris alongside M. Harris
        djvu_harris = {
            "montgomery harris": self._mk_player("Montgomery Harris", "montgomery harris", yr=1891, occ=3, conf_count=0),
            "m harris": self._mk_player("M. Harris", "m harris", yr=1892, occ=9, conf_count=0),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(djvu_harris)), {"montgomery harris", "m harris"})

        hocr_harris_1 = {
            "montgomery harris": self._mk_player("Montgomery Harris", "montgomery harris", yr=1891, occ=1, mean_conf=90),
            "m harris": self._mk_player("M. Harris", "m harris", yr=1892, occ=3, mean_conf=90),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(hocr_harris_1)), {"montgomery harris", "m harris"})

        hocr_harris_2 = {
            "montgomery harris": self._mk_player("Montgomery Harris", "montgomery harris", yr=1891, occ=1, mean_conf=40),
            "m harris": self._mk_player("M. Harris", "m harris", yr=1892, occ=2, mean_conf=90),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(hocr_harris_2)), {"montgomery harris", "m harris"})

        # Chain year drift (1890 -> 1900 -> 1910) must NOT collapse 1910 into 1890 anchor under max_year_gap=10
        drift = {
            "m hitchen": self._mk_player("M. Hitchen", "m hitchen", yr=1890, occ=3, mean_conf=90),
            "m hitehen": self._mk_player("M. Hitehen", "m hitehen", yr=1900, occ=2, mean_conf=45),
            "m hitehcn": self._mk_player("M. Hitehcn", "m hitehcn", yr=1910, occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(drift, max_year_gap=10)), {"m hitchen", "m hitehcn"})

        # Initial-only bridge must NOT absorb John Smite into James Smith via J. Smite
        init_bridge = {
            "james smith": self._mk_player("James Smith", "james smith", yr=1895, occ=5, mean_conf=90),
            "j smite": self._mk_player("J. Smite", "j smite", yr=1895, occ=2, mean_conf=45),
            "john smite": self._mk_player("John Smite", "john smite", yr=1895, occ=1, mean_conf=40),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(init_bridge)), {"james smith", "john smite"})

        # Clause 2 equal-confidence singletons must NOT collapse; asymmetric keepers still collapse
        eq_49 = {
            "j clark": self._mk_player("J. Clark", "j clark", occ=1, mean_conf=49),
            "j clarke": self._mk_player("J. Clarke", "j clarke", occ=1, mean_conf=49),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(eq_49)), {"j clark", "j clarke"})

        eq_49_48 = {
            "j clark": self._mk_player("J. Clark", "j clark", occ=1, mean_conf=49),
            "j clarke": self._mk_player("J. Clarke", "j clarke", occ=1, mean_conf=48),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(eq_49_48)), {"j clark", "j clarke"})

        asym_occ = {
            "j clark": self._mk_player("J. Clark", "j clark", occ=2, mean_conf=49),
            "j clarke": self._mk_player("J. Clarke", "j clarke", occ=1, mean_conf=49),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(asym_occ)), {"j clark"})

        asym_conf = {
            "j clark": self._mk_player("J. Clark", "j clark", occ=1, mean_conf=64),
            "j clarke": self._mk_player("J. Clarke", "j clarke", occ=1, mean_conf=49),
        }
        self.assertEqual(set(internet_archive_pd.collapse_ocr_near_duplicates(asym_conf)), {"j clark"})

    def test_ia_hocr_direct_fallback_stack_reset_caption_press_street_and_empty_html(self) -> None:
        # _surname_hocr_conf direct-call fallback fails closed in both directions
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Smith", [("J.", 90), ("Smith", 20), ("and", 90), ("T.", 90), ("Smith,", 90)]
            ),
            20,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Smith", [("J.", 90), ("Smith", 90), ("and", 90), ("T.", 90), ("Smith,", 31)]
            ),
            31,
        )
        self.assertEqual(
            internet_archive_pd._surname_hocr_conf(
                "J. Smith", [("J.", 90), ("Smith", -1), ("and", 90), ("T.", 90), ("Smith,", 90)]
            ),
            -1,
        )

        # _HocrLineParser resets _span_stack on </p> and suppresses ocr_line nested inside ocr_caption
        parser = internet_archive_pd._HocrLineParser()
        parser.feed("<p><span class='ocr_line'><span class='ocrx_word' title='x_wconf 90'>A.</p>")
        self.assertEqual(parser._span_stack, [])

        stale_html = (
            "<p><span class='ocr_line'><span class='ocrx_word' title='x_wconf 90'>A.</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Adams,</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Kent</span></p>"
            "<p></span><span class='ocr_line'><span class='ocrx_word' title='x_wconf 90'>B.</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Baker,</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Surrey</span></span></p>"
        )
        self.assertEqual([t for t, _ in internet_archive_pd.parse_hocr_lines(stale_html)], ["A. Adams, Kent", "B. Baker, Surrey"])

        caption_html = (
            "<p><span class='ocr_caption'><span class='ocr_line'>"
            "<span class='ocrx_word' title='x_wconf 90'>C.</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Cap,</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Kent</span></span></p>"
            "<p><span class='ocr_line'>"
            "<span class='ocrx_word' title='x_wconf 90'>D.</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Day,</span>"
            "<span class='ocrx_word' title='x_wconf 90'>Surrey</span></span></p>"
        )
        self.assertEqual([t for t, _ in internet_archive_pd.parse_hocr_lines(caption_html)], ["D. Day, Surrey"])

        # Oxford/Cambridge press imprints, cross-clause University, and expanded street/building suffixes
        rejected_ox_cam = [
            ("W. Smith, Oxford University Press", "England"),
            ("W. Smith, Oxford University Press", "United States"),
            ("W. Smith, Cambridge University Press", "England"),
            ("W. Smith, Cambridge Press", "England"),
            ("W. Smith, Cambridge Press", "United States"),
            ("J. Smith, Oxford; T. Jones, Cornell University", "Canada"),
            ("J. Smith, Oxford; T. Jones, Cornell University", "United States"),
            ("J. Welch, Oxford (vs Harvard Univ.)", "United States"),
            ("A. Smith, Cambridge, Mass., vs. Oxford University", "United States"),
            ("W. Smith, Oxford-road", "England"),
            ("W. Smith, Oxford, Street", "England"),
            ("W. Smith, Cambridge Crescent", "England"),
            ("W. Smith, Oxford Gardens", "England"),
            ("W. Smith, Oxford Chambers", "England"),
            ("W. Smith, Oxford Buildings", "England"),
        ]
        for line, ctry in rejected_ox_cam:
            self.assertEqual(internet_archive_pd.parse_ocr_text(line, "x", 1895, ctry), [], f"{ctry}: {line!r}")

        self.assertEqual(
            internet_archive_pd.parse_ocr_text("T. Bolitho, Oxford University", "x", 1895, "United States")[0].team_slug,
            "oxford-university-cricket-club",
        )
        self.assertEqual(
            internet_archive_pd.parse_ocr_text("F. Morcom, Cambridge University", "x", 1895, "Canada")[0].team_slug,
            "cambridge-university-cricket-club",
        )

        # run(use_hocr=True) must NOT fall back to unmeasured djvu.txt when hOCR HTML is non-empty with 0 ocr_line spans
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", return_value="<html><body><p>no lines</p></body></html>"),
                mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", return_value="T. B. King, Belmont\n") as mock_djvu,
                self.assertLogs(internet_archive_pd.logger, level="WARNING") as cm,
            ):
                res = internet_archive_pd.run(
                    cache=cache,
                    volumes=[("vol_empty_hocr", 1895, "United States", "Empty hOCR")],
                    use_hocr=True,
                )
        mock_djvu.assert_not_called()
        self.assertEqual(res.volumes_processed, 1)
        self.assertEqual(res.people, [])
        self.assertTrue(any("0 ocr_line" in msg for msg in cm.output))


class TestM7Iter4Regressions(unittest.TestCase):
    def _mk_player(
        self,
        nm: str,
        norm: str,
        *,
        team_slug: str = "philadelphia-cricket-club",
        team_name: str = "Philadelphia Cricket Club",
        country: str = "United States",
        yr: int = 1895,
        occ: int = 1,
        mean_conf: float = 90.0,
        conf_count: int | None = None,
        club_verified: bool = True,
    ) -> internet_archive_pd.OcrExtractedPlayer:
        cc = occ if conf_count is None else conf_count
        csum = float(cc * mean_conf) if cc > 0 else 0.0
        return internet_archive_pd.OcrExtractedPlayer(
            full_name=nm,
            normalized_name=norm,
            team_slug=team_slug,
            team_name=team_name,
            country=country,
            season_year=yr,
            role_hint="batter",
            source_identifier="x",
            source_url="u",
            club_verified=club_verified,
            occurrences=occ,
            conf_sum=csum,
            conf_count=cc,
        )

    def test_plural_coaches_excluded_and_filtered_from_squad_discovery(self) -> None:
        plural_coaches = [
            "List of England cricket team coaches",
            "List of Australia cricket team coaches",
            "List of India cricket team coaches",
            "List of President's XI coaches",
            "List of Presidents' XI coaches",
            "List of international coaches",
            "List of England Test cricket team coaches",
            "List of England cricket team coaches (1999–2024)",
            "List of England women's cricket team coaches",
            "List of county cricket coaches",
            "List of international cricketers from England coaches",
        ]
        for title in plural_coaches:
            self.assertTrue(wikipedia_lists._is_excluded_list_title(title), f"Expected excluded: {title!r}")
            self.assertFalse(wikipedia_lists._is_cricket_list_title(title), f"Expected not cricket list: {title!r}")
            self.assertIsNone(wikipedia_lists.classify_list_page_team(title), f"Expected None: {title!r}")

        fake_search = {
            "query": {
                "search": [{"title": t} for t in plural_coaches]
                + [{"title": "2024 Indian Premier League squads"}]
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikipedia_lists, "post_mediawiki_json_cached", return_value=fake_search):
                discovered = wikipedia_lists._discover_squad_pages(cache, ["coaches"])
        self.assertEqual(discovered, ["2024 Indian Premier League squads"])

    def test_presidents_xi_possessives_combined_services_uk_and_tv_initials(self) -> None:
        for ok_title in (
            "List of Presidents' XI cricketers",
            "List of Presidents’ XI cricketers",
            "List of President's XI cricketers",
            "List of President’s XI cricketers",
        ):
            self.assertFalse(wikipedia_lists._is_excluded_list_title(ok_title), ok_title)
            self.assertTrue(wikipedia_lists._is_cricket_list_title(ok_title), ok_title)

        for bad_title in (
            "List of Presidents' XI coaches",
            "List of President's XI cricketers and club presidents",
        ):
            self.assertTrue(wikipedia_lists._is_excluded_list_title(bad_title), bad_title)

        cs_uk = wikipedia_lists.classify_list_page_team("List of Combined Services (UK) cricketers")
        assert cs_uk is not None
        self.assertEqual((cs_uk.team_slug, cs_uk.country), ("combined-services-cricket-team", "England"))
        cs_united_kingdom = wikipedia_lists.classify_list_page_team("List of Combined Services (United Kingdom) cricketers")
        assert cs_united_kingdom is not None
        self.assertEqual((cs_united_kingdom.team_slug, cs_united_kingdom.country), ("combined-services-cricket-team", "England"))
        cs_india = wikipedia_lists.classify_list_page_team("List of Combined Services (India) cricketers")
        assert cs_india is not None
        self.assertEqual(cs_india.country, "India")

        for tv_name in ("TV Valivarthi", "TV Kumar", "TV Badri Narayanan"):
            self.assertTrue(wikipedia_lists.is_valid_historical_person_name(tv_name), tv_name)
        self.assertFalse(wikipedia_lists.is_valid_historical_person_name("Montacute TV Radio Toy Museum"))

    def test_t20i_variant_suffixes_block_unseen_mislink_and_test_odi_team_captains_skip(self) -> None:
        eng_w_spaced = wikipedia_lists.classify_list_page_team("List of England women's T20I cricketers (2004 - 2024)")
        assert eng_w_spaced is not None
        self.assertEqual(
            (eng_w_spaced.team_slug, eng_w_spaced.competition_slug, eng_w_spaced.format, eng_w_spaced.gender),
            ("england", "icc-womens-t20i-caps-archive", "t20i", "women"),
        )

        for skipped in (
            "List of England Test cricket team captains",
            "List of England ODI cricket team captains",
        ):
            self.assertIsNone(wikipedia_lists.classify_list_page_team(skipped), skipped)

        nepal_variants = [
            "List of Nepal T20I cricketers (2014 - 2024)",
            "List of Nepal T20I cricketers (1–10 appearances)",
            "List of Nepal T20I cricket team captains",
            "List of Nepal T20I cricketers (2014–)",
            "List of Nepal T20I cricketers (since 2014)",
        ]
        wt = "* [[Rashid Khan]] (2019–2020)\n* [[Legit Nepal Player]] (2019–2020)\n"
        resolved = {
            "Rashid Khan": ("Q21621685", "Rashid Khan"),
            "Legit Nepal Player": ("Q99999991", "Legit Nepal Player"),
        }
        wd_ents = {
            "Q21621685": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Rashid Khan"}}},
            "Q99999991": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}], "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q12299841"}}}}]}, "labels": {"en": {"value": "Legit Nepal Player"}}},
        }
        for title in nepal_variants:
            spec = wikipedia_lists.classify_list_page_team(title)
            self.assertIsNotNone(spec, title)
            assert spec is not None
            self.assertEqual((spec.team_slug, spec.competition_slug, spec.format), ("nepal", "icc-t20i-caps-archive", "t20i"), title)
            with tempfile.TemporaryDirectory() as tmp:
                cache = SnapshotCache(tmp)
                with (
                    mock.patch.object(wikipedia_lists, "_discover_category_pages", return_value=[title]),
                    mock.patch.object(wikipedia_lists, "_discover_squad_pages", return_value=[]),
                    mock.patch.object(wikipedia_lists, "_fetch_wikitext_batches", return_value={title: wt}),
                    mock.patch.object(wikipedia_lists, "_resolve_pageprops_batches", return_value=(resolved, set())),
                    mock.patch.object(
                        wikipedia_lists,
                        "_fetch_wikidata_entities_batch",
                        side_effect=lambda qids, *a, **kw: {q: wd_ents[q] for q in qids if q in wd_ents},
                    ),
                ):
                    res = wikipedia_lists.run(cache=cache, existing_qids=set())
            self.assertNotIn("Q21621685", {p.external_ids.get("wikidata") for p in res.people}, title)
            self.assertNotIn("Q21621685", {ps.wikidata_qid for ps in res.player_seasons}, title)
            self.assertNotIn("Q21621685", res.new_enwiki_sitelinks, title)
            self.assertIn("Q99999991", {p.external_ids.get("wikidata") for p in res.people}, title)
            self.assertIn("Q99999991", {ps.wikidata_qid for ps in res.player_seasons}, title)

    def test_ia_preserves_distinct_club_norris_and_still_collapses_singleton_dornau(self) -> None:
        players = {
            "c c norris": self._mk_player(
                "C. C. Norris",
                "c c norris",
                team_slug="belmont-cricket-club",
                team_name="Belmont Cricket Club",
                yr=1892,
                occ=2,
                conf_count=0,
            ),
            "c c morris": self._mk_player(
                "C. C. Morris",
                "c c morris",
                team_slug="merion-cricket-club",
                team_name="Merion Cricket Club",
                yr=1890,
                occ=45,
                conf_count=0,
            ),
            "j p dornau": self._mk_player(
                "J. P. Dornau",
                "j p dornau",
                team_slug="philadelphia-cricket-club",
                team_name="Philadelphia Cricket Club",
                yr=1895,
                occ=1,
                conf_count=0,
            ),
            "j p dornan": self._mk_player(
                "J. P. Dornan",
                "j p dornan",
                team_slug="germantown-cricket-club",
                team_name="Germantown Cricket Club",
                yr=1895,
                occ=9,
                conf_count=0,
            ),
        }
        post = internet_archive_pd.collapse_ocr_near_duplicates(players)
        self.assertIn("c c norris", post)
        self.assertIn("c c morris", post)
        self.assertNotIn("j p dornau", post)
        self.assertIn("j p dornan", post)

    def test_ia_hocr_multiclass_and_block_tag_captions_suppressed(self) -> None:
        words = "<span class='ocrx_word' title='x_wconf 90'>C.</span><span class='ocrx_word' title='x_wconf 90'>Cap,</span><span class='ocrx_word' title='x_wconf 90'>Kent</span>"
        sibling = "<p><span class='ocr_line'><span class='ocrx_word' title='x_wconf 90'>D.</span><span class='ocrx_word' title='x_wconf 90'>Day,</span><span class='ocrx_word' title='x_wconf 90'>Surrey</span></span></p>"
        cases = [
            f"<span class='ocr_line ocr_caption'>{words}</span>",
            f"<span class='ocr_caption ocr_line'>{words}</span>",
            f"<div class='ocr_caption'><span class='ocr_line'>{words}</span></div>",
            f"<p class='ocr_caption'><span class='ocr_line'>{words}</span></p>",
            f"<span class='ocr_caption'><p><span class='ocr_line'>{words}</span></p></span>",
        ]
        for snippet in cases:
            self.assertEqual(internet_archive_pd.parse_hocr_lines(snippet), [], snippet)
            parsed_with_sibling = [t for t, _ in internet_archive_pd.parse_hocr_lines(snippet + sibling)]
            self.assertEqual(parsed_with_sibling, ["D. Day, Surrey"], snippet)

    def test_ia_widened_ox_cam_press_and_empty_hocr_no_fallback(self) -> None:
        press_cases = [
            ("W. Smith, Oxford Univ. Press", "oxford"),
            ("W. Smith, Cambridge Univ. Press", "cambridge"),
            ("W. Smith, Oxford Univ Press", "oxford"),
            ("W. Smith, Oxford U. Press", "oxford"),
            ("W. Smith, Oxford University, Press", "oxford"),
            ("W. Smith, Oxford University-Press", "oxford"),
            ("W. Smith, Oxford, Press", "oxford"),
            ("W. Smith, Oxford-Press", "oxford"),
            ("W. Smith, Cambridge, Press", "cambridge"),
        ]
        for line, club_key in press_cases:
            for ctry in ("England", "United States"):
                self.assertEqual(internet_archive_pd.parse_ocr_text(line, "x", 1895, ctry), [], f"{ctry}: {line!r}")
                self.assertIsNone(
                    internet_archive_pd._resolve_country_scoped_club(club_key, ctry, line, club_after=None),
                    f"direct {ctry}: {line!r}",
                )

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", return_value=""),
                mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", return_value="T. B. King, Belmont\n") as mock_djvu,
                self.assertLogs(internet_archive_pd.logger, level="WARNING") as cm,
            ):
                res = internet_archive_pd.run(
                    cache=cache,
                    volumes=[("vol_zero_byte_hocr", 1895, "United States", "Zero-byte hOCR")],
                    use_hocr=True,
                )
        mock_djvu.assert_not_called()
        self.assertEqual(res.volumes_processed, 1)
        self.assertEqual(res.people, [])
        self.assertTrue(any("0 ocr_line" in msg for msg in cm.output))


if __name__ == "__main__":
    unittest.main()
