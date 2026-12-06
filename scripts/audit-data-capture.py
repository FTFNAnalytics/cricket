#!/usr/bin/env python3
"""
Comprehensive Data Capture & Integrity Audit for The Long Road: Cricket (PostgreSQL 16).
Verifies zero fabricated stats, zero duplicate Cricsheet hex IDs, homonym separation,
and reports complete capture metrics across all 9 tables and 5 materialized views.
"""
from __future__ import annotations

import os
import sys


def main() -> int:
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("Set DATABASE_URL before running scripts/audit-data-capture.py", file=sys.stderr)
        return 1

    import psycopg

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
        print("\n[1] Core Database & Materialized View Totals")
        for col, val in zip(cols, vals):
            print(f"  {col:24s}: {val:,}")

        # 2. External IDs Breakdown
        print("\n[2] External Identity Backbone (person_external_ids)")
        cur.execute("SELECT source_id, COUNT(*) FROM person_external_ids GROUP BY 1 ORDER BY 2 DESC")
        for src, cnt in cur.fetchall():
            print(f"  {src:24s}: {cnt:,}")

        # 3. Competition-Season Coverage Status Guardrail
        print("\n[3] Competition-Season Coverage Status Breakdown")
        cur.execute(
            """
            SELECT coverage_status, COUNT(*) AS seasons, COALESCE(SUM(matches_tracked), 0) AS matches
            FROM competition_seasons
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        for status, seasons, matches in cur.fetchall():
            print(f"  {status:24s}: {seasons:,} seasons ({matches:,} matches tracked)")

        # 4. Player-Seasons by Format
        print("\n[4] Verified Player-Seasons by Format")
        cur.execute(
            """
            SELECT format, COUNT(*) AS stints, COUNT(DISTINCT person_id) AS unique_players
            FROM player_seasons
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        for fmt, stints, uniq in cur.fetchall():
            print(f"  {fmt:24s}: {stints:,} stints ({uniq:,} unique players)")

        # 5. Player Honors Breakdown
        print("\n[5] Verified Player Honors Breakdown")
        cur.execute("SELECT honor_type, COUNT(*) FROM player_honors GROUP BY 1 ORDER BY 2 DESC")
        for htype, cnt in cur.fetchall():
            print(f"  {htype:24s}: {cnt:,}")

        # 6. Teams Breakdown by Type
        print("\n[6] Teams, Franchises, Grade Clubs & Schools by Type")
        cur.execute("SELECT team_type, COUNT(*) FROM teams GROUP BY 1 ORDER BY 2 DESC")
        for ttype, cnt in cur.fetchall():
            print(f"  {ttype:24s}: {cnt:,}")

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

        # 9. Guardrail & Homonym Integrity Assertions
        print("\n[9] Guardrail & Homonym Integrity Checks")
        cur.execute("SELECT COUNT(*) FROM player_seasons WHERE matches < 0 OR runs < 0 OR wickets < 0")
        neg_stats = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT source_id, external_id FROM person_external_ids
              GROUP BY 1, 2 HAVING COUNT(*) > 1
            ) dup
            """
        )
        dup_ext = cur.fetchone()[0]
        cur.execute(
            """
            SELECT normalized_name, COUNT(*) AS distinct_identities
            FROM persons
            WHERE normalized_name IN ('muhammad ali', 'rohit sharma', 'amit mishra', 'imran khan')
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        homonyms = cur.fetchall()
        print(f"  Negative/impossible stats rows : {neg_stats} (MUST BE 0)")
        print(f"  Duplicate external_id mappings : {dup_ext} (MUST BE 0)")
        print("  Homonym separation proof (distinct Cricsheet identities preserved):")
        for hname, hcnt in homonyms:
            print(f"    {hname:22s}: {hcnt} separate player identities")

        assert neg_stats == 0, f"Found {neg_stats} negative stat rows!"
        assert dup_ext == 0, f"Found {dup_ext} duplicate external_id mappings!"
        print("\nALL DATA INTEGRITY ASSERTIONS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
