-- 002_materialized_views.sql
-- The Long Road: Cricket — 5 Materialized Views & Refresh Procedure

-- 1. mv_player_career_summary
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
    COUNT(DISTINCT ps.competition_id) FILTER (WHERE ps.format = 'franchise_t20')::INTEGER AS distinct_t20_leagues,
    COUNT(DISTINCT c.country) FILTER (WHERE ps.format = 'franchise_t20')::INTEGER AS distinct_t20_countries,
    COUNT(*) FILTER (WHERE cs.coverage_status = 'full_stats')::INTEGER AS full_stats_stints,
    COUNT(*) FILTER (WHERE cs.coverage_status = 'matchday_sheets')::INTEGER AS matchday_stints
  FROM player_seasons ps
  JOIN competitions c ON c.id = ps.competition_id
  JOIN competition_seasons cs ON cs.id = ps.competition_season_id
  GROUP BY ps.person_id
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
    WHEN COALESCE(sa.total_stints, 0) >= 1 THEN 'C'
    ELSE 'D'
  END AS evidence_tier,
  (COALESCE(sa.total_stints, 0) > 0) AS is_indexable
FROM persons p
LEFT JOIN stint_agg sa ON sa.person_id = p.id;

CREATE UNIQUE INDEX idx_mv_pcs_person_id ON mv_player_career_summary (person_id);
CREATE INDEX idx_mv_pcs_slug ON mv_player_career_summary (slug);
CREATE INDEX idx_mv_pcs_indexable ON mv_player_career_summary (is_indexable);

-- 2. mv_team_alumni
DROP MATERIALIZED VIEW IF EXISTS mv_team_alumni CASCADE;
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

-- 3. mv_competition_pathways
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

-- 4. mv_t20_globetrotters
DROP MATERIALIZED VIEW IF EXISTS mv_t20_globetrotters CASCADE;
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

-- 5. mv_all_format_players
DROP MATERIALIZED VIEW IF EXISTS mv_all_format_players CASCADE;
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

-- Refresh helper called after every scraper ingest batch
CREATE OR REPLACE FUNCTION refresh_cricket_materialized_views()
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
  REFRESH MATERIALIZED VIEW mv_player_career_summary;
  REFRESH MATERIALIZED VIEW mv_team_alumni;
  REFRESH MATERIALIZED VIEW mv_competition_pathways;
  REFRESH MATERIALIZED VIEW mv_t20_globetrotters;
  REFRESH MATERIALIZED VIEW mv_all_format_players;
END;
$$;
