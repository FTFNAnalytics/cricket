-- scripts/cleanup-hygiene-m9.sql
-- Milestone M9 (F16, Iter 1 + Iter 2): Idempotent natural-key PD OCR hygiene cleanup (zero raw UUIDs).
-- Covers:
--   1. Edward Pooley alias on Ted Pooley (England, b. 1842-02-13)
--   2. C. E. Hatfleld -> C. E. Hatfield typo fix
--   3. 5 M9 alternate-spelling historical aliases (Lownsboro, Ottoway, Burbridge, Kirchoffer, Phillipson)
--   4. Verified aliases for 16 intra-M9 dropped-middle-initial dupes, R. J. Atthill, F. Solbee, S. Dean, T. Armytage
--   5. Delete 38 verified duplicate/OCR-typo IA-only persons (keeps R. Garnett != R. J. Garnett, H. T. Why, A. Waad!)
--   6. Rename 4 uncolliding M9 OCR/spelling typos (A. E. Garnier, H. J. Perkins, G. F. Gorringe, F. Dickinson)
--   7. Re-attribute 3 cihm_05337 touring-side rows (E. Fitzgerald, W. Synnott -> Ireland; A. P. Bussier -> US)
--   8. Fix 9 pre-M9 AmericanCricketerV3839 1851 obituary sticky-year rows -> 1915 & resolve 5 spurious pending ERQ rows
--   9. Backfill honest role='unknown' on M9 generic_xi dismissal-only batters (Patterns B/D/E)
--  10. Delete orphan historical competition_seasons (canadian/1890, north-american/1851) & recompute players_tracked
-- After COMMIT, run `SELECT refresh_cricket_materialized_views();` OUTSIDE this transaction.

BEGIN;

-- 1. Add 'Edward Pooley' alias on Ted Pooley (idempotent via ON CONFLICT DO NOTHING)
INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, 'Edward Pooley', 'edward pooley', 'internet_archive_pd'
FROM persons p
WHERE p.full_name = 'Ted Pooley'
  AND p.birth_date = DATE '1842-02-13'
  AND p.nationality = 'England'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

-- 2. Fix existing DB OCR typo 'C. E. Hatfleld' -> 'C. E. Hatfield' (preserves external_id/slug)
UPDATE persons p
SET full_name = 'C. E. Hatfield',
    normalized_name = 'c e hatfield'
FROM person_external_ids e
WHERE e.person_id = p.id
  AND e.source_id = 'internet_archive_pd'
  AND e.external_id = 'ia-pd:united-states:c-e-hatfleld:1897'
  AND (p.full_name <> 'C. E. Hatfield' OR p.normalized_name <> 'c e hatfield');

-- 3. Add verified alternate-spelling historical aliases discovered during M9 volume audit
--    (prevents OCR/historical spelling variants from duplicating existing DB identities).
INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, 'H. F. Lownsboro', 'h f lownsboro', 'internet_archive_pd'
FROM persons p
WHERE p.full_name = 'H. F. Lownsborough'
  AND p.nationality = 'United States'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, 'C. J. Ottoway', 'c j ottoway', 'internet_archive_pd'
FROM persons p
WHERE p.full_name = 'Cuthbert Ottaway'
  AND p.birth_date = DATE '1850-07-19'
  AND p.nationality = 'England'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, 'F. Burbridge', 'f burbridge', 'internet_archive_pd'
FROM persons p
WHERE p.full_name = 'Frederick Burbidge'
  AND p.birth_date = DATE '1832-11-23'
  AND p.nationality = 'England'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, 'J. N. Kirchoffer', 'j n kirchoffer', 'internet_archive_pd'
FROM persons p
WHERE p.full_name = 'John Nesbitt Kirchhoffer'
  AND p.birth_date = DATE '1848-05-05'
  AND p.nationality = 'Canada'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, 'H. Phillipson', 'h phillipson', 'internet_archive_pd'
FROM persons p
WHERE p.full_name = 'Hylton Philipson'
  AND p.birth_date = DATE '1866-06-08'
  AND p.nationality = 'England'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

