#!/usr/bin/env python3
"""
Seed curated pilot metadata (competitions, teams, Grade clubs, schools, flagship players,
Cricsheet external IDs, and honors) into PostgreSQL idempotently.
Safely merges with any pre-existing Cricsheet people.csv rows matched by cricsheet_id,
with hard cricinfo_key collision protection and automatic Cricsheet-data detection to
prevent double-counting hyphenated pilot-seed range stints.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def export_seed_json() -> dict:
    script = """
import { SEED_COMPETITIONS, SEED_TEAMS } from './src/lib/seed-catalog.ts';
import { SEED_PLAYERS } from './src/lib/seed-players.ts';
console.log(JSON.stringify({ competitions: SEED_COMPETITIONS, teams: SEED_TEAMS, players: SEED_PLAYERS }));
"""
    out = subprocess.check_output(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=str(ROOT),
        text=True,
    )
    return json.loads(out)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Idempotently seed curated metadata into PostgreSQL.")
    parser.add_argument(
        "--include-pilot-stints",
        action="store_true",
        help="Force inserting pilot-seed hyphenated seasons & stints even if Cricsheet data exists.",
    )
    return parser.parse_args(argv)


def detect_has_cricsheet_data(cur) -> bool:
    """Return True only when real Cricsheet .zip match bundles have been ingested."""
    cur.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM competition_seasons
            WHERE source_id = 'cricsheet' AND source_url LIKE '%.zip'
        )
        """
    )
    return bool(cur.fetchone()[0])


