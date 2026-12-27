"""Unit tests for Milestone M9 (F16): Pre-1929 Public Domain OCR Expansion (internet_archive_pd & wikisource_pd)."""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from cricket_scrapers.adapters import internet_archive_pd, wikisource_pd
from cricket_scrapers.cache import SnapshotCache


class TestM9InternetArchivePdExpansion(unittest.TestCase):
    def test_volume_list_swaps_pre1929_bounds_and_strict_exclusions(self) -> None:
        idents = [v[0] for v in internet_archive_pd.PUBLIC_DOMAIN_VOLUMES]
        self.assertEqual(len(idents), len(set(idents)), "PUBLIC_DOMAIN_VOLUMES must not contain duplicate identifiers")
        self.assertEqual(len(idents), 75, f"Expected 75 verified pre-1929 PD volumes, got {len(idents)}")

        ident_set = set(idents)
        required_present = {
            "cihm_05337",
            "india.history.resource.84810",
            "annalsoffreefore00bedfrich",
            "wgcricketingremi00grac",
            "famouscricketers0000cwal",
            "sportingmemoriestroup",
            "southafricavengl0000will",
            "wicketsinwestort00fitz",
            "bawlforamericanc00wist",
            "internationalcri00lytt",
            "cricketguidehowt00wrig",
            "publicschoolmatc00galeiala",
            "cihm_18770",
            "constitutionrule00onta",
            "india.history.resource.89302",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1793",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1794",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1795",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1796",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1797",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1798",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1799",
            "crickethigwaysby0000unse",
            "englandovercrick0000dudl",
            "cricketbatmanshi0000cbfr",
            "cricket00hutcrich",
            "internationalcri00phil",
            "howtoplaycricket00newh",
            "the-cricket-players-pocket-companion-1859",
            "boysbookofcricke0000fahh",
            "cihm_52145",
        }
        self.assertTrue(required_present.issubset(ident_set), required_present - ident_set)

        excluded = {
            "in.ernet.dli.2015.460809",
            "in.ernet.dli.2015.412709",
            "in.ernet.dli.2015.249622",
            "in.ernet.dli.2015.418616",
            "in.ernet.dli.2015.239200",
            "in.ernet.dli.2015.233369",
            "in.ernet.dli.2015.317367",
            "dli.ernet.317367",
            "germantowncricke00germ",
            "in.ernet.dli.2015.503529",
            "page0009",
            "dli.ernet.5689",
            "india.history.resource.87471",
            "dli.ernet.27900",
            "memoriesetonand01lubbgoog",
            "sixtyyearsofcana00halluoft",
            "cu31924031254406",
            "bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1800",
        }
        self.assertEqual(ident_set & excluded, set(), f"Excluded IDs leaked into PUBLIC_DOMAIN_VOLUMES: {ident_set & excluded}")

        for ident, yr, _ctry, _title in internet_archive_pd.PUBLIC_DOMAIN_VOLUMES:
            self.assertGreaterEqual(yr, 1700, ident)
            self.assertLessEqual(yr, 1928, ident)
            self.assertNotEqual(yr, 1800, f"Sentinel year 1800 forbidden on {ident}")

    def test_patterns_d_e_f_curly_apostrophe_occ_gate_and_place_exclusions(self) -> None:
        sample = "\n".join(
            [
                "Fauquiere, F., run out 8",
                "Fauquiere, F., b Thompson 12",
                "Singleton, S., run out 4",
                "A. H. G. Morris (ma.), b Mason",
                "A. H. G. Morris (ma.), c Wilson",
                "R. F. Morris (mi.), b Risley",
                "J. O\u2019Donnell (ma.), lbw b Neksat",
                "J. O\u2019Donnell, b Neksat",
                "Beldam, G. W.",
                "Beldam, G. W., 42",
                "Bathurst, L. C. V., 256.",
                "Fredericton, N. B.",
                "Fredericton, N. B.",
                "Seabright, N.J., in Canada, 1888",
                "Seabright, N.J., in Canada, 1888",
                "London, N. W.",
                "London, N. W.",
                "Baroda, A. B.",
                "Baroda, A. B.",
                "Jackson, F. S.",
                "Jackson, F. S.",
                "C. Zug, b Smith",
                "C. Zug, run out",
                "G. C. B. Llewellyn, b Smith",
                "G. C. B. Llewellyn, not out",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", return_value=sample):
                res = internet_archive_pd.run(
                    cache=cache,
                    volumes=[("mock_vol", 1895, "England", "Mock Vol")],
                    place_stopwords=frozenset({"baroda"}),
                )

        emitted = {p.full_name for p in res.people}
        # Accepted (occ >= 2)
        for ok in ("F. Fauquiere", "A. H. G. Morris", "J. O'Donnell", "G. W. Beldam", "F. S. Jackson", "C. Zug", "G. C. B. Llewellyn"):
            self.assertIn(ok, emitted, f"Expected {ok!r} in {emitted}")
        # Rejected (occ == 1 or place/postcode exclusion)
        for bad in ("S. Singleton", "R. F. Morris", "L. C. V. Bathurst", "N. B. Fredericton", "N. J. Seabright", "N. W. London", "A. B. Baroda"):
            self.assertNotIn(bad, emitted, f"Should reject {bad!r}")

        # Verify strict roster_only & matches=0 on every emitted stint
        self.assertTrue(all(ps.matches == 0 and ps.source_id == "internet_archive_pd" for ps in res.player_seasons))
        self.assertTrue(all(cs.coverage_status == "roster_only" for cs in res.competition_seasons))

    def test_pattern_d_e_f_hocr_confidence_threshold_35(self) -> None:
        hocr_lines = [
            ("Fauquiere, F., run out", [("Fauquiere,", 39), ("F.,", 90), ("run", 90), ("out", 90)]),
            ("Fauquiere, F., b Smith", [("Fauquiere,", 33), ("F.,", 90), ("b", 90), ("Smith", 90)]),
            ("Beldam, G. W.", [("Beldam,", 55), ("G.", 90), ("W.", 90)]),
            ("Beldam, G. W.", [("Beldam,", 42), ("G.", 90), ("W.", 90)]),
            ("Hllles, R. W.", [("Hllles,", 17), ("R.", 90), ("W.", 90)]),
            ("Hllles, R. W.", [("Hllles,", 22), ("R.", 90), ("W.", 90)]),
        ]
        parsed = {
            p.full_name: p
            for p in internet_archive_pd.parse_ocr_text(
                "", "cihm_05337", 1895, "Canada", hocr_lines=hocr_lines
            )
        }
        # Only the 39-conf occurrence of Fauquiere passes (occ=1, NOT 2!)
        self.assertEqual(parsed["F. Fauquiere"].occurrences, 1)
        self.assertEqual(parsed["G. W. Beldam"].occurrences, 2)
        self.assertNotIn("R. W. Hllles", parsed)

    def test_no_hocr_goog_skipped_while_non_goog_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)

            def _hocr(ident: str, cache: SnapshotCache, force: bool = False):  # noqa: ARG001
                return None

            def _txt(ident: str, cache: SnapshotCache, force: bool = False):  # noqa: ARG001
                return "A. Alpha, Yorkshire\nB. Beta, Yorkshire\n"

            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", side_effect=_hocr),
                mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", side_effect=_txt) as mock_txt,
            ):
                res = internet_archive_pd.run(
                    cache=cache,
                    volumes=[
                        ("noisybook00testgoog", 1895, "England", "Noisy Goog"),
                        ("cleanbook00test", 1895, "England", "Clean Non-Goog"),
                    ],
                    use_hocr=True,
                )

        self.assertEqual(res.volumes_goog_skipped, 1)
        self.assertEqual(res.volumes_djvu_fallback, 1)
        self.assertEqual(res.volumes_processed, 1)
        mock_txt.assert_called_once()

    def test_pre1850_year_header_and_sentinel_1800_guard(self) -> None:
        sample = (
            "BATTING AVERAGES 1795\n"
            "J. Small, Hambledon\n"
            "BATTING AVERAGES 1800\n"
            "T. Walker, Hambledon\n"
        )
        parsed = {
            p.full_name: p
            for p in internet_archive_pd.parse_ocr_text(sample, "britcher_1795", 1795, "England")
        }
        self.assertEqual(parsed["J. Small"].season_year, 1795)
        self.assertEqual(parsed["T. Walker"].season_year, 1795)
        self.assertNotEqual(parsed["T. Walker"].season_year, 1800)

    def test_m9_corpus_audit_root_cause_fixes(self) -> None:
        sample = "\n".join(
            [
                "Sydney in 1834, the Australians winning by 64 runs. Scores,",
                "Major Anstruther, b Bovill",
                "Major Anstruther, c Metcalfe",
                "Major J. Spens, b Bovill",
                "Major J. Spens, not out",
                "Richard H. Reilly, Merion C. C. ; J. Barton King, Belmont C. C.",
                "C. D. Mclver, b Smith",
                "C. D. Mclver, not out",
                "J. Mcllwraith, b Smith",
                "J. Mcllwraith, not out",
                "A. McLean, b Smith",
                "A. McLean, not out",
                "2 Smich, E 47 b Boxall 3 b Sylvester",
                "Bayonne, N. J.",
                "Bayonne, N. J.",
                "Schenectady, N. Y.",
                "Schenectady, N. Y.",
                "Providence, R. I.",
                "Providence, R. I.",
                "N. B. Coleman, b Smith",
                "N. B. Coleman, not out",
            ]
        )
        parsed = {
            p.full_name: p
            for p in internet_archive_pd.parse_ocr_text(sample, "AmericanCricketerV3839", 1915, "United States")
        }
        # Sticky prose year 1834 must NOT leak into default_year=1915
        self.assertEqual(parsed["J. Spens"].season_year, 1915)
        self.assertNotIn("Major Anstruther", parsed)
        self.assertNotIn("Major J. Spens", parsed)
        self.assertNotIn("Richard H. Reilly", parsed)
        self.assertNotIn("C. D. Mclver", parsed)
        self.assertNotIn("J. Mcllwraith", parsed)
        self.assertIn("A. McLean", parsed)
        self.assertNotIn("E. Smich", parsed)
        self.assertNotIn("N. J. Bayonne", parsed)
        self.assertNotIn("N. Y. Schenectady", parsed)
        self.assertNotIn("R. I. Providence", parsed)
        # Real player initials in Pattern B remain intact
        self.assertIn("N. B. Coleman", parsed)

        # Cross-DB same-country edit-dist-1 blocks A. Leser & J. S. Brets, keeps cross-country R. Hargrave & high-conf C. C. Norris
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            hocr_us = [
                ("A. Leser, Germantown", [("A.", 90), ("Leser,", 39), ("Germantown", 90)]),
                ("J. S. Brets, b Stokes", [("J.", 90), ("S.", 90), ("Brets,", 45), ("b", 90), ("Stokes", 90)]),
                ("J. S. Brets, not out", [("J.", 90), ("S.", 90), ("Brets,", 43), ("not", 90), ("out", 90)]),
                ("C. C. Norris, Belmont", [("C.", 90), ("C.", 90), ("Norris,", 88), ("Belmont", 90)]),
                ("C. C. Norris, Belmont", [("C.", 90), ("C.", 90), ("Norris,", 85), ("Belmont", 90)]),
            ]
            hocr_ca = [
                ("Hargrave, R., b Gamble", [("Hargrave,", 93), ("R.,", 90), ("b", 90), ("Gamble", 90)]),
                ("Hargrave, R., not out", [("Hargrave,", 92), ("R.,", 90), ("not", 90), ("out", 90)]),
            ]
            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", return_value="<html></html>"),
                mock.patch.object(internet_archive_pd, "parse_hocr_lines", side_effect=[hocr_us, hocr_ca]),
            ):
                res = internet_archive_pd.run(
                    cache=cache,
                    volumes=[
                        ("us_vol", 1895, "United States", "US Vol"),
                        ("ca_vol", 1895, "Canada", "CA Vol"),
                    ],
                    use_hocr=True,
                    existing_ia_players=[
                        ("a lester", "United States", 1890),
                        ("j s bretz", "United States", 1897),
                        ("c c morris", "United States", 1895),
                        ("r hargraves", "United States", 1895),
                    ],
                )
        names = {p.full_name for p in res.people}
        self.assertNotIn("A. Leser", names)
        self.assertNotIn("J. S. Brets", names)
        self.assertIn("C. C. Norris", names)
        self.assertIn("R. Hargrave", names)

        # Titled DB names ("Lord Frederick Beauclerk") and OCR skeleton homoglyphs (Gobden/Homsby) block dupes
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            eng_txt = (
                "F. Beauclerk, Yorkshire\n"
                "F. G. Gobden, Yorkshire\n"
                "J. H. J. Homsby, Yorkshire\n"
                "A. Distinct, Yorkshire\n"
            )
            with mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", return_value=eng_txt):
                res2 = internet_archive_pd.run(
                    cache=cache,
                    volumes=[("ff_test", 1895, "England", "FF Test")],
                    existing_norm_names={
                        "lord frederick beauclerk": [1795],
                        "frank cobden": [1871],
                        "john hornsby": [1882],
                    },
                )
        self.assertEqual([p.full_name for p in res2.people], ["A. Distinct"])

    def test_ia_iter2_parser_digraph_prefix_skeleton_and_empty_hocr(self) -> None:
        # 1. victoria/london street-suffix exclusion, Pattern F surgical postal/club filter, Pattern C is_stat_row, B/D/E role='unknown'
        eng_lines = "\n".join(
            [
                "J. Jones, Victoria Street",
                "R. Smith, London Road",
                "M. A. Noble, 12",
                "M. A. Noble, 14",
                "G. A. Faulkner, 10",
                "G. A. Faulkner, 15",
                "Clarke, C. C., 12, 18",
                "Clarke, C. C., 20",
                "Suburb, C. C.",
                "Suburb, C. C.",
                "Clubname, F. C.",
                "Clubname, F. C.",
                "Ricketts, P. E., 10",
                "Ricketts, P. E., 22",
                "12 Fakebib, J. 1892",
                "12 Beldam, G. W. 42.5",
                "A. Batter, b Smith",
                "A. Batter, not out",
                "Surn, D., b Smith",
                "Surn, D., not out",
                "E. Morris (ma.), b Smith",
                "E. Morris (ma.), not out",
            ]
        )
        eng_parsed = {
            p.full_name: p
            for p in internet_archive_pd.parse_ocr_text(eng_lines, "eng_iter2", 1895, "England")
        }
        self.assertNotIn("J. Jones", eng_parsed)
        self.assertNotIn("R. Smith", eng_parsed)
        self.assertNotIn("C. C. Suburb", eng_parsed)
        self.assertNotIn("F. C. Clubname", eng_parsed)
        self.assertIn("C. C. Clarke", eng_parsed)
        self.assertIn("P. E. Ricketts", eng_parsed)
        self.assertFalse(eng_parsed["J. Fakebib"].club_verified)
        self.assertTrue(eng_parsed["G. W. Beldam"].club_verified)
        self.assertEqual(eng_parsed["A. Batter"].role_hint, "unknown")
        self.assertEqual(eng_parsed["D. Surn"].role_hint, "unknown")
        self.assertEqual(eng_parsed["E. Morris"].role_hint, "unknown")

        aus_parsed = {
            p.full_name: p
            for p in internet_archive_pd.parse_ocr_text("J. Jones, Victoria\n", "aus_iter2", 1895, "Australia")
        }
        self.assertIn("J. Jones", aus_parsed)

        # Pattern F keeps real Test players M. A. Noble / G. A. Faulkner / V. T. Trumper
        pf_lines = "\n".join(["Noble, M. A.", "Noble, M. A.", "Faulkner, G. A.", "Faulkner, G. A.", "Trumper, V. T.", "Trumper, V. T."])
        pf_parsed = {p.full_name for p in internet_archive_pd.parse_ocr_text(pf_lines, "pf_iter2", 1902, "Australia")}
        self.assertTrue({"M. A. Noble", "G. A. Faulkner", "V. T. Trumper"}.issubset(pf_parsed))

        # 2. Digraph collapse (rn->m, li->h, vv->w) & hyphen/prolific-safe prefix collapse
        mk = internet_archive_pd.OcrExtractedPlayer
        digraph_in = {
            "a w cornwallis": mk("A. W. Cornwallis", "a w cornwallis", "english-xi-historical", "Eng", "England", 1895, "unknown", "v1", "u", False, 3, 240.0, 3),
            "a w cornvvallis": mk("A. W. Cornvvallis", "a w cornvvallis", "english-xi-historical", "Eng", "England", 1895, "unknown", "v1", "u", False, 1, 45.0, 1),
            "r fowlis": mk("R. Fowlis", "r fowlis", "english-xi-historical", "Eng", "England", 1895, "unknown", "v1", "u", False, 3, 240.0, 3),
            "r fowhs": mk("R. Fowhs", "r fowhs", "english-xi-historical", "Eng", "England", 1895, "unknown", "v1", "u", False, 1, 45.0, 1),
            "w beldham": mk("W. Beldham", "w beldham", "english-xi-historical", "Eng", "England", 1895, "unknown", "v1", "u", False, 4, 320.0, 4),
            "w beldliam": mk("W. Beldliam", "w beldliam", "english-xi-historical", "Eng", "England", 1895, "unknown", "v1", "u", False, 1, 45.0, 1),
        }
        digraph_out = internet_archive_pd.collapse_ocr_near_duplicates(digraph_in)
        self.assertEqual(set(digraph_out), {"a w cornwallis", "r fowlis", "w beldham"})

        pref_in = {
            "a baines": mk("A. Baines", "a baines", "canadian-xi-historical", "Can", "Canada", 1895, "unknown", "cihm_05337", "u", False, 2, 160.0, 2),
            "a m baines": mk("A. M. Baines", "a m baines", "canadian-xi-historical", "Can", "Canada", 1895, "unknown", "cihm_05337", "u", False, 3, 250.0, 3),
            "r garnett": mk("R. Garnett", "r garnett", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 5, 400.0, 5),
            "r j garnett": mk("R. J. Garnett", "r j garnett", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 2, 160.0, 2),
            "a jones": mk("A. Jones", "a jones", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 2, 160.0, 2),
            "a lloyd jones": mk("A. Lloyd-Jones", "a lloyd jones", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 2, 160.0, 2),
            "j laing": mk("J. Laing", "j laing", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 2, 160.0, 2),
            "j a laing": mk("J. A. Laing", "j a laing", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 2, 160.0, 2),
            "j b laing": mk("J. B. Laing", "j b laing", "english-xi-historical", "Eng", "England", 1895, "unknown", "ff", "u", False, 2, 160.0, 2),
        }
        pref_out = internet_archive_pd.collapse_dropped_middle_initials(pref_in)
        self.assertNotIn("a baines", pref_out)
        self.assertEqual(pref_out["a m baines"].occurrences, 5)
        self.assertIn("r garnett", pref_out)
        self.assertIn("r j garnett", pref_out)
        self.assertIn("a jones", pref_out)
        self.assertIn("a lloyd jones", pref_out)
        self.assertIn("j laing", pref_out)

        # 3. v2_nof skeleton (NO f->p!), country-scoped, exact-mi g->c (catches G. E. Gobb at conf=62)
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            eng_hocr = [
                ("C. J. Gierke, b Smith", [("C.", 90), ("J.", 90), ("Gierke,", 53), ("b", 90), ("Smith", 90)]),
                ("C. J. Gierke, not out", [("C.", 90), ("J.", 90), ("Gierke,", 53), ("not", 90), ("out", 90)]),
                ("G. E. Gobb, b Smith", [("G.", 90), ("E.", 90), ("Gobb,", 62), ("b", 90), ("Smith", 90)]),
                ("G. E. Gobb, not out", [("G.", 90), ("E.", 90), ("Gobb,", 62), ("not", 90), ("out", 90)]),
                ("F. Solbee, b Smith", [("F.", 90), ("Solbee,", 61), ("b", 90), ("Smith", 90)]),
                ("F. Solbee, not out", [("F.", 90), ("Solbee,", 61), ("not", 90), ("out", 90)]),
                ("H. J. Ferkins, b Smith", [("H.", 90), ("J.", 90), ("Ferkins,", 78), ("b", 90), ("Smith", 90)]),
                ("H. J. Ferkins, not out", [("H.", 90), ("J.", 90), ("Ferkins,", 77), ("not", 90), ("out", 90)]),
            ]
            us_hocr = [
                ("H. Magee, b Smith", [("H.", 90), ("Magee,", 85), ("b", 90), ("Smith", 90)]),
                ("H. Magee, not out", [("H.", 90), ("Magee,", 85), ("not", 90), ("out", 90)]),
                ("H. S. Hamed, b Smith", [("H.", 90), ("S.", 90), ("Hamed,", 51), ("b", 90), ("Smith", 90)]),
                ("H. S. Hamed, not out", [("H.", 90), ("S.", 90), ("Hamed,", 51), ("not", 90), ("out", 90)]),
                ("J. P. Doman, b Smith", [("J.", 90), ("P.", 90), ("Doman,", 42), ("b", 90), ("Smith", 90)]),
                ("J. P. Doman, not out", [("J.", 90), ("P.", 90), ("Doman,", 42), ("not", 90), ("out", 90)]),
            ]
            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", return_value="<html></html>"),
                mock.patch.object(internet_archive_pd, "parse_hocr_lines", side_effect=[eng_hocr, us_hocr]),
            ):
                res3 = internet_archive_pd.run(
                    cache=cache,
                    volumes=[
                        ("eng_skel", 1895, "England", "Eng Skel"),
                        ("us_skel", 1915, "United States", "US Skel"),
                    ],
                    use_hocr=True,
                    existing_ia_players=[
                        ("charles clerke", "England", 1879),
                        ("charles edward cobb", "England", 1885),
                        ("frank solbe", "England", 1893),
                        ("henry perkins", "England", 1854),
                        ("henry mace", "England", 1895),
                        ("h s harned", "United States", 1913),
                        ("john dornan", "United States", 1902),
                    ],
                )
        emitted3 = {p.full_name for p in res3.people}
        for blocked in ("C. J. Gierke", "G. E. Gobb", "F. Solbee", "H. S. Hamed", "J. P. Doman"):
            self.assertNotIn(blocked, emitted3, f"Should block OCR dupe {blocked!r}")
        for kept in ("H. J. Ferkins", "H. Magee"):
            self.assertIn(kept, emitted3, f"Should keep distinct player {kept!r}")

        # 4. Empty hOCR HTML preserves M7 contract (volumes_processed=1, volumes_hocr=0, people=[]); missing both hOCR & txt fails
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", return_value="<html><body></body></html>"),
                mock.patch.object(internet_archive_pd, "parse_hocr_lines", return_value=[]),
            ):
                res4 = internet_archive_pd.run(
                    cache=cache,
                    volumes=[("empty_hocr", 1895, "England", "Empty")],
                    use_hocr=True,
                )
        self.assertEqual(res4.volumes_processed, 1)
        self.assertEqual(res4.volumes_hocr, 0)
        self.assertEqual(res4.people, [])
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(internet_archive_pd, "_fetch_volume_hocr_html", return_value=None),
                mock.patch.object(internet_archive_pd, "_fetch_volume_ocr_text", return_value=None),
            ):
                res5 = internet_archive_pd.run(
                    cache=cache,
                    volumes=[("missing_all", 1895, "England", "Missing")],
                    use_hocr=True,
                )
        self.assertEqual(res5.volumes_processed, 0)
        self.assertEqual(res5.volumes_failed, 1)