-- 4. Verified aliases (genuine short-forms, R. J. Atthill, F. Solbee, S. Dean, T. Armytage; zero garbled typos)
INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, v.alias_name, v.norm_alias, 'internet_archive_pd'
FROM (VALUES
  ('ia-pd:canada:a-m-baines:1895', 'A. Baines', 'a baines'),
  ('ia-pd:canada:w-m-bannatyne:1895', 'W. Bannatyne', 'w bannatyne'),
  ('ia-pd:canada:f-c-blake:1895', 'F. Blake', 'f blake'),
  ('ia-pd:canada:r-r-boulton:1895', 'R. Boulton', 'r boulton'),
  ('ia-pd:canada:j-s-bowbanks:1895', 'J. Bowbanks', 'j bowbanks'),
  ('ia-pd:canada:a-p-bussier:1895', 'A. Bussier', 'a bussier'),
  ('ia-pd:canada:a-b-cameron:1895', 'A. Cameron', 'a cameron'),
  ('ia-pd:canada:s-o-richards:1895', 'S. Richards', 's richards'),
  ('ia-pd:canada:a-w-spragge:1895', 'A. Spragge', 'a spragge'),
  ('ia-pd:canada:f-w-armstrong:1875', 'F. Armstrong', 'f armstrong'),
  ('ia-pd:canada:r-d-gamble:1875', 'R. Gamble', 'r gamble'),
  ('ia-pd:canada:e-w-spragge:1875', 'E. Spragge', 'e spragge'),
  ('ia-pd:england:j-s-holden:1895', 'J. Holden', 'j holden'),
  ('ia-pd:england:r-w-skipwith:1895', 'R. Skipwith', 'r skipwith'),
  ('ia-pd:england:f-s-w-cornwallis:1895', 'F. S. Cornwallis', 'f s cornwallis'),
  ('ia-pd:england:w-h-h-sitwell:1895', 'W. H. Sitwell', 'w h sitwell'),
  ('ia-pd:england:r-t-atthill:1895', 'R. J. Atthill', 'r j atthill')
) AS v(target_eid, alias_name, norm_alias)
JOIN person_external_ids e ON e.source_id = 'internet_archive_pd' AND e.external_id = v.target_eid
JOIN persons p ON p.id = e.person_id
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT p.id, v.alias_name, v.norm_alias, 'internet_archive_pd'
FROM (VALUES
  ('wikidata', 'Q5489697', 'F. Solbee', 'f solbee'),
  ('wikidata', 'Q7659895', 'S. Dean', 's dean'),
  ('cricsheet', 'ec4a7cb5', 'T. Armytage', 't armytage')
) AS v(src, eid, alias_name, norm_alias)
JOIN person_external_ids e ON e.source_id = v.src AND e.external_id = v.eid
JOIN persons p ON p.id = e.person_id
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

-- 5. Delete 38 verified duplicate/OCR-typo IA-only persons (keeps R. Garnett, H. T. Why, A. Waad!)
DELETE FROM persons p
WHERE p.id IN (
  SELECT e.person_id FROM person_external_ids e
  WHERE e.source_id = 'internet_archive_pd'
    AND e.external_id IN (
      -- 16 intra-M9 dropped-middle-initial dupes + R. J. Atthill (17)
      'ia-pd:canada:a-baines:1895', 'ia-pd:canada:w-bannatyne:1895', 'ia-pd:canada:f-blake:1895',
      'ia-pd:canada:r-boulton:1895', 'ia-pd:canada:j-bowbanks:1895', 'ia-pd:canada:a-bussier:1895',
      'ia-pd:canada:a-cameron:1895', 'ia-pd:canada:s-richards:1895', 'ia-pd:canada:a-spragge:1895',
      'ia-pd:canada:f-armstrong:1895', 'ia-pd:canada:r-gamble:1895', 'ia-pd:canada:e-spragge:1895',
      'ia-pd:england:j-holden:1895', 'ia-pd:england:r-skipwith:1895',
      'ia-pd:england:f-s-cornwallis:1895', 'ia-pd:england:w-h-sitwell:1895',
      'ia-pd:england:r-j-atthill:1895',
      -- 3 M9 cross-DB dupes
      'ia-pd:england:c-j-gierke:1895', 'ia-pd:england:g-e-gobb:1895', 'ia-pd:england:f-solbee:1895',
      -- 11 M7 cross-DB dupes
      'ia-pd:united-states:s-dean:1910', 'ia-pd:united-states:w-h-savon:1905',
      'ia-pd:united-states:j-b-kins:1890', 'ia-pd:united-states:f-l-altemns:1891',
      'ia-pd:united-states:j-p-dornau:1895', 'ia-pd:united-states:j-p-doman:1913',
      'ia-pd:canada:g-s-lvon:1890', 'ia-pd:canada:h-s-reld:1892',
      'ia-pd:united-states:h-g-piarce:1892', 'ia-pd:england:t-armytage:1875',
      'ia-pd:united-states:n-m-gregg:1915',
      -- 7 M7 OCR typos
      'ia-pd:united-states:j-m-slioemaker:1894', 'ia-pd:united-states:h-s-hamed:1913',
      'ia-pd:united-states:j-n-heury:1895', 'ia-pd:united-states:k-w-frascr:1891',
      'ia-pd:united-states:d-a-roherts:1905', 'ia-pd:united-states:j-h-masun:1894',
      'ia-pd:united-states:h-r-meeu:1895'
    )
)
AND NOT EXISTS (SELECT 1 FROM person_external_ids e2 WHERE e2.person_id = p.id AND e2.source_id <> 'internet_archive_pd')
AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id)
AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id);

