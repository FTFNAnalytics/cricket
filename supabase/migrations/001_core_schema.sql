-- 001_core_schema.sql
-- The Long Road: Cricket — Core PostgreSQL 16 Schema
-- Tracks global men's and women's cricket pathways across International (Test, ODI, T20I),
-- Franchise T20, Domestic First-Class/List A/T20, U19 World Cups, Grade Cricket, Schools, and Academies.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 1. Sources (Open/Permitted Data Registry)
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  base_url TEXT NOT NULL,
  license_note TEXT NOT NULL,
  attribution_required BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO sources (id, name, base_url, license_note, attribution_required) VALUES
  ('cricsheet', 'Cricsheet Open Cricket Data', 'https://cricsheet.org', 'CC-BY 4.0 / Open Match & People Register; attribution to Cricsheet.org required', TRUE),
  ('wikidata', 'Wikidata Structured Knowledge Base', 'https://www.wikidata.org', 'CC0 1.0 Universal Public Domain Dedication', FALSE),
  ('icc_official', 'International Cricket Council Archives', 'https://www.icc-cricket.com', 'Public competition & U19 World Cup squad records', TRUE),
  ('bcci_domestic', 'BCCI Domestic Archives (Ranji / SMAT / Vijay Hazare)', 'https://www.bcci.tv', 'Official domestic match & squad records', TRUE),
  ('ca_domestic', 'Cricket Australia PlayHQ / Shield & Grade Archives', 'https://www.cricket.com.au', 'Official domestic & Australian Premier/Grade records', TRUE),
  ('ecb_domestic', 'ECB County & Premier League Archives', 'https://www.ecb.co.uk', 'Official County Championship, Blast & MCCU records', TRUE),
  ('nz_cricket', 'New Zealand Cricket Archives', 'https://www.nzc.nz', 'Official Plunket Shield & Super Smash records', TRUE),
  ('csa_domestic', 'Cricket South Africa Archives', 'https://cricket.co.za', 'Official CSA 4-Day & schools pathway records', TRUE),
  ('pcb_domestic', 'Pakistan Cricket Board Archives', 'https://www.pcb.com.pk', 'Official Quaid-e-Azam Trophy & PSL records', TRUE),
  ('cricinfo_key', 'Cricsheet Open key_cricinfo Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv used for deterministic Wikidata P2697 joins', TRUE),
  ('cricbuzz_key', 'Cricsheet Open key_cricbuzz Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE)
ON CONFLICT (id) DO NOTHING;

-- 2. Teams (National teams, A-teams, U19 teams, franchises, states, counties, grade clubs, schools, universities, academies)
CREATE TABLE IF NOT EXISTS teams (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  short_name TEXT,
  team_type TEXT NOT NULL CHECK (
    team_type IN (
      'national_team',
      'a_team',
      'u19_team',
      'franchise',
      'domestic_state',
      'county',
      'grade_club',
      'school',
      'university',
      'academy'
    )
  ),
  country TEXT NOT NULL,
  region TEXT,
  board_body TEXT,
  founded_year SMALLINT,
  official_url TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_teams_name_trgm ON teams USING GIN (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_teams_type_country ON teams (team_type, country);

-- 3. Persons (Disambiguated cricketers — never silently merge homonyms)
CREATE TABLE IF NOT EXISTS persons (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slug TEXT NOT NULL UNIQUE,
  full_name TEXT NOT NULL,
  normalized_name TEXT NOT NULL,
  birth_date DATE,
  birth_city TEXT,
  birth_region TEXT,
  nationality TEXT NOT NULL,
  national_team_codes TEXT[] NOT NULL DEFAULT '{}'::TEXT[],
  gender TEXT NOT NULL CHECK (gender IN ('men', 'women')),
  role TEXT NOT NULL CHECK (role IN ('batter', 'bowler', 'all_rounder', 'wicketkeeper')),
  batting_hand TEXT,
  bowling_style TEXT,
  is_all_format BOOLEAN NOT NULL DEFAULT FALSE,
  origin_club_id UUID REFERENCES teams(id) ON DELETE SET NULL,
  origin_school_id UUID REFERENCES teams(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_persons_full_name_trgm ON persons USING GIN (full_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_persons_normalized_name ON persons (normalized_name);
CREATE INDEX IF NOT EXISTS idx_persons_nationality ON persons (nationality);
CREATE INDEX IF NOT EXISTS idx_persons_team_codes ON persons USING GIN (national_team_codes);

-- 4. Person External IDs (Cricsheet 8-char hex identifier is primary deterministic backbone)
CREATE TABLE IF NOT EXISTS person_external_ids (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE RESTRICT,
  external_id TEXT NOT NULL,
  source_url TEXT,
  confidence TEXT NOT NULL DEFAULT 'exact',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (source_id, external_id)
);

CREATE INDEX IF NOT EXISTS idx_person_ext_person ON person_external_ids (person_id);

-- 5. Entity Resolution Hold Queue (Never auto-merge ambiguous South Asian or global homonyms)
CREATE TABLE IF NOT EXISTS entity_resolution_queue (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE RESTRICT,
  external_id TEXT,
  raw_name TEXT NOT NULL,
  candidate_person_ids UUID[] NOT NULL DEFAULT '{}'::UUID[],
  match_score REAL NOT NULL DEFAULT 0.0,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'merged')),
  notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_erq_status ON entity_resolution_queue (status, created_at DESC);

-- 6. Competitions (Multi-format global pyramid)
CREATE TABLE IF NOT EXISTS competitions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  short_name TEXT,
  format TEXT NOT NULL CHECK (
    format IN (
      'test',
      'odi',
      't20i',
      'first_class',
      'list_a',
      'franchise_t20',
      'domestic_t20'
    )
  ),
  gender TEXT NOT NULL CHECK (gender IN ('men', 'women')),
  tier_level SMALLINT NOT NULL CHECK (tier_level BETWEEN 1 AND 5),
  country TEXT NOT NULL,
  governing_body TEXT,
  official_url TEXT,
  description_md TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_competitions_name_trgm ON competitions USING GIN (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_competitions_format_tier ON competitions (format, tier_level);

-- 7. Competition Seasons (Explicit coverage_status guardrail — zero fabricated totals)
CREATE TABLE IF NOT EXISTS competition_seasons (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  competition_id UUID NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
  season_label TEXT NOT NULL,
  season_start_year SMALLINT NOT NULL,
  coverage_status TEXT NOT NULL CHECK (
    coverage_status IN ('planned', 'roster_only', 'matchday_sheets', 'full_stats')
  ),
  matches_tracked INTEGER NOT NULL DEFAULT 0,
  players_tracked INTEGER NOT NULL DEFAULT 0,
  source_id TEXT REFERENCES sources(id) ON DELETE SET NULL,
  source_url TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (competition_id, season_label)
);

CREATE INDEX IF NOT EXISTS idx_comp_seasons_comp_year ON competition_seasons (competition_id, season_start_year DESC);

-- 8. Player Seasons (Verified multi-format stints)
CREATE TABLE IF NOT EXISTS player_seasons (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
  competition_id UUID NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
  competition_season_id UUID NOT NULL REFERENCES competition_seasons(id) ON DELETE CASCADE,
  team_id UUID NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  season_label TEXT NOT NULL,
  season_start_year SMALLINT NOT NULL,
  format TEXT NOT NULL CHECK (
    format IN (
      'test',
      'odi',
      't20i',
      'first_class',
      'list_a',
      'franchise_t20',
      'domestic_t20'
    )
  ),
  matches INTEGER NOT NULL DEFAULT 0,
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
  source_id TEXT REFERENCES sources(id) ON DELETE SET NULL,
  source_url TEXT,
  UNIQUE (person_id, competition_season_id, team_id)
);

CREATE INDEX IF NOT EXISTS idx_player_seasons_person ON player_seasons (person_id, season_start_year DESC);
CREATE INDEX IF NOT EXISTS idx_player_seasons_comp ON player_seasons (competition_id, season_start_year DESC);
CREATE INDEX IF NOT EXISTS idx_player_seasons_team ON player_seasons (team_id, season_start_year DESC);
CREATE INDEX IF NOT EXISTS idx_player_seasons_format ON player_seasons (format);

-- 9. Player Honors (Caps, World Cups, IPL/WPL Titles, U19 WC, ICC & Wisden Honors)
CREATE TABLE IF NOT EXISTS player_honors (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
  honor_type TEXT NOT NULL CHECK (
    honor_type IN (
      'test_cap',
      'odi_cap',
      't20i_cap',
      'world_cup_winner',
      'ipl_title',
      'wpl_title',
      'u19_world_cup',
      'icc_award',
      'wisden_five',
      'hall_of_fame'
    )
  ),
  title TEXT NOT NULL,
  year SMALLINT,
  team_or_nation TEXT,
  cap_number INTEGER,
  source_id TEXT REFERENCES sources(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_player_honors_person ON player_honors (person_id, year DESC);
CREATE INDEX IF NOT EXISTS idx_player_honors_type ON player_honors (honor_type, year DESC);
