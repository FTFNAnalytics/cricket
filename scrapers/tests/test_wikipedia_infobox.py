"""Offline unit tests for M4 F7/F8 Wikimedia {{Infobox cricketer}} parser, canonicalizers & batching."""

from __future__ import annotations

from datetime import date
import gzip
import json
import tempfile
import unittest

from cricket_scrapers.adapters.wikipedia_infobox import (
    CRICKETER_INFOBOX_NAMES,
    _extract_infobox_nationality,
    _extract_short_description_nation,
    _parse_first_club_year,
    _parse_float_cell,
    _parse_int_cell,
    _resolve_batch_pages,
    build_infobox_batch_cache_key,
    build_wikipedia_roster_competition_metas,
    chunk_sitelinks,
    extract_club_link,
    extract_templates,
    find_cricketer_infobox_params,
    normalize_param_key,
    parse_as_of_date,
    parse_birth_date,
    parse_birth_place,
    parse_career_totals,
    parse_club_timelines,
    parse_cricketer_page,
    parse_template_params,
)
from cricket_scrapers.cache import SnapshotCache
from cricket_scrapers.normalize import (
    CANONICAL_BATTING_HANDS,
    CANONICAL_BOWLING_STYLES,
    CANONICAL_CRICKET_NATIONS,
    canonicalize_infobox_country,
    normalize_batting_hand,
    normalize_bowling_style,
    normalize_infobox_countries,
    normalize_infobox_role,
    should_expand_wikipedia_name,
)


