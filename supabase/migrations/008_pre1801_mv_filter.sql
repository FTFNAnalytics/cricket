-- 008_pre1801_mv_filter.sql
-- Milestone M8 (Option B): Allow verified pre-1801 (1700-1799) historical English cricket seasons
-- in mv_player_career_summary & mv_player_format_career while continuing to exclude sentinel year 1800
-- and years < 1700. Keeps 001..007 immutable and recreates all dependent MVs and all 17 indexes.

BEGIN;

-- 1. mv_player_career_summary (exact 003 schema; ONLY season_start_year filter widened to >= 1700 AND <> 1800)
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
    MIN(ps.season_start_year) FILTER (WHERE ps.season_start_year >= 1700 AND ps.season_start_year <> 1800)::SMALLINT AS career_first_year,
    MAX(ps.season_start_year) FILTER (WHERE ps.season_start_year >= 1700 AND ps.season_start_year <> 1800)::SMALLINT AS career_last_year,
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

-- 2. mv_player_format_career (exact 003 schema; ONLY season_start_year filter widened)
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
    MIN(ps.season_start_year) FILTER (WHERE ps.season_start_year >= 1700 AND ps.season_start_year <> 1800)::SMALLINT AS first_year,
    MAX(ps.season_start_year) FILTER (WHERE ps.season_start_year >= 1700 AND ps.season_start_year <> 1800)::SMALLINT AS last_year,
    COUNT(*) FILTER (WHERE cs.coverage_status = 'full_stats')::INTEGER AS full_stats_seasons,
    COUNT(*)::INTEGER AS total_seasons,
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

-- 3. Dependent MVs dropped by CASCADE above (exact 003 schemas)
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

-- 4. Conditional ownership for service role `longroad`
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'longroad')
     AND pg_has_role(current_user, 'longroad', 'MEMBER') THEN
    ALTER MATERIALIZED VIEW mv_player_career_summary OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_player_format_career OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_team_alumni OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_t20_globetrotters OWNER TO longroad;
    ALTER MATERIALIZED VIEW mv_all_format_players OWNER TO longroad;
  END IF;
END
$$;

COMMIT;
