"""High-throughput PostgreSQL batch COPY/upsert loader, deterministic resolver integration & MV refresher."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Any, Iterable

from .models import (
    CareerTotalsRecord,
    CompetitionSeasonMeta,
    EXTERNAL_SOURCE_MAP,
    HonorRecord,
    InfoboxClubStintRecord,
    InfoboxEnrichmentRecord,
    InternationalCapRecord,
    PersonAliasRecord,
    PersonRecord,
    PlayerSeasonAggregate,
    VenueRecord,
)
from .normalize import (
    CANONICAL_BATTING_HANDS,
    CANONICAL_BOWLING_STYLES,
    CANONICAL_CRICKET_NATIONS,
    CAP_NATION_ALIASES,
    PARTITION_AMBIGUOUS_STATES,
    TEAM_CODE_TO_NATION,
    TEAM_NAME_TO_CODE,
    UK_UMBRELLA_STATES,
    normalize_name,
    should_expand_full_name,
    should_expand_wikipedia_name,
)
from .resolver import ExistingPerson, ResolutionQueueItem, ResolverIndex


def build_team_code_map_sql() -> str:
    """Build deterministic SQL CASE mapping from canonical TEAM_NAME_TO_CODE (zero silent 3-letter collisions)."""
    clauses: list[str] = []
    for name, code in sorted(TEAM_NAME_TO_CODE.items()):
        esc_name = name.replace("'", "''")
        esc_code = code.replace("'", "''")
        clauses.append(f"WHEN '{esc_name}' THEN '{esc_code}'")
    joined = "\n              ".join(clauses)
    return f"CASE t.name\n              {joined}\n              ELSE NULL\n            END"


# Matches deterministic expansion slugs (-<hex8>, -q<num>, -ci<num>, -ca<num>) OR exclusive
# bare-slug expansion rows (wikipedia_lists / internet_archive_pd / wikisource_pd) lacking any
# cricsheet/wikidata anchor. Guaranteed FALSE for all 41 curated pilot-seed cricsheet rows and
# unverified-stub-cricketer (0 external IDs), without altering any existing live URL/slug.
NON_CURATED_PERSON_SQL = """(
  p.slug ~ '-(?:[0-9a-f]{8}|q[1-9][0-9]*|ci[0-9]+|ca[0-9]+)$'
  OR (
    EXISTS (
      SELECT 1 FROM person_external_ids pei_exp
      WHERE pei_exp.person_id = p.id
        AND pei_exp.source_id IN ('wikipedia_lists', 'internet_archive_pd', 'wikisource_pd')
    )
    AND NOT EXISTS (
      SELECT 1 FROM person_external_ids pei_cur
      WHERE pei_cur.person_id = p.id
        AND pei_cur.source_id IN ('cricsheet', 'wikidata')
    )
  )
)"""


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
    """High-throughput COPY + upsert loader into PostgreSQL with deterministic identity resolution."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg  # type: ignore

        return psycopg.connect(self.database_url)

    def _load_resolver_index(self, cur: Any) -> ResolverIndex:
        cur.execute(
            """
            WITH stint_stats AS (
              SELECT
                person_id,
                (COALESCE(SUM(matches), 0) > 0 OR BOOL_OR(source_id = 'icc_official')) AS has_gender_lock,
                MIN(season_start_year) FILTER (WHERE matches > 0 AND season_start_year > 1800) AS first_yr,
                MAX(season_start_year) FILTER (WHERE matches > 0 AND season_start_year > 1800) AS last_yr
              FROM player_seasons
              WHERE matches > 0 OR source_id = 'icc_official'
              GROUP BY person_id
            )
            SELECT
              p.id::text,
              p.slug,
              p.full_name,
              p.normalized_name,
              p.birth_date,
              p.nationality,
              p.gender,
              COALESCE(ss.has_gender_lock, FALSE) AS has_active_matches,
              ss.first_yr,
              ss.last_yr
            FROM persons p
            LEFT JOIN stint_stats ss ON ss.person_id = p.id
            """
        )
        by_pid: dict[str, ExistingPerson] = {}
        for row in cur.fetchall():
            pid = str(row[0])
            bdate = row[4]
            by_pid[pid] = ExistingPerson(
                person_id=pid,
                slug=str(row[1]),
                full_name=str(row[2]),
                normalized_name=str(row[3]),
                birth_date=bdate,
                birth_year=bdate.year if bdate else None,
                nationality=row[5],
                gender=str(row[6]),
                has_active_matches=bool(row[7]),
                first_season_year=int(row[8]) if row[8] is not None else None,
                last_season_year=int(row[9]) if row[9] is not None else None,
            )

        cur.execute("SELECT person_id::text, source_id, external_id FROM person_external_ids")
        for pid_raw, src, ext in cur.fetchall():
            cand = by_pid.get(str(pid_raw))
            if cand is None:
                continue
            s = str(src)
            v = str(ext)
            cand.external_ids.add((s, v))
            if s == "cricsheet":
                cand.cricsheet_id = v.lower()
            elif s == "wikidata":
                cand.wikidata_qid = v.upper()

        cur.execute(
            """
            SELECT external_id
            FROM entity_resolution_queue
            WHERE source_id = 'wikidata'
              AND status = 'pending'
              AND notes LIKE 'multi_qid_external_id_collision:%'
              AND external_id IS NOT NULL
            """
        )
        blocked_qids = {str(r[0]).strip().upper() for r in cur.fetchall() if r and r[0]}

        return ResolverIndex(by_pid.values(), blocked_collision_qids=blocked_qids)

    def _insert_erq_items(self, cur: Any, items: list[ResolutionQueueItem]) -> int:
        if not items:
            return 0
        cur.execute(
            """
            CREATE TEMP TABLE _stg_erq (
              source_id TEXT NOT NULL,
              external_id TEXT,
              raw_name TEXT NOT NULL,
              candidate_person_ids UUID[] NOT NULL,
              match_score REAL NOT NULL,
              notes TEXT
            ) ON COMMIT DROP
            """
        )
        with cur.copy(
            """
            COPY _stg_erq (
              source_id, external_id, raw_name, candidate_person_ids, match_score, notes
            ) FROM STDIN
            """
        ) as copy:
            for item in items:
                src = EXTERNAL_SOURCE_MAP.get((item.source_id or "").strip().lower(), item.source_id or "wikidata")
                copy.write_row(
                    (
                        src,
                        item.external_id,
                        item.raw_name,
                        item.candidate_person_ids,
                        float(item.match_score),
                        item.notes,
                    )
                )

        cur.execute(
            """
            INSERT INTO entity_resolution_queue (
              source_id, external_id, raw_name, candidate_person_ids, match_score, status, notes
            )
            SELECT DISTINCT ON (s.source_id, COALESCE(s.external_id, ''), s.raw_name)
              s.source_id, s.external_id, s.raw_name, s.candidate_person_ids, s.match_score, 'pending', s.notes
            FROM _stg_erq s
            WHERE NOT EXISTS (
              SELECT 1 FROM entity_resolution_queue eq
              WHERE eq.status = 'pending'
                AND eq.source_id = s.source_id
                AND COALESCE(eq.external_id, '') = COALESCE(s.external_id, '')
                AND eq.raw_name = s.raw_name
            )
            ORDER BY s.source_id, COALESCE(s.external_id, ''), s.raw_name
            """
        )
        return cur.rowcount

    def enqueue_resolution_items(self, items: Iterable[ResolutionQueueItem]) -> int:
        """Idempotently persist pending entity_resolution_queue items without duplicating existing pending rows."""
        item_list = list(items)
        if not item_list:
            return 0
        with self._connect() as conn, conn.cursor() as cur:
            inserted = self._insert_erq_items(cur, item_list)
            conn.commit()
        return inserted

    def upsert_people(self, people: Iterable[PersonRecord]) -> LoadSummary:
        """
        Generalized multi-key deterministic batch upsert via ResolverIndex:
          cricsheet -> wikidata -> cricinfo_key -> cricketarchive_key.
        Preserves curated slugs, expands abbreviated initials safely, updates gender only on 0-match
        non-curated rows, routes collisions/conflicts to entity_resolution_queue with zero silent merges.
        """
        summary = LoadSummary()
        rows = list(people)
        if not rows:
            return summary

        with self._connect() as conn, conn.cursor() as cur:
            index = self._load_resolver_index(cur)
            batch_res = index.resolve_batch(rows)

            ext_rows: list[tuple[str, str, str, str | None]] = []
            seen_ext: set[tuple[str, str]] = set()

            # 1. Apply matched updates
            if batch_res.updates:
                cur.execute(
                    """
                    CREATE TEMP TABLE _stg_people_updates (
                      person_id UUID NOT NULL,
                      full_name TEXT NOT NULL,
                      normalized_name TEXT NOT NULL,
                      expand_name BOOLEAN NOT NULL,
                      birth_date DATE,
                      birth_city TEXT,
                      birth_region TEXT,
                      nationality TEXT NOT NULL,
                      national_team_codes TEXT[] NOT NULL,
                      gender TEXT NOT NULL,
                      gender_verified BOOLEAN NOT NULL,
                      has_active_matches BOOLEAN NOT NULL,
                      batting_hand TEXT,
                      bowling_style TEXT,
                      origin_school_slug TEXT,
                      origin_club_slug TEXT
                    ) ON COMMIT DROP
                    """
                )
                with cur.copy(
                    """
                    COPY _stg_people_updates (
                      person_id, full_name, normalized_name, expand_name,
                      birth_date, birth_city, birth_region, nationality, national_team_codes,
                      gender, gender_verified, has_active_matches, batting_hand, bowling_style,
                      origin_school_slug, origin_club_slug
                    ) FROM STDIN
                    """
                ) as copy:
                    for pid, rec in batch_res.updates:
                        existing = index.by_person_id[pid]
                        expand = should_expand_full_name(
                            existing.slug,
                            existing.full_name,
                            rec.full_name,
                            rec.source_id,
                            rec.source_url,
                        )
                        copy.write_row(
                            (
                                pid,
                                rec.full_name,
                                normalize_name(rec.full_name),
                                expand,
                                rec.birth_date,
                                rec.birth_city,
                                rec.birth_region,
                                rec.nationality,
                                rec.national_team_codes,
                                rec.gender,
                                rec.gender_verified,
                                existing.has_active_matches,
                                rec.batting_hand,
                                rec.bowling_style,
                                rec.origin_school_slug,
                                rec.origin_club_slug,
                            )
                        )
                        for db_src, ext_val in rec.iter_external_ids():
                            key = (db_src, ext_val)
                            if key not in seen_ext:
                                seen_ext.add(key)
                                ext_rows.append((pid, db_src, ext_val, rec.source_url))

                cur.execute(
                    f"""
                    UPDATE persons p
                    SET
                      full_name = CASE WHEN s.expand_name THEN s.full_name ELSE p.full_name END,
                      normalized_name = CASE WHEN s.expand_name THEN s.normalized_name ELSE p.normalized_name END,
                      gender = CASE
                        WHEN s.gender_verified
                          AND NOT s.has_active_matches
                          AND {NON_CURATED_PERSON_SQL}
                        THEN s.gender
                        ELSE p.gender
                      END,
                      birth_date = CASE
                        WHEN NOT {NON_CURATED_PERSON_SQL}
                        THEN COALESCE(p.birth_date, s.birth_date)
                        ELSE COALESCE(s.birth_date, p.birth_date)
                      END,
                      birth_city = CASE
                        WHEN NOT {NON_CURATED_PERSON_SQL}
                        THEN COALESCE(p.birth_city, s.birth_city)
                        ELSE COALESCE(s.birth_city, p.birth_city)
                      END,
                      birth_region = COALESCE(s.birth_region, p.birth_region),
                      nationality = CASE
                        WHEN p.nationality = 'Unknown' AND s.nationality <> 'Unknown' THEN s.nationality
                        WHEN p.nationality IN (
                          'United Kingdom', 'United Kingdom of Great Britain and Ireland',
                          'Kingdom of Great Britain', 'Great Britain'
                        )
                          AND s.nationality NOT IN (
                            'United Kingdom', 'United Kingdom of Great Britain and Ireland',
                            'Kingdom of Great Britain', 'Great Britain', 'British Raj', 'West Indies Federation'
                          )
                          AND s.nationality NOT ILIKE '%olympic%'
                        THEN s.nationality
                        WHEN (
                          p.nationality IN (
                            'Kingdom of the Netherlands',
                            'Kingdom of Denmark', 'United States of America',
                            'People''s Republic of China', 'Swaziland', 'British Raj',
                            'Dominion of India', 'Dominion of Pakistan',
                            'West Indies Federation', 'Turks and Caicos Island', 'St Helena'
                          )
                          OR p.nationality ILIKE '%olympic%'
                          OR (
                            CARDINALITY(p.national_team_codes) = 0
                            AND p.nationality = 'England'
                            AND s.nationality IN ('Wales', 'Scotland', 'Ireland')
                          )
                          OR (
                            CARDINALITY(p.national_team_codes) = 0
                            AND p.nationality IN (
                              'Jamaica', 'Barbados', 'Guyana', 'British Guiana',
                              'Trinidad and Tobago', 'Saint Lucia', 'Antigua and Barbuda',
                              'Saint Vincent and the Grenadines', 'Dominica', 'Grenada',
                              'Saint Kitts and Nevis'
                            )
                          )
                        )
                          AND s.nationality NOT IN (
                            'Unknown', 'United Kingdom', 'United Kingdom of Great Britain and Ireland',
                            'Kingdom of Great Britain', 'Great Britain', 'British Raj', 'West Indies Federation'
                          )
                          AND s.nationality NOT ILIKE '%olympic%'
                        THEN s.nationality
                        ELSE p.nationality
                      END,
                      national_team_codes = CASE
                        WHEN CARDINALITY(s.national_team_codes) > 0 THEN ARRAY(
                          SELECT DISTINCT x
                          FROM UNNEST(p.national_team_codes || s.national_team_codes) AS x
                          WHERE x IS NOT NULL AND x <> ''
                          ORDER BY x
                        )
                        ELSE p.national_team_codes
                      END,
                      batting_hand = CASE
                        WHEN NOT {NON_CURATED_PERSON_SQL}
                        THEN COALESCE(p.batting_hand, s.batting_hand)
                        ELSE COALESCE(s.batting_hand, p.batting_hand)
                      END,
                      bowling_style = CASE
                        WHEN NOT {NON_CURATED_PERSON_SQL}
                        THEN COALESCE(p.bowling_style, s.bowling_style)
                        ELSE COALESCE(s.bowling_style, p.bowling_style)
                      END,
                      origin_school_id = COALESCE(
                        p.origin_school_id,
                        (SELECT t.id FROM teams t WHERE t.slug = s.origin_school_slug LIMIT 1)
                      ),
                      origin_club_id = COALESCE(
                        p.origin_club_id,
                        (SELECT t.id FROM teams t WHERE t.slug = s.origin_club_slug LIMIT 1)
                      ),
                      updated_at = NOW()
                    FROM _stg_people_updates s
                    WHERE p.id = s.person_id
                    """
                )

            # 2. Insert net-new persons (including <name>-q<num> Wikidata-only pros)
            if batch_res.inserts:
                cur.execute(
                    """
                    CREATE TEMP TABLE _stg_people_inserts (
                      id UUID NOT NULL,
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
                      origin_school_slug TEXT,
                      origin_club_slug TEXT
                    ) ON COMMIT DROP
                    """
                )
                with cur.copy(
                    """
                    COPY _stg_people_inserts (
                      id, slug, full_name, normalized_name,
                      birth_date, birth_city, birth_region, nationality, national_team_codes,
                      gender, role, batting_hand, bowling_style, origin_school_slug, origin_club_slug
                    ) FROM STDIN
                    """
                ) as copy:
                    for new_pid, new_slug, rec in batch_res.inserts:
                        copy.write_row(
                            (
                                new_pid,
                                new_slug,
                                rec.full_name,
                                normalize_name(rec.full_name),
                                rec.birth_date,
                                rec.birth_city,
                                rec.birth_region,
                                rec.nationality,
                                rec.national_team_codes,
                                rec.gender,
                                rec.role,
                                rec.batting_hand,
                                rec.bowling_style,
                                rec.origin_school_slug,
                                rec.origin_club_slug,
                            )
                        )
                        for db_src, ext_val in rec.iter_external_ids():
                            key = (db_src, ext_val)
                            if key not in seen_ext:
                                seen_ext.add(key)
                                ext_rows.append((new_pid, db_src, ext_val, rec.source_url))

                cur.execute(
                    """
                    INSERT INTO persons (
                      id, slug, full_name, normalized_name, birth_date, birth_city, birth_region,
                      nationality, national_team_codes, gender, role, batting_hand, bowling_style,
                      origin_school_id, origin_club_id
                    )
                    SELECT
                      s.id, s.slug, s.full_name, s.normalized_name, s.birth_date, s.birth_city, s.birth_region,
                      s.nationality, s.national_team_codes, s.gender, s.role, s.batting_hand, s.bowling_style,
                      ts.id, tc.id
                    FROM _stg_people_inserts s
                    LEFT JOIN teams ts ON ts.slug = s.origin_school_slug
                    LEFT JOIN teams tc ON tc.slug = s.origin_club_slug
                    ON CONFLICT (slug) DO NOTHING
                    """
                )

            summary.persons_upserted = len(batch_res.updates) + len(batch_res.inserts)

            # 3. Bulk-link ALL external IDs uniformly for both Cricsheet and non-Cricsheet persons
            if ext_rows:
                cur.execute(
                    """
                    CREATE TEMP TABLE _stg_person_ext_ids (
                      person_id UUID NOT NULL,
                      source_id TEXT NOT NULL,
                      external_id TEXT NOT NULL,
                      source_url TEXT
                    ) ON COMMIT DROP
                    """
                )
                with cur.copy(
                    "COPY _stg_person_ext_ids (person_id, source_id, external_id, source_url) FROM STDIN"
                ) as copy:
                    for ext_row in ext_rows:
                        copy.write_row(ext_row)

                cur.execute(
                    """
                    INSERT INTO person_external_ids (person_id, source_id, external_id, source_url, confidence)
                    SELECT DISTINCT ON (s.source_id, s.external_id)
                      s.person_id,
                      s.source_id,
                      s.external_id,
                      CASE
                        WHEN s.source_id = 'wikidata' THEN 'https://www.wikidata.org/wiki/' || s.external_id
                        ELSE s.source_url
                      END,
                      'exact'
                    FROM _stg_person_ext_ids s
                    JOIN persons p ON p.id = s.person_id
                    WHERE s.external_id <> ''
                      AND NOT (s.source_id = 'cricsheet' AND s.external_id !~ '^[0-9a-f]{8}$')
                      AND NOT (s.source_id = 'wikidata' AND s.external_id !~ '^Q[1-9][0-9]*$')
                    ORDER BY s.source_id, s.external_id
                    ON CONFLICT (source_id, external_id) DO NOTHING
                    """
                )
                summary.external_ids_upserted = cur.rowcount

            # 4. Idempotently queue collisions/conflicts in entity_resolution_queue
            if batch_res.queue_items:
                self._insert_erq_items(cur, batch_res.queue_items)
                summary.queued_for_review = len(batch_res.queue_items)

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
                    copy.write_row((a.cricsheet_id.strip().lower(), a.alias_name, a.normalized_alias, a.source_id))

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

    def fetch_venues_for_enrichment(self) -> list[dict[str, str | None]]:
        """Fetch venues (slug, name, city, cricinfo_venue_id) for Wikidata CC0 country enrichment."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT slug, name, city, cricinfo_venue_id
                FROM venues
                ORDER BY slug ASC
                """
            )
            return [
                {
                    "slug": str(slug),
                    "name": str(name),
                    "city": str(city) if city is not None else None,
                    "cricinfo_venue_id": str(cricinfo_venue_id) if cricinfo_venue_id is not None else None,
                }
                for slug, name, city, cricinfo_venue_id in cur.fetchall()
            ]

    def apply_venue_countries(self, updates: dict[str, tuple[str, str | None]]) -> int:
        """
        Idempotently update venues.country (and venues.city ONLY where currently NULL)
        without altering source_id. Returns exact count of modified rows (0 on re-run).
        """
        rows: list[tuple[str, str, str | None]] = []
        for slug, (country, city) in sorted(updates.items()):
            clean_slug = (slug or "").strip()
            clean_country = (country or "").strip()
            clean_city = (city or "").strip() or None
            if not clean_slug or not clean_country:
                continue
            rows.append((clean_slug, clean_country, clean_city))
        if not rows:
            return 0

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_venue_countries (
                  slug TEXT NOT NULL,
                  country TEXT NOT NULL,
                  city TEXT
                ) ON COMMIT DROP
                """
            )
            with cur.copy("COPY _stg_venue_countries (slug, country, city) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)

            cur.execute(
                """
                UPDATE venues v
                SET country = s.country,
                    city = COALESCE(v.city, s.city)
                FROM _stg_venue_countries s
                WHERE v.slug = s.slug
                  AND (
                    v.country IS DISTINCT FROM s.country
                    OR (v.city IS NULL AND s.city IS NOT NULL)
                  )
                """
            )
            updated = cur.rowcount
            conn.commit()
        return updated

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
                      coverage_status = CASE
                        WHEN competition_seasons.coverage_status = 'full_stats' OR EXCLUDED.coverage_status = 'full_stats' THEN 'full_stats'
                        WHEN competition_seasons.coverage_status = 'matchday_sheets' OR EXCLUDED.coverage_status = 'matchday_sheets' THEN 'matchday_sheets'
                        WHEN competition_seasons.coverage_status = 'roster_only' OR EXCLUDED.coverage_status = 'roster_only' THEN 'roster_only'
                        ELSE EXCLUDED.coverage_status
                      END,
                      matches_tracked = CASE
                        WHEN EXCLUDED.source_id = 'cricsheet' THEN EXCLUDED.matches_tracked
                        ELSE GREATEST(competition_seasons.matches_tracked, EXCLUDED.matches_tracked)
                      END,
                      players_tracked = CASE
                        WHEN EXCLUDED.source_id = 'cricsheet' THEN EXCLUDED.players_tracked
                        ELSE GREATEST(competition_seasons.players_tracked, EXCLUDED.players_tracked)
                      END,
                      source_id = CASE
                        WHEN competition_seasons.coverage_status = 'full_stats' AND EXCLUDED.coverage_status <> 'full_stats'
                          THEN competition_seasons.source_id
                        ELSE COALESCE(EXCLUDED.source_id, competition_seasons.source_id)
                      END,
                      source_url = CASE
                        WHEN competition_seasons.coverage_status = 'full_stats' AND EXCLUDED.coverage_status <> 'full_stats'
                          THEN competition_seasons.source_url
                        ELSE COALESCE(EXCLUDED.source_url, competition_seasons.source_url)
                      END,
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
                  cricsheet_id TEXT,
                  wikidata_qid TEXT,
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
                  source_url TEXT,
                  external_id TEXT
                ) ON COMMIT DROP
                """
            )

            with cur.copy(
                """
                COPY _stg_player_seasons (
                  cricsheet_id, wikidata_qid, competition_slug, season_label, season_start_year,
                  team_slug, format, matches, innings_batted, runs, highest_score,
                  batting_avg, strike_rate, fifties, hundreds, overs_bowled,
                  wickets, bowling_avg, economy, five_wickets, catches, stumpings,
                  advanced_stats, source_id, source_url, external_id
                ) FROM STDIN
                """
            ) as copy:
                for r in items:
                    cs_id = r.cricsheet_id.strip().lower() if r.cricsheet_id else None
                    wd_qid = r.wikidata_qid.strip().upper() if r.wikidata_qid else None
                    ext_id = r.external_id.strip() if r.external_id else None
                    if not cs_id and not wd_qid and not ext_id:
                        summary.queued_for_review += 1
                        continue
                    adv_json = json.dumps(r.advanced_stats or {}, separators=(",", ":"), sort_keys=True)
                    is_empty_roster = (
                        r.matches == 0
                        and r.source_id != "cricsheet"
                        and r.innings_batted == 0
                        and r.runs == 0
                        and r.wickets == 0
                        and r.catches == 0
                        and r.stumpings == 0
                    )
                    if is_empty_roster:
                        copy.write_row(
                            (
                                cs_id,
                                wd_qid,
                                r.competition_slug,
                                r.season_label,
                                r.season_start_year,
                                r.team_slug,
                                r.format,
                                0,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                adv_json,
                                r.source_id,
                                r.source_url,
                                ext_id,
                            )
                        )
                    else:
                        copy.write_row(
                            (
                                cs_id,
                                wd_qid,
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
                                ext_id,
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
                SELECT DISTINCT ON (COALESCE(pei_cs.person_id, pei_wd.person_id, pei_ext.person_id), cs.id, t.id)
                  COALESCE(pei_cs.person_id, pei_wd.person_id, pei_ext.person_id),
                  c.id, cs.id, t.id,
                  s.season_label, s.season_start_year, c.format, s.matches, s.innings_batted,
                  s.runs, s.highest_score, s.batting_avg, s.strike_rate, s.fifties, s.hundreds,
                  s.overs_bowled, s.wickets, s.bowling_avg, s.economy, s.five_wickets,
                  s.catches, s.stumpings, s.advanced_stats, s.source_id, s.source_url
                FROM _stg_player_seasons s
                LEFT JOIN person_external_ids pei_cs
                  ON pei_cs.source_id = 'cricsheet' AND pei_cs.external_id = s.cricsheet_id
                LEFT JOIN person_external_ids pei_wd
                  ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                LEFT JOIN person_external_ids pei_ext
                  ON pei_ext.source_id = s.source_id AND pei_ext.external_id = s.external_id
                JOIN persons p
                  ON p.id = COALESCE(pei_cs.person_id, pei_wd.person_id, pei_ext.person_id)
                JOIN competitions c ON c.slug = s.competition_slug
                JOIN competition_seasons cs ON cs.competition_id = c.id AND cs.season_label = s.season_label
                JOIN teams t ON t.slug = s.team_slug
                WHERE (
                  s.matches > 0
                  OR (
                    p.gender = c.gender
                    AND cs.coverage_status = 'roster_only'
                    AND NOT EXISTS (
                      SELECT 1
                      FROM player_seasons ps_ex
                      JOIN competition_seasons cs_ex ON cs_ex.id = ps_ex.competition_season_id
                      WHERE ps_ex.person_id = p.id
                        AND ps_ex.competition_id = c.id
                        AND ps_ex.team_id = t.id
                        AND cs_ex.coverage_status IN ('full_stats', 'matchday_sheets')
                    )
                  )
                )
                ORDER BY COALESCE(pei_cs.person_id, pei_wd.person_id, pei_ext.person_id), cs.id, t.id, s.matches DESC
                ON CONFLICT (person_id, competition_season_id, team_id) DO UPDATE SET
                  format = EXCLUDED.format,
                  matches = GREATEST(player_seasons.matches, EXCLUDED.matches),
                  innings_batted = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.innings_batted ELSE player_seasons.innings_batted END,
                  runs = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.runs ELSE player_seasons.runs END,
                  highest_score = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.highest_score ELSE player_seasons.highest_score END,
                  batting_avg = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.batting_avg ELSE player_seasons.batting_avg END,
                  strike_rate = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.strike_rate ELSE player_seasons.strike_rate END,
                  fifties = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.fifties ELSE player_seasons.fifties END,
                  hundreds = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.hundreds ELSE player_seasons.hundreds END,
                  overs_bowled = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.overs_bowled ELSE player_seasons.overs_bowled END,
                  wickets = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.wickets ELSE player_seasons.wickets END,
                  bowling_avg = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.bowling_avg ELSE player_seasons.bowling_avg END,
                  economy = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.economy ELSE player_seasons.economy END,
                  five_wickets = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.five_wickets ELSE player_seasons.five_wickets END,
                  catches = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.catches ELSE player_seasons.catches END,
                  stumpings = CASE WHEN EXCLUDED.matches > 0 OR player_seasons.matches = 0 THEN EXCLUDED.stumpings ELSE player_seasons.stumpings END,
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
            cs_id = h.cricsheet_id.strip().lower() if h.cricsheet_id else None
            wd_qid = h.wikidata_qid.strip().upper() if h.wikidata_qid else None
            anchor = cs_id or wd_qid
            if not anchor or not h.title:
                continue
            deduped.setdefault((anchor, h.honor_type, h.title), h)
        if not deduped:
            return 0

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_honors (
                  cricsheet_id TEXT,
                  wikidata_qid TEXT,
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
                  cricsheet_id, wikidata_qid, honor_type, title, year, team_or_nation, cap_number, source_id
                ) FROM STDIN
                """
            ) as copy:
                for h in deduped.values():
                    copy.write_row(
                        (
                            h.cricsheet_id.strip().lower() if h.cricsheet_id else None,
                            h.wikidata_qid.strip().upper() if h.wikidata_qid else None,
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
                SELECT DISTINCT ON (COALESCE(pei_cs.person_id, pei_wd.person_id), s.honor_type, s.title)
                  COALESCE(pei_cs.person_id, pei_wd.person_id),
                  s.honor_type, s.title, s.year, s.team_or_nation, s.cap_number, s.source_id
                FROM _stg_honors s
                LEFT JOIN person_external_ids pei_cs
                  ON pei_cs.source_id = 'cricsheet' AND pei_cs.external_id = s.cricsheet_id
                LEFT JOIN person_external_ids pei_wd
                  ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                WHERE COALESCE(pei_cs.person_id, pei_wd.person_id) IS NOT NULL
                ORDER BY COALESCE(pei_cs.person_id, pei_wd.person_id), s.honor_type, s.title
                ON CONFLICT (person_id, honor_type, title) DO NOTHING
                """
            )
            inserted = cur.rowcount
            conn.commit()
        return inserted

    def enrich_persons_from_stints(self, *, skip_roles: bool = False) -> dict[str, int]:
        """
        Deterministically derive gender, national_team_codes, normalized nationality, role, and is_all_format
        across all 12 ICC Full Members and 90+ Associate Nations from verified match stints without
        reverting Wikidata P21 gender or overwriting populated roles with 0-match roster_only stints.
        """
        code_map_sql = build_team_code_map_sql()
        stats: dict[str, int] = {}
        with self._connect() as conn, conn.cursor() as cur:
            # 1. Symmetric match-weighted majority-gender derivation
            # Never reverts Wikidata P21='women' back to 'men' due to 0-match roster_only stints!
            cur.execute(
                f"""
                WITH gender_tallies AS (
                  SELECT
                    ps.person_id,
                    COALESCE(SUM(ps.matches) FILTER (WHERE c.gender = 'men'), 0) AS men_matches,
                    COALESCE(SUM(ps.matches) FILTER (WHERE c.gender = 'women'), 0) AS women_matches,
                    COUNT(*) FILTER (WHERE c.gender = 'men' AND ps.matches > 0) AS men_active_stints,
                    COUNT(*) FILTER (WHERE c.gender = 'women' AND ps.matches > 0) AS women_active_stints,
                    COUNT(*) FILTER (WHERE ps.source_id = 'icc_official' AND c.gender = 'men') AS men_u19_stints,
                    COUNT(*) FILTER (WHERE ps.source_id = 'icc_official' AND c.gender = 'women') AS women_u19_stints,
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
                      WHEN NOT {NON_CURATED_PERSON_SQL} THEN
                        CASE
                          WHEN gt.women_matches > 0 AND gt.men_matches = 0 THEN 'women'
                          ELSE p.gender
                        END
                      WHEN gt.women_matches > gt.men_matches THEN 'women'
                      WHEN gt.men_matches > gt.women_matches THEN 'men'
                      WHEN gt.women_active_stints > gt.men_active_stints THEN 'women'
                      WHEN gt.men_active_stints > gt.women_active_stints THEN 'men'
                      WHEN gt.men_u19_stints > 0 AND gt.women_all_stints = 0 THEN 'men'
                      WHEN gt.women_u19_stints > 0 AND gt.men_all_stints = 0 THEN 'women'
                      WHEN gt.women_all_stints > 0 AND gt.men_all_stints = 0 THEN 'women'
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
                      CASE t.name
                        WHEN 'United States of America' THEN 'United States'
                        WHEN 'Swaziland' THEN 'Eswatini'
                        WHEN 'St Helena' THEN 'Saint Helena'
                        WHEN 'Turks and Caicos Island' THEN 'Turks and Caicos Islands'
                        ELSE t.name
                      END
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
                  nationality = CASE
                    WHEN p.nationality IN (
                      'Unknown', 'United Kingdom', 'United Kingdom of Great Britain and Ireland',
                      'Kingdom of Great Britain', 'Kingdom of the Netherlands', 'Kingdom of Denmark',
                      'United States of America', 'People''s Republic of China', 'Swaziland',
                      'British Raj', 'Dominion of India', 'Dominion of Pakistan',
                      'St Helena', 'Turks and Caicos Island'
                    )
                    THEN it.latest_nation
                    ELSE p.nationality
                  END,
                  updated_at = NOW()
                FROM intl_teams it
                WHERE p.id = it.person_id
                  AND CARDINALITY(it.codes) > 0
                  AND (
                    p.national_team_codes IS DISTINCT FROM it.codes
                    OR (
                      p.nationality IN (
                        'Unknown', 'United Kingdom', 'United Kingdom of Great Britain and Ireland',
                        'Kingdom of Great Britain', 'Kingdom of the Netherlands', 'Kingdom of Denmark',
                        'United States of America', 'People''s Republic of China', 'Swaziland',
                        'British Raj', 'Dominion of India', 'Dominion of Pakistan',
                        'St Helena', 'Turks and Caicos Island'
                      )
                      AND p.nationality IS DISTINCT FROM it.latest_nation
                    )
                  )
                """
            )
            stats["nationalities_tagged"] = cur.rowcount

            # 2c. Backfill Unknown nationality (leaving national_team_codes strictly test/odi/t20i)
            # from unambiguous single national-team ICC List A / FC tournaments.
            cur.execute(
                """
                WITH icc_nat AS (
                  SELECT
                    ps.person_id,
                    (ARRAY_AGG(
                      CASE t.name
                        WHEN 'United States of America' THEN 'United States'
                        WHEN 'Swaziland' THEN 'Eswatini'
                        WHEN 'St Helena' THEN 'Saint Helena'
                        WHEN 'Turks and Caicos Island' THEN 'Turks and Caicos Islands'
                        ELSE t.name
                      END
                    ))[1] AS nation
                  FROM player_seasons ps
                  JOIN teams t ON t.id = ps.team_id
                  JOIN competitions c ON c.id = ps.competition_id
                  WHERE c.slug IN ('icc-world-cricket-league', 'icc-cwc-challenge-league', 'icc-intercontinental-cup')
                    AND t.team_type = 'national_team'
                    AND t.name NOT ILIKE '%XI%'
                    AND t.name NOT ILIKE '%U19%'
                    AND t.name <> 'Barbados'
                  GROUP BY ps.person_id
                  HAVING COUNT(DISTINCT t.name) = 1
                )
                UPDATE persons p
                SET nationality = i.nation,
                    updated_at = NOW()
                FROM icc_nat i
                WHERE p.id = i.person_id
                  AND (p.nationality IS NULL OR p.nationality = 'Unknown')
                  AND p.nationality IS DISTINCT FROM i.nation
                """
            )
            stats["icc_list_a_nat_filled"] = cur.rowcount

            # 2b. Resolve UK umbrella nationalities that have a single unambiguous UK domestic country in player_seasons
            cur.execute(
                """
                WITH uk_dom AS (
                  SELECT
                    ps.person_id,
                    ARRAY_AGG(DISTINCT t.country) FILTER (
                      WHERE t.country IN ('England', 'Scotland', 'Ireland', 'Wales')
                    ) AS uk_countries
                  FROM player_seasons ps
                  JOIN teams t ON t.id = ps.team_id
                  GROUP BY ps.person_id
                )
                UPDATE persons p
                SET nationality = u.uk_countries[1], updated_at = NOW()
                FROM uk_dom u
                WHERE p.id = u.person_id
                  AND p.nationality IN ('United Kingdom', 'United Kingdom of Great Britain and Ireland', 'Kingdom of Great Britain')
                  AND CARDINALITY(u.uk_countries) = 1
                """
            )
            stats["uk_domestic_resolved"] = cur.rowcount

            # 2c. Canonicalize remaining political/historical aliases & uncapped CWI Caribbean territories
            cur.execute(
                """
                UPDATE persons
                SET
                  nationality = CASE nationality
                    WHEN 'Kingdom of the Netherlands' THEN 'Netherlands'
                    WHEN 'Kingdom of Denmark' THEN 'Denmark'
                    WHEN 'People''s Republic of China' THEN 'China'
                    WHEN 'United States of America' THEN 'United States'
                    WHEN 'Swaziland' THEN 'Eswatini'
                    WHEN 'The Gambia' THEN 'Gambia'
                    WHEN 'The Bahamas' THEN 'Bahamas'
                    WHEN 'Dominion of India' THEN 'India'
                    WHEN 'Dominion of Pakistan' THEN 'Pakistan'
                    WHEN 'United Kingdom of Great Britain and Ireland' THEN 'Unknown'
                    WHEN 'Kingdom of Great Britain' THEN 'Unknown'
                    WHEN 'British Raj' THEN 'British India'
                    WHEN 'West Indies Federation' THEN 'West Indies'
                    WHEN 'St Helena' THEN 'Saint Helena'
                    WHEN 'Turks and Caicos Island' THEN 'Turks and Caicos Islands'
                    ELSE nationality
                  END,
                  updated_at = NOW()
                WHERE nationality IN (
                  'Kingdom of the Netherlands', 'Kingdom of Denmark', 'People''s Republic of China',
                  'United States of America', 'Swaziland', 'The Gambia', 'The Bahamas',
                  'Dominion of India', 'Dominion of Pakistan',
                  'United Kingdom of Great Britain and Ireland', 'Kingdom of Great Britain', 'British Raj',
                  'West Indies Federation', 'St Helena', 'Turks and Caicos Island'
                )
                """
            )
            stats["nationality_aliases_normalized"] = cur.rowcount

            cur.execute(
                """
                UPDATE persons
                SET nationality = 'West Indies', updated_at = NOW()
                WHERE CARDINALITY(national_team_codes) = 0
                  AND nationality IN (
                    'Jamaica', 'Barbados', 'Guyana', 'British Guiana',
                    'Trinidad and Tobago', 'Saint Lucia', 'Antigua and Barbuda',
                    'Saint Vincent and the Grenadines', 'Dominica', 'Grenada',
                    'Saint Kitts and Nevis'
                  )
                """
            )
            stats["cwi_territories_normalized"] = cur.rowcount

            # 3. Derive role using Refined V2 statistical classifier (skip curated slugs AND Wikipedia-enriched
            #    players so standalone `cli.py enrich` never clobbers verified Wikipedia infobox roles!)
            if skip_roles:
                stats["roles_derived"] = 0
            else:
                stats["roles_derived"] = self._run_role_v2_update(
                    cur,
                    exclude_qids=None,
                    skip_wikipedia_enriched=True,
                )

            # 4. Derive is_all_format across Test + ODI + T20I
            cur.execute(
                """
                WITH fmt AS (
                  SELECT
                    person_id,
                    COUNT(*) FILTER (WHERE format = 'test' AND matches > 0) AS t_cnt,
                    COUNT(*) FILTER (WHERE format = 'odi' AND matches > 0) AS o_cnt,
                    COUNT(*) FILTER (WHERE format = 't20i' AND matches > 0) AS t20_cnt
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

    def sync_associate_national_team_codes(self, country_to_code: dict[str, str]) -> dict[str, int]:
        """
        Deterministically backfill national_team_codes for Associate Nation players lacking codes
        (zero fabricated stats/matches) and return live Associate coverage metrics.
        """
        stats: dict[str, int] = {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_assoc_codes (
                  country TEXT NOT NULL,
                  code TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy("COPY _stg_assoc_codes (country, code) FROM STDIN") as copy:
                for country, code in sorted(country_to_code.items()):
                    copy.write_row((country, code))

            cur.execute(
                """
                UPDATE persons p
                SET national_team_codes = ARRAY[a.code], updated_at = NOW()
                FROM _stg_assoc_codes a
                WHERE p.nationality = a.country
                  AND CARDINALITY(p.national_team_codes) = 0
                """
            )
            stats["codes_backfilled"] = cur.rowcount

            assoc_codes = sorted(set(country_to_code.values()))
            cur.execute(
                """
                SELECT
                  COUNT(DISTINCT code) AS associate_nations_tracked,
                  COUNT(DISTINCT p.id) AS associate_players_total
                FROM persons p, UNNEST(p.national_team_codes) AS code
                WHERE code = ANY(%s)
                """,
                (assoc_codes,),
            )
            nations_tracked, total_players = cur.fetchone()
            stats["associate_nations_tracked"] = int(nations_tracked or 0)
            stats["associate_players_total"] = int(total_players or 0)

            cur.execute(
                """
                SELECT
                  COUNT(*) FILTER (WHERE is_indexable) AS indexable_players,
                  COUNT(*) FILTER (WHERE franchise_t20_matches > 0) AS breakthroughs
                FROM mv_player_career_summary
                WHERE national_team_codes && %s::text[]
                """,
                (assoc_codes,),
            )
            idx_players, breakthroughs = cur.fetchone()
            stats["associate_indexable_players"] = int(idx_players or 0)
            stats["associate_breakthroughs"] = int(breakthroughs or 0)
            conn.commit()
        return stats

    def fetch_external_id_maps(self) -> dict[str, dict[str, str]]:
        """Return {source_id: {external_id: person_id}} across cricsheet, wikidata, cricinfo_key, cricketarchive_key."""
        result: dict[str, dict[str, str]] = {
            "cricsheet": {},
            "wikidata": {},
            "cricinfo_key": {},
            "cricketarchive_key": {},
        }
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT source_id, external_id, person_id::text
                FROM person_external_ids
                WHERE source_id IN ('cricsheet', 'wikidata', 'cricinfo_key', 'cricketarchive_key')
                """
            )
            for src, ext, pid in cur.fetchall():
                result[str(src)][str(ext)] = str(pid)
        return result

    def fetch_qid_to_person_id_map(self) -> dict[str, str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT external_id, person_id::text FROM person_external_ids WHERE source_id = 'wikidata'")
            return {str(r[0]): str(r[1]) for r in cur.fetchall()}

    def fetch_all_wikidata_qids(self) -> set[str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT external_id FROM person_external_ids WHERE source_id = 'wikidata'")
            return {str(r[0]) for r in cur.fetchall()}

    def fetch_blocked_collision_qids(self) -> set[str]:
        """Return Wikidata QIDs currently quarantined as pending multi_qid_external_id_collision in ERQ."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT external_id
                FROM entity_resolution_queue
                WHERE source_id = 'wikidata'
                  AND status = 'pending'
                  AND notes LIKE 'multi_qid_external_id_collision:%'
                  AND external_id IS NOT NULL
                """
            )
            return {str(r[0]).upper() for r in cur.fetchall() if r[0]}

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

    def fetch_cricketarchive_to_cricsheet_map(self) -> dict[str, str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT ca.external_id, c.external_id
                FROM person_external_ids ca
                JOIN person_external_ids c ON c.person_id = ca.person_id AND c.source_id = 'cricsheet'
                WHERE ca.source_id = 'cricketarchive_key'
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

    def fetch_existing_db_context_for_wikidata(self) -> tuple[set[str], dict[str, dict[str, Any]]]:
        """
        Return (existing_cricinfo_ids, db_ctx) keyed by qid, 'ci:<cid>', and 'ca:<ca>' so bulk Wikidata
        nationality normalization uses existing DB national_team_codes & UK domestic team countries,
        and preserves the 19 young Cricsheet players whose Wikidata items lack P106=Q12299841.
        """
        existing_cids: set[str] = set()
        ctx_by_pid: dict[str, dict[str, Any]] = {}
        db_ctx: dict[str, dict[str, Any]] = {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH dom_countries AS (
                  SELECT
                    ps.person_id,
                    ARRAY_AGG(DISTINCT t.country) FILTER (
                      WHERE t.country IS NOT NULL
                        AND t.country <> ''
                        AND t.country <> 'Global'
                        AND t.slug NOT IN ('glamorgan', 'marylebone-cricket-club')
                    ) AS countries,
                    ARRAY_AGG(DISTINCT t.slug) FILTER (
                      WHERE t.slug IS NOT NULL AND t.slug <> ''
                    ) AS slugs
                  FROM player_seasons ps
                  JOIN teams t ON t.id = ps.team_id
                  GROUP BY ps.person_id
                )
                SELECT
                  p.id::text,
                  p.nationality,
                  p.national_team_codes,
                  COALESCE(dc.countries, ARRAY[]::text[]),
                  COALESCE(dc.slugs, ARRAY[]::text[])
                FROM persons p
                LEFT JOIN dom_countries dc ON dc.person_id = p.id
                """
            )
            for pid_raw, nat, ntc, dom_c, dom_slugs in cur.fetchall():
                ctx_by_pid[str(pid_raw)] = {
                    "existing_nationality": nat,
                    "national_team_codes": list(ntc or ()),
                    "db_domestic_countries": list(dom_c or ()),
                    "db_domestic_slugs": list(dom_slugs or ()),
                }

            cur.execute(
                """
                SELECT person_id::text, source_id, external_id
                FROM person_external_ids
                WHERE source_id IN ('wikidata', 'cricinfo_key', 'cricketarchive_key')
                """
            )
            for pid_raw, src, ext in cur.fetchall():
                ctx = ctx_by_pid.get(str(pid_raw))
                if not ctx:
                    continue
                s = str(src)
                v = str(ext)
                if s == "cricinfo_key":
                    existing_cids.add(v)
                    db_ctx.setdefault(f"ci:{v}", ctx)
                elif s == "cricketarchive_key":
                    db_ctx.setdefault(f"ca:{v}", ctx)
                elif s == "wikidata":
                    db_ctx.setdefault(v.upper(), ctx)
        return existing_cids, db_ctx

    def fetch_wikidata_cricinfo_targets(
        self,
        limit: int | None = 240,
        only_without_qid: bool = False,
    ) -> dict[str, str]:
        """Return {cricinfo_id: cricsheet_id} for ALL players (including non-indexable) missing Wikidata bio/QID."""
        extra_filter = (
            "AND NOT EXISTS (SELECT 1 FROM person_external_ids w WHERE w.person_id = p.id AND w.source_id = 'wikidata')"
            if only_without_qid
            else (
                "AND (p.birth_date IS NULL OR p.birth_city IS NULL OR p.birth_region IS NULL "
                "OR p.nationality IN ('Unknown', 'United Kingdom', 'Kingdom of the Netherlands', "
                "'Kingdom of Denmark', 'United States of America') "
                "OR p.full_name ~ '^[A-Z]{1,6}\\.? ')"
            )
        )
        limit_clause = "LIMIT %s" if (limit is not None and limit > 0) else ""
        params = (limit,) if limit_clause else ()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT ci.external_id AS cricinfo_id, c.external_id AS cricsheet_id
                FROM persons p
                LEFT JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
                JOIN person_external_ids ci ON ci.person_id = p.id AND ci.source_id = 'cricinfo_key'
                JOIN person_external_ids c ON c.person_id = p.id AND c.source_id = 'cricsheet'
                WHERE TRUE
                  {extra_filter}
                ORDER BY COALESCE(pcs.total_matches, 0) DESC, p.slug ASC
                {limit_clause}
                """,
                params,
            )
            return {str(row[0]): str(row[1]) for row in cur.fetchall()}

    def apply_school_links(self, school_links: Iterable[object]) -> dict[str, int]:
        """Insert verified school/university teams and link persons.origin_school_id via wikidata or cricinfo_key."""
        links = list(school_links)
        if not links:
            return {"schools_created": 0, "persons_linked": 0}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_schools (
                  wikidata_qid TEXT,
                  cricinfo_id TEXT,
                  school_slug TEXT NOT NULL,
                  school_name TEXT NOT NULL,
                  team_type TEXT NOT NULL,
                  country TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                "COPY _stg_schools (wikidata_qid, cricinfo_id, school_slug, school_name, team_type, country) FROM STDIN"
            ) as copy:
                for sl in links:
                    wd_qid = getattr(sl, "wikidata_qid", None)
                    ci_id = getattr(sl, "cricinfo_id", None)
                    copy.write_row(
                        (
                            wd_qid.strip().upper() if isinstance(wd_qid, str) and wd_qid.strip() else None,
                            ci_id.strip() if isinstance(ci_id, str) and ci_id.strip() else None,
                            sl.school_slug,  # type: ignore[attr-defined]
                            sl.school_name,  # type: ignore[attr-defined]
                            sl.team_type,  # type: ignore[attr-defined]
                            sl.country,  # type: ignore[attr-defined]
                        )
                    )

            cur.execute(
                """
                INSERT INTO teams (slug, name, short_name, team_type, country)
                SELECT DISTINCT s.school_slug, s.school_name, LEFT(s.school_name, 16), s.team_type, s.country
                FROM _stg_schools s
                LEFT JOIN person_external_ids pei_wd
                  ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                LEFT JOIN person_external_ids pei_ci
                  ON pei_ci.source_id = 'cricinfo_key' AND pei_ci.external_id = s.cricinfo_id
                WHERE COALESCE(pei_wd.person_id, pei_ci.person_id) IS NOT NULL
                ON CONFLICT (slug) DO NOTHING
                """
            )
            schools_created = cur.rowcount

            cur.execute(
                """
                WITH resolved AS (
                  SELECT DISTINCT ON (COALESCE(pei_wd.person_id, pei_ci.person_id))
                    COALESCE(pei_wd.person_id, pei_ci.person_id) AS person_id,
                    t.id AS team_id
                  FROM _stg_schools s
                  LEFT JOIN person_external_ids pei_wd
                    ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                  LEFT JOIN person_external_ids pei_ci
                    ON pei_ci.source_id = 'cricinfo_key' AND pei_ci.external_id = s.cricinfo_id
                  JOIN teams t ON t.slug = s.school_slug
                  WHERE COALESCE(pei_wd.person_id, pei_ci.person_id) IS NOT NULL
                  ORDER BY COALESCE(pei_wd.person_id, pei_ci.person_id), (s.team_type = 'university'), s.school_slug
                )
                UPDATE persons p
                SET origin_school_id = r.team_id, updated_at = NOW()
                FROM resolved r
                WHERE p.id = r.person_id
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
        """
        Insert verified county/state/domestic/university/MCC/A-Team/U19/grade club teams,
        link origin_club_id deterministically, and create format='first_class' roster_only stints
        (skipping redundant roster_only rows when full_stats already exists for the same person/comp/team).
        """
        items = list(affiliations)
        self.upsert_competition_seasons(metas)
        if not items:
            return {"teams_created": 0, "origin_clubs_linked": 0, "roster_stints_created": 0}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_aff (
                  wikidata_qid TEXT,
                  cricinfo_id TEXT,
                  team_slug TEXT NOT NULL,
                  team_name TEXT NOT NULL,
                  team_type TEXT NOT NULL,
                  country TEXT NOT NULL,
                  competition_slug TEXT
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                """
                COPY _stg_aff (
                  wikidata_qid, cricinfo_id, team_slug, team_name, team_type, country, competition_slug
                ) FROM STDIN
                """
            ) as copy:
                for a in items:
                    wd_qid = getattr(a, "wikidata_qid", None)
                    ci_id = getattr(a, "cricinfo_id", None)
                    copy.write_row(
                        (
                            wd_qid.strip().upper() if isinstance(wd_qid, str) and wd_qid.strip() else None,
                            ci_id.strip() if isinstance(ci_id, str) and ci_id.strip() else None,
                            a.team_slug,  # type: ignore[attr-defined]
                            a.team_name,  # type: ignore[attr-defined]
                            a.team_type,  # type: ignore[attr-defined]
                            a.country,  # type: ignore[attr-defined]
                            a.competition_slug,  # type: ignore[attr-defined]
                        )
                    )

            cur.execute(
                """
                INSERT INTO teams (slug, name, short_name, team_type, country)
                SELECT DISTINCT s.team_slug, s.team_name, LEFT(s.team_name, 16), s.team_type, s.country
                FROM _stg_aff s
                LEFT JOIN person_external_ids pei_wd
                  ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                LEFT JOIN person_external_ids pei_ci
                  ON pei_ci.source_id = 'cricinfo_key' AND pei_ci.external_id = s.cricinfo_id
                WHERE COALESCE(pei_wd.person_id, pei_ci.person_id) IS NOT NULL
                ON CONFLICT (slug) DO NOTHING
                """
            )
            teams_created = cur.rowcount

            # Deterministic origin_club_id linking (prefers local grade clubs over Marylebone Cricket Club)
            cur.execute(
                """
                WITH resolved_clubs AS (
                  SELECT DISTINCT ON (COALESCE(pei_wd.person_id, pei_ci.person_id))
                    COALESCE(pei_wd.person_id, pei_ci.person_id) AS person_id,
                    t.id AS team_id
                  FROM _stg_aff s
                  LEFT JOIN person_external_ids pei_wd
                    ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                  LEFT JOIN person_external_ids pei_ci
                    ON pei_ci.source_id = 'cricinfo_key' AND pei_ci.external_id = s.cricinfo_id
                  JOIN teams t ON t.slug = s.team_slug
                  WHERE s.team_type = 'grade_club'
                    AND COALESCE(pei_wd.person_id, pei_ci.person_id) IS NOT NULL
                  ORDER BY
                    COALESCE(pei_wd.person_id, pei_ci.person_id),
                    (s.team_slug = 'marylebone-cricket-club'),
                    s.team_slug
                )
                UPDATE persons p
                SET origin_club_id = rc.team_id, updated_at = NOW()
                FROM resolved_clubs rc
                WHERE p.id = rc.person_id
                  AND p.origin_club_id IS NULL
                """
            )
            clubs_linked = cur.rowcount

            # Insert roster_only stints (using competition c.format — first_class for men's FC, list_a for WNCL —
            # strictly excluding test/odi/t20i/franchise_t20; matches=0, NULL stats, empty advanced_stats)
            # Skip redundant roster_only rows if full_stats already exists for (person_id, competition_id, team_id)
            cur.execute(
                """
                WITH resolved_aff AS (
                  SELECT DISTINCT
                    COALESCE(pei_wd.person_id, pei_ci.person_id) AS person_id,
                    c.id AS competition_id,
                    cs.id AS competition_season_id,
                    t.id AS team_id,
                    cs.season_label,
                    cs.season_start_year,
                    c.format AS comp_format
                  FROM _stg_aff s
                  LEFT JOIN person_external_ids pei_wd
                    ON pei_wd.source_id = 'wikidata' AND pei_wd.external_id = s.wikidata_qid
                  LEFT JOIN person_external_ids pei_ci
                    ON pei_ci.source_id = 'cricinfo_key' AND pei_ci.external_id = s.cricinfo_id
                  JOIN persons p ON p.id = COALESCE(pei_wd.person_id, pei_ci.person_id)
                  JOIN competitions c ON c.slug = s.competition_slug
                  JOIN competition_seasons cs ON cs.competition_id = c.id AND cs.season_label = 'Career Roster (Wikidata)'
                  JOIN teams t ON t.slug = s.team_slug
                  WHERE s.competition_slug IS NOT NULL
                    AND c.format NOT IN ('test', 'odi', 't20i', 'franchise_t20')
                    AND p.gender = c.gender
                )
                INSERT INTO player_seasons (
                  person_id, competition_id, competition_season_id, team_id,
                  season_label, season_start_year, format, matches, source_id, source_url
                )
                SELECT
                  ra.person_id, ra.competition_id, ra.competition_season_id, ra.team_id,
                  ra.season_label, ra.season_start_year, ra.comp_format, 0, 'wikidata', 'https://www.wikidata.org'
                FROM resolved_aff ra
                WHERE NOT EXISTS (
                  SELECT 1 FROM player_seasons ps_ex
                  JOIN competition_seasons cs_ex ON cs_ex.id = ps_ex.competition_season_id
                  WHERE ps_ex.person_id = ra.person_id
                    AND ps_ex.competition_id = ra.competition_id
                    AND ps_ex.team_id = ra.team_id
                    AND cs_ex.coverage_status = 'full_stats'
                )
                ON CONFLICT (person_id, competition_season_id, team_id) DO UPDATE SET
                  format = EXCLUDED.format
                WHERE player_seasons.format IS DISTINCT FROM EXCLUDED.format
                """
            )
            stints_created = cur.rowcount
            conn.commit()
        return {
            "teams_created": teams_created,
            "origin_clubs_linked": clubs_linked,
            "roster_stints_created": stints_created,
        }

    def _run_role_v2_update(
        self,
        cur: Any,
        *,
        exclude_qids: set[str] | None = None,
        skip_wikipedia_enriched: bool = False,
    ) -> int:
        """
        Execute Refined V2 statistical role classifier on non-curated players:
          - Uses `player_seasons` when `SUM(matches) > 0`, ELSE falls back to `player_career_totals`
            (NEVER summing both together!).
          - Evaluates dual-threat all-rounders before specialist bowlers so stars like Jadeja/Bravo stay all_rounder.
          - Skips curated slugs, optional `exclude_qids` (explicit Wikipedia |role=), and optionally
            Wikipedia-enriched rows (`skip_wikipedia_enriched=True`).
          - Guarded by `p.role IS DISTINCT FROM d.target_role` for strict 0-churn idempotency.
        """
        exclude_clause = ""
        if exclude_qids:
            cur.execute("CREATE TEMP TABLE _stg_exclude_role_qids (qid TEXT NOT NULL) ON COMMIT DROP")
            with cur.copy("COPY _stg_exclude_role_qids (qid) FROM STDIN") as copy:
                for q in sorted(exclude_qids):
                    if q:
                        copy.write_row((q.strip().upper(),))
            exclude_clause = """
              AND NOT EXISTS (
                SELECT 1
                FROM person_external_ids pei_ex
                JOIN _stg_exclude_role_qids ex ON ex.qid = pei_ex.external_id
                WHERE pei_ex.person_id = p.id
                  AND pei_ex.source_id = 'wikidata'
              )
            """

        skip_wiki_clause = ""
        if skip_wikipedia_enriched:
            skip_wiki_clause = """
              AND p.batting_hand IS NULL
              AND p.bowling_style IS NULL
              AND NOT EXISTS (
                SELECT 1 FROM player_career_totals pct_w
                WHERE pct_w.person_id = p.id AND pct_w.source_id = 'wikipedia'
              )
              AND NOT EXISTS (
                SELECT 1 FROM player_seasons ps_w
                WHERE ps_w.person_id = p.id AND ps_w.source_id = 'wikipedia'
              )
              AND NOT EXISTS (
                SELECT 1 FROM person_aliases pa_w
                WHERE pa_w.person_id = p.id AND pa_w.source_id = 'wikipedia'
              )
            """

        cur.execute(
            f"""
            WITH ps_agg AS (
              SELECT
                person_id,
                COALESCE(SUM(matches), 0)::bigint AS m,
                COALESCE(SUM(runs), 0)::bigint AS r,
                COALESCE(SUM(wickets), 0)::bigint AS w,
                COALESCE(SUM(stumpings), 0)::bigint AS st,
                COALESCE(SUM(innings_batted), 0)::bigint AS ib,
                COALESCE(SUM(
                  CASE
                    WHEN advanced_stats ? 'balls_faced'
                     AND (advanced_stats->>'balls_faced') ~ '^[0-9]+$'
                    THEN (advanced_stats->>'balls_faced')::bigint
                    ELSE 0
                  END
                ), 0)::bigint AS bf,
                COALESCE(SUM(
                  CASE
                    WHEN advanced_stats ? 'balls_bowled'
                     AND (advanced_stats->>'balls_bowled') ~ '^[0-9]+$'
                    THEN (advanced_stats->>'balls_bowled')::bigint
                    ELSE ROUND(COALESCE(overs_bowled, 0) * 6)::bigint
                  END
                ), 0)::bigint AS bb
              FROM player_seasons
              GROUP BY person_id
            ),
            pct_agg AS (
              SELECT
                person_id,
                COALESCE(SUM(matches), 0)::bigint AS m,
                COALESCE(SUM(runs), 0)::bigint AS r,
                COALESCE(SUM(wickets), 0)::bigint AS w,
                COALESCE(SUM(stumpings), 0)::bigint AS st,
                COALESCE(SUM(innings_batted), 0)::bigint AS ib,
                0::bigint AS bf,
                COALESCE(SUM(
                  COALESCE(balls_bowled, ROUND(COALESCE(overs_bowled, 0) * 6)::bigint, 0)
                ), 0)::bigint AS bb
              FROM player_career_totals
              GROUP BY person_id
            ),
            combined AS (
              SELECT
                p.id AS person_id,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.m ELSE COALESCE(pc.m, 0) END AS m,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.r ELSE COALESCE(pc.r, 0) END AS r,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.w ELSE COALESCE(pc.w, 0) END AS w,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.st ELSE COALESCE(pc.st, 0) END AS st,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.ib ELSE COALESCE(pc.ib, 0) END AS ib,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.bf ELSE COALESCE(pc.bf, 0) END AS bf,
                CASE WHEN COALESCE(ps.m, 0) > 0 THEN ps.bb ELSE COALESCE(pc.bb, 0) END AS bb
              FROM persons p
              LEFT JOIN ps_agg ps ON ps.person_id = p.id
              LEFT JOIN pct_agg pc ON pc.person_id = p.id
              WHERE {NON_CURATED_PERSON_SQL}
                {exclude_clause}
                {skip_wiki_clause}
            ),
            derived AS (
              SELECT
                c.person_id,
                CASE
                  WHEN c.st >= 2 OR (c.st = 1 AND c.bb < 60) OR (c.st = 1 AND c.m <= 10)
                    THEN 'wicketkeeper'
                  WHEN c.bb = 0 AND c.w = 0 AND (c.ib > 0 OR c.bf > 0 OR c.r > 0)
                    THEN 'batter'
                  WHEN c.ib = 0 AND c.bf = 0 AND c.r = 0 AND (c.bb > 0 OR c.w > 0)
                    THEN 'bowler'
                  WHEN (
                    c.r >= 500 AND c.w >= 20 AND c.m > 0
                    AND (c.r::numeric / c.m) >= 12.0
                    AND (c.w::numeric / c.m) >= 0.45
                    AND c.r < c.w * 60
                  ) OR (
                    c.r >= 200 AND c.w >= 10 AND c.m > 0
                    AND (c.r::numeric / c.m) >= 12.0
                    AND (c.w::numeric / c.m) >= 0.50
                    AND c.r < c.w * 50
                  )
                    THEN 'all_rounder'
                  WHEN (
                    c.r >= 200 AND (c.w = 0 OR (c.r >= c.w * 60 AND (c.bb = 0 OR c.bb < c.m * 12)))
                  ) OR (
                    c.bb < 18 AND c.w = 0 AND (c.bf >= 10 OR c.r >= 5)
                  ) OR (
                    c.w <= 2 AND c.r >= 100 AND (c.bf = 0 OR c.bb < c.bf * 0.25)
                  ) OR (
                    c.w = 0 AND c.bf >= 20 AND c.bb < c.bf * 0.25
                  )
                    THEN 'batter'
                  WHEN (
                    c.w >= 5 AND c.r < c.w * 18
                  ) OR (
                    c.w >= 2 AND c.r < c.w * 12 AND (c.bf = 0 OR c.bb >= c.bf)
                  ) OR (
                    c.bb >= 30 AND c.r < 50 AND (c.bf = 0 OR c.bb >= c.bf * 1.5)
                  ) OR (
                    c.w >= 1 AND c.r < 15 AND (c.bb = 0 OR c.bb >= 12)
                  ) OR (
                    c.bb >= 12 AND c.bf < 10 AND c.r < 10
                  )
                    THEN 'bowler'
                  WHEN c.r >= 100 AND c.w >= 5 AND (c.bf = 0 OR (c.bb >= 60 AND c.bf >= 60))
                    THEN 'all_rounder'
                  WHEN c.bb > c.bf * 1.5 AND c.bb >= 6
                    THEN 'bowler'
                  WHEN c.w > 0 AND c.r < c.w * 15
                    THEN 'bowler'
                  WHEN (c.bf >= c.bb AND (c.bf > 0 OR c.r > 0)) OR c.r > 0
                    THEN 'batter'
                  WHEN c.bb > 0
                    THEN 'bowler'
                  ELSE 'unknown'
                END AS target_role
              FROM combined c
              WHERE c.m > 0 AND (c.r > 0 OR c.w > 0 OR c.st > 0 OR c.bb > 0 OR c.bf > 0 OR c.ib > 0)
            )
            UPDATE persons p
            SET role = d.target_role, updated_at = NOW()
            FROM derived d
            WHERE p.id = d.person_id
              AND p.role IS DISTINCT FROM d.target_role
            """
        )
        return cur.rowcount

    def derive_roles_from_stats(
        self,
        *,
        exclude_qids: set[str] | None = None,
        skip_wikipedia_enriched: bool = False,
    ) -> int:
        """Public entrypoint for Refined V2 statistical role classification across player_seasons / player_career_totals."""
        with self._connect() as conn, conn.cursor() as cur:
            updated = self._run_role_v2_update(
                cur,
                exclude_qids=exclude_qids,
                skip_wikipedia_enriched=skip_wikipedia_enriched,
            )
            conn.commit()
        return updated

    def fetch_qid_enrichment_context(self) -> dict[str, dict[str, Any]]:
        """
        Return `{qid: {person_id, slug, full_name, nationality, national_team_codes, gender, role,
        has_active_matches, batting_hand, bowling_style}}` for all Wikidata-linked live `persons`.
        """
        ctx: dict[str, dict[str, Any]] = {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH active_ps AS (
                  SELECT
                    person_id,
                    (COALESCE(SUM(matches), 0) > 0 OR BOOL_OR(source_id = 'icc_official')) AS has_active_matches
                  FROM player_seasons
                  GROUP BY person_id
                )
                SELECT
                  pei.external_id,
                  p.id::text,
                  p.slug,
                  p.full_name,
                  p.nationality,
                  p.national_team_codes,
                  p.gender,
                  p.role,
                  COALESCE(ap.has_active_matches, FALSE),
                  p.batting_hand,
                  p.bowling_style
                FROM person_external_ids pei
                JOIN persons p ON p.id = pei.person_id
                LEFT JOIN active_ps ap ON ap.person_id = p.id
                WHERE pei.source_id = 'wikidata'
                """
            )
            for row in cur.fetchall():
                qid = str(row[0]).strip().upper()
                ctx[qid] = {
                    "person_id": str(row[1]),
                    "slug": str(row[2]),
                    "full_name": str(row[3]),
                    "nationality": str(row[4]),
                    "national_team_codes": list(row[5] or ()),
                    "gender": str(row[6]),
                    "role": str(row[7]),
                    "has_active_matches": bool(row[8]),
                    "batting_hand": row[9],
                    "bowling_style": row[10],
                }
        return ctx

    def fetch_qid_to_gender_map(self) -> dict[str, str]:
        """Return `{wikidata_qid: gender}` for all Wikidata-linked `persons`."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT pei.external_id, p.gender
                FROM person_external_ids pei
                JOIN persons p ON p.id = pei.person_id
                WHERE pei.source_id = 'wikidata'
                """
            )
            return {str(r[0]).strip().upper(): str(r[1]) for r in cur.fetchall()}

    def fetch_qid_to_birth_year_map(self) -> dict[str, int]:
        """Return `{wikidata_qid: birth_year}` for Wikidata-linked `persons` with known `birth_date`."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT pei.external_id, EXTRACT(YEAR FROM p.birth_date)::int
                FROM person_external_ids pei
                JOIN persons p ON p.id = pei.person_id
                WHERE pei.source_id = 'wikidata'
                  AND p.birth_date IS NOT NULL
                """
            )
            return {str(r[0]).strip().upper(): int(r[1]) for r in cur.fetchall() if r[1] is not None}

    def apply_infobox_enrichment(
        self,
        records: Iterable[InfoboxEnrichmentRecord],
        *,
        qid_context: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, int]:
        """
        Deterministically apply Wikipedia `{{Infobox cricketer}}` bio, batting_hand, bowling_style,
        and explicit role updates joined strictly on `person_external_ids(source_id='wikidata')`.
        Preserves all curated slugs, never clobbers expanded names (Rules 1 & 2 only), and guards
        updates with `IS DISTINCT FROM` for strict 0-churn idempotency.
        """
        items = list(records)
        if not items:
            return {"persons_updated": 0, "aliases_inserted": 0}

        ctx_map = qid_context if qid_context is not None else self.fetch_qid_enrichment_context()

        deduped: dict[str, InfoboxEnrichmentRecord] = {}
        for rec in items:
            q = rec.wikidata_qid.strip().upper()
            if q and q not in deduped:
                deduped[q] = rec

        if not deduped:
            return {"persons_updated": 0, "aliases_inserted": 0}

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_infobox (
                  wikidata_qid TEXT NOT NULL,
                  full_name TEXT,
                  normalized_name TEXT,
                  expand_name BOOLEAN NOT NULL,
                  legal_full_name TEXT,
                  legal_normalized TEXT,
                  batting_hand TEXT,
                  bowling_style TEXT,
                  role TEXT,
                  birth_date DATE,
                  birth_city TEXT,
                  birth_region TEXT,
                  gender TEXT,
                  has_active_matches BOOLEAN NOT NULL,
                  nationality TEXT
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                """
                COPY _stg_infobox (
                  wikidata_qid, full_name, normalized_name, expand_name,
                  legal_full_name, legal_normalized,
                  batting_hand, bowling_style, role,
                  birth_date, birth_city, birth_region,
                  gender, has_active_matches, nationality
                ) FROM STDIN
                """
            ) as copy:
                for qid, rec in deduped.items():
                    ctx = ctx_map.get(qid)
                    if ctx is None:
                        continue
                    bh = rec.batting_hand if rec.batting_hand in CANONICAL_BATTING_HANDS else None
                    bs = rec.bowling_style if rec.bowling_style in CANONICAL_BOWLING_STYLES else None
                    role = rec.role if rec.role in {"batter", "bowler", "all_rounder", "wicketkeeper"} else None

                    expand = False
                    cand_name = rec.full_name
                    cand_norm = None
                    if cand_name:
                        expand = should_expand_wikipedia_name(ctx["slug"], ctx["full_name"], cand_name)
                        cand_norm = normalize_name(cand_name) if expand else None

                    legal_name = rec.legal_full_name.strip() if rec.legal_full_name else None
                    legal_norm = normalize_name(legal_name) if legal_name else None
                    if not legal_norm:
                        legal_name = None
                        legal_norm = None

                    nat = rec.nationality if rec.nationality in CANONICAL_CRICKET_NATIONS else None

                    copy.write_row(
                        (
                            qid,
                            cand_name if expand else None,
                            cand_norm,
                            expand,
                            legal_name,
                            legal_norm,
                            bh,
                            bs,
                            role,
                            rec.birth_date,
                            rec.birth_city,
                            rec.birth_region,
                            rec.gender if rec.gender == "women" else None,
                            bool(ctx.get("has_active_matches", False)),
                            nat,
                        )
                    )

            # Preserve prior abbreviated persons.full_name in person_aliases BEFORE updating persons.full_name
            cur.execute(
                """
                INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
                SELECT DISTINCT ON (p.id, p.normalized_name)
                  p.id,
                  p.full_name,
                  p.normalized_name,
                  'wikipedia'
                FROM _stg_infobox s
                JOIN person_external_ids pei
                  ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                JOIN persons p
                  ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                WHERE s.expand_name
                  AND s.full_name IS NOT NULL
                  AND s.normalized_name IS NOT NULL
                  AND p.full_name IS DISTINCT FROM s.full_name
                  AND p.normalized_name IS NOT NULL
                  AND p.normalized_name <> ''
                  AND p.normalized_name <> s.normalized_name
                ORDER BY p.id, p.normalized_name
                ON CONFLICT (person_id, normalized_alias) DO NOTHING
                """
            )
            prior_aliases_inserted = cur.rowcount

            cur.execute(
                f"""
                WITH target_vals AS (
                  SELECT
                    p.id AS person_id,
                    CASE WHEN s.expand_name AND s.full_name IS NOT NULL THEN s.full_name ELSE p.full_name END AS new_full_name,
                    CASE WHEN s.expand_name AND s.normalized_name IS NOT NULL THEN s.normalized_name ELSE p.normalized_name END AS new_norm_name,
                    CASE
                      WHEN NOT {NON_CURATED_PERSON_SQL}
                      THEN COALESCE(p.batting_hand, s.batting_hand)
                      ELSE COALESCE(s.batting_hand, p.batting_hand)
                    END AS new_batting_hand,
                    CASE
                      WHEN NOT {NON_CURATED_PERSON_SQL}
                      THEN COALESCE(p.bowling_style, s.bowling_style)
                      ELSE COALESCE(s.bowling_style, p.bowling_style)
                    END AS new_bowling_style,
                    CASE
                      WHEN NOT {NON_CURATED_PERSON_SQL}
                      THEN p.role
                      ELSE COALESCE(s.role, p.role)
                    END AS new_role,
                    COALESCE(p.birth_date, s.birth_date) AS new_birth_date,
                    COALESCE(p.birth_city, s.birth_city) AS new_birth_city,
                    COALESCE(p.birth_region, s.birth_region) AS new_birth_region,
                    CASE
                      WHEN s.gender = 'women'
                        AND p.gender = 'men'
                        AND NOT s.has_active_matches
                        AND {NON_CURATED_PERSON_SQL}
                      THEN 'women'
                      ELSE p.gender
                    END AS new_gender,
                    CASE
                      WHEN (
                          p.nationality IN ('Unknown', 'United Kingdom', 'British India')
                          OR p.nationality <> ALL(%s)
                        )
                        AND s.nationality IS NOT NULL
                        AND s.nationality = ANY(%s)
                      THEN s.nationality
                      ELSE p.nationality
                    END AS new_nationality
                  FROM _stg_infobox s
                  JOIN person_external_ids pei
                    ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                  JOIN persons p
                    ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                )
                UPDATE persons p
                SET
                  full_name = tv.new_full_name,
                  normalized_name = tv.new_norm_name,
                  batting_hand = tv.new_batting_hand,
                  bowling_style = tv.new_bowling_style,
                  role = tv.new_role,
                  birth_date = tv.new_birth_date,
                  birth_city = tv.new_birth_city,
                  birth_region = tv.new_birth_region,
                  gender = tv.new_gender,
                  nationality = tv.new_nationality,
                  updated_at = NOW()
                FROM target_vals tv
                WHERE p.id = tv.person_id
                  AND (
                    p.full_name IS DISTINCT FROM tv.new_full_name
                    OR p.normalized_name IS DISTINCT FROM tv.new_norm_name
                    OR p.batting_hand IS DISTINCT FROM tv.new_batting_hand
                    OR p.bowling_style IS DISTINCT FROM tv.new_bowling_style
                    OR p.role IS DISTINCT FROM tv.new_role
                    OR p.birth_date IS DISTINCT FROM tv.new_birth_date
                    OR p.birth_city IS DISTINCT FROM tv.new_birth_city
                    OR p.birth_region IS DISTINCT FROM tv.new_birth_region
                    OR p.gender IS DISTINCT FROM tv.new_gender
                    OR p.nationality IS DISTINCT FROM tv.new_nationality
                  )
                """,
                (sorted(CANONICAL_CRICKET_NATIONS), sorted(CANONICAL_CRICKET_NATIONS)),
            )
            persons_updated = cur.rowcount

            # Record distinct Wikipedia |full_name= into person_aliases (idempotent ON CONFLICT DO NOTHING)
            cur.execute(
                """
                INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
                SELECT DISTINCT ON (p.id, s.legal_normalized)
                  p.id,
                  s.legal_full_name,
                  s.legal_normalized,
                  'wikipedia'
                FROM _stg_infobox s
                JOIN person_external_ids pei
                  ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                JOIN persons p
                  ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                WHERE s.legal_full_name IS NOT NULL
                  AND s.legal_normalized IS NOT NULL
                  AND s.legal_normalized <> ''
                  AND s.legal_normalized <> p.normalized_name
                ORDER BY p.id, s.legal_normalized
                ON CONFLICT (person_id, normalized_alias) DO NOTHING
                """
            )
            aliases_inserted = prior_aliases_inserted + cur.rowcount
            conn.commit()

        return {"persons_updated": persons_updated, "aliases_inserted": aliases_inserted}

    @staticmethod
    def _clamp_numeric(val: float | None, max_abs: float) -> float | None:
        if val is None:
            return None
        if not math.isfinite(val) or val < 0 or val > max_abs:
            return None
        return val

    @staticmethod
    def _clamp_int(val: int | None) -> int | None:
        if val is None:
            return None
        if val < 0 or val > 2_000_000_000:
            return None
        return int(val)

    def upsert_career_totals(self, rows: Iterable[CareerTotalsRecord]) -> dict[str, int]:
        """
        Idempotently upsert multi-format career archive summaries strictly into `player_career_totals`
        (ZERO writes to `player_seasons`, zero double-counting).
        Clamps out-of-range NUMERIC typos before `COPY` and guards updates with `IS DISTINCT FROM`.
        """
        items = list(rows)
        if not items:
            return {"career_totals_upserted": 0}

        deduped: dict[tuple[str, str, str], CareerTotalsRecord] = {}
        for r in items:
            qid = r.wikidata_qid.strip().upper()
            if not qid or r.matches <= 0 or r.as_of_date is None:
                continue
            key = (qid, r.format, r.source_id)
            if key not in deduped:
                deduped[key] = r

        if not deduped:
            return {"career_totals_upserted": 0}

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_career_totals (
                  wikidata_qid TEXT NOT NULL,
                  format TEXT NOT NULL,
                  matches INTEGER NOT NULL,
                  innings_batted INTEGER,
                  not_outs INTEGER,
                  runs INTEGER,
                  highest_score TEXT,
                  batting_avg NUMERIC(7,2),
                  strike_rate NUMERIC(7,2),
                  hundreds INTEGER,
                  fifties INTEGER,
                  balls_bowled INTEGER,
                  overs_bowled NUMERIC(8,1),
                  runs_conceded INTEGER,
                  wickets INTEGER,
                  bowling_avg NUMERIC(7,2),
                  economy NUMERIC(6,2),
                  best_bowling TEXT,
                  five_wickets INTEGER,
                  ten_wickets INTEGER,
                  catches INTEGER,
                  stumpings INTEGER,
                  coverage_status TEXT NOT NULL,
                  source_id TEXT NOT NULL,
                  source_url TEXT,
                  as_of_date DATE NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                """
                COPY _stg_career_totals (
                  wikidata_qid, format, matches, innings_batted, not_outs, runs, highest_score,
                  batting_avg, strike_rate, hundreds, fifties, balls_bowled, overs_bowled,
                  runs_conceded, wickets, bowling_avg, economy, best_bowling, five_wickets,
                  ten_wickets, catches, stumpings, coverage_status, source_id, source_url, as_of_date
                ) FROM STDIN
                """
            ) as copy:
                for r in deduped.values():
                    copy.write_row(
                        (
                            r.wikidata_qid.strip().upper(),
                            r.format,
                            self._clamp_int(r.matches) or 0,
                            self._clamp_int(r.innings_batted),
                            self._clamp_int(r.not_outs),
                            self._clamp_int(r.runs),
                            r.highest_score,
                            self._clamp_numeric(r.batting_avg, 99999.99),
                            self._clamp_numeric(r.strike_rate, 99999.99),
                            self._clamp_int(r.hundreds),
                            self._clamp_int(r.fifties),
                            self._clamp_int(r.balls_bowled),
                            self._clamp_numeric(r.overs_bowled, 9999999.9),
                            self._clamp_int(r.runs_conceded),
                            self._clamp_int(r.wickets),
                            self._clamp_numeric(r.bowling_avg, 99999.99),
                            self._clamp_numeric(r.economy, 9999.99),
                            r.best_bowling,
                            self._clamp_int(r.five_wickets),
                            self._clamp_int(r.ten_wickets),
                            self._clamp_int(r.catches),
                            self._clamp_int(r.stumpings),
                            r.coverage_status,
                            r.source_id,
                            r.source_url,
                            r.as_of_date,
                        )
                    )

            cur.execute(
                """
                INSERT INTO player_career_totals (
                  person_id, format, matches, innings_batted, not_outs, runs, highest_score,
                  batting_avg, strike_rate, hundreds, fifties, balls_bowled, overs_bowled,
                  runs_conceded, wickets, bowling_avg, economy, best_bowling, five_wickets,
                  ten_wickets, catches, stumpings, coverage_status, source_id, source_url, as_of_date
                )
                SELECT DISTINCT ON (pei.person_id, s.format, s.source_id)
                  pei.person_id, s.format, s.matches, s.innings_batted, s.not_outs, s.runs, s.highest_score,
                  s.batting_avg, s.strike_rate, s.hundreds, s.fifties, s.balls_bowled, s.overs_bowled,
                  s.runs_conceded, s.wickets, s.bowling_avg, s.economy, s.best_bowling, s.five_wickets,
                  s.ten_wickets, s.catches, s.stumpings, s.coverage_status, s.source_id, s.source_url, s.as_of_date
                FROM _stg_career_totals s
                JOIN person_external_ids pei
                  ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                JOIN persons p
                  ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                WHERE s.matches > 0
                ORDER BY pei.person_id, s.format, s.source_id, s.matches DESC
                ON CONFLICT (person_id, format, source_id) DO UPDATE SET
                  matches = EXCLUDED.matches,
                  innings_batted = EXCLUDED.innings_batted,
                  not_outs = EXCLUDED.not_outs,
                  runs = EXCLUDED.runs,
                  highest_score = EXCLUDED.highest_score,
                  batting_avg = EXCLUDED.batting_avg,
                  strike_rate = EXCLUDED.strike_rate,
                  hundreds = EXCLUDED.hundreds,
                  fifties = EXCLUDED.fifties,
                  balls_bowled = EXCLUDED.balls_bowled,
                  overs_bowled = EXCLUDED.overs_bowled,
                  runs_conceded = EXCLUDED.runs_conceded,
                  wickets = EXCLUDED.wickets,
                  bowling_avg = EXCLUDED.bowling_avg,
                  economy = EXCLUDED.economy,
                  best_bowling = EXCLUDED.best_bowling,
                  five_wickets = EXCLUDED.five_wickets,
                  ten_wickets = EXCLUDED.ten_wickets,
                  catches = EXCLUDED.catches,
                  stumpings = EXCLUDED.stumpings,
                  coverage_status = EXCLUDED.coverage_status,
                  source_url = EXCLUDED.source_url,
                  as_of_date = EXCLUDED.as_of_date,
                  updated_at = NOW()
                WHERE
                  player_career_totals.matches IS DISTINCT FROM EXCLUDED.matches
                  OR player_career_totals.innings_batted IS DISTINCT FROM EXCLUDED.innings_batted
                  OR player_career_totals.not_outs IS DISTINCT FROM EXCLUDED.not_outs
                  OR player_career_totals.runs IS DISTINCT FROM EXCLUDED.runs
                  OR player_career_totals.highest_score IS DISTINCT FROM EXCLUDED.highest_score
                  OR player_career_totals.batting_avg IS DISTINCT FROM EXCLUDED.batting_avg
                  OR player_career_totals.strike_rate IS DISTINCT FROM EXCLUDED.strike_rate
                  OR player_career_totals.hundreds IS DISTINCT FROM EXCLUDED.hundreds
                  OR player_career_totals.fifties IS DISTINCT FROM EXCLUDED.fifties
                  OR player_career_totals.balls_bowled IS DISTINCT FROM EXCLUDED.balls_bowled
                  OR player_career_totals.overs_bowled IS DISTINCT FROM EXCLUDED.overs_bowled
                  OR player_career_totals.runs_conceded IS DISTINCT FROM EXCLUDED.runs_conceded
                  OR player_career_totals.wickets IS DISTINCT FROM EXCLUDED.wickets
                  OR player_career_totals.bowling_avg IS DISTINCT FROM EXCLUDED.bowling_avg
                  OR player_career_totals.economy IS DISTINCT FROM EXCLUDED.economy
                  OR player_career_totals.best_bowling IS DISTINCT FROM EXCLUDED.best_bowling
                  OR player_career_totals.five_wickets IS DISTINCT FROM EXCLUDED.five_wickets
                  OR player_career_totals.ten_wickets IS DISTINCT FROM EXCLUDED.ten_wickets
                  OR player_career_totals.catches IS DISTINCT FROM EXCLUDED.catches
                  OR player_career_totals.stumpings IS DISTINCT FROM EXCLUDED.stumpings
                  OR player_career_totals.coverage_status IS DISTINCT FROM EXCLUDED.coverage_status
                  OR player_career_totals.source_url IS DISTINCT FROM EXCLUDED.source_url
                  OR player_career_totals.as_of_date IS DISTINCT FROM EXCLUDED.as_of_date
                """
            )
            upserted = cur.rowcount
            conn.commit()
        return {"career_totals_upserted": upserted}

    def apply_infobox_clubs(
        self,
        stints: Iterable[InfoboxClubStintRecord],
        metas: Iterable[CompetitionSeasonMeta],
    ) -> dict[str, int]:
        """
        Insert verified Wikipedia `club1..N` domestic/county/state/university/grade-club `roster_only`
        stints under `season_label = 'Career Roster (Wikipedia)'` (Check 9.5 & 9.9 compliant).
        Enforces `matches = 0`, NULL stats, `advanced_stats = '{}'`, `p.gender = c.gender`,
        `c.format NOT IN ('test','odi','t20i','franchise_t20')`, `p.slug <> 'unverified-stub-cricketer'`,
        and zero overlap with ANY existing `(person_id, competition_id, team_id)` stint.
        """
        items = list(stints)
        meta_list = list(metas)
        if meta_list:
            self.upsert_competition_seasons(meta_list)
        if not items:
            return {"teams_created": 0, "origin_clubs_linked": 0, "roster_stints_created": 0}

        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_wiki_clubs (
                  wikidata_qid TEXT NOT NULL,
                  team_slug TEXT NOT NULL,
                  team_name TEXT NOT NULL,
                  team_type TEXT NOT NULL,
                  country TEXT NOT NULL,
                  competition_slug TEXT,
                  start_year SMALLINT NOT NULL,
                  source_url TEXT
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                """
                COPY _stg_wiki_clubs (
                  wikidata_qid, team_slug, team_name, team_type, country,
                  competition_slug, start_year, source_url
                ) FROM STDIN
                """
            ) as copy:
                for st in items:
                    yr = st.start_year if (1801 <= st.start_year <= 2027) else 0
                    copy.write_row(
                        (
                            st.wikidata_qid.strip().upper(),
                            st.team_slug,
                            st.team_name,
                            st.team_type,
                            st.country,
                            st.competition_slug,
                            yr,
                            st.source_url or "https://en.wikipedia.org",
                        )
                    )

            cur.execute(
                """
                INSERT INTO teams (slug, name, short_name, team_type, country)
                SELECT DISTINCT s.team_slug, s.team_name, LEFT(s.team_name, 16), s.team_type, s.country
                FROM _stg_wiki_clubs s
                JOIN person_external_ids pei
                  ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                JOIN persons p
                  ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                ON CONFLICT (slug) DO NOTHING
                """
            )
            teams_created = cur.rowcount

            cur.execute(
                """
                WITH resolved_clubs AS (
                  SELECT DISTINCT ON (pei.person_id)
                    pei.person_id,
                    t.id AS team_id
                  FROM _stg_wiki_clubs s
                  JOIN person_external_ids pei
                    ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                  JOIN persons p
                    ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                  JOIN teams t ON t.slug = s.team_slug
                  WHERE s.team_type = 'grade_club'
                  ORDER BY pei.person_id, (s.team_slug = 'marylebone-cricket-club'), s.team_slug
                )
                UPDATE persons p
                SET origin_club_id = rc.team_id, updated_at = NOW()
                FROM resolved_clubs rc
                WHERE p.id = rc.person_id
                  AND p.origin_club_id IS NULL
                """
            )
            clubs_linked = cur.rowcount

            cur.execute(
                """
                DELETE FROM player_seasons
                WHERE source_id = 'wikipedia'
                  AND season_start_year <= 1800
                """
            )
            sentinel_deleted = cur.rowcount

            cur.execute(
                """
                WITH resolved_aff AS (
                  SELECT DISTINCT ON (pei.person_id, cs.id, t.id)
                    pei.person_id,
                    c.id AS competition_id,
                    cs.id AS competition_season_id,
                    t.id AS team_id,
                    cs.season_label,
                    s.start_year AS season_start_year,
                    c.format AS comp_format,
                    s.source_url
                  FROM _stg_wiki_clubs s
                  JOIN person_external_ids pei
                    ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                  JOIN persons p
                    ON p.id = pei.person_id AND p.slug <> 'unverified-stub-cricketer'
                  JOIN competitions c ON c.slug = s.competition_slug
                  JOIN competition_seasons cs
                    ON cs.competition_id = c.id AND cs.season_label = 'Career Roster (Wikipedia)'
                  JOIN teams t ON t.slug = s.team_slug
                  WHERE s.competition_slug IS NOT NULL
                    AND s.start_year BETWEEN 1801 AND 2027
                    AND c.format NOT IN ('test', 'odi', 't20i', 'franchise_t20')
                    AND p.gender = c.gender
                  ORDER BY pei.person_id, cs.id, t.id, s.start_year ASC
                )
                INSERT INTO player_seasons (
                  person_id, competition_id, competition_season_id, team_id,
                  season_label, season_start_year, format, matches, advanced_stats, source_id, source_url
                )
                SELECT
                  ra.person_id, ra.competition_id, ra.competition_season_id, ra.team_id,
                  ra.season_label, ra.season_start_year, ra.comp_format, 0, '{}'::jsonb, 'wikipedia', ra.source_url
                FROM resolved_aff ra
                WHERE NOT EXISTS (
                  SELECT 1 FROM player_seasons ps_ex
                  WHERE ps_ex.person_id = ra.person_id
                    AND ps_ex.competition_id = ra.competition_id
                    AND ps_ex.team_id = ra.team_id
                )
                ON CONFLICT (person_id, competition_season_id, team_id) DO NOTHING
                """
            )
            stints_created = cur.rowcount
            conn.commit()

        return {
            "teams_created": teams_created,
            "origin_clubs_linked": clubs_linked,
            "sentinel_stints_deleted": sentinel_deleted,
            "roster_stints_created": stints_created,
        }

    def upsert_cap_honors(self, caps: Iterable[InternationalCapRecord]) -> dict[str, int]:
        """
        Atomically upsert official international cap numbers into `player_honors`:
          - Step 0: Remove stale `#NNN`-suffixed pilot-seed duplicates when a canonical row exists.
          - Step 1: Authoritatively overwrite `cap_number` and tighten pre-2003 `year` on ONE
            matching existing cap honor row across Cricsheet nation aliases (fixing wrong seed caps
            like pat-cummins 425->423, paul-stirling 10->9, kagiso-rabada 322->323) with `IS DISTINCT FROM`
            guard for 0-churn Run 2.
          - Step 2: Insert net-new historical/Associate cap honors with `source_id = 'wikipedia'`,
            enforcing strict 1-to-1 `(honor_type, canonical_nation, gender, cap_number)` uniqueness.
          - Step 3: Backfill `persons.national_team_codes` (valid `TEAM_CODE_TO_NATION` codes ONLY) and
            upgrade `'Unknown'`/`'United Kingdom'`/`'British India'` nationality ONLY for capped players
            with ZERO international `player_seasons` (preserving audit Check 9.20 exact parity).
        """
        items = list(caps)
        if not items:
            return {
                "legacy_dups_deleted": 0,
                "caps_updated": 0,
                "caps_inserted": 0,
                "codes_backfilled": 0,
            }

        # Python-side dedup per (qid, honor_type, canonical_nation, gender) keeping smallest valid cap_number
        deduped: dict[tuple[str, str, str, str], InternationalCapRecord] = {}
        for rec in items:
            qid = rec.wikidata_qid.strip().upper()
            if not qid or rec.cap_number <= 0:
                continue
            pk = (qid, rec.honor_type, rec.team_or_nation, rec.gender)
            existing = deduped.get(pk)
            if existing is None or rec.cap_number < existing.cap_number:
                deduped[pk] = rec

        if not deduped:
            return {
                "legacy_dups_deleted": 0,
                "caps_updated": 0,
                "caps_inserted": 0,
                "codes_backfilled": 0,
            }

        with self._connect() as conn, conn.cursor() as cur:
            # Step 0: Remove stale `#NNN`-suffixed pilot-seed duplicate cap honors
            cur.execute(
                """
                DELETE FROM player_honors ph_dup
                WHERE ph_dup.honor_type IN ('test_cap', 'odi_cap', 't20i_cap')
                  AND ph_dup.title ~ ' Cap #[0-9]+$'
                  AND EXISTS (
                    SELECT 1 FROM player_honors ph_canon
                    WHERE ph_canon.person_id = ph_dup.person_id
                      AND ph_canon.honor_type = ph_dup.honor_type
                      AND ph_canon.team_or_nation = ph_dup.team_or_nation
                      AND ph_canon.title !~ ' Cap #[0-9]+$'
                  )
                """
            )
            legacy_dups_deleted = cur.rowcount

            cur.execute(
                """
                CREATE TEMP TABLE _stg_caps (
                  wikidata_qid TEXT NOT NULL,
                  honor_type TEXT NOT NULL,
                  canonical_nation TEXT NOT NULL,
                  nation_aliases TEXT[] NOT NULL,
                  gender TEXT NOT NULL,
                  canonical_title TEXT NOT NULL,
                  cap_number INTEGER NOT NULL,
                  debut_year SMALLINT,
                  team_code TEXT
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                """
                COPY _stg_caps (
                  wikidata_qid, honor_type, canonical_nation, nation_aliases,
                  gender, canonical_title, cap_number, debut_year, team_code
                ) FROM STDIN
                """
            ) as copy:
                for rec in deduped.values():
                    aliases = list(CAP_NATION_ALIASES.get(rec.team_or_nation, (rec.team_or_nation,)))
                    tcode = TEAM_NAME_TO_CODE.get(rec.team_or_nation)
                    if tcode not in TEAM_CODE_TO_NATION:
                        tcode = None
                    dy = rec.debut_year if (rec.debut_year is not None and 1877 <= rec.debut_year <= 2027) else None
                    copy.write_row(
                        (
                            rec.wikidata_qid.strip().upper(),
                            rec.honor_type,
                            rec.team_or_nation,
                            aliases,
                            rec.gender,
                            rec.canonical_title,
                            int(rec.cap_number),
                            dy,
                            tcode,
                        )
                    )

            # Resolve QID -> person_id with strict gender consistency & 1-to-1 cap_number collision guard
            cur.execute(
                """
                CREATE TEMP TABLE _resolved_caps ON COMMIT DROP AS
                WITH joined AS (
                  SELECT DISTINCT ON (pei.person_id, s.honor_type, s.canonical_nation)
                    pei.person_id,
                    s.honor_type,
                    s.canonical_nation,
                    s.nation_aliases,
                    s.gender,
                    s.canonical_title,
                    s.cap_number,
                    s.debut_year,
                    s.team_code
                  FROM _stg_caps s
                  JOIN person_external_ids pei
                    ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                  JOIN persons p
                    ON p.id = pei.person_id
                   AND p.gender = s.gender
                   AND p.slug <> 'unverified-stub-cricketer'
                  WHERE s.cap_number > 0
                  ORDER BY pei.person_id, s.honor_type, s.canonical_nation, s.cap_number ASC
                ),
                cap_counts AS (
                  SELECT honor_type, canonical_nation, gender, cap_number
                  FROM joined
                  GROUP BY 1, 2, 3, 4
                  HAVING COUNT(DISTINCT person_id) = 1
                )
                SELECT j.*
                FROM joined j
                JOIN cap_counts cc
                  ON cc.honor_type = j.honor_type
                 AND cc.canonical_nation = j.canonical_nation
                 AND cc.gender = j.gender
                 AND cc.cap_number = j.cap_number
                """
            )

            # Step 1: Authoritatively UPDATE ONE matching existing cap honor row in-place
            cur.execute(
                """
                WITH matched_existing AS (
                  SELECT DISTINCT ON (r.person_id, r.honor_type, r.canonical_nation)
                    ph.id AS honor_id,
                    r.cap_number,
                    r.canonical_nation,
                    r.debut_year
                  FROM _resolved_caps r
                  JOIN player_honors ph
                    ON ph.person_id = r.person_id
                   AND ph.honor_type = r.honor_type
                   AND ph.team_or_nation = ANY(r.nation_aliases)
                   AND (
                     (r.gender = 'women' AND ph.title LIKE '% W-%Cap')
                     OR (r.gender = 'men' AND ph.title NOT LIKE '% W-%Cap')
                   )
                  ORDER BY
                    r.person_id,
                    r.honor_type,
                    r.canonical_nation,
                    (ph.team_or_nation = r.canonical_nation) DESC,
                    ph.id ASC
                )
                UPDATE player_honors ph
                SET
                  cap_number = m.cap_number,
                  team_or_nation = m.canonical_nation,
                  year = CASE
                    WHEN m.debut_year IS NOT NULL AND (ph.year IS NULL OR m.debut_year < ph.year)
                    THEN m.debut_year
                    ELSE ph.year
                  END
                FROM matched_existing m
                WHERE ph.id = m.honor_id
                  AND (
                    ph.cap_number IS DISTINCT FROM m.cap_number
                    OR ph.team_or_nation IS DISTINCT FROM m.canonical_nation
                    OR (m.debut_year IS NOT NULL AND (ph.year IS NULL OR m.debut_year < ph.year))
                  )
                """
            )
            caps_updated = cur.rowcount

            # Step 2: INSERT net-new historical / Associate cap honors (guarded against pre-existing collisions)
            cur.execute(
                """
                INSERT INTO player_honors (
                  person_id, honor_type, title, year, team_or_nation, cap_number, source_id
                )
                SELECT
                  r.person_id,
                  r.honor_type,
                  r.canonical_title,
                  r.debut_year,
                  r.canonical_nation,
                  r.cap_number,
                  'wikipedia'
                FROM _resolved_caps r
                WHERE NOT EXISTS (
                  SELECT 1 FROM player_honors ph
                  WHERE ph.person_id = r.person_id
                    AND ph.honor_type = r.honor_type
                    AND ph.team_or_nation = ANY(r.nation_aliases)
                    AND (
                      (r.gender = 'women' AND ph.title LIKE '% W-%Cap')
                      OR (r.gender = 'men' AND ph.title NOT LIKE '% W-%Cap')
                    )
                )
                AND NOT EXISTS (
                  SELECT 1
                  FROM player_honors ph_col
                  JOIN persons p_col ON p_col.id = ph_col.person_id
                  WHERE ph_col.honor_type = r.honor_type
                    AND ph_col.team_or_nation = r.canonical_nation
                    AND p_col.gender = r.gender
                    AND ph_col.cap_number = r.cap_number
                    AND ph_col.person_id <> r.person_id
                )
                ON CONFLICT (person_id, honor_type, title) DO NOTHING
                """
            )
            caps_inserted = cur.rowcount

            # Step 3: Backfill national_team_codes & Unknown/UK nationality ONLY for capped players
            # with ZERO international player_seasons (preserving Check 9.20 exact parity!)
            cur.execute(
                """
                WITH cap_nations AS (
                  SELECT
                    r.person_id,
                    ARRAY_AGG(DISTINCT r.team_code ORDER BY r.team_code) FILTER (WHERE r.team_code IS NOT NULL) AS codes,
                    (ARRAY_AGG(r.canonical_nation ORDER BY COALESCE(r.debut_year, 0) DESC, r.canonical_nation ASC))[1] AS primary_nation
                  FROM _resolved_caps r
                  WHERE NOT EXISTS (
                    SELECT 1 FROM player_seasons ps
                    WHERE ps.person_id = r.person_id
                      AND ps.format IN ('test', 'odi', 't20i')
                  )
                  GROUP BY r.person_id
                ),
                targets AS (
                  SELECT
                    p.id AS person_id,
                    ARRAY(
                      SELECT DISTINCT x
                      FROM UNNEST(p.national_team_codes || COALESCE(cn.codes, ARRAY[]::text[])) AS x
                      WHERE x IS NOT NULL AND x <> ''
                      ORDER BY x
                    ) AS new_codes,
                    CASE
                      WHEN p.nationality IN ('Unknown', 'United Kingdom', 'British India')
                        AND cn.primary_nation IS NOT NULL
                        AND cn.primary_nation NOT IN (
                          'Unknown', 'United Kingdom', 'United Kingdom of Great Britain and Ireland',
                          'Kingdom of Great Britain', 'Great Britain', 'British Raj',
                          'British India', 'West Indies Federation'
                        )
                      THEN cn.primary_nation
                      ELSE p.nationality
                    END AS new_nationality
                  FROM persons p
                  JOIN cap_nations cn ON cn.person_id = p.id
                  WHERE p.slug <> 'unverified-stub-cricketer'
                )
                UPDATE persons p
                SET
                  national_team_codes = t.new_codes,
                  nationality = t.new_nationality,
                  updated_at = NOW()
                FROM targets t
                WHERE p.id = t.person_id
                  AND (
                    p.national_team_codes IS DISTINCT FROM t.new_codes
                    OR p.nationality IS DISTINCT FROM t.new_nationality
                  )
                """
            )
            codes_backfilled = cur.rowcount
            conn.commit()

        return {
            "legacy_dups_deleted": legacy_dups_deleted,
            "caps_updated": caps_updated,
            "caps_inserted": caps_inserted,
            "codes_backfilled": codes_backfilled,
        }

    def fetch_existing_norm_names_with_years(self) -> dict[str, list[int | None]]:
        """Return normalized_name -> list of approximate career/birth years for era-aware homonym guards."""
        out: dict[str, list[int | None]] = {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH ps_yr AS (
                  SELECT
                    person_id,
                    MIN(season_start_year) FILTER (
                      WHERE season_start_year >= 1700 AND season_start_year <> 1800 AND source_id <> 'wikidata'
                    ) AS first_yr
                  FROM player_seasons
                  GROUP BY person_id
                )
                SELECT
                  p.normalized_name,
                  COALESCE(
                    CASE WHEN p.birth_date IS NOT NULL THEN EXTRACT(YEAR FROM p.birth_date)::int + 22 ELSE NULL END,
                    py.first_yr
                  ) AS approx_yr
                FROM persons p
                LEFT JOIN ps_yr py ON py.person_id = p.id
                """
            )
            for norm, yr in cur.fetchall():
                if norm:
                    out.setdefault(str(norm), []).append(int(yr) if yr is not None else None)
            cur.execute(
                """
                WITH ps_yr AS (
                  SELECT
                    person_id,
                    MIN(season_start_year) FILTER (
                      WHERE season_start_year >= 1700 AND season_start_year <> 1800 AND source_id <> 'wikidata'
                    ) AS first_yr
                  FROM player_seasons
                  GROUP BY person_id
                )
                SELECT
                  pa.normalized_alias,
                  COALESCE(
                    CASE WHEN p.birth_date IS NOT NULL THEN EXTRACT(YEAR FROM p.birth_date)::int + 22 ELSE NULL END,
                    py.first_yr
                  ) AS approx_yr
                FROM person_aliases pa
                JOIN persons p ON p.id = pa.person_id
                LEFT JOIN ps_yr py ON py.person_id = p.id
                """
            )
            for norm, yr in cur.fetchall():
                if norm:
                    out.setdefault(str(norm), []).append(int(yr) if yr is not None else None)
        return out

    def fetch_prose_targets(self) -> list[dict[str, Any]]:
        """Fetch non-indexable or Unknown-nationality Wikidata QIDs for Wave 4 lead-prose & category enrichment."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                  pei.external_id AS qid,
                  p.full_name,
                  p.gender,
                  p.nationality,
                  CASE WHEN p.birth_date IS NOT NULL THEN EXTRACT(YEAR FROM p.birth_date)::int ELSE NULL END AS birth_year
                FROM mv_player_career_summary pcs
                JOIN persons p ON p.id = pcs.person_id
                JOIN person_external_ids pei ON pei.person_id = p.id AND pei.source_id = 'wikidata'
                WHERE NOT pcs.is_indexable
                   OR p.nationality IS NULL
                   OR p.nationality = 'Unknown'
                   OR p.origin_club_id IS NULL
                   OR p.origin_school_id IS NULL
                ORDER BY (NOT pcs.is_indexable) DESC, (p.nationality = 'Unknown') DESC, pei.external_id ASC
                """
            )
            return [
                {
                    "qid": str(r[0]).upper(),
                    "full_name": str(r[1]),
                    "gender": str(r[2]),
                    "nationality": r[3],
                    "birth_year": int(r[4]) if r[4] is not None else None,
                }
                for r in cur.fetchall()
            ]

    def fetch_school_name_map(self) -> dict[str, str]:
        """Return casefolded school/university name -> existing team slug (zero speculative school creation)."""
        out: dict[str, str] = {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT name, slug
                FROM teams
                WHERE team_type IN ('school', 'university')
                ORDER BY (team_type = 'school') DESC, name ASC
                """
            )
            for name, slug in cur.fetchall():
                key = str(name).strip().casefold()
                if key and key not in out:
                    out[key] = str(slug)
        return out

    def apply_prose_bio_updates(self, updates: Iterable[Any]) -> dict[str, int]:
        """Non-destructively fill missing nationality/style/role/origin_school/origin_club from Wave 4 Wikipedia prose/categories."""
        items = list(updates)
        if not items:
            return {"bio_rows": 0, "nat_filled": 0, "schools_linked": 0, "clubs_linked": 0}
        stats = {"bio_rows": 0, "nat_filled": 0, "schools_linked": 0, "clubs_linked": 0}
        with self._connect() as conn, conn.cursor() as cur:
            for u in items:
                qid = str(u.qid).upper()
                cur.execute(
                    """
                    SELECT p.id, p.nationality, p.batting_hand, p.bowling_style, p.role,
                           p.origin_school_id, p.origin_club_id
                    FROM person_external_ids pei
                    JOIN persons p ON p.id = pei.person_id
                    WHERE pei.source_id = 'wikidata' AND pei.external_id = %s
                    """,
                    (qid,),
                )
                row = cur.fetchone()
                if not row:
                    continue
                pid, cur_nat, cur_bh, cur_bs, cur_role, cur_sch, cur_club = row
                sets: list[str] = []
                params: list[Any] = []
                if u.nationality and (not cur_nat or cur_nat == "Unknown"):
                    sets.append("nationality = %s")
                    params.append(u.nationality)
                    stats["nat_filled"] += 1
                if u.batting_hand and not cur_bh:
                    sets.append("batting_hand = %s")
                    params.append(u.batting_hand)
                if u.bowling_style and not cur_bs:
                    sets.append("bowling_style = %s")
                    params.append(u.bowling_style)
                if u.role and (
                    cur_role == "unknown"
                    or (cur_role == "all_rounder" and u.role in ("batter", "bowler", "wicketkeeper"))
                ):
                    sets.append("role = %s")
                    params.append(u.role)
                if u.origin_school_slug and cur_sch is None:
                    cur.execute(
                        "SELECT id FROM teams WHERE slug = %s AND team_type IN ('school', 'university')",
                        (u.origin_school_slug,),
                    )
                    sr = cur.fetchone()
                    if sr:
                        sets.append("origin_school_id = %s")
                        params.append(sr[0])
                        stats["schools_linked"] += 1
                if u.origin_club_slug and cur_club is None:
                    cur.execute(
                        "SELECT id FROM teams WHERE slug = %s AND team_type IN ('grade_club', 'county', 'academy', 'domestic_state')",
                        (u.origin_club_slug,),
                    )
                    cr = cur.fetchone()
                    if cr:
                        sets.append("origin_club_id = %s")
                        params.append(cr[0])
                        stats["clubs_linked"] += 1
                if sets:
                    sets.append("updated_at = NOW()")
                    params.append(pid)
                    cur.execute(f"UPDATE persons SET {', '.join(sets)} WHERE id = %s", params)
                    stats["bio_rows"] += 1
            conn.commit()
        return stats

    def fetch_bio_gap_qids(self) -> set[str]:
        """Return Wikidata QIDs missing nationality, DOB, batting_hand, or bowling_style for Wave 5 multilingual enrichment."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT pei.external_id
                FROM persons p
                JOIN person_external_ids pei ON pei.person_id = p.id AND pei.source_id = 'wikidata'
                WHERE p.nationality IS NULL
                   OR p.nationality = 'Unknown'
                   OR p.birth_date IS NULL
                   OR p.batting_hand IS NULL
                   OR p.bowling_style IS NULL
                """
            )
            return {str(r[0]).upper() for r in cur.fetchall()}

    def upsert_unicode_aliases_by_qid(self, aliases: Iterable[Any]) -> int:
        """Batch-upsert native-script (Urdu/Hindi/Marathi/Tamil/Bengali/Telugu) Wikipedia aliases by Wikidata QID."""
        items = list(aliases)
        if not items:
            return 0
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE _stg_unicode_aliases (
                  wikidata_qid TEXT NOT NULL,
                  alias_name TEXT NOT NULL,
                  normalized_alias TEXT NOT NULL,
                  source_id TEXT NOT NULL
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                "COPY _stg_unicode_aliases (wikidata_qid, alias_name, normalized_alias, source_id) FROM STDIN"
            ) as copy:
                for a in items:
                    copy.write_row((str(a.wikidata_qid).upper(), a.alias_name, a.normalized_alias, a.source_id))
            cur.execute(
                """
                INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
                SELECT DISTINCT ON (pei.person_id, s.normalized_alias)
                  pei.person_id, s.alias_name, s.normalized_alias, s.source_id
                FROM _stg_unicode_aliases s
                JOIN person_external_ids pei
                  ON pei.source_id = 'wikidata' AND pei.external_id = s.wikidata_qid
                WHERE s.normalized_alias <> '' AND s.alias_name <> ''
                ORDER BY pei.person_id, s.normalized_alias
                ON CONFLICT (person_id, normalized_alias) DO NOTHING
                """
            )
            inserted = cur.rowcount or 0
            conn.commit()
        return inserted

    def apply_multilingual_bio_updates(self, updates: Iterable[Any]) -> dict[str, int]:
        """Non-destructively apply localized Wikipedia infobox bio hints (nationality, DOB, styles, role)."""
        items = list(updates)
        if not items:
            return {"persons_updated": 0, "nat_filled": 0, "dob_filled": 0}
        stats = {"persons_updated": 0, "nat_filled": 0, "dob_filled": 0}
        with self._connect() as conn, conn.cursor() as cur:
            for u in items:
                qid = str(u.qid).upper()
                cur.execute(
                    """
                    SELECT p.id, p.nationality, p.birth_date, p.batting_hand, p.bowling_style, p.role
                    FROM person_external_ids pei
                    JOIN persons p ON p.id = pei.person_id
                    WHERE pei.source_id = 'wikidata' AND pei.external_id = %s
                    """,
                    (qid,),
                )
                row = cur.fetchone()
                if not row:
                    continue
                pid, cur_nat, cur_dob, cur_bh, cur_bs, cur_role = row
                sets: list[str] = []
                params: list[Any] = []
                if u.nationality and (not cur_nat or cur_nat == "Unknown"):
                    sets.append("nationality = %s")
                    params.append(u.nationality)
                    stats["nat_filled"] += 1
                if u.birth_date is not None and cur_dob is None:
                    sets.append("birth_date = %s")
                    params.append(u.birth_date)
                    stats["dob_filled"] += 1
                if u.batting_hand and not cur_bh:
                    sets.append("batting_hand = %s")
                    params.append(u.batting_hand)
                if u.bowling_style and not cur_bs:
                    sets.append("bowling_style = %s")
                    params.append(u.bowling_style)
                if u.role and (
                    cur_role == "unknown"
                    or (cur_role == "all_rounder" and u.role in ("batter", "bowler", "wicketkeeper"))
                ):
                    sets.append("role = %s")
                    params.append(u.role)
                if sets:
                    sets.append("updated_at = NOW()")
                    params.append(pid)
                    cur.execute(f"UPDATE persons SET {', '.join(sets)} WHERE id = %s", params)
                    stats["persons_updated"] += 1
            conn.commit()
        return stats

    def audit_and_annotate_erq(self) -> dict[str, int]:
        """
        Deterministically classify pending entity_resolution_queue holds WITHOUT silent homonym merges.
        Cross-gender conflicts are marked rejected; true homonym & multi-QID collisions stay safely held.
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT status, count(*) FROM entity_resolution_queue GROUP BY 1
                """
            )
            before = {str(s): int(c) for s, c in cur.fetchall()}
            cur.execute(
                """
                UPDATE entity_resolution_queue
                SET status = 'rejected',
                    notes = notes || ' [wave5_audit: cross_gender_mismatch_rejected]'
                WHERE status = 'pending'
                  AND notes LIKE 'cross_gender_conflict%'
                  AND notes NOT LIKE '%wave5_audit%'
                """
            )
            rejected_cross_gender = cur.rowcount or 0
            cur.execute(
                """
                SELECT count(*) FROM entity_resolution_queue
                WHERE status = 'pending'
                """
            )
            still_pending = int(cur.fetchone()[0])
            conn.commit()
        return {
            "before_pending": before.get("pending", 0),
            "rejected_cross_gender": rejected_cross_gender,
            "still_safely_held_pending": still_pending,
        }

    def fetch_all_external_ids(self, source_id: str) -> set[str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT external_id FROM person_external_ids WHERE source_id = %s",
                (source_id,),
            )
            return {str(r[0]) for r in cur.fetchall() if r[0]}

    def fetch_existing_norm_dob_keys(self) -> dict[tuple[str, str], list[str]]:
        """Return (normalized_name, YYYY-MM-DD) -> list of person_id strings for strict delta dedup."""
        out: dict[tuple[str, str], list[str]] = {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT normalized_name, birth_date::text, id::text
                FROM persons
                WHERE normalized_name IS NOT NULL AND birth_date IS NOT NULL
                """
            )
            for norm, dob_str, pid in cur.fetchall():
                out.setdefault((str(norm), str(dob_str)), []).append(str(pid))
        return out

    def queue_erq_candidates(self, entries: Iterable[dict[str, Any]]) -> int:
        """Idempotently insert ambiguous delta candidates into entity_resolution_queue."""
        items = list(entries)
        if not items:
            return 0
        inserted = 0
        with self._connect() as conn, conn.cursor() as cur:
            for item in items:
                ext_id = str(item["external_id"])
                notes = str(item["notes"])
                cur.execute(
                    """
                    SELECT 1 FROM entity_resolution_queue
                    WHERE source_id = %s AND external_id = %s AND status = 'pending'
                    LIMIT 1
                    """,
                    (str(item.get("source_id", "wikidata")), ext_id),
                )
                if cur.fetchone():
                    continue
                cur.execute(
                    """
                    INSERT INTO entity_resolution_queue
                      (source_id, external_id, raw_name, candidate_person_ids, match_score, status, notes)
                    VALUES (%s, %s, %s, %s::uuid[], %s, 'pending', %s)
                    """,
                    (
                        str(item.get("source_id", "wikidata")),
                        ext_id,
                        str(item["raw_name"]),
                        list(item.get("candidate_person_ids") or []),
                        float(item.get("match_score", 0.9)),
                        notes,
                    ),
                )
                inserted += cur.rowcount or 0
            conn.commit()
        return inserted

    def recompute_competition_season_players_tracked(self) -> int:
        """Recompute competition_seasons.players_tracked from COUNT(DISTINCT ps.person_id)."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE competition_seasons cs
                SET players_tracked = COALESCE(a.cnt, 0), updated_at = NOW()
                FROM (
                  SELECT cs2.id, COUNT(DISTINCT ps.person_id)::int AS cnt
                  FROM competition_seasons cs2
                  LEFT JOIN player_seasons ps ON ps.competition_season_id = cs2.id
                  GROUP BY cs2.id
                ) a
                WHERE cs.id = a.id AND cs.players_tracked IS DISTINCT FROM a.cnt
                """
            )
            updated = cur.rowcount or 0
            conn.commit()
        return updated

    def refresh_materialized_views(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT refresh_cricket_materialized_views();")
            conn.commit()
