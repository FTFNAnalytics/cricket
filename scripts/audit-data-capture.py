#!/usr/bin/env python3
"""
Comprehensive Data Capture & Integrity Audit for The Long Road: Cricket (PostgreSQL 16).
Verifies zero fabricated stats, zero duplicate external IDs, zero pilot-seed collisions
or range-season double-counting, zero domestic mdms/odms duplicate matches, full schema
& 6-MV concurrent refresh parity, and reports complete capture & enrichment visibility.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse

_SCRAPERS_DIR = str(Path(__file__).resolve().parent.parent / "scrapers")
if _SCRAPERS_DIR not in sys.path:
    sys.path.insert(0, _SCRAPERS_DIR)

from cricket_scrapers.normalize import (
    CANONICAL_BATTING_HANDS,
    CANONICAL_BOWLING_STYLES,
    CANONICAL_CAP_NATION_ALIASES,
    TEAM_CODE_TO_NATION,
    TEAM_NAME_TO_CODE,
)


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
REQUIRED_007_SOURCES = (
    "bigbash_key",
    "cricingif_key",
    "cricketworld_key",
    "cricheroes_key",
    "opta_key",
    "crichq_key",
)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Data capture & integrity audit for The Long Road: Cricket (PostgreSQL 16)."
    )
    parser.add_argument(
        "--check-raw-cache",
        action="store_true",
        default=False,
        help="Run slower .raw_cache Track A wikitext dab=/hijack/bullet-hijack/born-link scans (default: off).",
    )
    args = parser.parse_args(argv)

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
        cur.execute(
            """
            SELECT honor_type, COUNT(*)
            FROM player_honors
            WHERE cap_number IS NOT NULL
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        numbered_cap_counts: dict[str, int] = {}
        for htype, cnt in cur.fetchall():
            numbered_cap_counts[htype] = cnt
        print(
            f"  {'numbered_caps_total':26s}: {sum(numbered_cap_counts.values()):,} "
            f"(test={numbered_cap_counts.get('test_cap', 0):,}, "
            f"odi={numbered_cap_counts.get('odi_cap', 0):,}, "
            f"t20i={numbered_cap_counts.get('t20i_cap', 0):,})"
        )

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
              AND p.slug !~ '-q[1-9][0-9]*$'
              AND p.slug <> 'unverified-stub-cricketer'
              AND NOT EXISTS (
                SELECT 1 FROM person_external_ids e
                WHERE e.person_id = p.id
                  AND e.source_id IN ('cricinfo_key', 'wikipedia_lists', 'internet_archive_pd', 'wikisource_pd')
              )
            """
        )
        unbacked_curated = cur.fetchone()[0]
        print(f"  Verified flagship identities   : {flagship_ok}/{len(FLAGSHIP_TRUTH)} (shadow hex dups: {len(shadow_dups)}, unbacked curated: {unbacked_curated})")
        if shadow_dups:
            failures.append(f"Found {len(shadow_dups)} shadow hex-suffixed duplicate flagship rows: {shadow_dups[:5]}")
        if unbacked_curated != 0:
            failures.append(f"Found {unbacked_curated} non-stub persons lacking deterministic external ID backing")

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
        # 23,661 Dec-2026 Cricsheet baseline + 2,839 growth headroom; still catches +3,828 mdms/odms duplication (27,489)
        print(f"  Full-stats matches tracked     : {full_stats_matches:,} (MUST BE <= 26,500)")
        if full_stats_matches > 26500:
            failures.append(f"Total full_stats matches_tracked = {full_stats_matches:,} exceeds 26,500 duplicate cap")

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

        all_req_sources = (*REQUIRED_NEW_SOURCES, *REQUIRED_007_SOURCES)
        cur.execute("SELECT id FROM sources WHERE id = ANY(%s)", (list(all_req_sources),))
        found_sources = {r[0] for r in cur.fetchall()}
        missing_sources = set(all_req_sources) - found_sources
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
            # ILT20 2026/27 completed on 2026-12-20 (Cricsheet 1557476.json Final: Abu Dhabi Knight Riders won by 10 wickets).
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

        # 9.15 M3 Global Registry Scale, -q<num> Backing & Live-Verified Legends
        cur.execute(
            """
            SELECT COUNT(*)
            FROM persons p
            WHERE p.slug ~ '-q[0-9]+$'
              AND NOT EXISTS (
                SELECT 1 FROM person_external_ids w
                WHERE w.person_id = p.id AND w.source_id = 'wikidata'
              )
            """
        )
        unbacked_q_slugs = cur.fetchone()[0]
        print(
            f"  M3 Global Registry scale       : persons={totals['persons']:,} "
            f"wikidata={ext_counts.get('wikidata', 0):,} cricinfo={ext_counts.get('cricinfo_key', 0):,} "
            f"ca={ext_counts.get('cricketarchive_key', 0):,} (unbacked -q: {unbacked_q_slugs})"
        )
        if totals["persons"] < 40000:
            failures.append(f"M3 persons count ({totals['persons']}) < 40,000")
        if ext_counts.get("wikidata", 0) < 35000:
            failures.append(f"M3 wikidata external IDs ({ext_counts.get('wikidata', 0)}) < 35,000")
        if ext_counts.get("cricinfo_key", 0) < 35000:
            failures.append(f"M3 cricinfo_key external IDs ({ext_counts.get('cricinfo_key', 0)}) < 35,000")
        if ext_counts.get("cricketarchive_key", 0) < 19000:
            failures.append(f"M3 cricketarchive_key external IDs ({ext_counts.get('cricketarchive_key', 0)}) < 19,000")
        if unbacked_q_slugs != 0:
            failures.append(f"Found {unbacked_q_slugs} -q<num> persons missing wikidata external_id")

        m3_legends = (
            ("Don Bradman", "Q313591", "Australia"),
            ("Garfield Sobers", "Q981485", "West Indies"),
            ("Viv Richards", "Q738016", "West Indies"),
            ("Sunil Gavaskar", "Q558182", "India"),
            ("Kapil Dev", "Q558189", "India"),
            ("Imran Khan", "Q155164", "Pakistan"),
            ("Betty Wilson", "Q4899016", "Australia"),
            ("Rachael Heyhoe Flint", "Q336274", "England"),
            ("Sachin Tendulkar", "Q9488", "India"),
        )
        legends_ok = 0
        for lname, lqid, lnat in m3_legends:
            cur.execute(
                """
                SELECT p.slug, p.full_name, p.birth_date, p.nationality
                FROM persons p
                JOIN person_external_ids pei ON pei.person_id = p.id
                WHERE pei.source_id = 'wikidata' AND pei.external_id = %s
                """,
                (lqid,),
            )
            lrow = cur.fetchone()
            if not lrow or lrow[2] is None or lrow[3] != lnat or lrow[1].startswith("Q"):
                failures.append(
                    f"M3 Legend spot-check failed for {lname} ({lqid}): got {lrow}, expected nationality={lnat!r} + non-NULL DOB"
                )
            else:
                legends_ok += 1
        print(f"  M3 Legends spot-check          : {legends_ok}/{len(m3_legends)} verified")

        # 9.16 M3 Biographical Enrichment, Gender, Zero-Fabrication Nationality & Name Expansion
        cur.execute(
            """
            SELECT COUNT(*)
            FROM persons
            WHERE nationality IN (
              'United Kingdom of Great Britain and Ireland',
              'Kingdom of Great Britain',
              'Kingdom of the Netherlands',
              'Kingdom of Denmark',
              'People''s Republic of China',
              'United States of America',
              'Swaziland',
              'British Raj',
              'West Indies Federation',
              'Australasia at the Olympics'
            )
               OR nationality ILIKE '%at the olympics%'
            """
        )
        umbrella_aliases = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM persons
            WHERE full_name ~* '\\([^)]*cricketer[^)]*\\)'
            """
        )
        cricketer_paren_names = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM persons p
            WHERE p.nationality = 'United Kingdom'
              AND (
                CARDINALITY(p.national_team_codes) > 0
                OR EXISTS (
                  SELECT 1
                  FROM (
                    SELECT ps.person_id
                    FROM player_seasons ps
                    JOIN teams t ON t.id = ps.team_id
                    WHERE ps.person_id = p.id
                      AND t.country IN ('England', 'Scotland', 'Ireland', 'Wales')
                    GROUP BY ps.person_id
                    HAVING COUNT(DISTINCT t.country) = 1
                  ) sub
                )
              )
            """
        )
        resolvable_uk = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mv_player_career_summary
            WHERE is_indexable AND nationality = 'United Kingdom'
            """
        )
        indexable_uk = cur.fetchone()[0]
        print(
            f"  M3 Bio & Nationality           : dob={totals['with_dob']:,} bp={totals['with_birthplace']:,} "
            f"region={bio_stats['with_birth_region']:,} women={totals['women']:,} "
            f"umbrella_aliases={umbrella_aliases} paren_names={cricketer_paren_names} "
            f"resolvable_uk={resolvable_uk} indexable_uk={indexable_uk} total_uk={bio_stats['uk_nationality_split']:,}"
        )
        if totals["with_dob"] < 30000:
            failures.append(f"M3 with_dob ({totals['with_dob']}) < 30,000")
        if totals["with_birthplace"] < 20000:
            failures.append(f"M3 with_birthplace ({totals['with_birthplace']}) < 20,000")
        if bio_stats["with_birth_region"] < 10000:
            failures.append(f"M3 with_birth_region ({bio_stats['with_birth_region']}) < 10,000")
        if totals["women"] < 4500:
            failures.append(f"M3 women ({totals['women']}) < 4,500")
        if umbrella_aliases != 0:
            failures.append(f"Found {umbrella_aliases} un-normalized political/Olympic/WI-Federation nationalities (expected 0)")
        if cricketer_paren_names != 0:
            failures.append(f"Found {cricketer_paren_names} persons with '(cricketer...)' parentheticals in full_name (expected 0)")
        if resolvable_uk != 0:
            failures.append(f"Found {resolvable_uk} 'United Kingdom' persons with resolvable sub-nation evidence (expected 0)")
        if indexable_uk > 15:
            failures.append(f"Indexable 'United Kingdom' persons ({indexable_uk}) > 15")
        if bio_stats["uk_nationality_split"] >= 3000:
            failures.append(f"Total residual 'United Kingdom' persons ({bio_stats['uk_nationality_split']}) >= 3,000")

        cur.execute("SELECT full_name FROM persons WHERE slug = 'sr-tendulkar-d2c2b2d5'")
        st_row = cur.fetchone()
        if not st_row or st_row[0] != "Sachin Tendulkar":
            failures.append(f"Abbreviated name expansion check failed for sr-tendulkar-d2c2b2d5: got {st_row}, expected ('Sachin Tendulkar',)")

        # 9.17 M3 Deterministic Identity Resolution & Collision Queue (entity_resolution_queue)
        cur.execute(
            """
            SELECT COUNT(*)
            FROM entity_resolution_queue
            WHERE status = 'pending' AND notes IS NOT NULL AND notes <> ''
            """
        )
        erq_pending_valid = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT source_id, COALESCE(external_id, '') AS ext, raw_name
              FROM entity_resolution_queue
              WHERE status = 'pending'
              GROUP BY 1, 2, 3
              HAVING COUNT(*) > 1
            ) d
            """
        )
        dup_pending_erq = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM person_external_ids
            WHERE source_id = 'cricinfo_key' AND external_id = '1059030'
            """
        )
        c1059030_cnt = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM person_external_ids pei
            JOIN persons p ON p.id = pei.person_id
            WHERE p.slug = 'abdul-malik-b3218c80' AND pei.source_id = 'wikidata'
            """
        )
        abdul_wd = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM persons
            WHERE full_name ~ '^Q[0-9]+$' OR full_name LIKE 'Player %'
            """
        )
        placeholder_names = cur.fetchone()[0]
        print(
            f"  M3 Resolver & ERQ              : pending={erq_pending_valid} dup_pending={dup_pending_erq} "
            f"1059030_rows={c1059030_cnt} abdul_wd={abdul_wd} placeholders={placeholder_names}"
        )
        if erq_pending_valid < 1:
            failures.append("entity_resolution_queue has 0 pending rows with notes (expected >= 1 for live Wikidata collisions)")
        if dup_pending_erq != 0:
            failures.append(f"Found {dup_pending_erq} duplicate pending rows in entity_resolution_queue (expected 0)")
        if c1059030_cnt > 1:
            failures.append(f"cricinfo_key='1059030' has {c1059030_cnt} external ID rows (expected <= 1)")
        if abdul_wd != 0:
            failures.append(f"abdul-malik-b3218c80 was silently linked to {abdul_wd} wikidata QID despite multi-QID collision 1059030")
        if placeholder_names != 0:
            failures.append(f"Found {placeholder_names} persons with Q-ID or 'Player %' placeholder names")

        # 9.18 M3 Expanded P69 Schools, P54 Domestic/Clubs & Zero roster_only Fabrication
        fc_counties = (
            "yorkshire", "lancashire", "surrey", "middlesex", "kent", "essex",
            "somerset", "warwickshire", "hampshire", "sussex", "nottinghamshire",
            "derbyshire", "leicestershire", "northamptonshire", "worcestershire",
            "gloucestershire", "glamorgan", "durham",
        )
        cur.execute("SELECT COUNT(*) FROM teams WHERE slug = ANY(%s)", (list(fc_counties),))
        fc_present = cur.fetchone()[0]
        cur.execute(
            "SELECT COUNT(*) FROM teams WHERE slug = ANY(%s)",
            ([f"{c}-county-cricket-club" for c in fc_counties],),
        )
        fc_dups = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM teams t_long
            JOIN teams t_short ON t_long.slug = t_short.slug || '-cricket-team'
            WHERE EXISTS (
              SELECT 1 FROM player_seasons ps
              JOIN competitions c ON c.id = ps.competition_id
              WHERE c.slug = 'ranji-trophy' AND ps.team_id IN (t_long.id, t_short.id)
            )
               OR t_short.slug IN (
                 'mumbai', 'delhi', 'karnataka', 'tamil-nadu', 'gujarat', 'saurashtra',
                 'vidarbha', 'punjab', 'bengal', 'baroda', 'maharashtra', 'haryana',
                 'hyderabad', 'uttar-pradesh', 'rajasthan', 'madhya-pradesh', 'railways',
                 'services', 'kerala', 'andhra', 'assam', 'jharkhand', 'odisha',
                 'himachal-pradesh', 'jammu-and-kashmir', 'goa', 'tripura',
                 'chhattisgarh', 'uttarakhand', 'chandigarh', 'puducherry', 'bihar', 'sikkim'
               )
            """
        )
        ranji_dup_teams = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            JOIN teams t ON t.id = ps.team_id
            WHERE c.slug = 'ranji-trophy'
              AND (
                t.slug LIKE '%-cricket-team'
                OR t.slug LIKE 'pakistan-railways%'
                OR t.slug LIKE 'central-punjab%'
                OR t.slug LIKE 'southern-punjab%'
              )
            """
        )
        ranji_bad_stints = cur.fetchone()[0]
        cur.execute("SELECT team_type FROM teams WHERE slug = 'northern-districts'")
        nd_row = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM teams WHERE slug LIKE 'northern-districts%' AND team_type = 'grade_club'")
        nd_grade_dups = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM player_seasons
            WHERE source_id = 'wikidata'
              AND (matches <> 0 OR runs IS NOT NULL OR wickets IS NOT NULL OR advanced_stats <> '{}'::jsonb)
            """
        )
        bad_wd_stints = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM player_seasons
            WHERE source_id = 'icc_official' AND matches = 0
              AND (
                runs IS NOT NULL OR wickets IS NOT NULL OR innings_batted IS NOT NULL
                OR overs_bowled IS NOT NULL OR catches IS NOT NULL OR stumpings IS NOT NULL
              )
            """
        )
        bad_icc_zero_stints = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM player_seasons
            WHERE source_id = 'wikidata'
              AND format IN ('test', 'odi', 't20i', 'franchise_t20')
            """
        )
        bad_wd_fmts = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps_wd
            JOIN competition_seasons cs_wd ON cs_wd.id = ps_wd.competition_season_id
            WHERE ps_wd.source_id = 'wikidata'
              AND cs_wd.coverage_status = 'roster_only'
              AND EXISTS (
                SELECT 1 FROM player_seasons ps_fs
                JOIN competition_seasons cs_fs ON cs_fs.id = ps_fs.competition_season_id
                WHERE ps_fs.person_id = ps_wd.person_id
                  AND ps_fs.competition_id = ps_wd.competition_id
                  AND ps_fs.team_id = ps_wd.team_id
                  AND cs_fs.coverage_status = 'full_stats'
              )
            """
        )
        wd_fs_overlaps = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM teams
            WHERE LOWER(name) ~ '(football club|rugby union|rugby football|a\\.f\\.c\\.|r\\.f\\.c\\.|f\\.c\\.|museums?|personnel changes|auctions and personnel|british (pakistanis|muslims)|^people from |alumni of |university of .* people|presidents? of |australian rules|\\mswans\\M|^list of )'
            """
        )
        non_cricket_teams = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            JOIN persons p ON p.id = ps.person_id
            WHERE ps.source_id = 'wikidata' AND p.gender <> c.gender
            """
        )
        wd_gender_mismatches = cur.fetchone()[0]
        print(
            f"  M3 Schools/Clubs/Roster Guard  : schools={totals['with_school']:,} clubs={totals['with_origin_club']:,} "
            f"counties={fc_present}/18 (dups={fc_dups}) ranji_dups={ranji_dup_teams}/{ranji_bad_stints} "
            f"nd_grade={nd_grade_dups} bad_wd={bad_wd_stints} bad_icc0={bad_icc_zero_stints} "
            f"wd_fs_ovl={wd_fs_overlaps} bad_wd_fmts={bad_wd_fmts} wd_gender_mismatch={wd_gender_mismatches} "
            f"non_cricket={non_cricket_teams}"
        )
        if totals["with_school"] < 4500:
            failures.append(f"M3 with_school ({totals['with_school']}) < 4,500")
        if totals["with_origin_club"] < 300:
            failures.append(f"M3 with_origin_club ({totals['with_origin_club']}) < 300")
        if fc_present != 18:
            failures.append(f"Expected 18 canonical English FC county slugs, found {fc_present}")
        if fc_dups != 0:
            failures.append(f"Found {fc_dups} duplicate *-county-cricket-club rows for English FC counties")
        if ranji_dup_teams != 0 or ranji_bad_stints != 0:
            failures.append(
                f"Found duplicate/misclassified Ranji teams ({ranji_dup_teams}) or stints ({ranji_bad_stints}) (expected 0)"
            )
        if not nd_row or nd_row[0] != "domestic_state" or nd_grade_dups != 0:
            failures.append(
                f"northern-districts team_type check failed: row={nd_row}, grade_club_dups={nd_grade_dups}"
            )
        if bad_wd_stints != 0:
            failures.append(f"Found {bad_wd_stints} wikidata player_seasons with non-zero matches/stats or non-empty advanced_stats")
        if bad_icc_zero_stints != 0:
            failures.append(f"Found {bad_icc_zero_stints} icc_official 0-match player_seasons with non-NULL stat columns")
        if bad_wd_fmts != 0:
            failures.append(f"Found {bad_wd_fmts} wikidata roster_only stints in test/odi/t20i/franchise_t20")
        if wd_fs_overlaps != 0:
            failures.append(f"Found {wd_fs_overlaps} wikidata roster_only rows overlapping full_stats on (person_id, competition_id, team_id)")
        if wd_gender_mismatches != 0:
            failures.append(f"Found {wd_gender_mismatches} gender-mismatched source_id='wikidata' player_seasons rows (expected 0)")
        if non_cricket_teams != 0:
            failures.append(f"Found {non_cricket_teams} non-cricket football/rugby/AFL/meta-list teams in teams table")

        # 9.19 M3 Expanded P166 Honors & U19 World Cups Refresh
        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT person_id, honor_type, title
              FROM player_honors
              GROUP BY 1, 2, 3
              HAVING COUNT(*) > 1
            ) d
            """
        )
        dup_honors = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM player_honors
            WHERE title ILIKE '%Military Cross%'
               OR title ILIKE '%Order of the British Empire%'
               OR title ILIKE '%Rhodes Scholarship%'
               OR title ILIKE '%Australian Football Hall of Fame%'
               OR title ILIKE '%Knight Bachelor%'
               OR title ILIKE '%Order of Australia%'
               OR title ~* '\\m(MBE|OBE|CBE)\\M'
            """
        )
        bad_civilian_honors = cur.fetchone()[0]
        print(
            f"  M3 Honors & U19                : wisden={honor_counts.get('wisden_five', 0):,} "
            f"hof={honor_counts.get('hall_of_fame', 0):,} u19={honor_counts.get('u19_world_cup', 0):,} "
            f"dups={dup_honors} forbidden_civilian={bad_civilian_honors}"
        )
        if honor_counts.get("wisden_five", 0) < 600:
            failures.append(f"M3 wisden_five honors ({honor_counts.get('wisden_five', 0)}) < 600")
        if honor_counts.get("hall_of_fame", 0) < 25:
            failures.append(f"M3 hall_of_fame honors ({honor_counts.get('hall_of_fame', 0)}) < 25")
        if honor_counts.get("u19_world_cup", 0) < 1800:
            failures.append(f"M3 u19_world_cup honors ({honor_counts.get('u19_world_cup', 0)}) < 1,800")
        if dup_honors != 0:
            failures.append(f"Found {dup_honors} duplicate (person_id, honor_type, title) rows in player_honors")
        if bad_civilian_honors != 0:
            failures.append(f"Found {bad_civilian_honors} forbidden non-cricket/military/civilian honors in player_honors")

        # 9.20 M3 Associate Nations Coverage, Zero Code Collisions & enwiki Sitelinks Handoff File
        cur.execute(
            """
            SELECT code, COUNT(DISTINCT person_id)
            FROM mv_player_career_summary, UNNEST(national_team_codes) AS code
            GROUP BY code
            """
        )
        mv_code_counts = {row[0]: row[1] for row in cur.fetchall()}
        distinct_team_codes = len(mv_code_counts)

        cur.execute(
            """
            SELECT code, COUNT(DISTINCT p.id)
            FROM persons p, UNNEST(p.national_team_codes) AS code
            GROUP BY code
            """
        )
        person_code_counts = {row[0]: row[1] for row in cur.fetchall()}
        unmapped_db_codes = sorted(c for c in person_code_counts if c not in TEAM_CODE_TO_NATION)

        # Verify every international national_team in player_seasons maps to a canonical code in TEAM_NAME_TO_CODE
        # and every player's national_team_codes exactly matches the canonical code set of their intl teams (0 collisions)
        cur.execute(
            """
            SELECT p.id, p.national_team_codes, ARRAY_AGG(DISTINCT t.name ORDER BY t.name)
            FROM player_seasons ps
            JOIN teams t ON t.id = ps.team_id
            JOIN persons p ON p.id = ps.person_id
            WHERE ps.format IN ('test', 'odi', 't20i')
              AND t.team_type = 'national_team'
              AND t.name NOT ILIKE '%XI%'
              AND t.name NOT ILIKE '%U19%'
            GROUP BY p.id, p.national_team_codes
            """
        )
        unmapped_intl_teams: set[str] = set()
        code_collision_players = 0
        for _pid, p_codes, team_names in cur.fetchall():
            expected_codes: set[str] = set()
            for tname in team_names:
                mapped = TEAM_NAME_TO_CODE.get(tname)
                if not mapped:
                    unmapped_intl_teams.add(tname)
                else:
                    expected_codes.add(mapped)
            if set(p_codes or []) != expected_codes:
                code_collision_players += 1

        required_assoc_codes = (
            "BEL", "BLZ", "CAM", "CIV", "CMR", "COK", "CRC", "FLK", "IRN",
            "MAL", "MGL", "MLI", "MLT", "ROU", "SHN", "SRB", "SVN", "TCA",
            "TIM", "TUR", "UZB", "ZAM",
        )
        zero_required_assoc = [c for c in required_assoc_codes if person_code_counts.get(c, 0) == 0]
        print(
            f"  M3 Distinct national_team_codes: {distinct_team_codes:,} (MUST BE >= 90; "
            f"unmapped_codes={len(unmapped_db_codes)} unmapped_teams={len(unmapped_intl_teams)} "
            f"code_collisions={code_collision_players} missing_req_assoc={len(zero_required_assoc)})"
        )
        if distinct_team_codes < 90:
            failures.append(f"Distinct national_team_codes ({distinct_team_codes}) < 90")
        if unmapped_db_codes:
            failures.append(f"Found unmapped national_team_codes in persons: {unmapped_db_codes}")
        if unmapped_intl_teams:
            failures.append(f"Found international national_team names absent from TEAM_NAME_TO_CODE: {sorted(unmapped_intl_teams)}")
        if code_collision_players != 0:
            failures.append(
                f"Found {code_collision_players} players whose national_team_codes diverge from canonical international team codes (collision/stale code)"
            )
        if zero_required_assoc:
            failures.append(f"Required canonical Associate codes have 0 players in DB: {zero_required_assoc}")

        cache_dir = Path(os.environ.get("CRICKET_CACHE_DIR") or (Path(__file__).resolve().parent.parent / ".raw_cache"))
        sitelinks_file = cache_dir / "wikidata_enwiki_sitelinks.json"
        if not sitelinks_file.is_file():
            failures.append(f"Missing required M3 handoff artifact: {sitelinks_file}")
        else:
            try:
                sl_data = json.loads(sitelinks_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                failures.append(f"Failed to parse {sitelinks_file}: {exc}")
            else:
                if not isinstance(sl_data, dict) or not isinstance(sl_data.get("sitelinks"), dict):
                    failures.append(f"wikidata_enwiki_sitelinks.json invalid structure: expected object with dict 'sitelinks'")
                else:
                    sl_map = sl_data["sitelinks"]
                    missing_legend_sl = [
                        q for _, q, _ in m3_legends
                        if not (isinstance(sl_map.get(q), str) and sl_map[q].strip())
                    ]
                    print(
                        f"  M3 enwiki sitelinks handoff    : {len(sl_map):,} entries "
                        f"(schema_v={sl_data.get('schema_version')}, missing_legends={len(missing_legend_sl)})"
                    )
                    if sl_data.get("schema_version") != 1 or len(sl_map) < 30000 or missing_legend_sl:
                        failures.append(
                            f"wikidata_enwiki_sitelinks.json invalid: count={len(sl_map)}, missing_legends={missing_legend_sl}"
                        )

        # 9.21 M4 Style Enrichment, Canonical Domain Compliance & Role Skew Fix
        cur.execute(
            """
            SELECT COUNT(*) FROM persons
            WHERE batting_hand IS NOT NULL AND batting_hand <> ALL(%s)
            """,
            (sorted(CANONICAL_BATTING_HANDS),),
        )
        non_canon_bh = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM persons
            WHERE bowling_style IS NOT NULL AND bowling_style <> ALL(%s)
            """,
            (sorted(CANONICAL_BOWLING_STYLES),),
        )
        non_canon_bs = cur.fetchone()[0]

        cur.execute(
            """
            SELECT
              COUNT(*) FILTER (WHERE batting_hand ILIKE '%left%') AS left_hand_batters,
              COUNT(*) FILTER (
                WHERE bowling_style ILIKE '%legbreak%'
                   OR bowling_style ILIKE '%wrist%'
                   OR bowling_style ILIKE '%chinaman%'
              ) AS wrist_leg_spinners,
              COUNT(*) FILTER (
                WHERE bowling_style ILIKE '%offbreak%'
                   OR bowling_style ILIKE '%orthodox%'
              ) AS finger_spinners,
              COUNT(*) FILTER (WHERE bowling_style ILIKE '%fast%') AS express_pace
            FROM persons
            """
        )
        arch_lhb, arch_wrist, arch_finger, arch_pace = cur.fetchone()

        cur.execute(
            """
            SELECT
              COUNT(*) FILTER (WHERE role = 'all_rounder') AS tot_ar,
              COUNT(*) FILTER (WHERE role = 'unknown') AS tot_unk,
              COUNT(*) AS tot_all
            FROM persons
            """
        )
        tot_ar, tot_unk, tot_all = cur.fetchone()
        tot_ar_pct = 100.0 * tot_ar / max(tot_all, 1)
        tot_ar_known_pct = 100.0 * tot_ar / max(tot_all - tot_unk, 1)

        cur.execute(
            """
            SELECT
              COUNT(*) AS idx_all,
              COUNT(*) FILTER (WHERE role = 'all_rounder') AS idx_ar,
              COUNT(*) FILTER (WHERE role = 'batter') AS idx_bat,
              COUNT(*) FILTER (WHERE role = 'bowler') AS idx_bowl,
              COUNT(*) FILTER (WHERE role = 'wicketkeeper') AS idx_wk,
              COUNT(*) FILTER (WHERE role = 'unknown') AS idx_unk,
              COUNT(*) FILTER (WHERE total_matches > 0 OR has_career_archive) AS stats_all,
              COUNT(*) FILTER (WHERE role = 'all_rounder' AND (total_matches > 0 OR has_career_archive)) AS stats_ar
            FROM mv_player_career_summary
            WHERE is_indexable
            """
        )
        idx_all, idx_ar, idx_bat, idx_bowl, idx_wk, idx_unk, stats_all, stats_ar = cur.fetchone()
        idx_ar_pct = 100.0 * idx_ar / max(idx_all, 1)
        stats_ar_pct = 100.0 * stats_ar / max(stats_all, 1)

        print(
            f"  M4 Styles & Role Skew          : bh={bio_stats['with_batting_hand']:,} (bad={non_canon_bh}) "
            f"bs={bio_stats['with_bowling_style']:,} (bad={non_canon_bs}) "
            f"archetypes=[lhb={arch_lhb:,}, wrist={arch_wrist:,}, finger={arch_finger:,}, pace={arch_pace:,}] "
            f"ar_pct=[stats={stats_ar_pct:.1f}%, idx={idx_ar_pct:.1f}%, tot={tot_ar_pct:.1f}%, known={tot_ar_known_pct:.1f}%] "
            f"idx_roles=[bat={idx_bat:,}, bowl={idx_bowl:,}, wk={idx_wk:,}, unk={idx_unk:,}] unk={tot_unk:,}"
        )
        if bio_stats["with_batting_hand"] < 15000:
            failures.append(f"M4 with_batting_hand ({bio_stats['with_batting_hand']}) < 15,000")
        if bio_stats["with_bowling_style"] < 10000:
            failures.append(f"M4 with_bowling_style ({bio_stats['with_bowling_style']}) < 10,000")
        if non_canon_bh != 0:
            failures.append(f"Found {non_canon_bh} non-canonical batting_hand values (expected 0)")
        if non_canon_bs != 0:
            failures.append(f"Found {non_canon_bs} non-canonical bowling_style values (expected 0)")
        if arch_lhb < 2000 or arch_wrist < 500 or arch_finger < 2000 or arch_pace < 3000:
            failures.append(
                f"M4 archetypes.ts cohort floor failed: lhb={arch_lhb}, wrist={arch_wrist}, finger={arch_finger}, pace={arch_pace}"
            )
        if stats_ar_pct >= 25.0:
            failures.append(f"M4 stats/archive all_rounder share ({stats_ar_pct:.1f}%) >= 25.0%")
        if tot_ar_known_pct >= 55.0:
            failures.append(f"M4 classified all_rounder share ({tot_ar_known_pct:.1f}%) >= 55.0%")
        if tot_ar_pct >= 55.0:
            failures.append(f"M4 total all_rounder share ({tot_ar_pct:.1f}%) >= 55.0%")
        if idx_bat < 8000 or idx_bowl < 8000 or idx_wk < 1800:
            failures.append(f"M4 indexable specialist role floors failed: bat={idx_bat}, bowl={idx_bowl}, wk={idx_wk}")

        role_spot_slugs = (
            ("jm-vince-a15618fe", "batter"),
            ("f-du-plessis-3355b542", "batter"),
            ("mj-guptill-2be41edb", "batter"),
            ("ir-bell-33155d1b", "batter"),
            ("sr-tendulkar-d2c2b2d5", "batter"),
            ("ms-dhoni-4a8a2e3b", "wicketkeeper"),
            ("ra-jadeja-fe93fd9d", "all_rounder"),
            ("dj-bravo-87e562a9", "all_rounder"),
            ("rd-gaikwad-45a43fe2", "batter"),
            ("khan-mohammad-af18f490", "bowler"),
            ("gd-phillips-9a46c4e5", "all_rounder"),
        )
        for rslug, exp_role in role_spot_slugs:
            cur.execute("SELECT role FROM persons WHERE slug = %s", (rslug,))
            rrow = cur.fetchone()
            if not rrow or rrow[0] != exp_role:
                failures.append(f"M4 role spot-check failed for {rslug}: got {rrow}, expected {exp_role!r}")
        cur.execute(
            """
            SELECT p.role FROM persons p
            JOIN person_external_ids pei ON pei.person_id = p.id
            WHERE pei.source_id = 'wikidata' AND pei.external_id = 'Q313591'
            """
        )
        brad_role = cur.fetchone()
        if not brad_role or brad_role[0] != "batter":
            failures.append(f"M4 role spot-check failed for Don Bradman (Q313591): got {brad_role}, expected 'batter'")

        # 9.22 M4 player_career_totals Archive Provenance, Zero Cross-Contamination & Legend Spot-Checks
        cur.execute(
            """
            SELECT
              COUNT(*) FILTER (WHERE source_id = 'wikipedia') AS wiki_rows,
              COUNT(DISTINCT person_id) FILTER (WHERE source_id = 'wikipedia') AS wiki_players,
              COUNT(*) FILTER (WHERE as_of_date IS NULL) AS null_as_of,
              COUNT(*) FILTER (
                WHERE source_id = 'wikipedia'
                  AND (source_url IS NULL OR source_url NOT LIKE 'https://en.wikipedia.org/wiki/%')
              ) AS bad_url
            FROM player_career_totals
            """
        )
        pct_wiki_rows, pct_wiki_players, pct_null_as_of, pct_bad_url = cur.fetchone()
        cur.execute(
            """
            WITH ps_runs AS (
              SELECT person_id, COALESCE(SUM(runs), 0)::bigint AS sum_runs
              FROM player_seasons
              GROUP BY person_id
            )
            SELECT COUNT(*)
            FROM mv_player_career_summary pcs
            LEFT JOIN ps_runs pr ON pr.person_id = pcs.person_id
            WHERE pcs.total_runs::bigint <> COALESCE(pr.sum_runs, 0)
            """
        )
        run_cross_contam = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mv_player_career_summary pcs
            WHERE pcs.has_career_archive <> EXISTS (
              SELECT 1 FROM player_career_totals pct WHERE pct.person_id = pcs.person_id
            )
            """
        )
        archive_flag_drift = cur.fetchone()[0]
        cur.execute(
            """
            SELECT is_indexable, evidence_tier, total_stints, has_career_archive
            FROM mv_player_career_summary
            WHERE slug = 'unverified-stub-cricketer'
            """
        )
        m4_stub = cur.fetchone()
        print(
            f"  M4 Career Archive              : rows={pct_wiki_rows:,} players={pct_wiki_players:,} "
            f"null_as_of={pct_null_as_of} bad_url={pct_bad_url} run_contam={run_cross_contam} "
            f"flag_drift={archive_flag_drift} stub={m4_stub}"
        )
        if pct_wiki_rows < 25000 or pct_wiki_players < 15000:
            failures.append(f"M4 player_career_totals below floor: rows={pct_wiki_rows}, players={pct_wiki_players}")
        if pct_null_as_of != 0:
            failures.append(f"Found {pct_null_as_of} player_career_totals rows with NULL as_of_date (expected 0)")
        if pct_bad_url != 0:
            failures.append(f"Found {pct_bad_url} wikipedia player_career_totals rows with invalid source_url (expected 0)")
        if run_cross_contam != 0:
            failures.append(f"Found {run_cross_contam} MV rows where total_runs diverged from SUM(player_seasons.runs)")
        if archive_flag_drift != 0:
            failures.append(f"Found {archive_flag_drift} MV rows where has_career_archive diverged from player_career_totals")
        if m4_stub != (False, "D", 0, False):
            failures.append(f"M4 unverified-stub-cricketer invariant violated: got {m4_stub}")

        legend_archive_checks = (
            ("Don Bradman", "Q313591", "test", {"matches": 52, "runs": 6996, "hundreds": 29}),
            ("Sachin Tendulkar", "Q9488", "test", {"matches": 200, "runs": 15921, "hundreds": 51}),
            ("Sachin Tendulkar", "Q9488", "odi", {"matches": 463, "runs": 18426, "hundreds": 49}),
            ("Garfield Sobers", "Q981485", "test", {"matches": 93, "runs": 8032, "wickets": 235}),
            ("Viv Richards", "Q738016", "test", {"matches": 121, "runs": 8540}),
            ("Viv Richards", "Q738016", "odi", {"matches": 187, "runs": 6721}),
            ("Sunil Gavaskar", "Q558182", "test", {"matches": 125, "runs": 10122, "hundreds": 34}),
            ("Kapil Dev", "Q558189", "test", {"matches": 131, "runs": 5248, "wickets": 434}),
            ("Imran Khan", "Q155164", "test", {"matches": 88, "runs": 3807, "wickets": 362}),
            ("Betty Wilson", "Q4899016", "test", {"matches": 11, "runs": 862, "wickets": 68}),
            ("Rachael Heyhoe Flint", "Q336274", "test", {"matches": 22, "runs": 1594}),
            ("Rachael Heyhoe Flint", "Q336274", "odi", {"matches": 23, "runs": 643}),
        )
        for lname, qid, fmt, exp in legend_archive_checks:
            cur.execute(
                """
                SELECT pct.matches, pct.runs, pct.hundreds, pct.wickets, pcs.is_indexable, pcs.has_career_archive
                FROM person_external_ids pei
                JOIN player_career_totals pct
                  ON pct.person_id = pei.person_id AND pct.format = %s AND pct.source_id = 'wikipedia'
                JOIN mv_player_career_summary pcs ON pcs.person_id = pei.person_id
                WHERE pei.source_id = 'wikidata' AND pei.external_id = %s
                """,
                (fmt, qid),
            )
            arow = cur.fetchone()
            if not arow:
                failures.append(f"M4 archive legend missing: {lname} ({qid}) format={fmt}")
                continue
            actual = {"matches": arow[0], "runs": arow[1], "hundreds": arow[2], "wickets": arow[3]}
            for k, v in exp.items():
                if actual.get(k) != v:
                    failures.append(f"M4 archive mismatch for {lname} ({qid}) {fmt}.{k}: got {actual.get(k)}, expected {v}")
            if not arow[4] or not arow[5]:
                failures.append(f"M4 archive legend MV flags failed for {lname} ({qid}): is_indexable={arow[4]}, has_career_archive={arow[5]}")

        cur.execute(
            """
            SELECT p.slug, pct.format, pct.runs, pct.batting_avg
            FROM persons p
            JOIN player_career_totals pct
              ON pct.person_id = p.id AND pct.source_id = 'wikipedia'
            WHERE (p.slug = 'cs-delport-afa78c3a' AND pct.format = 't20_all')
               OR (p.slug = 'mehedi-hasan-miraz-c58b0108' AND pct.format = 't20i')
            """
        )
        num_spot_map = {(r[0], r[1]): (r[2], float(r[3]) if r[3] is not None else None) for r in cur.fetchall()}
        delport_vals = num_spot_map.get(("cs-delport-afa78c3a", "t20_all"))
        if not delport_vals or delport_vals[0] != 6055:
            failures.append(f"M4 archive dot-thousands spot-check failed for cs-delport-afa78c3a (t20_all): got {delport_vals}, expected runs=6055")
        miraz_vals = num_spot_map.get(("mehedi-hasan-miraz-c58b0108", "t20i"))
        if not miraz_vals or miraz_vals[1] != 16.72:
            failures.append(f"M4 archive comma-decimal spot-check failed for mehedi-hasan-miraz-c58b0108 (t20i): got {miraz_vals}, expected batting_avg=16.72")

        # 9.23 M4 Official International Cap Numbers & Zero Duplicate Cap Honors
        cur.execute(
            """
            SELECT
              COUNT(*) FILTER (WHERE cap_number IS NOT NULL) AS total_numbered,
              COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND honor_type = 'test_cap') AS test_numbered,
              COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND honor_type = 'odi_cap') AS odi_numbered,
              COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND honor_type = 't20i_cap') AS t20i_numbered,
              COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND cap_number <= 0) AS non_positive,
              COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND honor_type NOT IN ('test_cap','odi_cap','t20i_cap')) AS bad_type,
              COUNT(*) FILTER (WHERE honor_type IN ('test_cap','odi_cap','t20i_cap') AND title ~ ' Cap #[0-9]+$') AS legacy_hash_rows
            FROM player_honors
            """
        )
        cap_tot, cap_test, cap_odi, cap_t20i, cap_nonpos, cap_badtype, cap_legacy_hash = cur.fetchone()

        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT ph.honor_type, ph.team_or_nation, p.gender, ph.cap_number
              FROM player_honors ph
              JOIN persons p ON p.id = ph.person_id
              WHERE ph.cap_number IS NOT NULL AND ph.team_or_nation IS NOT NULL
              GROUP BY 1, 2, 3, 4
              HAVING COUNT(DISTINCT ph.person_id) > 1
            ) dup
            """
        )
        dup_cap_collisions = cur.fetchone()[0]

        alias_case_parts = [
            f"WHEN '{k.replace(chr(39), chr(39)*2)}' THEN '{v.replace(chr(39), chr(39)*2)}'"
            for k, v in sorted(CANONICAL_CAP_NATION_ALIASES.items())
        ]
        alias_case_sql = f"CASE team_or_nation {' '.join(alias_case_parts)} ELSE team_or_nation END"
        cur.execute(
            f"""
            SELECT COUNT(*) FROM (
              SELECT person_id, honor_type, {alias_case_sql} AS canon_nation
              FROM player_honors
              WHERE cap_number IS NOT NULL AND honor_type IN ('test_cap', 'odi_cap', 't20i_cap')
              GROUP BY 1, 2, 3
              HAVING COUNT(*) > 1
            ) dup
            """
        )
        dup_person_caps = cur.fetchone()[0]

        print(
            f"  M4 Official Cap Numbers        : total={cap_tot:,} (test={cap_test:,}, odi={cap_odi:,}, t20i={cap_t20i:,}) "
            f"nonpos={cap_nonpos} bad_type={cap_badtype} legacy_hash={cap_legacy_hash} "
            f"dup_cap_col={dup_cap_collisions} dup_person_cap={dup_person_caps}"
        )
        if cap_tot < 6000 or cap_test < 2000 or cap_odi < 2500 or cap_t20i < 1500:
            failures.append(
                f"M4 numbered cap coverage below floor: total={cap_tot}, test={cap_test}, odi={cap_odi}, t20i={cap_t20i}"
            )
        if cap_nonpos != 0 or cap_badtype != 0 or cap_legacy_hash != 0:
            failures.append(
                f"M4 cap_number hygiene failed: nonpos={cap_nonpos}, bad_type={cap_badtype}, legacy_hash={cap_legacy_hash}"
            )
        if dup_cap_collisions != 0:
            failures.append(
                f"Found {dup_cap_collisions} duplicate (honor_type, team_or_nation, gender, cap_number) collisions across distinct persons"
            )
        if dup_person_caps != 0:
            failures.append(f"Found {dup_person_caps} duplicate numbered cap honors for same (person_id, honor_type, canonical_nation)")

        cap_spot_by_qid = (
            ("Don Bradman", "Q313591", "test_cap", "Australia", 124, 1928),
            ("Sachin Tendulkar", "Q9488", "test_cap", "India", 187, 1989),
            ("Sunil Gavaskar", "Q558182", "test_cap", "India", 128, None),
            ("Garfield Sobers", "Q981485", "test_cap", "West Indies", 84, None),
            ("Imran Khan", "Q155164", "test_cap", "Pakistan", 65, 1971),
            ("Imran Khan", "Q155164", "odi_cap", "Pakistan", 12, 1974),
            ("Betty Wilson", "Q4899016", "test_cap", "Australia", 25, None),
            ("Rachael Heyhoe Flint", "Q336274", "test_cap", "England", 51, None),
            ("Rachael Heyhoe Flint", "Q336274", "odi_cap", "England", 4, None),
        )
        for cname, qid, htype, nation, exp_cap, exp_yr in cap_spot_by_qid:
            cur.execute(
                """
                SELECT ph.cap_number, ph.year
                FROM person_external_ids pei
                JOIN player_honors ph ON ph.person_id = pei.person_id
                WHERE pei.source_id = 'wikidata' AND pei.external_id = %s
                  AND ph.honor_type = %s AND ph.team_or_nation = %s
                """,
                (qid, htype, nation),
            )
            crow = cur.fetchone()
            if not crow or crow[0] != exp_cap or (exp_yr is not None and crow[1] != exp_yr):
                failures.append(
                    f"M4 cap spot-check failed for {cname} ({qid} {htype}): got {crow}, expected cap={exp_cap} year={exp_yr}"
                )

        cap_spot_by_slug = (
            ("virat-kohli", "test_cap", "India", 269),
            ("jasprit-bumrah", "test_cap", "India", 290),
            ("pat-cummins", "test_cap", "Australia", 423),
            ("ma-starc-3fb19989", "test_cap", "Australia", 425),
            ("paul-stirling", "test_cap", "Ireland", 9),
            ("kagiso-rabada", "test_cap", "South Africa", 323),
            ("r-sai-kishore-c7a995d3", "t20i_cap", "India", 108),
        )
        for cslug, htype, nation, exp_cap in cap_spot_by_slug:
            cur.execute(
                """
                SELECT ph.cap_number
                FROM persons p
                JOIN player_honors ph ON ph.person_id = p.id
                WHERE p.slug = %s AND ph.honor_type = %s AND ph.team_or_nation = %s
                """,
                (cslug, htype, nation),
            )
            crow = cur.fetchone()
            if not crow or crow[0] != exp_cap:
                failures.append(
                    f"M4 flagship cap spot-check failed for {cslug} ({htype}): got {crow}, expected {exp_cap}"
                )

        # 9.24 M4 Wikipedia roster_only Club Stints Guardrails
        cur.execute(
            """
            SELECT
              COUNT(*) AS wiki_ps_total,
              COUNT(*) FILTER (
                WHERE matches <> 0 OR runs IS NOT NULL OR wickets IS NOT NULL
                   OR innings_batted IS NOT NULL OR overs_bowled IS NOT NULL
                   OR catches IS NOT NULL OR stumpings IS NOT NULL
                   OR advanced_stats <> '{}'::jsonb
              ) AS bad_wiki_stats,
              COUNT(*) FILTER (WHERE format IN ('test', 'odi', 't20i', 'franchise_t20')) AS bad_wiki_fmts
            FROM player_seasons
            WHERE source_id = 'wikipedia'
            """
        )
        wiki_ps_total, bad_wiki_stats, bad_wiki_fmts = cur.fetchone()
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            JOIN persons p ON p.id = ps.person_id
            WHERE ps.source_id = 'wikipedia' AND p.gender <> c.gender
            """
        )
        wiki_gender_mismatch = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps_w
            WHERE ps_w.source_id = 'wikipedia'
              AND EXISTS (
                SELECT 1
                FROM player_seasons ps_ex
                JOIN competition_seasons cs_ex ON cs_ex.id = ps_ex.competition_season_id
                WHERE ps_ex.person_id = ps_w.person_id
                  AND ps_ex.competition_id = ps_w.competition_id
                  AND ps_ex.team_id = ps_w.team_id
                  AND cs_ex.coverage_status IN ('full_stats', 'matchday_sheets')
              )
            """
        )
        wiki_fs_ovl = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM player_seasons WHERE season_start_year < 1700 OR season_start_year = 1800")
        bad_sentinel_years = cur.fetchone()[0]
        print(
            f"  M4 Wikipedia Roster Guard      : stints={wiki_ps_total:,} bad_stats={bad_wiki_stats} "
            f"bad_fmts={bad_wiki_fmts} gender_mismatch={wiki_gender_mismatch} fs_md_overlap={wiki_fs_ovl} "
            f"sentinel_yr_bad={bad_sentinel_years}"
        )
        if bad_wiki_stats != 0:
            failures.append(f"Found {bad_wiki_stats} wikipedia player_seasons with non-zero matches/stats or non-empty advanced_stats")
        if bad_wiki_fmts != 0:
            failures.append(f"Found {bad_wiki_fmts} wikipedia player_seasons in test/odi/t20i/franchise_t20")
        if wiki_gender_mismatch != 0:
            failures.append(f"Found {wiki_gender_mismatch} gender-mismatched source_id='wikipedia' player_seasons rows")
        if wiki_fs_ovl != 0:
            failures.append(f"Found {wiki_fs_ovl} wikipedia roster_only rows overlapping full_stats/matchday_sheets")
        if bad_sentinel_years != 0:
            failures.append(f"Found {bad_sentinel_years} player_seasons rows with sentinel season_start_year < 1700 or = 1800")

        # 9.24b Open-Licensed Lists & Public Domain OCR Zero-Fabrication Guard
        cur.execute(
            """
            SELECT
              COUNT(*) AS exp_total,
              COUNT(*) FILTER (
                WHERE ps.matches <> 0 OR ps.runs IS NOT NULL OR ps.wickets IS NOT NULL
                   OR ps.innings_batted IS NOT NULL OR ps.overs_bowled IS NOT NULL
                   OR ps.catches IS NOT NULL OR ps.stumpings IS NOT NULL
                   OR ps.advanced_stats <> '{}'::jsonb
                   OR cs.coverage_status <> 'roster_only'
              ) AS exp_bad
            FROM player_seasons ps
            JOIN competition_seasons cs ON cs.id = ps.competition_season_id
            WHERE ps.source_id IN ('wikipedia_lists', 'internet_archive_pd', 'wikisource_pd')
            """
        )
        exp_ps_total, exp_ps_bad = cur.fetchone()
        print(f"  Expansion Roster-Only Guard    : stints={exp_ps_total:,} violations={exp_ps_bad}")
        if exp_ps_bad != 0:
            failures.append(
                f"Found {exp_ps_bad} wikipedia_lists/internet_archive_pd/wikisource_pd stints violating roster_only (matches=0, NULL stats)"
            )

        # 9.24b-M9 Pre-1929 PD OCR Guard (all 14 stat cols NULL, year <= 1928, anchored banned-IA URLs, non-null URLs)
        banned_ia_url_re = (
            r"archive\.org/(?:details|download|metadata|stream)/"
            r"(?:"
            r"(?:in\.ernet\.dli\.2015\.)?(?:460809|412709|249622|418616|317367|503529|239200|233369)"
            r"|dli\.ernet\.(?:317367|5689|27900)"
            r"|india\.history\.resource\.87471"
            r"|germantowncricke00germ"
            r"|page0009"
            r"|memoriesetonand01lubbgoog"
            r"|bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1800"
            r"|cu31924031254406"
            r")(?:[/?#]|$)"
        )
        cur.execute(
            """
            SELECT
              COUNT(*) AS pd_total,
              COUNT(*) FILTER (
                WHERE ps.matches <> 0 OR ps.innings_batted IS NOT NULL OR ps.runs IS NOT NULL
                   OR ps.highest_score IS NOT NULL OR ps.batting_avg IS NOT NULL
                   OR ps.strike_rate IS NOT NULL OR ps.fifties IS NOT NULL
                   OR ps.hundreds IS NOT NULL OR ps.overs_bowled IS NOT NULL
                   OR ps.wickets IS NOT NULL OR ps.bowling_avg IS NOT NULL
                   OR ps.economy IS NOT NULL OR ps.five_wickets IS NOT NULL
                   OR ps.catches IS NOT NULL OR ps.stumpings IS NOT NULL
                   OR ps.advanced_stats <> '{}'::jsonb
                   OR cs.coverage_status <> 'roster_only'
                   OR ps.season_start_year > 1928
                   OR ps.season_start_year < 1700
                   OR ps.season_start_year = 1800
                   OR ps.source_url IS NULL OR BTRIM(ps.source_url) = ''
                   OR cs.source_url IS NULL OR BTRIM(cs.source_url) = ''
                   OR regexp_replace(ps.source_url, '^https?://', '') ~ '//'
                   OR regexp_replace(cs.source_url, '^https?://', '') ~ '//'
                   OR replace(replace(ps.source_url, '%%5f', '_'), '%%5F', '_') ~* %s
                   OR replace(replace(cs.source_url, '%%5f', '_'), '%%5F', '_') ~* %s
              ) AS pd_bad
            FROM player_seasons ps
            JOIN competition_seasons cs ON cs.id = ps.competition_season_id
            WHERE ps.source_id IN ('internet_archive_pd', 'wikisource_pd')
            """,
            (banned_ia_url_re, banned_ia_url_re),
        )
        pd_total, pd_bad = cur.fetchone()
        cur.execute(
            "SELECT COUNT(*) FROM competition_seasons WHERE replace(replace(source_url, '%%5f', '_'), '%%5F', '_') ~* %s",
            (banned_ia_url_re,),
        )
        banned_cs_bad = cur.fetchone()[0]
        print(f"  M9 Pre-1929 PD OCR Guard       : stints={pd_total:,} violations={pd_bad} banned_cs={banned_cs_bad}")
        if pd_bad != 0 or banned_cs_bad != 0:
            failures.append(
                f"Found {pd_bad} PD player_seasons / {banned_cs_bad} competition_seasons violating M9 PD rules "
                f"(14 NULL stats, <=1928, non-null URLs, non-excluded IA IDs)"
            )

        # 9.24c M8 Iter 3 wikipedia_lists Age, Career-Span, Date-Bounded List, Cross-Comp, Orphan CS & YW Captain Guards
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN persons p ON p.id = ps.person_id
            WHERE ps.source_id = 'wikipedia_lists'
              AND p.birth_date IS NOT NULL
              AND (
                ps.season_start_year > EXTRACT(YEAR FROM p.birth_date)::int + 75
                OR ps.season_start_year < EXTRACT(YEAR FROM p.birth_date)::int + 10
              )
            """
        )
        wl_age_bad = cur.fetchone()[0]
        cur.execute(
            """
            SELECT p.slug, ps.season_start_year
            FROM player_seasons ps
            JOIN persons p ON p.id = ps.person_id
            WHERE ps.source_id = 'wikipedia_lists'
              AND p.birth_date IS NOT NULL
              AND ps.season_start_year > EXTRACT(YEAR FROM p.birth_date)::int + 60
              AND (p.slug, ps.season_start_year) NOT IN (
                ('s-barton-f7dd8b46', 2024),        -- genuine Gibraltar W-T20I debutant (b. 1957-05-23, age 67)
                ('ck-nayudu-cb1f9a9f', 1956),       -- genuine Ranji legend (b. 1895-10-31, UP 1956/57, age 61)
                ('w-j-wagstaffe-q73085627', 1913),  -- Wikidata P569=+1850-00-00 century-precision placeholder (fl. 1913)
                ('d-grenier-q5203608', 1912),       -- Wikidata P569=+1850-00-00 century-precision placeholder (fl. 1912)
                ('samuel-colchin-q7411140', 1774)   -- Wikidata P569=+1713-01-01 year-precision uncle Robert DOB (real fl. 1747-1779)
              )
            """
        )
        wl_age_gt60_rows = cur.fetchall()
        wl_age_gt60_bad = len(wl_age_gt60_rows)

        # DOB-independent career-span guard (catches List-of redirect collisions like Cooper/Gradwell & homonyms like Shackle)
        cur.execute(
            """
            SELECT p.slug, MIN(ps.season_start_year), MAX(ps.season_start_year)
            FROM player_seasons ps
            JOIN persons p ON p.id = ps.person_id
            WHERE ps.source_id = 'wikipedia_lists'
            GROUP BY p.slug
            HAVING MAX(ps.season_start_year) - MIN(ps.season_start_year) > 45
            """
        )
        wl_span_bad_rows = cur.fetchall()
        wl_span_bad = len(wl_span_bad_rows)

        # Dynamic bounds check for ALL date-bounded wikipedia_lists URLs ((YYYY–YYYY), (YYYY–present), _to_YYYY)
        current_year = date.today().year
        cur.execute(
            """
            SELECT ps.source_url, ps.season_start_year
            FROM player_seasons ps
            WHERE ps.source_id = 'wikipedia_lists'
              AND ps.source_url IS NOT NULL
            """
        )
        wl_bounds_bad = 0
        wl_bounds_examples: list[str] = []
        for s_url, s_yr in cur.fetchall():
            if not s_url or s_yr is None:
                continue
            title_part = urllib.parse.unquote(s_url.rsplit("/", 1)[-1]).replace("_", " ").strip()
            if "appearances" in title_part.lower():
                continue
            m_span = re.search(r"\((\d{4})\s*[–—\-]\s*(\d{4}|present)\)\s*$", title_part, flags=re.IGNORECASE)
            if m_span:
                lo = int(m_span.group(1))
                hi = current_year if m_span.group(2).lower() == "present" else int(m_span.group(2))
                if 1700 <= lo <= hi <= current_year and not (lo <= s_yr <= hi):
                    wl_bounds_bad += 1
                    if len(wl_bounds_examples) < 5:
                        wl_bounds_examples.append(f"{title_part}:{s_yr}")
                continue
            m_to = re.search(r"\bto\s+(\d{4})\s*$", title_part, flags=re.IGNORECASE)
            if m_to:
                hi = int(m_to.group(1))
                if 1701 <= hi <= current_year and s_yr > hi:
                    wl_bounds_bad += 1
                    if len(wl_bounds_examples) < 5:
                        wl_bounds_examples.append(f"{title_part}:{s_yr}")

        # Broadened cross-competition misroute checks
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            WHERE ps.source_id = 'wikipedia_lists'
              AND (
                ps.source_url LIKE '%List_of_Indian_Premier_League_captains%'
                OR ps.source_url LIKE '%List_of_Bangladesh_Premier_League_captains%'
                OR ps.source_url LIKE '%List_of_Burmese_first-class_cricketers%'
                OR (ps.source_url LIKE '%List_of_Comilla_Victorians_cricketers%' AND c.slug <> 'bangladesh-premier-league')
              )
            """
        )
        wl_cross_comp_bad = cur.fetchone()[0]

        # Empty orphan wikipedia_lists competition_seasons rows
        cur.execute(
            """
            SELECT COUNT(*)
            FROM competition_seasons cs
            WHERE cs.source_id = 'wikipedia_lists'
              AND NOT EXISTS (
                SELECT 1 FROM player_seasons ps
                WHERE ps.competition_id = cs.competition_id
                  AND ps.season_label = cs.season_label
              )
            """
        )
        wl_orphan_cs = cur.fetchone()[0]

        # Youth/Women captain regression guard (Jack Carney senior England & Chandimali Samanthi men's SL-MLT)
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN persons p ON p.id = ps.person_id
            JOIN competitions c ON c.id = ps.competition_id
            WHERE ps.source_id = 'wikipedia_lists'
              AND (
                p.slug = 'jack-carney'
                OR (p.slug = 'chandimali-samanthi' AND c.slug = 'sri-lanka-major-league-tournament')
              )
            """
        )
        wl_yw_reg_bad = cur.fetchone()[0]

        # Fast pure-SQL T20I homonym / duplicate conflict check (pre-filtered team_id + gender hash/merge CTE;
        # fails on same-year exact/wl_alias; reports same-year cs_alias_sym and cross-year/active-span splits as advisory)
        cur.execute(
            """
            WITH cs_agg AS (
              SELECT ps.person_id, ps.team_id,
                     MIN(ps.season_start_year) AS cs_debut_yr,
                     MAX(ps.season_start_year) AS cs_last_yr
              FROM competition_seasons cs
              JOIN competitions c ON c.id = cs.competition_id AND c.format = 't20i'
              JOIN player_seasons ps ON ps.competition_season_id = cs.id
              WHERE cs.coverage_status = 'full_stats'
              GROUP BY ps.person_id, ps.team_id
            ),
            cs_t20i AS MATERIALIZED (
              SELECT a.person_id, p.slug, p.normalized_name, p.gender, a.team_id, t.slug AS team_slug,
                     a.cs_debut_yr, a.cs_last_yr
              FROM cs_agg a
              JOIN persons p ON p.id = a.person_id
              JOIN teams t ON t.id = a.team_id
            ),
            wl_t20i AS MATERIALIZED (
              SELECT ps.person_id, p.slug, p.normalized_name, p.gender, ps.season_start_year, ps.team_id, t.slug AS team_slug
              FROM competitions c
              JOIN player_seasons ps ON ps.competition_id = c.id AND ps.source_id = 'wikipedia_lists'
              JOIN persons p ON p.id = ps.person_id
              JOIN teams t ON t.id = ps.team_id
              WHERE c.slug IN ('icc-t20i-caps-archive', 'icc-womens-t20i-caps-archive')
            ),
            candidate_pairs AS MATERIALIZED (
              SELECT wl.person_id AS wl_pid, wl.slug AS wl_slug, wl.normalized_name AS wl_name, wl.season_start_year, wl.team_slug,
                     cs.person_id AS cs_pid, cs.slug AS cs_slug, cs.normalized_name AS cs_name,
                     (cs.cs_debut_yr = wl.season_start_year) AS same_debut_yr
              FROM wl_t20i wl
              JOIN cs_t20i cs
                ON cs.team_id = wl.team_id
               AND cs.gender = wl.gender
               AND cs.cs_debut_yr - 1 <= wl.season_start_year
               AND wl.season_start_year <= GREATEST(cs.cs_last_yr, cs.cs_debut_yr + 1)
               AND cs.person_id <> wl.person_id
            ),
            alias_lookup AS (
              SELECT pa.person_id, pa.normalized_alias
              FROM person_aliases pa
              WHERE length(split_part(pa.normalized_alias, ' ', 1)) >= 2
                AND pa.person_id IN (SELECT wl_pid FROM candidate_pairs UNION SELECT cs_pid FROM candidate_pairs)
            )
            SELECT DISTINCT cp.wl_slug, cp.season_start_year, cp.team_slug, cp.cs_slug, cp.same_debut_yr,
                   CASE
                     WHEN cp.wl_name = cp.cs_name THEN 'exact'
                     WHEN EXISTS (SELECT 1 FROM alias_lookup a WHERE a.person_id = cp.wl_pid AND a.normalized_alias = cp.cs_name) THEN 'wl_alias'
                     ELSE 'cs_alias_sym'
                   END AS kind
            FROM candidate_pairs cp
            WHERE cp.wl_name = cp.cs_name
               OR EXISTS (SELECT 1 FROM alias_lookup a WHERE a.person_id = cp.wl_pid AND a.normalized_alias = cp.cs_name)
               OR EXISTS (SELECT 1 FROM alias_lookup a WHERE a.person_id = cp.cs_pid AND a.normalized_alias = cp.wl_name)
            """
        )
        wl_t20i_all_hits = cur.fetchall()
        wl_t20i_homonym_rows = [r[:4] for r in wl_t20i_all_hits if r[4] and r[5] in ("exact", "wl_alias")]
        wl_t20i_sym_adv_rows = [r[:4] for r in wl_t20i_all_hits if r[4] and r[5] == "cs_alias_sym"]
        wl_t20i_active_span_adv_rows = [(r[0], r[1], r[2], r[3], r[5]) for r in wl_t20i_all_hits if not r[4]]
        wl_t20i_homonym_bad = len(wl_t20i_homonym_rows)

        # Explicit M8 Iter 4/5/6 regression guards (3 dab= homonyms, 4 hijacks, 4 age 57-65 wrong entities,
        # 4 chal2 rows, 4 M8 Iter 5 bullet-efn/upstream-homonym rows, 4 Iter 6 HTML-comment/XI-link rows,
        # 36 AUS vice-captain rows, and 5 prose leaks)
        cur.execute(
            """
            SELECT p.slug, c.slug, t.slug, ps.season_label, ps.source_id
            FROM player_seasons ps
            JOIN persons p ON p.id = ps.person_id
            JOIN competitions c ON c.id = ps.competition_id
            JOIN teams t ON t.id = ps.team_id
            WHERE (
              ps.source_id = 'wikipedia_lists'
              AND (p.slug, c.slug, t.slug, ps.season_label) IN (
                -- 3 dab= T20I homonyms
                ('imran-khan-158066a2',       'icc-t20i-caps-archive',              'pakistan',                       '2015'),
                ('ramiz-raja-832a4c23',       'icc-t20i-caps-archive',              'pakistan',                       '2011'),
                ('shahadat-hossain-090f9211', 'icc-t20i-caps-archive',              'bangladesh',                     '2023'),
                -- 4 Notes/Team-column hijacks
                ('asif-iqbal-79ef7d54',       'national-counties-championship',     'kent-cricket-board',             '1999'),
                ('nayyar-hussain-q17306043',  'pakistan-first-class-domestic',      'pakistan-air-force',             '1970'),
                ('tom-faulkner-q7815760',     'english-university-and-mcc-cricket', 'english-xi-historical',          '1749'),
                ('thomas-white-q7795050',     'english-university-and-mcc-cricket', 'english-xi-historical',          '1761'),
                -- 4 age 57-65 wrong-entity rows
                ('walter-hughes-q39071040',   'english-university-and-mcc-cricket', 'oxford-university-cricket-club', '1947'),
                ('arthur-sellers-q4800255',   'english-university-and-mcc-cricket', 'gentlemen',                      '1934'),
                ('mh-mankad-a3f4eb7d',        'ranji-trophy',                       'mumbai',                         '1975'),
                ('nn-menon-d7867306',         'ranji-trophy',                       'madhya-pradesh',                 '2003'),
                -- 4 chal2 bogus rows
                ('debopratim-halder',         'ranji-trophy',                       'bengal',                         '2002'),
                ('l-amarnath-2aa020d3',       'ranji-trophy',                       'india-national',                 '1936'),
                ('rj-crisp-8343738d',         'county-championship',                'worcestershire',                 '1928'),
                ('william-ayling-q8004731',   'county-championship',                'sussex-cricketers-to-1838',      '1825'),
                -- 4 M8 Iter 5 bullet-line {{efn}} hijacks & upstream homonym row
                ('stephen-lynch-q7609835',    'plunket-shield',                     'auckland',                       '2001'),
                ('sam-meston-q15999492',      'county-championship',                'essex',                          '1926'),
                ('dale-womersley-q105422051', 'county-championship',                'essex',                          '1910'),
                ('nicholas-meadows-q100906749','english-university-and-mcc-cricket','oxford-university-cricket-club', '2010'),
                -- 4 M8 Iter 6 HTML-comment & 's XI team-link hijack rows
                ('sanjeewa-silva-q7418532',                     'plunket-shield',                     'central-districts',     '2000'),
                ('sanjeewa-silva-q7418532',                     'plunket-shield',                     'auckland',              '2001'),
                ('lord-frederick-beauclerk-q3524858',           'english-university-and-mcc-cricket', 'english-xi-historical', '1802'),
                ('charles-lennox-4th-duke-of-richmond-q335394', 'english-university-and-mcc-cricket', 'english-xi-historical', '1795')
              )
            )
            OR (
              ps.source_id = 'wikipedia_lists'
              AND c.slug = 'sheffield-shield'
              AND t.slug = 'australia-national'
              AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'
              AND (p.slug, ps.season_label) IN (
                ('wm-woodfull-e9002f0d','1928'),('vy-richardson-025e7fdf','1932'),('dg-bradman-73d630e7','1934'),
                ('sj-mccabe-b63e7d67','1934'),('al-hassett-668d33d5','1946'),('ar-morris-fa1bc15e','1949'),
                ('r-benaud-8f85a32b','1954'),('kr-miller-22cb756c','1955'),('rn-harvey-ef48b426','1957'),
                ('bc-booth-13da3a31','1964'),('wm-lawry-f35ece69','1966'),('im-chappell-c65b6fe3','1969'),
                ('ir-redpath-084e749c','1972'),('kr-stackpole-872ff7c8','1972'),('dw-hookes-c558317d','1976'),
                ('cs-serjeant-6f7f153b','1977'),('rw-marsh-8188e525','1977'),('gj-cosier-c54a4255','1978'),
                ('ja-maclean-8b6e2225','1978'),('jr-thomson-bba16a97','1978'),('amj-hilditch-6093e54d','1979'),
                ('ar-border-9a17b338','1982'),('rm-hogg-c77ae77d','1984'),('dw-hookes-c558317d','1985'),
                ('gm-wood-e53facfd','1985'),('dc-boon-e79a1fe3','1986'),('me-waugh-bac437e4','1999'),
                ('rt-ponting-7d415ea5','2000'),('ml-hayden-d8699ab7','2004'),('mek-hussey-48fd7349','2008'),
                ('bj-haddin-b0c772ee','2013'),('mr-marsh-3d8feaf8','2018'),('at-carey-69d03465','2022'),
                ('im-chappell-c65b6fe3','1971'),('sk-warne-bb18be76','1999'),('steve-smith','2023')
              )
            )
            OR (
              ps.source_id = 'wikipedia'
              AND (p.slug, c.slug, t.slug, ps.season_label) IN (
                ('imran-khan-158066a2',   'english-university-and-mcc-cricket', 'british-universities-cricket-team', '2018'),
                ('ramiz-raja-832a4c23',   'pakistan-first-class-domestic',      'islamabad-cricket-team',            '2021'),
                ('rj-crisp-8343738d',     'csa-4-day-series',                   'western-province',                  '1994'),
                ('l-amarnath-2aa020d3',   'ranji-trophy',                       'gujarat',                           '2000'),
                ('edward-bligh-q5341919', 'english-university-and-mcc-cricket', 'marylebone-cricket-club',           '1840')
              )
            )
            """
        )
        wl_iter4_reg_rows = cur.fetchall()
        wl_iter4_reg_bad = len(wl_iter4_reg_rows)

        # Opt-in .raw_cache Track A wikitext scan (--check-raw-cache; default OFF to keep CI/E2E <10s)
        raw_cache_dir = Path(os.environ.get("CRICKET_CACHE_DIR") or (Path(__file__).resolve().parent.parent / ".raw_cache"))
        wl_cache_dab_bad: list[tuple] = []
        wl_cache_hijack_bad: list[tuple] = []
        wl_cache_bullet_hijack_bad: list[tuple] = []
        wl_cache_non_person_bad: list[tuple] = []
        wl_cache_born_link_adv: list[tuple] = []
        if not args.check_raw_cache:
            wl_cache_status = "skipped (pass --check-raw-cache)"
        elif not raw_cache_dir.is_dir():
            wl_cache_status = "skipped (no .raw_cache)"
        else:
            import gzip
            from cricket_scrapers.adapters import wikipedia_lists as _wl

            _xi_club_audit_re = re.compile(r"(?:^|\s|['’])xi(?=$|\s)|\bclub\b", re.IGNORECASE)
            rev_pages: dict[str, str] = {}
            pp_resolved: dict[str, str] = {}
            for mp in sorted(raw_cache_dir.glob("*.meta.json")):
                try:
                    raw_meta = mp.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                if '"wlists:' not in raw_meta:
                    continue
                try:
                    meta = json.loads(raw_meta)
                except Exception:
                    continue
                m_url = str(meta.get("url") or "")
                m_file = str(meta.get("file") or "")
                if not m_file or not (m_url.startswith("wlists:rev:") or m_url.startswith("wlists:pp:")):
                    continue
                gz_path = raw_cache_dir / m_file
                if not gz_path.is_file():
                    continue
                try:
                    with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
                        payload = json.load(fh)
                except Exception:
                    continue
                q = payload.get("query") or {}
                if m_url.startswith("wlists:rev:"):
                    for pg in (q.get("pages") or {}).values():
                        title = str(pg.get("title") or "").strip()
                        revs = pg.get("revisions") or []
                        if title and revs:
                            txt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or ""
                            if txt and (title not in rev_pages or len(txt) > len(rev_pages[title])):
                                rev_pages[title] = txt
                else:
                    norm_map = {n["from"]: n["to"] for n in (q.get("normalized") or []) if "from" in n and "to" in n}
                    redir_map = {r["from"]: r["to"] for r in (q.get("redirects") or []) if "from" in r and "to" in r}
                    page_by_title = {
                        str(pg.get("title") or "").strip(): pg
                        for pg in (q.get("pages") or {}).values()
                        if str(pg.get("title") or "").strip()
                    }
                    # Resolve every redirect source and direct page title to QID (skipping disambig & List of)
                    for title, pg in page_by_title.items():
                        if "missing" in pg or title.lower().startswith("list of "):
                            continue
                        pp_d = pg.get("pageprops") or {}
                        if "disambiguation" in pp_d:
                            continue
                        qid = str(pp_d.get("wikibase_item") or "").strip().upper()
                        if re.fullmatch(r"Q\d+", qid):
                            pp_resolved[title] = qid
                    for raw_k in list(norm_map.keys()) + list(redir_map.keys()):
                        cur_t = norm_map.get(raw_k, raw_k)
                        for _ in range(4):
                            if cur_t in redir_map:
                                cur_t = redir_map[cur_t]
                            else:
                                break
                        if cur_t.lower().startswith("list of "):
                            continue
                        pg = page_by_title.get(cur_t)
                        if pg is None or "missing" in pg:
                            continue
                        pp_d = pg.get("pageprops") or {}
                        if "disambiguation" in pp_d:
                            continue
                        qid = str(pp_d.get("wikibase_item") or "").strip().upper()
                        if re.fullmatch(r"Q\d+", qid):
                            pp_resolved[raw_k] = qid

            cur.execute(
                """
                SELECT ps.source_url, ei.external_id, ps.season_start_year,
                       p.slug, EXTRACT(YEAR FROM p.birth_date)::int
                FROM player_seasons ps
                JOIN persons p ON p.id = ps.person_id
                JOIN person_external_ids ei ON ei.person_id = p.id AND ei.source_id = 'wikidata'
                WHERE ps.source_id = 'wikipedia_lists'
                  AND ps.source_url IS NOT NULL
                """
            )
            db_wl_by_key: dict[tuple[str, int, str], list[tuple[str, int | None]]] = {}
            for s_url, qid, s_yr, slug, byr in cur.fetchall():
                if s_url and s_yr is not None and qid:
                    db_wl_by_key.setdefault((s_url, int(s_yr), qid.upper()), []).append((slug, byr))

            born_link_seen: set[tuple[str, str, int, str]] = set()
            born_title_re = re.compile(r"\((?:[^()]*,\s*)?(?:born|b\.)\s*(?:c\.?\s*)?(\d{4})\)", re.IGNORECASE)
            tpl_strip_prefixes = _wl._CITATION_TEMPLATE_PREFIXES + _wl._FLAG_VARIANT_TEMPLATE_PREFIXES

            def _clean_text(raw_text: str) -> str:
                s = _wl._strip_html_comments(raw_text)
                s = _wl._PAIRED_OR_SELF_REF_RE.sub(" ", s)
                s = _wl._UNPAIRED_REF_RE.sub(" ", s)
                s = _wl._strip_balanced_templates(s, tpl_strip_prefixes)
                s = _wl._strip_media_links(s)
                return _wl._strip_unclosed_template_tails(s, tpl_strip_prefixes)

            def _first_candidate(text: str) -> tuple[str | None, str | None]:
                sm = _wl._SORTNAME_RE.search(text)
                if sm:
                    psn = _wl._parse_sortname_match(sm)
                    if psn and psn[0] is not None and _wl.is_candidate_player_link(psn[0]):
                        return (psn[0], psn[1])
                    return (None, None)
                lm = _wl._WIKILINK_RE.search(text)
                if lm:
                    lt = lm.group(1).strip()
                    ld = _wl._DISAMBIG_PARENS_RE.sub("", (lm.group(2) or lt).strip()).strip()
                    if _wl.is_candidate_player_link(lt):
                        return (lt, ld)
                return (None, None)

            for title, raw_wt in rev_pages.items():
                spec = _wl.classify_list_page_team(title)
                if spec is None:
                    continue
                list_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
                # Keep HTML comments intact here so raw_tgt vs _clean_text(line) catches comment-hijack bullets
                wt = _wl._strip_ignored_sections(raw_wt, title, spec)
                is_t20i = spec.competition_slug in (
                    _wl.T20I_CAPS_ARCHIVE_COMP_META[0],
                    _wl.WOMENS_T20I_CAPS_ARCHIVE_COMP_META[0],
                )
                min_yr = 2004 if is_t20i else 1701
                bounds = _wl._extract_list_year_bounds(title)
                parsed_valid_qids_by_yr: dict[int, set[str]] = {}
                parsed_emissions: set[tuple[str | None, str, int]] = set()
                for pr in _wl.parse_list_wikitext(title, raw_wt, spec, is_track_a=True):
                    if (pr.wiki_target and "<!--" in pr.wiki_target) or "<!--" in pr.display_name:
                        wl_cache_bullet_hijack_bad.append(("comment", title, pr.start_year, pr.wiki_target, pr.display_name))
                    if pr.wiki_target and "(cricketer" not in pr.wiki_target.lower() and _xi_club_audit_re.search(pr.wiki_target):
                        wl_cache_non_person_bad.append((title, pr.start_year, pr.wiki_target, pr.display_name))
                    if pr.start_year is not None:
                        parsed_emissions.add((pr.wiki_target, pr.display_name, pr.start_year))
                        if pr.wiki_target and pr.wiki_target in pp_resolved:
                            parsed_valid_qids_by_yr.setdefault(pr.start_year, set()).add(pp_resolved[pr.wiki_target])

                # 1) Row-level dab=...born YYYY birth-year consistency (decoupled from _wl._parse_sortname_match)
                # 2) Advisory (non-failing) check for direct [[Title (cricketer, born YYYY)]] links vs DB birth_date
                # 3) Bullet-line comment/citation/ref/media/flag hijack check & wikitable non-player-cell hijack check
                def _check_dab_and_born_link(text: str, s_yr: int) -> None:
                    sm = _wl._SORTNAME_RE.search(text)
                    if sm:
                        raw_sn = sm.group(0)
                        sn_parts = _wl._split_sortname_parts_top_level(raw_sn[2:-2])
                        pos_args: list[str] = []
                        named_args: dict[str, str] = {}
                        for raw_part in sn_parts[1:]:
                            eq_idx = -1
                            bd = kd = 0
                            for idx_c, ch in enumerate(raw_part):
                                two = raw_part[idx_c : idx_c + 2]
                                if two == "{{":
                                    bd += 1
                                elif two == "}}":
                                    bd = max(0, bd - 1)
                                elif two == "[[":
                                    kd += 1
                                elif two == "]]":
                                    kd = max(0, kd - 1)
                                elif ch == "=" and bd == 0 and kd == 0:
                                    eq_idx = idx_c
                                    break
                            if eq_idx != -1:
                                named_args[raw_part[:eq_idx].strip().lower()] = raw_part[eq_idx + 1 :].strip()
                            else:
                                pos_args.append(raw_part.strip())
                        nolink_val = named_args.get("nolink", "").strip().lower()
                        if nolink_val not in ("", "0", "no", "false"):
                            return
                        first_sn = (pos_args[0] if len(pos_args) >= 1 and pos_args[0] else "") or named_args.get("1", "") or named_args.get("first", "")
                        last_sn = (pos_args[1] if len(pos_args) >= 2 and pos_args[1] else "") or named_args.get("2", "") or named_args.get("last", "")
                        disp_sn = f"{first_sn} {last_sn}".strip() if first_sn else last_sn
                        dab_val = named_args.get("dab", "").strip()
                        explicit_tgt = (pos_args[2] if len(pos_args) >= 3 and pos_args[2] else "") or named_args.get("3", "") or named_args.get("link", "")
                        if (first_sn + last_sn + dab_val) == "-":
                            return
                        raw_target = explicit_tgt or (f"{disp_sn} ({dab_val})" if (disp_sn and dab_val) else "")
                        if not raw_target:
                            return
                        m_byr = re.search(r"\b(?:born|b\.)\s*(?:c\.?\s*)?(\d{4})\b", raw_target, flags=re.IGNORECASE)
                        if not m_byr:
                            return
                        dab_yr = int(m_byr.group(1))
                        check_targets = {raw_target}
                        if disp_sn and disp_sn != raw_target:
                            check_targets.add(disp_sn)
                        if dab_val and disp_sn:
                            check_targets.add(f"{disp_sn} ({dab_val})")
                        seen_bad: set[tuple[str, int, str]] = set()
                        for tgt in check_targets:
                            qid = pp_resolved.get(tgt)
                            if not qid:
                                continue
                            for slug, db_byr in db_wl_by_key.get((list_url, s_yr, qid), []):
                                if db_byr is not None and abs(db_byr - dab_yr) >= 2:
                                    key = (slug, s_yr, qid)
                                    if key not in seen_bad:
                                        seen_bad.add(key)
                                        wl_cache_dab_bad.append((title, slug, s_yr, dab_yr, db_byr, qid))
                        return
                    lm = _wl._WIKILINK_RE.search(text)
                    if lm:
                        lt = lm.group(1).strip()
                        if not _wl.is_candidate_player_link(lt):
                            return
                        m_lbyr = born_title_re.search(lt)
                        if not m_lbyr:
                            return
                        link_yr = int(m_lbyr.group(1))
                        qid = pp_resolved.get(lt)
                        if not qid:
                            return
                        for slug, db_byr in db_wl_by_key.get((list_url, s_yr, qid), []):
                            if db_byr is not None and abs(db_byr - link_yr) >= 2:
                                bkey = (title, slug, s_yr, qid)
                                if bkey not in born_link_seen:
                                    born_link_seen.add(bkey)
                                    wl_cache_born_link_adv.append((title, slug, s_yr, link_yr, db_byr, qid))

                for line in re.findall(r"^\*\s*(.+)$", wt, re.M):
                    if "{{cite " in line.lower() or "{{citation" in line.lower():
                        continue
                    s_yr, _ = _wl._parse_year_span(line, min_year=min_yr)
                    if s_yr is None or (bounds and not (bounds[0] <= s_yr <= bounds[1])):
                        continue
                    line_clean = _clean_text(line)
                    _check_dab_and_born_link(line_clean, s_yr)
                    raw_tgt, raw_disp = _first_candidate(line)
                    clean_tgt, _clean_disp = _first_candidate(line_clean)
                    if raw_tgt is not None and raw_tgt != clean_tgt:
                        if raw_disp is not None and (raw_tgt, raw_disp, s_yr) in parsed_emissions:
                            wl_cache_bullet_hijack_bad.append(("parser", title, s_yr, raw_tgt, raw_disp))
                        lqid = pp_resolved.get(raw_tgt)
                        if lqid and lqid not in parsed_valid_qids_by_yr.get(s_yr, set()):
                            hits = db_wl_by_key.get((list_url, s_yr, lqid))
                            if hits:
                                wl_cache_bullet_hijack_bad.append(("db", title, s_yr, raw_tgt, lqid, hits[0][0]))

                for tb in re.split(r"(?m)^\{\|", wt)[1:]:
                    tbody = tb.split("\n|}", 1)[0]
                    player_col_idx: int | None = None
                    header_rowspans: dict[int, int] = {}
                    seen_data = False
                    for chunk in re.split(r"\n\|-[^\n]*\n", tbody):
                        if _wl._is_header_only_chunk(chunk):
                            if seen_data:
                                header_rowspans = {}
                                seen_data = False
                            dcol, header_rowspans = _wl._detect_player_column_index_with_rowspans(chunk, header_rowspans)
                            if dcol is not None:
                                player_col_idx = dcol
                            continue
                        seen_data = True
                        s_yr, _ = _wl._parse_year_span(chunk, min_year=min_yr)
                        if s_yr is None or (bounds and not (bounds[0] <= s_yr <= bounds[1])):
                            continue
                        cells = _wl._split_wikitable_row_cells(chunk)
                        first_body = _wl._parse_cell_span_and_body(cells[0])[2] if cells else ""
                        # Mirror wikipedia_lists.py column selection (do not hardcode col 1 for T20I)
                        if is_t20i:
                            if player_col_idx is not None:
                                target_col: int | None = player_col_idx
                            elif cells and _wl._SORTNAME_RE.search(first_body):
                                target_col = 0
                            elif cells and re.fullmatch(r"\d{1,4}", re.sub(r"[^0-9]", "", first_body)):
                                target_col = 1
                            else:
                                target_col = 1
                        else:
                            target_col = player_col_idx
                            if target_col is None and cells and _wl._SORTNAME_RE.search(first_body):
                                target_col = 0
                        if target_col is None:
                            continue
                        pcell = _wl._cell_at_logical_col(cells, target_col)
                        if pcell is None:
                            continue
                        _cs, _rs, pbody = _wl._parse_cell_span_and_body(pcell)
                        pclean = _clean_text(pbody)
                        _check_dab_and_born_link(pclean, s_yr)
                        # Check if player cell is unlinked (no linked sortname, no candidate wikilink)
                        p_sm = _wl._SORTNAME_RE.search(pclean)
                        has_player_link = False
                        if p_sm:
                            psn = _wl._parse_sortname_match(p_sm)
                            if psn and psn[0] is not None and _wl.is_candidate_player_link(psn[0]):
                                has_player_link = True
                        else:
                            for lm in _wl._WIKILINK_RE.finditer(pclean):
                                if _wl.is_candidate_player_link(lm.group(1).strip()):
                                    has_player_link = True
                                    break
                        if not has_player_link:
                            # Confirm no non-player cell link leaked into live DB for this (list_url, s_yr)
                            for cell in cells:
                                if cell is pcell:
                                    continue
                                _ccs, _crs, cbody = _wl._parse_cell_span_and_body(cell)
                                cclean = _clean_text(cbody)
                                for lm in _wl._WIKILINK_RE.finditer(cclean):
                                    lt = lm.group(1).strip()
                                    if not _wl.is_candidate_player_link(lt):
                                        continue
                                    lqid = pp_resolved.get(lt)
                                    if not lqid or lqid in parsed_valid_qids_by_yr.get(s_yr, set()):
                                        continue
                                    hits = db_wl_by_key.get((list_url, s_yr, lqid))
                                    if hits:
                                        wl_cache_hijack_bad.append((title, s_yr, lt, lqid, hits[0][0]))

            wl_cache_status = (
                f"dab_bad={len(wl_cache_dab_bad)} hijack_bad={len(wl_cache_hijack_bad)} "
                f"bullet_hijack_bad={len(wl_cache_bullet_hijack_bad)} "
                f"non_person_bad={len(wl_cache_non_person_bad)} born_link_adv={len(wl_cache_born_link_adv)}"
            )

        print(
            f"  M8 wikipedia_lists Hygiene     : age_bad={wl_age_bad} age_gt60_bad={wl_age_gt60_bad} "
            f"span_gt45={wl_span_bad} bounds_bad={wl_bounds_bad} cross_comp_bad={wl_cross_comp_bad} "
            f"orphan_cs={wl_orphan_cs} yw_reg_bad={wl_yw_reg_bad} t20i_homonym_bad={wl_t20i_homonym_bad} "
            f"t20i_sym_split_adv={len(wl_t20i_sym_adv_rows)} t20i_active_span_adv={len(wl_t20i_active_span_adv_rows)} "
            f"iter4_reg_bad={wl_iter4_reg_bad} cache=({wl_cache_status})"
        )
        if wl_t20i_sym_adv_rows:
            print(f"    [advisory] T20I symmetric alias splits (deferred M9/M10 merges): {wl_t20i_sym_adv_rows[:5]}")
        if wl_t20i_active_span_adv_rows:
            print(f"    [advisory] T20I cross-year/active-span splits (deferred M9/M10 merges): {wl_t20i_active_span_adv_rows[:10]}")
        if wl_cache_born_link_adv:
            print(f"    [advisory] [[Title (born YYYY)]] vs DB birth_date (>=2y): {wl_cache_born_link_adv[:10]}")
        if wl_age_bad != 0:
            failures.append(
                f"Found {wl_age_bad} wikipedia_lists stints outside [birth_year+10, birth_year+75]"
            )
        if wl_age_gt60_bad != 0:
            failures.append(
                f"Found {wl_age_gt60_bad} non-allowlisted wikipedia_lists stints > birth_year+60: {wl_age_gt60_rows[:5]}"
            )
        if wl_span_bad != 0:
            failures.append(
                f"Found {wl_span_bad} wikipedia_lists careers spanning > 45 years: {wl_span_bad_rows[:5]}"
            )
        if wl_bounds_bad != 0:
            failures.append(
                f"Found {wl_bounds_bad} wikipedia_lists stints outside dynamic list-title date bounds: {wl_bounds_examples}"
            )
        if wl_cross_comp_bad != 0:
            failures.append(
                f"Found {wl_cross_comp_bad} cross-competition misrouted wikipedia_lists stints (IPL/BPL captains, Burmese, Comilla outside BPL)"
            )
        if wl_orphan_cs != 0:
            failures.append(
                f"Found {wl_orphan_cs} empty orphan wikipedia_lists competition_seasons rows with 0 player_seasons"
            )
        if wl_yw_reg_bad != 0:
            failures.append(
                f"Found {wl_yw_reg_bad} Youth/Women captain leak regression rows (jack-carney / chandimali-samanthi)"
            )
        if wl_t20i_homonym_bad != 0:
            failures.append(
                f"Found {wl_t20i_homonym_bad} T20I homonym/duplicate conflict rows vs full_stats: {wl_t20i_homonym_rows[:5]}"
            )
        if wl_iter4_reg_bad != 0:
            failures.append(
                f"Found {wl_iter4_reg_bad} M8 Iter 4/5/6 regression rows (dab=/hijack/bullet-efn/comment/xi/age/chal2/AUS-VC/prose): {wl_iter4_reg_rows[:5]}"
            )
        if wl_cache_dab_bad:
            failures.append(
                f"Found {len(wl_cache_dab_bad)} row-level dab= birth-year mismatches in .raw_cache: {wl_cache_dab_bad[:5]}"
            )
        if wl_cache_hijack_bad:
            failures.append(
                f"Found {len(wl_cache_hijack_bad)} unlinked-player-cell Notes-hijack DB rows in .raw_cache: {wl_cache_hijack_bad[:5]}"
            )
        if wl_cache_bullet_hijack_bad:
            failures.append(
                f"Found {len(wl_cache_bullet_hijack_bad)} bullet-line comment/citation/ref/media/flag hijack hits in .raw_cache: {wl_cache_bullet_hijack_bad[:5]}"
            )
        if wl_cache_non_person_bad:
            failures.append(
                f"Found {len(wl_cache_non_person_bad)} Track A emitted XI/club non-person links in .raw_cache: {wl_cache_non_person_bad[:5]}"
            )

        # 9.25 M4 Zero Nationality & Gender Regressions
        cur.execute(
            """
            SELECT COUNT(*) FROM persons
            WHERE nationality IN (
              'india', 'PAKISTAN', 'English', 'Australian', 'South African',
              'International XI', 'Young England', 'World XI', 'African XI', 'Asian XI',
              'East Africa', 'Indies', 'St Kitts & Nevis', 'Nevis', 'UAE'
            )
               OR nationality ~ '^[a-z]'
               OR (LENGTH(nationality) >= 2 AND nationality = UPPER(nationality))
            """
        )
        bad_m4_nats = cur.fetchone()[0]
        cur.execute("SELECT nationality FROM persons WHERE slug = 'matthew-vandrau-q6791357'")
        vandrau_row = cur.fetchone()
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            JOIN persons p ON p.id = ps.person_id
            WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
              AND p.gender <> c.gender
            """
        )
        u19_gender_mismatch = cur.fetchone()[0]
        unknown_nat_pct = 100.0 * bio_stats["unknown_nationality"] / max(totals["persons"], 1)
        print(
            f"  M4 Regression Guard            : unknown_nat={bio_stats['unknown_nationality']:,} ({unknown_nat_pct:.1f}%, <=15.0%) "
            f"women={totals['women']:,} (>=4,661) u19_gender_mismatch={u19_gender_mismatch} "
            f"bad_m4_nats={bad_m4_nats} vandrau_nat={vandrau_row[0] if vandrau_row else None!r}"
        )
        if unknown_nat_pct > 15.0:
            failures.append(
                f"M4 unknown_nationality rate regressed above 15.0%: {bio_stats['unknown_nationality']:,}/{totals['persons']:,} ({unknown_nat_pct:.1f}%)"
            )
        # 4,661 = M3 baseline (4,662) minus 1 male U19 cricketer (sameera-de-zoysa-q24006189) corrected from Wikidata P21 typo
        if totals["women"] < 4661:
            failures.append(f"M4 women count regressed below corrected baseline: {totals['women']} < 4,661")
        if u19_gender_mismatch != 0:
            failures.append(f"Found {u19_gender_mismatch} cross-gender rows in ICC U19 World Cup competitions (expected 0)")
        if bad_m4_nats != 0:
            failures.append(f"Found {bad_m4_nats} non-canonical/lowercase/ALL-CAPS/demonym/composite-XI nationalities in persons (expected 0)")
        if not vandrau_row or vandrau_row[0] != "South Africa":
            failures.append(
                f"M4 -born short-description spot-check failed for matthew-vandrau-q6791357: got {vandrau_row}, expected 'South Africa'"
            )

        # 9.26 Tier 5 Permanent White-Box Integrity Invariants
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competitions c ON c.id = ps.competition_id
            WHERE ps.format <> c.format
            """
        )
        t5_fmt_mismatch = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competition_seasons cs ON cs.id = ps.competition_season_id
            WHERE ps.competition_id <> cs.competition_id
               OR ps.season_label <> cs.season_label
            """
        )
        t5_season_meta_mismatch = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_seasons ps
            JOIN competition_seasons cs ON cs.id = ps.competition_season_id
            WHERE (cs.coverage_status = 'roster_only' AND ps.matches > 0)
               OR (cs.coverage_status = 'full_stats' AND ps.matches = 0)
            """
        )
        t5_coverage_match_mismatch = cur.fetchone()[0]
        cur.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM (
                SELECT person_id FROM person_external_ids WHERE source_id = 'cricsheet'
                GROUP BY person_id HAVING COUNT(*) > 1
              ) s1),
              (SELECT COUNT(*) FROM (
                SELECT person_id FROM person_external_ids WHERE source_id = 'wikidata'
                GROUP BY person_id HAVING COUNT(*) > 1
              ) s2),
              (SELECT COUNT(*) FROM person_external_ids
               WHERE source_id = 'cricsheet' AND external_id !~ '^[0-9a-f]{8}$'),
              (SELECT COUNT(*) FROM person_external_ids
               WHERE source_id = 'wikidata' AND external_id !~ '^Q[1-9][0-9]*$')
            """
        )
        t5_multi_cs, t5_multi_wd, t5_bad_cs_hex, t5_bad_wd_qid = cur.fetchone()
        cur.execute(
            """
            SELECT COUNT(*)
            FROM player_career_totals
            WHERE (five_wickets > 0 AND (wickets IS NULL OR five_wickets * 5 > wickets))
               OR (ten_wickets > 0 AND (wickets IS NULL OR ten_wickets * 10 > wickets))
               OR (ten_wickets > 0 AND five_wickets IS NOT NULL AND ten_wickets > five_wickets)
               OR (hundreds > 0 AND ((runs IS NOT NULL AND hundreds * 100 > runs) OR hundreds > matches * 2))
               OR (fifties > 0 AND ((runs IS NOT NULL AND fifties * 50 > runs) OR fifties > matches * 2))
               OR (hundreds IS NOT NULL AND fifties IS NOT NULL AND (hundreds + fifties) > matches * 2)
            """
        )
        t5_impossible_totals = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT source_url
              FROM player_career_totals
              WHERE source_url IS NOT NULL AND source_url <> ''
              GROUP BY source_url
              HAVING COUNT(DISTINCT person_id) > 1
            ) dup_urls
            """
        )
        t5_dup_source_urls = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT source_url
              FROM player_seasons
              WHERE source_id = 'wikipedia'
                AND source_url IS NOT NULL
                AND source_url <> ''
                AND source_url <> 'https://en.wikipedia.org'
              GROUP BY source_url
              HAVING COUNT(DISTINCT person_id) > 1
            ) dup_wiki_stints
            """
        )
        t5_dup_wiki_stint_urls = cur.fetchone()[0]
        print(
            f"  9.26 Tier 5 Integrity Guard    : fmt_mismatch={t5_fmt_mismatch} "
            f"season_meta_mismatch={t5_season_meta_mismatch} cov_match_mismatch={t5_coverage_match_mismatch} "
            f"ext_id_errs={t5_multi_cs + t5_multi_wd + t5_bad_cs_hex + t5_bad_wd_qid} "
            f"impossible_totals={t5_impossible_totals} dup_archive_urls={t5_dup_source_urls} "
            f"dup_wiki_stint_urls={t5_dup_wiki_stint_urls}"
        )
        if t5_fmt_mismatch != 0:
            failures.append(f"Tier 5 Check 9.26: Found {t5_fmt_mismatch} player_seasons with ps.format <> c.format")
        if t5_season_meta_mismatch != 0:
            failures.append(
                f"Tier 5 Check 9.26: Found {t5_season_meta_mismatch} player_seasons with competition_id/season_label mismatch vs competition_seasons"
            )
        if t5_coverage_match_mismatch != 0:
            failures.append(
                f"Tier 5 Check 9.26: Found {t5_coverage_match_mismatch} player_seasons violating roster_only(matches=0)/full_stats(matches>0)"
            )
        if t5_multi_cs != 0 or t5_multi_wd != 0 or t5_bad_cs_hex != 0 or t5_bad_wd_qid != 0:
            failures.append(
                f"Tier 5 Check 9.26: External ID invariant violation (multi_cs={t5_multi_cs}, multi_wd={t5_multi_wd}, bad_cs_hex={t5_bad_cs_hex}, bad_wd_qid={t5_bad_wd_qid})"
            )
        if t5_impossible_totals != 0:
            failures.append(
                f"Tier 5 Check 9.26: Found {t5_impossible_totals} mathematically impossible player_career_totals rows"
            )
        if t5_dup_source_urls != 0:
            failures.append(
                f"Tier 5 Check 9.26: Found {t5_dup_source_urls} cross-person duplicate source_url groups in player_career_totals"
            )
        if t5_dup_wiki_stint_urls != 0:
            failures.append(
                f"Tier 5 Check 9.26: Found {t5_dup_wiki_stint_urls} cross-person duplicate source_url groups in wikipedia player_seasons"
            )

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
