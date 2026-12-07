#!/usr/bin/env python3
"""
Comprehensive Data Capture & Integrity Audit for The Long Road: Cricket (PostgreSQL 16).
Verifies zero fabricated stats, zero duplicate external IDs, zero pilot-seed collisions
or range-season double-counting, zero domestic mdms/odms duplicate matches, full schema
& 6-MV concurrent refresh parity, and reports complete capture & enrichment visibility.
"""
from __future__ import annotations

import os
import sys


# Verified ground-truth flagship (slug, cricsheet_hex, cricinfo_key) triples
FLAGSHIP_TRUTH: tuple[tuple[str, str, str], ...] = (
    ("virat-kohli", "ba607b88", "253802"),
    ("jasprit-bumrah", "462411b3", "625383"),
    ("rohit-sharma", "740742ef", "34102"),
    ("yashasvi-jaiswal", "6c19c6e5", "1151278"),
    ("shubman-gill", "b4b99816", "1070173"),
    ("pat-cummins", "ded9240e", "489889"),
    ("steve-smith", "30a45b23", "267192"),
    ("glenn-maxwell", "b681e71e", "325026"),
    ("joe-root", "a343262c", "303669"),
    ("ben-stokes", "e087956b", "311158"),
    ("harry-brook", "4ae1755b", "911707"),
    ("kagiso-rabada", "e62dd25d", "550215"),
    ("kane-williamson", "d027ba9f", "277906"),
    ("rachin-ravindra", "ba5e1069", "959767"),
    ("babar-azam", "8a75e999", "348144"),
    ("shaheen-shah-afridi", "45a7e761", "1072470"),
    ("shakib-al-hasan", "7dc35884", "56143"),
    ("ellyse-perry", "be150fc8", "275487"),
    ("meg-lanning", "27e003ce", "329336"),
    ("smriti-mandhana", "5d2eda89", "597806"),
    ("harmanpreet-kaur", "53cd8da6", "372317"),
    ("nat-sciver-brunt", "f3a18a0c", "515905"),
    ("sophie-ecclestone", "cdb82f1c", "878039"),
    ("marizanne-kapp", "63e3b6b3", "351836"),
    ("sophie-devine", "de69af96", "231740"),
    ("hayley-matthews", "d32cf49a", "474308"),
    ("rashid-khan", "5f547c8b", "793463"),
    ("nicholas-pooran", "3241e3fd", "604302"),
    ("andre-russell", "bbd41817", "276298"),
    ("sunil-narine", "9d430b40", "230558"),
    ("sandeep-lamichhane", "b410bd3d", "960361"),
    ("saurabh-netravalkar", "c8a3f688", "398513"),
    ("ali-khan", "b0eaaac6", "927119"),
    ("tim-david", "f1f99156", "892749"),
    ("devon-conway", "df5a6881", "379140"),
    ("eoin-morgan", "d2a6c0e6", "24598"),
    ("jofra-archer", "5574750c", "669855"),
    ("roelof-van-der-merwe", "05c2ca46", "47850"),
    ("gerhard-erasmus", "95a5e066", "519070"),
    ("dipendra-singh-airee", "1747ea18", "794707"),
    ("paul-stirling", "cf494ffe", "303427"),
)

REQUIRED_NEW_TABLES = ("player_career_totals", "venues", "person_aliases")
REQUIRED_NEW_SOURCES = ("wikipedia", "cricketarchive_key", "bcci_key", "pulse_key", "nvplay_key")
REQUIRED_MVS = (
    "mv_player_career_summary",
    "mv_player_format_career",
    "mv_team_alumni",
    "mv_competition_pathways",
    "mv_t20_globetrotters",
    "mv_all_format_players",
)
REQUIRED_PCS_NEW_COLS = (
    "first_class_matches",
    "list_a_matches",
    "domestic_t20_matches",
    "total_matches",
    "birth_city_slug",
    "has_career_archive",
)
REQUIRED_ASSOCIATE_COMPS = (
    "icc-world-cricket-league",
    "icc-cwc-challenge-league",
    "icc-intercontinental-cup",
    "icc-womens-world-cup-qualifier",
    "acc-mens-premier-and-elite-cup",
)