-- 6. Rename 4 uncolliding M9 OCR/spelling typos (preserves external_id/slug)
UPDATE persons p SET full_name = v.new_name, normalized_name = v.new_norm, updated_at = NOW()
FROM (VALUES
  ('ia-pd:england:a-e-gamier:1895', 'A. E. Garnier', 'a e garnier'),
  ('ia-pd:england:h-j-ferkins:1895', 'H. J. Perkins', 'h j perkins'),
  ('ia-pd:england:g-f-corringe:1895', 'G. F. Gorringe', 'g f gorringe'),
  ('ia-pd:england:f-dickenson:1895', 'F. Dickinson', 'f dickinson')
) AS v(eid, new_name, new_norm)
JOIN person_external_ids e ON e.source_id = 'internet_archive_pd' AND e.external_id = v.eid
WHERE p.id = e.person_id AND (p.full_name <> v.new_name OR p.normalized_name <> v.new_norm);

-- 7. Re-attribute 3 cihm_05337 touring-side rows (E. Fitzgerald, W. Synnott -> Ireland; A. P. Bussier -> US)
INSERT INTO competition_seasons (competition_id, season_label, season_start_year, coverage_status, matches_tracked, players_tracked, source_id, source_url)
SELECT c.id, '1895', 1895, 'roster_only', 0, 0, 'internet_archive_pd', 'https://archive.org/details/cihm_05337'
FROM competitions c WHERE c.slug = 'irish-historical-club-cricket'
ON CONFLICT (competition_id, season_label) DO NOTHING;

UPDATE persons p SET nationality = 'Ireland', updated_at = NOW()
FROM person_external_ids e
WHERE e.person_id = p.id AND e.source_id = 'internet_archive_pd'
  AND e.external_id IN ('ia-pd:canada:e-fitzgerald:1895', 'ia-pd:canada:w-synnott:1895')
  AND p.nationality <> 'Ireland';

UPDATE player_seasons ps
SET competition_id = c.id, competition_season_id = cs.id, team_id = t.id
FROM person_external_ids e, competitions c, competition_seasons cs, teams t
WHERE e.person_id = ps.person_id AND e.source_id = 'internet_archive_pd' AND ps.source_id = 'internet_archive_pd'
  AND e.external_id IN ('ia-pd:canada:e-fitzgerald:1895', 'ia-pd:canada:w-synnott:1895')
  AND c.slug = 'irish-historical-club-cricket' AND cs.competition_id = c.id AND cs.season_label = '1895'
  AND t.slug = 'ireland-xi-historical' AND ps.team_id <> t.id;

UPDATE persons p SET nationality = 'United States', updated_at = NOW()
FROM person_external_ids e
WHERE e.person_id = p.id AND e.source_id = 'internet_archive_pd'
  AND e.external_id = 'ia-pd:canada:a-p-bussier:1895' AND p.nationality <> 'United States';

