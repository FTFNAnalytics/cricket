import io
import json
import unittest
import zipfile

from cricket_scrapers.adapters.associate_nations import identify_associate_breakthroughs
from cricket_scrapers.adapters.cricsheet_common import aggregate_cricsheet_matches, parse_cricsheet_zip_bytes
from cricket_scrapers.adapters.cricsheet_intl import derive_cap_honors
from cricket_scrapers.adapters.cricsheet_people import parse_people_csv
from cricket_scrapers.adapters.u19_world_cups import parse_u19_squad_payload
from cricket_scrapers.adapters.wikidata_origins import parse_wikidata_bindings
from cricket_scrapers.models import PlayerSeasonAggregate


SAMPLE_PEOPLE_CSV = """identifier,name,unique_name,key_cricinfo,key_cricbuzz,key_wikidata
ba607b88,V Kohli,V Kohli,253802,1413,Q213854
5f547c8b,Rashid Khan,Rashid Khan,793463,10738,Q21622477
badhex,Invalid Row,Invalid Row,,,
"""


SAMPLE_CRICSHEET_MATCH = {
    "meta": {"data_version": "1.1.0"},
    "info": {
        "dates": ["2024-04-10"],
        "season": "2024",
        "teams": ["Gujarat Titans", "Royal Challengers Bengaluru"],
        "players": {
            "Gujarat Titans": ["Rashid Khan", "Shubman Gill"],
            "Royal Challengers Bengaluru": ["Virat Kohli"],
        },
        "registry": {
            "people": {
                "Rashid Khan": "5f547c8b",
                "Shubman Gill": "a54e8a6b",
                "Virat Kohli": "ba607b88",
            }
        },
    },
    "innings": [
        {
            "team": "Royal Challengers Bengaluru",
            "overs": [
                {
                    "over": 0,
                    "deliveries": [
                        {"batter": "Virat Kohli", "bowler": "Rashid Khan", "runs": {"batter": 4, "extras": 0, "total": 4}},
                        {"batter": "Virat Kohli", "bowler": "Rashid Khan", "runs": {"batter": 6, "extras": 0, "total": 6}},
                        {
                            "batter": "Virat Kohli",
                            "bowler": "Rashid Khan",
                            "runs": {"batter": 0, "extras": 0, "total": 0},
                            "wickets": [{"kind": "caught", "player_out": "Virat Kohli", "fielders": [{"name": "Shubman Gill"}]}],
                        },
                    ],
                }
            ],
        }
    ],
}