class TestCanonicalStyleAndRoleNormalizers(unittest.TestCase):
    def test_canonical_batting_hands(self) -> None:
        self.assertEqual(CANONICAL_BATTING_HANDS, frozenset({"Right-hand bat", "Left-hand bat"}))
        for raw in (
            "Right-handed",
            "Right handed",
            "[[Batting (cricket)|Right-handed]]",
            "Right",
            "RHB",
            "Right-hand bat",
            "Right-handed (occasional left)",
        ):
            self.assertEqual(normalize_batting_hand(raw), "Right-hand bat", raw)
        for raw in (
            "Left-handed",
            "Left handed",
            "[[Batting (cricket)|Left-handed]]",
            "Left",
            "LHB",
            "Left-hand bat",
        ):
            self.assertEqual(normalize_batting_hand(raw), "Left-hand bat", raw)
        for raw in (None, "", "Unknown", "none", "n/a", "–", "-", "Both"):
            self.assertIsNone(normalize_batting_hand(raw), repr(raw))

    def test_canonical_bowling_styles_all_12_and_edge_cases(self) -> None:
        self.assertEqual(len(CANONICAL_BOWLING_STYLES), 12)
        cases = [
            ("Right-arm [[Fast bowling|fast]]{{efn|name=speed|145 km/h}}", "Right-arm fast"),
            ("Right-arm [[Fast bowling|fast-medium]]", "Right-arm fast-medium"),
            ("Right-arm [[Fast bowling|medium-fast]]", "Right-arm medium-fast"),
            ("Right-arm [[Medium pace bowling|medium]] ([[roundarm bowling|roundarm]])", "Right-arm medium"),
            ("Left-arm [[Fast bowling|fast]]", "Left-arm fast"),
            ("Left-arm [[Fast bowling|fast-medium]]", "Left-arm fast-medium"),
            ("Left-arm [[Seam bowling|medium-fast]]", "Left-arm fast-medium"),
            ("Left-arm medium", "Left-arm medium"),
            ("Right-arm [[off break]]", "Right-arm offbreak"),
            ("Right-arm [[off spin|off-break]]", "Right-arm offbreak"),
            ("Right-arm [[Leg spin|leg break]]", "Legbreak"),
            ("[[Leg spin|Leg break]] googly", "Legbreak googly"),
            ("Right-arm leg-break and googly", "Legbreak googly"),
            ("[[Slow left-arm orthodox]]", "Slow left-arm orthodox"),
            ("Left-arm [[Left-arm orthodox spin|Orthodox]]", "Slow left-arm orthodox"),
            ("[[Left-arm unorthodox spin]]", "Left-arm wrist-spin"),
            ("[[Left-arm wrist spin]]", "Left-arm wrist-spin"),
            ("Slow left-arm wrist-spin", "Left-arm wrist-spin"),
            # Multi-style precedence + Viv Richards fallthrough
            ("{{ubl|[[Left-arm fast medium]]|[[Slow left-arm orthodox]]|[[Left-arm unorthodox spin]]}}", "Left-arm fast-medium"),
            ("{{ubl|Right-arm [[leg break]]|Right-arm [[off break]]}}", "Legbreak"),
            ("{{ubl|Right-arm [[Slow seam bowling|slow seam]]|Right-arm [[Off-spin|off-break]]}}", "Right-arm offbreak"),
            ("Right-arm [[Fast bowling|medium-fast]]<br>Right-arm [[leg break]]", "Right-arm medium-fast"),
            ("Right arm [[off spin|off break]]<br />Right arm [[fast bowling|medium]]", "Right-arm offbreak"),
        ]
        for raw, expected in cases:
            got = normalize_bowling_style(raw)
            self.assertEqual(got, expected, raw)
            self.assertIn(got, CANONICAL_BOWLING_STYLES)

        # Honest unknowns -> None (zero fabrication!)
        for raw in (
            None,
            "",
            "none",
            "Unknown",
            "Right-arm (unknown style)",
            "Right-arm slow",
            "Right-arm [[Spin bowling|slow]]",
            "Left-arm slow",
            "Right-arm slow-medium",
            "Underarm",
            "Right-arm",
            "medium",
            "fast",
            "–",
            "n/a",
        ):
            self.assertIsNone(normalize_bowling_style(raw), repr(raw))

    def test_normalize_infobox_role(self) -> None:
        self.assertEqual(normalize_infobox_role("[[Batting order (cricket)#Top order|Top-order batter]]"), "batter")
        self.assertEqual(normalize_infobox_role("[[Batting order (cricket)|Opening]] [[Batsman (cricket)|batter]]"), "batter")
        self.assertEqual(normalize_infobox_role("[[Bowling (cricket)|Bowler]]"), "bowler")
        self.assertEqual(normalize_infobox_role("[[All-rounder]]"), "all_rounder")
        self.assertEqual(normalize_infobox_role("Bowling-all rounder"), "all_rounder")
        self.assertEqual(normalize_infobox_role("[[Wicket-keeper]]"), "wicketkeeper")
        self.assertEqual(normalize_infobox_role("Wicket=keeper"), "wicketkeeper")
        self.assertEqual(normalize_infobox_role("Batsman, occasional wicket-keeper"), "batter")
        self.assertIsNone(normalize_infobox_role("Occasional [[wicket-keeper]]"))
        self.assertIsNone(normalize_infobox_role("[[Umpire (cricket)|Umpire]]"))
        self.assertIsNone(normalize_infobox_role("Coach"))
        self.assertIsNone(normalize_infobox_role("Administrator"))

    def test_should_expand_wikipedia_name_rules_1_2_only(self) -> None:
        # Rule 1: abbreviated initials -> expanded
        self.assertTrue(should_expand_wikipedia_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "Sachin Tendulkar"))
        # NEVER Rule 3: already expanded Sachin Tendulkar MUST NOT become Sachin Ramesh Tendulkar!
        self.assertFalse(should_expand_wikipedia_name("sr-tendulkar-d2c2b2d5", "Sachin Tendulkar", "Sachin Ramesh Tendulkar"))
        # NEVER curated slugs
        self.assertFalse(should_expand_wikipedia_name("virat-kohli", "V Kohli", "Virat Kohli"))
        self.assertFalse(should_expand_wikipedia_name("unverified-stub-cricketer", "Q999", "Stub Player"))
        # Rule 2: placeholder or ALL-CAPS
        self.assertTrue(should_expand_wikipedia_name("player-q12345", "Q12345", "John Smith"))
        self.assertTrue(should_expand_wikipedia_name("player-12345678", "LUVNITH SISODIA", "Luvnith Sisodia"))
        # Reject honorifics, disambiguators, ALL-CAPS incoming
        self.assertFalse(should_expand_wikipedia_name("dg-bradman-q313591", "DG Bradman", "Sir Donald Bradman"))
        self.assertFalse(should_expand_wikipedia_name("ab-smith-12345678", "AB Smith", "Alan Smith (cricketer)"))
        self.assertFalse(should_expand_wikipedia_name("ab-smith-12345678", "AB Smith", "ALAN SMITH"))


