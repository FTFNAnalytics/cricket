"""Offline unit tests for M2 ball-by-ball advanced_stats, caught and bowled fix, and The Hundred 5-ball sets."""

from __future__ import annotations

import unittest

from cricket_scrapers.adapters.cricsheet_common import aggregate_cricsheet_matches
from cricket_scrapers.models import PlayerSeasonAggregate


EXPECTED_ADV_KEYS = {
    "balls_faced",
    "not_outs",
    "fours",
    "sixes",
    "ducks",
    "dot_balls_faced",
    "dismissals",
    "innings_bowled",
    "balls_bowled",
    "runs_conceded",
    "maidens",
    "four_wickets",
    "ten_wickets",
    "best_bowling",
    "bowling_strike_rate",
    "wides",
    "noballs",
    "balls_per_over",
    "run_outs",
    "player_of_match",
}
EXPECTED_DISMISSAL_BUCKETS = {
    "bowled",
    "lbw",
    "caught",
    "caught_and_bowled",
    "stumped",
    "run_out",
    "other",
}


def _agg(matches: list[dict], comp_slug: str = "indian-premier-league", fmt: str = "franchise_t20") -> dict[str, PlayerSeasonAggregate]:
    _, aggs = aggregate_cricsheet_matches(
        matches,
        competition_slug=comp_slug,
        competition_name="Test Competition",
        short_name="TC",
        cricket_format=fmt,  # type: ignore[arg-type]
        gender="men",
        tier_level=1,
        country="Global",
        governing_body="ICC",
        team_type="franchise",
        source_url="https://cricsheet.org/downloads/test.zip",
    )
    return {a.cricsheet_id or a.player_name: a for a in aggs}


