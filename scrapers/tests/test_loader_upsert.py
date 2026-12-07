import unittest
from datetime import date

from cricket_scrapers.loader import PostgresLoader
from cricket_scrapers.models import HonorRecord, PersonRecord, PlayerSeasonAggregate


class _FakeCopy:
    def __init__(self, sink: list[tuple]) -> None:
        self.sink = sink

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def write_row(self, row: tuple) -> None:
        self.sink.append(row)


class _FakeCursor:
    def __init__(self, persons_rows: list[tuple], ext_rows: list[tuple]) -> None:
        self._persons_rows = persons_rows
        self._ext_rows = ext_rows
        self._next_fetch: list[tuple] = []
        self.executed: list[str] = []
        self.copied: dict[str, list[tuple]] = {}
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def execute(self, sql: str, params=None) -> None:
        self.executed.append(sql)
        if "FROM persons p" in sql and "stint_stats" in sql:
            self._next_fetch = list(self._persons_rows)
        elif "FROM person_external_ids" in sql:
            self._next_fetch = list(self._ext_rows)
        elif "INSERT INTO person_external_ids" in sql:
            self.rowcount = len(self.copied.get("_stg_person_ext_ids", []))
        elif "INSERT INTO entity_resolution_queue" in sql:
            self.rowcount = len(self.copied.get("_stg_erq", []))
        elif "INSERT INTO player_seasons" in sql:
            self.rowcount = len(self.copied.get("_stg_player_seasons", []))
        elif "INSERT INTO player_honors" in sql:
            self.rowcount = len(self.copied.get("_stg_honors", []))
        else:
            self._next_fetch = []
            self.rowcount = 1

    def fetchall(self) -> list[tuple]:
        return self._next_fetch

    def copy(self, sql: str) -> _FakeCopy:
        for table in (
            "_stg_people_updates",
            "_stg_people_inserts",
            "_stg_person_ext_ids",
            "_stg_erq",
            "_stg_player_seasons",
            "_stg_honors",
            "_stg_infobox",
            "_stg_career_totals",
            "_stg_wiki_clubs",
            "_stg_caps",
            "_stg_exclude_role_qids",
        ):
            if table in sql:
                sink = self.copied.setdefault(table, [])
                return _FakeCopy(sink)
        sink = self.copied.setdefault("other", [])
        return _FakeCopy(sink)


class _FakeConn:
    def __init__(self, cur: _FakeCursor) -> None:
        self._cur = cur
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return self._cur

    def commit(self) -> None:
        self.committed = True


