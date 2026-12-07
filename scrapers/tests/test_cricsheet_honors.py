"""Offline unit tests for M2 expanded cricsheet_honors.py strict Final extraction & zero fabrication."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile

from cricket_scrapers.adapters.cricsheet_honors import (
    CHAMPIONSHIP_SPECS,
    extract_final_winners,
    run as run_honors,
)
from cricket_scrapers.cache import SnapshotCache

ALLOWED_004_HONOR_TYPES = {
    "test_cap",
    "odi_cap",
    "t20i_cap",
    "world_cup_winner",
    "ipl_title",
    "wpl_title",
    "franchise_title",
    "domestic_title",
    "u19_world_cup",
    "icc_award",
    "wisden_five",
    "hall_of_fame",
}


def _make_match(
    *,
    season: str,
    date_str: str,
    event_name: str,
    stage: str,
    outcome: dict,
    winner_team: str = "Team A",
    players: list[tuple[str, str]] | None = None,
) -> dict:
    roster = players or [("Player One", "11111111"), ("Player Two", "22222222")]
    return {
        "info": {
            "season": season,
            "dates": [date_str],
            "event": {"name": event_name, "stage": stage},
            "outcome": outcome,
            "players": {
                winner_team: [p for p, _ in roster],
                "Opponent": ["Other Player"],
            },
            "registry": {
                "people": {
                    **{p: h for p, h in roster},
                    "Other Player": "99999999",
                }
            },
        }
    }


def _zip_matches(matches: list[tuple[str, dict]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for fname, payload in matches:
            zf.writestr(fname, json.dumps(payload))
    return buf.getvalue()


class TestCricsheetHonors(unittest.TestCase):
    def test_strict_explicit_final_only_never_falls_back(self) -> None:
        matches = [
            # Group match (like 2008/09 WWC) -> MUST emit 0 honors
            _make_match(season="2008/09", date_str="2009-03-10", event_name="ICC Women's World Cup", stage="", outcome={"winner": "England"}, winner_team="England"),
            _make_match(season="2015/16", date_str="2016-01-21", event_name="WBBL", stage="Semi Final", outcome={"winner": "Team A"}),
            _make_match(season="2026/27", date_str="2026-12-01", event_name="WBBL", stage="Challenger", outcome={"winner": "Team A"}),
            _make_match(season="2024", date_str="2024-05-01", event_name="League", stage="Qualifier 1", outcome={"winner": "Team A"}),
            _make_match(season="2024", date_str="2024-05-02", event_name="League", stage="Eliminator", outcome={"winner": "Team A"}),
            _make_match(season="2024", date_str="2024-05-03", event_name="League", stage="Preliminary Final", outcome={"winner": "Team A"}),
            _make_match(season="2024", date_str="2024-05-04", event_name="League", stage="3rd Place Play-Off", outcome={"winner": "Team A"}),
            _make_match(season="2024", date_str="2024-05-05", event_name="League", stage="Shield Final", outcome={"winner": "Team A"}),
        ]
        honors = extract_final_winners(matches, "franchise_title", "WBBL Champion", use_season_in_title=True)
        self.assertEqual(honors, [])

        # Grand Final IS accepted
        gf = [_make_match(season="2023/24", date_str="2024-01-24", event_name="BBL", stage="Grand Final", outcome={"winner": "Team A"})]
        gf_honors = extract_final_winners(gf, "franchise_title", "BBL Champion", use_season_in_title=True)
        self.assertEqual(len(gf_honors), 2)
        self.assertEqual(gf_honors[0].title, "BBL Champion (2023/24)")

    def test_outcome_rules_tie_eliminator_bowl_out_draw_nr_shared_tie(self) -> None:
        matches = [
            # Regular winner -> ACCEPT
            _make_match(season="2023", date_str="2023-11-19", event_name="CWC", stage="Final", outcome={"winner": "Australia"}, winner_team="Australia"),
            # Tie + eliminator (2019 CWC Final) -> ACCEPT
            _make_match(season="2019", date_str="2019-07-14", event_name="CWC", stage="Final", outcome={"result": "tie", "eliminator": "England"}, winner_team="England"),
            # Tie + bowl_out -> ACCEPT
            _make_match(season="2007", date_str="2007-09-24", event_name="CWC", stage="Final", outcome={"result": "tie", "bowl_out": "India"}, winner_team="India"),
            # Tie with NO eliminator/bowl_out (shared trophy) -> SKIP
            _make_match(season="2005", date_str="2005-07-02", event_name="CWC", stage="Final", outcome={"result": "tie"}, winner_team="Australia"),
            # Draw (Sheffield Shield 2016/17) -> SKIP
            _make_match(season="2016/17", date_str="2017-03-26", event_name="CWC", stage="Final", outcome={"result": "draw"}, winner_team="Victoria"),
            # No result (Super Smash 2023/24) -> SKIP
            _make_match(season="2023/24", date_str="2024-01-28", event_name="CWC", stage="Final", outcome={"result": "no result"}, winner_team="Auckland"),
        ]
        honors = extract_final_winners(matches, "world_cup_winner", "ICC Cup Winner")
        titles = {h.title for h in honors}
        self.assertEqual(titles, {"ICC Cup Winner (2023)", "ICC Cup Winner (2019)", "ICC Cup Winner (2007)"})
        self.assertEqual(len(honors), 6)

    def test_event_names_filter_for_multi_event_zips(self) -> None:
        matches = [
            _make_match(season="2021", date_str="2021-06-18", event_name="ICC World Test Championship", stage="Final", outcome={"winner": "New Zealand"}, winner_team="New Zealand"),
            _make_match(season="2021", date_str="2021-07-01", event_name="Bilateral Trophy", stage="Final", outcome={"winner": "Team A"}),
            _make_match(season="2025", date_str="2025-03-09", event_name="ICC Champions Trophy", stage="Final", outcome={"winner": "India"}, winner_team="India"),
        ]
        wtc = extract_final_winners(
            matches,
            "world_cup_winner",
            "ICC World Test Championship Winner",
            event_names=("icc world test championship",),
        )
        self.assertEqual(len(wtc), 2)
        self.assertEqual({h.title for h in wtc}, {"ICC World Test Championship Winner (2021)"})

    def test_same_calendar_year_collision_prevention_wbbl_2019(self) -> None:
        matches = [
            _make_match(season="2018/19", date_str="2019-01-26", event_name="Women's Big Bash League", stage="Final", outcome={"winner": "Brisbane Heat"}, winner_team="Brisbane Heat"),
            _make_match(season="2019/20", date_str="2019-12-08", event_name="Women's Big Bash League", stage="Final", outcome={"winner": "Brisbane Heat"}, winner_team="Brisbane Heat"),
        ]
        honors = extract_final_winners(matches, "franchise_title", "WBBL Champion", use_season_in_title=True)
        self.assertEqual(len(honors), 4)
        self.assertEqual({h.title for h in honors}, {"WBBL Champion (2018/19)", "WBBL Champion (2019/20)"})
        self.assertEqual({h.year for h in honors}, {2019})

    def test_cross_zip_deduplication_in_run(self) -> None:
        t20_2024 = _make_match(
            season="2024",
            date_str="2024-06-29",
            event_name="ICC Men's T20 World Cup",
            stage="Final",
            outcome={"winner": "India"},
            winner_team="India",
        )
        t20_2007 = _make_match(
            season="2007/08",
            date_str="2007-09-24",
            event_name="ICC World Twenty20",
            stage="Final",
            outcome={"winner": "India"},
            winner_team="India",
        )
        empty_zip = _zip_matches([])
        wc_zip = _zip_matches([("1415755.json", t20_2024)])
        t20_male_zip = _zip_matches([("287879.json", t20_2007), ("1415755.json", t20_2024)])

        with tempfile.TemporaryDirectory() as tmpdir:
            cache = SnapshotCache(tmpdir)
            for spec in CHAMPIONSHIP_SPECS:
                if spec.key == "mens_t20_wc":
                    cache.put(spec.url, wc_zip, suffix=".zip")
                elif spec.key == "mens_t20_wc_early":
                    cache.put(spec.url, t20_male_zip, suffix=".zip")
                else:
                    cache.put(spec.url, empty_zip, suffix=".zip")
            res = run_honors(cache=cache, force=False)
            # 2 players x 2 tournaments (2007 and 2024) = 4, NOT 6!
            self.assertEqual(len(res.honors), 4)
            self.assertEqual(
                {h.title for h in res.honors},
                {"ICC Men’s T20 World Cup Winner (2007)", "ICC Men’s T20 World Cup Winner (2024)"},
            )

    def test_all_specs_have_valid_004_honor_types_and_unique_keys(self) -> None:
        keys = [s.key for s in CHAMPIONSHIP_SPECS]
        self.assertEqual(len(keys), len(set(keys)))
        for spec in CHAMPIONSHIP_SPECS:
            self.assertIn(spec.honor_type, ALLOWED_004_HONOR_TYPES)
            if spec.honor_type in {"franchise_title", "domestic_title"}:
                self.assertTrue(spec.use_season_in_title, f"{spec.key} must set use_season_in_title=True")


if __name__ == "__main__":
    unittest.main()
