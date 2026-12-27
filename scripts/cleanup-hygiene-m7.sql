-- scripts/cleanup-hygiene-m7.sql
-- Milestone M7 (F13): Idempotent natural-key data-hygiene cleanup for wikipedia_lists & internet_archive_pd.
-- DRY RUN NOTE: Verified with ROLLBACK first (exact counts matched m7_iter1_exp1 baseline).
-- To preview on another DB without mutating data, temporarily replace final COMMIT with ROLLBACK.
-- After COMMIT, run `SELECT refresh_cricket_materialized_views();` OUTSIDE the transaction.

BEGIN;

-- 1a. Delete 205 exclusive non-cricket wikipedia_lists persons (195 F.C. + 10 museum/people/Kent/British_Pakistanis)
-- Expected on baseline facc0d5: DELETE 205
WITH del_wl_205 AS (
  SELECT DISTINCT e.person_id
  FROM person_external_ids e
  WHERE e.source_id = 'wikipedia_lists'
    AND (
      e.source_url ~* 'F\.C\.'
      OR e.source_url ~* '(List_of_museums_in_Somerset|List_of_British_Pakistanis|List_of_people_from_Northumberland|List_of_people_from_Sussex|List_of_University_of_Kent_people)'
    )
    AND NOT EXISTS (
      SELECT 1 FROM person_external_ids e2
      WHERE e2.person_id = e.person_id AND e2.source_id <> 'wikipedia_lists'
    )
)
DELETE FROM persons WHERE id IN (SELECT person_id FROM del_wl_205);

-- 1b. Delete 7 exclusive IPL personnel-changes coaches/physios/analyst (verified non-player support staff)
-- Expected on baseline facc0d5: DELETE 7
WITH del_ipl_7 AS (
  SELECT DISTINCT e.person_id
  FROM person_external_ids e
  WHERE e.source_id = 'wikipedia_lists'
    AND e.source_url ~* 'Indian_Premier_League_personnel_changes'
    AND NOT EXISTS (
      SELECT 1 FROM person_external_ids e2
      WHERE e2.person_id = e.person_id AND e2.source_id <> 'wikipedia_lists'
    )
)
DELETE FROM persons WHERE id IN (SELECT person_id FROM del_ipl_7);

-- 1c. Delete 19 exclusive Surrey CCC Presidents (16 with 1 stint + 3 with 0 stints; verified non-player admins/patrons)
-- Expected on baseline facc0d5: DELETE 19
WITH del_surrey_19 AS (
  SELECT DISTINCT e.person_id
  FROM person_external_ids e
  WHERE e.source_id = 'wikipedia_lists'
    AND e.source_url ~* 'List_of_presidents_of_Surrey_County_Cricket_Club'
    AND NOT EXISTS (
      SELECT 1 FROM person_external_ids e2
      WHERE e2.person_id = e.person_id AND e2.source_id <> 'wikipedia_lists'
    )
)
DELETE FROM persons WHERE id IN (SELECT person_id FROM del_surrey_19);

