"""Offline unit tests for M2 Cricsheet register parsers (people.csv cross-keys, names.csv, venues.csv)."""

from __future__ import annotations

import unittest

from cricket_scrapers.adapters.cricsheet_people import (
    merge_aliases,
    parse_names_csv,
    parse_people_csv,
    parse_people_unique_name_aliases,
    parse_venues_csv,
)


SAMPLE_FULL_PEOPLE_CSV = (
    "identifier,name,unique_name,key_bcci,key_bcci_2,key_bigbash,key_cricbuzz,key_cricheroes,"
    "key_crichq,key_cricinfo,key_cricinfo_2,key_cricinfo_3,key_cricingif,key_cricketarchive,"
    "key_cricketarchive_2,key_cricketworld,key_nvplay,key_nvplay_2,key_opta,key_opta_2,key_pulse,key_pulse_2\n"
    "57a7b064,A Chopra,Anjum Chopra,b1,b2,bb1,cb1,ch1,cq1,53910,99001,99002,cg1,ca1,ca2,cw1,nv1,nv2,op1,op2,p1,p2\n"
    "ba607b88,V Kohli,V Kohli,,,,,,253802,,,,1413,,,,,,,,,\n"
    "nothex99,Bad Row,Bad Row,,,,,,12345,,,,,,,,,,,,,\n"
)

SAMPLE_NAMES_CSV = """identifier,name
b54a1aad,C Hitesh  Yadav
b54a1aad,C Hitesh Yadav
bfdc226c,Chris Tavare
bfdc226c,Chris Tavaré
57a7b064,A. Chopra
57a7b064,Anjum Chopra
badhex,Ignored Alias
57a7b064,
"""

SAMPLE_VENUES_CSV = """identifier,name,unique_name,key_cricinfo,key_cricinfo_2
52d34c4e,Happy Valley Ground 2,"Happy Valley Ground 2, Episkopi",1437708,
1cc2cfc9,"Edgbaston Foundation Community Sports Ground, Birmingham","Edgbaston Foundation Community Sports Ground, Birmingham",56789,871863
aaaa1111,Lord's,Lord's,57129,
bbbb2222,"Civil Service Cricket Club, Stormont, Belfast","Civil Service Cricket Club, Stormont, Belfast",56788,
cccc3333,Lord's,Lord's,57129,
dddd4444,Lord's,Lord's,99999,
"""


class TestCricsheetRegisterParsers(unittest.TestCase):
    def test_people_csv_all_19_mapped_cross_keys_including_007_sources(self) -> None:
        people = parse_people_csv(SAMPLE_FULL_PEOPLE_CSV)
        self.assertEqual(len(people), 2)

        chopra = people[0]
        self.assertEqual(chopra.cricsheet_id, "57a7b064")
        self.assertEqual(chopra.full_name, "A Chopra")
        self.assertEqual(chopra.role, "unknown")

        ext_pairs = set(chopra.iter_external_ids())
        expected_pairs = {
            ("cricsheet", "57a7b064"),
            ("cricinfo_key", "53910"),
            ("cricinfo_key", "99001"),
            ("cricinfo_key", "99002"),
            ("cricketarchive_key", "ca1"),
            ("cricketarchive_key", "ca2"),
            ("pulse_key", "p1"),
            ("pulse_key", "p2"),
            ("bcci_key", "b1"),
            ("bcci_key", "b2"),
            ("nvplay_key", "nv1"),
            ("nvplay_key", "nv2"),
            ("cricbuzz_key", "cb1"),
            ("bigbash_key", "bb1"),
            ("cricingif_key", "cg1"),
            ("cricketworld_key", "cw1"),
            ("cricheroes_key", "ch1"),
            ("opta_key", "op1"),
            ("opta_key", "op2"),
            ("crichq_key", "cq1"),
        }
        self.assertEqual(ext_pairs, expected_pairs)

    def test_people_unique_name_aliases_emitted_only_when_distinct(self) -> None:
        aliases = parse_people_unique_name_aliases(SAMPLE_FULL_PEOPLE_CSV)
        self.assertEqual(len(aliases), 1)
        self.assertEqual(aliases[0].cricsheet_id, "57a7b064")
        self.assertEqual(aliases[0].alias_name, "Anjum Chopra")
        self.assertEqual(aliases[0].normalized_alias, "anjum chopra")

    def test_names_csv_normalization_dedup_and_merge(self) -> None:
        names_aliases = parse_names_csv(SAMPLE_NAMES_CSV)
        by_key = {(a.cricsheet_id, a.normalized_alias): a.alias_name for a in names_aliases}
        self.assertEqual(len(by_key), 4)
        # Single-spaced preferred over double-spaced
        self.assertEqual(by_key[("b54a1aad", "c hitesh yadav")], "C Hitesh Yadav")
        # Diacritic-preserved preferred on tie
        self.assertEqual(by_key[("bfdc226c", "chris tavare")], "Chris Tavaré")
        self.assertEqual(by_key[("57a7b064", "a chopra")], "A. Chopra")
        self.assertEqual(by_key[("57a7b064", "anjum chopra")], "Anjum Chopra")

        merged = merge_aliases(names_aliases, parse_people_unique_name_aliases(SAMPLE_FULL_PEOPLE_CSV))
        self.assertEqual(len(merged), 4)

    def test_venues_csv_parsing_city_extraction_and_collision_safety(self) -> None:
        venues = parse_venues_csv(SAMPLE_VENUES_CSV)
        # Exact duplicate Lord's (57129) skipped; distinct Lord's (99999) disambiguated by identifier
        self.assertEqual(len(venues), 5)
        by_slug = {v.slug: v for v in venues}

        episkopi = by_slug["happy-valley-ground-2-episkopi"]
        self.assertEqual(episkopi.name, "Happy Valley Ground 2, Episkopi")
        self.assertEqual(episkopi.city, "Episkopi")
        self.assertIsNone(episkopi.country)
        self.assertEqual(episkopi.cricinfo_venue_id, "1437708")

        edgbaston = by_slug["edgbaston-foundation-community-sports-ground-birmingham"]
        self.assertEqual(edgbaston.city, "Birmingham")
        self.assertEqual(edgbaston.cricinfo_venue_id, "56789")

        lords = by_slug["lord-s"]
        self.assertIsNone(lords.city)
        self.assertIsNone(lords.country)
        self.assertEqual(lords.cricinfo_venue_id, "57129")

        belfast = by_slug["civil-service-cricket-club-stormont-belfast"]
        self.assertEqual(belfast.city, "Belfast")

        lords_dup = by_slug["lord-s-dddd4444"]
        self.assertEqual(lords_dup.cricinfo_venue_id, "99999")


if __name__ == "__main__":
    unittest.main()
