-- 007_expansion_hygiene_and_sources.sql
-- The Long Road: Cricket — Phase 2 Expansion Plumbing, Honest Unknown Role & Trigram Search Indexes
-- 1. Register 6 unused Cricsheet people.csv cross-keys (CC-BY 4.0, 756 total values: 755 primary + key_opta_2).
-- 2. Extend persons.role CHECK with 'unknown' (zero fabrication for roster-only/PD players lacking role evidence).
-- 3. Backfill strictly provable wikipedia_lists fabricated-default 'all_rounder' rows -> 'unknown'.
-- 4. Add GIN gin_trgm_ops indexes on persons(slug) and persons(nationality) for fast /players?q= filtering
--    (reusing existing idx_persons_full_name_trgm and idx_person_aliases_trgm per m7_iter1_exp3 §3.3.2).

BEGIN;

-- 1. Cricsheet people.csv additional cross-keys (matching cricinfo_key / nvplay_key / pulse_key convention)
INSERT INTO sources (id, name, base_url, license_note, attribution_required) VALUES
  ('bigbash_key', 'Cricsheet Open key_bigbash Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE),
  ('cricingif_key', 'Cricsheet Open key_cricingif Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE),
  ('cricketworld_key', 'Cricsheet Open key_cricketworld Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE),
  ('cricheroes_key', 'Cricsheet Open key_cricheroes Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE),
  ('opta_key', 'Cricsheet Open key_opta Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv (includes key_opta_2)', TRUE),
  ('crichq_key', 'Cricsheet Open key_crichq Cross-Key', 'https://cricsheet.org/register/people.csv', 'CC-BY 4.0 cross-key column from Cricsheet people.csv', TRUE)
ON CONFLICT (id) DO NOTHING;

-- 2. Allow honest 'unknown' role when no batting/bowling/keeping evidence exists
ALTER TABLE persons DROP CONSTRAINT IF EXISTS persons_role_check;
ALTER TABLE persons
  ADD CONSTRAINT persons_role_check CHECK (
    role IN ('batter', 'bowler', 'all_rounder', 'wicketkeeper', 'unknown')
  );

-- 3. Backfill strictly provable wikipedia_lists default 'all_rounder' rows to 'unknown'
--    (wikipedia_lists._infer_t20i_table_role never emits 'all_rounder'; idempotent — 0 rows on re-run)
UPDATE persons p
SET role = 'unknown', updated_at = NOW()
WHERE p.role = 'all_rounder'
  AND EXISTS (
    SELECT 1 FROM person_external_ids e
    WHERE e.person_id = p.id AND e.source_id = 'wikipedia_lists'
  )
  AND NOT EXISTS (
    SELECT 1 FROM person_external_ids e2
    WHERE e2.person_id = p.id AND e2.source_id <> 'wikipedia_lists'
  )
  AND p.batting_hand IS NULL
  AND p.bowling_style IS NULL
  AND NOT EXISTS (
    SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id
  )
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps WHERE ps.person_id = p.id AND ps.matches > 0
  );

-- 4. Trigram GIN indexes on persons(slug) and persons(nationality) for /players?q= (pg_trgm 1.6 installed).
--    Reuses existing idx_persons_full_name_trgm and idx_person_aliases_trgm without duplicating GIN indexes
--    onto mv_player_career_summary.
CREATE INDEX IF NOT EXISTS idx_persons_slug_trgm
  ON persons USING GIN (slug gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_persons_nationality_trgm
  ON persons USING GIN (nationality gin_trgm_ops);

COMMIT;