UPDATE player_seasons ps
SET competition_id = c.id, competition_season_id = cs.id, team_id = t.id
FROM person_external_ids e, competitions c, competition_seasons cs, teams t
WHERE e.person_id = ps.person_id AND e.source_id = 'internet_archive_pd' AND ps.source_id = 'internet_archive_pd'
  AND e.external_id = 'ia-pd:canada:a-p-bussier:1895'
  AND c.slug = 'north-american-historical-club-cricket' AND cs.competition_id = c.id AND cs.season_label = '1895'
  AND t.slug = 'north-american-xi-historical' AND ps.team_id <> t.id;

-- 8. Fix 9 pre-M9 AmericanCricketerV3839 1851 sticky-year rows -> 1915 & resolve 5 spurious pending ERQ rows
UPDATE player_seasons ps
SET competition_season_id = cs1915.id, season_label = '1915', season_start_year = 1915
FROM competitions c, competition_seasons cs1915
WHERE ps.competition_id = c.id AND c.slug = 'north-american-historical-club-cricket'
  AND ps.source_id = 'internet_archive_pd'
  AND ps.source_url = 'https://archive.org/details/AmericanCricketerV3839'
  AND ps.season_start_year = 1851
  AND cs1915.competition_id = c.id AND cs1915.season_label = '1915';

UPDATE person_external_ids e
SET external_id = replace(e.external_id, ':1851', ':1915')
WHERE e.source_id = 'internet_archive_pd'
  AND e.external_id IN (
    'ia-pd:united-states:c-g-wharton:1851', 'ia-pd:united-states:e-opie:1851',
    'ia-pd:united-states:g-e-ryder:1851', 'ia-pd:united-states:i-winrow:1851',
    'ia-pd:united-states:j-drohan:1851', 'ia-pd:united-states:s-barlow:1851',
    'ia-pd:united-states:s-g-barlow:1851', 'ia-pd:united-states:w-gale:1851',
    'ia-pd:united-states:w-sunderland:1851'
  )
  AND NOT EXISTS (
    SELECT 1 FROM person_external_ids e2
    WHERE e2.source_id = 'internet_archive_pd' AND e2.external_id = replace(e.external_id, ':1851', ':1915')
  );

UPDATE entity_resolution_queue
SET status = 'rejected',
    notes = notes || ' | m9_hygiene: resolved — pre-M9 1851 obituary sticky prose year corrected to 1915; no homonym conflict'
WHERE source_id = 'internet_archive_pd' AND status = 'pending'
  AND external_id IN (
    'ia-pd:united-states:e-opie:1915', 'ia-pd:united-states:g-e-ryder:1915',
    'ia-pd:united-states:s-barlow:1915', 'ia-pd:united-states:w-gale:1915',
    'ia-pd:united-states:w-sunderland:1915'
  );

-- 9. Backfill honest role='unknown' on M9 generic_xi dismissal-only batters (Patterns B/D/E)
UPDATE persons p SET role = 'unknown', updated_at = NOW()
FROM player_seasons ps, teams t
WHERE ps.person_id = p.id AND ps.source_id = 'internet_archive_pd' AND t.id = ps.team_id
  AND p.created_at >= TIMESTAMPTZ '2026-12-27 13:36:00+00'
  AND t.slug LIKE '%-xi-historical' AND p.role = 'batter';

-- 10. Delete orphan historical competition_seasons (canadian/1890, north-american/1851) & recompute players_tracked
DELETE FROM competition_seasons cs
USING competitions c
WHERE cs.competition_id = c.id
  AND c.slug IN ('canadian-historical-club-cricket', 'english-historical-club-cricket', 'north-american-historical-club-cricket', 'irish-historical-club-cricket')
  AND cs.source_id = 'internet_archive_pd'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.competition_season_id = cs.id);

UPDATE competition_seasons cs
SET players_tracked = COALESCE(a.cnt, 0), updated_at = NOW()
FROM (
  SELECT cs2.id, COUNT(DISTINCT ps.person_id)::int AS cnt
  FROM competition_seasons cs2
  LEFT JOIN player_seasons ps ON ps.competition_season_id = cs2.id
  GROUP BY cs2.id
) a
WHERE cs.id = a.id AND cs.players_tracked IS DISTINCT FROM a.cnt;

COMMIT;
