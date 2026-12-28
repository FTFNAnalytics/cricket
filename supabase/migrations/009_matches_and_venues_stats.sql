-- M12: Cricsheet match summaries, venue player stats, venue summary & team rivalries materialized views.
-- Strictly derived from verified Cricsheet v1.1.0 ball-by-ball JSON archives (CC-BY 4.0); zero fabricated rows.

CREATE TABLE IF NOT EXISTS matches (
  cricsheet_match_id TEXT PRIMARY KEY,
  competition_id UUID NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
  competition_season_id UUID REFERENCES competition_seasons(id) ON DELETE SET NULL,
  format TEXT NOT NULL CHECK (format IN ('test','odi','t20i','first_class','list_a','franchise_t20','domestic_t20')),
  gender TEXT NOT NULL CHECK (gender IN ('men','women')),
  season_label TEXT NOT NULL,
  season_start_year SMALLINT NOT NULL,
  match_date DATE NOT NULL,
  venue_id UUID REFERENCES venues(id) ON DELETE SET NULL,
  team_a_id UUID NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  team_b_id UUID NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  toss_winner_team_id UUID REFERENCES teams(id) ON DELETE SET NULL,
  toss_decision TEXT,
  winner_team_id UUID REFERENCES teams(id) ON DELETE SET NULL,
  result_type TEXT NOT NULL CHECK (result_type IN ('win','tie','draw','no_result')),
  margin_text TEXT,
  player_of_match_id UUID REFERENCES persons(id) ON DELETE SET NULL,
  innings_scores JSONB NOT NULL DEFAULT '[]'::jsonb,
  source_id TEXT NOT NULL DEFAULT 'cricsheet' REFERENCES sources(id),
  source_url TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (team_a_id <> team_b_id)
);

CREATE INDEX IF NOT EXISTS idx_matches_date ON matches (match_date DESC);
CREATE INDEX IF NOT EXISTS idx_matches_venue ON matches (venue_id, match_date DESC);
CREATE INDEX IF NOT EXISTS idx_matches_comp_season ON matches (competition_id, season_label, match_date DESC);
CREATE INDEX IF NOT EXISTS idx_matches_teams_pair ON matches (LEAST(team_a_id, team_b_id), GREATEST(team_a_id, team_b_id), gender, match_date DESC);
CREATE INDEX IF NOT EXISTS idx_matches_pom ON matches (player_of_match_id) WHERE player_of_match_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS venue_player_stats (
  venue_id UUID NOT NULL REFERENCES venues(id) ON DELETE CASCADE,
  person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
  matches INTEGER NOT NULL DEFAULT 0,
  runs INTEGER NOT NULL DEFAULT 0,
  balls_faced INTEGER NOT NULL DEFAULT 0,
  highest_score INTEGER,
  hundreds INTEGER NOT NULL DEFAULT 0,
  fifties INTEGER NOT NULL DEFAULT 0,
  wickets INTEGER NOT NULL DEFAULT 0,
  balls_bowled INTEGER NOT NULL DEFAULT 0,
  runs_conceded INTEGER NOT NULL DEFAULT 0,
  five_wickets INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (venue_id, person_id)
);

CREATE INDEX IF NOT EXISTS idx_venue_player_runs ON venue_player_stats (venue_id, runs DESC, person_id);
CREATE INDEX IF NOT EXISTS idx_venue_player_wkts ON venue_player_stats (venue_id, wickets DESC, person_id);
CREATE INDEX IF NOT EXISTS idx_venue_player_person ON venue_player_stats (person_id, matches DESC);

DROP MATERIALIZED VIEW IF EXISTS mv_venue_summary CASCADE;
CREATE MATERIALIZED VIEW mv_venue_summary AS
WITH match_agg AS (
  SELECT
    m.venue_id,
    COUNT(*)::int AS matches_count,
    COUNT(*) FILTER (WHERE m.format = 'test')::int AS test_matches,
    COUNT(*) FILTER (WHERE m.format = 'odi')::int AS odi_matches,
    COUNT(*) FILTER (WHERE m.format = 't20i')::int AS t20i_matches,
    COUNT(*) FILTER (WHERE m.format = 'franchise_t20')::int AS franchise_matches,
    COUNT(*) FILTER (WHERE m.format IN ('first_class','list_a','domestic_t20'))::int AS domestic_matches,
    COUNT(*) FILTER (WHERE m.gender = 'women')::int AS womens_matches,
    MIN(m.match_date) AS first_match_date,
    MAX(m.match_date) AS last_match_date,
    ROUND(AVG((m.innings_scores->0->>'runs')::numeric) FILTER (
      WHERE m.format IN ('t20i','franchise_t20','domestic_t20')
        AND jsonb_array_length(m.innings_scores) > 0
        AND (m.innings_scores->0->>'runs') ~ '^\d+$'
    ), 1) AS avg_t20_first_innings_runs,
    ROUND(AVG((m.innings_scores->0->>'runs')::numeric) FILTER (
      WHERE m.format IN ('odi','list_a')
        AND jsonb_array_length(m.innings_scores) > 0
        AND (m.innings_scores->0->>'runs') ~ '^\d+$'
    ), 1) AS avg_od_first_innings_runs,
    ARRAY_AGG(DISTINCT m.format ORDER BY m.format) AS formats
  FROM matches m
  WHERE m.venue_id IS NOT NULL
  GROUP BY m.venue_id
)
SELECT
  v.id AS venue_id,
  v.slug,
  v.name,
  v.city,
  v.country,
  v.cricinfo_venue_id,
  COALESCE(ma.matches_count, 0) AS matches_count,
  COALESCE(ma.test_matches, 0) AS test_matches,
  COALESCE(ma.odi_matches, 0) AS odi_matches,
  COALESCE(ma.t20i_matches, 0) AS t20i_matches,
  COALESCE(ma.franchise_matches, 0) AS franchise_matches,
  COALESCE(ma.domestic_matches, 0) AS domestic_matches,
  COALESCE(ma.womens_matches, 0) AS womens_matches,
  ma.first_match_date,
  ma.last_match_date,
  ma.avg_t20_first_innings_runs,
  ma.avg_od_first_innings_runs,
  COALESCE(ma.formats, ARRAY[]::text[]) AS formats