-- 2. Delete bogus wikipedia_lists player_seasons stints ONLY (preserves all 24 real F.C. cricketers & all real players on malformed teams)
-- Expected on baseline facc0d5: DELETE 1170
DELETE FROM player_seasons
WHERE source_id = 'wikipedia_lists'
  AND (
    team_id IN (
      SELECT id FROM teams
      WHERE slug LIKE '%-f-c-%'
         OR slug IN (
           '2008-indian-premier-league-auctions-and-personnel-signings',
           '2009-indian-premier-league-personnel-changes',
           '2011-indian-premier-league-personnel-changes',
           '2012-indian-premier-league-personnel-changes',
           '2013-indian-premier-league-personnel-changes',
           '2014-indian-premier-league-personnel-changes',
           '2015-indian-premier-league-personnel-changes',
           '2017-indian-premier-league-personnel-changes',
           '2018-indian-premier-league-personnel-changes',
           '2019-indian-premier-league-personnel-changes',
           '2020-indian-premier-league-personnel-changes',
           '2021-indian-premier-league-personnel-changes',
           '2022-indian-premier-league-personnel-changes',
           '2023-indian-premier-league-personnel-changes',
           '2024-indian-premier-league-personnel-changes',
           '2025-indian-premier-league-personnel-changes',
           '2026-indian-premier-league-personnel-changes',
           'alumni-of-christ-s-college-cambridge',
           'australian-rules-footballers-and',
           'british-muslims',
           'british-pakistanis',
           'durham-university-people',
           'english-men-s-international-cricketers-born-outside-of-england',
           'nalanda-college-colombo-alumni',
           'people-from-northumberland-county-cricket-club',
           'people-from-the-london-borough-of-bexley',
           'people-from-the-london-borough-of-lambeth',
           'pune-warriors-india',
           'university-of-cambridge-people',
           'university-of-kent-people',
           'university-of-oxford-people-in-sport-exploration-and-adventuring'
         )
    )
    OR source_url ~* '(List_of_museums_in_Somerset|List_of_people_from_Sussex|List_of_people_from_Yorkshire|List_of_presidents_of_Surrey_County_Cricket_Club)'
  );

-- 3a. Remap combined-services-united-kingdom -> combined-services-cricket-team (english-university-and-mcc-cricket)
-- Expected on baseline facc0d5: UPDATE 221 (all 24/24 seasons already exist; 0 unique-key conflicts)
UPDATE player_seasons ps
SET
  team_id = (SELECT id FROM teams WHERE slug = 'combined-services-cricket-team'),
  competition_id = (SELECT id FROM competitions WHERE slug = 'english-university-and-mcc-cricket'),
  competition_season_id = cs_eng.id
FROM competition_seasons cs_eng
JOIN competitions c_eng
  ON c_eng.id = cs_eng.competition_id AND c_eng.slug = 'english-university-and-mcc-cricket'
WHERE ps.team_id = (SELECT id FROM teams WHERE slug = 'combined-services-united-kingdom')
  AND cs_eng.season_label = ps.season_label
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    WHERE ps2.person_id = ps.person_id
      AND ps2.competition_season_id = cs_eng.id
      AND ps2.team_id = (SELECT id FROM teams WHERE slug = 'combined-services-cricket-team')
  );

-- 3b. Rename legitimate historical Rhodesia team
-- Expected on baseline facc0d5: UPDATE 1
UPDATE teams
SET name = 'Rhodesia', region = 'Southern Africa'
WHERE slug = 'rhodesian'
  AND (name <> 'Rhodesia' OR region IS DISTINCT FROM 'Southern Africa');