def main() -> int:
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("Set DATABASE_URL before running scripts/audit-data-capture.py", file=sys.stderr)
        return 1

    import psycopg

    failures: list[str] = []

    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        print("=" * 72)
        print("THE LONG ROAD: CRICKET — DATA CAPTURE & INTEGRITY AUDIT")
        print("=" * 72)

        # 1. Core Table & Materialized View Totals
        cur.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM persons) AS persons,
              (SELECT COUNT(*) FROM mv_player_career_summary WHERE is_indexable) AS indexable,
              (SELECT COUNT(*) FROM persons WHERE gender = 'women') AS women,
              (SELECT COUNT(*) FROM persons WHERE birth_date IS NOT NULL) AS with_dob,
              (SELECT COUNT(*) FROM persons WHERE birth_city IS NOT NULL) AS with_birthplace,
              (SELECT COUNT(*) FROM persons WHERE origin_school_id IS NOT NULL) AS with_school,
              (SELECT COUNT(*) FROM persons WHERE origin_club_id IS NOT NULL) AS with_origin_club,
              (SELECT COUNT(*) FROM competitions) AS competitions,
              (SELECT COUNT(*) FROM competition_seasons) AS comp_seasons,
              (SELECT COUNT(*) FROM teams) AS teams,
              (SELECT COUNT(*) FROM player_seasons) AS player_seasons,
              (SELECT COUNT(*) FROM player_honors) AS player_honors,
              (SELECT COUNT(*) FROM mv_t20_globetrotters) AS globetrotters,
              (SELECT COUNT(*) FROM mv_all_format_players WHERE has_all_three_intl) AS all_format,
              (SELECT COUNT(*) FROM mv_all_format_players WHERE is_dual_national) AS dual_nationals,
              (SELECT COUNT(*) FROM mv_competition_pathways) AS competition_pathways,
              (SELECT COUNT(DISTINCT nationality) FROM persons WHERE nationality <> 'Unknown') AS distinct_nations
            """
        )
        cols = [d.name for d in cur.description]
        vals = cur.fetchone()
        totals = dict(zip(cols, vals))
        print("\n[1] Core Database & Materialized View Totals")
        for col, val in zip(cols, vals):
            print(f"  {col:26s}: {val:,}")

        # 1b. Biographical, Style, Domestic & Archive Visibility
        cur.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM persons WHERE batting_hand IS NOT NULL) AS with_batting_hand,
              (SELECT COUNT(*) FROM persons WHERE bowling_style IS NOT NULL) AS with_bowling_style,
              (SELECT COUNT(*) FROM persons WHERE birth_region IS NOT NULL) AS with_birth_region,
              (SELECT COUNT(*) FROM persons WHERE nationality = 'Unknown') AS unknown_nationality,
              (SELECT COUNT(*) FROM persons WHERE nationality = 'United Kingdom') AS uk_nationality_split,
              (SELECT COUNT(*) FROM mv_player_career_summary
               WHERE is_indexable AND test_matches = 0 AND odi_matches = 0
                 AND t20i_matches = 0 AND franchise_t20_matches = 0) AS domestic_only_players,
              (SELECT COUNT(*) FROM mv_player_career_summary
               WHERE is_indexable AND test_matches = 0 AND odi_matches = 0
                 AND t20i_matches = 0 AND franchise_t20_matches = 0 AND total_matches > 0) AS domestic_only_with_matches,
              (SELECT COUNT(*) FROM player_career_totals) AS career_archive_rows,
              (SELECT COUNT(*) FROM mv_player_career_summary WHERE has_career_archive) AS players_with_archive,
              (SELECT COUNT(*) FROM venues) AS venues,
              (SELECT COUNT(*) FROM person_aliases) AS person_aliases,
              (SELECT COUNT(*) FROM entity_resolution_queue WHERE status = 'pending') AS erq_pending,
              (SELECT COUNT(*) FROM mv_player_format_career) AS mv_format_career_rows
            """
        )
        b_cols = [d.name for d in cur.description]
        b_vals = cur.fetchone()
        bio_stats = dict(zip(b_cols, b_vals))
        total_persons = max(totals["persons"], 1)
        print("\n[1b] Biographical, Style, Domestic & Archive Visibility")
        for col, val in zip(b_cols, b_vals):
            if col == "unknown_nationality":
                pct = 100.0 * val / total_persons
                print(f"  {col:26s}: {val:,} ({pct:.1f}%)")
            else:
                print(f"  {col:26s}: {val:,}")

        cur.execute("SELECT role, COUNT(*) FROM persons GROUP BY 1 ORDER BY 2 DESC")
        print("  role_distribution:")
        for role_name, rcnt in cur.fetchall():
            pct = 100.0 * rcnt / total_persons
            print(f"    {role_name:24s}: {rcnt:,} ({pct:.1f}%)")

        # 2. External IDs Breakdown
        print("\n[2] External Identity Backbone (person_external_ids)")
        cur.execute("SELECT source_id, COUNT(*) FROM person_external_ids GROUP BY 1 ORDER BY 2 DESC")
        ext_counts: dict[str, int] = {}
        for src, cnt in cur.fetchall():
            ext_counts[src] = cnt
            print(f"  {src:26s}: {cnt:,}")

        # 3. Competition-Season Coverage Status Guardrail
        print("\n[3] Competition-Season Coverage Status Breakdown")
        cur.execute(
            """
            SELECT coverage_status, COUNT(*) AS seasons, COALESCE(SUM(matches_tracked), 0) AS matches
            FROM competition_seasons
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        coverage_map: dict[str, tuple[int, int]] = {}
        for status, seasons, matches in cur.fetchall():
            coverage_map[status] = (seasons, matches)
            print(f"  {status:26s}: {seasons:,} seasons ({matches:,} matches tracked)")

        # 4. Player-Seasons by Format
        print("\n[4] Verified Player-Seasons by Format")
        cur.execute(
            """
            SELECT format, COUNT(*) AS stints, COUNT(DISTINCT person_id) AS unique_players,
                   COALESCE(SUM(matches), 0) AS total_matches
            FROM player_seasons
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        for fmt, stints, uniq, msum in cur.fetchall():
            print(f"  {fmt:26s}: {stints:,} stints | {uniq:,} players | {msum:,} player-matches")

        # 5. Player Honors Breakdown
        print("\n[5] Verified Player Honors Breakdown")
        cur.execute("SELECT honor_type, COUNT(*) FROM player_honors GROUP BY 1 ORDER BY 2 DESC")
        honor_counts: dict[str, int] = {}
        for htype, cnt in cur.fetchall():
            honor_counts[htype] = cnt
            print(f"  {htype:26s}: {cnt:,}")

        # 6. Teams Breakdown by Type
        print("\n[6] Teams, Franchises, Grade Clubs & Schools by Type")
        cur.execute("SELECT team_type, COUNT(*) FROM teams GROUP BY 1 ORDER BY 2 DESC")
        for ttype, cnt in cur.fetchall():
            print(f"  {ttype:26s}: {cnt:,}")

        # 7. U19 World Cup Cohort Coverage
        print("\n[7] ICC U19 World Cup Cohorts Captured (Men's & Women's)")
        cur.execute(
            """
            SELECT c.short_name, ps.season_label, COUNT(DISTINCT ps.person_id) AS players,
                   COUNT(DISTINCT ps.person_id) FILTER (WHERE pcs.test_matches > 0) AS test_caps,
                   COUNT(DISTINCT ps.person_id) FILTER (WHERE pcs.odi_matches > 0 OR pcs.t20i_matches > 0) AS white_ball_intl
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            JOIN mv_player_career_summary pcs ON pcs.person_id = ps.person_id
            WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
            GROUP BY 1, 2
            ORDER BY 1, 2 DESC
            """
        )
        for short_name, season, players, test_caps, wb in cur.fetchall():
            print(f"  {short_name:8s} {season:6s}: {players:3d} matched players | {test_caps:2d} Test caps | {wb:3d} ODI/T20I caps")

        # 8. Top Feeder Schools & Grade Clubs
        print("\n[8] Top Feeder Schools & Universities (origin_school_id)")
        cur.execute(
            """
            SELECT t.name, t.country, COUNT(p.id) AS alumni,
                   COUNT(p.id) FILTER (WHERE pcs.test_matches > 0) AS test_caps
            FROM persons p
            JOIN teams t ON t.id = p.origin_school_id
            JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
            GROUP BY 1, 2
            ORDER BY 3 DESC, 4 DESC
            LIMIT 12
            """
        )
        for name, country, alumni, tests in cur.fetchall():
            print(f"  {name:42s} ({country:14s}): {alumni:3d} alumni ({tests:2d} Test caps)")

        # 9. Guardrail, Collision, Double-Counting, Domestic Dedup & Schema Parity Checks
        print("\n[9] Guardrail, Homonym, Collision, Dedup & Schema Parity Checks")

        # 9.1 Zero negative stats (player_seasons & player_career_totals)
        cur.execute(
            """
            SELECT COUNT(*) FROM player_seasons
            WHERE matches < 0 OR runs < 0 OR wickets < 0 OR catches < 0 OR stumpings < 0
            """
        )
        neg_ps = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM player_career_totals
            WHERE matches < 0 OR runs < 0 OR wickets < 0
            """
        )
        neg_pct = cur.fetchone()[0]
        print(f"  Negative stat rows (ps / pct)  : {neg_ps} / {neg_pct} (MUST BE 0 / 0)")
        if neg_ps != 0:
            failures.append(f"Found {neg_ps} negative stat rows in player_seasons")
        if neg_pct != 0:
            failures.append(f"Found {neg_pct} negative stat rows in player_career_totals")

        # 9.2 Zero duplicate external IDs
        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT source_id, external_id FROM person_external_ids
              GROUP BY 1, 2 HAVING COUNT(*) > 1
            ) dup
            """
        )
        dup_ext = cur.fetchone()[0]
        print(f"  Duplicate external_id mappings : {dup_ext} (MUST BE 0)")
        if dup_ext != 0:
            failures.append(f"Found {dup_ext} duplicate external_id mappings")

        # 9.3 Zero wrong-person pilot-seed hex collisions
        cur.execute(
            """
            SELECT COUNT(*)
            FROM person_external_ids pei
            JOIN persons p ON p.id = pei.person_id
            WHERE pei.source_id = 'cricsheet'
              AND (
                (p.slug = 'yashasvi-jaiswal' AND pei.external_id = '30a45b23')
                OR (p.slug = 'glenn-maxwell' AND pei.external_id = 'a089f93f')
                OR (p.slug = 'meg-lanning' AND pei.external_id = '5b8c830e')
                OR (p.slug = 'steve-smith' AND pei.external_id = '30a45b24')
              )
            """
        )
        bad_hex_collisions = cur.fetchone()[0]
        print(f"  Wrong-person hex collisions    : {bad_hex_collisions} (MUST BE 0)")
        if bad_hex_collisions != 0:
            failures.append(f"Detected {bad_hex_collisions} wrong-person pilot-seed hex collisions")

        # Verify restored collision victims Mohammad Abbas & Krunal Pandya
        for expected_slug, expected_hex, expected_gender in (
            ("mohammad-abbas-a089f93f", "a089f93f", "men"),
            ("kh-pandya-5b8c830e", "5b8c830e", "men"),
            ("meg-lanning", "27e003ce", "women"),
        ):
            cur.execute(
                """
                SELECT p.slug, p.gender, pei.external_id
                FROM persons p
                LEFT JOIN person_external_ids pei ON pei.person_id = p.id AND pei.source_id = 'cricsheet'
                WHERE p.slug = %s
                """,
                (expected_slug,),
            )
            row = cur.fetchone()
            if not row or row[1] != expected_gender or row[2] != expected_hex:
                failures.append(
                    f"Collision-victim check failed for {expected_slug}: got {row}, "
                    f"expected gender={expected_gender}, cricsheet={expected_hex}"
                )

        # 9.4 Zero duplicate flagship persons (all 41 verified + 0 shadow hex duplicates)
        flagship_ok = 0
        flagship_hexes = [h for _, h, _ in FLAGSHIP_TRUTH]
        for slug, expected_hex, expected_ci in FLAGSHIP_TRUTH:
            cur.execute(
                """
                SELECT
                  p.id,
                  (SELECT external_id FROM person_external_ids WHERE person_id = p.id AND source_id = 'cricsheet' LIMIT 1),
                  ARRAY(SELECT external_id FROM person_external_ids WHERE person_id = p.id AND source_id = 'cricinfo_key' ORDER BY external_id)
                FROM persons p
                WHERE p.slug = %s
                """,
                (slug,),
            )
            rows = cur.fetchall()
            if len(rows) != 1:
                failures.append(f"Flagship slug {slug!r} found {len(rows)} times (expected 1)")
                continue
            _, got_hex, got_ci_list = rows[0]
            if got_hex != expected_hex or expected_ci not in (got_ci_list or []):
                failures.append(
                    f"Flagship {slug!r} ID mismatch: got cricsheet={got_hex!r}, cricinfo_key={got_ci_list!r}; "
                    f"expected cricsheet={expected_hex!r}, cricinfo_key contains {expected_ci!r}"
                )
            else:
                flagship_ok += 1

        cur.execute(
            """
            SELECT p.slug, pei.external_id
            FROM persons p
            JOIN person_external_ids pei ON pei.person_id = p.id AND pei.source_id = 'cricsheet'
            WHERE pei.external_id = ANY(%s)
              AND p.slug ~ '-[0-9a-f]{8}$'
            """,
            (flagship_hexes,),
        )
        shadow_dups = cur.fetchall()
        cur.execute(
            """
            SELECT COUNT(*)
            FROM persons p
            WHERE p.slug !~ '-[0-9a-f]{8}$'
              AND p.slug <> 'unverified-stub-cricketer'
              AND NOT EXISTS (
                SELECT 1 FROM person_external_ids e
                WHERE e.person_id = p.id AND e.source_id = 'cricinfo_key'
              )
            """
        )
        unbacked_curated = cur.fetchone()[0]
        print(f"  Verified flagship identities   : {flagship_ok}/{len(FLAGSHIP_TRUTH)} (shadow hex dups: {len(shadow_dups)}, unbacked curated: {unbacked_curated})")
        if shadow_dups:
            failures.append(f"Found {len(shadow_dups)} shadow hex-suffixed duplicate flagship rows: {shadow_dups[:5]}")
        if unbacked_curated != 0:
            failures.append(f"Found {unbacked_curated} curated non-stub persons lacking cricinfo_key")

        # 9.5 Zero overlapping pilot-seed hyphenated range seasons
        cur.execute("SELECT COUNT(*) FROM competition_seasons WHERE season_label ~ '^[0-9]{4}-[0-9]{2}$'")
        hyphen_global = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM competition_seasons cs
            WHERE cs.season_label ~ '^[0-9]{4}-[0-9]{2,4}$'
              AND EXISTS (
                SELECT 1 FROM competition_seasons cs2
                WHERE cs2.competition_id = cs.competition_id
                  AND cs2.source_id = 'cricsheet'
                  AND cs2.coverage_status = 'full_stats'
              )
            """
        )
        hyphen_overlap = cur.fetchone()[0]
        print(f"  Hyphenated pilot seasons       : {hyphen_global} global / {hyphen_overlap} overlapping Cricsheet (MUST BE 0 / 0)")
        if hyphen_global != 0:
            failures.append(f"Found {hyphen_global} hyphenated YYYY-YY competition_seasons globally")
        if hyphen_overlap != 0:
            failures.append(f"Found {hyphen_overlap} hyphenated range seasons overlapping full_stats Cricsheet competitions")

        # 9.6 Zero double-counted legend totals & stub preservation
        legend_bounds = [
            ("virat-kohli", "test_matches", 100, 130),
            ("virat-kohli", "odi_matches", 200, 350),
            ("joe-root", "test_matches", 130, 170),
            ("joe-root", "odi_matches", 100, 230),
            ("yashasvi-jaiswal", "test_matches", 10, 40),
            ("kane-williamson", "test_matches", 90, 130),
            ("rohit-sharma", "test_matches", 50, 85),
            ("rohit-sharma", "odi_matches", 150, 320),
            ("pat-cummins", "test_matches", 60, 100),
            ("babar-azam", "test_matches", 50, 90),
            ("jasprit-bumrah", "test_matches", 40, 80),
            ("rashid-khan", "franchise_t20_matches", 200, 500),
        ]
        for slug, col, lo, hi in legend_bounds:
            cur.execute(f"SELECT {col} FROM mv_player_career_summary WHERE slug = %s", (slug,))
            r = cur.fetchone()
            if not r or not (lo <= r[0] <= hi):
                failures.append(
                    f"Legend stat bound failed for {slug}.{col}: got {r[0] if r else None}, expected [{lo}, {hi}]"
                )

        # Pat Cummins MLC 2024 single real team stint check
        cur.execute(
            """
            SELECT t.slug
            FROM player_seasons ps
            JOIN persons p ON p.id = ps.person_id
            JOIN competitions c ON c.id = ps.competition_id
            JOIN teams t ON t.id = ps.team_id
            WHERE p.slug = 'pat-cummins'
              AND c.slug = 'major-league-cricket'
              AND ps.season_label = '2024'
            """
        )
        cummins_mlc = [r[0] for r in cur.fetchall()]
        if cummins_mlc != ["san-francisco-unicorns"]:
            failures.append(f"Pat Cummins MLC 2024 teams = {cummins_mlc}, expected ['san-francisco-unicorns']")

        # Stub fixture preserved
        cur.execute(
            """
            SELECT is_indexable, evidence_tier, total_stints
            FROM mv_player_career_summary
            WHERE slug = 'unverified-stub-cricketer'
            """
        )
        stub_row = cur.fetchone()
        print(f"  Stub fixture state             : {stub_row} (expected (False, 'D', 0))")
        if stub_row != (False, "D", 0):
            failures.append(f"unverified-stub-cricketer corrupted: got {stub_row}, expected (False, 'D', 0)")

        # 9.7 Zero duplicate mdms/odms domestic matches & clean Associate competitions
        cur.execute(
            """
            SELECT slug FROM competitions
            WHERE slug IN ('list-a-a-team-and-tour-matches', 'womens-list-a-and-tour-matches')
            """
        )
        legacy_polluted = [r[0] for r in cur.fetchall()]
        if legacy_polluted:
            failures.append(f"Legacy polluted composite competitions still present: {legacy_polluted}")

        cur.execute(
            """
            SELECT COALESCE(SUM(cs.matches_tracked), 0)
            FROM competition_seasons cs
            JOIN competitions c ON c.id = cs.competition_id
            WHERE c.slug = 'first-class-a-team-and-tour-matches'
            """
        )
        fc_tour_matches = cur.fetchone()[0]
        if fc_tour_matches != 0:
            failures.append(f"first-class-a-team-and-tour-matches has {fc_tour_matches} matches_tracked (expected 0)")

        for comp_slug in REQUIRED_ASSOCIATE_COMPS:
            cur.execute(
                """
                SELECT COALESCE(SUM(cs.matches_tracked), 0)
                FROM competitions c
                JOIN competition_seasons cs ON cs.competition_id = c.id
                WHERE c.slug = %s
                """,
                (comp_slug,),
            )
            mcnt = cur.fetchone()[0]
            if mcnt <= 0:
                failures.append(f"Clean Associate competition {comp_slug!r} missing or has 0 matches_tracked")

        full_stats_matches = coverage_map.get("full_stats", (0, 0))[1]
        print(f"  Full-stats matches tracked     : {full_stats_matches:,} (MUST BE <= 25,000)")
        if full_stats_matches > 25000:
            failures.append(f"Total full_stats matches_tracked = {full_stats_matches:,} exceeds 25,000 duplicate cap")

        # Hard check: ZERO empty or 0-match full_stats competition_seasons
        cur.execute(
            """
            SELECT c.slug, cs.season_label, cs.matches_tracked,
                   (SELECT COUNT(*) FROM player_seasons ps WHERE ps.competition_season_id = cs.id) AS ps_rows
            FROM competition_seasons cs
            JOIN competitions c ON c.id = cs.competition_id
            WHERE cs.coverage_status = 'full_stats'
              AND (
                cs.matches_tracked <= 0
                OR NOT EXISTS (
                  SELECT 1 FROM player_seasons ps WHERE ps.competition_season_id = cs.id
                )
              )
            ORDER BY c.slug, cs.season_label
            """
        )
        empty_full_stats = cur.fetchall()
        print(f"  Empty/0-match full_stats rows  : {len(empty_full_stats)} (MUST BE 0)")
        if empty_full_stats:
            failures.append(
                f"Found {len(empty_full_stats)} full_stats competition_seasons with matches_tracked <= 0 or 0 player_seasons: "
                f"{[(r[0], r[1], r[2], r[3]) for r in empty_full_stats[:10]]}"
            )

        # Hard check: ZERO stale pilot-seed / non-zip source_url on cricsheet full_stats competition_seasons
        cur.execute(
            """
            SELECT c.slug, cs.season_label, cs.source_url
            FROM competition_seasons cs
            JOIN competitions c ON c.id = cs.competition_id
            WHERE cs.coverage_status = 'full_stats'
              AND cs.source_id = 'cricsheet'
              AND (cs.source_url IS NULL OR cs.source_url NOT LIKE '%.zip')
            ORDER BY c.slug, cs.season_label
            """
        )
        non_zip_full_stats = cur.fetchall()
        print(f"  Non-zip cricsheet full_stats   : {len(non_zip_full_stats)} (MUST BE 0)")
        if non_zip_full_stats:
            failures.append(
                f"Found {len(non_zip_full_stats)} cricsheet full_stats competition_seasons with NULL or non-.zip source_url: "
                f"{[(r[0], r[1], r[2]) for r in non_zip_full_stats[:10]]}"
            )

        cur.execute("SELECT first_class_matches FROM mv_player_career_summary WHERE slug = 'ja-simpson-f05fe9b1'")
        simpson_row = cur.fetchone()
        if not simpson_row or not (100 <= simpson_row[0] <= 200):
            failures.append(f"John Simpson first_class_matches = {simpson_row}, expected [100, 200]")

        cur.execute("SELECT list_a_matches FROM mv_player_career_summary WHERE slug = 'ka-levick-8f30d191'")
        levick_row = cur.fetchone()
        if not levick_row or not (50 <= levick_row[0] <= 100):
            failures.append(f"Katie Levick list_a_matches = {levick_row}, expected [50, 100]")

        # 9.8 Schema & 6-MV parity checks
        for tbl in REQUIRED_NEW_TABLES:
            cur.execute("SELECT to_regclass(%s)", (f"public.{tbl}",))
            if cur.fetchone()[0] is None:
                failures.append(f"Required table public.{tbl} is missing")

        cur.execute("SELECT id FROM sources WHERE id = ANY(%s)", (list(REQUIRED_NEW_SOURCES),))
        found_sources = {r[0] for r in cur.fetchall()}
        missing_sources = set(REQUIRED_NEW_SOURCES) - found_sources
        if missing_sources:
            failures.append(f"Missing required sources rows: {sorted(missing_sources)}")

        cur.execute("SELECT COUNT(*) FROM mv_player_career_summary")
        mv_pcs_cnt = cur.fetchone()[0]
        if mv_pcs_cnt != totals["persons"]:
            failures.append(f"mv_player_career_summary count ({mv_pcs_cnt}) != persons count ({totals['persons']})")

        cur.execute("SELECT COUNT(*) FROM (SELECT DISTINCT person_id, format FROM player_seasons) t")
        expected_pfc = cur.fetchone()[0]
        mv_pfc_cnt = bio_stats["mv_format_career_rows"]
        if mv_pfc_cnt <= 0 or mv_pfc_cnt != expected_pfc:
            failures.append(
                f"mv_player_format_career count ({mv_pfc_cnt}) != distinct (person_id, format) in player_seasons ({expected_pfc})"
            )

        cur.execute(
            """
            SELECT a.attname
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = 'mv_player_career_summary'
              AND a.attnum > 0 AND NOT a.attisdropped
            """
        )
        pcs_cols = {r[0] for r in cur.fetchall()}
        missing_pcs_cols = set(REQUIRED_PCS_NEW_COLS) - pcs_cols
        if missing_pcs_cols:
            failures.append(f"mv_player_career_summary missing required columns: {sorted(missing_pcs_cols)}")

        for mv_name in REQUIRED_MVS:
            cur.execute(
                """
                SELECT COUNT(*)
                FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = %s AND indexdef ILIKE 'CREATE UNIQUE INDEX%%'
                """,
                (mv_name,),
            )
            if cur.fetchone()[0] < 1:
                failures.append(f"Materialized view {mv_name} lacks a UNIQUE index required for CONCURRENTLY refresh")

        cur.execute("SELECT pg_get_functiondef('refresh_cricket_materialized_views()'::regprocedure)")
        fn_def = cur.fetchone()[0]
        for mv_name in REQUIRED_MVS:
            expected_stmt = f"REFRESH MATERIALIZED VIEW CONCURRENTLY {mv_name}"
            if expected_stmt.lower() not in fn_def.lower():
                failures.append(f"refresh_cricket_materialized_views() missing '{expected_stmt}'")

        # 9.9 M2 advanced_stats JSONB coverage, schema invariants & The Hundred 5-ball sets
        cur.execute(
            """
            SELECT
              COUNT(*) AS total_cs_full,
              COUNT(*) FILTER (WHERE ps.advanced_stats <> '{}'::jsonb) AS nonempty_adv,
              COUNT(*) FILTER (
                WHERE (COALESCE(ps.innings_batted, 0) > 0 OR COALESCE(ps.overs_bowled, 0) > 0
                       OR COALESCE(ps.catches, 0) > 0 OR COALESCE(ps.stumpings, 0) > 0)
                  AND ps.advanced_stats = '{}'::jsonb
              ) AS active_missing_adv
            FROM player_seasons ps
            JOIN competition_seasons cs ON cs.id = ps.competition_season_id
            WHERE ps.source_id = 'cricsheet'
              AND cs.coverage_status = 'full_stats'
            """
        )
        total_cs_full, nonempty_adv, active_missing_adv = cur.fetchone()
        adv_pct = (100.0 * nonempty_adv / total_cs_full) if total_cs_full else 0.0
        print(
            f"  Cricsheet advanced_stats cov   : {nonempty_adv:,}/{total_cs_full:,} "
            f"({adv_pct:.2f}%, active missing: {active_missing_adv})"
        )
        if total_cs_full == 0 or adv_pct < 99.0:
            failures.append(f"Cricsheet full_stats advanced_stats coverage {adv_pct:.2f}% < 99.0%")
        if active_missing_adv != 0:
            failures.append(f"Found {active_missing_adv} active Cricsheet full_stats stints missing advanced_stats")

        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons
            WHERE advanced_stats <> '{}'::jsonb
              AND (
                NOT (advanced_stats ?& ARRAY[
                  'balls_faced','not_outs','fours','sixes','ducks','dot_balls_faced',
                  'dismissals','innings_bowled','balls_bowled','runs_conceded','maidens',
                  'four_wickets','ten_wickets','best_bowling','bowling_strike_rate',
                  'wides','noballs','balls_per_over','run_outs','player_of_match'
                ])
                OR NOT ((advanced_stats->'dismissals') ?& ARRAY[
                  'bowled','lbw','caught','caught_and_bowled','stumped','run_out','other'
                ])
                OR (advanced_stats->>'balls_faced')::int < 0
                OR (advanced_stats->>'not_outs')::int < 0
                OR (advanced_stats->>'balls_bowled')::int < 0
                OR (advanced_stats->>'runs_conceded')::int < 0
                OR COALESCE(innings_batted, 0) <> (
                  (advanced_stats->>'not_outs')::int
                  + (advanced_stats->'dismissals'->>'bowled')::int
                  + (advanced_stats->'dismissals'->>'lbw')::int
                  + (advanced_stats->'dismissals'->>'caught')::int
                  + (advanced_stats->'dismissals'->>'caught_and_bowled')::int
                  + (advanced_stats->'dismissals'->>'stumped')::int
                  + (advanced_stats->'dismissals'->>'run_out')::int
                  + (advanced_stats->'dismissals'->>'other')::int
                )
              )
            """
        )
        bad_adv_schema = cur.fetchone()[0]
        print(f"  Invalid advanced_stats rows    : {bad_adv_schema} (MUST BE 0)")
        if bad_adv_schema != 0:
            failures.append(f"Found {bad_adv_schema} player_seasons rows violating advanced_stats schema/invariants")

        cur.execute(
            """
            SELECT
              COUNT(*) FILTER (WHERE (ps.advanced_stats->>'balls_per_over')::int = 5) AS five_ball_rows,
              COUNT(*) FILTER (WHERE COALESCE((ps.advanced_stats->>'balls_per_over')::int, 0) <> 5) AS bad_hundred_bpo
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            WHERE c.slug IN ('the-hundred', 'the-hundred-women')
              AND ps.source_id = 'cricsheet'
            """
        )
        five_ball_rows, bad_hundred_bpo = cur.fetchone()
        print(f"  The Hundred 5-ball set rows    : {five_ball_rows:,} (non-5 rows: {bad_hundred_bpo}, MUST BE 0)")
        if five_ball_rows <= 0 or bad_hundred_bpo != 0:
            failures.append(
                f"The Hundred 5-ball set check failed: five_ball_rows={five_ball_rows}, bad_hundred_bpo={bad_hundred_bpo}"
            )

        # 9.10 M2 Register Cross-Keys (people.csv), person_aliases (names.csv) & venues (venues.csv)
        print(
            f"  Register keys/aliases/venues   : ca={ext_counts.get('cricketarchive_key', 0):,} "
            f"pulse={ext_counts.get('pulse_key', 0):,} bcci={ext_counts.get('bcci_key', 0):,} "
            f"nvplay={ext_counts.get('nvplay_key', 0):,} aliases={bio_stats['person_aliases']:,} "
            f"venues={bio_stats['venues']:,}"
        )
        if bio_stats["venues"] <= 500:
            failures.append(f"venues count ({bio_stats['venues']}) must be > 500")
        if bio_stats["person_aliases"] <= 7000:
            failures.append(f"person_aliases count ({bio_stats['person_aliases']}) must be > 7000")
        for src_key, min_req in (
            ("cricketarchive_key", 4000),
            ("pulse_key", 1500),
            ("bcci_key", 1000),
            ("nvplay_key", 1000),
        ):
            got_cnt = ext_counts.get(src_key, 0)
            if got_cnt <= min_req:
                failures.append(f"person_external_ids[{src_key!r}] = {got_cnt} (expected > {min_req})")

        # 9.11 M2 caught and bowled bowler-catch spot checks (IPL official non-sub ground truth)
        cb_checks = [
            ("sunil-narine", "9d430b40", 39),
            ("dj-bravo", "87e562a9", 80),
            ("ra-jadeja", "fe93fd9d", 110),
        ]
        cb_summary: list[str] = []
        for label, hex_id, min_catches in cb_checks:
            cur.execute(
                """
                SELECT COALESCE(SUM(ps.catches), 0)
                FROM player_seasons ps
                JOIN person_external_ids pei ON pei.person_id = ps.person_id AND pei.source_id = 'cricsheet'
                JOIN competitions c ON c.id = ps.competition_id
                WHERE pei.external_id = %s
                  AND c.slug = 'indian-premier-league'
                """,
                (hex_id,),
            )
            c_tot = cur.fetchone()[0]
            cb_summary.append(f"{label}={c_tot}(>={min_catches})")
            if c_tot < min_catches:
                failures.append(f"IPL catches for {label} ({hex_id}) = {c_tot}, expected >= {min_catches} (c&b fix)")
        print(f"  IPL c&b catch spot-checks      : {', '.join(cb_summary)}")

        # 9.12 M2 mv_player_format_career exact matched-pair parity against advanced_stats
        cur.execute(
            """
            WITH exact_calc AS (
              SELECT
                ps.person_id,
                ps.format,
                BOOL_AND(ps.advanced_stats <> '{}'::jsonb) AS all_adv,
                SUM(CASE WHEN ps.innings_batted IS NOT NULL THEN COALESCE(ps.runs, 0) ELSE 0 END) AS bat_runs,
                SUM(CASE WHEN ps.innings_batted IS NOT NULL
                    THEN GREATEST(ps.innings_batted - (ps.advanced_stats->>'not_outs')::int, 0)
                    ELSE 0 END) AS bat_outs,
                SUM(CASE WHEN (ps.advanced_stats->>'balls_faced')::int > 0 THEN COALESCE(ps.runs, 0) ELSE 0 END) AS sr_runs,
                SUM(CASE WHEN (ps.advanced_stats->>'balls_faced')::int > 0 THEN (ps.advanced_stats->>'balls_faced')::int ELSE 0 END) AS sr_balls,
                SUM(CASE WHEN ps.wickets IS NOT NULL THEN (ps.advanced_stats->>'runs_conceded')::int ELSE 0 END) AS bavg_runs,
                SUM(CASE WHEN ps.wickets IS NOT NULL THEN ps.wickets ELSE 0 END) AS bavg_wkts,
                SUM(CASE WHEN (ps.advanced_stats->>'balls_bowled')::bigint > 0 THEN (ps.advanced_stats->>'runs_conceded')::int ELSE 0 END) AS econ_runs,
                SUM(CASE WHEN (ps.advanced_stats->>'balls_bowled')::bigint > 0 THEN (ps.advanced_stats->>'balls_bowled')::bigint ELSE 0 END) AS econ_balls
              FROM player_seasons ps
              GROUP BY ps.person_id, ps.format
            ),
            expected AS (
              SELECT
                person_id,
                format,
                CASE WHEN bat_outs > 0 THEN ROUND(bat_runs::numeric / bat_outs, 2) ELSE NULL END AS exp_bavg,
                CASE WHEN sr_balls > 0 THEN ROUND(sr_runs::numeric * 100.0 / sr_balls, 2) ELSE NULL END AS exp_sr,
                CASE WHEN bavg_wkts > 0 THEN ROUND(bavg_runs::numeric / bavg_wkts, 2) ELSE NULL END AS exp_bowl_avg,
                CASE WHEN econ_balls > 0 THEN ROUND(econ_runs::numeric * 6.0 / econ_balls, 2) ELSE NULL END AS exp_econ
              FROM exact_calc
              WHERE all_adv
            )
            SELECT COUNT(*)
            FROM expected e
            JOIN mv_player_format_career mv ON mv.person_id = e.person_id AND mv.format = e.format
            WHERE (e.exp_bavg IS DISTINCT FROM mv.batting_avg AND (e.exp_bavg IS NULL OR mv.batting_avg IS NULL OR ABS(e.exp_bavg - mv.batting_avg) > 0.01))
               OR (e.exp_sr IS DISTINCT FROM mv.strike_rate AND (e.exp_sr IS NULL OR mv.strike_rate IS NULL OR ABS(e.exp_sr - mv.strike_rate) > 0.01))
               OR (e.exp_bowl_avg IS DISTINCT FROM mv.bowling_avg AND (e.exp_bowl_avg IS NULL OR mv.bowling_avg IS NULL OR ABS(e.exp_bowl_avg - mv.bowling_avg) > 0.01))
               OR (e.exp_econ IS DISTINCT FROM mv.economy AND (e.exp_econ IS NULL OR mv.economy IS NULL OR ABS(e.exp_econ - mv.economy) > 0.01))
            """
        )
        pfc_parity_diffs = cur.fetchone()[0]
        print(f"  mv_player_format_career diffs  : {pfc_parity_diffs} (MUST BE 0)")
        if pfc_parity_diffs != 0:
            failures.append(f"Found {pfc_parity_diffs} rows in mv_player_format_career diverging > 0.01 from advanced_stats")

        for slug, fmts, req_cols in (
            ("virat-kohli", ("test", "odi", "t20i", "franchise_t20"), ("batting_avg", "strike_rate")),
            ("jasprit-bumrah", ("test", "odi", "t20i", "franchise_t20"), ("bowling_avg", "economy")),
        ):
            for fmt in fmts:
                cur.execute(
                    f"""
                    SELECT mv.{req_cols[0]}, mv.{req_cols[1]}
                    FROM mv_player_format_career mv
                    JOIN persons p ON p.id = mv.person_id
                    WHERE p.slug = %s AND mv.format = %s
                    """,
                    (slug, fmt),
                )
                prow = cur.fetchone()
                if not prow or prow[0] is None or prow[1] is None:
                    failures.append(f"mv_player_format_career missing {req_cols} for {slug}/{fmt}: got {prow}")

        # 9.13 M2 Majority-Gender Heuristic Verification
        for slug, expected_gender in (
            ("hassan-nawaz-26a8b2fe", "men"),
            ("meg-lanning", "women"),
            ("m-raj-ec2269dc", "women"),
        ):
            cur.execute("SELECT gender FROM persons WHERE slug = %s", (slug,))
            grow = cur.fetchone()
            if not grow or grow[0] != expected_gender:
                failures.append(f"Gender check failed for {slug}: got {grow}, expected {expected_gender!r}")

        cur.execute(
            """
            WITH gt AS (
              SELECT
                ps.person_id,
                COALESCE(SUM(ps.matches) FILTER (WHERE c.gender = 'men'), 0) AS men_matches,
                COALESCE(SUM(ps.matches) FILTER (WHERE c.gender = 'women'), 0) AS women_matches
              FROM player_seasons ps
              JOIN competitions c ON c.id = ps.competition_id
              GROUP BY ps.person_id
            )
            SELECT COUNT(*)
            FROM persons p
            JOIN gt ON gt.person_id = p.id
            WHERE p.slug ~ '-[0-9a-f]{8}$'
              AND (
                (gt.women_matches > gt.men_matches AND p.gender = 'men')
                OR (gt.men_matches > gt.women_matches AND p.gender = 'women')
              )
            """
        )
        gender_mismatches = cur.fetchone()[0]
        print(f"  Majority-gender mismatches     : {gender_mismatches} (MUST BE 0)")
        if gender_mismatches != 0:
            failures.append(f"Found {gender_mismatches} hex-suffixed players violating match-weighted majority gender")

        # 9.14 M2 Expanded cricsheet_honors Count & Zero-Fabrication Sanity Checks
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_honors
            WHERE source_id = 'cricsheet'
              AND honor_type IN ('world_cup_winner', 'ipl_title', 'wpl_title', 'franchise_title', 'domestic_title')
            """
        )
        cs_champ_honors = cur.fetchone()[0]
        cur.execute(
            """
            SELECT
              COUNT(*) FILTER (WHERE title LIKE 'ICC World Test Championship Winner (%') AS wtc_cnt,
              COUNT(*) FILTER (WHERE title LIKE 'ICC Champions Trophy Winner (%') AS ct_cnt
            FROM player_honors
            WHERE source_id = 'cricsheet' AND honor_type = 'world_cup_winner'
            """
        )
        wtc_cnt, ct_cnt = cur.fetchone()
        ft_cnt = honor_counts.get("franchise_title", 0)
        dt_cnt = honor_counts.get("domestic_title", 0)
        print(
            f"  Cricsheet championship honors  : {cs_champ_honors:,} "
            f"(WTC={wtc_cnt}, CT={ct_cnt}, franchise={ft_cnt:,}, domestic={dt_cnt:,})"
        )
        if cs_champ_honors < 2500:
            failures.append(f"Cricsheet championship honors ({cs_champ_honors}) < 2500")
        if wtc_cnt < 33:
            failures.append(f"WTC Final honors ({wtc_cnt}) < 33")
        if ct_cnt < 66:
            failures.append(f"ICC Champions Trophy honors ({ct_cnt}) < 66")
        if ft_cnt < 1000:
            failures.append(f"franchise_title honors ({ft_cnt}) < 1000")
        if dt_cnt < 900:
            failures.append(f"domestic_title honors ({dt_cnt}) < 900")

        forbidden_titles = (
            "ICC Women’s Cricket World Cup Winner (2009)",
            "WBBL Champion (2015/16)",
            "Metro Bank One-Day Cup Champion (2022)",
            "Sheffield Shield Champion (2016/17)",
            "Sheffield Shield Champion (2021/22)",
            "Bob Willis Trophy Champion (2020)",
            "Super Smash (Men’s) Champion (2023/24)",
            "ILT20 Champion (2026/27)",
            "Sheffield Shield Champion (2026/27)",
        )
        for bad_title in forbidden_titles:
            cur.execute(
                "SELECT COUNT(*) FROM player_honors WHERE source_id = 'cricsheet' AND title = %s",
                (bad_title,),
            )
            bcnt = cur.fetchone()[0]
            if bcnt != 0:
                failures.append(f"Fabricated/non-decisive honor detected: {bad_title!r} has {bcnt} rows (expected 0)")

        for req_title in (
            "WBBL Champion (2018/19)",
            "WBBL Champion (2019/20)",
            "Syed Mushtaq Ali Trophy Champion (2018/19)",
            "Syed Mushtaq Ali Trophy Champion (2019/20)",
        ):
            cur.execute(
                "SELECT COUNT(*) FROM player_honors WHERE source_id = 'cricsheet' AND title = %s",
                (req_title,),
            )
            rcnt = cur.fetchone()[0]
            if rcnt < 11:
                failures.append(f"Season-disambiguated honor {req_title!r} has {rcnt} rows (expected >= 11)")

        # Homonym separation proof
        cur.execute(
            """
            SELECT normalized_name, COUNT(*) AS distinct_identities
            FROM persons
            WHERE normalized_name IN ('muhammad ali', 'rohit sharma', 'amit mishra', 'imran khan')
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        homonyms = cur.fetchall()
        print("  Homonym separation proof (distinct Cricsheet identities preserved):")
        for hname, hcnt in homonyms:
            print(f"    {hname:22s}: {hcnt} separate player identities")
        if len(homonyms) < 4 or any(hcnt < 2 for _, hcnt in homonyms):
            failures.append(
                f"Homonym separation check failed (expected 4 names each with >=2 identities): {homonyms}"
            )

        if failures:
            print(f"\nAUDIT FAILED WITH {len(failures)} INTEGRITY VIOLATION(S):", file=sys.stderr)
            for idx, msg in enumerate(failures, 1):
                print(f"  {idx}. {msg}", file=sys.stderr)
            return 1

        print("\nALL DATA INTEGRITY ASSERTIONS PASSED (0 VIOLATIONS).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