FROM venues v
LEFT JOIN match_agg ma ON ma.venue_id = v.id;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_venue_summary_id ON mv_venue_summary (venue_id);
CREATE INDEX IF NOT EXISTS idx_mv_venue_summary_matches ON mv_venue_summary (matches_count DESC, slug ASC);
CREATE INDEX IF NOT EXISTS idx_mv_venue_summary_country ON mv_venue_summary (country, matches_count DESC);

DROP MATERIALIZED VIEW IF EXISTS mv_team_rivalries CASCADE;
CREATE MATERIALIZED VIEW mv_team_rivalries AS
WITH paired AS (
  SELECT
    CASE WHEN ta.slug <= tb.slug THEN ta.id ELSE tb.id END AS t1_id,
    CASE WHEN ta.slug <= tb.slug THEN tb.id ELSE ta.id END AS t2_id,
    CASE WHEN ta.slug <= tb.slug THEN ta.slug ELSE tb.slug END AS t1_slug,
    CASE WHEN ta.slug <= tb.slug THEN tb.slug ELSE ta.slug END AS t2_slug,
    CASE WHEN ta.slug <= tb.slug THEN ta.name ELSE tb.name END AS t1_name,
    CASE WHEN ta.slug <= tb.slug THEN tb.name ELSE ta.name END AS t2_name,
    CASE WHEN ta.slug <= tb.slug THEN ta.team_type ELSE tb.team_type END AS t1_type,
    CASE WHEN ta.slug <= tb.slug THEN tb.team_type ELSE ta.team_type END AS t2_type,
    m.gender,
    m.format,
    m.match_date,
    m.result_type,
    m.winner_team_id
  FROM matches m
  JOIN teams ta ON ta.id = m.team_a_id
  JOIN teams tb ON tb.id = m.team_b_id
)
SELECT
  (t1_slug || '-vs-' || t2_slug || CASE WHEN gender = 'women' THEN '-women' ELSE '' END) AS rivalry_slug,
  t1_id AS team_a_id,
  t2_id AS team_b_id,
  t1_slug AS team_a_slug,
  t1_name AS team_a_name,
  t2_slug AS team_b_slug,
  t2_name AS team_b_name,
  t1_type AS team_a_type,
  t2_type AS team_b_type,
  gender,
  COUNT(*)::int AS matches_count,
  COUNT(*) FILTER (WHERE winner_team_id = t1_id)::int AS team_a_wins,
  COUNT(*) FILTER (WHERE winner_team_id = t2_id)::int AS team_b_wins,
  COUNT(*) FILTER (WHERE result_type = 'draw')::int AS draws,
  COUNT(*) FILTER (WHERE result_type = 'tie')::int AS ties,
  COUNT(*) FILTER (WHERE result_type = 'no_result')::int AS no_results,
  ARRAY_AGG(DISTINCT format ORDER BY format) AS formats,
  MIN(match_date) AS first_match_date,
  MAX(match_date) AS last_match_date
FROM paired
GROUP BY t1_id, t2_id, t1_slug, t2_slug, t1_name, t2_name, t1_type, t2_type, gender;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_team_rivalries_slug ON mv_team_rivalries (rivalry_slug);
CREATE INDEX IF NOT EXISTS idx_mv_team_rivalries_matches ON mv_team_rivalries (matches_count DESC, rivalry_slug ASC);

CREATE OR REPLACE FUNCTION refresh_match_materialized_views() RETURNS void AS $$
BEGIN
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_venue_summary;
  REFRESH MATERIALIZED VIEW CONCURRENTLY mv_team_rivalries;
END;
$$ LANGUAGE plpgsql;