class TestCricketAdapters(unittest.TestCase):
    def test_people_csv_parser(self) -> None:
        people = parse_people_csv(SAMPLE_PEOPLE_CSV)
        self.assertEqual(len(people), 2)
        self.assertEqual(people[0].cricsheet_id, "ba607b88")
        self.assertEqual(people[0].external_ids["wikidata"], "Q213854")
        self.assertEqual(people[1].external_ids["cricinfo"], "793463")

    def test_cricsheet_zip_and_match_aggregation(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("1426260.json", json.dumps(SAMPLE_CRICSHEET_MATCH))

        matches = parse_cricsheet_zip_bytes(buf.getvalue())
        self.assertEqual(len(matches), 1)

        metas, aggs = aggregate_cricsheet_matches(
            matches,
            competition_slug="indian-premier-league",
            competition_name="Indian Premier League (IPL)",
            short_name="IPL",
            cricket_format="franchise_t20",
            gender="men",
            tier_level=1,
            country="India",
            governing_body="BCCI",
            team_type="franchise",
            source_url="https://cricsheet.org/downloads/ipl_json.zip",
        )
        self.assertEqual(len(metas), 1)
        self.assertEqual(metas[0].coverage_status, "full_stats")
        self.assertEqual(metas[0].matches_tracked, 1)

        by_hex = {a.cricsheet_id: a for a in aggs}
        kohli = by_hex["ba607b88"]
        self.assertEqual(kohli.runs, 10)
        self.assertEqual(kohli.balls_faced, 3)
        self.assertEqual(kohli.highest_score_str, "10")
        self.assertEqual(kohli.batting_avg, 10.0)

        rashid = by_hex["5f547c8b"]
        self.assertEqual(rashid.wickets, 1)
        self.assertEqual(rashid.balls_bowled, 3)
        self.assertEqual(rashid.overs_bowled, 0.3)

        gill = by_hex["a54e8a6b"]
        self.assertEqual(gill.catches, 1)

        honors = derive_cap_honors(aggs, "t20i_cap", "T20I")
        self.assertEqual(len(honors), 3)

    def test_u19_squad_adapter(self) -> None:
        res = parse_u19_squad_payload(
            2008,
            [{"nation": "India", "players": [{"name": "Virat Kohli", "cricsheet_id": "ba607b88", "matches": 6, "runs": 235}]}],
        )
        self.assertEqual(res.competition_seasons[0].coverage_status, "matchday_sheets")
        self.assertEqual(len(res.honors), 1)
        self.assertEqual(res.honors[0].honor_type, "u19_world_cup")

    def test_wikidata_bindings_parser(self) -> None:
        bindings = [
            {
                "item": {"value": "http://www.wikidata.org/entity/Q16734864"},
                "itemLabel": {"value": "Kagiso Rabada"},
                "dob": {"value": "1995-05-25T00:00:00Z"},
                "birthPlaceLabel": {"value": "Johannesburg"},
                "countryLabel": {"value": "South Africa"},
                "schoolLabel": {"value": "St Stithians College"},
            }
        ]
        people = parse_wikidata_bindings(bindings, {"Q16734864": "f90790b3"})
        self.assertEqual(len(people), 1)
        self.assertEqual(people[0].cricsheet_id, "f90790b3")
        self.assertEqual(people[0].origin_school_slug, "st-stithians-college")

    def test_wikidata_cricinfo_p2697_parser(self) -> None:
        from cricket_scrapers.adapters.wikidata_origins import parse_wikidata_cricinfo_bindings

        bindings = [
            {
                "item": {"value": "http://www.wikidata.org/entity/Q21621685"},
                "itemLabel": {"value": "Rashid Khan"},
                "cid": {"value": "793463"},
                "dob": {"value": "1998-09-20T00:00:00Z"},
                "birthPlaceLabel": {"value": "Nangarhar Province"},
                "countryLabel": {"value": "Afghanistan"},
            }
        ]
        people = parse_wikidata_cricinfo_bindings(bindings, {"793463": "5f547c8b"})
        self.assertEqual(len(people), 1)
        self.assertEqual(people[0].cricsheet_id, "5f547c8b")
        self.assertEqual(people[0].external_ids["wikidata"], "Q21621685")
        self.assertEqual(people[0].birth_city, "Nangarhar Province")

    def test_associate_breakthrough_detector(self) -> None:
        aggs = [
            PlayerSeasonAggregate("a089f112", "Sandeep Lamichhane", "nepal", "Nepal", "national_team", "Nepal", "icc-associate-t20i-and-cwc-league-2", "2024", 2024, "t20i", matches=10),
            PlayerSeasonAggregate("a089f112", "Sandeep Lamichhane", "delhi-capitals", "Delhi Capitals", "franchise", "India", "indian-premier-league", "2019", 2019, "franchise_t20", matches=6),
        ]
        found = identify_associate_breakthroughs(aggs)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["associate_codes"], ["NEP"])
        self.assertEqual(found[0]["franchise_leagues"], ["indian-premier-league"])

    def test_cricsheet_final_honors_extractor(self) -> None:
        from cricket_scrapers.adapters.cricsheet_honors import extract_final_winners

        matches = [
            {
                "info": {
                    "season": "2024",
                    "dates": ["2024-06-29"],
                    "event": {"name": "ICC Men's T20 World Cup", "stage": "Final"},
                    "outcome": {"winner": "India"},
                    "players": {"India": ["Virat Kohli", "Jasprit Bumrah"], "South Africa": ["Kagiso Rabada"]},
                    "registry": {"people": {"Virat Kohli": "ba607b88", "Jasprit Bumrah": "462411b3", "Kagiso Rabada": "f90790b3"}},
                }
            }
        ]
        honors = extract_final_winners(matches, "world_cup_winner", "ICC Men’s T20 World Cup Winner")
        self.assertEqual(len(honors), 2)
        self.assertEqual({h.cricsheet_id for h in honors}, {"ba607b88", "462411b3"})
        self.assertEqual(honors[0].year, 2024)

    def test_u19_wikitext_parser(self) -> None:
        from cricket_scrapers.adapters.u19_world_cups import extract_u19_squad_links_from_wikitext

        sample = """
== India ==
* [[Virat Kohli]] (c)
* [[Ravindra Jadeja]]
* [[Manish Pandey]]
* [[Siddarth Kaul]]
* [[Shreevats Goswami]]
== References ==
* [[ESPNcricinfo]]
"""
        squads = extract_u19_squad_links_from_wikitext(sample)
        self.assertIn("India", squads)
        self.assertEqual(len(squads["India"]), 5)
        self.assertEqual(squads["India"][0], ("Virat Kohli", "Virat Kohli"))
        self.assertNotIn("References", squads)


if __name__ == "__main__":
    unittest.main()
