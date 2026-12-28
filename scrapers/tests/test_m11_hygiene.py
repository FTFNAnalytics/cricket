"""Unit tests for M11 code & data hygiene fixes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cricket_scrapers.adapters import internet_archive_pd, wikipedia_lists, wikisource_pd
from cricket_scrapers.adapters.internet_archive_pd import OcrExtractedPlayer, _ocr_skeleton, collapse_dropped_middle_initials
from cricket_scrapers.adapters.wikidata_bulk import load_enwiki_sitelinks, write_enwiki_sitelinks


class TestM11HygieneFixes(unittest.TestCase):
    def test_pune_warriors_india_maps_to_ipl_franchise(self) -> None:
        spec = wikipedia_lists.classify_list_page_team("List of Pune Warriors India cricketers")
        self.assertIsNotNone(spec)
        assert spec is not None
        self.assertEqual(spec.team_slug, "pune-warriors")
        self.assertEqual(spec.competition_slug, "indian-premier-league")
        self.assertEqual(spec.team_type, "franchise")
        self.assertEqual(spec.format, "franchise_t20")

    def test_pattern_f_keeps_lc_and_se_in_england_and_australia(self) -> None:
        eng_rows = internet_archive_pd.parse_ocr_text(
            "Braund, L. C., 12, 45\nBraund, L. C., 88\n",
            "eng-test-vol",
            1905,
            "England",
        )
        self.assertIn("l c braund", {r.full_name.lower().replace(".", "") for r in eng_rows})

        aus_rows = internet_archive_pd.parse_ocr_text(
            "Gregory, S. E., 10, 22\nGregory, S. E., 64\n",
            "aus-test-vol",
            1902,
            "Australia",
        )
        self.assertIn("s e gregory", {r.full_name.lower().replace(".", "") for r in aus_rows})

        # Lower Canada (LC) remains excluded in North American volumes
        ca_rows = internet_archive_pd.parse_ocr_text(
            "Montreal, L. C., 10\nMontreal, L. C., 20\n",
            "ca-test-vol",
            1880,
            "Canada",
        )
        self.assertEqual(ca_rows, [])

    def test_ocr_skeleton_orders_im_before_l_to_i(self) -> None:
        self.assertEqual(_ocr_skeleton("palmer"), "paimer")
        self.assertNotEqual(_ocr_skeleton("palmer"), _ocr_skeleton("pauner"))
        self.assertEqual(_ocr_skeleton("smith"), "smith")
        self.assertEqual(_ocr_skeleton("timms"), "tunms")

    def test_collapse_dropped_middle_initials_deterministic_and_club_scoped(self) -> None:
        p_short = OcrExtractedPlayer("A. Baines", "a baines", "surrey", "Surrey", "England", 1890, "unknown", "vol1", 2, True)
        p_long_other_club = OcrExtractedPlayer("A. M. Baines", "a m baines", "kent", "Kent", "England", 1890, "unknown", "vol1", 3, True)
        # Distinct verified clubs in the same volume must NOT collapse
        out = collapse_dropped_middle_initials({"a baines": p_short, "a m baines": p_long_other_club})
        self.assertEqual(set(out.keys()), {"a baines", "a m baines"})

        p_long_same_club = OcrExtractedPlayer("A. M. Baines", "a m baines", "surrey", "Surrey", "England", 1890, "unknown", "vol1", 3, True)
        out_a = collapse_dropped_middle_initials({"a baines": p_short, "a m baines": p_long_same_club})
        p_short_b = OcrExtractedPlayer("A. Baines", "a baines", "surrey", "Surrey", "England", 1890, "unknown", "vol1", 2, True)
        p_long_b = OcrExtractedPlayer("A. M. Baines", "a m baines", "surrey", "Surrey", "England", 1890, "unknown", "vol1", 3, True)
        out_b = collapse_dropped_middle_initials({"a m baines": p_long_b, "a baines": p_short_b})
        self.assertEqual(set(out_a.keys()), {"a m baines"})
        self.assertEqual(set(out_b.keys()), {"a m baines"})

    def test_wikisource_pd_counterfactual_and_relative_guards(self) -> None:
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "He was a noted lawyer and politician. He never played first-class cricket, preferring rowing."
            )
        )
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "He never played cricket for England during his military service in India."
            )
        )
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "He was a classical scholar and clergyman, though his brother was a famous cricketer."
            )
        )
        # Positive case still passes (including "not only" + abbreviated initials)
        self.assertTrue(
            wikisource_pd.is_verified_cricketer_bio(
                "John Doe (1850-1910), English cricketer, played for Kent and was not only a batsman but a fine bowler."
            )
        )
        # Lowercase text after abbreviation dot must NOT split the clause ("e.g. he was the father of")
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "He was the father of e.g. a famous cricketer who toured Australia."
            )
        )

    def test_enwiki_sitelinks_merge_preserves_existing_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_enwiki_sitelinks(root, {"Q1": "Existing_One", "Q2": "Existing_Two"}, 1, 0, p106_only_count=1)
            existing = load_enwiki_sitelinks(root)
            merged = dict(existing)
            merged.update({"Q2": "Updated_Two", "Q3": "New_Three"})
            write_enwiki_sitelinks(root, merged, 1, 0, p106_only_count=1)
            loaded = load_enwiki_sitelinks(root)
            self.assertEqual(loaded, {"Q1": "Existing_One", "Q2": "Updated_Two", "Q3": "New_Three"})


if __name__ == "__main__":
    unittest.main()
