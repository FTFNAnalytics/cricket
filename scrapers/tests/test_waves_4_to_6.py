"""Unit tests for Waves 4-6: wikipedia_prose_teams, wikipedia_multilingual, global internet_archive_pd, and wikisource_pd."""

from __future__ import annotations

from datetime import date
import unittest

from cricket_scrapers.adapters import (
    internet_archive_pd,
    wikipedia_multilingual,
    wikipedia_prose_teams,
    wikisource_pd,
)


class TestWave4WikipediaProseTeams(unittest.TestCase):
    def test_extracts_team_year_nationality_school_and_guards_zero_stats(self) -> None:
        wt = """
'''Alec Price''' (31 March 1913 – 3 May 1999) was an Australian [[cricket]]er.
He played in two [[first-class cricket|first-class]] matches for [[Queensland cricket team|Queensland]] in 1945/46.
"""
        cats = [
            "Category:1913 births",
            "Category:Australian cricketers",
            "Category:Queensland cricketers",
            "Category:People educated at Brisbane Grammar School",
        ]
        comp_metas = {}
        bio, stints = wikipedia_prose_teams.parse_prose_page(
            "Q100177902",
            "Alec Price (cricketer)",
            wt,
            cats,
            player_name="Alec Price",
            gender="men",
            existing_nationality="Unknown",
            birth_year=1913,
            known_school_slug_by_name={"brisbane grammar school": "brisbane-grammar-school"},
            comp_metas=comp_metas,
        )
        self.assertIsNotNone(bio)
        assert bio is not None
        self.assertEqual(bio.nationality, "Australia")
        self.assertEqual(bio.origin_school_slug, "brisbane-grammar-school")
        self.assertEqual(bio.origin_club_slug, "queensland")
        self.assertEqual(len(stints), 1)
        self.assertEqual(stints[0].team_slug, "queensland")
        self.assertEqual(stints[0].season_start_year, 1945)
        self.assertEqual(stints[0].matches, 0)
        self.assertEqual(comp_metas[("sheffield-shield", "1945")].coverage_status, "roster_only")


class TestWave5WikipediaMultilingual(unittest.TestCase):
    def test_unicode_alias_normalization_preserves_south_asian_scripts(self) -> None:
        self.assertEqual(wikipedia_multilingual.normalize_unicode_alias("विराट कोहली (क्रिकेटर)"), "विराट कोहली")
        self.assertEqual(wikipedia_multilingual.normalize_unicode_alias("مشتاق محمد"), "مشتاق محمد")
        self.assertEqual(wikipedia_multilingual.normalize_unicode_alias("இராகுல் திராவிட்"), "இராகுல் திராவிட்")
        self.assertEqual(wikipedia_multilingual.normalize_unicode_alias("সাকিব আল হাসান"), "সাকিব আল হাসান")

    def test_multilingual_digit_translation_and_infobox_parse(self) -> None:
        wt_hi = """{{Infobox cricketer
| name = झूलन गोस्वामी
| country = भारतीय महिला
| birth_date = {{Birth date and age|१९८२|११|२५|df=yes}}
| batting = Right-handed
| bowling = Right-arm fast-medium
| role = Bowler
}}"""
        upd = wikipedia_multilingual.parse_multilingual_infobox("Q3526852", wt_hi)
        self.assertIsNotNone(upd)
        assert upd is not None
        self.assertEqual(upd.nationality, "India")
        self.assertEqual(upd.birth_date, date(1982, 11, 25))
        self.assertEqual(upd.batting_hand, "Right-hand bat")
        self.assertEqual(upd.bowling_style, "Right-arm fast-medium")
        self.assertEqual(upd.role, "bowler")


class TestWave6GlobalPublicDomainAndWikisource(unittest.TestCase):
    def test_global_club_allowlist_and_county_stopwords(self) -> None:
        self.assertIn("yorkshire", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)
        self.assertIn("melbourne", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)
        self.assertIn("bombay gymkhana", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("Yorkshire Club"))
        self.assertIsNone(internet_archive_pd.clean_and_validate_ocr_name("Melbourne Ground"))
        sample = """
BATTING AVERAGES 1894
G. Hirst, Yorkshire
H. Trumble, Melbourne
"""
        extracted = internet_archive_pd.parse_ocr_text(sample, "annalscricketar00readgoog", 1894, "England")
        by_name = {x.full_name: x for x in extracted}
        self.assertEqual(by_name["G. Hirst"].country, "England")
        self.assertEqual(by_name["G. Hirst"].team_slug, "yorkshire")
        self.assertEqual(by_name["H. Trumble"].country, "Australia")
        self.assertEqual(by_name["H. Trumble"].team_slug, "melbourne-cricket-club")

    def test_wikisource_dnb_title_cleaner(self) -> None:
        self.assertEqual(
            wikisource_pd._clean_dnb_person_name("Dictionary of National Biography, 1885-1900/Fuller Pilch"),
            "Fuller Pilch",
        )
        self.assertEqual(
            wikisource_pd._clean_dnb_person_name("Dictionary of National Biography, 1901 supplement/Grace, William Gilbert"),
            "William Gilbert Grace",
        )

    def test_m7_oxford_cambridge_and_format_consistency(self) -> None:
        self.assertNotIn("oxford", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)
        self.assertNotIn("cambridge", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)
        self.assertIn(("oxford", "England"), internet_archive_pd.COUNTRY_SCOPED_HISTORICAL_CLUBS)
        self.assertIn(("cambridge", "England"), internet_archive_pd.COUNTRY_SCOPED_HISTORICAL_CLUBS)
        self.assertNotIn("oxford", internet_archive_pd.OCR_STOPWORDS)
        self.assertNotIn("cambridge", internet_archive_pd.OCR_STOPWORDS)
        self.assertNotIn("victoria", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)
        self.assertNotIn("london", internet_archive_pd.VERIFIED_HISTORICAL_CLUBS)


if __name__ == "__main__":
    unittest.main()
