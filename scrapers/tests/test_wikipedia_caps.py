"""Offline unit tests for M4 F8 Wikimedia Official International Cap Lists parser & guards."""

from __future__ import annotations

import unittest

from cricket_scrapers.adapters.wikipedia_caps import (
    CAP_PAGE_TITLE_RE,
    CapListPageSpec,
    ParsedCapRow,
    _is_excluded_heading_or_caption,
    build_candidate_cap_titles,
    build_validated_cap_records,
    extract_debut_year,
    extract_player_wiki_title,
    normalize_wiki_title,
    parse_cap_list_wikitext,
    parse_cap_number,
)


class TestCapCellParsers(unittest.TestCase):
    def test_parse_cap_number_variants(self) -> None:
        self.assertEqual(parse_cap_number("1"), 1)
        self.assertEqual(parse_cap_number("'''1'''"), 1)
        self.assertEqual(parse_cap_number("{{nts|42}}"), 42)
        self.assertEqual(parse_cap_number('<span style="display: none">0</span>1'), 1)
        self.assertEqual(parse_cap_number("{{sort|007|7}}"), 7)
        self.assertEqual(parse_cap_number("{{0}}9"), 9)
        self.assertEqual(parse_cap_number("{{hs|00}}12<ref>Debut note</ref>"), 12)
        self.assertEqual(parse_cap_number("187*"), 187)
        self.assertEqual(parse_cap_number("25 †"), 25)
        self.assertIsNone(parse_cap_number("0"))
        self.assertIsNone(parse_cap_number("—"))
        self.assertIsNone(parse_cap_number("N/A"))

    def test_extract_player_wiki_title_sortname_and_wikilinks(self) -> None:
        self.assertEqual(extract_player_wiki_title("{{sortname|Charles|Bannerman}}"), "Charles Bannerman")
        self.assertEqual(
            extract_player_wiki_title("{{sortname|Dave|Gregory|Dave Gregory (cricketer)}}"),
            "Dave Gregory (cricketer)",
        )
        self.assertEqual(
            extract_player_wiki_title("{{sortname|Tom|Garrett|dab=cricketer}}"),
            "Tom Garrett (cricketer)",
        )
        self.assertEqual(
            extract_player_wiki_title("{{sortname|Henry|Foley|dab=New Zealand cricketer}}"),
            "Henry Foley (New Zealand cricketer)",
        )
        # Empty first param (Afghanistan / Scotland / UAE)
        self.assertEqual(extract_player_wiki_title("{{sortname||Afsar Zazai}}"), "Afsar Zazai")
        self.assertEqual(
            extract_player_wiki_title("{{sortname||Asim Butt|dab=cricketer}}"),
            "Asim Butt (cricketer)",
        )
        # Explicit link=
        self.assertEqual(
            extract_player_wiki_title("{{sortname|A|Player|link=Custom Page (cricketer)}}"),
            "Custom Page (cricketer)",
        )
        # Explicit nolink=1 MUST return None (never match Bollywood actress Anushka Sharma!)
        self.assertIsNone(extract_player_wiki_title("{{sortname|Anushka|Sharma|nolink=1}}"))
        self.assertIsNone(extract_player_wiki_title("{{sortname|Unlinked|Player|nolink=yes}}"))
        # Bold / footnote / standard wikilink wrappers
        self.assertEqual(extract_player_wiki_title("'''{{sortname|Dan|Lawrence}}'''"), "Dan Lawrence")
        self.assertEqual(extract_player_wiki_title("[[Kepler Wessels]]<sup>1</sup>"), "Kepler Wessels")
        self.assertEqual(extract_player_wiki_title("[[File:Flag.svg|20px]] [[Wendy Blunsden|W. Blunsden]]"), "Wendy Blunsden")
        self.assertIsNone(extract_player_wiki_title("Plain unlinked text"))

    def test_extract_debut_year(self) -> None:
        self.assertEqual(extract_debut_year("1877–1879"), 1877)
        self.assertEqual(extract_debut_year("1991&ndash;1993"), 1991)
        self.assertEqual(extract_debut_year("1974"), 1974)
        self.assertIsNone(extract_debut_year("—"))

    def test_cap_page_title_regex_and_candidate_grid(self) -> None:
        self.assertIsNotNone(CAP_PAGE_TITLE_RE.match("List of India Test cricketers"))
        self.assertIsNotNone(CAP_PAGE_TITLE_RE.match("List of Netherlands women Test cricketers"))
        self.assertIsNotNone(CAP_PAGE_TITLE_RE.match("List of Barbados women Twenty20 International cricketers"))
        self.assertIsNone(CAP_PAGE_TITLE_RE.match("2005 ICC Super Series"))
        self.assertIsNone(CAP_PAGE_TITLE_RE.match("Lists of Twenty20 International cricketers"))
        cands = build_candidate_cap_titles()
        self.assertEqual(len(cands), 111 * 6)


