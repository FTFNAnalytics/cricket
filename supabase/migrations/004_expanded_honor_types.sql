-- 004_expanded_honor_types.sql
-- Extend player_honors.honor_type CHECK constraint with franchise_title and domestic_title
-- for verified Cricsheet Finals XIs, and add a UNIQUE index for idempotent batch upserts.

BEGIN;

ALTER TABLE player_honors
  DROP CONSTRAINT IF EXISTS player_honors_honor_type_check;

ALTER TABLE player_honors
  ADD CONSTRAINT player_honors_honor_type_check CHECK (
    honor_type IN (
      'test_cap',
      'odi_cap',
      't20i_cap',
      'world_cup_winner',
      'ipl_title',
      'wpl_title',
      'franchise_title',
      'domestic_title',
      'u19_world_cup',
      'icc_award',
      'wisden_five',
      'hall_of_fame'
    )
  );

CREATE UNIQUE INDEX IF NOT EXISTS uq_player_honors_person_type_title
  ON player_honors (person_id, honor_type, title);

COMMIT;