-- 4. Delete 69 core verified internet_archive_pd non-person / blurb / admin / boat-builder / cross-DB-dup / OCR-typo persons
-- Expected on baseline facc0d5: DELETE 69
DELETE FROM persons p
WHERE EXISTS (
  SELECT 1 FROM person_external_ids e
  WHERE e.person_id = p.id
    AND e.source_id = 'internet_archive_pd'
    AND e.external_id IN (
      -- 16 non-persons & press blurbs
      'ia-pd:india:baden-gardens:1913',
      'ia-pd:united-states:bell-phone:1913',
      'ia-pd:united-states:bulletin-building:1851',
      'ia-pd:india:burmese-pagoda:1913',
      'ia-pd:united-states:evening-telegram:1896',
      'ia-pd:england:foot-ball:1901',
      'ia-pd:united-states:general-electrics:1913',
      'ia-pd:united-states:george-c-rice:1896',
      'ia-pd:united-states:joseph-h-vila:1896',
      'ia-pd:united-states:junior-coach:1913',
      'ia-pd:united-states:melville-e-stone:1896',
      'ia-pd:canada:pall-mall:1913',
      'ia-pd:united-states:pratt-institute:1890',
      'ia-pd:canada:ridewu-hall:1875',
      'ia-pd:united-states:robert-adamson:1896',
      'ia-pd:united-states:western-market:1868',
      -- 3 boat-builder / surname-only fragment / Ground Committee governor
      'ia-pd:united-states:christopber-tboms:1868',
      'ia-pd:canada:des-voeux:1895',
      'ia-pd:united-states:richard-h-reilly:1891',
      -- 5 cross-DB duplicates (verified in .raw_cache/)
      'ia-pd:canada:j-mcllwraith:1875',
      'ia-pd:england:s-ssntall:1892',
      'ia-pd:united-states:c-d-mclver:1890',
      'ia-pd:england:h-charhvood:1875',
      'ia-pd:england:e-pooley:1875',
      -- 45 confirmed OCR-typo duplicates / single-occ typos
      'ia-pd:united-states:a-biddie:1890',
      'ia-pd:canada:a-c-heighlngton:1892',
      'ia-pd:united-states:a-g-seattergood:1895',
      'ia-pd:united-states:a-g-sinser:1891',
      'ia-pd:united-states:a-leser:1891',
      'ia-pd:united-states:a-mildtn:1894',
      'ia-pd:united-states:a-oxenbam:1895',
      'ia-pd:united-states:a-tvrrell:1892',
      'ia-pd:united-states:c-b-hawlev:1905',
      'ia-pd:united-states:c-v-thackera:1895',
      'ia-pd:united-states:d-g-biikett:1890',
      'ia-pd:united-states:e-glttens:1890',
      'ia-pd:united-states:e-greenidjre:1905',
      'ia-pd:united-states:e-p-blssell:1894',
      'ia-pd:united-states:e-r-mauie:1895',
      'ia-pd:united-states:e-tlssott:1895',
      'ia-pd:united-states:f-drlsooll:1895',
      'ia-pd:united-states:f-j-crcwell:1894',
      'ia-pd:united-states:f-l-altemiis:1890',
      'ia-pd:united-states:g-macpberson:1905',
      'ia-pd:united-states:g-prlestman:1894',
      'ia-pd:united-states:g-prtestman:1895',
      'ia-pd:canada:h-f-lownsboro:1892',
      'ia-pd:united-states:j-canffman:1890',
      'ia-pd:united-states:j-h-tatteisall:1905',
      'ia-pd:united-states:j-k-garrieues:1894',
      'ia-pd:united-states:j-prendergrast:1891',
      'ia-pd:united-states:j-r-betterlein:1892',
      'ia-pd:united-states:j-r-vettcrlein:1892',
      'ia-pd:united-states:j-s-brets:1913',
      'ia-pd:united-states:j-w-mnir:1905',
      'ia-pd:united-states:j-wavne:1891',
      'ia-pd:united-states:l-w-wistcr:1891',
      'ia-pd:united-states:m-hitehen:1905',
      'ia-pd:united-states:m-hltchen:1895',
      'ia-pd:united-states:p-moffltt:1895',
      'ia-pd:united-states:r-s-newball:1891',
      'ia-pd:united-states:r-w-eraser:1890',
      'ia-pd:united-states:r-w-hllles:1895',
      'ia-pd:united-states:s-w-miffin:1891',
      'ia-pd:united-states:t-s-donohuch:1890',
      'ia-pd:canada:w-a-g-hosklns:1892',
      'ia-pd:united-states:w-j-daplvn:1892',
      'ia-pd:united-states:w-n-moriee:1891',
      'ia-pd:united-states:w-thaver:1891'
    )
)
AND NOT EXISTS (
  SELECT 1 FROM person_external_ids e2
  WHERE e2.person_id = p.id AND e2.source_id <> 'internet_archive_pd'
);