def verify_no_identity_collision(
    cur,
    *,
    person_id: str,
    slug: str,
    cricsheet_id: str | None,
    cricinfo_id: str | None,
    match_kind: str = "cricsheet",
) -> None:
    """Abort transaction with RuntimeError if the target person already owns conflicting external IDs."""
    if cricsheet_id:
        cur.execute(
            "SELECT external_id FROM person_external_ids WHERE person_id = %s AND source_id = 'cricsheet'",
            (person_id,),
        )
        existing_cricsheet_ids = {str(r[0]) for r in cur.fetchall()}
        if existing_cricsheet_ids and str(cricsheet_id) not in existing_cricsheet_ids:
            raise RuntimeError(
                f"Identity collision guard aborted seed update ({match_kind}) for slug={slug!r} "
                f"(expected cricsheet={cricsheet_id!r}, "
                f"but matched person_id={person_id} has cricsheet={sorted(existing_cricsheet_ids)!r})"
            )

    if cricinfo_id:
        cur.execute(
            "SELECT external_id FROM person_external_ids WHERE person_id = %s AND source_id = 'cricinfo_key'",
            (person_id,),
        )
        existing_cricinfo_ids = {str(r[0]) for r in cur.fetchall()}
        if existing_cricinfo_ids and str(cricinfo_id) not in existing_cricinfo_ids:
            raise RuntimeError(
                f"Identity collision guard aborted seed update ({match_kind}) for slug={slug!r} "
                f"(cricsheet={cricsheet_id!r}, expected cricinfo_key={cricinfo_id!r}, "
                f"but matched person_id={person_id} has cricinfo_key={sorted(existing_cricinfo_ids)!r})"
            )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("Set DATABASE_URL before running scripts/seed-postgres.py", file=sys.stderr)
        return 1

    import psycopg

    data = export_seed_json()
    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        # Detect whether full Cricsheet match data is already populated
        has_cricsheet_data = detect_has_cricsheet_data(cur)
        include_pilot_stints = args.include_pilot_stints or (not has_cricsheet_data)

        # 1. Teams (national teams, franchises, states, counties, grade clubs, schools, academies)
        team_ids: dict[str, str] = {}
        for t in data["teams"]:
            cur.execute(
                """
                INSERT INTO teams (slug, name, short_name, team_type, country, region, board_body, founded_year)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name, region = COALESCE(EXCLUDED.region, teams.region)
                RETURNING id
                """,
                (
                    t["slug"],
                    t["name"],
                    t.get("shortName"),
                    t["teamType"],
                    t["country"],
                    t.get("region"),
                    t.get("boardBody"),
                    t.get("foundedYear"),
                ),
            )
            team_ids[t["slug"]] = str(cur.fetchone()[0])

        # 2. Competitions & Competition Seasons
        comp_ids: dict[str, str] = {}
        comp_season_ids: dict[tuple[str, str], str] = {}
        for c in data["competitions"]:
            cur.execute(
                """
                INSERT INTO competitions (slug, name, short_name, format, gender, tier_level, country, governing_body, official_url, description_md)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name, description_md = EXCLUDED.description_md
                RETURNING id
                """,
                (
                    c["slug"],
                    c["name"],
                    c.get("shortName"),
                    c["format"],
                    c["gender"],
                    c["tierLevel"],
                    c["country"],
                    c.get("governingBody"),
                    c.get("officialUrl"),
                    c.get("description"),
                ),
            )
            cid = str(cur.fetchone()[0])
            comp_ids[c["slug"]] = cid
            if include_pilot_stints:
                for s in c.get("seasons", []):
                    cur.execute(
                        """
                        INSERT INTO competition_seasons (competition_id, season_label, season_start_year, coverage_status, matches_tracked, players_tracked, source_id, source_url)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (competition_id, season_label) DO UPDATE SET coverage_status = EXCLUDED.coverage_status
                        RETURNING id
                        """,
                        (
                            cid,
                            s["seasonLabel"],
                            s["seasonStartYear"],
                            s["coverageStatus"],
                            s.get("matchesTracked", 0),
                            s.get("playersTracked", 0),
                            s.get("sourceId", "cricsheet"),
                            s.get("sourceUrl"),
                        ),
                    )
                    comp_season_ids[(c["slug"], s["seasonLabel"])] = str(cur.fetchone()[0])

        # 3. Players, External IDs, Stints, Honors
        for p in data["players"]:
            ext = p.get("externalIds") or {}
            cricsheet_id = ext.get("cricsheetId")
            cricinfo_id = ext.get("cricinfoId")
            wikidata_id = ext.get("wikidataId")
            existing_pid: str | None = None

            if cricsheet_id:
                cur.execute(
                    "SELECT person_id FROM person_external_ids WHERE source_id = 'cricsheet' AND external_id = %s",
                    (cricsheet_id,),
                )
                row = cur.fetchone()
                if row:
                    existing_pid = str(row[0])

            if existing_pid:
                # Hard collision guard: NEVER overwrite a different human if cricinfo_key disagrees!
                verify_no_identity_collision(
                    cur,
                    person_id=existing_pid,
                    slug=p["slug"],
                    cricsheet_id=cricsheet_id,
                    cricinfo_id=cricinfo_id,
                    match_kind="cricsheet_id",
                )

                cur.execute(
                    """
                    UPDATE persons
                    SET
                      slug = %s,
                      full_name = %s,
                      normalized_name = %s,
                      birth_date = COALESCE(birth_date, %s),
                      birth_city = COALESCE(birth_city, %s),
                      birth_region = COALESCE(%s, birth_region),
                      nationality = CASE WHEN nationality = 'Unknown' THEN %s ELSE nationality END,
                      national_team_codes = CASE
                        WHEN CARDINALITY(national_team_codes) = 0 THEN %s
                        ELSE national_team_codes
                      END,
                      gender = %s,
                      role = %s,
                      batting_hand = COALESCE(%s, batting_hand),
                      bowling_style = COALESCE(%s, bowling_style),
                      is_all_format = (persons.is_all_format OR %s),
                      origin_club_id = COALESCE(origin_club_id, %s),
                      origin_school_id = COALESCE(origin_school_id, %s),
                      updated_at = NOW()
                    WHERE id = %s
                    """,
                    (
                        p["slug"],
                        p["fullName"],
                        p["normalizedName"],
                        p.get("birthDate"),
                        p.get("birthCity"),
                        p.get("birthRegion"),
                        p["nationality"],
                        p.get("nationalTeamCodes", []),
                        p["gender"],
                        p["role"],
                        p.get("battingHand"),
                        p.get("bowlingStyle"),
                        bool(p.get("isAllFormat", False)),
                        team_ids.get(p.get("originClubSlug", "")),
                        team_ids.get(p.get("originSchoolSlug", "")),
                        existing_pid,
                    ),
                )
                pid = existing_pid
            else:
                # Hard collision guard on slug match before ON CONFLICT (slug) DO UPDATE
                cur.execute("SELECT id FROM persons WHERE slug = %s", (p["slug"],))
                slug_row = cur.fetchone()
                if slug_row:
                    verify_no_identity_collision(
                        cur,
                        person_id=str(slug_row[0]),
                        slug=p["slug"],
                        cricsheet_id=cricsheet_id,
                        cricinfo_id=cricinfo_id,
                        match_kind="slug",
                    )

                cur.execute(
                    """
                    INSERT INTO persons (
                      slug, full_name, normalized_name, birth_date, birth_city, birth_region,
                      nationality, national_team_codes, gender, role, batting_hand, bowling_style,
                      is_all_format, origin_club_id, origin_school_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET
                      full_name = EXCLUDED.full_name,
                      origin_club_id = COALESCE(persons.origin_club_id, EXCLUDED.origin_club_id),
                      origin_school_id = COALESCE(persons.origin_school_id, EXCLUDED.origin_school_id),
                      updated_at = NOW()
                    RETURNING id
                    """,
                    (
                        p["slug"],
                        p["fullName"],
                        p["normalizedName"],
                        p.get("birthDate"),
                        p.get("birthCity"),
                        p.get("birthRegion"),
                        p["nationality"],
                        p.get("nationalTeamCodes", []),
                        p["gender"],
                        p["role"],
                        p.get("battingHand"),
                        p.get("bowlingStyle"),
                        bool(p.get("isAllFormat", False)),
                        team_ids.get(p.get("originClubSlug", "")),
                        team_ids.get(p.get("originSchoolSlug", "")),
                    ),
                )
                pid = str(cur.fetchone()[0])

            if cricsheet_id:
                cur.execute(
                    """
                    INSERT INTO person_external_ids (person_id, source_id, external_id, confidence)
                    VALUES (%s, 'cricsheet', %s, 'exact')
                    ON CONFLICT (source_id, external_id) DO NOTHING
                    """,
                    (pid, cricsheet_id),
                )
            if cricinfo_id:
                cur.execute(
                    """
                    INSERT INTO person_external_ids (person_id, source_id, external_id, confidence)
                    VALUES (%s, 'cricinfo_key', %s, 'exact')
                    ON CONFLICT (source_id, external_id) DO NOTHING
                    """,
                    (pid, str(cricinfo_id)),
                )
            if wikidata_id:
                cur.execute(
                    """
                    INSERT INTO person_external_ids (person_id, source_id, external_id, source_url, confidence)
                    SELECT %s, 'wikidata', %s, %s, 'exact'
                    WHERE NOT EXISTS (
                      SELECT 1 FROM person_external_ids WHERE person_id = %s AND source_id = 'wikidata'
                    )
                    ON CONFLICT (source_id, external_id) DO NOTHING
                    """,
                    (pid, wikidata_id, f"https://www.wikidata.org/wiki/{wikidata_id}", pid),
                )

            if include_pilot_stints:
                for st in p.get("stints", []):
                    cid = comp_ids.get(st["competitionSlug"])
                    tid = team_ids.get(st["teamSlug"])
                    if not cid or not tid:
                        continue
                    cs_key = (st["competitionSlug"], st["seasonLabel"])
                    csid = comp_season_ids.get(cs_key)
                    if not csid:
                        cur.execute(
                            """
                            INSERT INTO competition_seasons (competition_id, season_label, season_start_year, coverage_status, source_id)
                            VALUES (%s, %s, %s, %s, %s)
                            ON CONFLICT (competition_id, season_label) DO UPDATE SET coverage_status = EXCLUDED.coverage_status
                            RETURNING id
                            """,
                            (cid, st["seasonLabel"], st["seasonStartYear"], st["coverageStatus"], st.get("sourceId", "cricsheet")),
                        )
                        csid = str(cur.fetchone()[0])
                        comp_season_ids[cs_key] = csid

                    cur.execute(
                        """
                        INSERT INTO player_seasons (
                          person_id, competition_id, competition_season_id, team_id,
                          season_label, season_start_year, format, matches, innings_batted,
                          runs, highest_score, batting_avg, strike_rate, fifties, hundreds,
                          overs_bowled, wickets, bowling_avg, economy, five_wickets, source_id, source_url
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (person_id, competition_season_id, team_id) DO NOTHING
                        """,
                        (
                            pid, cid, csid, tid,
                            st["seasonLabel"], st["seasonStartYear"], st["format"], st.get("matches", 0),
                            st.get("inningsBatted"), st.get("runs"), st.get("highestScore"),
                            st.get("battingAvg"), st.get("strikeRate"), st.get("fifties"), st.get("hundreds"),
                            st.get("oversBowled"), st.get("wickets"), st.get("bowlingAvg"),
                            st.get("economy"), st.get("fiveWickets"), st.get("sourceId", "cricsheet"), st.get("sourceUrl"),
                        ),
                    )

            for h in p.get("honors", []):
                if include_pilot_stints:
                    cur.execute(
                        """
                        INSERT INTO player_honors (person_id, honor_type, title, year, team_or_nation, cap_number, source_id)
                        SELECT %s, %s, %s, %s, %s, %s, %s
                        WHERE NOT EXISTS (
                          SELECT 1 FROM player_honors WHERE person_id = %s AND honor_type = %s AND title = %s
                        )
                        """,
                        (
                            pid, h["honorType"], h["title"], h.get("year"), h.get("teamOrNation"),
                            h.get("capNumber"), h.get("sourceId", "cricsheet"),
                            pid, h["honorType"], h["title"],
                        ),
                    )
                else:
                    if h["honorType"] == "icc_award":
                        cur.execute(
                            """
                            INSERT INTO player_honors (person_id, honor_type, title, year, team_or_nation, cap_number, source_id)
                            SELECT %s, %s, %s, %s, %s, %s, %s
                            WHERE NOT EXISTS (
                              SELECT 1 FROM player_honors WHERE person_id = %s AND honor_type = %s AND title = %s
                            )
                            """,
                            (
                                pid, h["honorType"], h["title"], h.get("year"), h.get("teamOrNation"),
                                h.get("capNumber"), h.get("sourceId", "cricsheet"),
                                pid, h["honorType"], h["title"],
                            ),
                        )
                    elif h["honorType"] == "test_cap" and h.get("capNumber") is not None:
                        cur.execute(
                            """
                            UPDATE player_honors
                            SET cap_number = %s
                            WHERE person_id = %s
                              AND honor_type = 'test_cap'
                              AND cap_number IS NULL
                            """,
                            (h["capNumber"], pid),
                        )

        cur.execute("SELECT refresh_cricket_materialized_views();")
        conn.commit()
        mode = "full pilot bootstrap" if include_pilot_stints else "Cricsheet-safe metadata/bio merge (pilot stints skipped)"
        print(
            f"Seeded {len(data['teams'])} teams, {len(data['competitions'])} competitions, "
            f"and {len(data['players'])} curated profiles into PostgreSQL ({mode}) and refreshed all 6 materialized views."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
