import json
import tempfile
import unittest
from unittest import mock

from cricket_scrapers import cli
from cricket_scrapers.adapters import associate_nations, u19_world_cups, wikidata_bulk
from cricket_scrapers.cache import SnapshotCache


class TestWikidataBulkAndM3Enrichment(unittest.TestCase):
    def test_enwiki_sitelinks_atomic_write_and_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            links = {
                "Q9488": "Sachin Tendulkar",
                "Q313591": "Don Bradman",
                "Q155164": "Imran Khan",
            }
            path = wikidata_bulk.write_enwiki_sitelinks(tmp, links, p2697_count=2, p2698_only_count=1)
            self.assertEqual(path.name, "wikidata_enwiki_sitelinks.json")
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["schema_version"], 1)
            self.assertEqual(raw["source"], "wikidata_sparql")
            self.assertEqual(raw["license"], "CC0-1.0")
            self.assertEqual(raw["count"], 3)
            self.assertEqual(raw["p2697_count"], 2)
            self.assertEqual(raw["p2698_only_count"], 1)
            self.assertEqual(list(raw["sitelinks"].keys()), ["Q155164", "Q313591", "Q9488"])
            self.assertEqual(wikidata_bulk.load_enwiki_sitelinks(tmp), links)

    def test_bulk_registry_mul_labels_filters_collisions_and_genid(self) -> None:
        def _fake_sparql(query: str, cache: SnapshotCache, force: bool = False, **kwargs):
            if "isCricketer" in query:
                return [
                    # Sachin Tendulkar: @mul-only label!
                    {"item": {"value": "http://www.wikidata.org/entity/Q9488"}, "cid": {"value": "35320"}, "ca": {"value": "1933"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}, "isCricketer": {"value": "1"}},
                    # Umpire (no P106, NOT in DB) -> must be excluded!
                    {"item": {"value": "http://www.wikidata.org/entity/Q999001"}, "cid": {"value": "888888"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}},
                    # Young Cricsheet player (no P106, IN existing DB) -> must be kept!
                    {"item": {"value": "http://www.wikidata.org/entity/Q999002"}, "cid": {"value": "1216154"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}},
                    # Multi-QID P2697 collision 1059030
                    {"item": {"value": "http://www.wikidata.org/entity/Q42324541"}, "cid": {"value": "1059030"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}, "isCricketer": {"value": "1"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q139746893"}, "cid": {"value": "1059030"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}, "isCricketer": {"value": "1"}},
                ]
            if "rdfs:label ?label" in query and "P2698" not in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q9488"}, "label": {"value": "Sachin Tendulkar"}, "lang": {"value": "mul"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q999002"}, "label": {"value": "Mahesh Pithiya"}, "lang": {"value": "en"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q42324541"}, "label": {"value": "Abdul Malik"}, "lang": {"value": "en"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q139746893"}, "label": {"value": "Abdul Malik"}, "lang": {"value": "en"}},
                ]
            if "FILTER NOT EXISTS { ?item wdt:P2697 [] . }" in query and "wdt:P2698 ?ca" in query:
                return [
                    # P2698-only multi-QID collision 36903
                    {"item": {"value": "http://www.wikidata.org/entity/Q8010149"}, "ca": {"value": "36903"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}, "label": {"value": "William Clarke"}, "lang": {"value": "en"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q8017073"}, "ca": {"value": "36903"}, "gender": {"value": "http://www.wikidata.org/entity/Q6581097"}, "label": {"value": "William Clarke"}, "lang": {"value": "en"}},
                ]
            if "wdt:P27 ?c" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q9488"}, "c": {"value": "http://www.wikidata.org/entity/Q668"}},
                    # Blank node genid MUST be filtered out cleanly
                    {"item": {"value": "http://www.wikidata.org/entity/Q999002"}, "c": {"value": "http://www.wikidata.org/.well-known/genid/abc123"}},
                ]
            if "VALUES ?e" in query:
                return [{"e": {"value": "http://www.wikidata.org/entity/Q668"}, "eLabel": {"value": "India"}}]
            if "schema:isPartOf" in query and "P2698" not in query:
                return [{"item": {"value": "http://www.wikidata.org/entity/Q9488"}, "title": {"value": "Sachin Tendulkar"}}]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=_fake_sparql):
                res = wikidata_bulk.fetch_bulk_cricketer_registry(
                    cache=cache,
                    existing_cricinfo_ids={"1216154"},
                )

        by_qid = {p.external_ids["wikidata"]: p for p in res.people}
        self.assertIn("Q9488", by_qid)
        self.assertEqual(by_qid["Q9488"].full_name, "Sachin Tendulkar")
        self.assertEqual(by_qid["Q9488"].nationality, "India")
        self.assertEqual(by_qid["Q9488"].external_ids["cricketarchive_key"], "1933")
        self.assertIn("Q999002", by_qid)  # Existing-DB no-P106 kept
        self.assertNotIn("Q999001", by_qid)  # Non-cricketer umpire excluded
        self.assertEqual(res.enwiki_sitelinks, {"Q9488": "Sachin Tendulkar"})
        coll_map = {(c.source_id, c.external_id): c.qids for c in res.collisions}
        self.assertEqual(coll_map[("cricinfo_key", "1059030")], ["Q139746893", "Q42324541"])
        self.assertEqual(coll_map[("cricketarchive_key", "36903")], ["Q8010149", "Q8017073"])

    def test_p54_classification_and_slug_unification(self) -> None:
        # All 18 English counties -> canonical short slugs
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q3177444", "Yorkshire County Cricket Club"),
            ("yorkshire", "Yorkshire", "county", "England", "county-championship"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Hampshire County Cricket Club"),
            ("hampshire", "Hampshire", "county", "England", "county-championship"),
        )
        # Australian state -> short slug
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q3177241", "New South Wales cricket team"),
            ("new-south-wales", "New South Wales", "domestic_state", "Australia", "sheffield-shield"),
        )
        # NZ Northern Districts -> domestic_state (NOT grade_club!)
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q154873", "Northern Districts cricket team"),
            ("northern-districts", "Northern Districts", "domestic_state", "New Zealand", "plunket-shield"),
        )
        # Indian Ranji -> canonical short slug matching SMAT
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Mumbai cricket team"),
            ("mumbai", "Mumbai", "domestic_state", "India", "ranji-trophy"),
        )
        # Penrith canonicalized to verify-release slug
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Penrith District Cricket Club"),
            ("penrith-cricket-club", "Penrith District Cricket Club", "grade_club", "Australia", "australian-premier-grade-cricket"),
        )
        # MCC & Oxford/Cambridge
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q585149", "Marylebone Cricket Club"),
            ("marylebone-cricket-club", "Marylebone Cricket Club", "grade_club", "England", "english-university-and-mcc-cricket"),
        )
        # Strict rejections: meta-list, rugby, football, national teams, T20 franchises
        self.assertIsNone(wikidata_bulk.classify_p54_team("Q6869173", "National Counties Cricket Championship"))
        self.assertIsNone(wikidata_bulk.classify_p54_team(None, "England national rugby union team"))
        self.assertIsNone(wikidata_bulk.classify_p54_team(None, "Arsenal F.C."))
        self.assertIsNone(wikidata_bulk.classify_p54_team(None, "Mumbai Indians"))
        self.assertIsNone(wikidata_bulk.classify_p54_team(None, "England cricket team"))

    def test_p69_school_deterministic_selection_prefers_secondary_over_university(self) -> None:
        def _fake_sparql(query: str, cache: SnapshotCache, force: bool = False, **kwargs):
            if "wdt:P2697 ?cid" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q100"}, "cid": {"value": "123"}, "school": {"value": "http://www.wikidata.org/entity/Q200"}},
                    {"item": {"value": "http://www.wikidata.org/entity/Q100"}, "cid": {"value": "123"}, "school": {"value": "http://www.wikidata.org/entity/Q201"}},
                ]
            if "wdt:P2698 []" in query:
                return [
                    {"item": {"value": "http://www.wikidata.org/entity/Q101"}, "school": {"value": "http://www.wikidata.org/entity/Q200"}},
                ]
            if "VALUES ?school" in query:
                return [
                    {"school": {"value": "http://www.wikidata.org/entity/Q200"}, "schoolLabel": {"value": "University of Oxford"}, "countryLabel": {"value": "United Kingdom"}},
                    {"school": {"value": "http://www.wikidata.org/entity/Q201"}, "schoolLabel": {"value": "Eton College"}, "countryLabel": {"value": "United Kingdom"}},
                ]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=_fake_sparql):
                links = wikidata_bulk.fetch_bulk_schools(cache)

        by_qid = {l.wikidata_qid: l for l in links}
        self.assertEqual(by_qid["Q100"].school_slug, "eton-college")
        self.assertEqual(by_qid["Q100"].team_type, "school")
        self.assertEqual(by_qid["Q101"].school_slug, "university-of-oxford")
        self.assertEqual(by_qid["Q101"].team_type, "university")
        self.assertIsNone(by_qid["Q101"].cricinfo_id)

    def test_p166_honors_allowlist_and_wikidata_qid_support(self) -> None:
        fake_rows = [
            # Don Bradman (no cricsheet_id!) -> Wisden + Hall of Fame
            {"item": {"value": "http://www.wikidata.org/entity/Q313591"}, "cid": {"value": "4188"}, "itemLabel": {"value": "Don Bradman"}, "award": {"value": "http://www.wikidata.org/entity/Q3569447"}, "awardLabel": {"value": "Wisden Cricketer of the Year"}, "when": {"value": "1931-01-01T00:00:00Z"}},
            {"item": {"value": "http://www.wikidata.org/entity/Q313591"}, "cid": {"value": "4188"}, "itemLabel": {"value": "Don Bradman"}, "award": {"value": "http://www.wikidata.org/entity/Q3569447"}, "awardLabel": {"value": "Wisden Cricketer of the Year"}, "when": {"value": "1931-01-01T00:00:00Z"}},  # dup
            {"item": {"value": "http://www.wikidata.org/entity/Q313591"}, "cid": {"value": "4188"}, "itemLabel": {"value": "Don Bradman"}, "award": {"value": "http://www.wikidata.org/entity/Q3146533"}, "awardLabel": {"value": "ICC Cricket Hall of Fame"}},
            # Non-allowlisted military honor -> MUST be rejected even if returned
            {"item": {"value": "http://www.wikidata.org/entity/Q313591"}, "cid": {"value": "4188"}, "itemLabel": {"value": "Don Bradman"}, "award": {"value": "http://www.wikidata.org/entity/Q178593"}, "awardLabel": {"value": "Military Cross"}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikidata_bulk, "_run_sparql", return_value=fake_rows):
                honors = wikidata_bulk.fetch_bulk_honors(cache, cricinfo_to_cricsheet={})
        self.assertEqual(len(honors), 2)
        self.assertEqual({h.honor_type for h in honors}, {"wisden_five", "hall_of_fame"})
        self.assertTrue(all(h.wikidata_qid == "Q313591" and h.cricsheet_id is None for h in honors))

    def test_u19_qid_only_matching(self) -> None:
        sample_wikitext = """
== India ==
* [[Player One]]
* [[Player Two]]
* [[Player Three]]
* [[Player Four]]
* [[Player Five]]
"""
        fake_parse = json.dumps({"parse": {"wikitext": {"*": sample_wikitext}}}).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(u19_world_cups, "fetch_bytes", return_value=fake_parse), mock.patch.object(
                u19_world_cups,
                "resolve_wiki_titles_to_qids",
                return_value={
                    "Player One": "Q1",
                    "Player Two": "Q2",
                    "Player Three": "Q3",
                },
            ):
                res, unmatched = u19_world_cups.run_wikimedia_u19(
                    cache=cache,
                    qid_to_cricsheet={"Q1": "1111aaaa"},
                    years=[2000],
                    known_qids={"Q1", "Q2"},
                )
        self.assertEqual(len(res.player_seasons), 2)
        self.assertEqual(len(res.honors), 2)
        self.assertEqual(unmatched, 3)  # Q3 not in DB + Players 4/5 without QID
        by_qid = {ps.wikidata_qid: ps for ps in res.player_seasons}
        self.assertEqual(by_qid["Q1"].cricsheet_id, "1111aaaa")
        self.assertIsNone(by_qid["Q2"].cricsheet_id)

    def test_associate_nations_registry_and_cli_dry_run(self) -> None:
        full_members = {
            "India", "Australia", "England", "Pakistan", "New Zealand", "South Africa",
            "West Indies", "Sri Lanka", "Bangladesh", "Afghanistan", "Ireland", "Zimbabwe",
        }
        self.assertGreaterEqual(len(set(associate_nations.ASSOCIATE_TEAM_CODES.values())), 90)
        self.assertTrue(full_members.isdisjoint(associate_nations.ASSOCIATE_TEAM_CODES.keys()))
        args = cli.build_parser().parse_args(["associates", "--dry-run"])
        self.assertEqual(args.wave, "associates")
        self.assertTrue(args.dry_run)
        with tempfile.TemporaryDirectory() as tmp:
            rc = cli.main(["associates", "--dry-run", "--cache-dir", tmp, "--database-url", ""])
        self.assertEqual(rc, 0)

    def test_pakistan_fc_classified_before_ranji_and_qid_disambiguated(self) -> None:
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Pakistan Railways cricket team"),
            ("pakistan-railways-cricket-team", "Pakistan Railways cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q7125684", "Pakistan Railways cricket team"),
            ("pakistan-railways-cricket-team", "Pakistan Railways cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Central Punjab cricket team"),
            ("central-punjab-cricket-team", "Central Punjab cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Southern Punjab cricket team"),
            ("southern-punjab-cricket-team", "Southern Punjab cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q72853879", "Southern Punjab cricket team"),
            ("southern-punjab-pakistan-cricket-team", "Southern Punjab cricket team (Pakistan)", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
        )
        # Indian Ranji teams still map to canonical short slugs in ranji-trophy
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q1705918", "Railways cricket team"),
            ("railways", "Railways", "domestic_state", "India", "ranji-trophy"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Punjab cricket team"),
            ("punjab", "Punjab", "domestic_state", "India", "ranji-trophy"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team("Q19577941", "Southern Punjab cricket team"),
            ("punjab", "Punjab", "domestic_state", "India", "ranji-trophy"),
        )

    def test_wncl_womens_teams_routed_to_list_a_womens_competition(self) -> None:
        for tqid, tname, expected_slug in (
            ("Q7927322", "Victorian Spirit", "victorian-spirit"),
            ("Q7270941", "Queensland Fire", "queensland-fire"),
            ("Q7687477", "Tasmanian Roar", "tasmanian-roar"),
            ("Q7011672", "New South Wales Breakers", "new-south-wales-breakers"),
            (None, "Western Australia Women", "western-australia-women"),
            (None, "South Australia Women", "south-australia-women"),
            (None, "ACT Meteors", "act-meteors"),
        ):
            spec = wikidata_bulk.classify_p54_team(tqid, tname)
            self.assertIsNotNone(spec)
            assert spec is not None
            self.assertEqual(spec[0], expected_slug)
            self.assertEqual(spec[4], "womens-national-cricket-league")

        affs, metas, _ = wikidata_bulk.build_club_affiliations_from_p54(
            {"Q4899016": [("Q7927322", "Victorian Spirit")]}
        )
        self.assertEqual(len(affs), 1)
        self.assertEqual(affs[0].competition_slug, "womens-national-cricket-league")
        wncl_meta = next(m for m in metas if m.competition_slug == "womens-national-cricket-league")
        self.assertEqual(wncl_meta.format, "list_a")
        self.assertEqual(wncl_meta.gender, "women")
        self.assertEqual(wncl_meta.coverage_status, "roster_only")

    def test_select_best_label_strips_cricketer_disambiguators_from_en_and_mul(self) -> None:
        self.assertEqual(
            wikidata_bulk._select_best_label("Q1", {"Q1": "Abdul Ghaffar (Pakistani Cricketer)"}, {}, {}),
            "Abdul Ghaffar",
        )
        self.assertEqual(
            wikidata_bulk._select_best_label("Q2", {}, {"Q2": "John Carr (cricketer, born 1892)"}, {}),
            "John Carr",
        )
        self.assertEqual(
            wikidata_bulk._select_best_label("Q3", {}, {}, {"Q3": "Vishnu Tiwari (cricketer)"}),
            "Vishnu Tiwari",
        )

    def test_womens_u19_and_pattern_only_south_asian_routing(self) -> None:
        # Women's U19 teams MUST NOT route to men's international-u19-cricket
        w_u19 = wikidata_bulk.classify_p54_team("Q116257460", "South Africa women's national under-19 cricket team")
        self.assertEqual(
            w_u19,
            (
                "south-africa-women-s-national-under-19-cricket-team",
                "South Africa women's national under-19 cricket team",
                "u19_team",
                "Global",
                "womens-international-u19-cricket",
            ),
        )
        affs, metas, _ = wikidata_bulk.build_club_affiliations_from_p54(
            {"Q16224770": [("Q116257460", "South Africa women's national under-19 cricket team")]}
        )
        self.assertEqual(len(affs), 1)
        self.assertEqual(affs[0].competition_slug, "womens-international-u19-cricket")
        wu19_meta = next(m for m in metas if m.competition_slug == "womens-international-u19-cricket")
        self.assertEqual(wu19_meta.gender, "women")
        self.assertEqual(wu19_meta.format, "list_a")
        self.assertEqual(wu19_meta.coverage_status, "roster_only")

        # Men's U19 still routes to international-u19-cricket
        m_u19 = wikidata_bulk.classify_p54_team(None, "India national under-19 cricket team")
        self.assertIsNotNone(m_u19)
        assert m_u19 is not None
        self.assertEqual(m_u19[4], "international-u19-cricket")

        # Pattern-only (no QID) Pakistan vs Ranji disambiguation
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Southern Punjab cricket team (India)"),
            ("punjab", "Punjab", "domestic_state", "India", "ranji-trophy"),
        )
        self.assertEqual(
            wikidata_bulk.classify_p54_team(None, "Railways cricket team (Pakistan)"),
            ("railways-cricket-team-pakistan", "Railways cricket team (Pakistan)", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
        )

    def test_team_code_parity_and_zero_collisions_across_loader_normalize_associates(self) -> None:
        from cricket_scrapers.loader import build_team_code_map_sql
        from cricket_scrapers.normalize import TEAM_CODE_TO_NATION, TEAM_NAME_TO_CODE

        # 1. TEAM_CODE_TO_NATION must be a strict 1-to-1 bijection (no duplicate nations or codes)
        self.assertEqual(len(TEAM_CODE_TO_NATION), len(set(TEAM_CODE_TO_NATION.values())))

        # 2. Every ASSOCIATE_TEAM_CODES entry must be in TEAM_CODE_TO_NATION and TEAM_NAME_TO_CODE with identical code
        for country, code in associate_nations.ASSOCIATE_TEAM_CODES.items():
            self.assertIn(code, TEAM_CODE_TO_NATION, f"Associate code {code} missing from TEAM_CODE_TO_NATION")
            self.assertEqual(
                TEAM_NAME_TO_CODE.get(country),
                code,
                f"TEAM_NAME_TO_CODE mismatch for {country}: {TEAM_NAME_TO_CODE.get(country)} vs {code}",
            )

        # 3. build_team_code_map_sql() must explicitly map all collision-prone & Cricsheet names with zero fallback prefixing
        sql = build_team_code_map_sql()
        self.assertIn("ELSE NULL", sql)
        self.assertNotIn("UPPER(LEFT(", sql)
        for name, expected_code in (
            ("Belgium", "BEL"),
            ("Belize", "BLZ"),
            ("Cambodia", "CAM"),
            ("Cameroon", "CMR"),
            ("Cook Islands", "COK"),
            ("Costa Rica", "CRC"),
            ("Falkland Islands", "FLK"),
            ("Iran", "IRN"),
            ("Ivory Coast", "CIV"),
            ("Malaysia", "MAL"),
            ("Mali", "MLI"),
            ("Malta", "MLT"),
            ("Mongolia", "MGL"),
            ("Romania", "ROU"),
            ("Saint Helena", "SHN"),
            ("St Helena", "SHN"),
            ("Serbia", "SRB"),
            ("Slovenia", "SVN"),
            ("Timor-Leste", "TIM"),
            ("Turkey", "TUR"),
            ("Turks and Caicos Island", "TCA"),
            ("Turks and Caicos Islands", "TCA"),
            ("Uzbekistan", "UZB"),
            ("Zambia", "ZAM"),
        ):
            self.assertIn(f"WHEN '{name}' THEN '{expected_code}'", sql)

    def test_venue_country_matching_4tier_unanimity_generic_and_aliases(self) -> None:
        bindings = [
            # Tier 1 (P3572): exact cricinfo_venue_id match with optional city fill
            {
                "cid": {"value": "57129"},
                "groundLabel": {"value": "Lord's"},
                "countryLabel": {"value": "United Kingdom"},
                "locLabel": {"value": "London"},
            },
            # Tier 1 ambiguous P3572 (two different countries for same cid) -> MUST be rejected
            {
                "cid": {"value": "999999"},
                "groundLabel": {"value": "Ambiguous CID Ground"},
                "countryLabel": {"value": "India"},
            },
            {
                "cid": {"value": "999999"},
                "groundLabel": {"value": "Ambiguous CID Ground"},
                "countryLabel": {"value": "Australia"},
            },
            # Tier 2: (ground, city) disambiguation for same generic ground name in two countries
            {
                "groundLabel": {"value": "County Ground"},
                "locLabel": {"value": "Taunton"},
                "countryLabel": {"value": "United Kingdom"},
            },
            {
                "groundLabel": {"value": "County Ground"},
                "locLabel": {"value": "Toronto"},
                "countryLabel": {"value": "Canada"},
            },
            # Tier 3: full venue.name match + DIRECT_COUNTRY_ALIASES normalization
            {
                "groundLabel": {"value": "VRA Cricket Ground"},
                "locLabel": {"value": "Amstelveen"},
                "countryLabel": {"value": "Kingdom of the Netherlands"},
            },
            {
                "groundLabel": {"value": "Guanggong International Cricket Stadium"},
                "locLabel": {"value": "Guangzhou"},
                "countryLabel": {"value": "People's Republic of China"},
            },
            # Tier 4: ground_name_before_comma (>= 2 tokens, non-generic) + DIRECT_COUNTRY_ALIASES
            {
                "groundLabel": {"value": "Central Broward Regional Park Stadium Turf Ground"},
                "countryLabel": {"value": "United States of America"},
            },
            {
                "groundLabel": {"value": "Malahide Cricket Club Ground"},
                "countryLabel": {"value": "Republic of Ireland"},
            },
            # Cross-country ambiguity on ground name -> MUST be rejected when city doesn't disambiguate
            {
                "groundLabel": {"value": "Shared Park Oval"},
                "locLabel": {"value": "Sydney"},
                "countryLabel": {"value": "Australia"},
            },
            {
                "groundLabel": {"value": "Shared Park Oval"},
                "locLabel": {"value": "Auckland"},
                "countryLabel": {"value": "New Zealand"},
            },
            # Generic venue name in only 1 country -> MUST still be rejected on name-only (Tier 3/4)
            {
                "groundLabel": {"value": "Queen's Park"},
                "countryLabel": {"value": "United Kingdom"},
            },
            {
                "groundLabel": {"value": "National Stadium"},
                "countryLabel": {"value": "Pakistan"},
            },
            {
                "groundLabel": {"value": "Windsor Park"},
                "locLabel": {"value": "Belfast"},
                "countryLabel": {"value": "United Kingdom"},
            },
            {
                "groundLabel": {"value": "Rugby Park"},
                "locLabel": {"value": "Kilmarnock"},
                "countryLabel": {"value": "United Kingdom"},
            },
            # Single-token ground name -> MUST be rejected on Tier 3/4
            {
                "groundLabel": {"value": "Edgbaston"},
                "countryLabel": {"value": "United Kingdom"},
            },
        ]

        db_venues = [
            # Tier 1 exact P3572 match (city is NULL -> filled from unanimous locLabel)
            {"slug": "lords", "name": "Lord's", "city": None, "cricinfo_venue_id": "57129"},
            # Tier 1 conflicting P3572 -> rejected (does NOT fall through)
            {"slug": "ambiguous-cid", "name": "Ambiguous CID Ground", "city": None, "cricinfo_venue_id": "999999"},
            # Tier 2 (ground, city) disambiguates generic "County Ground" cleanly
            {"slug": "county-ground-taunton", "name": "County Ground, Taunton", "city": "Taunton", "cricinfo_venue_id": "1"},
            {"slug": "county-ground-toronto", "name": "County Ground, Toronto", "city": "Toronto", "cricinfo_venue_id": "2"},
            # Tier 3 full name match + DIRECT_COUNTRY_ALIASES + city fill when NULL
            {"slug": "vra-cricket-ground", "name": "VRA Cricket Ground", "city": None, "cricinfo_venue_id": "3"},
            {"slug": "guanggong-stadium", "name": "Guanggong International Cricket Stadium", "city": "Guangzhou", "cricinfo_venue_id": "4"},
            # Tier 4 ground_before_comma + DIRECT_COUNTRY_ALIASES
            {"slug": "central-broward-lauderhill", "name": "Central Broward Regional Park Stadium Turf Ground, Lauderhill", "city": "Lauderhill", "cricinfo_venue_id": "5"},
            {"slug": "malahide-dublin", "name": "Malahide Cricket Club Ground, Dublin", "city": "Dublin", "cricinfo_venue_id": "6"},
            # Cross-country ambiguity without matching city -> rejected
            {"slug": "shared-park-oval-unknown", "name": "Shared Park Oval, Melbourne", "city": "Melbourne", "cricinfo_venue_id": "7"},
            # Generic venue names without (ground, city) match -> rejected
            {"slug": "queens-park-invercargill", "name": "Queen's Park, Invercargill", "city": "Invercargill", "cricinfo_venue_id": "8"},
            {"slug": "national-stadium-providence", "name": "National Stadium, Providence", "city": "Providence", "cricinfo_venue_id": "9"},
            {"slug": "windsor-park-roseau", "name": "Windsor Park, Roseau", "city": "Roseau", "cricinfo_venue_id": "11"},
            {"slug": "rugby-park-new-plymouth", "name": "Rugby Park, New Plymouth", "city": "New Plymouth", "cricinfo_venue_id": "12"},
            # Single-token venue name without P3572 or (ground, city) -> rejected
            {"slug": "edgbaston-only", "name": "Edgbaston", "city": None, "cricinfo_venue_id": "10"},
        ]

        matched = wikidata_bulk.match_venues_to_wikidata_countries(db_venues, bindings)

        # Tier 1 exact match + optional city fill
        self.assertEqual(matched["lords"], ("United Kingdom", "London"))
        self.assertNotIn("ambiguous-cid", matched)

        # Tier 2 (ground, city) disambiguation (preserves existing city -> None)
        self.assertEqual(matched["county-ground-taunton"], ("United Kingdom", None))
        self.assertEqual(matched["county-ground-toronto"], ("Canada", None))

        # Tier 3 full name + DIRECT_COUNTRY_ALIASES normalization
        self.assertEqual(matched["vra-cricket-ground"], ("Netherlands", "Amstelveen"))
        self.assertEqual(matched["guanggong-stadium"], ("China", None))

        # Tier 4 ground_before_comma + DIRECT_COUNTRY_ALIASES normalization
        self.assertEqual(matched["central-broward-lauderhill"], ("United States", None))
        self.assertEqual(matched["malahide-dublin"], ("Ireland", None))

        # Strict rejections: cross-country ambiguity, generic denylist, single-token
        self.assertNotIn("shared-park-oval-unknown", matched)
        self.assertNotIn("queens-park-invercargill", matched)
        self.assertNotIn("national-stadium-providence", matched)
        self.assertNotIn("windsor-park-roseau", matched)
        self.assertNotIn("rugby-park-new-plymouth", matched)
        self.assertNotIn("edgbaston-only", matched)

    def test_fetch_bulk_venue_countries_runs_three_queries_and_cli_venues_enrich_dry_run(self) -> None:
        seen_queries: list[str] = []

        def _fake_sparql(query: str, cache: SnapshotCache, force: bool = False, **kwargs):
            seen_queries.append(query)
            if "wdt:P3572" in query:
                return [{"cid": {"value": "57129"}, "groundLabel": {"value": "Lord's"}, "countryLabel": {"value": "United Kingdom"}}]
            if "wd:Q1154710" in query:
                return [{"groundLabel": {"value": "Adelaide Oval"}, "countryLabel": {"value": "Australia"}}]
            if "wd:Q5375" in query:
                return [{"groundLabel": {"value": "Basin Reserve"}, "countryLabel": {"value": "New Zealand"}}]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            cache = SnapshotCache(tmp)
            with mock.patch.object(wikidata_bulk, "_run_sparql", side_effect=_fake_sparql):
                bindings = wikidata_bulk.fetch_bulk_venue_countries(cache=cache)
                self.assertEqual(len(seen_queries), 3)
                self.assertEqual(len(bindings), 3)

                rc = cli.main(["venues-enrich", "--dry-run", "--cache-dir", tmp, "--database-url", ""])
                self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
