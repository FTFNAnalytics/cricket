-- M11 Targeted Hygiene Cleanup (idempotent, zero UUIDs).
-- 1. Remove bogus wikipedia_lists ranji-trophy stints attached to IPL franchise team 'pune-warriors-india'
--    (44/45 overlap Cricsheet's indian-premier-league / pune-warriors; remaining 1 is IPL signing Michael Clarke).
-- 2. Remove bogus Wave-4 wikipedia 'auckland' / 'plunket-shield' 1993 stint on Sri Lankan batter sanjeewa-silva-q7418532.
-- 3. Recompute competition_seasons.players_tracked after deletes (separate statement for accurate MVCC visibility).
-- 4. Remove orphaned 'pune-warriors-india' team row and zero-player roster_only competition_seasons.

CREATE TEMP TABLE _m11_touched_cs (id UUID PRIMARY KEY) ON COMMIT DROP;

WITH del_pwi AS (
  DELETE FROM player_seasons ps
  USING teams t, competitions c
  WHERE ps.team_id = t.id
    AND ps.competition_id = c.id
    AND t.slug = 'pune-warriors-india'
    AND c.slug = 'ranji-trophy'
    AND ps.source_id = 'wikipedia_lists'
  RETURNING ps.competition_season_id
),
del_silva AS (
  DELETE FROM player_seasons ps
  USING persons p, teams t, competitions c
  WHERE ps.person_id = p.id
    AND ps.team_id = t.id
    AND ps.competition_id = c.id
    AND p.slug = 'sanjeewa-silva-q7418532'
    AND t.slug = 'auckland'
    AND c.slug = 'plunket-shield'
    AND ps.season_label = '1993'
    AND ps.source_id = 'wikipedia'
  RETURNING ps.competition_season_id
)
INSERT INTO _m11_touched_cs (id)
SELECT competition_season_id FROM del_pwi
UNION
SELECT competition_season_id FROM del_silva
ON CONFLICT DO NOTHING;

UPDATE competition_seasons cs
SET players_tracked = sub.cnt,
    updated_at = NOW()
FROM (
  SELECT t.id, COUNT(DISTINCT ps.person_id) AS cnt
  FROM _m11_touched_cs t
  LEFT JOIN player_seasons ps ON ps.competition_season_id = t.id
  GROUP BY t.id
) sub
WHERE cs.id = sub.id
  AND cs.players_tracked IS DISTINCT FROM sub.cnt;

DELETE FROM teams t
WHERE t.slug = 'pune-warriors-india'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

DELETE FROM competition_seasons cs
WHERE cs.coverage_status = 'roster_only'
  AND cs.source_id IN ('wikipedia_lists', 'wikipedia')
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.competition_season_id = cs.id);