class TestCricsheetAdvancedStats(unittest.TestCase):
    def test_caught_and_bowled_credits_bowler_catch_without_fielders(self) -> None:
        match = {
            "info": {
                "season": "2024",
                "dates": ["2024-04-10"],
                "players": {
                    "Team A": ["Batter One", "Batter Two"],
                    "Team B": ["Bowler One", "Fielder One"],
                },
                "registry": {
                    "people": {
                        "Batter One": "11111111",
                        "Batter Two": "22222222",
                        "Bowler One": "33333333",
                        "Fielder One": "44444444",
                    }
                },
            },
            "innings": [
                {
                    "team": "Team A",
                    "overs": [
                        {
                            "over": 0,
                            "deliveries": [
                                {
                                    "batter": "Batter One",
                                    "bowler": "Bowler One",
                                    "runs": {"batter": 0, "extras": 0, "total": 0},
                                    # Real Cricsheet JSON omits fielders on caught and bowled
                                    "wickets": [{"kind": "caught and bowled", "player_out": "Batter One"}],
                                },
                                {
                                    "batter": "Batter Two",
                                    "bowler": "Bowler One",
                                    "runs": {"batter": 0, "extras": 0, "total": 0},
                                    "wickets": [
                                        {
                                            "kind": "caught",
                                            "player_out": "Batter Two",
                                            "fielders": [{"name": "Fielder One"}],
                                        }
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        by_id = _agg([match])
        bowler = by_id["33333333"]
        fielder = by_id["44444444"]
        batter1 = by_id["11111111"]

        self.assertEqual(bowler.wickets, 2)
        self.assertEqual(bowler.catches, 1)
        self.assertEqual(fielder.catches, 1)
        self.assertEqual(batter1.advanced_stats["dismissals"]["caught_and_bowled"], 1)
        self.assertEqual(batter1.advanced_stats["ducks"], 1)
        self.assertEqual(set(bowler.advanced_stats.keys()), EXPECTED_ADV_KEYS)
        self.assertEqual(set(bowler.advanced_stats["dismissals"].keys()), EXPECTED_DISMISSAL_BUCKETS)

    def test_wicket_taxonomy_retired_hurt_not_out_vs_dismissals(self) -> None:
        deliveries = [
            # retired hurt -> NOT dismissed, NOT duck, NOT bowler wicket
            {
                "batter": "B1",
                "bowler": "Bowl",
                "runs": {"batter": 0, "extras": 0, "total": 0},
                "wickets": [{"kind": "retired hurt", "player_out": "B1"}],
            },
            # retired not out -> NOT dismissed, NOT duck, NOT bowler wicket
            {
                "batter": "B2",
                "bowler": "Bowl",
                "runs": {"batter": 12, "extras": 0, "total": 12},
                "wickets": [{"kind": "retired not out", "player_out": "B2"}],
            },
            # retired out -> dismissed (other), NOT bowler wicket
            {
                "batter": "B3",
                "bowler": "Bowl",
                "runs": {"batter": 5, "extras": 0, "total": 5},
                "wickets": [{"kind": "retired out", "player_out": "B3"}],
            },
            # hit the ball twice -> dismissed (other), NOT bowler wicket
            {
                "batter": "B4",
                "bowler": "Bowl",
                "runs": {"batter": 0, "extras": 0, "total": 0},
                "wickets": [{"kind": "hit the ball twice", "player_out": "B4"}],
            },
            # hit wicket -> dismissed (other), YES bowler wicket
            {
                "batter": "B5",
                "bowler": "Bowl",
                "runs": {"batter": 1, "extras": 0, "total": 1},
                "wickets": [{"kind": "hit wicket", "player_out": "B5"}],
            },
            # diamond duck: non-striker run out with 0 balls faced
            {
                "batter": "B5",
                "bowler": "Bowl",
                "runs": {"batter": 0, "extras": 0, "total": 0},
                "wickets": [
                    {
                        "kind": "run out",
                        "player_out": "B6",
                        "fielders": [{"name": "F1"}, {"name": "F2"}, {"name": "SubF", "substitute": True}],
                    }
                ],
            },
        ]
        match = {
            "info": {
                "season": "2024",
                "dates": ["2024-05-01"],
                "players": {
                    "Bat": ["B1", "B2", "B3", "B4", "B5", "B6"],
                    "Field": ["Bowl", "F1", "F2", "SubF"],
                },
                "registry": {
                    "people": {
                        "B1": "a0000001",
                        "B2": "a0000002",
                        "B3": "a0000003",
                        "B4": "a0000004",
                        "B5": "a0000005",
                        "B6": "a0000006",
                        "Bowl": "b0000001",
                        "F1": "b0000002",
                        "F2": "b0000003",
                        "SubF": "b0000004",
                    }
                },
            },
            "innings": [{"team": "Bat", "overs": [{"over": 0, "deliveries": deliveries}]}],
        }
        by_id = _agg([match])

        self.assertEqual(by_id["a0000001"].not_outs, 1)
        self.assertEqual(by_id["a0000001"].dismissals, 0)
        self.assertEqual(by_id["a0000001"].ducks, 0)
        self.assertEqual(by_id["a0000001"].highest_score_str, "0*")

        self.assertEqual(by_id["a0000002"].not_outs, 1)
        self.assertEqual(by_id["a0000002"].dismissals, 0)

        self.assertEqual(by_id["a0000003"].dismissals, 1)
        self.assertEqual(by_id["a0000003"].advanced_stats["dismissals"]["other"], 1)

        self.assertEqual(by_id["a0000004"].dismissals, 1)
        self.assertEqual(by_id["a0000004"].ducks, 1)
        self.assertEqual(by_id["a0000004"].advanced_stats["dismissals"]["other"], 1)

        # Only hit wicket counts for bowler
        self.assertEqual(by_id["b0000001"].wickets, 1)

        # Diamond duck for B6 + multi-fielder run out excluding substitute
        self.assertEqual(by_id["a0000006"].innings_batted, 1)
        self.assertEqual(by_id["a0000006"].balls_faced, 0)
        self.assertEqual(by_id["a0000006"].ducks, 1)
        self.assertEqual(by_id["a0000006"].advanced_stats["dismissals"]["run_out"], 1)
        self.assertEqual(by_id["b0000002"].run_outs, 1)
        self.assertEqual(by_id["b0000003"].run_outs, 1)
        self.assertEqual(by_id["b0000004"].run_outs, 0)

    def test_super_over_excluded_and_non_boundary_extras_handled(self) -> None:
        match = {
            "info": {
                "season": "2024",
                "dates": ["2024-05-05"],
                "player_of_match": ["Batter A", "Bowler B"],
                "players": {"T1": ["Batter A"], "T2": ["Bowler B", "Keeper B"]},
                "registry": {"people": {"Batter A": "1111aaaa", "Bowler B": "2222bbbb", "Keeper B": "3333cccc"}},
            },
            "innings": [
                {
                    "team": "T1",
                    "overs": [
                        {
                            "over": 0,
                            "deliveries": [
                                # True 4
                                {"batter": "Batter A", "bowler": "Bowler B", "runs": {"batter": 4, "extras": 0, "total": 4}},
                                # All-run non-boundary 4 -> MUST NOT increment fours
                                {"batter": "Batter A", "bowler": "Bowler B", "runs": {"batter": 4, "extras": 0, "total": 4, "non_boundary": True}},
                                # True 6 on a noball (counts as ball faced, six, and noball)
                                {"batter": "Batter A", "bowler": "Bowler B", "runs": {"batter": 6, "extras": 1, "total": 7}, "extras": {"noballs": 1}},
                                # Wide (excluded from balls_faced & dot_balls_faced; counted in wides & runs_conceded)
                                {"batter": "Batter A", "bowler": "Bowler B", "runs": {"batter": 0, "extras": 5, "total": 5}, "extras": {"wides": 5}},
                                # Dot ball with legbye (counts as ball faced & dot_ball_faced; 0 bowler runs)
                                {"batter": "Batter A", "bowler": "Bowler B", "runs": {"batter": 0, "extras": 2, "total": 2}, "extras": {"legbyes": 2}},
                                # Stumped by substitute keeper -> wicket for bowler, 0 stumping for sub
                                {
                                    "batter": "Batter A",
                                    "bowler": "Bowler B",
                                    "runs": {"batter": 0, "extras": 0, "total": 0},
                                    "wickets": [
                                        {"kind": "stumped", "player_out": "Batter A", "fielders": [{"name": "Keeper B", "substitute": True}]}
                                    ],
                                },
                            ],
                        }
                    ],
                },
                {
                    "team": "T1",
                    "super_over": True,
                    "overs": [
                        {
                            "over": 0,
                            "deliveries": [
                                {"batter": "Batter A", "bowler": "Bowler B", "runs": {"batter": 6, "extras": 0, "total": 6}},
                                {
                                    "batter": "Batter A",
                                    "bowler": "Bowler B",
                                    "runs": {"batter": 0, "extras": 0, "total": 0},
                                    "wickets": [{"kind": "bowled", "player_out": "Batter A"}],
                                },
                            ],
                        }
                    ],
                },
            ],
        }
        by_id = _agg([match])
        bat = by_id["1111aaaa"]
        bowl = by_id["2222bbbb"]
        wk = by_id["3333cccc"]

        # Super over completely excluded
        self.assertEqual(bat.matches, 1)
        self.assertEqual(bat.innings_batted, 1)
        self.assertEqual(bat.runs, 14)
        self.assertEqual(bat.balls_faced, 5)
        self.assertEqual(bat.dot_balls_faced, 2)
        self.assertEqual(bat.fours, 1)
        self.assertEqual(bat.sixes, 1)
        self.assertEqual(bat.player_of_match, 1)

        self.assertEqual(bowl.innings_bowled, 1)
        self.assertEqual(bowl.balls_bowled, 4)
        self.assertEqual(bowl.wides, 1)
        self.assertEqual(bowl.noballs, 1)
        self.assertEqual(bowl.runs_conceded, 20)  # 4+4+7(6+1nb)+5wd (legbyes excluded)
        self.assertEqual(bowl.wickets, 1)
        self.assertEqual(bowl.best_bowling_str, "1/20")
        self.assertEqual(bowl.player_of_match, 1)
        self.assertEqual(wk.stumpings, 0)

    def test_maidens_multi_innings_ten_wickets_and_best_bowling_tiebreak(self) -> None:
        # Over 0: 6 legal balls with a legbye -> MAIDEN (byes/legbyes don't spoil maiden)
        maiden_over = {
            "over": 0,
            "deliveries": [
                {"batter": "Bat1", "bowler": "Star", "runs": {"batter": 0, "extras": 1, "total": 1}, "extras": {"legbyes": 1}},
                {"batter": "Bat1", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat1"}]},
                {"batter": "Bat2", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "lbw", "player_out": "Bat2"}]},
                {"batter": "Bat3", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat3"}]},
                {"batter": "Bat4", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat4"}]},
                {"batter": "Bat5", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat5"}]},
            ],
        }
        # Split over (2 bowlers) with 0 runs -> NOT a maiden
        split_over = {
            "over": 1,
            "deliveries": [
                {"batter": "Bat6", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}},
                {"batter": "Bat6", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}},
                {"batter": "Bat6", "bowler": "Helper", "runs": {"batter": 0, "extras": 0, "total": 0}},
                {"batter": "Bat6", "bowler": "Helper", "runs": {"batter": 0, "extras": 0, "total": 0}},
                {"batter": "Bat6", "bowler": "Helper", "runs": {"batter": 0, "extras": 0, "total": 0}},
                {"batter": "Bat6", "bowler": "Helper", "runs": {"batter": 0, "extras": 0, "total": 0}},
            ],
        }
        # Second innings: Star takes 5/10 -> 10 wickets in match; Helper takes 4/12 -> 4-fer
        inns2_over = {
            "over": 0,
            "deliveries": [
                {"batter": "Bat1", "bowler": "Star", "runs": {"batter": 6, "extras": 0, "total": 6}},
                {"batter": "Bat1", "bowler": "Star", "runs": {"batter": 4, "extras": 0, "total": 4}, "wickets": [{"kind": "bowled", "player_out": "Bat1"}]},
                {"batter": "Bat2", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat2"}]},
                {"batter": "Bat3", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat3"}]},
                {"batter": "Bat4", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat4"}]},
                {"batter": "Bat5", "bowler": "Star", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat5"}]},
            ],
        }
        inns2_over_helper = {
            "over": 1,
            "deliveries": [
                {"batter": "Bat6", "bowler": "Helper", "runs": {"batter": 4, "extras": 0, "total": 4}, "wickets": [{"kind": "bowled", "player_out": "Bat6"}]},
                {"batter": "Bat1", "bowler": "Helper", "runs": {"batter": 4, "extras": 0, "total": 4}, "wickets": [{"kind": "bowled", "player_out": "Bat1"}]},
                {"batter": "Bat2", "bowler": "Helper", "runs": {"batter": 4, "extras": 0, "total": 4}, "wickets": [{"kind": "bowled", "player_out": "Bat2"}]},
                {"batter": "Bat3", "bowler": "Helper", "runs": {"batter": 0, "extras": 0, "total": 0}, "wickets": [{"kind": "bowled", "player_out": "Bat3"}]},
            ],
        }
        match = {
            "info": {
                "season": "2024",
                "dates": ["2024-07-01"],
                "players": {
                    "BatTeam": ["Bat1", "Bat2", "Bat3", "Bat4", "Bat5", "Bat6"],
                    "BowlTeam": ["Star", "Helper", "BenchPlayer"],
                },
                "registry": {
                    "people": {
                        "Bat1": "c0000001",
                        "Bat2": "c0000002",
                        "Bat3": "c0000003",
                        "Bat4": "c0000004",
                        "Bat5": "c0000005",
                        "Bat6": "c0000006",
                        "Star": "d0000001",
                        "Helper": "d0000002",
                        "BenchPlayer": "d0000003",
                    }
                },
            },
            "innings": [
                {"team": "BatTeam", "overs": [maiden_over, split_over]},
                {"team": "BatTeam", "overs": [inns2_over, inns2_over_helper]},
            ],
        }
        by_id = _agg([match], comp_slug="icc-world-test-championship", fmt="test")
        star = by_id["d0000001"]
        helper = by_id["d0000002"]
        bench = by_id["d0000003"]

        self.assertEqual(star.innings_bowled, 2)
        self.assertEqual(star.maidens, 1)
        self.assertEqual(star.wickets, 10)
        self.assertEqual(star.five_wickets, 2)
        self.assertEqual(star.four_wickets, 0)
        self.assertEqual(star.ten_wickets, 1)
        # 5/0 beats 5/10 on tiebreak
        self.assertEqual(star.best_bowling_str, "5/0")
        self.assertEqual(star.advanced_stats["best_bowling"], "5/0")
        self.assertEqual(star.advanced_stats["bowling_strike_rate"], round(14 / 10, 2))

        self.assertEqual(helper.maidens, 0)
        self.assertEqual(helper.four_wickets, 1)
        self.assertEqual(helper.five_wickets, 0)
        self.assertEqual(helper.best_bowling_str, "4/12")

        # Zero-event player still emits baseline 20-key advanced_stats
        self.assertEqual(bench.matches, 1)
        self.assertEqual(set(bench.advanced_stats.keys()), EXPECTED_ADV_KEYS)
        self.assertIsNone(bench.advanced_stats["best_bowling"])
        self.assertIsNone(bench.advanced_stats["bowling_strike_rate"])

    def test_the_hundred_five_ball_sets(self) -> None:
        # 7 legal balls in The Hundred (5-ball sets) = 1.2 sets, 1 five-ball maiden + 2 balls for 7 runs
        match = {
            "info": {
                "season": "2024",
                "dates": ["2024-08-10"],
                "balls_per_over": 5,
                "players": {"Invincibles": ["Bat H"], "Originals": ["Bowl H"]},
                "registry": {"people": {"Bat H": "e0000001", "Bowl H": "e0000002"}},
            },
            "innings": [
                {
                    "team": "Invincibles",
                    "overs": [
                        {
                            "over": 0,
                            "deliveries": [
                                {"batter": "Bat H", "bowler": "Bowl H", "runs": {"batter": 0, "extras": 0, "total": 0}}
                                for _ in range(5)
                            ],
                        },
                        {
                            "over": 1,
                            "deliveries": [
                                {"batter": "Bat H", "bowler": "Bowl H", "runs": {"batter": 4, "extras": 0, "total": 4}},
                                {"batter": "Bat H", "bowler": "Bowl H", "runs": {"batter": 3, "extras": 0, "total": 3}},
                            ],
                        },
                    ],
                }
            ],
        }
        by_id = _agg([match], comp_slug="the-hundred", fmt="franchise_t20")
        bowl = by_id["e0000002"]

        self.assertEqual(bowl.balls_per_over, 5)
        self.assertEqual(bowl.balls_bowled, 7)
        self.assertEqual(bowl.overs_bowled, 1.2)
        self.assertEqual(bowl.maidens, 1)
        self.assertEqual(bowl.economy, 5.0)  # 7 runs / (7/5 sets) = 5.0 per 5-ball set
        self.assertEqual(bowl.advanced_stats["balls_per_over"], 5)
        self.assertEqual(bowl.advanced_stats["balls_bowled"], 7)
        self.assertEqual(bowl.advanced_stats["runs_conceded"], 7)

    def test_non_cricsheet_aggregate_keeps_empty_advanced_stats(self) -> None:
        u19 = PlayerSeasonAggregate(
            "ba607b88",
            "Virat Kohli",
            "india-u19",
            "India U19",
            "national_team",
            "India",
            "icc-u19-world-cup",
            "2008",
            2008,
            "list_a",
            matches=6,
            source_id="icc_official",
        )
        self.assertEqual(u19.advanced_stats, {})


if __name__ == "__main__":
    unittest.main()
