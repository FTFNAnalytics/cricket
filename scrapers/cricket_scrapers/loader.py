"""High-throughput PostgreSQL batch COPY/upsert loader and materialized view refresher."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .models import CompetitionSeasonMeta, HonorRecord, PersonRecord, PlayerSeasonAggregate
from .normalize import normalize_name, slugify


@dataclass(slots=True)
class LoadSummary:
    persons_upserted: int = 0
    external_ids_upserted: int = 0
    competitions_upserted: int = 0
    teams_upserted: int = 0
    player_seasons_upserted: int = 0
    honors_inserted: int = 0
    queued_for_review: int = 0


class PostgresLoader:
    """High-throughput COPY + upsert loader into PostgreSQL with materialized view refresh."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg  # type: ignore

        return psycopg.connect(self.database_url)

    def upsert_people(self, people: Iterable[PersonRecord]) -> LoadSummary:
        """
        Batch-loads 15,000+ Cricsheet people records in ~1-2s via temporary staging table + COPY,
        preserving any existing curated slug for a matched Cricsheet hex ID!
        """
        summary = LoadSummary()
        rows = list(people)
        if not rows:
            return summary

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_people (
                  cricsheet_id TEXT,
                  wikidata_id TEXT,
                  slug TEXT NOT NULL,
                  full_name TEXT NOT NULL,
                  normalized_name TEXT NOT NULL,
                  birth_date DATE,
                  birth_city TEXT,
                  birth_region TEXT,
                  nationality TEXT NOT NULL,
                  national_team_codes TEXT[] NOT NULL,
                  gender TEXT NOT NULL,
                  role TEXT NOT NULL,
                  batting_hand TEXT,
                  bowling_style TEXT,
                  source_url TEXT
                ) ON COMMIT DROP
                """
            )

            seen_slugs: set[str] = set()
            with cur.copy(
                """
                COPY _stg_people (
                  cricsheet_id, wikidata_id, slug, full_name, normalized_name,
                  birth_date, birth_city, birth_region, nationality, national_team_codes,
                  gender, role, batting_hand, bowling_style, source_url
                ) FROM STDIN
                """
            ) as copy:
                for p in rows:
                    norm = normalize_name(p.full_name)
                    base_slug = slugify(f"{p.full_name}-{p.cricsheet_id}" if p.cricsheet_id else p.full_name)
                    if base_slug in seen_slugs:
                        continue
                    seen_slugs.add(base_slug)
                    copy.write_row(
                        (
                            p.cricsheet_id,
                            p.external_ids.get("wikidata"),
                            base_slug,
                            p.full_name,
                            norm,
                            p.birth_date,
                            p.birth_city,
                            p.birth_region,
                            p.nationality,
                            p.national_team_codes,
                            p.gender,
                            p.role,
                            p.batting_hand,
                            p.bowling_style,
                            p.source_url,
                        )
                    )

            # Update already-linked Cricsheet identities in place (preserves curated slugs like virat-kohli!)
            cur.execute(
                """
                UPDATE persons p
                SET
                  birth_date = COALESCE(s.birth_date, p.birth_date),
                  birth_city = COALESCE(s.birth_city, p.birth_city),
                  birth_region = COALESCE(s.birth_region, p.birth_region),
                  batting_hand = COALESCE(s.batting_hand, p.batting_hand),
                  bowling_style = COALESCE(s.bowling_style, p.bowling_style),
                  updated_at = NOW()
                FROM _stg_people s
                JOIN person_external_ids pei
                  ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                WHERE p.id = pei.person_id
                """
            )

            # Insert brand-new people not yet linked by cricsheet_id
            cur.execute(
                """
                INSERT INTO persons (
                  slug, full_name, normalized_name, birth_date, birth_city, birth_region,
                  nationality, national_team_codes, gender, role, batting_hand, bowling_style
                )
                SELECT
                  s.slug, s.full_name, s.normalized_name, s.birth_date, s.birth_city, s.birth_region,
                  s.nationality, s.national_team_codes, s.gender, s.role, s.batting_hand, s.bowling_style
                FROM _stg_people s
                LEFT JOIN person_external_ids pei
                  ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                WHERE pei.person_id IS NULL
                ON CONFLICT (slug) DO NOTHING
                """
            )
            summary.persons_upserted = len(seen_slugs)

            # Link Cricsheet external IDs
            cur.execute(
                """
                INSERT INTO person_external_ids (person_id, source_id, external_id, source_url, confidence)
                SELECT p.id, 'cricsheet', s.cricsheet_id, s.source_url, 'exact'
                FROM _stg_people s
                JOIN persons p ON p.slug = s.slug
                WHERE s.cricsheet_id IS NOT NULL
                ON CONFLICT (source_id, external_id) DO NOTHING
                """
            )
            summary.external_ids_upserted += cur.rowcount

            # Link Wikidata external IDs (works for both newly inserted & pre-existing Cricsheet identities)
            cur.execute(
                """
                INSERT INTO person_external_ids (person_id, source_id, external_id, source_url, confidence)
                SELECT pei.person_id, 'wikidata', s.wikidata_id, 'https://www.wikidata.org/wiki/' || s.wikidata_id, 'exact'
                FROM _stg_people s
                JOIN person_external_ids pei
                  ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                WHERE s.wikidata_id IS NOT NULL AND s.wikidata_id <> ''
                ON CONFLICT (source_id, external_id) DO NOTHING
                """
            )
            summary.external_ids_upserted += cur.rowcount
            conn.commit()
        return summary

    def upsert_competition_seasons(self, seasons: Iterable[CompetitionSeasonMeta]) -> LoadSummary:
        summary = LoadSummary()
        with self._connect() as conn, conn.cursor() as cur:
            for meta in seasons:
                cur.execute(
                    """
                    INSERT INTO competitions (slug, name, short_name, format, gender, tier_level, country, governing_body)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name
                    RETURNING id
                    """,
                    (
                        meta.competition_slug,
                        meta.competition_name,
                        meta.short_name,
                        meta.format,
                        meta.gender,
                        meta.tier_level,
                        meta.country,
                        meta.governing_body,
                    ),
                )
                comp_id = cur.fetchone()[0]
                summary.competitions_upserted += 1

                cur.execute(
                    """
                    INSERT INTO competition_seasons (
                      competition_id, season_label, season_start_year, coverage_status,
                      matches_tracked, players_tracked, source_id, source_url
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (competition_id, season_label) DO UPDATE SET
                      coverage_status = EXCLUDED.coverage_status,
                      matches_tracked = GREATEST(competition_seasons.matches_tracked, EXCLUDED.matches_tracked),
                      players_tracked = GREATEST(competition_seasons.players_tracked, EXCLUDED.players_tracked),
                      updated_at = NOW()
                    """,
                    (
                        comp_id,
                        meta.season_label,
                        meta.season_start_year,
                        meta.coverage_status,
                        meta.matches_tracked,
                        meta.players_tracked,
                        meta.source_id,
                        meta.source_url,
                    ),
                )
            conn.commit()
        return summary

    def upsert_player_seasons(self, rows: Iterable[PlayerSeasonAggregate]) -> LoadSummary:
        summary = LoadSummary()
        items = list(rows)
        if not items:
            return summary

        with self._connect() as conn, conn.cursor() as cur:
            # Upsert unique teams first
            unique_teams: dict[str, tuple[str, str, str, str, str]] = {}
            for r in items:
                if r.team_slug not in unique_teams:
                    unique_teams[r.team_slug] = (
                        r.team_slug,
                        r.team_name,
                        r.team_name[:12],
                        r.team_type,
                        r.team_country,
                    )
            for t in unique_teams.values():
                cur.execute(
                    """
                    INSERT INTO teams (slug, name, short_name, team_type, country)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO NOTHING
                    """,
                    t,
                )
            summary.teams_upserted = len(unique_teams)

            cur.execute(
                """
                CREATE TEMP TABLE _stg_player_seasons (
                  cricsheet_id TEXT NOT NULL,
                  competition_slug TEXT NOT NULL,
                  season_label TEXT NOT NULL,
                  season_start_year SMALLINT NOT NULL,
                  team_slug TEXT NOT NULL,
                  format TEXT NOT NULL,
                  matches INTEGER NOT NULL,
                  innings_batted INTEGER,
                  runs INTEGER,
                  highest_score TEXT,
                  batting_avg NUMERIC(6,2),
                  strike_rate NUMERIC(6,2),
                  fifties INTEGER,
                  hundreds INTEGER,
                  overs_bowled NUMERIC(7,1),
                  wickets INTEGER,
                  bowling_avg NUMERIC(6,2),
                  economy NUMERIC(5,2),
                  five_wickets INTEGER,
                  catches INTEGER,
                  stumpings INTEGER,
                  source_id TEXT,
                  source_url TEXT
                ) ON COMMIT DROP
                """
            )

            with cur.copy(
                """
                COPY _stg_player_seasons (
                  cricsheet_id, competition_slug, season_label, season_start_year,
                  team_slug, format, matches, innings_batted, runs, highest_score,
                  batting_avg, strike_rate, fifties, hundreds, overs_bowled,
                  wickets, bowling_avg, economy, five_wickets, catches, stumpings,
                  source_id, source_url
                ) FROM STDIN
                """
            ) as copy:
                for r in items:
                    if not r.cricsheet_id:
                        summary.queued_for_review += 1
                        continue
                    copy.write_row(
                        (
                            r.cricsheet_id,
                            r.competition_slug,
                            r.season_label,
                            r.season_start_year,
                            r.team_slug,
                            r.format,
                            r.matches,
                            r.innings_batted,
                            r.runs,
                            r.highest_score_str,
                            r.batting_avg,
                            r.strike_rate,
                            r.fifties,
                            r.hundreds,
                            r.overs_bowled,
                            r.wickets,
                            r.bowling_avg,
                            r.economy,
                            r.five_wickets,
                            r.catches,
                            r.stumpings,
                            r.source_id,
                            r.source_url,
                        )
                    )

            cur.execute(
                """
                INSERT INTO player_seasons (
                  person_id, competition_id, competition_season_id, team_id,
                  season_label, season_start_year, format, matches, innings_batted,
                  runs, highest_score, batting_avg, strike_rate, fifties, hundreds,
                  overs_bowled, wickets, bowling_avg, economy, five_wickets,
                  catches, stumpings, source_id, source_url
                )
                SELECT
                  pei.person_id, c.id, cs.id, t.id,
                  s.season_label, s.season_start_year, s.format, s.matches, s.innings_batted,
                  s.runs, s.highest_score, s.batting_avg, s.strike_rate, s.fifties, s.hundreds,
                  s.overs_bowled, s.wickets, s.bowling_avg, s.economy, s.five_wickets,
                  s.catches, s.stumpings, s.source_id, s.source_url
                FROM _stg_player_seasons s
                JOIN person_external_ids pei ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                JOIN competitions c ON c.slug = s.competition_slug
                JOIN competition_seasons cs ON cs.competition_id = c.id AND cs.season_label = s.season_label
                JOIN teams t ON t.slug = s.team_slug
                ON CONFLICT (person_id, competition_season_id, team_id) DO UPDATE SET
                  matches = EXCLUDED.matches,
                  innings_batted = EXCLUDED.innings_batted,
                  runs = EXCLUDED.runs,
                  highest_score = EXCLUDED.highest_score,
                  batting_avg = EXCLUDED.batting_avg,
                  strike_rate = EXCLUDED.strike_rate,
                  fifties = EXCLUDED.fifties,
                  hundreds = EXCLUDED.hundreds,
                  overs_bowled = EXCLUDED.overs_bowled,
                  wickets = EXCLUDED.wickets,
                  bowling_avg = EXCLUDED.bowling_avg,
                  economy = EXCLUDED.economy,
                  five_wickets = EXCLUDED.five_wickets,
                  catches = EXCLUDED.catches,
                  stumpings = EXCLUDED.stumpings
                """
            )
            summary.player_seasons_upserted = cur.rowcount
            conn.commit()
        return summary

    def insert_honors(self, honors: Iterable[HonorRecord]) -> int:
        inserted = 0
        with self._connect() as conn, conn.cursor() as cur:
            for h in honors:
                if not h.cricsheet_id:
                    continue
                cur.execute(
                    "SELECT person_id FROM person_external_ids WHERE source_id = 'cricsheet' AND external_id = %s",
                    (h.cricsheet_id,),
                )
                prow = cur.fetchone()
                if not prow:
                    continue
                cur.execute(
                    """
                    INSERT INTO player_honors (person_id, honor_type, title, year, team_or_nation, cap_number, source_id)
                    SELECT %s, %s, %s, %s, %s, %s, %s
                    WHERE NOT EXISTS (
                      SELECT 1 FROM player_honors
                      WHERE person_id = %s AND honor_type = %s AND title = %s
                    )
                    """,
                    (
                        prow[0], h.honor_type, h.title, h.year, h.team_or_nation, h.cap_number, h.source_id,
                        prow[0], h.honor_type, h.title,
                    ),
                )
                inserted += cur.rowcount
            conn.commit()
        return inserted

    def refresh_materialized_views(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT refresh_cricket_materialized_views();")
            conn.commit()