class TestLoaderUpsertOrchestration(unittest.TestCase):
    def test_upsert_people_updates_inserts_ext_ids_and_erq(self) -> None:
        existing_persons = [
            (
                "00000000-0000-0000-0000-000000000001",
                "virat-kohli",
                "Virat Kohli",
                "virat kohli",
                date(1988, 11, 5),
                "India",
                "men",
                True,
                2008,
                2025,
            ),
            (
                "00000000-0000-0000-0000-000000000002",
                "sr-tendulkar-d2c2b2d5",
                "SR Tendulkar",
                "sr tendulkar",
                date(1973, 4, 24),
                "India",
                "men",
                True,
                1989,
                2013,
            ),
            (
                "00000000-0000-0000-0000-000000000003",
                "abdul-malik-b3218c80",
                "Abdul Malik",
                "abdul malik",
                None,
                "Afghanistan",
                "men",
                True,
                2021,
                2025,
            ),
        ]
        existing_exts = [
            ("00000000-0000-0000-0000-000000000001", "cricsheet", "ba607b88"),
            ("00000000-0000-0000-0000-000000000001", "cricinfo_key", "253802"),
            ("00000000-0000-0000-0000-000000000002", "cricsheet", "d2c2b2d5"),
            ("00000000-0000-0000-0000-000000000002", "wikidata", "Q9488"),
            ("00000000-0000-0000-0000-000000000003", "cricsheet", "b3218c80"),
            ("00000000-0000-0000-0000-000000000003", "cricinfo_key", "1059030"),
        ]
        cur = _FakeCursor(existing_persons, existing_exts)
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        incoming = [
            # Curated slug: expand_name MUST be False
            PersonRecord(
                full_name="Virat Prem Kohli",
                source_id="wikidata",
                nationality="India",
                external_ids={"wikidata": "Q213854", "cricinfo_key": "253802"},
                source_url="https://www.wikidata.org/wiki/Q213854",
            ),
            # Already-linked Wikidata hex player: expand_name MUST be True
            PersonRecord(
                full_name="Sachin Tendulkar",
                source_id="wikidata",
                nationality="India",
                external_ids={"wikidata": "Q9488", "cricinfo_key": "35320", "cricketarchive_key": "1933"},
                source_url="https://www.wikidata.org/wiki/Q9488",
            ),
            # Net-new historical legend -> don-bradman-q313591
            PersonRecord(
                full_name="Don Bradman",
                source_id="wikidata",
                nationality="Australia",
                birth_date=date(1908, 8, 27),
                external_ids={"wikidata": "Q313591", "cricinfo_key": "4188", "cricketarchive_key": "492"},
                source_url="https://www.wikidata.org/wiki/Q313591",
            ),
            # Multi-QID collision on 1059030 -> BOTH queued in ERQ
            PersonRecord(
                full_name="Abdul Malik",
                source_id="wikidata",
                external_ids={"wikidata": "Q42324541", "cricinfo_key": "1059030"},
                source_url="https://www.wikidata.org/wiki/Q42324541",
            ),
            PersonRecord(
                full_name="Abdul Malik",
                source_id="wikidata",
                external_ids={"wikidata": "Q139746893", "cricinfo_key": "1059030"},
                source_url="https://www.wikidata.org/wiki/Q139746893",
            ),
        ]

        summary = loader.upsert_people(incoming)
        self.assertTrue(conn.committed)
        self.assertEqual(summary.persons_upserted, 3)  # 2 updates + 1 insert
        self.assertEqual(summary.queued_for_review, 2)

        updates = cur.copied["_stg_people_updates"]
        self.assertEqual(len(updates), 2)
        by_pid = {u[0]: u for u in updates}
        self.assertFalse(by_pid["00000000-0000-0000-0000-000000000001"][3])  # virat-kohli curated slug NOT expanded
        self.assertTrue(by_pid["00000000-0000-0000-0000-000000000002"][3])  # SR Tendulkar expanded!

        inserts = cur.copied["_stg_people_inserts"]
        self.assertEqual(len(inserts), 1)
        self.assertEqual(inserts[0][1], "don-bradman-q313591")

        ext_ids = cur.copied["_stg_person_ext_ids"]
        self.assertIn(("wikidata", "Q313591"), {(e[1], e[2]) for e in ext_ids})
        self.assertIn(("cricketarchive_key", "492"), {(e[1], e[2]) for e in ext_ids})
        self.assertIn(("cricketarchive_key", "1933"), {(e[1], e[2]) for e in ext_ids})

        erq_rows = cur.copied["_stg_erq"]
        self.assertEqual(len(erq_rows), 2)
        self.assertTrue(any("WHERE NOT EXISTS" in sql and "entity_resolution_queue" in sql for sql in cur.executed))

    def test_upsert_player_seasons_and_honors_support_wikidata_qid_and_honest_nulls(self) -> None:
        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        ps_rows = [
            PlayerSeasonAggregate(
                cricsheet_id=None,
                player_name="Historical U19",
                team_slug="india-u19",
                team_name="India U19",
                team_type="u19_team",
                team_country="India",
                competition_slug="icc-u19-world-cup",
                season_label="2000",
                season_start_year=2000,
                format="list_a",
                matches=0,
                source_id="icc_official",
                wikidata_qid="Q555555",
            )
        ]
        s = loader.upsert_player_seasons(ps_rows)
        self.assertEqual(s.queued_for_review, 0)
        staged_ps = cur.copied["_stg_player_seasons"]
        self.assertEqual(len(staged_ps), 1)
        self.assertIsNone(staged_ps[0][0])  # cricsheet_id NULL
        self.assertEqual(staged_ps[0][1], "Q555555")  # wikidata_qid
        self.assertEqual(staged_ps[0][7], 0)  # matches = 0
        self.assertIsNone(staged_ps[0][8])  # innings_batted = NULL (honest roster_only)
        self.assertIsNone(staged_ps[0][9])  # runs = NULL
        self.assertIsNone(staged_ps[0][16])  # wickets = NULL

        honors = [
            HonorRecord(
                cricsheet_id=None,
                player_name="Don Bradman",
                honor_type="wisden_five",
                title="Wisden Cricketer of the Year (1931)",
                year=1931,
                team_or_nation="Global",
                source_id="wikidata",
                wikidata_qid="Q313591",
            )
        ]
        inserted = loader.insert_honors(honors)
        self.assertEqual(inserted, 1)
        staged_h = cur.copied["_stg_honors"]
        self.assertEqual(staged_h[0][0], None)
        self.assertEqual(staged_h[0][1], "Q313591")

    def test_apply_club_affiliations_enforces_person_competition_gender_match(self) -> None:
        from cricket_scrapers.adapters.wikidata_bulk import ClubAffiliation

        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        affs = [
            ClubAffiliation(
                cricinfo_id="515905",
                team_slug="surrey",
                team_name="Surrey",
                team_type="county",
                country="England",
                competition_slug="county-championship",
                wikidata_qid="Q16224768",
            )
        ]
        loader.apply_club_affiliations(affs, metas=[])
        insert_ps_sqls = [sql for sql in cur.executed if "INSERT INTO player_seasons" in sql]
        self.assertEqual(len(insert_ps_sqls), 1)
        self.assertIn("JOIN persons p ON p.id = COALESCE(pei_wd.person_id, pei_ci.person_id)", insert_ps_sqls[0])
        self.assertIn("AND p.gender = c.gender", insert_ps_sqls[0])

    def test_m4_apply_infobox_enrichment_clamps_styles_and_blocks_rule3_name_clobber(self) -> None:
        from cricket_scrapers.models import InfoboxEnrichmentRecord

        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        qid_ctx = {
            "Q9488": {
                "person_id": "00000000-0000-0000-0000-000000000002",
                "slug": "sr-tendulkar-d2c2b2d5",
                "full_name": "Sachin Tendulkar",
                "nationality": "India",
                "national_team_codes": ["IND"],
                "gender": "men",
                "role": "batter",
                "has_active_matches": True,
                "batting_hand": None,
                "bowling_style": None,
            },
            "Q999999": {
                "person_id": "00000000-0000-0000-0000-000000000099",
                "slug": "ab-smith-12345678",
                "full_name": "AB Smith",
                "nationality": "Unknown",
                "national_team_codes": [],
                "gender": "men",
                "role": "all_rounder",
                "has_active_matches": False,
                "batting_hand": None,
                "bowling_style": None,
            },
        }
        records = [
            InfoboxEnrichmentRecord(
                wikidata_qid="Q9488",
                source_url="https://en.wikipedia.org/wiki/Sachin_Tendulkar",
                full_name="Sachin Ramesh Tendulkar",  # MUST NOT expand (Rule 3 blocked!)
                legal_full_name="Sachin Ramesh Tendulkar",
                batting_hand="Right-hand bat",
                bowling_style="Legbreak",
                role="batter",
            ),
            InfoboxEnrichmentRecord(
                wikidata_qid="Q999999",
                source_url="https://en.wikipedia.org/wiki/Alan_Smith",
                full_name="Alan Smith",  # Rule 1 expands AB Smith -> Alan Smith
                batting_hand="Left-hand bat",
                bowling_style="Non-Canonical Style",  # Dropped to None!
                role="bowler",
                nationality="United Kingdom",  # Umbrella dropped to None!
            ),
        ]
        loader.apply_infobox_enrichment(records, qid_context=qid_ctx)
        staged = cur.copied["_stg_infobox"]
        self.assertEqual(len(staged), 2)
        # Q9488: expand_name is False, legal_full_name recorded for person_aliases
        self.assertEqual(staged[0][0], "Q9488")
        self.assertFalse(staged[0][3])
        self.assertEqual(staged[0][4], "Sachin Ramesh Tendulkar")
        self.assertEqual(staged[0][6], "Right-hand bat")
        self.assertEqual(staged[0][7], "Legbreak")
        # Q999999: expand_name is True, non-canonical bowling_style & UK umbrella dropped to None
        self.assertEqual(staged[1][0], "Q999999")
        self.assertTrue(staged[1][3])
        self.assertEqual(staged[1][1], "Alan Smith")
        self.assertIsNone(staged[1][7])
        self.assertIsNone(staged[1][14])
        # Verify stub protection & IS DISTINCT FROM idempotency guard in SQL
        upd_sql = [s for s in cur.executed if "UPDATE persons p" in s][0]
        self.assertIn("unverified-stub-cricketer", upd_sql)
        self.assertIn("IS DISTINCT FROM", upd_sql)

    def test_m4_upsert_career_totals_clamps_overflows_and_separates_from_player_seasons(self) -> None:
        from cricket_scrapers.models import CareerTotalsRecord

        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        rows = [
            CareerTotalsRecord(
                wikidata_qid="Q313591",
                format="test",
                matches=52,
                runs=6996,
                batting_avg=99.94,
                bowling_avg=150000.0,  # exceeds NUMERIC(7,2) -> clamped to None!
                economy=25000.0,  # exceeds NUMERIC(6,2) -> clamped to None!
                as_of_date=date(2014, 12, 4),
                source_url="https://en.wikipedia.org/wiki/Don_Bradman",
            ),
            CareerTotalsRecord(
                wikidata_qid="Q313591",
                format="odi",
                matches=0,  # 0-match row skipped
                as_of_date=date(2014, 12, 4),
            ),
        ]
        loader.upsert_career_totals(rows)
        staged = cur.copied["_stg_career_totals"]
        self.assertEqual(len(staged), 1)
        self.assertEqual(staged[0][7], 99.94)
        self.assertIsNone(staged[0][15])  # overflow bowling_avg nulled
        self.assertIsNone(staged[0][16])  # overflow economy nulled
        self.assertFalse(any("INSERT INTO player_seasons" in s for s in cur.executed))
        ins_sql = [s for s in cur.executed if "INSERT INTO player_career_totals" in s][0]
        self.assertIn("unverified-stub-cricketer", ins_sql)
        self.assertIn("IS DISTINCT FROM", ins_sql)

    def test_m4_upsert_cap_honors_aliases_dedup_and_check_920_parity_guard(self) -> None:
        from cricket_scrapers.models import InternationalCapRecord

        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        caps = [
            InternationalCapRecord(
                wikidata_qid="Q111",
                honor_type="odi_cap",
                team_or_nation="United States",
                gender="men",
                cap_number=15,
                debut_year=2019,
            ),
            InternationalCapRecord(
                wikidata_qid="Q313591",
                honor_type="test_cap",
                team_or_nation="Australia",
                gender="men",
                cap_number=124,
                debut_year=1928,
            ),
        ]
        loader.upsert_cap_honors(caps)
        staged = cur.copied["_stg_caps"]
        self.assertEqual(len(staged), 2)
        usa_row = [r for r in staged if r[0] == "Q111"][0]
        self.assertEqual(usa_row[3], ["United States", "United States of America"])
        self.assertEqual(usa_row[8], "USA")
        # Verify Step 0 legacy #NNN cleanup, Step 1 authoritative overwrite + IS DISTINCT FROM, Step 3 zero-intl guard
        self.assertTrue(any("DELETE FROM player_honors" in s and "Cap #[0-9]+$" in s for s in cur.executed))
        self.assertTrue(any("UPDATE player_honors ph" in s and "IS DISTINCT FROM" in s for s in cur.executed))
        step3_sql = [s for s in cur.executed if "UPDATE persons p" in s][0]
        self.assertIn("NOT EXISTS", step3_sql)
        self.assertIn("ps.format IN ('test', 'odi', 't20i')", step3_sql)

    def test_m4_derive_roles_v2_protects_curated_and_explicit_qids(self) -> None:
        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        loader.derive_roles_from_stats(exclude_qids={"Q981485"}, skip_wikipedia_enriched=True)
        self.assertEqual(cur.copied["_stg_exclude_role_qids"], [("Q981485",)])
        role_sql = [s for s in cur.executed if "UPDATE persons p" in s][0]
        self.assertIn("player_career_totals", role_sql)
        self.assertIn("p.batting_hand IS NULL", role_sql)
        self.assertIn("p.role IS DISTINCT FROM d.target_role", role_sql)

    def test_m6_t2_apply_infobox_clubs_guards_sentinel_years_and_keeps_origin_clubs(self) -> None:
        from cricket_scrapers.models import InfoboxClubStintRecord

        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        stints = [
            InfoboxClubStintRecord(
                wikidata_qid="Q100",
                team_slug="mcc",
                team_name="MCC",
                team_type="grade_club",
                country="England",
                competition_slug=None,
                start_year=0,
            ),
            InfoboxClubStintRecord(
                wikidata_qid="Q101",
                team_slug="yorkshire",
                team_name="Yorkshire",
                team_type="domestic_county",
                country="England",
                competition_slug="county-championship",
                start_year=1990,
            ),
        ]
        loader.apply_infobox_clubs(stints, [])
        self.assertTrue(
            any("DELETE FROM player_seasons" in s and "season_start_year <= 1800" in s for s in cur.executed)
        )
        ins_ps = [s for s in cur.executed if "INSERT INTO player_seasons" in s][0]
        self.assertIn("s.start_year BETWEEN 1801 AND 2027", ins_ps)
        self.assertTrue(any("INSERT INTO teams" in s for s in cur.executed))
        self.assertTrue(any("SET origin_club_id" in s for s in cur.executed))

    def test_m6_t2_apply_infobox_enrichment_preserves_prior_abbreviated_alias_before_update(self) -> None:
        from cricket_scrapers.models import InfoboxEnrichmentRecord

        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        ctx = {
            "Q470774": {
                "person_id": "p-msd",
                "slug": "ms-dhoni-4a8a2e3b",
                "full_name": "MS Dhoni",
                "nationality": "India",
                "national_team_codes": ["IND"],
                "gender": "men",
                "role": "wicketkeeper",
                "has_active_matches": True,
                "batting_hand": "Right-hand bat",
                "bowling_style": None,
            },
        }
        loader.apply_infobox_enrichment(
            [
                InfoboxEnrichmentRecord(
                    wikidata_qid="Q470774",
                    source_url="https://en.wikipedia.org/wiki/MS_Dhoni",
                    full_name="Mahendra Singh Dhoni",
                )
            ],
            qid_context=ctx,
        )
        alias_indices = [i for i, s in enumerate(cur.executed) if "INSERT INTO person_aliases" in s]
        upd_indices = [i for i, s in enumerate(cur.executed) if "UPDATE persons p" in s]
        self.assertTrue(alias_indices and upd_indices)
        # Prior alias insert MUST execute BEFORE UPDATE persons p overwrites p.full_name!
        self.assertLess(alias_indices[0], upd_indices[0])
        self.assertIn("p.full_name", cur.executed[alias_indices[0]])

    def test_m6_t2_u19_gender_lock_and_reconciliation_and_uk_unknown_sql(self) -> None:
        cur = _FakeCursor([], [])
        conn = _FakeConn(cur)
        loader = PostgresLoader("postgresql://unused")
        loader._connect = lambda: conn  # type: ignore[method-assign]

        # 1. _load_resolver_index locks gender on source_id = 'icc_official'
        loader._load_resolver_index(cur)
        idx_sql = cur.executed[0]
        self.assertIn("BOOL_OR(source_id = 'icc_official')", idx_sql)

        # 2. enrich_persons_from_stints reconciles unambiguous icc_official U19 squads
        cur.executed.clear()
        loader.enrich_persons_from_stints(skip_roles=True)
        gender_sql = cur.executed[0]
        self.assertIn("men_u19_stints", gender_sql)
        self.assertIn("women_u19_stints", gender_sql)
        self.assertIn("gt.men_u19_stints > 0 AND gt.women_all_stints = 0 THEN 'men'", gender_sql)
        self.assertIn("gt.women_u19_stints > 0 AND gt.men_all_stints = 0 THEN 'women'", gender_sql)


if __name__ == "__main__":
    unittest.main()