class TestBalancedBraceParserAndInfoboxExtraction(unittest.TestCase):
    def test_wg_grace_nested_postnominals_does_not_corrupt_country(self) -> None:
        wt = """
{{Infobox cricketer
| name = W. G. Grace {{postnominals|country=GBR|MRCS|LRCP}}
| country = England
| batting = Right-handed
| bowling = Right-arm [[Medium pace bowling|medium]] ([[roundarm bowling|roundarm]])
<!-- | batting = Left-handed -->
| role = All-rounder<ref name="wisden">{{cite web|url=https://example.com|title=Bio|foo=bar}}</ref>
}}
"""
        params, depth = find_cricketer_infobox_params(wt)
        self.assertIsNotNone(params)
        assert params is not None
        self.assertEqual(depth, 0)
        self.assertEqual(params["country"], "England")
        self.assertEqual(normalize_batting_hand(params["batting"]), "Right-hand bat")
        self.assertEqual(normalize_bowling_style(params["bowling"]), "Right-arm medium")
        self.assertEqual(normalize_infobox_role(params["role"]), "all_rounder")

    def test_embedded_child_infobox_inherits_parent_bio(self) -> None:
        wt = """
{{Infobox officeholder
| name = Imran Khan
| full_name = Imran Ahmed Khan Niazi
| birth_date = {{birth date and age|df=yes|1952|10|5}}
| birth_place = [[Lahore]], [[Punjab, Pakistan|Punjab]], [[Dominion of Pakistan]]
| module = {{Infobox cricketer
  | child = yes
  | country = Pakistan
  | batting = Right-handed
  | bowling = Right-arm fast
  | role = All-rounder
  | column1 = Test
  | matches1 = 88
  | runs1 = 3,807
  | bat_avg1 = 37.69
  | 100s_50s1 = 6/18
  | top_score1 = 136
  | deliveries1 = 19,458
  | wickets1 = 362
  | bowl_avg1 = 22.81
  | five_for1 = 23
  | ten_for1 = 6
  | best_bowling1 = 8/58
  | catches_stumpings1 = 28/–
  | date = 5 November
  | year = 2014
}}
}}
"""
        parsed = parse_cricketer_page("Q155164", "Imran Khan", wt, "2026-12-01T00:00:00Z")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.infobox_depth, 1)
        self.assertEqual(parsed.enrichment.birth_date, date(1952, 10, 5))
        self.assertEqual(parsed.enrichment.birth_city, "Lahore")
        self.assertEqual(parsed.enrichment.birth_region, "Punjab")
        self.assertEqual(parsed.enrichment.batting_hand, "Right-hand bat")
        self.assertEqual(parsed.enrichment.bowling_style, "Right-arm fast")
        self.assertEqual(parsed.enrichment.role, "all_rounder")
        self.assertEqual(parsed.enrichment.nationality, "Pakistan")
        self.assertEqual(parsed.enrichment.legal_full_name, "Imran Ahmed Khan Niazi")
        self.assertEqual(len(parsed.career_totals), 1)
        t = parsed.career_totals[0]
        self.assertEqual(t.format, "test")
        self.assertEqual(t.matches, 88)
        self.assertEqual(t.runs, 3807)
        self.assertEqual(t.batting_avg, 37.69)
        self.assertEqual(t.hundreds, 6)
        self.assertEqual(t.fifties, 18)
        self.assertEqual(t.balls_bowled, 19458)
        self.assertEqual(t.overs_bowled, 3243.0)
        self.assertEqual(t.wickets, 362)
        self.assertEqual(t.five_wickets, 23)
        self.assertEqual(t.ten_wickets, 6)
        self.assertEqual(t.best_bowling, "8/58")
        self.assertEqual(t.catches, 28)
        self.assertIsNone(t.stumpings)
        self.assertEqual(t.as_of_date, date(2014, 11, 5))

    def test_reverse_embedding_and_womens_columns(self) -> None:
        wt = """
{{Infobox cricketer
| name = Ellyse Perry
| female = true
| country = Australia
| batting = Right-handed
| bowling = Right-arm [[Fast bowling|fast-medium]]
| role = All-rounder
| column1 = [[Women's Test cricket|WTest]]
| matches1 = 15
| runs1 = 1,006
| top_score1 = 213[[Not out|*]]
| column2 = [[Women's One Day International|WODI]]
| matches2 = 165
| runs2 = 4,504
| column3 = [[Women's Twenty20 International|WT20I]]
| matches3 = 171
| runs3 = 2,201
| column4 = [[List A cricket|WLA]]
| matches4 = 269
| runs4 = 7,417
| club1 = [[New South Wales Breakers|New South Wales]]
| year1 = 2007/08–2018/19
| club2 = [[Victoria women's cricket team|Victoria]]
| year2 = 2019/20–present
| module = {{Infobox football biography|caps1=18|goals1=3}}
}}
"""
        parsed = parse_cricketer_page("Q600090", "Ellyse Perry", wt, "2026-03-10T12:00:00Z")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.infobox_depth, 0)
        self.assertEqual(parsed.enrichment.gender, "women")
        fmts = [c.format for c in parsed.career_totals]
        self.assertEqual(fmts, ["test", "odi", "t20i", "list_a"])
        self.assertEqual(parsed.career_totals[0].highest_score, "213*")
        # Fallback to revision timestamp when |date=/|year= omitted -> never None!
        self.assertEqual(parsed.career_totals[0].as_of_date, date(2026, 3, 10))
        # Clubs routed strictly to WNCL (women), NOT Sheffield Shield!
        comp_slugs = {c.competition_slug for c in parsed.club_stints}
        self.assertEqual(comp_slugs, {"womens-national-cricket-league"})
        # Verify Career Roster (Wikipedia) metas pass Check 9.5 (non-hyphenated season_label, year=0)
        metas = build_wikipedia_roster_competition_metas(parsed.club_stints)
        self.assertEqual(len(metas), 1)
        self.assertEqual(metas[0].season_label, "Career Roster (Wikipedia)")
        self.assertEqual(metas[0].season_start_year, 0)
        self.assertEqual(metas[0].coverage_status, "roster_only")
        self.assertEqual(metas[0].gender, "women")

    def test_legacy_keys_and_all_8_template_names(self) -> None:
        self.assertEqual(normalize_param_key("bat avg1"), "bat_avg1")
        self.assertEqual(normalize_param_key("100s/50s1"), "100s_50s1")
        self.assertEqual(normalize_param_key("fivefor1"), "five_for1")
        self.assertEqual(normalize_param_key("tenfor2"), "ten_for2")
        self.assertEqual(normalize_param_key("catches/stumpings1"), "catches_stumpings1")
        self.assertEqual(normalize_param_key("fullname"), "full_name")

        for tname in CRICKETER_INFOBOX_NAMES:
            wt = f"{{{{{tname.title()} | fullname = Sachin Ramesh Tendulkar | bat avg1 = 53.78 | column1 = Test | matches1 = 200 | runs1 = 15,921 | top score1 = 248[[not out|*]] | 100s/50s1 = 51/68 | catches/stumpings1 = 115/– }}}}"
            parsed = parse_cricketer_page("Q9488", "Sachin Tendulkar", wt, "2026-12-01T00:00:00Z")
            self.assertIsNotNone(parsed, tname)
            assert parsed is not None
            self.assertEqual(parsed.career_totals[0].runs, 15921)
            self.assertEqual(parsed.career_totals[0].highest_score, "248*")
            self.assertEqual(parsed.career_totals[0].batting_avg, 53.78)
            self.assertEqual(parsed.career_totals[0].hundreds, 51)
            self.assertEqual(parsed.career_totals[0].fifties, 68)
            self.assertEqual(parsed.career_totals[0].catches, 115)
            self.assertIsNone(parsed.career_totals[0].stumpings)

    def test_edge_cells_dates_and_nowiki(self) -> None:
        # Named flag df=yes BEFORE positional date args (Rachael Heyhoe Flint)
        self.assertEqual(parse_birth_date("{{Birth date|df=yes|1939|6|11}}"), date(1939, 6, 11))
        self.assertEqual(parse_birth_date("{{birth date and age|1984|02|17|df=yes}}"), date(1984, 2, 17))
        self.assertEqual(parse_birth_date("29 October 1885"), date(1885, 10, 29))
        # Approximate / year-only -> None (never fabricate 01-01!)
        self.assertIsNone(parse_birth_date("{{birth year and age|2000}}"))
        self.assertIsNone(parse_birth_date("{{circa}} 1814"))
        # Birth place &nbsp; handling
        self.assertEqual(parse_birth_place("[[Bombay]], [[Dominion&nbsp;of&nbsp;India]]"), ("Bombay", None))
        self.assertEqual(parse_birth_place("[[Wahroonga]], [[New South Wales]], Australia"), ("Wahroonga", "New South Wales"))
        # Career totals edge cells
        params = {
            "column1": "Test",
            "matches1": "133<ref>Including 1 Test for ICC World XI</ref>",
            "runs1": "1,256",
            "bat_avg1": "18.03–",
            "100s_50s1": "&ndash;/1",
            "deliveries1": "160",
            "wickets1": "800",
            "best_bowling1": "8/?",
            "catches_stumpings1": "85/",
            "date": "4 December",
            "year": "2014",
        }
        totals, _ = parse_career_totals("Q379709", params, "https://en.wikipedia.org/wiki/Test", "2026-12-01T00:00:00Z")
        self.assertEqual(len(totals), 1)
        ct = totals[0]
        self.assertEqual(ct.matches, 133)
        self.assertEqual(ct.batting_avg, 18.03)
        self.assertIsNone(ct.hundreds)
        self.assertEqual(ct.fifties, 1)
        self.assertEqual(ct.balls_bowled, 160)
        self.assertEqual(ct.overs_bowled, 26.4)
        self.assertEqual(ct.best_bowling, "8/?")
        self.assertEqual(ct.catches, 85)
        self.assertIsNone(ct.stumpings)
        self.assertEqual(ct.as_of_date, date(2014, 12, 4))
        # Nowiki does not break template scanning
        wt_nowiki = "{{Infobox cricketer|name=Test Player|batting=<nowiki>{{fake|pipe}}</nowiki>Right-handed}}"
        p_nw, _ = find_cricketer_infobox_params(wt_nowiki)
        self.assertIsNotNone(p_nw)
        assert p_nw is not None
        self.assertIn("Right-handed", p_nw["batting"])

    def test_deterministic_batching_cache_keys_and_redirect_skip(self) -> None:
        sl_a = {"Q3": "C", "Q1": "A", "Q2": "B"}
        sl_b = {"Q2": "B", "Q3": "C", "Q1": "A"}
        ch_a = chunk_sitelinks(sl_a, batch_size=2)
        ch_b = chunk_sitelinks(sl_b, batch_size=2)
        self.assertEqual(ch_a, ch_b)
        self.assertEqual(build_infobox_batch_cache_key(ch_a[0]), build_infobox_batch_cache_key(ch_b[0]))

        payload = {
            "query": {
                "redirects": [
                    {"from": "A", "to": "List of Singapore Twenty20 International cricketers"},
                    {"from": "B", "to": "B (cricketer)"},
                ],
                "pages": [
                    {"title": "List of Singapore Twenty20 International cricketers", "revisions": [{"timestamp": "2026-12-01T00:00:00Z", "slots": {"main": {"content": "list"}}}]},
                    {"title": "B (cricketer)", "revisions": [{"timestamp": "2026-12-01T00:00:00Z", "slots": {"main": {"content": "{{Infobox cricketer|batting=Left-handed}}"}}}]},
                ],
            }
        }
        resolved, missing, skipped = _resolve_batch_pages([("Q1", "A"), ("Q2", "B")], payload)
        self.assertEqual(skipped, 1)
        self.assertEqual(missing, 0)
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0][0], "Q2")
        self.assertEqual(resolved[0][1], "B (cricketer)")

    def test_uk_nationality_resolution_from_infobox_and_short_description(self) -> None:
        # 1. Short unlinked county club + UK birthplace resolves United Kingdom -> England
        wt_somerset = """
{{Infobox cricketer
| name = Alec Cunningham
| birth_place = Knowle, Somerset, England
| club1 = Somerset
}}
"""
        p1 = parse_cricketer_page("Q4714114", "Alec Cunningham", wt_somerset, "2026-12-01T00:00:00Z", {"nationality": "United Kingdom"})
        self.assertIsNotNone(p1)
        assert p1 is not None
        self.assertEqual(p1.enrichment.nationality, "England")

        # 2. Structured {{Short description|English cricketer}} resolves United Kingdom -> England
        wt_sd_eng = "{{Short description|English cricketer (1888–1966)}}\n{{Infobox cricketer | name = George Brook }}"
        p2 = parse_cricketer_page("Q5537285", "George Brook", wt_sd_eng, "2026-12-01T00:00:00Z", {"nationality": "United Kingdom"})
        self.assertIsNotNone(p2)
        assert p2 is not None
        self.assertEqual(p2.enrichment.nationality, "England")

        # 3. Generic {{Short description|British cricketer}} MUST NOT fabricate England!
        wt_sd_brit = "{{Short description|British cricketer}}\n{{Infobox cricketer | name = Mystery Player }}"
        p3 = parse_cricketer_page("Q999991", "Mystery Player", wt_sd_brit, "2026-12-01T00:00:00Z", {"nationality": "United Kingdom"})
        self.assertIsNotNone(p3)
        assert p3 is not None
        self.assertIsNone(p3.enrichment.nationality)

    def test_iter2_defect1_infobox_country_canonicalization_and_rejection(self) -> None:
        # Case normalization, demonyms, abbreviations, CWI aliases, parenthetical stripping, England and Wales
        valid_cases = [
            ("india", "India"),
            ("PAKISTAN", "Pakistan"),
            ("English", "England"),
            ("South African", "South Africa"),
            ("Australian", "Australia"),
            ("UAE", "United Arab Emirates"),
            ("USA", "United States"),
            ("St Kitts & Nevis", "West Indies"),
            ("Nevis", "West Indies"),
            ("Indies", "West Indies"),
            ("England and Wales", "England"),
            ("Sri lanka", "Sri Lanka"),
            ("srilanka", "Sri Lanka"),
            ("India(Assam)", "India"),
            ("[[South Africa]] (1998–2001)", "South Africa"),
        ]
        for raw, expected in valid_cases:
            got = _extract_infobox_nationality({"country": raw})
            self.assertEqual(got, expected, f"raw={raw!r}")
            self.assertIn(got, CANONICAL_CRICKET_NATIONS)

        # Multi-country <br> + parenthetical years
        self.assertEqual(
            normalize_infobox_countries("England (1990–1995)<br>Scotland (1996–2000)"),
            ["England", "Scotland"],
        )
        self.assertEqual(
            _extract_infobox_nationality({"country": "[[England]] (1990–1995)<br>[[Scotland]] (1996–2000)"}),
            "England",
        )

        # Reject non-nation composite/developmental/garbage strings
        for bad in (
            "International XI",
            "Young England",
            "World XI",
            "African XI",
            "Asian XI",
            "East Africa",
            "East and Central Africa",
            "Wicketkeeper",
            "Rohan Santosh Belekar",
            "Totally Made Up Place",
        ):
            self.assertIsNone(canonicalize_infobox_country(bad), f"bad={bad!r}")
            self.assertIsNone(_extract_infobox_nationality({"country": bad}), f"bad={bad!r}")

        # Composite team rejected -> falls back cleanly to Short description / birthplace
        self.assertEqual(
            _extract_infobox_nationality(
                {"country": "International XI", "birth_place": "Wales"},
                wikitext="{{Short description|Welsh cricketer}}",
            ),
            "Wales",
        )
        self.assertEqual(
            _extract_infobox_nationality(
                {"country": "Young England"},
                wikitext="{{Short description|English cricketer}}",
            ),
            "England",
        )
        self.assertEqual(
            _extract_infobox_nationality(
                {"country": "East Africa"},
                wikitext="{{Short description|Kenyan cricketer}}",
            ),
            "Kenya",
        )

    def test_iter2_defect2_european_comma_decimal_and_dot_thousands(self) -> None:
        # Comma decimals (no 100x inflation!)
        self.assertEqual(_parse_float_cell("16,72"), 16.72)
        self.assertEqual(_parse_float_cell("32,82"), 32.82)
        self.assertEqual(_parse_float_cell("31,15"), 31.15)
        self.assertEqual(_parse_float_cell("6,00"), 6.0)
        self.assertEqual(_parse_float_cell("1.234,56"), 1234.56)
        # Standard English floats + thousands commas preserved
        self.assertEqual(_parse_float_cell("99.94"), 99.94)
        self.assertEqual(_parse_float_cell("1,024.50"), 1024.5)
        self.assertEqual(_parse_float_cell("1,000"), 1000.0)

        # Dot thousands (no ~1000x truncation!)
        self.assertEqual(_parse_int_cell("6.055"), 6055)
        self.assertEqual(_parse_int_cell("11.454"), 11454)
        self.assertEqual(_parse_int_cell("41.007"), 41007)
        self.assertEqual(_parse_int_cell("10.958"), 10958)
        self.assertEqual(_parse_int_cell("15,921"), 15921)

        params = {
            "column1": "T20I",
            "matches1": "25",
            "runs1": "6.055",
            "bat_avg1": "16,72",
            "deliveries1": "11.454",
            "wickets1": "246",
            "bowl_avg1": "32,82",
        }
        totals, _ = parse_career_totals("Q1", params, "https://en.wikipedia.org/wiki/Test", "2026-12-01T00:00:00Z")
        self.assertEqual(len(totals), 1)
        self.assertEqual(totals[0].runs, 6055)
        self.assertEqual(totals[0].batting_avg, 16.72)
        self.assertEqual(totals[0].balls_bowled, 11454)
        self.assertEqual(totals[0].overs_bowled, 1909.0)
        self.assertEqual(totals[0].bowling_avg, 32.82)

    def test_iter2_defect3_opening_bowler_and_occasional_wk_roles(self) -> None:
        self.assertEqual(normalize_infobox_role("Opening bowler"), "bowler")
        self.assertEqual(normalize_infobox_role("Opening fast bowler"), "bowler")
        self.assertEqual(normalize_infobox_role("Opening pace bowler"), "bowler")
        self.assertEqual(normalize_infobox_role("Opening batter"), "batter")
        self.assertEqual(normalize_infobox_role("Opening batsman"), "batter")
        self.assertEqual(normalize_infobox_role("Opener"), "batter")
        # Occasional / occasionally / sometimes / part-time wicketkeeper qualifiers
        self.assertEqual(normalize_infobox_role("[[Batsman]], [[Wicket Keeper|Occasionally Wicket Keeper]]"), "batter")
        self.assertEqual(normalize_infobox_role("Occasionally [[Wicket-keeper-batter]] / [[All-rounder]]"), "all_rounder")
        self.assertEqual(normalize_infobox_role("Occasionally wicket-keeper-batter"), "batter")
        self.assertEqual(normalize_infobox_role("Batsman, sometimes wicket-keeper"), "batter")
        self.assertEqual(normalize_infobox_role("Batter, part-time wicket-keeper"), "batter")
        self.assertIsNone(normalize_infobox_role("Occasionally wicket-keeper"))

    def test_iter2_defect4_short_description_born_prefix_stripping(self) -> None:
        self.assertEqual(
            _extract_short_description_nation("{{Short description|English-born South African cricketer (born 1969)}}"),
            "South Africa",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|English-born Australian cricketer}}"),
            "Australia",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|Scottish-born Australian cricketer}}"),
            "Australia",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|English-born New Zealand cricketer}}"),
            "New Zealand",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|British-born Australian cricketer}}"),
            "Australia",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|South African-born Dutch cricketer}}"),
            "Netherlands",
        )
        self.assertIsNone(
            _extract_short_description_nation("{{Short description|Pakistani-born cricketer (born 1975)}}")
        )
        self.assertIsNone(
            _extract_short_description_nation("{{Short description|British cricketer}}")
        )

    def test_iter2_defect5_birth_date_and_age2_extracts_birth_not_reference_date(self) -> None:
        # Layla Tipton (Q106230002): ref date 2020-08-29, birth date 2002-03-19
        self.assertEqual(
            parse_birth_date("{{Birth date and age2|2020|8|29|2002|3|19|df=y}}"),
            date(2002, 3, 19),
        )
        # Malformed <6 int args MUST NOT fabricate reference date as DOB
        self.assertIsNone(parse_birth_date("{{birth date and age2|2020|8|29}}"))

    def test_iter2_hardening_h1_h2_h3(self) -> None:
        # H1: Tasmanian Tigers (women's cricket) -> WNCL Tasmanian Roar, and reject men's comps for women's clubs
        stints = parse_club_timelines(
            "Q21621458",
            {
                "club1": "[[Tasmanian Tigers (women's cricket)|Tasmania]]",
                "year1": "2019/20–present",
                "club2": "[[Colts Cricket Club women's]]",
                "club3": "[[KwaZulu-Natal Inland women's cricket team|KwaZulu-Natal Inland]]",
            },
            "https://en.wikipedia.org/wiki/Test",
        )
        self.assertEqual(len(stints), 1)
        self.assertEqual(stints[0].team_slug, "tasmanian-roar")
        self.assertEqual(stints[0].competition_slug, "womens-national-cricket-league")

        # H2: Reject ANY parenthetical disambiguator in should_expand_wikipedia_name
        self.assertFalse(should_expand_wikipedia_name("a-smith-12345678", "A Smith", "Alan Smith (English cricketer)"))
        self.assertFalse(should_expand_wikipedia_name("a-smith-12345678", "A Smith", "Alan Smith (born 1936)"))

        # H3a: Contradictory arm bowling styles return None
        self.assertIsNone(normalize_bowling_style("Right-arm orthodox"))
        self.assertIsNone(normalize_bowling_style("Left-arm legbreak"))

        # H3b: Nested templates inside triple-brace {{{param|{{small|Default}}}}}
        wt_triple = "{{Infobox cricketer | name = {{{param|{{small|Default}}}}} | batting = Left-handed }}"
        p_triple, _ = find_cricketer_infobox_params(wt_triple)
        self.assertIsNotNone(p_triple)
        assert p_triple is not None
        self.assertEqual(normalize_batting_hand(p_triple.get("batting")), "Left-hand bat")

    def test_m6_t2_club_year_dash_and_no_wrap_templates_and_roster_metas(self) -> None:
        from cricket_scrapers.models import InfoboxClubStintRecord

        self.assertEqual(_parse_first_club_year("2018{{endash}}present"), 2018)
        self.assertEqual(_parse_first_club_year("{{no wrap|1968/69–1974/75}}"), 1968)
        self.assertEqual(_parse_first_club_year("2022{{ndash}}2023"), 2022)
        self.assertEqual(_parse_first_club_year("2019{{spaced en dash}}present"), 2019)
        self.assertEqual(_parse_first_club_year("{{nowrap|c.1725–c.1740}}"), 0)
        self.assertEqual(_parse_first_club_year(""), 0)

        # build_wikipedia_roster_competition_metas excludes start_year == 0 stints
        stints = [
            InfoboxClubStintRecord(
                wikidata_qid="Q1",
                team_slug="yorkshire",
                team_name="Yorkshire",
                team_type="domestic_county",
                country="England",
                competition_slug="county-championship",
                start_year=0,
            ),
            InfoboxClubStintRecord(
                wikidata_qid="Q2",
                team_slug="lancashire",
                team_name="Lancashire",
                team_type="domestic_county",
                country="England",
                competition_slug="county-championship",
                start_year=1985,
            ),
        ]
        metas = build_wikipedia_roster_competition_metas(stints)
        self.assertEqual(len(metas), 1)
        self.assertEqual(metas[0].players_tracked, 1)
        self.assertEqual(metas[0].season_start_year, 0)
        self.assertEqual(metas[0].season_label, "Career Roster (Wikipedia)")

    def test_m6_t2_non_abbreviated_name_priority_and_non_infobox_fallback(self) -> None:
        # 1. Abbreviated |name= falls back to non-abbreviated resolved_title (CAG Russell -> Jack Russell)
        wt_russell = "{{Infobox cricketer | name = C. A. G. Russell | country = England }}"
        p_russell = parse_cricketer_page("Q3526211", "Jack Russell (cricketer, born 1887)", wt_russell)
        self.assertIsNotNone(p_russell)
        assert p_russell is not None
        self.assertTrue(p_russell.has_infobox)
        self.assertEqual(p_russell.enrichment.full_name, "Jack Russell")

        # 2. Abbreviated |name= and resolved_title fall back to non-abbreviated |full_name= (WG Grace)
        wt_grace = "{{Infobox cricketer | name = W. G. Grace | full_name = William Gilbert Grace | country = England }}"
        p_grace = parse_cricketer_page("Q313592", "W. G. Grace", wt_grace)
        self.assertIsNotNone(p_grace)
        assert p_grace is not None
        self.assertEqual(p_grace.enrichment.full_name, "William Gilbert Grace")
        self.assertIsNone(p_grace.enrichment.legal_full_name)

        # 3. Already-expanded DB name is NEVER overwritten by |full_name= via should_expand_wikipedia_name
        self.assertFalse(should_expand_wikipedia_name("sr-tendulkar-d2c2b2d5", "Sachin Tendulkar", "Sachin Ramesh Tendulkar"))

        # 4. Short description demonyms + british after 'cricketer' + non-infobox fallback
        self.assertEqual(
            _extract_short_description_nation("{{Short description|English cricketer and British Army general (1885–1979)}}"),
            "England",
        )
        self.assertEqual(
            _extract_short_description_nation("{{short description|Guyanese cricketer}}"),
            "West Indies",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|Barbadian cricketer (born 1960)}}"),
            "West Indies",
        )
        self.assertEqual(
            _extract_short_description_nation("{{Short description|Fijian cricketer}}"),
            "Fiji",
        )
        self.assertIsNone(_extract_short_description_nation("{{Short description|British cricketer}}"))

        # 5. Non-infobox page with verified Short description emits minimal result (has_infobox=False)
        wt_stub = "{{Short description|English cricketer (1870–1940)}}\n'''John Stub''' was an English cricketer."
        p_stub = parse_cricketer_page("Q123456", "John Stub (cricketer)", wt_stub)
        self.assertIsNotNone(p_stub)
        assert p_stub is not None
        self.assertFalse(p_stub.has_infobox)
        self.assertEqual(p_stub.enrichment.nationality, "England")
        self.assertEqual(p_stub.enrichment.full_name, "John Stub")
        self.assertEqual(p_stub.career_totals, [])
        self.assertEqual(p_stub.club_stints, [])
        self.assertIsNone(p_stub.enrichment.role)
        self.assertIsNone(p_stub.enrichment.batting_hand)

        # 6. Non-infobox page with no short description but expanding abbreviated DB name emits minimal result
        wt_pat = "'''Gordon Patrick''' was a first-class cricketer."
        p_pat = parse_cricketer_page(
            "Q998877",
            "Gordon Patrick",
            wt_pat,
            existing_ctx={"slug": "gm-patrick-q998877", "full_name": "GM Patrick"},
        )
        self.assertIsNotNone(p_pat)
        assert p_pat is not None
        self.assertFalse(p_pat.has_infobox)
        self.assertEqual(p_pat.enrichment.full_name, "Gordon Patrick")
        self.assertIsNone(p_pat.enrichment.nationality)

        # 7. Non-infobox page with generic British cricketer and non-abbreviated DB name returns None
        p_brit = parse_cricketer_page(
            "Q998878",
            "Unknown Brit",
            "{{Short description|British cricketer}}",
            existing_ctx={"slug": "unknown-brit-q998878", "full_name": "Unknown Brit"},
        )
        self.assertIsNone(p_brit)


if __name__ == "__main__":
    unittest.main()
