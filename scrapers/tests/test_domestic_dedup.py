import io
import json
import tempfile
import unittest
import zipfile

from cricket_scrapers.adapters import cricsheet_domestic
from cricket_scrapers.adapters.cricsheet_domestic import (
    COMPOSITE_DOMESTIC_BUNDLES,
    SPECIFIC_DOMESTIC_BUNDLES,
    classify_composite_match,
)
from cricket_scrapers.adapters.cricsheet_intl import INTL_BUNDLES
from cricket_scrapers.cache import SnapshotCache


def _make_match(
    *,
    event_name: str,
    match_type: str,
    gender: str = "male",
    team_type: str = "international",
    season: str = "2024",
    date: str = "2024-06-15",
    team_a: str = "Team A",
    team_b: str = "Team B",
    player_a: tuple[str, str] = ("Player Alpha", "aaaaaaaa"),
    player_b: tuple[str, str] = ("Player Beta", "bbbbbbbb"),
) -> dict:
    return {
        "meta": {"data_version": "1.1.0"},
        "info": {
            "dates": [date],
            "season": season,
            "gender": gender,
            "match_type": match_type,
            "team_type": team_type,
            "event": {"name": event_name},
            "teams": [team_a, team_b],
            "players": {
                team_a: [player_a[0]],
                team_b: [player_b[0]],
            },
            "registry": {
                "people": {
                    player_a[0]: player_a[1],
                    player_b[0]: player_b[1],
                }
            },
        },
        "innings": [
            {
                "team": team_a,
                "overs": [
                    {
                        "over": 0,
                        "deliveries": [
                            {
                                "batter": player_a[0],
                                "bowler": player_b[0],
                                "runs": {"batter": 4, "extras": 0, "total": 4},
                            }
                        ],
                    }
                ],
            }
        ],
    }