-- 5. Delete 38 now-empty malformed/duplicate/merged teams (guarded against any remaining stints or origin refs)
-- Expected on baseline facc0d5: DELETE 38
DELETE FROM teams t
WHERE t.slug IN (
  'cardiff-city-f-c-players-1-24-appearances',
  'cardiff-city-f-c-players-25-99-appearances',
  'darlington-f-c-players-25-99-appearances',
  'southampton-f-c-players-1-24-appearances',
  'southampton-f-c-players-25-99-appearances',
  '2008-indian-premier-league-auctions-and-personnel-signings',
  '2009-indian-premier-league-personnel-changes',
  '2011-indian-premier-league-personnel-changes',
  '2012-indian-premier-league-personnel-changes',
  '2013-indian-premier-league-personnel-changes',
  '2014-indian-premier-league-personnel-changes',
  '2015-indian-premier-league-personnel-changes',
  '2017-indian-premier-league-personnel-changes',
  '2018-indian-premier-league-personnel-changes',
  '2019-indian-premier-league-personnel-changes',
  '2020-indian-premier-league-personnel-changes',
  '2021-indian-premier-league-personnel-changes',
  '2022-indian-premier-league-personnel-changes',
  '2023-indian-premier-league-personnel-changes',
  '2024-indian-premier-league-personnel-changes',
  '2025-indian-premier-league-personnel-changes',
  '2026-indian-premier-league-personnel-changes',
  'alumni-of-christ-s-college-cambridge',
  'australian-rules-footballers-and',
  'british-muslims',
  'british-pakistanis',
  'combined-services-united-kingdom',
  'durham-university-people',
  'english-men-s-international-cricketers-born-outside-of-england',
  'london-ontario-cricket-club',
  'nalanda-college-colombo-alumni',
  'people-from-northumberland-county-cricket-club',
  'people-from-the-london-borough-of-bexley',
  'people-from-the-london-borough-of-lambeth',
  'pune-warriors-india',
  'university-of-cambridge-people',
  'university-of-kent-people',
  'university-of-oxford-people-in-sport-exploration-and-adventuring'
)
AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

-- 6. Delete strictly the 7 newly orphaned roster_only competition_seasons (leaves 95 pre-existing empty WL CS untouched)
-- Expected on baseline facc0d5: DELETE 7
DELETE FROM competition_seasons cs
USING competitions c
WHERE c.id = cs.competition_id
  AND cs.coverage_status = 'roster_only'
  AND (
    (c.slug = 'county-championship' AND cs.season_label IN ('1808', '1916') AND cs.source_id = 'wikipedia_lists')
    OR (c.slug = 'sri-lanka-major-league-tournament' AND cs.season_label IN ('1973', '1976') AND cs.source_id = 'wikipedia_lists')
    OR (c.slug = 'canadian-historical-club-cricket' AND cs.season_label IN ('1895', '1913') AND cs.source_id = 'internet_archive_pd')
    OR (c.slug = 'english-historical-club-cricket' AND cs.season_label IN ('1901') AND cs.source_id = 'internet_archive_pd')
  )
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.competition_season_id = cs.id);

-- 7. Assertion snapshot
SELECT 'CLEANUP_SNAPSHOT' AS tag,
  (SELECT count(*) FROM persons) AS persons,
  (SELECT count(*) FROM person_external_ids) AS ext_ids,
  (SELECT count(*) FROM player_seasons) AS player_seasons,
  (SELECT count(*) FROM teams) AS teams,
  (SELECT count(*) FROM competition_seasons) AS comp_seasons,
  (SELECT count(*) FROM player_seasons ps JOIN teams t ON t.id = ps.team_id WHERE t.slug = 'combined-services-cricket-team') AS csct_stints,
  (SELECT count(*) FROM teams WHERE slug = 'rhodesian' AND name = 'Rhodesia') AS rhodesia_renamed,
  round(100.0 * (SELECT count(*) FROM persons WHERE role = 'all_rounder') / (SELECT count(*) FROM persons), 2) AS ar_pct;

COMMIT;
-- After COMMIT, run outside transaction:
--   SELECT refresh_cricket_materialized_views();