class TestMultiEraCapTableParser(unittest.TestCase):
    def test_england_multi_era_and_decoy_exclusion(self) -> None:
        spec = CapListPageSpec("List of England Test cricketers", "England", "men", "test_cap")
        wt = """
== Key ==
{| class="wikitable"
! Cap !! Name
|-
| 1 || [[Wrong Key Row]]
|}

== Early years: 1877–1889 ==
{| class="wikitable sortable"
! rowspan="2" | Cap
! rowspan="2" | Name
! rowspan="2" | First
! colspan="3" | Batting
|-
! Runs !! HS !! Avg
|- align="center"
| 1
! scope="row" | {{sortname|Tom|Armitage}}
| 1877 || 33 || 21 || 11.00
|-
| 2
! scope="row" | {{sortname|Henry|Charlwood}}
| 1877 || 63 || 36 || 15.75
|}

== 2020s ==
{| class="wikitable sortable"
! Cap !! Name !! First
|-
| 700
! scope="row" | '''{{sortname|Dan|Lawrence}}'''
| 2021
|}

== Captains ==
{| class="wikitable"
! No. !! Name !! First
|-
| 1 || [[James Lillywhite]] || 1877
|}

== Shirt number history ==
{| class="wikitable"
! No. !! Name !! First
|-
| 66 || [[Joe Root]] || 2019
|}
"""
        rows = parse_cap_list_wikitext(wt, spec)
        self.assertEqual([(r.cap_number, r.wiki_title, r.debut_year) for r in rows], [
            (1, "Tom Armitage", 1877),
            (2, "Henry Charlwood", 1877),
            (700, "Dan Lawrence", 2021),
        ])

    def test_south_africa_post_1992_dynamic_column_indexing_and_double_pipe(self) -> None:
        spec = CapListPageSpec("List of South Africa Test cricketers", "South Africa", "men", "test_cap")
        wt = """
== Players from 1889 to 1970 ==
{| class="wikitable"
! colspan=4 | General
|-
! Cap !! Name !! First !! Last
|-
||1||{{sortname|Owen|Dunell}}||1889||1889
|}

== Players Since Readmission - 1992 to Present ==
{| class="wikitable"
! [[Cap (sport)|Cap]]
! Post-<br />1992<br />Cap
! Name
! First Test
! Last Test
|-
||236
|11||[[Tertius Bosch]]||1992||1992
|-
||323
|98||[[Kagiso Rabada]]||2015||2025
|}
"""
        rows = parse_cap_list_wikitext(wt, spec)
        self.assertEqual([(r.cap_number, r.wiki_title, r.debut_year) for r in rows], [
            (1, "Owen Dunell", 1889),
            (236, "Tertius Bosch", 1992),
            (323, "Kagiso Rabada", 2015),
        ])

    def test_womens_nts_and_inline_attrs_and_caption_decoy(self) -> None:
        spec = CapListPageSpec("List of Australia women ODI cricketers", "Australia", "women", "odi_cap")
        wt = """
== Players ==
{| class="wikitable"
! No. !! Name !! First
|-
| {{nts|1}}
| scope="row" align=left|[[Wendy Blunsden]]
| 1973
|-
| <span style="display: none">0</span>2
| scope="row" align=left|[[Ellyse Perry]]
| 2007
|}

{| class="wikitable"
|+ ODI captains
! No. !! Name !! First
|-
| 1 || [[Miriam Knee]] || 1973
|}
"""
        rows = parse_cap_list_wikitext(wt, spec)
        self.assertEqual([(r.cap_number, r.wiki_title, r.debut_year) for r in rows], [
            (1, "Wendy Blunsden", 1973),
            (2, "Ellyse Perry", 2007),
        ])

    def test_duplicate_cap_disambiguation_and_gender_guards(self) -> None:
        spec = CapListPageSpec("List of Bermuda ODI cricketers", "Bermuda", "men", "odi_cap")
        parsed = [
            ParsedCapRow(cap_number=1, wiki_title="Valid Player", debut_year=2006, spec=spec),
            # Live Wikipedia duplicate-cap typo (Bermuda ODI #37 claimed by 2 players -> both dropped!)
            ParsedCapRow(cap_number=37, wiki_title="Fiqre Crockwell", debut_year=2009, spec=spec),
            ParsedCapRow(cap_number=37, wiki_title="Kevon Fubler", debut_year=2009, spec=spec),
            # Disambiguation page -> rejected!
            ParsedCapRow(cap_number=5, wiki_title="Bashir Ahmad", debut_year=2006, spec=spec),
            # Gender mismatch -> skipped!
            ParsedCapRow(cap_number=6, wiki_title="Wrong Gender", debut_year=2006, spec=spec),
        ]
        title_to_qid = {
            "Valid Player": "Q101",
            "Fiqre Crockwell": "Q102",
            "Kevon Fubler": "Q103",
            "Wrong Gender": "Q105",
        }
        disambig = {"Bashir Ahmad"}
        qid_to_gender = {
            "Q101": "men",
            "Q102": "men",
            "Q103": "men",
            "Q105": "women",
        }
        records, telemetry = build_validated_cap_records(parsed, title_to_qid, disambig, qid_to_gender)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].wikidata_qid, "Q101")
        self.assertEqual(records[0].cap_number, 1)
        self.assertEqual(records[0].canonical_title, "Bermuda ODI Cap")
        self.assertEqual(telemetry["duplicate_cap_skipped"], 2)
        self.assertEqual(telemetry["disambiguation_rejected"], 1)
        self.assertEqual(telemetry["gender_mismatch_skipped"], 1)

    def test_iter2_defect6_turkey_caption_not_excluded_by_key_word_boundary(self) -> None:
        self.assertFalse(_is_excluded_heading_or_caption("Turkey T20I cricketers"))
        self.assertFalse(_is_excluded_heading_or_caption("Turkey women T20I cricketers"))
        self.assertTrue(_is_excluded_heading_or_caption("Key"))
        self.assertTrue(_is_excluded_heading_or_caption("ODI captains"))
        self.assertTrue(_is_excluded_heading_or_caption("Shirt number history"))

        spec = CapListPageSpec("List of Turkey Twenty20 International cricketers", "Turkey", "men", "t20i_cap")
        wt = """
== List of players ==
{| class="wikitable sortable"
|+ Turkey T20I cricketers
! Cap !! Name !! First
|-
| 1 || {{sortname|Cengiz|Akyüz}} || 2019
|-
| 2 || [[Gökhan Alta]] || 2019
|}
"""
        rows = parse_cap_list_wikitext(wt, spec)
        self.assertEqual([(r.cap_number, r.wiki_title, r.debut_year) for r in rows], [
            (1, "Cengiz Akyüz", 2019),
            (2, "Gökhan Alta", 2019),
        ])

    def test_iter2_defect7_nested_nowrap_sortname_india_t20i_cap_108(self) -> None:
        self.assertEqual(
            extract_player_wiki_title("{{nowrap|{{sortname|Ravisrinivasan Sai|Kishore}}}}"),
            "Ravisrinivasan Sai Kishore",
        )
        self.assertEqual(
            extract_player_wiki_title("{{small|{{nowrap|{{sortname|Test|Player|dab=cricketer}}}}}}"),
            "Test Player (cricketer)",
        )
        # Nested nolink=1 MUST still return None and NOT fall through to trailing wikilinks
        self.assertIsNone(
            extract_player_wiki_title("{{nowrap|{{sortname|Anushka|Sharma|nolink=1}}}} [[Decoy Link]]")
        )

        spec = CapListPageSpec("List of India Twenty20 International cricketers", "India", "men", "t20i_cap")
        wt = """
== Players ==
{| class="wikitable sortable"
! Cap !! Name !! First !! Last !! Mat
|-
|108
! scope="row" | {{nowrap|{{sortname|Ravisrinivasan Sai|Kishore}}}}
|| 2023 || 2023 || 3
|}
"""
        rows = parse_cap_list_wikitext(wt, spec)
        self.assertEqual([(r.cap_number, r.wiki_title, r.debut_year) for r in rows], [
            (108, "Ravisrinivasan Sai Kishore", 2023),
        ])

    def test_iter2_defect8_decoy_subheading_stack_and_sortname_namespace_filter(self) -> None:
        # 8a: Subheading under excluded parent section MUST inherit exclusion; sibling == Players == resets stack
        spec = CapListPageSpec("List of England ODI cricketers", "England", "men", "odi_cap")
        wt = """
== Captains ==
=== 1971–2000 ===
{| class="wikitable"
! No. !! Name !! First
|-
| 1 || [[Decoy Subheading Captain]] || 1971
|}

== Players ==
=== 1971–2000 ===
{| class="wikitable"
! No. !! Name !! First
|-
| 1 || [[Geoffrey Boycott]] || 1971
|}
"""
        rows = parse_cap_list_wikitext(wt, spec)
        self.assertEqual([(r.cap_number, r.wiki_title, r.debut_year) for r in rows], [
            (1, "Geoffrey Boycott", 1971),
        ])

        # 8b: Reject non-article namespaces inside {{sortname}}
        self.assertIsNone(extract_player_wiki_title("{{sortname|Foo|Bar|link=File:Pic.jpg}}"))
        self.assertIsNone(extract_player_wiki_title("{{sortname|Foo|Bar|Category:Cricketers}}"))
        self.assertIsNone(extract_player_wiki_title("{{sortname|Foo|Bar|link=Draft:New Page}}"))
        self.assertIsNone(extract_player_wiki_title("{{sortname|Foo|Bar|User:Editor}}"))
        self.assertIsNone(extract_player_wiki_title("{{sortname|Foo|Bar|Template:Infobox}}"))


if __name__ == "__main__":
    unittest.main()