def _zip_bytes(entries: dict[str, dict]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for filename, payload in entries.items():
            zf.writestr(filename, json.dumps(payload))
    return buf.getvalue()


def _seed_all_bundles(cache: SnapshotCache, overrides: dict[str, dict[str, dict]]) -> None:
    empty = _zip_bytes({})
    for spec in (*SPECIFIC_DOMESTIC_BUNDLES, *COMPOSITE_DOMESTIC_BUNDLES):
        payload = _zip_bytes(overrides[spec.key]) if spec.key in overrides else empty
        cache.put(spec.url, payload, suffix=".zip")


class TestDomesticDeduplication(unittest.TestCase):
    def _build_fixture_overrides(self) -> dict[str, dict[str, dict]]:
        m_1001 = _make_match(
            event_name="County Championship",
            match_type="MDM",
            gender="male",
            team_type="club",
            team_a="Sussex",
            team_b="Yorkshire",
            player_a=("John Simpson", "f05fe9b1"),
            player_b=("Adam Lyth", "70b8fd28"),
        )
        m_1002 = _make_match(
            event_name="ICC Intercontinental Cup",
            match_type="MDM",
            gender="male",
            team_type="international",
            season="2017/18",
            date="2017-11-29",
            team_a="Ireland",
            team_b="Scotland",
            player_a=("Paul Stirling", "cf494ffe"),
            player_b=("Kyle Coetzer", "11111111"),
        )
        m_2001 = _make_match(
            event_name="Metro Bank One-Day Cup",
            match_type="ODM",
            gender="male",
            team_type="club",
            team_a="Yorkshire",
            team_b="Sussex",
            player_a=("Adam Lyth", "70b8fd28"),
            player_b=("John Simpson", "f05fe9b1"),
        )
        m_2002 = _make_match(
            event_name="CWC Challenge League",
            match_type="ODM",
            gender="male",
            team_type="international",
            season="2024",
            date="2024-09-25",
            team_a="Uganda",
            team_b="Kenya",
            player_a=("Riazat Ali Shah", "22222222"),
            player_b=("Rakep Patel", "33333333"),
        )
        m_3001 = _make_match(
            event_name="Rachael Heyhoe Flint Trophy",
            match_type="ODM",
            gender="female",
            team_type="club",
            team_a="Northern Diamonds",
            team_b="Southern Vipers",
            player_a=("Katie Levick", "8f30d191"),
            player_b=("Georgia Adams", "44444444"),
        )
        m_3002 = _make_match(
            event_name="ICC Women's World Cup Qualifier",
            match_type="ODM",
            gender="female",
            team_type="international",
            season="2021/22",
            date="2021-11-23",
            team_a="Thailand",
            team_b="Bangladesh",
            player_a=("Naruemol Chaiwai", "55555555"),
            player_b=("Nigar Sultana", "66666666"),
        )
        return {
            "county_championship": {"1001.json": m_1001},
            "one_day_cup_eng": {"2001.json": m_2001},
            "rhf_trophy": {"3001.json": m_3001},
            "mdms_tours": {"1001.json": m_1001, "1002.json": m_1002},
            "odms_male": {"2001.json": m_2001, "2002.json": m_2002},
            "odms_female": {"3001.json": m_3001, "3002.json": m_3002},
        }

    def test_composite_skips_specific_domestic_match_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            _seed_all_bundles(cache, self._build_fixture_overrides())

            res = cricsheet_domestic.run(
                cache=cache,
                circuits=[
                    "county_championship",
                    "one_day_cup_eng",
                    "rhf_trophy",
                    "mdms_tours",
                    "odms_male",
                    "odms_female",
                ],
            )

            metas_by_comp = {m.competition_slug: m for m in res.competition_seasons}
            self.assertEqual(
                set(metas_by_comp.keys()),
                {
                    "county-championship",
                    "metro-bank-one-day-cup",
                    "rachael-heyhoe-flint-trophy",
                    "icc-intercontinental-cup",
                    "icc-cwc-challenge-league",
                    "icc-womens-world-cup-qualifier",
                },
            )
            for slug, meta in metas_by_comp.items():
                self.assertEqual(meta.matches_tracked, 1, f"Expected 1 unique match for {slug}")

            # Verify zero double-counting for overlapping domestic players
            simpson_fc = [a for a in res.player_seasons if a.cricsheet_id == "f05fe9b1" and a.format == "first_class"]
            self.assertEqual(len(simpson_fc), 1)
            self.assertEqual(simpson_fc[0].competition_slug, "county-championship")
            self.assertEqual(simpson_fc[0].matches, 1)

            levick_la = [a for a in res.player_seasons if a.cricsheet_id == "8f30d191" and a.format == "list_a"]
            self.assertEqual(len(levick_la), 1)
            self.assertEqual(levick_la[0].competition_slug, "rachael-heyhoe-flint-trophy")
            self.assertEqual(levick_la[0].matches, 1)

            # Verify unique Associate/Qualifier matches use team_type="national_team"
            for comp_slug in (
                "icc-intercontinental-cup",
                "icc-cwc-challenge-league",
                "icc-womens-world-cup-qualifier",
            ):
                comp_aggs = [a for a in res.player_seasons if a.competition_slug == comp_slug]
                self.assertEqual(len(comp_aggs), 2)
                for agg in comp_aggs:
                    self.assertEqual(agg.team_type, "national_team")
                    self.assertEqual(agg.matches, 1)

    def test_composite_only_circuits_still_deduplicates_against_specific_zips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            _seed_all_bundles(cache, self._build_fixture_overrides())

            res = cricsheet_domestic.run(
                cache=cache,
                circuits=["mdms_tours", "odms_male", "odms_female"],
            )

            comp_slugs = {m.competition_slug for m in res.competition_seasons}
            self.assertEqual(
                comp_slugs,
                {
                    "icc-intercontinental-cup",
                    "icc-cwc-challenge-league",
                    "icc-womens-world-cup-qualifier",
                },
            )
            self.assertEqual(sum(m.matches_tracked for m in res.competition_seasons), 3)
            emitted_ids = {a.cricsheet_id for a in res.player_seasons}
            self.assertNotIn("f05fe9b1", emitted_ids)
            self.assertNotIn("70b8fd28", emitted_ids)
            self.assertNotIn("8f30d191", emitted_ids)

    def test_classify_composite_match_all_event_routes_and_fallbacks(self) -> None:
        cases = [
            ("mdms_tours", "ICC Intercontinental Cup", "MDM", "male", "international", "icc-intercontinental-cup", "first_class", "men", "Global", "ICC", "national_team"),
            ("mdms_tours", "ICC Intercontinental Shield", "MDM", "male", "international", "icc-intercontinental-shield", "first_class", "men", "Global", "ICC", "national_team"),
            ("mdms_tours", "India A tour of England", "MDM", "male", "club", "first-class-a-team-and-tour-matches", "first_class", "men", "Global", "ICC / National Boards", "a_team"),
            ("odms_male", "CWC Challenge League", "ODM", "male", "international", "icc-cwc-challenge-league", "list_a", "men", "Global", "ICC", "national_team"),
            ("odms_male", "ICC World Cricket League Division Four", "ODM", "male", "international", "icc-world-cricket-league", "list_a", "men", "Global", "ICC", "national_team"),
            ("odms_male", "ICC World Cricket League Championship", "ODM", "male", "international", "icc-world-cricket-league", "list_a", "men", "Global", "ICC", "national_team"),
            ("odms_male", "ICC World Cricket League Africa Region Qualifiers", "ODM", "male", "international", "icc-world-cricket-league", "list_a", "men", "Global", "ICC", "national_team"),
            ("odms_male", "ICC Cricket World Cup Qualifier", "ODM", "male", "international", "icc-cwc-qualifier-list-a", "list_a", "men", "Global", "ICC", "national_team"),
            ("odms_male", "ICC Men's Cricket World Cup League 2", "ODM", "male", "international", "icc-cwc-league-2-list-a", "list_a", "men", "Global", "ICC", "national_team"),
            ("odms_male", "Asian Cricket Council Premier League", "ODM", "male", "international", "acc-mens-premier-and-elite-cup", "list_a", "men", "Asia", "ACC", "national_team"),
            ("odms_male", "Asian Cricket Council Elite League", "ODM", "male", "international", "acc-mens-premier-and-elite-cup", "list_a", "men", "Asia", "ACC", "national_team"),
            ("odms_male", "Uganda tour of Namibia", "ODM", "male", "international", "mens-international-list-a-and-tour-matches", "list_a", "men", "Global", "ICC / National Boards", "national_team"),
            ("odms_male", "Stan Nagaiah Trophy", "ODM", "male", "international", "mens-international-list-a-and-tour-matches", "list_a", "men", "Global", "ICC / National Boards", "national_team"),
            ("odms_female", "ICC Women's World Cup Qualifier", "ODM", "female", "international", "icc-womens-world-cup-qualifier", "list_a", "women", "Global", "ICC", "national_team"),
            ("odms_female", "ICC Women's Cricket World Cup Qualifier", "ODM", "female", "international", "icc-womens-world-cup-qualifier", "list_a", "women", "Global", "ICC", "national_team"),
            ("odms_female", "ICC Women's World Cup Qualifying Series Europe Region", "ODM", "female", "international", "icc-womens-world-cup-qualifier", "list_a", "women", "Global", "ICC", "national_team"),
            ("odms_female", "Women's Quadrangular Series (in South Africa)", "ODM", "female", "international", "womens-international-list-a-and-tour-matches", "list_a", "women", "Global", "ICC / National Boards", "national_team"),
            ("odms_female", "Pakistan Women tour of Zimbabwe", "ODM", "female", "international", "womens-international-list-a-and-tour-matches", "list_a", "women", "Global", "ICC / National Boards", "national_team"),
        ]
        for bundle_key, ev_name, mtype, gender, ttype, exp_slug, exp_fmt, exp_gen, exp_ctry, exp_body, exp_team_type in cases:
            with self.subTest(bundle_key=bundle_key, event=ev_name):
                match = _make_match(event_name=ev_name, match_type=mtype, gender=gender, team_type=ttype)
                target = classify_composite_match(bundle_key, match)
                self.assertEqual(target.competition_slug, exp_slug)
                self.assertEqual(target.cricket_format, exp_fmt)
                self.assertEqual(target.gender, exp_gen)
                self.assertEqual(target.country, exp_ctry)
                self.assertEqual(target.governing_body, exp_body)
                self.assertEqual(target.team_type, exp_team_type)

    def test_deduplication_is_deterministic_and_guards_external_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            overrides = self._build_fixture_overrides()
            _seed_all_bundles(cache, overrides)

            run1 = cricsheet_domestic.run(cache=cache)
            run2 = cricsheet_domestic.run(cache=cache)

            self.assertEqual(
                [(m.competition_slug, m.season_label, m.matches_tracked, m.players_tracked) for m in run1.competition_seasons],
                [(m.competition_slug, m.season_label, m.matches_tracked, m.players_tracked) for m in run2.competition_seasons],
            )
            self.assertEqual(
                [(a.competition_slug, a.cricsheet_id, a.matches, a.runs) for a in run1.player_seasons],
                [(a.competition_slug, a.cricsheet_id, a.matches, a.runs) for a in run2.player_seasons],
            )

            # External ID guard via explicit external_seen_match_ids
            run_ext = cricsheet_domestic.run(
                cache=cache,
                circuits=["odms_male"],
                external_seen_match_ids={"2002"},
            )
            self.assertEqual(run_ext.competition_seasons, [])
            self.assertEqual(run_ext.player_seasons, [])

            # External ID guard via cached intl bundle (odis_male_json.zip containing 2002.json)
            odis_male = next(b for b in INTL_BUNDLES if b.key == "odis_male")
            cache.put(odis_male.url, _zip_bytes({"2002.json": overrides["odms_male"]["2002.json"]}), suffix=".zip")
            run_cached_intl = cricsheet_domestic.run(cache=cache, circuits=["odms_male"])
            self.assertEqual(run_cached_intl.competition_seasons, [])
            self.assertEqual(run_cached_intl.player_seasons, [])

    def test_cross_bundle_composite_emits_single_competition_season_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            m_female_a = _make_match(
                event_name="Women's Quadrangular Series (in South Africa)",
                match_type="ODM",
                gender="female",
                team_type="international",
                season="2024",
                date="2024-05-10",
                team_a="Ireland Women",
                team_b="Zimbabwe Women",
                player_a=("Gaby Lewis", "aaaa1111"),
                player_b=("Mary-Anne Musonda", "bbbb2222"),
            )
            m_female_b = _make_match(
                event_name="Pakistan Women tour of Zimbabwe",
                match_type="ODM",
                gender="female",
                team_type="international",
                season="2024",
                date="2024-05-12",
                team_a="Pakistan Women",
                team_b="Zimbabwe Women",
                player_a=("Nida Dar", "cccc3333"),
                player_b=("Mary-Anne Musonda", "bbbb2222"),
            )
            _seed_all_bundles(
                cache,
                {
                    "odms_male": {"9001.json": m_female_a},
                    "odms_female": {"9002.json": m_female_b},
                },
            )

            res = cricsheet_domestic.run(cache=cache, circuits=["odms_male", "odms_female"])
            keys = [(m.competition_slug, m.season_label) for m in res.competition_seasons]
            self.assertEqual(keys, [("womens-international-list-a-and-tour-matches", "2024")])
            self.assertEqual(res.competition_seasons[0].matches_tracked, 2)
            musonda = [a for a in res.player_seasons if a.cricsheet_id == "bbbb2222"]
            self.assertEqual(len(musonda), 1)
            self.assertEqual(musonda[0].matches, 2)


if __name__ == "__main__":
    unittest.main()