class TestM9WikisourcePdExpansion(unittest.TestCase):
    def test_multi_work_title_matching_and_name_cleaning(self) -> None:
        self.assertIsNotNone(wikisource_pd._match_work("Dictionary of National Biography, 1927 supplement/Steel, Allan Gibson"))
        self.assertIsNotNone(wikisource_pd._match_work("The Indian Biographical Dictionary (1915)/Billimoria, Boman D."))
        self.assertIsNotNone(wikisource_pd._match_work("Thom's Irish Who's Who/Lloyd, Richard Averell"))
        self.assertIsNotNone(wikisource_pd._match_work("Alumni Oxonienses: the Members of the University of Oxford, 1715-1886/Leigh, Edward Chandos"))
        self.assertIsNotNone(wikisource_pd._match_work("The Dictionary of Australasian Biography/Midwinter, William"))
        self.assertIsNotNone(wikisource_pd._match_work("Men-at-the-Bar/Aspinall, John Bridge"))
        self.assertIsNotNone(wikisource_pd._match_work("1911 Encyclopædia Britannica/Grace, William Gilbert"))
        # Fiction / non-biographical titles rejected
        self.assertIsNone(wikisource_pd._match_work("The Wounded Cricketer (Not by Walt Whitman)"))
        self.assertIsNone(wikisource_pd._match_work("A Thief in the Night"))

        self.assertEqual(
            wikisource_pd._clean_dnb_person_name("Thom's Irish Who's Who/Gwynn, Rev. Robert Malcolm"),
            "Robert Malcolm Gwynn",
        )
        self.assertEqual(
            wikisource_pd._clean_dnb_person_name("Thom's Irish Who's Who/Rait Kerr, Captain Rowan Scrope"),
            "Rowan Scrope Rait Kerr",
        )
        self.assertEqual(
            wikisource_pd._clean_dnb_person_name("Thom's Irish Who's Who/Poore, Brig.-General Robert Montagu"),
            "Robert Montagu Poore",
        )
        self.assertEqual(
            wikisource_pd._clean_dnb_person_name("The Indian Biographical Dictionary (1915)/Billimoria, Boman D."),
            "Boman D. Billimoria",
        )

    def test_strict_cricketer_role_verification(self) -> None:
        self.assertTrue(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Billimoria, Boman D., a well known Parsi bowler; figures very largely in Indian Cricket matches.</p>",
                "The Indian Biographical Dictionary (1915)/Billimoria, Boman D.",
            )
        )
        self.assertTrue(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Lloyd, Richard Averell; played cricket for Ireland, 1910-11-12-13-14 and 1921; b. 4th August, 1891.</p>",
                "Thom's Irish Who's Who/Lloyd, Richard Averell",
            )
        )
        # Organizer / author / patron only must be rejected
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Patel, Framji, J. M.; b. 1857; has taken a keen interest in cricket; inaugurated Presidency Cricket Matches. Publications: Stray Thoughts on Indian Crickets.</p>",
                "The Indian Biographical Dictionary (1915)/Patel, Framji, J. M.",
            )
        )
        # Club president only must be rejected
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>John Smith (1850-1910) was a politician and president of the Surrey County Cricket Club in 1892.</p>",
                "Dictionary of National Biography, 1912 supplement/Smith, John",
            )
        )
        # Insect / non-person EB1911 rejected
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>The mole cricket is a burrowing species of insect in the family Gryllotalpidae.</p>",
                "1911 Encyclopædia Britannica/Cricket (insect)",
            )
        )
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Denotation is a logical term referencing a famous cricketer.</p>",
                "1911 Encyclopædia Britannica/Denotation",
            )
        )
        # Casual school/recreation, counterfactual, and relative mentions must be rejected
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>He played cricket with Mrs. Nicolls's little daughter and wrote famous novels.</p>",
                "Dictionary of National Biography, 1912 supplement/Meredith, George",
            )
        )
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Had fate made him a professional cricketer, he would probably have acquired fame as a bowler.</p>",
                "Dictionary of National Biography, 1912 supplement/Osborne, Walter Frederick",
            )
        )
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Mr. McDonnell, who was the father of the well-known cricketer, retired from public life in 1889.</p>",
                "The Dictionary of Australasian Biography/McDonnell, Hon. Morgan Augustus",
            )
        )
        self.assertFalse(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>He played cricket and football at school, wrote verse, and died at sea in 1915.</p>",
                "Dictionary of National Biography, 1927 supplement/Brooke, Rupert",
            )
        )
        # Genuine captain of Dublin University & Gentlemen of Ireland passes
        self.assertTrue(
            wikisource_pd.is_verified_cricketer_bio(
                "<p>Hynes, His Honour John W., formerly Captain of Dublin University Cricket Eleven, and of the Gentlemen of Ireland.</p>",
                "Thom's Irish Who's Who/Hynes, His Honour John W.",
            )
        )

    def test_middle_name_and_initial_only_homonym_dedup(self) -> None:
        known = {
            "andrew stoddart": [1885],
            "william gilbert grace": [1870],
            "j jackson": [1855],
            "john jackson": [1855],
            "frederick ponsonby 6th earl of bessborough": [1837],
        }
        first_sur, init_only = wikisource_pd._build_homonym_indexes(known)
        # Dropped middle name matches Andrew Stoddart
        self.assertTrue(
            wikisource_pd.is_duplicate_person("andrew ernest stoddart", 1885, known, first_sur, init_only)
        )
        # Exact alias-like match
        self.assertTrue(
            wikisource_pd.is_duplicate_person("william gilbert grace", 1872, known, first_sur, init_only)
        )
        # Peerage family-name match (Frederick Ponsonby, 6th Earl of Bessborough)
        self.assertTrue(
            wikisource_pd.is_duplicate_person("frederick george brabazon ponsonby", 1837, known, first_sur, init_only)
        )
        # Exact (surname, DOB) catches nickname pair Richard Averell Lloyd == Dickie Lloyd
        self.assertTrue(
            wikisource_pd.is_duplicate_person(
                "richard averell lloyd",
                1913,
                known,
                first_sur,
                init_only,
                birth_date_iso="1891-08-04",
                existing_dob_surnames=frozenset({("lloyd", "1891-08-04")}),
            )
        )
        # Same-country edit-dist-1 surname +/-2 birth years is routed to ERQ (NOT silently dropped!)
        self.assertFalse(
            wikisource_pd.is_duplicate_person(
                "mervanji pavi",
                1889,
                known,
                first_sur,
                init_only,
                birth_year=1867,
                country="India",
                existing_country_init_surs={("India", "m"): [("pavri", 1866, "pid-pavri")]},
            )
        )
        self.assertFalse(
            wikisource_pd.is_duplicate_person(
                "ramesh patil",
                1890,
                known,
                first_sur,
                init_only,
                birth_year=1868,
                country="India",
                existing_country_init_surs={("India", "r"): [("patel", 1868, "pid-patel")]},
            )
        )
        self.assertFalse(
            wikisource_pd.is_duplicate_person(
                "james smyth",
                1880,
                known,
                first_sur,
                init_only,
                birth_year=1858,
                country="England",
                existing_country_init_surs={("England", "j"): [("smith", 1858, "pid-smith")]},
            )
        )
        self.assertEqual(
            wikisource_pd.find_ambiguous_ed1_matches(
                "mervanji pavi",
                birth_year=1867,
                country="India",
                existing_country_init_surs={("India", "m"): [("pavri", 1866, "pid-pavri")]},
            ),
            [("pavri", 1866, "pid-pavri")],
        )
        # Initial-only DB row blocks matching-initial same era
        self.assertTrue(
            wikisource_pd.is_duplicate_person("joseph jackson", 1858, known, first_sur, init_only)
        )
        # Distinct full names far from any initial-only match remain distinct
        known2 = {"john jackson": [1855]}
        fs2, io2 = wikisource_pd._build_homonym_indexes(known2)
        self.assertFalse(
            wikisource_pd.is_duplicate_person("james jackson", 1855, known2, fs2, io2)
        )
        # Place inside born phrase parses correctly ("b. Navsari, 1867")
        self.assertEqual(wikisource_pd._infer_active_year("Pavi, Dr. Mervanji; b. Navsari, 1867; returned 1837."), 1889)

    def test_run_emits_strict_roster_only_and_dedups_across_works(self) -> None:
        html_billimoria = "<p>Billimoria, Boman D., a well known Parsi bowler; figures very largely in Indian Cricket matches.</p>"
        html_hynes = "<p>Hynes, His Honour John W., b. 1888, formerly Captain of Dublin University Cricket Eleven, and of the Gentlemen of Ireland.</p>"
        html_stoddart = "<p>Stoddart, Andrew Ernest (1863-1915), English cricketer, played for England and Middlesex.</p>"
        html_pavi = "<p>Pavi, Dr. Mervanji; prominent Indian Cricketeer; b. Navsari, 1867; played cricket for the Middlesex County.</p>"
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with (
                mock.patch.object(wikisource_pd, "_fetch_category_titles", return_value=set()),
                mock.patch.object(
                    wikisource_pd,
                    "_search_titles",
                    return_value={
                        "The Indian Biographical Dictionary (1915)/Billimoria, Boman D.",
                        "The Indian Biographical Dictionary (1915)/Pavi, Dr. Mervanji",
                        "Thom's Irish Who's Who/Hynes, His Honour John W.",
                        "Dictionary of National Biography, 1927 supplement/Stoddart, Andrew Ernest",
                    },
                ),
                mock.patch.object(
                    wikisource_pd,
                    "_fetch_ws_parse_html",
                    side_effect=lambda _c, t, force=False, **_kw: (
                        html_billimoria
                        if "Billimoria" in t
                        else (html_hynes if "Hynes" in t else (html_pavi if "Pavi" in t else html_stoddart))
                    ),
                ),
            ):
                res = wikisource_pd.run(
                    cache=cache,
                    existing_norm_names={"andrew stoddart": [1885]},
                    existing_country_init_surs={("India", "m"): [("pavri", 1866, "pid-pavri")]},
                )

        self.assertEqual(res.new_players_emitted, 2)
        self.assertEqual(len(res.erq_candidates), 1)
        self.assertEqual(res.erq_candidates[0]["raw_name"], "Mervanji Pavi")
        self.assertEqual(res.erq_candidates[0]["candidate_person_ids"], ["pid-pavri"])
        self.assertEqual(res.erq_candidates[0]["source_id"], "wikisource_pd")
        by_nm = {p.full_name: (p, ps) for p, ps in zip(res.people, res.player_seasons)}
        self.assertEqual(by_nm["Boman D. Billimoria"][0].nationality, "India")
        self.assertEqual(by_nm["Boman D. Billimoria"][1].competition_slug, "indian-historical-club-cricket")
        self.assertEqual(by_nm["John W. Hynes"][0].nationality, "Ireland")
        self.assertEqual(by_nm["John W. Hynes"][1].competition_slug, "irish-historical-club-cricket")
        self.assertTrue(all(p.source_id == "wikisource_pd" for p in res.people))
        self.assertTrue(all(ps.matches == 0 for ps in res.player_seasons))
        self.assertTrue(all(cs.coverage_status == "roster_only" for cs in res.competition_seasons))
        self.assertEqual(res.by_work, {"indian_bio_1915": 1, "thoms_1923": 1})

    def test_wikisource_iter2_counterfactuals_nested_html_peerages_dates_and_http(self) -> None:
        # Real-world FPs (Watts & Mahaffy) and synthetic counterfactuals
        false_cases = [
            (
                "He studied under Nicolas Wanostrocht, who kept a school at Blackheath, and who was at the same time a professional cricketer and writer on cricket under the name of Nicholas Felix.",
                "Dictionary of National Biography, 1912 supplement/Watts, George Frederic",
            ),
            (
                "In college he was captain of the cricket eleven and shot in the Irish team at Wimbledon, besides taking an active interest in music.",
                "Thom's Irish Who's Who/Mahaffy, John Pentland",
            ),
            ("He might have been a famous English cricketer had he stayed in England.", "DNB/Test"),
            ("He could have been a professional cricketer if he had not taken orders.", "DNB/Test"),
            ("He was never a first-class cricketer, though he enjoyed the game at school.", "DNB/Test"),
            ("He was not a county cricketer, merely a lifelong supporter.", "DNB/Test"),
            ("He was the nephew of the well-known English cricketer who toured Australia.", "DNB/Test"),
            ("He was the cousin of a celebrated Australian batsman and served in India.", "DNB/Test"),
            ("He was a noted umpire in Indian cricket matches for twenty years.", "DNB/Test"),
            ("He was a keen spectator in Indian cricket matches throughout the 1890s.", "DNB/Test"),
            ("He was a commentator in Indian cricket matches and wrote several pamphlets.", "DNB/Test"),
            (
                "<div class='ws-noexport'><div>See also: an English cricketer.</div></div><p>He was a noted chemist who studied alkaloids in London and never played sport.</p>",
                "Dictionary of National Biography, 1912 supplement/Chemist, John",
            ),
            (
                "<div class='noprint'><div class='navbox'><span>Bowler, Henry Alexander, famous English cricketer.</span></div></div><p>He was a Victorian landscape painter born in Leeds.</p>",
                "DNB/Painter",
            ),
            ("He captained the Oxford University football eleven in 1892 and wrote law treatises.", "DNB/Law"),
        ]
        for html, title in false_cases:
            self.assertFalse(wikisource_pd.is_verified_cricketer_bio(html, title), f"Should reject: {title} :: {html}")

        # Genuine bios that MUST remain True
        true_cases = [
            (
                "Edward Grace (1841-1911), brother of W. G. Grace, was a famous English cricketer who played for Gloucestershire.",
                "Dictionary of National Biography, 1912 supplement/Grace, Edward",
            ),
            (
                "He played cricket at school; he was considered not only certain of a place in the Cambridge eleven.",
                "Dictionary of National Biography, 1927 supplement/Steel, Allan Gibson",
            ),
            (
                "He was formerly president of the club, was a famous English cricketer who toured South Africa.",
                "DNB/Leader",
            ),
            (
                "He was a cousin of the governor, yet himself played first-class cricket for Surrey for ten seasons.",
                "DNB/Cousin",
            ),
            (
                "He played in Indian cricket matches and bowled for the Parsees in Bombay.",
                "The Indian Biographical Dictionary (1915)/Player, A.",
            ),
            (
                "He was noted for captaining the Gentlemen of Ireland cricket eleven on two tours.",
                "Thom's Irish Who's Who/Capt, A.",
            ),
        ]
        for html, title in true_cases:
            self.assertTrue(wikisource_pd.is_verified_cricketer_bio(html, title), f"Should accept: {title} :: {html}")

        # Peerage middle-name, baronet, and non-peer exclusion
        known_peers = {
            "frederick george brabazon ponsonby 6th earl of bessborough": [1837],
            "sir michael shaw stewart 7th baronet": [1850],
            "charles duke yonge": [1840],
        }
        p_fs, _p_io = wikisource_pd._build_homonym_indexes(known_peers)
        self.assertIn(("frederick", "ponsonby"), p_fs)
        self.assertNotIn(("frederick", "george"), p_fs)
        self.assertIn(("michael", "stewart"), p_fs)
        self.assertNotIn(("charles", "duke"), p_fs)

        # Strict calendar date validation
        self.assertIsNone(wikisource_pd._extract_birth_date_iso("b. 31 February 1890"))
        self.assertIsNone(wikisource_pd._extract_birth_date_iso("b. 29 February 1890"))
        self.assertEqual(wikisource_pd._extract_birth_date_iso("b. 29 February 1892"), "1892-02-29")
        self.assertIsNone(wikisource_pd._extract_birth_date_iso("b. 31 April 1890"))
        self.assertEqual(wikisource_pd._extract_birth_date_iso("b. 4th August, 1891"), "1891-08-04")

        # Sentinel 1800 guard on b_yr == 1778
        self.assertEqual(wikisource_pd._infer_active_year("(1778-1840) English cricketer"), 1799)
        self.assertEqual(wikisource_pd._infer_active_year("(1779-1840) English cricketer"), 1801)

        # Shared httpx.Client reuse & urllib HTTPError 429 Retry-After
        import io
        import json
        import sys
        import urllib.error
        import urllib.request

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            fake_resp = mock.MagicMock()
            fake_resp.status_code = 200
            fake_resp.headers = {}
            fake_resp.content = json.dumps({"parse": {"text": "<p>ok</p>"}}).encode("utf-8")
            fake_client = mock.MagicMock()
            fake_client.post.return_value = fake_resp
            with mock.patch("httpx.Client") as mock_ctor:
                html_out = wikisource_pd._fetch_ws_parse_html(cache, "DNB/Reuse", client=fake_client)
            self.assertEqual(html_out, "<p>ok</p>")
            mock_ctor.assert_not_called()
            fake_client.post.assert_called_once()

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            err_429 = urllib.error.HTTPError(
                wikisource_pd.WIKISOURCE_API_URL,
                429,
                "Too Many Requests",
                hdrs={"Retry-After": "7"},  # type: ignore[arg-type]
                fp=io.BytesIO(b""),
            )
            ok_resp = mock.MagicMock()
            ok_resp.__enter__.return_value = ok_resp
            ok_resp.__exit__.return_value = False
            ok_resp.headers = {}
            ok_resp.read.return_value = json.dumps({"parse": {"text": "<p>retried</p>"}}).encode("utf-8")
            with (
                mock.patch.dict(sys.modules, {"httpx": None}),
                mock.patch.object(urllib.request, "urlopen", side_effect=[err_429, ok_resp]) as mock_open,
                mock.patch.object(wikisource_pd.time, "sleep") as mock_sleep,
            ):
                html_out = wikisource_pd._fetch_ws_parse_html(cache, "DNB/Retry429", force=True)
            self.assertEqual(html_out, "<p>retried</p>")
            self.assertEqual(mock_open.call_count, 2)
            self.assertEqual(mock_sleep.call_args_list[0].args[0], 7.0)


if __name__ == "__main__":
    unittest.main()
