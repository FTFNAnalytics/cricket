"""High-throughput PostgreSQL batch upserter and materialized view refresher."""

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
    """Batch upserts normalized cricket records into PostgreSQL and refreshes materialized views."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg  # type: ignore

        return psycopg.connect(self.database_url)

    def upsert_people(self, people: Iterable[PersonRecord]) -> LoadSummary:
        summary = LoadSummary()
        with self._connect() as conn, conn.cursor() as cur:
            for p in people:
                norm = normalize_name(p.full_name)
                slug = slugify(f"{p.full_name}-{p.cricsheet_id}" if p.cricsheet_id else p.full_name)
                cur.execute(
                    """
                    INSERT INTO persons (
                      slug, full_name, normalized_name, birth_date, birth_city, birth_region,
                      nationality, national_team_codes, gender, role, batting_hand, bowling_style
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET
                      birth_date = COALESCE(EXCLUDED.birth_date, persons.birth_date),
                      birth_city = COALESCE(EXCLUDED.birth_city, persons.birth_city),
                      birth_region = COALESCE(EXCLUDED.birth_region, persons.birth_region),
                      batting_hand = COALESCE(EXCLUDED.batting_hand, persons.batting_hand),
                      bowling_style = COALESCE(EXCLUDED.bowling_style, persons.bowling_style),
                      updated_at = NOW()
                    RETURNING id
                    """,
                    (
                        slug,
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
                    ),
                )
                person_id = cur.fetchone()[0]
                summary.persons_upserted += 1

                ext_map = dict(p.external_ids)
                if p.cricsheet_id:
                    ext_map["cricsheet"] = p.cricsheet_id
                for src, ext_id in ext_map.items():
                    if src not in {"cricsheet", "wikidata"}:
                        continue
                    cur.execute(
                        """
                        INSERT INTO person_external_ids (person_id, source_id, external_id, source_url, confidence)
                        VALUES (%s, %s, %s, %s, 'exact')
                        ON CONFLICT (source_id, external_id) DO NOTHING
                        """,
                        (person_id, src, ext_id, p.source_url),
                    )
                    summary.external_ids_upserted += 1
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
        with self._connect() as conn, conn.cursor() as cur:
            for r in rows:
                if not r.cricsheet_id:
                    summary.queued_for_review += 1
                    continue
                cur.execute(
                    "SELECT person_id FROM person_external_ids WHERE source_id = 'cricsheet' AND external_id = %s",
                    (r.cricsheet_id,),
                )
                prow = cur.fetchone()
                if not prow:
                    summary.queued_for_review += 1
                    continue
                person_id = prow[0]

                cur.execute(
                    """
                    INSERT INTO teams (slug, name, short_name, team_type, country)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name
                    RETURNING id
                    """,
                    (r.team_slug, r.team_name, r.team_name[:12], r.team_type, r.team_country),
                )
                team_id = cur.fetchone()[0]
                summary.teams_upserted += 1

                cur.execute(
                    """
                    SELECT c.id, cs.id
                    FROM competitions c
                    JOIN competition_seasons cs ON cs.competition_id = c.id
                    WHERE c.slug = %s AND cs.season_label = %s
                    """,
                    (r.competition_slug, r.season_label),
                )
                crow = cur.fetchone()
                if not crow:
                    continue
                comp_id, comp_season_id = crow

                cur.execute(
                    """
                    INSERT INTO player_seasons (
                      person_id, competition_id, competition_season_id, team_id,
                      season_label, season_start_year, format, matches, innings_batted,
                      runs, highest_score, batting_avg, strike_rate, fifties, hundreds,
                      overs_bowled, wickets, bowling_avg, economy, five_wickets,
                      catches, stumpings, source_id, source_url
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                    """,
                    (
                        person_id,
                        comp_id,
                        comp_season_id,
                        team_id,
                        r.season_label,
                        r.season_start_year,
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
                    ),
                )
                summary.player_seasons_upserted += 1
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
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (prow[0], h.honor_type, h.title, h.year, h.team_or_nation, h.cap_number, h.source_id),
                )
                inserted += 1
            conn.commit()
        return inserted

    def refresh_materialized_views(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT refresh_cricket_materialized_views();")
            conn.commit()
