-- 003_full_stats_and_archive.sql
-- The Long Road: Cricket — Full 7-Format Materialized Views, Career Archive Table,
-- Venues, Person Aliases, Leaderboard Indexes, and Concurrent MV Refresh.
--
-- Idempotent migration extending 001_core_schema.sql and 002_materialized_views.sql.
-- Apply as schema owner (postgres); grants & MV ownership are transferred to role `longroad`
-- automatically when that role exists so scrapers can invoke refresh_cricket_materialized_views().

BEGIN;

-- ============================================================================
-- 1. Immutable NFKD Slug Helper (100% parity with src/lib/archetypes.ts:slugifySegment)
-- ============================================================================
-- Pure PG16 built-in NORMALIZE(..., NFKD) requires no unaccent extension and is IMMUTABLE,
-- allowing expression indexes on persons(cricket_slugify(birth_city)) and safe MV usage.
CREATE OR REPLACE FUNCTION cricket_slugify(val TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
STRICT
PARALLEL SAFE
AS $$
  SELECT NULLIF(
    TRIM(BOTH '-' FROM
      REGEXP_REPLACE(
        LOWER(REGEXP_REPLACE(NORMALIZE(val, NFKD), E'[\u0300-\u036f]+', '', 'g')),
        '[^a-z0-9]+', '-', 'g'
      )
    ),
    ''
  );
$$;

-- ============================================================================
-- 2. New Open/Permitted Sources
-- ============================================================================
INSERT INTO sources (id, name, base_url, license_note, attribution_required) VALUES
  ('wikipedia', 'English Wikipedia Cricket Infobox & Cap Archives', 'https://en.wikipedia.org', 'CC-BY-SA 4.0 Creative Commons Attribution-ShareAlike; attribution to Wikipedia contributors required', TRUE),
  ('cricketarchive_key', 'Cricsheet / Wikidata CricketArchive Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 / CC0 cross-key identifier (Cricsheet key_cricketarchive / Wikidata P2698) for deterministic identity resolution', TRUE),
  ('bcci_key', 'Cricsheet Open key_bcci Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE),
  ('pulse_key', 'Cricsheet Open key_pulse Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE),
  ('nvplay_key', 'Cricsheet Open key_nvplay Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE)
ON CONFLICT (id) DO NOTHING;

-- ============================================================================
-- 3. New Tables: player_career_totals, venues, person_aliases
-- ============================================================================

-- 3a. player_career_totals: Dedicated career-level archive stats (strictly separate from
--     ball-by-ball player_seasons to guarantee zero synthetic season splits and zero double-counting)
CREATE TABLE IF NOT EXISTS player_career_totals (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
  format TEXT NOT NULL CHECK (
    format IN (
      'test',
      'odi',
      't20i',
      'first_class',
      'list_a',
      'franchise_t20',
      'domestic_t20',
      't20_all'
    )
  ),
  matches INTEGER NOT NULL DEFAULT 0 CHECK (matches >= 0),
  innings_batted INTEGER CHECK (innings_batted IS NULL OR innings_batted >= 0),
  not_outs INTEGER CHECK (not_outs IS NULL OR not_outs >= 0),
  runs INTEGER CHECK (runs IS NULL OR runs >= 0),
  highest_score TEXT,
  batting_avg NUMERIC(7,2) CHECK (batting_avg IS NULL OR batting_avg >= 0),
  strike_rate NUMERIC(7,2) CHECK (strike_rate IS NULL OR strike_rate >= 0),
  hundreds INTEGER CHECK (hundreds IS NULL OR hundreds >= 0),
  fifties INTEGER CHECK (fifties IS NULL OR fifties >= 0),
  balls_bowled INTEGER CHECK (balls_bowled IS NULL OR balls_bowled >= 0),
  overs_bowled NUMERIC(8,1) CHECK (overs_bowled IS NULL OR overs_bowled >= 0),
  runs_conceded INTEGER CHECK (runs_conceded IS NULL OR runs_conceded >= 0),
  wickets INTEGER CHECK (wickets IS NULL OR wickets >= 0),
  bowling_avg NUMERIC(7,2) CHECK (bowling_avg IS NULL OR bowling_avg >= 0),
  economy NUMERIC(6,2) CHECK (economy IS NULL OR economy >= 0),
  best_bowling TEXT,
  five_wickets INTEGER CHECK (five_wickets IS NULL OR five_wickets >= 0),
  ten_wickets INTEGER CHECK (ten_wickets IS NULL OR ten_wickets >= 0),
  catches INTEGER CHECK (catches IS NULL OR catches >= 0),
  stumpings INTEGER CHECK (stumpings IS NULL OR stumpings >= 0),
  coverage_status TEXT NOT NULL DEFAULT 'career_summary' CHECK (
    coverage_status IN ('career_summary', 'full_stats', 'partial')
  ),
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE RESTRICT,
  source_url TEXT,
  as_of_date DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (person_id, format, source_id)
);

CREATE INDEX IF NOT EXISTS idx_player_career_totals_person
  ON player_career_totals (person_id);
CREATE INDEX IF NOT EXISTS idx_player_career_totals_format_runs
  ON player_career_totals (format, runs DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS idx_player_career_totals_format_wickets
  ON player_career_totals (format, wickets DESC NULLS LAST);

-- 3b. venues: Canonical cricket venues (populated from Cricsheet venues.csv in M2)
CREATE TABLE IF NOT EXISTS venues (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  city TEXT,
  country TEXT,
  cricinfo_venue_id TEXT,
  source_id TEXT REFERENCES sources(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_venues_name_trgm
  ON venues USING GIN (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_venues_city_country
  ON venues (country, city);
CREATE INDEX IF NOT EXISTS idx_venues_cricinfo_id
  ON venues (cricinfo_venue_id) WHERE cricinfo_venue_id IS NOT NULL;

-- 3c. person_aliases: Alternate player names / scorebook spellings (Cricsheet names.csv, Wikidata)
CREATE TABLE IF NOT EXISTS person_aliases (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
  alias_name TEXT NOT NULL,
  normalized_alias TEXT NOT NULL,
  source_id TEXT REFERENCES sources(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (person_id, normalized_alias)
);

CREATE INDEX IF NOT EXISTS idx_person_aliases_person
  ON person_aliases (person_id);
CREATE INDEX IF NOT EXISTS idx_person_aliases_normalized
  ON person_aliases (normalized_alias);
CREATE INDEX IF NOT EXISTS idx_person_aliases_trgm
  ON person_aliases USING GIN (alias_name gin_trgm_ops);

-- ============================================================================
-- 4. Composite Leaderboard, Pathway & Origin Indexes on Core Tables
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_player_seasons_format_year_person
  ON player_seasons (format, season_start_year DESC, person_id);
CREATE INDEX IF NOT EXISTS idx_player_seasons_comp_season
  ON player_seasons (competition_season_id, person_id);
CREATE INDEX IF NOT EXISTS idx_player_seasons_comp_format_year
  ON player_seasons (competition_id, format, season_start_year DESC);
CREATE INDEX IF NOT EXISTS idx_player_seasons_person_format
  ON player_seasons (person_id, format);

CREATE INDEX IF NOT EXISTS idx_persons_origin_school
  ON persons (origin_school_id) WHERE origin_school_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_persons_origin_club
  ON persons (origin_club_id) WHERE origin_club_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_persons_birth_city_slug
  ON persons (cricket_slugify(birth_city)) WHERE birth_city IS NOT NULL;

-- ============================================================================
-- 5. Expanded Materialized Views (6 total, all with non-null UNIQUE indexes)
-- ============================================================================
-- Note: Dropping mv_player_career_summary CASCADE also drops dependent MVs
-- (mv_team_alumni, mv_t20_globetrotters, mv_all_format_players), which are all
-- recreated cleanly below in dependency order.

-- 5a. mv_player_career_summary (retains all 26 original columns + adds 24 new columns)
DROP MATERIALIZED VIEW IF EXISTS mv_player_career_summary CASCADE;
CREATE MATERIALIZED VIEW mv_player_career_summary AS
WITH stint_agg AS (
  SELECT
    ps.person_id,
    COUNT(*)::INTEGER AS total_stints,
    ARRAY_AGG(DISTINCT ps.format ORDER BY ps.format) AS formats_played,
    MIN(c.tier_level)::SMALLINT AS highest_tier_reached,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 'test'), 0)::INTEGER AS test_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 'test'), 0)::INTEGER AS test_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 'test'), 0)::INTEGER AS test_wickets,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 'odi'), 0)::INTEGER AS odi_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 'odi'), 0)::INTEGER AS odi_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 'odi'), 0)::INTEGER AS odi_wickets,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 't20i'), 0)::INTEGER AS t20i_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 't20i'), 0)::INTEGER AS t20i_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 't20i'), 0)::INTEGER AS t20i_wickets,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 'franchise_t20'), 0)::INTEGER AS franchise_t20_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 'franchise_t20'), 0)::INTEGER AS franchise_t20_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 'franchise_t20'), 0)::INTEGER AS franchise_t20_wickets,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 'first_class'), 0)::INTEGER AS first_class_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 'first_class'), 0)::INTEGER AS first_class_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 'first_class'), 0)::INTEGER AS first_class_wickets,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 'list_a'), 0)::INTEGER AS list_a_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 'list_a'), 0)::INTEGER AS list_a_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 'list_a'), 0)::INTEGER AS list_a_wickets,
    COALESCE(SUM(ps.matches) FILTER (WHERE ps.format = 'domestic_t20'), 0)::INTEGER AS domestic_t20_matches,
    COALESCE(SUM(ps.runs) FILTER (WHERE ps.format = 'domestic_t20'), 0)::INTEGER AS domestic_t20_runs,
    COALESCE(SUM(ps.wickets) FILTER (WHERE ps.format = 'domestic_t20'), 0)::INTEGER AS domestic_t20_wickets,
    COALESCE(SUM(ps.matches), 0)::INTEGER AS total_matches,
    COALESCE(SUM(ps.runs), 0)::INTEGER AS total_runs,
    COALESCE(SUM(ps.wickets), 0)::INTEGER AS total_wickets,
    COALESCE(SUM(ps.catches), 0)::INTEGER AS total_catches,
    COALESCE(SUM(ps.stumpings), 0)::INTEGER AS total_stumpings,
    MIN(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::SMALLINT AS career_first_year,
    MAX(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::SMALLINT AS career_last_year,
    COUNT(DISTINCT ps.competition_id) FILTER (WHERE ps.format = 'franchise_t20')::INTEGER AS distinct_t20_leagues,
    COUNT(DISTINCT c.country) FILTER (WHERE ps.format = 'franchise_t20')::INTEGER AS distinct_t20_countries,
    COUNT(*) FILTER (WHERE cs.coverage_status = 'full_stats')::INTEGER AS full_stats_stints,
    COUNT(*) FILTER (WHERE cs.coverage_status = 'matchday_sheets')::INTEGER AS matchday_stints
  FROM player_seasons ps
  JOIN competitions c ON c.id = ps.competition_id
  JOIN competition_seasons cs ON cs.id = ps.competition_season_id
  GROUP BY ps.person_id
),
archive_agg AS (
  SELECT
    pct.person_id,
    COUNT(*)::INTEGER AS archive_format_count
  FROM player_career_totals pct
  GROUP BY pct.person_id
)
SELECT
  -- Retained 26 columns from 002_materialized_views.sql (exact names & types)
  p.id AS person_id,
  p.slug,
  p.full_name,
  p.nationality,
  p.national_team_codes,
  p.gender,
  p.role,
  COALESCE(sa.total_stints, 0) AS total_stints,
  COALESCE(sa.formats_played, '{}'::TEXT[]) AS formats_played,
  COALESCE(sa.highest_tier_reached, 5)::SMALLINT AS highest_tier_reached,
  COALESCE(sa.test_matches, 0) AS test_matches,
  COALESCE(sa.test_runs, 0) AS test_runs,
  COALESCE(sa.test_wickets, 0) AS test_wickets,
  COALESCE(sa.odi_matches, 0) AS odi_matches,
  COALESCE(sa.odi_runs, 0) AS odi_runs,
  COALESCE(sa.odi_wickets, 0) AS odi_wickets,
  COALESCE(sa.t20i_matches, 0) AS t20i_matches,
  COALESCE(sa.t20i_runs, 0) AS t20i_runs,
  COALESCE(sa.t20i_wickets, 0) AS t20i_wickets,
  COALESCE(sa.franchise_t20_matches, 0) AS franchise_t20_matches,
  COALESCE(sa.franchise_t20_runs, 0) AS franchise_t20_runs,
  COALESCE(sa.franchise_t20_wickets, 0) AS franchise_t20_wickets,
  COALESCE(sa.distinct_t20_leagues, 0) AS distinct_t20_leagues,
  COALESCE(sa.distinct_t20_countries, 0) AS distinct_t20_countries,
  CASE
    WHEN COALESCE(sa.full_stats_stints, 0) >= 2 THEN 'A'
    WHEN COALESCE(sa.full_stats_stints, 0) >= 1 OR COALESCE(sa.matchday_stints, 0) >= 2 THEN 'B'
    WHEN COALESCE(sa.total_stints, 0) >= 1 OR COALESCE(aa.archive_format_count, 0) >= 1 THEN 'C'
    ELSE 'D'
  END AS evidence_tier,
  (COALESCE(sa.total_stints, 0) > 0 OR COALESCE(aa.archive_format_count, 0) > 0) AS is_indexable,
  -- 24 new columns per PROJECT.md Interface Contracts § 1
  (
    p.is_all_format
    OR (
      COALESCE(sa.test_matches, 0) > 0
      AND COALESCE(sa.odi_matches, 0) > 0
      AND COALESCE(sa.t20i_matches, 0) > 0
    )
  ) AS is_all_format,
  COALESCE(sa.full_stats_stints, 0) AS full_stats_stints,
  COALESCE(sa.matchday_stints, 0) AS matchday_stints,
  COALESCE(sa.first_class_matches, 0) AS first_class_matches,
  COALESCE(sa.first_class_runs, 0) AS first_class_runs,
  COALESCE(sa.first_class_wickets, 0) AS first_class_wickets,
  COALESCE(sa.list_a_matches, 0) AS list_a_matches,
  COALESCE(sa.list_a_runs, 0) AS list_a_runs,
  COALESCE(sa.list_a_wickets, 0) AS list_a_wickets,
  COALESCE(sa.domestic_t20_matches, 0) AS domestic_t20_matches,
  COALESCE(sa.domestic_t20_runs, 0) AS domestic_t20_runs,
  COALESCE(sa.domestic_t20_wickets, 0) AS domestic_t20_wickets,
  COALESCE(sa.total_matches, 0) AS total_matches,
  COALESCE(sa.total_runs, 0) AS total_runs,
  COALESCE(sa.total_wickets, 0) AS total_wickets,
  COALESCE(sa.total_catches, 0) AS total_catches,
  COALESCE(sa.total_stumpings, 0) AS total_stumpings,
  sa.career_first_year,
  sa.career_last_year,
  p.batting_hand,
  p.bowling_style,
  p.birth_city,
  CASE
    WHEN p.birth_city IS NOT NULL AND TRIM(p.birth_city) <> '' THEN cricket_slugify(p.birth_city)
    ELSE NULL
  END AS birth_city_slug,
  (COALESCE(aa.archive_format_count, 0) > 0) AS has_career_archive
FROM persons p
LEFT JOIN stint_agg sa ON sa.person_id = p.id
LEFT JOIN archive_agg aa ON aa.person_id = p.id;

CREATE UNIQUE INDEX idx_mv_pcs_person_id ON mv_player_career_summary (person_id);
CREATE INDEX idx_mv_pcs_slug ON mv_player_career_summary (slug);
CREATE INDEX idx_mv_pcs_indexable ON mv_player_career_summary (is_indexable);
CREATE INDEX idx_mv_pcs_indexable_matches_slug ON mv_player_career_summary (is_indexable, total_matches DESC, slug ASC);
CREATE INDEX idx_mv_pcs_gender ON mv_player_career_summary (gender);
CREATE INDEX idx_mv_pcs_nationality ON mv_player_career_summary (nationality);
CREATE INDEX idx_mv_pcs_team_codes ON mv_player_career_summary USING GIN (national_team_codes);
CREATE INDEX idx_mv_pcs_role ON mv_player_career_summary (role);
CREATE INDEX idx_mv_pcs_birth_city_slug ON mv_player_career_summary (birth_city_slug) WHERE birth_city_slug IS NOT NULL;

-- 5b. mv_player_format_career (NEW: per-player-per-format career matrix)
DROP MATERIALIZED VIEW IF EXISTS mv_player_format_career CASCADE;
CREATE MATERIALIZED VIEW mv_player_format_career AS
WITH base AS (
  SELECT
    ps.person_id,
    ps.format,
    SUM(ps.matches)::INTEGER AS matches,
    SUM(COALESCE(ps.innings_batted, 0))::INTEGER AS innings_batted,
    SUM(COALESCE(ps.runs, 0))::INTEGER AS runs,
    (ARRAY_AGG(
      ps.highest_score
      ORDER BY
        NULLIF(REGEXP_REPLACE(ps.highest_score, '[^0-9]', '', 'g'), '')::INTEGER DESC NULLS LAST,
        (ps.highest_score LIKE '%*') DESC
    ) FILTER (WHERE ps.highest_score IS NOT NULL))[1] AS highest_score,
    SUM(COALESCE(ps.fifties, 0))::INTEGER AS fifties,
    SUM(COALESCE(ps.hundreds, 0))::INTEGER AS hundreds,
    SUM(
      CASE
        WHEN ps.advanced_stats ? 'balls_bowled' AND (ps.advanced_stats->>'balls_bowled') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_bowled')::BIGINT > 0
          THEN (ps.advanced_stats->>'balls_bowled')::BIGINT
        WHEN ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0
          THEN FLOOR(ps.overs_bowled)::BIGINT * 6 + ROUND((ps.overs_bowled - FLOOR(ps.overs_bowled)) * 10)::BIGINT
        ELSE 0
      END
    )::BIGINT AS total_balls_bowled,
    SUM(COALESCE(ps.wickets, 0))::INTEGER AS wickets,
    SUM(COALESCE(ps.five_wickets, 0))::INTEGER AS five_wickets,
    SUM(COALESCE(ps.catches, 0))::INTEGER AS catches,
    SUM(COALESCE(ps.stumpings, 0))::INTEGER AS stumpings,
    MIN(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::SMALLINT AS first_year,
    MAX(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::SMALLINT AS last_year,
    COUNT(*) FILTER (WHERE cs.coverage_status = 'full_stats')::INTEGER AS full_stats_seasons,
    COUNT(*)::INTEGER AS total_seasons,
    -- Matched-pair numerator/denominator for batting_avg (uses exact not_outs once M2 populates advanced_stats)
    SUM(CASE
      WHEN (ps.advanced_stats ? 'not_outs' AND (ps.advanced_stats->>'not_outs') ~ '^[0-9]+$' AND ps.innings_batted IS NOT NULL)
        OR (ps.batting_avg IS NOT NULL AND ps.batting_avg > 0)
        OR (ps.innings_batted IS NOT NULL AND ps.innings_batted > 0 AND ps.batting_avg IS NULL AND ps.runs IS NOT NULL AND ps.source_id = 'cricsheet')
      THEN COALESCE(ps.runs, 0)
      ELSE 0
    END)::NUMERIC AS bavg_runs,
    SUM(CASE
      WHEN ps.advanced_stats ? 'not_outs' AND (ps.advanced_stats->>'not_outs') ~ '^[0-9]+$' AND ps.innings_batted IS NOT NULL
        THEN GREATEST(ps.innings_batted - (ps.advanced_stats->>'not_outs')::INTEGER, 0)::NUMERIC
      WHEN ps.batting_avg IS NOT NULL AND ps.batting_avg > 0 AND ps.runs IS NOT NULL
        THEN ps.runs::NUMERIC / ps.batting_avg
      WHEN ps.runs = 0 AND ps.batting_avg = 0 AND ps.innings_batted IS NOT NULL AND ps.innings_batted > 0
        THEN ps.innings_batted::NUMERIC
      ELSE 0
    END) AS bavg_outs,
    -- Matched-pair numerator/denominator for strike_rate
    SUM(CASE
      WHEN (ps.advanced_stats ? 'balls_faced' AND (ps.advanced_stats->>'balls_faced') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_faced')::INTEGER > 0)
        OR (ps.strike_rate IS NOT NULL AND ps.strike_rate > 0 AND ps.runs IS NOT NULL)
      THEN COALESCE(ps.runs, 0)
      ELSE 0
    END)::NUMERIC AS sr_runs,
    SUM(CASE
      WHEN ps.advanced_stats ? 'balls_faced' AND (ps.advanced_stats->>'balls_faced') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_faced')::INTEGER > 0
        THEN (ps.advanced_stats->>'balls_faced')::NUMERIC
      WHEN ps.strike_rate IS NOT NULL AND ps.strike_rate > 0 AND ps.runs IS NOT NULL
        THEN ps.runs::NUMERIC * 100.0 / ps.strike_rate
      ELSE 0
    END) AS sr_balls,
    -- Matched-pair numerator/denominator for bowling_avg
    SUM(CASE
      WHEN ps.advanced_stats ? 'runs_conceded' AND (ps.advanced_stats->>'runs_conceded') ~ '^[0-9]+$'
        THEN (ps.advanced_stats->>'runs_conceded')::NUMERIC
      WHEN ps.bowling_avg IS NOT NULL AND ps.wickets IS NOT NULL AND ps.wickets > 0
        THEN ps.bowling_avg * ps.wickets
      WHEN ps.economy IS NOT NULL AND ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0
        THEN ps.economy * ((FLOOR(ps.overs_bowled) * 6 + ROUND((ps.overs_bowled - FLOOR(ps.overs_bowled)) * 10)) / 6.0)
      ELSE 0
    END) AS bowl_runs_conceded,
    SUM(CASE
      WHEN (ps.advanced_stats ? 'runs_conceded' AND (ps.advanced_stats->>'runs_conceded') ~ '^[0-9]+$')
        OR (ps.bowling_avg IS NOT NULL AND ps.wickets IS NOT NULL AND ps.wickets > 0)
        OR (ps.economy IS NOT NULL AND ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0)
      THEN COALESCE(ps.wickets, 0)
      ELSE 0
    END)::NUMERIC AS bowl_avg_wickets,
    -- Matched-pair numerator/denominator for economy (only rows with both runs_conceded & balls > 0)
    SUM(CASE
      WHEN (
        (ps.advanced_stats ? 'balls_bowled' AND (ps.advanced_stats->>'balls_bowled') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_bowled')::BIGINT > 0)
        OR (ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0)
      ) THEN (
        CASE
          WHEN ps.advanced_stats ? 'runs_conceded' AND (ps.advanced_stats->>'runs_conceded') ~ '^[0-9]+$'
            THEN (ps.advanced_stats->>'runs_conceded')::NUMERIC
          WHEN ps.economy IS NOT NULL AND ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0
            THEN ps.economy * ((FLOOR(ps.overs_bowled) * 6 + ROUND((ps.overs_bowled - FLOOR(ps.overs_bowled)) * 10)) / 6.0)
          WHEN ps.bowling_avg IS NOT NULL AND ps.wickets IS NOT NULL AND ps.wickets > 0
            THEN ps.bowling_avg * ps.wickets
          ELSE 0
        END
      )
      ELSE 0
    END) AS econ_runs_conceded,
    SUM(CASE
      WHEN (
        (ps.advanced_stats ? 'runs_conceded' AND (ps.advanced_stats->>'runs_conceded') ~ '^[0-9]+$')
        OR (ps.economy IS NOT NULL AND ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0)
        OR (ps.bowling_avg IS NOT NULL AND ps.wickets IS NOT NULL AND ps.wickets > 0)
      ) THEN (
        CASE
          WHEN ps.advanced_stats ? 'balls_bowled' AND (ps.advanced_stats->>'balls_bowled') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_bowled')::BIGINT > 0
            THEN (ps.advanced_stats->>'balls_bowled')::BIGINT
          WHEN ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0
            THEN FLOOR(ps.overs_bowled)::BIGINT * 6 + ROUND((ps.overs_bowled - FLOOR(ps.overs_bowled)) * 10)::BIGINT
          ELSE 0
        END
      )
      ELSE 0
    END)::NUMERIC AS econ_balls
  FROM player_seasons ps
  JOIN competition_seasons cs ON cs.id = ps.competition_season_id
  GROUP BY ps.person_id, ps.format
)
SELECT
  person_id,
  format,
  matches,
  innings_batted,
  runs,
  highest_score,
  CASE
    WHEN bavg_outs > 0 THEN ROUND(bavg_runs / bavg_outs, 2)::NUMERIC(7,2)
    ELSE NULL
  END AS batting_avg,
  CASE
    WHEN sr_balls > 0 THEN ROUND(sr_runs * 100.0 / sr_balls, 2)::NUMERIC(7,2)
    ELSE NULL
  END AS strike_rate,
  fifties,
  hundreds,
  ((total_balls_bowled / 6)::NUMERIC + ((total_balls_bowled % 6)::NUMERIC / 10.0))::NUMERIC(8,1) AS overs_bowled,
  wickets,
  CASE
    WHEN bowl_avg_wickets > 0 THEN ROUND(bowl_runs_conceded / bowl_avg_wickets, 2)::NUMERIC(7,2)
    ELSE NULL
  END AS bowling_avg,
  CASE
    WHEN econ_balls > 0 THEN ROUND(econ_runs_conceded * 6.0 / econ_balls, 2)::NUMERIC(6,2)
    ELSE NULL
  END AS economy,
  five_wickets,
  catches,
  stumpings,
  first_year,
  last_year,
  full_stats_seasons,
  total_seasons
FROM base;

CREATE UNIQUE INDEX idx_mv_pfc_person_format ON mv_player_format_career (person_id, format);
CREATE INDEX idx_mv_pfc_format_runs ON mv_player_format_career (format, runs DESC, matches DESC);
CREATE INDEX idx_mv_pfc_format_wickets ON mv_player_format_career (format, wickets DESC, matches DESC);
CREATE INDEX idx_mv_pfc_format_matches ON mv_player_format_career (format, matches DESC, runs DESC);

-- 5c. mv_team_alumni (recreated after mv_player_career_summary CASCADE drop; exact 002 columns preserved)
CREATE MATERIALIZED VIEW mv_team_alumni AS
WITH team_links AS (
  SELECT ps.team_id, ps.person_id
  FROM player_seasons ps
  UNION
  SELECT p.origin_club_id AS team_id, p.id AS person_id
  FROM persons p
  WHERE p.origin_club_id IS NOT NULL
  UNION
  SELECT p.origin_school_id AS team_id, p.id AS person_id
  FROM persons p
  WHERE p.origin_school_id IS NOT NULL
)
SELECT
  t.id AS team_id,
  t.slug AS team_slug,
  t.name AS team_name,
  t.team_type,
  t.country,
  COUNT(DISTINCT tl.person_id)::INTEGER AS total_alumni,
  COUNT(DISTINCT tl.person_id) FILTER (
    WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0
  )::INTEGER AS international_graduates,
  COUNT(DISTINCT tl.person_id) FILTER (WHERE pcs.test_matches > 0)::INTEGER AS test_graduates,
  COUNT(DISTINCT tl.person_id) FILTER (WHERE pcs.franchise_t20_matches > 0)::INTEGER AS franchise_graduates
FROM teams t
LEFT JOIN team_links tl ON tl.team_id = t.id
LEFT JOIN mv_player_career_summary pcs ON pcs.person_id = tl.person_id
GROUP BY t.id, t.slug, t.name, t.team_type, t.country;

CREATE UNIQUE INDEX idx_mv_team_alumni_id ON mv_team_alumni (team_id);
CREATE INDEX idx_mv_team_alumni_type_alumni ON mv_team_alumni (team_type, total_alumni DESC);

-- 5d. mv_competition_pathways (recreated cleanly with slug lookup index)
DROP MATERIALIZED VIEW IF EXISTS mv_competition_pathways CASCADE;
CREATE MATERIALIZED VIEW mv_competition_pathways AS
WITH first_comp AS (
  SELECT
    ps.person_id,
    ps.competition_id,
    c.slug AS comp_slug,
    c.name AS comp_name,
    c.tier_level,
    MIN(ps.season_start_year)::SMALLINT AS first_year
  FROM player_seasons ps
  JOIN competitions c ON c.id = ps.competition_id
  GROUP BY ps.person_id, ps.competition_id, c.slug, c.name, c.tier_level
)
SELECT
  src.competition_id AS from_competition_id,
  src.comp_slug AS from_slug,
  src.comp_name AS from_name,
  dst.competition_id AS to_competition_id,
  dst.comp_slug AS to_slug,
  dst.comp_name AS to_name,
  COUNT(DISTINCT src.person_id)::INTEGER AS graduates_count,
  ROUND(AVG(GREATEST(dst.first_year - src.first_year, 0))::NUMERIC, 1) AS avg_years_to_step_up
FROM first_comp src
JOIN first_comp dst
  ON dst.person_id = src.person_id
  AND dst.competition_id <> src.competition_id
  AND dst.tier_level <= src.tier_level
  AND dst.first_year >= src.first_year
GROUP BY
  src.competition_id, src.comp_slug, src.comp_name,
  dst.competition_id, dst.comp_slug, dst.comp_name;

CREATE UNIQUE INDEX idx_mv_comp_pathways_pair ON mv_competition_pathways (from_competition_id, to_competition_id);
CREATE INDEX idx_mv_comp_pathways_slugs ON mv_competition_pathways (from_slug, to_slug);

-- 5e. mv_t20_globetrotters (recreated after CASCADE drop; exact 002 columns preserved)
CREATE MATERIALIZED VIEW mv_t20_globetrotters AS
SELECT
  pcs.person_id,
  pcs.slug,
  pcs.full_name,
  pcs.nationality,
  pcs.gender,
  pcs.role,
  pcs.distinct_t20_leagues,
  pcs.distinct_t20_countries,
  pcs.franchise_t20_matches,
  pcs.franchise_t20_runs,
  pcs.franchise_t20_wickets,
  ARRAY_AGG(DISTINCT c.short_name ORDER BY c.short_name) AS league_codes
FROM mv_player_career_summary pcs
JOIN player_seasons ps ON ps.person_id = pcs.person_id AND ps.format = 'franchise_t20'
JOIN competitions c ON c.id = ps.competition_id
GROUP BY
  pcs.person_id, pcs.slug, pcs.full_name, pcs.nationality, pcs.gender, pcs.role,
  pcs.distinct_t20_leagues, pcs.distinct_t20_countries,
  pcs.franchise_t20_matches, pcs.franchise_t20_runs, pcs.franchise_t20_wickets
HAVING pcs.distinct_t20_leagues >= 3
ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC;

CREATE UNIQUE INDEX idx_mv_globetrotters_person ON mv_t20_globetrotters (person_id);

-- 5f. mv_all_format_players (recreated after CASCADE drop; exact 002 columns preserved)
CREATE MATERIALIZED VIEW mv_all_format_players AS
SELECT
  pcs.person_id,
  pcs.slug,
  pcs.full_name,
  pcs.nationality,
  pcs.national_team_codes,
  pcs.gender,
  pcs.role,
  pcs.test_matches,
  pcs.odi_matches,
  pcs.t20i_matches,
  pcs.franchise_t20_matches,
  (pcs.test_matches > 0 AND pcs.odi_matches > 0 AND pcs.t20i_matches > 0) AS has_all_three_intl,
  (CARDINALITY(pcs.national_team_codes) >= 2) AS is_dual_national
FROM mv_player_career_summary pcs
WHERE
  (pcs.test_matches > 0 AND pcs.odi_matches > 0 AND pcs.t20i_matches > 0)
  OR CARDINALITY(pcs.national_team_codes) >= 2;

CREATE UNIQUE INDEX idx_mv_all_format_person ON mv_all_format_players (person_id);

-- ============================================================================
-- 6. Concurrent Materialized View Refresh Procedure
-- ============================================================================
-- Dependency order: mv_player_career_summary MUST refresh before mv_team_alumni,
-- mv_t20_globetrotters, and mv_all_format_players.
CREATE OR REPLACE FUNCTION refresh_cricket_materialized_views()
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_player_career_summary;
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_player_format_career;
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_team_alumni;
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_competition_pathways;
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_t20_globetrotters;
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_all_format_players;
END;
$$;

-- ============================================================================
-- 7. Conditional Permissions & Ownership for Service Role `longroad`
-- ============================================================================
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'longroad')
     AND pg_has_role(current_user, 'longroad', 'MEMBER') THEN
    GRANT ALL PRIVILEGES ON TABLE player_career_totals, venues, person_aliases TO longroad;
    GRANT EXECUTE ON FUNCTION cricket_slugify(TEXT) TO longroad;
    GRANT EXECUTE ON FUNCTION refresh_cricket_materialized_views() TO longroad;
    ALTER MATERIALIZED VIEW mv_player_career_summary OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_player_format_career OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_team_alumni OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_competition_pathways OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_t20_globetrotters OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_all_format_players OWNER TO longroad;
  END IF;
END
$$;

COMMIT;
