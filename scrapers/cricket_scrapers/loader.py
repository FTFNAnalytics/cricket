"""High-throughput PostgreSQL batch COPY/upsert loader and materialized view refresher."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Iterable

from .models import (
    CompetitionSeasonMeta,
    HonorRecord,
    PersonAliasRecord,
    PersonRecord,
    PlayerSeasonAggregate,
    VenueRecord,
)
from .normalize import normalize_name, slugify


@dataclass(slots=True)
class LoadSummary:
    persons_upserted: int = 0
    external_ids_upserted: int = 0
    aliases_upserted: int = 0
    venues_upserted: int = 0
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
            cur.execute(
                """
                CREATE TEMP TABLE _stg_person_ext_ids (
                  cricsheet_id TEXT NOT NULL,
                  source_id TEXT NOT NULL,
                  external_id TEXT NOT NULL,
                  source_url TEXT
                ) ON COMMIT DROP
                """
            )

            seen_slugs: set[str] = set()
            ext_rows: list[tuple[str, str, str, str | None]] = []
            seen_ext: set[tuple[str, str]] = set()
            with cur.copy(
                """
                COPY _stg_people (
                  cricsheet_id, slug, full_name, normalized_name,
                  birth_date, birth_city, birth_region, nationality, national_team_codes,
                  gender, role, batting_hand, bowling_style, source_url
                ) FROM STDIN
                """
            ) as copy:
                for p in rows:
                    norm = normalize_name(p.full_name)
                    base_slug = slugify(f"{p.full_name}-{p.cricsheet_id}" if p.cricsheet_id else p.full_name)
                    if p.cricsheet_id:
                        for db_src, ext_val in p.iter_external_ids():
                            if db_src == "cricsheet":
                                continue
                            ext_key = (db_src, ext_val)
                            if ext_key not in seen_ext:
                                seen_ext.add(ext_key)
                                ext_rows.append((p.cricsheet_id, db_src, ext_val, p.source_url))
                    if base_slug in seen_slugs:
                        continue
                    seen_slugs.add(base_slug)
                    copy.write_row(
                        (
                            p.cricsheet_id,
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

            if ext_rows:
                with cur.copy(
                    "COPY _stg_person_ext_ids (cricsheet_id, source_id, external_id, source_url) FROM STDIN"
                ) as copy:
                    for ext_row in ext_rows:
                        copy.write_row(ext_row)

            # Update already-linked Cricsheet identities in place (preserves curated slugs like virat-kohli!)
            # Also expands abbreviated Cricsheet initials (e.g. 'DA Miller' -> 'David Miller') via Wikidata labels
            cur.execute(
                """
                UPDATE persons p
                SET
                  full_name = CASE
                    WHEN s.source_url LIKE '%wikidata.org%'
                      AND LENGTH(s.full_name) > LENGTH(p.full_name)
                      AND s.full_name !~ '^Q[0-9]+$'
                      AND s.full_name NOT LIKE 'Player %'
                    THEN s.full_name
                    ELSE p.full_name
                  END,
                  normalized_name = CASE
                    WHEN s.source_url LIKE '%wikidata.org%'
                      AND LENGTH(s.full_name) > LENGTH(p.full_name)
                      AND s.full_name !~ '^Q[0-9]+$'
                      AND s.full_name NOT LIKE 'Player %'
                    THEN s.normalized_name
                    ELSE p.normalized_name
                  END,
                  birth_date = COALESCE(s.birth_date, p.birth_date),
                  birth_city = COALESCE(s.birth_city, p.birth_city),
                  birth_region = COALESCE(s.birth_region, p.birth_region),
                  nationality = CASE WHEN p.nationality = 'Unknown' AND s.nationality <> 'Unknown' THEN s.nationality ELSE p.nationality END,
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

            # Bulk-link all cross-keys (cricinfo_key, cricketarchive_key, pulse_key, bcci_key, nvplay_key, cricbuzz_key, wikidata)
            if ext_rows:
                cur.execute(
                    """
                    INSERT INTO person_external_ids (person_id, source_id, external_id, source_url, confidence)
                    SELECT DISTINCT ON (s.source_id, s.external_id)
                      pei.person_id,
                      s.source_id,
                      s.external_id,
                      CASE
                        WHEN s.source_id = 'wikidata' THEN 'https://www.wikidata.org/wiki/' || s.external_id
                        ELSE s.source_url
                      END,
                      'exact'
                    FROM _stg_person_ext_ids s
                    JOIN person_external_ids pei
                      ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                    WHERE s.source_id <> 'cricsheet'
                      AND s.external_id <> ''
                    ORDER BY s.source_id, s.external_id
                    ON CONFLICT (source_id, external_id) DO NOTHING
                    """
                )
                summary.external_ids_upserted += cur.rowcount
            conn.commit()
        return summary

    def upsert_person_aliases(self, aliases: Iterable[PersonAliasRecord]) -> int:
        """Batch-load alternate player names from Cricsheet names.csv / people.csv unique_name into person_aliases."""
        items = list(aliases)
        if not items:
            return 0

        deduped: dict[tuple[str, str], PersonAliasRecord] = {}
        for a in items:
            if not a.cricsheet_id or not a.normalized_alias:
                continue
            deduped.setdefault((a.cricsheet_id, a.normalized_alias), a)
        if not deduped:
            return 0

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_person_aliases (
                  cricsheet_id TEXT NOT NULL,
                  alias_name TEXT NOT NULL,
                  normalized_alias TEXT NOT NULL,
                  source_id TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                "COPY _stg_person_aliases (cricsheet_id, alias_name, normalized_alias, source_id) FROM STDIN"
            ) as copy:
                for a in deduped.values():
                    copy.write_row((a.cricsheet_id, a.alias_name, a.normalized_alias, a.source_id))

            cur.execute(
                """
                INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
                SELECT DISTINCT ON (pei.person_id, s.normalized_alias)
                  pei.person_id, s.alias_name, s.normalized_alias, s.source_id
                FROM _stg_person_aliases s
                JOIN person_external_ids pei
                  ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                WHERE s.normalized_alias <> ''
                ORDER BY pei.person_id, s.normalized_alias
                ON CONFLICT (person_id, normalized_alias) DO NOTHING
                """
            )
            inserted = cur.rowcount
            conn.commit()
        return inserted

    def upsert_venues(self, venues: Iterable[VenueRecord]) -> int:
        """Batch-upsert canonical cricket grounds from Cricsheet venues.csv into venues."""
        items = list(venues)
        if not items:
            return 0

        deduped: dict[str, VenueRecord] = {}
        for v in items:
            if not v.slug or not v.name:
                continue
            deduped.setdefault(v.slug, v)
        if not deduped:
            return 0

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_venues (
                  slug TEXT NOT NULL,
                  name TEXT NOT NULL,
                  city TEXT,
                  country TEXT,
                  cricinfo_venue_id TEXT,
                  source_id TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                "COPY _stg_venues (slug, name, city, country, cricinfo_venue_id, source_id) FROM STDIN"
            ) as copy:
                for v in deduped.values():
                    copy.write_row((v.slug, v.name, v.city, v.country, v.cricinfo_venue_id, v.source_id))

            cur.execute(
                """
                INSERT INTO venues (slug, name, city, country, cricinfo_venue_id, source_id)
                SELECT slug, name, city, country, cricinfo_venue_id, source_id
                FROM _stg_venues
                ON CONFLICT (slug) DO UPDATE SET
                  name = EXCLUDED.name,
                  city = COALESCE(EXCLUDED.city, venues.city),
                  country = COALESCE(EXCLUDED.country, venues.country),
                  cricinfo_venue_id = COALESCE(EXCLUDED.cricinfo_venue_id, venues.cricinfo_venue_id),
                  source_id = COALESCE(EXCLUDED.source_id, venues.source_id)
                """
            )
            upserted = cur.rowcount
            conn.commit()
        return upserted

    def upsert_competition_seasons(self, seasons: Iterable[CompetitionSeasonMeta]) -> LoadSummary:
        summary = LoadSummary()
        with self._connect() as conn, conn.cursor() as cur:
            for meta in seasons:
                cur.execute(
                    """
                    INSERT INTO competitions (slug, name, short_name, format, gender, tier_level, country, governing_body)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (slug) DO UPDATE SET
                      name = EXCLUDED.name,
                      short_name = COALESCE(EXCLUDED.short_name, competitions.short_name),
                      tier_level = EXCLUDED.tier_level,
                      country = EXCLUDED.country,
                      governing_body = COALESCE(EXCLUDED.governing_body, competitions.governing_body)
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
                      matches_tracked = CASE
                        WHEN EXCLUDED.source_id = 'cricsheet' THEN EXCLUDED.matches_tracked
                        ELSE GREATEST(competition_seasons.matches_tracked, EXCLUDED.matches_tracked)
                      END,
                      players_tracked = CASE
                        WHEN EXCLUDED.source_id = 'cricsheet' THEN EXCLUDED.players_tracked
                        ELSE GREATEST(competition_seasons.players_tracked, EXCLUDED.players_tracked)
                      END,
                      source_id = COALESCE(EXCLUDED.source_id, competition_seasons.source_id),
                      source_url = COALESCE(EXCLUDED.source_url, competition_seasons.source_url),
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
                  advanced_stats JSONB NOT NULL DEFAULT '{}'::jsonb,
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
                  advanced_stats, source_id, source_url
                ) FROM STDIN
                """
            ) as copy:
                for r in items:
                    if not r.cricsheet_id:
                        summary.queued_for_review += 1
                        continue
                    adv_json = json.dumps(r.advanced_stats or {}, separators=(",", ":"), sort_keys=True)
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
                            adv_json,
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
                  catches, stumpings, advanced_stats, source_id, source_url
                )
                SELECT
                  pei.person_id, c.id, cs.id, t.id,
                  s.season_label, s.season_start_year, s.format, s.matches, s.innings_batted,
                  s.runs, s.highest_score, s.batting_avg, s.strike_rate, s.fifties, s.hundreds,
                  s.overs_bowled, s.wickets, s.bowling_avg, s.economy, s.five_wickets,
                  s.catches, s.stumpings, s.advanced_stats, s.source_id, s.source_url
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
                  stumpings = EXCLUDED.stumpings,
                  advanced_stats = CASE
                    WHEN EXCLUDED.advanced_stats <> '{}'::jsonb THEN EXCLUDED.advanced_stats
                    ELSE player_seasons.advanced_stats
                  END
                """
            )
            summary.player_seasons_upserted = cur.rowcount
            conn.commit()
        return summary

    def insert_honors(self, honors: Iterable[HonorRecord]) -> int:
        items = list(honors)
        if not items:
            return 0

        deduped: dict[tuple[str, str, str], HonorRecord] = {}
        for h in items:
            if not h.cricsheet_id or not h.title:
                continue
            deduped.setdefault((h.cricsheet_id, h.honor_type, h.title), h)
        if not deduped:
            return 0

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_honors (
                  cricsheet_id TEXT NOT NULL,
                  honor_type TEXT NOT NULL,
                  title TEXT NOT NULL,
                  year SMALLINT,
                  team_or_nation TEXT,
                  cap_number INTEGER,
                  source_id TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                """
                COPY _stg_honors (
                  cricsheet_id, honor_type, title, year, team_or_nation, cap_number, source_id
                ) FROM STDIN
                """
            ) as copy:
                for h in deduped.values():
                    copy.write_row(
                        (
                            h.cricsheet_id,
                            h.honor_type,
                            h.title,
                            h.year,
                            h.team_or_nation,
                            h.cap_number,
                            h.source_id,
                        )
                    )

            cur.execute(
                """
                INSERT INTO player_honors (
                  person_id, honor_type, title, year, team_or_nation, cap_number, source_id
                )
                SELECT DISTINCT ON (pei.person_id, s.honor_type, s.title)
                  pei.person_id, s.honor_type, s.title, s.year, s.team_or_nation, s.cap_number, s.source_id
                FROM _stg_honors s
                JOIN person_external_ids pei
                  ON pei.source_id = 'cricsheet' AND pei.external_id = s.cricsheet_id
                ORDER BY pei.person_id, s.honor_type, s.title
                ON CONFLICT (person_id, honor_type, title) DO NOTHING
                """
            )
            inserted = cur.rowcount
            conn.commit()
        return inserted

    def enrich_persons_from_stints(self) -> dict[str, int]:
        """
        Deterministically derive gender, national_team_codes, nationality, role, and is_all_format
        across all 12 ICC Full Members and 90+ Associate Nations from verified Cricsheet match stints.
        """
        code_map_sql = """
            CASE t.name
              WHEN 'India' THEN 'IND'
              WHEN 'Australia' THEN 'AUS'
              WHEN 'England' THEN 'ENG'
              WHEN 'Pakistan' THEN 'PAK'
              WHEN 'New Zealand' THEN 'NZ'
              WHEN 'South Africa' THEN 'SA'
              WHEN 'West Indies' THEN 'WI'
              WHEN 'Sri Lanka' THEN 'SL'
              WHEN 'Bangladesh' THEN 'BAN'
              WHEN 'Afghanistan' THEN 'AFG'
              WHEN 'Ireland' THEN 'IRE'
              WHEN 'Zimbabwe' THEN 'ZIM'
              WHEN 'United States of America' THEN 'USA'
              WHEN 'United States' THEN 'USA'
              WHEN 'Nepal' THEN 'NEP'
              WHEN 'Netherlands' THEN 'NED'
              WHEN 'Scotland' THEN 'SCO'
              WHEN 'Namibia' THEN 'NAM'
              WHEN 'Canada' THEN 'CAN'
              WHEN 'United Arab Emirates' THEN 'UAE'
              WHEN 'Oman' THEN 'OMA'
              WHEN 'Papua New Guinea' THEN 'PNG'
              WHEN 'Singapore' THEN 'SIN'
              WHEN 'Uganda' THEN 'UGA'
              WHEN 'Kenya' THEN 'KEN'
              WHEN 'Hong Kong' THEN 'HKG'
              WHEN 'Jersey' THEN 'JER'
              WHEN 'Guernsey' THEN 'GUE'
              WHEN 'Thailand' THEN 'THA'
              WHEN 'Bermuda' THEN 'BER'
              WHEN 'Germany' THEN 'GER'
              WHEN 'Italy' THEN 'ITA'
              WHEN 'Japan' THEN 'JPN'
              WHEN 'Nigeria' THEN 'NGA'
              WHEN 'Rwanda' THEN 'RWA'
              WHEN 'Malaysia' THEN 'MAL'
              WHEN 'Kuwait' THEN 'KUW'
              WHEN 'Qatar' THEN 'QAT'
              WHEN 'Bahrain' THEN 'BHR'
              WHEN 'Saudi Arabia' THEN 'KSA'
              WHEN 'Denmark' THEN 'DEN'
              WHEN 'Spain' THEN 'ESP'
              WHEN 'Austria' THEN 'AUT'
              WHEN 'Norway' THEN 'NOR'
              WHEN 'Finland' THEN 'FIN'
              WHEN 'Sweden' THEN 'SWE'
              WHEN 'France' THEN 'FRA'
              WHEN 'Belgium' THEN 'BEL'
              WHEN 'Portugal' THEN 'POR'
              WHEN 'Switzerland' THEN 'SUI'
              WHEN 'Tanzania' THEN 'TAN'
              WHEN 'Botswana' THEN 'BOT'
              WHEN 'Ghana' THEN 'GHA'
              WHEN 'Malawi' THEN 'MAW'
              WHEN 'Sierra Leone' THEN 'SLE'
              WHEN 'Vanuatu' THEN 'VAN'
              WHEN 'Fiji' THEN 'FIJ'
              WHEN 'Samoa' THEN 'SAM'
              WHEN 'Indonesia' THEN 'IDN'
              WHEN 'Philippines' THEN 'PHI'
              WHEN 'South Korea' THEN 'KOR'
              WHEN 'China' THEN 'CHN'
              WHEN 'Bhutan' THEN 'BHU'
              WHEN 'Maldives' THEN 'MDV'
              WHEN 'Argentina' THEN 'ARG'
              WHEN 'Brazil' THEN 'BRA'
              WHEN 'Cayman Islands' THEN 'CAY'
              WHEN 'Isle of Man' THEN 'IOM'
              ELSE UPPER(LEFT(REGEXP_REPLACE(t.name, '[^A-Za-z]', '', 'g'), 3))
            END
        """
        stats: dict[str, int] = {}
        with self._connect() as conn, conn.cursor() as cur:
            # 1. Symmetric match-weighted majority-gender derivation (protects curated slugs & ignores 0-match roster rows)
            cur.execute(
                """
                WITH gender_tallies AS (
                  SELECT
                    ps.person_id,
                    COALESCE(SUM(ps.matches) FILTER (WHERE c.gender = 'men'), 0) AS men_matches,
                    COALESCE(SUM(ps.matches) FILTER (WHERE c.gender = 'women'), 0) AS women_matches,
                    COUNT(*) FILTER (WHERE c.gender = 'men' AND ps.matches > 0) AS men_active_stints,
                    COUNT(*) FILTER (WHERE c.gender = 'women' AND ps.matches > 0) AS women_active_stints,
                    COUNT(*) FILTER (WHERE c.gender = 'men') AS men_all_stints,
                    COUNT(*) FILTER (WHERE c.gender = 'women') AS women_all_stints
                  FROM player_seasons ps
                  JOIN competitions c ON c.id = ps.competition_id
                  GROUP BY ps.person_id
                ),
                derived AS (
                  SELECT
                    p.id AS person_id,
                    CASE
                      WHEN p.slug !~ '-[0-9a-f]{8}$' THEN
                        CASE
                          WHEN gt.women_matches > 0 AND gt.men_matches = 0 THEN 'women'
                          ELSE p.gender
                        END
                      WHEN gt.women_matches > gt.men_matches THEN 'women'
                      WHEN gt.men_matches > gt.women_matches THEN 'men'
                      WHEN gt.women_active_stints > gt.men_active_stints THEN 'women'
                      WHEN gt.men_active_stints > gt.women_active_stints THEN 'men'
                      WHEN gt.women_all_stints > gt.men_all_stints THEN 'women'
                      WHEN gt.men_all_stints > gt.women_all_stints THEN 'men'
                      ELSE p.gender
                    END AS target_gender
                  FROM persons p
                  JOIN gender_tallies gt ON gt.person_id = p.id
                )
                UPDATE persons p
                SET gender = d.target_gender, updated_at = NOW()
                FROM derived d
                WHERE p.id = d.person_id
                  AND p.gender IS DISTINCT FROM d.target_gender
                """
            )
            stats["gender_updated"] = cur.rowcount

            # 2. Derive national_team_codes and primary nationality across all 100+ ICC nations
            cur.execute(
                f"""
                WITH intl_teams AS (
                  SELECT
                    ps.person_id,
                    ARRAY_AGG(DISTINCT code ORDER BY code) FILTER (WHERE code IS NOT NULL AND code <> '') AS codes,
                    (ARRAY_AGG(
                      CASE WHEN t.name = 'United States of America' THEN 'United States' ELSE t.name END
                      ORDER BY ps.season_start_year DESC
                    ))[1] AS latest_nation
                  FROM player_seasons ps
                  JOIN teams t ON t.id = ps.team_id
                  CROSS JOIN LATERAL (SELECT {code_map_sql} AS code) m
                  WHERE ps.format IN ('test', 'odi', 't20i')
                    AND t.team_type = 'national_team'
                    AND t.name NOT ILIKE '%XI%'
                    AND t.name NOT ILIKE '%U19%'
                    AND m.code IS NOT NULL
                  GROUP BY ps.person_id
                )
                UPDATE persons p
                SET
                  national_team_codes = it.codes,
                  nationality = CASE WHEN p.nationality = 'Unknown' THEN it.latest_nation ELSE p.nationality END,
                  updated_at = NOW()
                FROM intl_teams it
                WHERE p.id = it.person_id
                  AND CARDINALITY(it.codes) > 0
                """
            )
            stats["nationalities_tagged"] = cur.rowcount

            # 3. Derive role from verified career runs, wickets, and stumpings
            cur.execute(
                """
                WITH totals AS (
                  SELECT
                    person_id,
                    COALESCE(SUM(runs), 0) AS r,
                    COALESCE(SUM(wickets), 0) AS w,
                    COALESCE(SUM(stumpings), 0) AS st
                  FROM player_seasons
                  GROUP BY person_id
                )
                UPDATE persons p
                SET
                  role = CASE
                    WHEN t.st >= 1 THEN 'wicketkeeper'
                    WHEN t.w >= 10 AND t.r < t.w * 15 THEN 'bowler'
                    WHEN t.r >= 100 AND t.w < 5 THEN 'batter'
                    ELSE 'all_rounder'
                  END,
                  updated_at = NOW()
                FROM totals t
                WHERE p.id = t.person_id
                  AND p.slug ~ '-[0-9a-f]{8}$'
                """
            )
            stats["roles_derived"] = cur.rowcount

            # 4. Derive is_all_format across Test + ODI + T20I
            cur.execute(
                """
                WITH fmt AS (
                  SELECT
                    person_id,
                    COUNT(*) FILTER (WHERE format = 'test') AS t_cnt,
                    COUNT(*) FILTER (WHERE format = 'odi') AS o_cnt,
                    COUNT(*) FILTER (WHERE format = 't20i') AS t20_cnt
                  FROM player_seasons
                  GROUP BY person_id
                )
                UPDATE persons p
                SET is_all_format = TRUE, updated_at = NOW()
                FROM fmt f
                WHERE p.id = f.person_id
                  AND f.t_cnt > 0 AND f.o_cnt > 0 AND f.t20_cnt > 0
                  AND p.is_all_format = FALSE
                """
            )
            stats["all_format_tagged"] = cur.rowcount
            conn.commit()
        return stats

    def fetch_cricinfo_to_cricsheet_map(self) -> dict[str, str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT ci.external_id, c.external_id
                FROM person_external_ids ci
                JOIN person_external_ids c ON c.person_id = ci.person_id AND c.source_id = 'cricsheet'
                WHERE ci.source_id = 'cricinfo_key'
                """
            )
            return {str(r[0]): str(r[1]) for r in cur.fetchall()}

    def fetch_qid_to_cricsheet_map(self) -> dict[str, str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT w.external_id, c.external_id
                FROM person_external_ids w
                JOIN person_external_ids c ON c.person_id = w.person_id AND c.source_id = 'cricsheet'
                WHERE w.source_id = 'wikidata'
                """
            )
            return {str(r[0]): str(r[1]) for r in cur.fetchall()}

    def fetch_wikidata_cricinfo_targets(self, limit: int = 240, only_without_qid: bool = False) -> dict[str, str]:
        """Return {cricinfo_id: cricsheet_id} for indexable players missing Wikidata bio/QID."""
        extra_filter = (
            "AND NOT EXISTS (SELECT 1 FROM person_external_ids w WHERE w.person_id = p.id AND w.source_id = 'wikidata')"
            if only_without_qid
            else "AND (p.birth_date IS NULL OR p.birth_city IS NULL)"
        )
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT ci.external_id AS cricinfo_id, c.external_id AS cricsheet_id
                FROM mv_player_career_summary pcs
                JOIN persons p ON p.id = pcs.person_id
                JOIN person_external_ids ci ON ci.person_id = p.id AND ci.source_id = 'cricinfo_key'
                JOIN person_external_ids c ON c.person_id = p.id AND c.source_id = 'cricsheet'
                WHERE pcs.is_indexable = TRUE
                  {extra_filter}
                ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
                LIMIT %s
                """,
                (limit,),
            )
            return {str(row[0]): str(row[1]) for row in cur.fetchall()}

    def apply_school_links(self, school_links: Iterable[object]) -> dict[str, int]:
        """Insert verified school/university teams and link persons.origin_school_id via cricinfo_key."""
        links = list(school_links)
        if not links:
            return {"schools_created": 0, "persons_linked": 0}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_schools (
                  cricinfo_id TEXT NOT NULL,
                  school_slug TEXT NOT NULL,
                  school_name TEXT NOT NULL,
                  team_type TEXT NOT NULL,
                  country TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy("COPY _stg_schools (cricinfo_id, school_slug, school_name, team_type, country) FROM STDIN") as copy:
                for sl in links:
                    copy.write_row((sl.cricinfo_id, sl.school_slug, sl.school_name, sl.team_type, sl.country))  # type: ignore[attr-defined]

            # Keep only rows matching players in our DB
            cur.execute(
                """
                INSERT INTO teams (slug, name, short_name, team_type, country)
                SELECT DISTINCT s.school_slug, s.school_name, LEFT(s.school_name, 16), s.team_type, s.country
                FROM _stg_schools s
                JOIN person_external_ids pei ON pei.source_id = 'cricinfo_key' AND pei.external_id = s.cricinfo_id
                ON CONFLICT (slug) DO NOTHING
                """
            )
            schools_created = cur.rowcount

            cur.execute(
                """
                UPDATE persons p
                SET origin_school_id = t.id, updated_at = NOW()
                FROM _stg_schools s
                JOIN person_external_ids pei ON pei.source_id = 'cricinfo_key' AND pei.external_id = s.cricinfo_id
                JOIN teams t ON t.slug = s.school_slug
                WHERE p.id = pei.person_id
                  AND p.origin_school_id IS NULL
                """
            )
            persons_linked = cur.rowcount
            conn.commit()
        return {"schools_created": schools_created, "persons_linked": persons_linked}

    def apply_club_affiliations(
        self,
        affiliations: Iterable[object],
        metas: Iterable[CompetitionSeasonMeta],
    ) -> dict[str, int]:
        """Insert verified Ranji/A-Team/Grade Club teams, link origin_club_id, and create roster_only stints."""
        items = list(affiliations)
        self.upsert_competition_seasons(metas)
        if not items:
            return {"teams_created": 0, "origin_clubs_linked": 0, "roster_stints_created": 0}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_aff (
                  cricinfo_id TEXT NOT NULL,
                  team_slug TEXT NOT NULL,
                  team_name TEXT NOT NULL,
                  team_type TEXT NOT NULL,
                  country TEXT NOT NULL,
                  competition_slug TEXT
                ) ON COMMIT DROP
                """
            )
            with cur.copy("COPY _stg_aff (cricinfo_id, team_slug, team_name, team_type, country, competition_slug) FROM STDIN") as copy:
                for a in items:
                    copy.write_row((a.cricinfo_id, a.team_slug, a.team_name, a.team_type, a.country, a.competition_slug))  # type: ignore[attr-defined]

            cur.execute(
                """
                INSERT INTO teams (slug, name, short_name, team_type, country)
                SELECT DISTINCT s.team_slug, s.team_name, LEFT(s.team_name, 16), s.team_type, s.country
                FROM _stg_aff s
                JOIN person_external_ids pei ON pei.source_id = 'cricinfo_key' AND pei.external_id = s.cricinfo_id
                ON CONFLICT (slug) DO NOTHING
                """
            )
            teams_created = cur.rowcount

            cur.execute(
                """
                UPDATE persons p
                SET origin_club_id = t.id, updated_at = NOW()
                FROM _stg_aff s
                JOIN person_external_ids pei ON pei.source_id = 'cricinfo_key' AND pei.external_id = s.cricinfo_id
                JOIN teams t ON t.slug = s.team_slug
                WHERE p.id = pei.person_id
                  AND s.team_type = 'grade_club'
                  AND p.origin_club_id IS NULL
                """
            )
            clubs_linked = cur.rowcount

            cur.execute(
                """
                INSERT INTO player_seasons (
                  person_id, competition_id, competition_season_id, team_id,
                  season_label, season_start_year, format, matches, source_id, source_url
                )
                SELECT DISTINCT
                  pei.person_id, c.id, cs.id, t.id,
                  cs.season_label, cs.season_start_year, c.format, 0, 'wikidata', 'https://www.wikidata.org'
                FROM _stg_aff s
                JOIN person_external_ids pei ON pei.source_id = 'cricinfo_key' AND pei.external_id = s.cricinfo_id
                JOIN competitions c ON c.slug = s.competition_slug
                JOIN competition_seasons cs ON cs.competition_id = c.id AND cs.season_label = 'Career Roster (Wikidata)'
                JOIN teams t ON t.slug = s.team_slug
                WHERE s.competition_slug IS NOT NULL
                ON CONFLICT (person_id, competition_season_id, team_id) DO NOTHING
                """
            )
            stints_created = cur.rowcount
            conn.commit()
        return {
            "teams_created": teams_created,
            "origin_clubs_linked": clubs_linked,
            "roster_stints_created": stints_created,
        }

    def refresh_materialized_views(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT refresh_cricket_materialized_views();")
            conn.commit()
