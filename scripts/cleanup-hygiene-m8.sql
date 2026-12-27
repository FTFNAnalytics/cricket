-- scripts/cleanup-hygiene-m8.sql
-- Milestone M8 (Iterations 1 + 2 + 3 + 4 + 5 + 6): Idempotent natural-key data-hygiene cleanup (VPS-parity).
-- ALWAYS dry-run on VPS before committing:
--   sed 's/^COMMIT;$/ROLLBACK;/' scripts/cleanup-hygiene-m8.sql | psql "$DATABASE_URL" -X -v ON_ERROR_STOP=1
-- After COMMIT, run `SELECT refresh_cricket_materialized_views();` OUTSIDE the transaction.

BEGIN;

-- 1. Delete 10 bad redirect-leaked wikipedia player_seasons rows + 1 death-year (1997) bernard-elgood stint (11 total)
DELETE FROM player_seasons ps
USING persons p, teams t, competitions c
WHERE ps.person_id = p.id
  AND ps.team_id = t.id
  AND ps.competition_id = c.id
  AND ps.source_id = 'wikipedia'
  AND (
    (p.slug = 'charlie-alison-q110680139' AND t.slug = 'somerset' AND c.slug = 'county-championship' AND ps.season_label = '1902')
    OR (p.slug = 'h-sutcliffe-q24266608' AND t.slug = 'marylebone-cricket-club' AND c.slug = 'english-university-and-mcc-cricket' AND ps.season_label = '1894')
    OR (p.slug = 'ikramullah-q60736514' AND t.slug = 'water-and-power-development-authority-cricket-team' AND c.slug = 'pakistan-first-class-domestic' AND ps.season_label = '2000')
    OR (p.slug = 'james-harrold-q15997945' AND t.slug = 'essex' AND c.slug = 'county-championship' AND ps.season_label = '1923')
    OR (p.slug = 'manoj-singh-q126325809' AND t.slug = 'chhattisgarh' AND c.slug = 'ranji-trophy' AND ps.season_label = '2016')
    OR (p.slug = 'muzammil-ilyas-q6944388' AND t.slug = 'moors-sports-club' AND c.slug = 'sri-lanka-major-league-tournament' AND ps.season_label = '1995')
    OR (p.slug = 'sadiq-kirmani-q21872569' AND t.slug = 'karnataka' AND c.slug = 'ranji-trophy' AND ps.season_label = '2016')
    OR (p.slug = 'samit-dravid-q129414887' AND t.slug = 'canterbury' AND c.slug = 'plunket-shield' AND ps.season_label = '2024')
    OR (p.slug = 'abdul-jabbar-q4665424' AND t.slug = 'national-bank-of-pakistan-cricket-team' AND c.slug = 'pakistan-first-class-domestic' AND ps.season_label = '1969')
    OR (p.slug = 'john-harris-q25171882' AND t.slug = 'otago' AND c.slug = 'plunket-shield' AND ps.season_label = '1886')
    OR (p.slug = 'bernard-elgood-q61727007' AND t.slug = 'services' AND c.slug = 'ranji-trophy' AND ps.season_label = '1997')
  );

-- 2. Restore strictly non-Wikidata-backed contaminated persons columns (verified via batched wbgetentities)
--    Preserves all Wikidata P569 DOBs, birth_city, sadiq-kirmani's P54 Karnataka club, and charlie-alison's new-college school.
UPDATE persons
SET role = 'all_rounder', batting_hand = NULL, origin_club_id = NULL, updated_at = NOW()
WHERE slug = 'h-sutcliffe-q24266608'
  AND (role IS DISTINCT FROM 'all_rounder' OR batting_hand IS NOT NULL OR origin_club_id IS NOT NULL);

UPDATE persons
SET role = 'all_rounder', updated_at = NOW()
WHERE slug = 'sadiq-kirmani-q21872569'
  AND role IS DISTINCT FROM 'all_rounder';

UPDATE persons
SET role = 'all_rounder', origin_club_id = NULL, updated_at = NOW()
WHERE slug = 'samit-dravid-q129414887'
  AND (role IS DISTINCT FROM 'all_rounder' OR origin_club_id IS NOT NULL);

UPDATE persons
SET role = 'all_rounder', batting_hand = NULL, origin_club_id = NULL, updated_at = NOW()
WHERE slug = 'ikramullah-q60736514'
  AND (role IS DISTINCT FROM 'all_rounder' OR batting_hand IS NOT NULL OR origin_club_id IS NOT NULL);

UPDATE persons
SET batting_hand = NULL, bowling_style = NULL, origin_club_id = NULL, updated_at = NOW()
WHERE slug = 'muzammil-ilyas-q6944388'
  AND (batting_hand IS NOT NULL OR bowling_style IS NOT NULL OR origin_club_id IS NOT NULL);

UPDATE persons
SET origin_club_id = NULL, updated_at = NOW()
WHERE (
  (slug = 'charlie-alison-q110680139' AND origin_club_id = (SELECT id FROM teams WHERE slug = 'somerset'))
  OR (slug = 'james-harrold-q15997945' AND origin_club_id = (SELECT id FROM teams WHERE slug = 'essex'))
  OR (slug = 'manoj-singh-q126325809' AND origin_club_id = (SELECT id FROM teams WHERE slug = 'chhattisgarh'))
  OR (slug = 'abdul-jabbar-q4665424' AND origin_club_id = (SELECT id FROM teams WHERE slug = 'national-bank-of-pakistan-cricket-team'))
  OR (slug = 'john-harris-q25171882' AND origin_club_id = (SELECT id FROM teams WHERE slug = 'otago'))
  OR (slug = 'bernard-elgood-q61727007' AND origin_club_id = (SELECT id FROM teams WHERE slug = 'services'))
);

-- 3. Repoint lennard-stokes-q6522714 origin_school_id from holburne-museum -> king-s-college-london (Wikidata P69=Q6410897)
--    and delete holburne-museum once unreferenced
UPDATE persons
SET origin_school_id = (SELECT id FROM teams WHERE slug = 'king-s-college-london'),
    updated_at = NOW()
WHERE slug = 'lennard-stokes-q6522714'
  AND origin_school_id = (SELECT id FROM teams WHERE slug = 'holburne-museum')
  AND EXISTS (SELECT 1 FROM teams WHERE slug = 'king-s-college-london');

DELETE FROM teams t
WHERE t.slug = 'holburne-museum'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

-- 4. Fix upstream Wikidata Q6847225 label vandalism ('Luke Ronchi' -> 'Mike Hesson'; do NOT merge with l-ronchi-0fa5042b!)
UPDATE persons
SET full_name = 'Mike Hesson', normalized_name = 'mike hesson', updated_at = NOW()
WHERE slug = 'luke-ronchi-q6847225'
  AND (full_name IS DISTINCT FROM 'Mike Hesson' OR normalized_name IS DISTINCT FROM 'mike hesson');

-- Record informational resolved audit note in entity_resolution_queue (idempotent)
INSERT INTO entity_resolution_queue (source_id, external_id, raw_name, candidate_person_ids, match_score, status, notes)
SELECT
  'wikidata',
  'Q6847225',
  'Luke Ronchi',
  ARRAY(SELECT id FROM persons WHERE slug IN ('luke-ronchi-q6847225', 'l-ronchi-0fa5042b') ORDER BY slug),
  1.0,
  'rejected',
  'm8_hygiene: Wikidata Q6847225 English label/alias vandalized to Luke Ronchi; Q6847225 is Mike Hesson (enwiki=Mike Hesson, P2697=37472, DOB=1974-10-30), NOT l-ronchi-0fa5042b (Q6702323). Renamed full_name to Mike Hesson; never merge.'
WHERE EXISTS (SELECT 1 FROM persons WHERE slug = 'luke-ronchi-q6847225')
  AND NOT EXISTS (
    SELECT 1 FROM entity_resolution_queue
    WHERE source_id = 'wikidata' AND external_id = 'Q6847225' AND notes LIKE 'm8_hygiene:%'
  );

-- 5. Delete 47 misrouted List_of_Bangladesh_Premier_League_captains wikipedia_lists stints & orphan team
DELETE FROM player_seasons
WHERE source_id = 'wikipedia_lists'
  AND source_url = 'https://en.wikipedia.org/wiki/List_of_Bangladesh_Premier_League_captains';

DELETE FROM teams t
WHERE t.slug = 'bangladesh-premier-league'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

-- 5b. Guard against 6 verified non-player P2697-only Wikidata items (heckler/mathematician/statistician/businessman/umpire/sprinter)
DELETE FROM persons p
WHERE p.slug IN ('yabba-q8046362', 'tony-lewis-q15994582', 'frank-duckworth-q5486317', 'ajay-shirke-q24851533', 'bob-crockett-q4932168', 'yohan-blake-q1651')
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    JOIN competition_seasons cs2 ON cs2.id = ps2.competition_season_id
    WHERE ps2.person_id = p.id AND cs2.coverage_status = 'full_stats'
  )
  AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id);

-- 5i. Authoritative enwiki {{Infobox cricketer}} DOB repairs overriding vandalized Wikidata P569 claims
--     (Must run BEFORE §5c lower-age and §5m upper-age cleanup so Tom Latham 1992-04-02 & Jack Saunders NULL are preserved.)
UPDATE persons SET birth_date = '1970-06-28', updated_at = NOW()
WHERE slug = 'mushtaq-ahmed-0d08cbcb' AND birth_date IS DISTINCT FROM '1970-06-28'; -- enwiki: Mushtaq Ahmed (cricketer) / Q3528074

UPDATE persons SET birth_date = '1987-04-11', updated_at = NOW()
WHERE slug = 'john-rogers-q16225368' AND birth_date IS DISTINCT FROM '1987-04-11'; -- enwiki: John Rogers (cricketer, born 1987) / Q16225368 (WD P569 vandalized to 1993-09-08)

UPDATE persons SET birth_date = '1992-04-02', updated_at = NOW()
WHERE slug = 'twm-latham-e824e6ee' AND birth_date IS DISTINCT FROM '1992-04-02'; -- enwiki: Tom Latham (cricketer) / Q7816540

UPDATE persons SET birth_date = '1978-11-07', updated_at = NOW()
WHERE slug = 'a-thyagarajan-50717bc4' AND birth_date IS DISTINCT FROM '1978-11-07'; -- enwiki: Aditya Thyagarajan / Q4683093

UPDATE persons SET birth_date = '1948-12-01', updated_at = NOW()
WHERE slug = 'sarfraz-nawaz-1b437434' AND birth_date IS DISTINCT FROM '1948-12-01'; -- enwiki: Sarfraz Nawaz / Q13211764

UPDATE persons SET birth_date = '1974-11-20', updated_at = NOW()
WHERE slug = 'amit-sharma-7ea3e0cc' AND birth_date IS DISTINCT FROM '1974-11-20'; -- enwiki: Amit Sharma (cricketer) / Q4746882

UPDATE persons SET birth_date = '1991-08-10', updated_at = NOW()
WHERE slug = 'h-patel-c4ff0618' AND birth_date IS DISTINCT FROM '1991-08-10'; -- enwiki: Hiral Patel / Q16225113 second P569 claim

UPDATE persons SET birth_date = '1994-08-02', updated_at = NOW()
WHERE slug = 'ja-duffy-dadbdb68' AND birth_date IS DISTINCT FROM '1994-08-02'; -- enwiki: Jacob Duffy / Q16228140

UPDATE persons SET birth_date = '2000-12-04', updated_at = NOW()
WHERE slug = 'towhid-hridoy-9e52a414' AND birth_date IS DISTINCT FROM '2000-12-04'; -- enwiki: Towhid Hridoy / Q41864142

UPDATE persons SET birth_date = '1989-11-20', updated_at = NOW()
WHERE slug = 'irfan-ahmed-5c124657' AND birth_date IS DISTINCT FROM '1989-11-20'; -- enwiki: Irfan Ahmed / Q6069438

UPDATE persons SET birth_date = '1992-08-05', updated_at = NOW()
WHERE slug = 'abul-hasan-5c756df3' AND birth_date IS DISTINCT FROM '1992-08-05'; -- enwiki: Abul Hasan (cricketer) / Q4670584

UPDATE persons SET birth_date = '1984-11-22', updated_at = NOW()
WHERE slug = 'rl-bhudia-47d00fb5' AND birth_date IS DISTINCT FROM '1984-11-22'; -- enwiki: Rajesh Bhudia / Q7286050

UPDATE persons SET birth_date = '1987-12-29', updated_at = NOW()
WHERE slug = 'charles-waiswa-q5083296' AND birth_date IS DISTINCT FROM '1987-12-29'; -- enwiki: Charles Waiswa / Q5083296

UPDATE persons SET birth_date = '2001-02-02', updated_at = NOW()
WHERE slug = 'mohamed-shamaz-93b6157d' AND birth_date IS DISTINCT FROM '2001-02-02'; -- enwiki: Mohammed Shamaaz / Q87180498

UPDATE persons SET birth_date = '1960-10-02', updated_at = NOW()
WHERE slug = 'jon-hardy-q6270845' AND birth_date IS DISTINCT FROM '1960-10-02'; -- enwiki: Jon Hardy / Q6270845

UPDATE persons SET birth_date = '1992-08-07', updated_at = NOW()
WHERE slug = 'dl-chahar-23eeb873' AND birth_date IS DISTINCT FROM '1992-08-07'; -- enwiki: Deepak Chahar / Q5250490 (Wikidata P569 vandalized 1972-08-07)

UPDATE persons SET birth_date = NULL, updated_at = NOW()
WHERE slug = 'jack-saunders-q6115008' AND birth_date IS NOT NULL AND birth_date = '1800-01-01'; -- Wikidata precision-9 unknown placeholder; enwiki birth_date empty

-- 5c. Delete impossible wikipedia_lists stints (season_start_year < birth_year + 10) leaked from <ref> URL IDs
DELETE FROM player_seasons ps
USING persons p
WHERE ps.person_id = p.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.birth_date IS NOT NULL
  AND ps.season_start_year < EXTRACT(YEAR FROM p.birth_date)::int + 10;

-- 5d. Delete bogus 1988 U19 tournament-stage headings accidentally parsed as teams ('Final U19', 'Semi-finals U19')
DELETE FROM player_seasons ps
USING teams t
WHERE ps.team_id = t.id
  AND t.slug IN ('final-u19', 'semi-finals-u19');

DELETE FROM player_honors
WHERE honor_type = 'u19_world_cup'
  AND team_or_nation IN ('Final U19', 'Semi-finals U19');

DELETE FROM teams t
WHERE t.slug IN ('final-u19', 'semi-finals-u19')
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

-- 5e. Guard against silent link of multi-QID collision Q42324541 (cricinfo_key=1059030) onto abdul-malik-b3218c80
DELETE FROM person_external_ids ei
USING persons p
WHERE ei.person_id = p.id
  AND p.slug = 'abdul-malik-b3218c80'
  AND ei.source_id = 'wikidata'
  AND ei.external_id = 'Q42324541';

-- 5f. Delete 71 misrouted List_of_Indian_Premier_League_captains wikipedia_lists stints & unreferenced team
DELETE FROM player_seasons
WHERE source_id = 'wikipedia_lists'
  AND source_url = 'https://en.wikipedia.org/wiki/List_of_Indian_Premier_League_captains';

DELETE FROM teams t
WHERE t.slug = 'indian-premier-league'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

-- 5g. Delete 25 misrouted List_of_Comilla_Victorians_cricketers wikipedia_lists stints from Australia's sheffield-shield
--     (KEEP comilla-victorians team row — referenced by bangladesh-premier-league full_stats!)
DELETE FROM player_seasons ps
USING competitions c
WHERE ps.competition_id = c.id
  AND ps.source_id = 'wikipedia_lists'
  AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Comilla_Victorians_cricketers'
  AND c.slug = 'sheffield-shield';

-- 5h. Delete 7 misrouted List_of_Burmese_first-class_cricketers wikipedia_lists stints from sri-lanka-major-league-tournament
--     (Preserve persons rows; drop unreferenced burmese team row if unused.)
DELETE FROM player_seasons ps
USING competitions c
WHERE ps.competition_id = c.id
  AND ps.source_id = 'wikipedia_lists'
  AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Burmese_first-class_cricketers'
  AND c.slug = 'sri-lanka-major-league-tournament';

DELETE FROM teams t
WHERE t.slug = 'burmese'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.team_id = t.id)
  AND NOT EXISTS (SELECT 1 FROM persons p WHERE p.origin_club_id = t.id OR p.origin_school_id = t.id);

-- 5j. Delete out-of-range rows on date-bounded historical wikipedia_lists pages (handles both raw & URL-encoded parens)
DELETE FROM player_seasons ps
WHERE ps.source_id = 'wikipedia_lists'
  AND (
    ((ps.source_url LIKE '%1701%1786%' OR ps.source_url LIKE '%1701-1786%') AND (ps.season_start_year < 1701 OR ps.season_start_year > 1786))
    OR ((ps.source_url LIKE '%1787%1825%' OR ps.source_url LIKE '%1787-1825%') AND (ps.season_start_year < 1787 OR ps.season_start_year > 1825))
    OR ((ps.source_url LIKE '%1787%1826%' OR ps.source_url LIKE '%1787-1826%') AND (ps.season_start_year < 1787 OR ps.season_start_year > 1826))
    OR ((ps.source_url LIKE '%1806%1840%' OR ps.source_url LIKE '%1806-1840%') AND (ps.season_start_year < 1806 OR ps.season_start_year > 1840))
    OR (ps.source_url LIKE '%_to_1842' AND ps.season_start_year > 1842)
  );

-- 5k. VPS-parity deletes for stale Hampshire List A 2010 (144 manual rows in Iter 1) & Hampshire FC 2010 (470 stale rows)
--     Preserves the 9 verified List A 2010 debuts (cp-wood/md-bates Cricsheet Hampshire full_stats start in 2014+, not 2010) and 8 verified FC 2010 debuts.
DELETE FROM player_seasons ps
USING persons p
WHERE ps.person_id = p.id
  AND ps.source_id = 'wikipedia_lists'
  AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_List_A_players'
  AND ps.season_start_year = 2010
  AND p.slug NOT IN (
    'cp-wood-1cfac535', 'md-bates-f53d6c10',
    'nd-mckenzie-a830c083', 'sp-jones-207c4398', 'pj-hughes-004c9e85',
    'kabir-ali-60dd8960', 'dt-christian-2a2e6343', 'bac-howell-0bec3a6c',
    'hmrkb-herath-d2fcce2f'
  );

DELETE FROM player_seasons ps
USING persons p
WHERE ps.person_id = p.id
  AND ps.source_id = 'wikipedia_lists'
  AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_first-class_players'
  AND ps.season_start_year = 2010
  AND p.slug NOT IN (
    'cp-wood-1cfac535', 'dt-christian-2a2e6343', 'hmrkb-herath-d2fcce2f',
    'kabir-ali-60dd8960', 'md-bates-f53d6c10', 'nd-mckenzie-a830c083',
    'pj-hughes-004c9e85', 'sp-jones-207c4398'
  );

-- 5l. Delete exact stale Wave-4 wikipedia_lists (source_url, season_start_year) pairs not emitted by patched parser
--     (1,387 rows across 232 (url, year) pairs / 52 URLs; handles minor-county List A 2010/2011, Railways/Vidarbha/Andhra/Goa/Haryana/J&K,
--     Youth/Women's sections on senior captains, Ghulam Ahmed 1952.jpg, Kent to 1842 {sfn}, MCC 1787-1826 (pre-YYYY), etc.)
DELETE FROM player_seasons ps
USING (VALUES
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 1967),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 1984),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2000),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2002),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2003),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2014),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2016),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2017),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2023),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2024),
  ('https://en.wikipedia.org/wiki/List_of_Andhra_Pradesh_cricketers', 2025),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1902),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1939),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1989),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1990),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1991),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1993),
  ('https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains', 1995),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 1997),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 1999),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 2005),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains', 2018),
  ('https://en.wikipedia.org/wiki/List_of_Berkshire_County_Cricket_Club_List_A_players', 2006),
  ('https://en.wikipedia.org/wiki/List_of_Berkshire_County_Cricket_Club_List_A_players', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Buckinghamshire_County_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Devon_County_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Dorset_County_Cricket_Club_List_A_players', 2010),
  ('https://en.wikipedia.org/wiki/List_of_England_cricket_captains', 1889),
  ('https://en.wikipedia.org/wiki/List_of_England_cricket_captains', 1991),
  ('https://en.wikipedia.org/wiki/List_of_England_cricket_captains', 1995),
  ('https://en.wikipedia.org/wiki/List_of_England_cricket_captains', 2018),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29', 1787),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29', 1839),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29', 1843),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29', 1846),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29', 1864),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281787%E2%80%931825%29', 1826),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281787%E2%80%931825%29', 1843),
  ('https://en.wikipedia.org/wiki/List_of_English_cricketers_%281787%E2%80%931825%29', 1864),
  ('https://en.wikipedia.org/wiki/List_of_Europeans_first-class_cricketers', 1860),
  ('https://en.wikipedia.org/wiki/List_of_Gauteng_representative_cricketers', 2025),
  ('https://en.wikipedia.org/wiki/List_of_Gentlemen_cricketers_%281806%E2%80%931840%29', 1843),
  ('https://en.wikipedia.org/wiki/List_of_Gentlemen_cricketers_%281806%E2%80%931840%29', 1846),
  ('https://en.wikipedia.org/wiki/List_of_Gentlemen_cricketers_%281806%E2%80%931840%29', 1864),
  ('https://en.wikipedia.org/wiki/List_of_Gentlemen_of_Kent_cricketers', 1840),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 1958),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 1989),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2000),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2001),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2009),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2014),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2016),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2017),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2018),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2019),
  ('https://en.wikipedia.org/wiki/List_of_Goa_cricketers', 2020),
  ('https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_first-class_players', 1868),
  ('https://en.wikipedia.org/wiki/List_of_Hampshire_Cricket_Board_List_A_players', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 1975),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2000),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2016),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2017),
  ('https://en.wikipedia.org/wiki/List_of_Haryana_cricketers', 2018),
  ('https://en.wikipedia.org/wiki/List_of_Herefordshire_County_Cricket_Club_List_A_players', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Huntingdonshire_County_Cricket_Club_List_A_players', 2010),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1952),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1978),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1981),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1985),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1988),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1991),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1993),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1994),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1995),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 1997),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 2001),
  ('https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains', 2018),
  ('https://en.wikipedia.org/wiki/List_of_Indians_cricketers_%28Madras_Presidency%29', 1918),
  ('https://en.wikipedia.org/wiki/List_of_Ireland_cricket_captains', 1998),
  ('https://en.wikipedia.org/wiki/List_of_Ireland_cricket_captains', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Ireland_cricket_captains', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 1966),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 1967),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 1968),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 1989),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2004),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2005),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2014),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2016),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2017),
  ('https://en.wikipedia.org/wiki/List_of_Jammu_and_Kashmir_cricketers', 2023),
  ('https://en.wikipedia.org/wiki/List_of_Jharkhand_cricketers', 2006),
  ('https://en.wikipedia.org/wiki/List_of_Jharkhand_cricketers', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Jharkhand_cricketers', 2024),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 1952),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 1965),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 1996),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 1998),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 1999),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 2000),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 2005),
  ('https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Kerala_cricketers', 1937),
  ('https://en.wikipedia.org/wiki/List_of_KwaZulu-Natal_representative_cricketers', 2025),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29', 1805),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29', 1810),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29', 1839),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29', 1843),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29', 1846),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29', 1864),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281827%E2%80%931863%29', 1819),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281864%E2%80%931894%29', 1921),
  ('https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281919%E2%80%931939%29', 1946),
  ('https://en.wikipedia.org/wiki/List_of_Mashonaland_first-class_cricketers', 1970),
  ('https://en.wikipedia.org/wiki/List_of_Middlesex_county_cricketers_to_1863', 1850),
  ('https://en.wikipedia.org/wiki/List_of_Middlesex_county_cricketers_to_1863', 1851),
  ('https://en.wikipedia.org/wiki/List_of_Middlesex_county_cricketers_to_1863', 1859),
  ('https://en.wikipedia.org/wiki/List_of_Middlesex_county_cricketers_to_1863', 1862),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1931),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1953),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1955),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1957),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1958),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1985),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1988),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1989),
  ('https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains', 1991),
  ('https://en.wikipedia.org/wiki/List_of_Oxfordshire_County_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 1978),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 1989),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 1990),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 1991),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 1998),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 1999),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 2001),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 2018),
  ('https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains', 2021),
  ('https://en.wikipedia.org/wiki/List_of_Punjab_cricketers_%28India%29', 2022),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 1964),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 1990),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2006),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2009),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2014),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2016),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2017),
  ('https://en.wikipedia.org/wiki/List_of_Railways_cricketers', 2021),
  ('https://en.wikipedia.org/wiki/List_of_Saurashtra_cricketers', 1967),
  ('https://en.wikipedia.org/wiki/List_of_Saurashtra_cricketers', 2020),
  ('https://en.wikipedia.org/wiki/List_of_Scotland_national_cricket_captains', 1998),
  ('https://en.wikipedia.org/wiki/List_of_Scotland_national_cricket_captains', 2004),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1894),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1901),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1911),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1924),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1960),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1995),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1996),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1998),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 1999),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 2002),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 2004),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 2009),
  ('https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains', 2010),
  ('https://en.wikipedia.org/wiki/List_of_South_Western_Districts_representative_cricketers', 1904),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 1984),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 1986),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 1989),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 1993),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 1996),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 1997),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 2000),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 2003),
  ('https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains', 2007),
  ('https://en.wikipedia.org/wiki/List_of_Staffordshire_County_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Suffolk_County_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 1947),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 1960),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 1961),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 1989),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 1999),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2000),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2001),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2013),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2015),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2016),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2017),
  ('https://en.wikipedia.org/wiki/List_of_Vidarbha_cricketers', 2021),
  ('https://en.wikipedia.org/wiki/List_of_Wales_Minor_Counties_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Warriors_cricketers', 1983),
  ('https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains', 1976),
  ('https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains', 1985),
  ('https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains', 1995),
  ('https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains', 2008),
  ('https://en.wikipedia.org/wiki/List_of_Wiltshire_County_Cricket_Club_List_A_players', 2006),
  ('https://en.wikipedia.org/wiki/List_of_Wiltshire_County_Cricket_Club_List_A_players', 2010),
  ('https://en.wikipedia.org/wiki/List_of_Wiltshire_County_Cricket_Club_List_A_players', 2011),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 1995),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 1997),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 2002),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 2005),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 2009),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 2012),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 2014),
  ('https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains', 2017)
) AS stale(source_url, yr)
WHERE ps.source_id = 'wikipedia_lists'
  AND ps.source_url = stale.source_url
  AND ps.season_start_year = stale.yr;

-- 5m. Delete remaining upper-bound impossible wikipedia_lists rows (season_start_year > birth_year + 75)
--     Preserves legitimate veteran Sally Barton (s-barton-f7dd8b46, age 66 Gibraltar T20I debut 2024).
DELETE FROM player_seasons ps
USING persons p
WHERE ps.person_id = p.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.birth_date IS NOT NULL
  AND ps.season_start_year > EXTRACT(YEAR FROM p.birth_date)::int + 75;

-- 5n. Delete verified wrong-entity U19 squad links (Wikipedia redirected/linked wrong homonym cricketer articles)
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND c.slug = 'icc-u19-world-cup'
  AND (
    (p.slug = 'mohammad-ibrahim-q28607759' AND t.slug = 'pakistan-u19' AND ps.season_label = '2006') -- AFG b.1998 != 2006 PAK U19
    OR (p.slug = 'kamran-hussain-4e1b02fb' AND t.slug = 'pakistan-u19' AND ps.season_label = '2008') -- PAK b.1977 != 2008 PAK U19
    OR (p.slug = 'j-richards-15531194' AND t.slug = 'south-africa-u19' AND ps.season_label = '2010') -- Q56877158 b.1998 != 2010 SA U19 (b.1990-12-05)
  );

DELETE FROM player_honors ph
USING persons p
WHERE ph.person_id = p.id
  AND ph.honor_type = 'u19_world_cup'
  AND (
    (p.slug = 'mohammad-ibrahim-q28607759' AND ph.team_or_nation = 'Pakistan U19' AND ph.year = 2006)
    OR (p.slug = 'kamran-hussain-4e1b02fb' AND ph.team_or_nation = 'Pakistan U19' AND ph.year = 2008)
    OR (p.slug = 'j-richards-15531194' AND ph.team_or_nation = 'South Africa U19' AND ph.year = 2010)
  );

-- Delete empty orphan international-u19-cricket | 1988 competition_seasons row
DELETE FROM competition_seasons cs
USING competitions c
WHERE cs.competition_id = c.id
  AND c.slug = 'international-u19-cricket'
  AND cs.season_label = '1988'
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.competition_season_id = cs.id);

-- 5o. Delete verified bogus wikipedia prose stints ((pre-1839), birth year 1817, upstream 1900/1881 typos)
DELETE FROM player_seasons ps
USING persons p, teams t, competitions c
WHERE ps.person_id = p.id
  AND ps.team_id = t.id
  AND ps.competition_id = c.id
  AND ps.source_id = 'wikipedia'
  AND (
    (p.slug = 'lord-john-sackville-q6679456' AND t.slug = 'kent' AND ps.season_start_year = 1839)
    OR (p.slug = 'henry-vigne-q16059737' AND t.slug = 'marylebone-cricket-club' AND ps.season_start_year = 1817)
    OR (p.slug = 'john-brocklebank-q6223272' AND t.slug = 'lancashire' AND ps.season_start_year = 1900)
    OR (p.slug = 'charles-gillett-q75336897' AND t.slug = 'marylebone-cricket-club' AND ps.season_start_year = 1881)
  );

-- 5p. Merge 3 verified exact duplicates (preserve canonical/Cricsheet row, alias, non-overlapping stint, and external ID)
-- 5p-1: abhishek-porel -> abishek-porel-ad3b6e95 (List of Bengal cricketers cites espncricinfo.com/cricketers/abishek-porel-1277545)
INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT keep.id, 'Abhishek Porel', 'abhishek porel', 'wikipedia_lists'
FROM persons keep
JOIN persons dup ON dup.slug = 'abhishek-porel'
WHERE keep.slug = 'abishek-porel-ad3b6e95'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

UPDATE player_seasons ps
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ps.person_id = dup.id
  AND dup.slug = 'abhishek-porel'
  AND keep.slug = 'abishek-porel-ad3b6e95'
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    WHERE ps2.person_id = keep.id
      AND ps2.competition_id = ps.competition_id
      AND ps2.season_label = ps.season_label
      AND ps2.team_id = ps.team_id
  );

UPDATE person_external_ids ei
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ei.person_id = dup.id
  AND dup.slug = 'abhishek-porel'
  AND keep.slug = 'abishek-porel-ad3b6e95';

DELETE FROM persons p
WHERE p.slug = 'abhishek-porel'
  AND EXISTS (SELECT 1 FROM persons keep WHERE keep.slug = 'abishek-porel-ad3b6e95')
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    JOIN competition_seasons cs2 ON cs2.id = ps2.competition_season_id
    WHERE ps2.person_id = p.id AND cs2.coverage_status = 'full_stats'
  )
  AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id);

-- 5p-2: thomas-remington-aka-rimmington -> thomas-remington (same Kent brother, 1780-1781, Haygarth 1996 p.44)
INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT keep.id, 'Thomas Remington aka Rimmington', 'thomas remington aka rimmington', 'wikipedia_lists'
FROM persons keep
JOIN persons dup ON dup.slug = 'thomas-remington-aka-rimmington'
WHERE keep.slug = 'thomas-remington'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

UPDATE player_seasons ps
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ps.person_id = dup.id
  AND dup.slug = 'thomas-remington-aka-rimmington'
  AND keep.slug = 'thomas-remington'
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    WHERE ps2.person_id = keep.id
      AND ps2.competition_id = ps.competition_id
      AND ps2.season_label = ps.season_label
      AND ps2.team_id = ps.team_id
  );

UPDATE person_external_ids ei
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ei.person_id = dup.id
  AND dup.slug = 'thomas-remington-aka-rimmington'
  AND keep.slug = 'thomas-remington';

DELETE FROM persons p
WHERE p.slug = 'thomas-remington-aka-rimmington'
  AND EXISTS (SELECT 1 FROM persons keep WHERE keep.slug = 'thomas-remington')
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    JOIN competition_seasons cs2 ON cs2.id = ps2.competition_season_id
    WHERE ps2.person_id = p.id AND cs2.coverage_status = 'full_stats'
  )
  AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id);

-- 5p-3: t-southam -> thomas-southam (same Long Robin's / Colchin's XI player, 1749)
INSERT INTO person_aliases (person_id, alias_name, normalized_alias, source_id)
SELECT keep.id, 'T. Southam', 't southam', 'wikipedia_lists'
FROM persons keep
JOIN persons dup ON dup.slug = 't-southam'
WHERE keep.slug = 'thomas-southam'
ON CONFLICT (person_id, normalized_alias) DO NOTHING;

UPDATE player_seasons ps
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ps.person_id = dup.id
  AND dup.slug = 't-southam'
  AND keep.slug = 'thomas-southam'
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    WHERE ps2.person_id = keep.id
      AND ps2.competition_id = ps.competition_id
      AND ps2.season_label = ps.season_label
      AND ps2.team_id = ps.team_id
  );

UPDATE person_external_ids ei
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ei.person_id = dup.id
  AND dup.slug = 't-southam'
  AND keep.slug = 'thomas-southam';

DELETE FROM persons p
WHERE p.slug = 't-southam'
  AND EXISTS (SELECT 1 FROM persons keep WHERE keep.slug = 'thomas-southam')
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    JOIN competition_seasons cs2 ON cs2.id = ps2.competition_season_id
    WHERE ps2.person_id = p.id AND cs2.coverage_status = 'full_stats'
  )
  AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id);

-- 5q. Resolve stale pending m8_delta_dup_guard ERQ row for Q142857794 (already linked to deeya-yadav-b26e3ba0)
UPDATE entity_resolution_queue
SET status = 'merged',
    candidate_person_ids = ARRAY(SELECT id FROM persons WHERE slug = 'deeya-yadav-b26e3ba0'),
    notes = notes || ' [m8_iter2: already linked to deeya-yadav-b26e3ba0]'
WHERE source_id = 'wikidata'
  AND external_id = 'Q142857794'
  AND status = 'pending'
  AND notes LIKE 'm8_delta_dup_guard%';


-- 5r. Delete 341 Youth/U19 & Women's captain rows originating from stripped sections on senior national captain lists
--     (Reconciled per-(source_url, person QID/alias, season_start_year) against .raw_cache/; preserves senior captains & overlaps.)
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, (VALUES
  ('a-balbirnie-6ef13460', 'ireland-inter-provincial-cup', 'ireland', '2010', 'https://en.wikipedia.org/wiki/List_of_Ireland_cricket_captains'),
  ('a-flintoff-ddc0828d', 'english-university-and-mcc-cricket', 'england', '1996', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('a-ratra-1a3cd1b3', 'ranji-trophy', 'india-national', '2003', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ab-agarkar-fa463154', 'ranji-trophy', 'india-national', '1996', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('abhishek-sharma-f29185a1', 'ranji-trophy', 'india-national', '2016', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ad-mathews-896d78ad', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('adam-smith-q22121229', 'sheffield-shield', 'australia-national', '1994', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ag-wakely-730d120f', 'english-university-and-mcc-cricket', 'england', '2007', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('agr-loudon-ee5aa838', 'english-university-and-mcc-cricket', 'england', '1999', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ahmed-shehzad-f8fd6e3f', 'pakistan-first-class-domestic', 'pakistan-national', '2007', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('ahmer-saeed-q4696144', 'pakistan-first-class-domestic', 'pakistan-national', '1996', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('ahrar-amin', 'bangladesh-national-cricket-league', 'bangladesh-national', '2022', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('aht-donald-72918338', 'english-university-and-mcc-cricket', 'england', '2014', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('aich-mollah', 'bangladesh-national-cricket-league', 'bangladesh-national', '2021', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('aj-ball-49299473', 'english-university-and-mcc-cricket', 'england', '2011', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('aj-gregory-f64ff7e7', 'sheffield-shield', 'australia-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('aj-turner-ff1e12a0', 'sheffield-shield', 'australia-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ak-markram-6a26221c', 'csa-4-day-series', 'south-africa-national', '2013', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('akbar-ali-abae26ad', 'bangladesh-national-cricket-league', 'bangladesh-national', '2019', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('al-menaria-8291f939', 'ranji-trophy', 'india-national', '2009', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('amite-hasan-b07c8cdc', 'bangladesh-national-cricket-league', 'bangladesh-national', '2019', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('an-cook-f41598c1', 'english-university-and-mcc-cricket', 'england', '2003', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('an-cook-f41598c1', 'english-university-and-mcc-cricket', 'england', '2004', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('andre-creary-q22003779', 'west-indies-first-class-championship', 'west-indies', '2010', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('andre-percival-q4754846', 'west-indies-first-class-championship', 'west-indies', '1994', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('andrew-de-boorder-q4759021', 'plunket-shield', 'new-zealand-national', '2007', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('archie-vaughan-q126961256', 'english-university-and-mcc-cricket', 'england', '2024', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('archie-vaughan-q126961256', 'english-university-and-mcc-cricket', 'england', '2025', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ashiqur-rahman-q97355715', 'bangladesh-national-cricket-league', 'bangladesh-national', '2003', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('at-rayudu-70d205c9', 'ranji-trophy', 'india-national', '2003', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('at-rayudu-70d205c9', 'ranji-trophy', 'india-national', '2004', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('azeem-ghumman-q4832346', 'pakistan-first-class-domestic', 'pakistan-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('azeem-rafiq-5fcb6fb1', 'english-university-and-mcc-cricket', 'england', '2009', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('b-mavuta-dadb9703', 'zimbabwe-logan-cup', 'zimbabwe-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('b-parsons-fc60e81a', 'csa-4-day-series', 'south-africa-national', '2019', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('ba-murphy-31ce61ab', 'zimbabwe-logan-cup', 'zimbabwe-national', '1996', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('ba-parchment-d666d3a8', 'west-indies-first-class-championship', 'west-indies', '2001', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('babar-azam', 'pakistan-first-class-domestic', 'pakistan-national', '2012', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('basit-ali-dd6becb6', 'pakistan-first-class-domestic', 'pakistan-national', '1988', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('bazid-khan-a58af75f', 'pakistan-first-class-domestic', 'pakistan-national', '1997', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('bb-mccullum-b8a55852', 'plunket-shield', 'new-zealand-national', '2000', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('bb-mccullum-b8a55852', 'plunket-shield', 'new-zealand-national', '2001', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('bc-lara-d5403021', 'west-indies-first-class-championship', 'west-indies', '1987', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('bc-lara-d5403021', 'west-indies-first-class-championship', 'west-indies', '1988', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('ben-dawkins-q135925790', 'english-university-and-mcc-cricket', 'england', '2025', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ben-mckinney-q117462466', 'english-university-and-mcc-cricket', 'england', '2022', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('bennie-hansen', 'csa-4-day-series', 'south-africa-national', '2025', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('bilal-shafayat-786b7296', 'english-university-and-mcc-cricket', 'england', '2002', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('bj-haddin-b0c772ee', 'sheffield-shield', 'australia-national', '1996', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('bj-holt-f05d1564', 'sheffield-shield', 'australia-national', '2019', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('bj-taylor-3dd30077', 'english-university-and-mcc-cricket', 'england', '2015', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('bj-wright-84548f53', 'english-university-and-mcc-cricket', 'england', '2007', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('bkg-mendis-5d1e7582', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('bm-duckett-5f26f677', 'english-university-and-mcc-cricket', 'england', '2013', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('bmaj-mendis-9868bc75', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2001', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('br-mcdermott-c41043e6', 'sheffield-shield', 'australia-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('braddon-green-q4954467', 'sheffield-shield', 'australia-national', '1977', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('bs-makhanya-1b42a100', 'csa-4-day-series', 'south-africa-national', '2014', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('cd-mcmillan-f5390243', 'plunket-shield', 'new-zealand-national', '1996', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('chandimali-samanthi', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('cj-bowes-45df0e72', 'csa-4-day-series', 'south-africa-national', '2012', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('cl-white-d0513f63', 'sheffield-shield', 'australia-national', '2001', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('colin-murray-q104178289', 'west-indies-first-class-championship', 'west-indies', '1974', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('craig-cachopa-af294a6c', 'plunket-shield', 'new-zealand-national', '2010', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('cs-cowdrey-d97a6ae8', 'english-university-and-mcc-cricket', 'england', '1976', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ct-bancroft-399b0b94', 'sheffield-shield', 'australia-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('d-elgar-33085ffb', 'csa-4-day-series', 'south-africa-national', '2005', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('d-ramdin-d1523761', 'west-indies-first-class-championship', 'west-indies', '2004', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('damien-mortimer', 'sheffield-shield', 'australia-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('daniel-burns', 'sheffield-shield', 'australia-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('darryl-smith-q5225454', 'sheffield-shield', 'australia-national', '1978', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('david-hartshorn-q5234784', 'plunket-shield', 'new-zealand-national', '1986', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('david-teeger-q124256775', 'csa-4-day-series', 'south-africa-national', '2023', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('dean-reynolds', 'sheffield-shield', 'australia-national', '1984', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('dhammika-niroshana-q5268858', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2001', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('dhruv-jurel-bcf325d2', 'ranji-trophy', 'india-national', '2019', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('dr-flynn-9d710afe', 'plunket-shield', 'new-zealand-national', '2004', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('ds-rosier-f8e6dbdd', 'csa-4-day-series', 'south-africa-national', '2013', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('emmanuel-stewart-q28530122', 'west-indies-first-class-championship', 'west-indies', '2017', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('enamul-haque-jnr-0480aba6', 'bangladesh-national-cricket-league', 'bangladesh-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('eoin-morgan', 'ireland-inter-provincial-cup', 'ireland', '2006', 'https://en.wikipedia.org/wiki/List_of_Ireland_cricket_captains'),
  ('farhan-ahmed-26f1d66c', 'english-university-and-mcc-cricket', 'england', '2025', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('g-van-heerden-d0332cfb', 'csa-4-day-series', 'south-africa-national', '2021', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('gauhar-hafeez-288981a7', 'pakistan-first-class-domestic', 'pakistan-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('gch-hill-214f6461', 'english-university-and-mcc-cricket', 'england', '2019', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('geoff-parker-q5534255', 'sheffield-shield', 'australia-national', '1986', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('gh-worker-51a36d3e', 'plunket-shield', 'new-zealand-national', '2008', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('giovonte-depeiza', 'west-indies-first-class-championship', 'west-indies', '2021', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('gj-batty-5ac8f17b', 'english-university-and-mcc-cricket', 'england', '1996', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('godwill-mamhiyo-q27107052', 'zimbabwe-logan-cup', 'zimbabwe-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('gp-balderson-23dee937', 'english-university-and-mcc-cricket', 'england', '2019', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('greg-hunt', 'sheffield-shield', 'australia-national', '2002', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('greg-wood-q5606450', 'english-university-and-mcc-cricket', 'england', '2006', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('h-hameed-fe0c5457', 'english-university-and-mcc-cricket', 'england', '2015', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('h-morris-c3960dae', 'english-university-and-mcc-cricket', 'england', '1983', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('h-riazuddin-e74bb8e9', 'english-university-and-mcc-cricket', 'england', '2009', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('hapw-jayawardene-4a25c894', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1998', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('harry-brook', 'english-university-and-mcc-cricket', 'england', '2017', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('hassan-khan-486065b3', 'pakistan-first-class-domestic', 'pakistan-national', '2017', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('he-vithana-dd67d7e1', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('he-vithana-dd67d7e1', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('himanshu-rana-9d3940b3', 'ranji-trophy', 'india-national', '2017', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('i-khan-719c5146', 'csa-4-day-series', 'south-africa-national', '2003', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('idr-bradshaw-a7489342', 'west-indies-first-class-championship', 'west-indies', '1993', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('imad-wasim-9cb8d7a6', 'pakistan-first-class-domestic', 'pakistan-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('imad-wasim-9cb8d7a6', 'pakistan-first-class-domestic', 'pakistan-national', '2007', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('imran-rafiq-q41103747', 'pakistan-first-class-domestic', 'pakistan-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('ir-bell-33155d1b', 'english-university-and-mcc-cricket', 'england', '2000', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ishan-kishan-752f7486', 'ranji-trophy', 'india-national', '2015', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('j-botha-7c503806', 'csa-4-day-series', 'south-africa-national', '2001', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('j-morgan-71bbaead', 'sheffield-shield', 'australia-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ja-tattersall-793977d8', 'english-university-and-mcc-cricket', 'england', '2013', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jack-carney', 'english-university-and-mcc-cricket', 'england', '2023', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jahangir-mirza-q21642789', 'pakistan-first-class-domestic', 'pakistan-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('jahangir-mirza-q21642789', 'pakistan-first-class-domestic', 'pakistan-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('jamie-mcphee', 'sheffield-shield', 'australia-national', '1983', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('jc-tredwell-49b6c09f', 'english-university-and-mcc-cricket', 'england', '2001', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jd-vandiar-a833f99c', 'csa-4-day-series', 'south-africa-national', '2008', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('jec-franklin-cf73ad76', 'plunket-shield', 'new-zealand-national', '2000', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('jek-rew-521595e7', 'english-university-and-mcc-cricket', 'england', '2021', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jeremy-smith-q6181891', 'sheffield-shield', 'australia-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('jg-bethell-3c55c703', 'english-university-and-mcc-cricket', 'england', '2021', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jg-bethell-3c55c703', 'english-university-and-mcc-cricket', 'england', '2022', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jj-sayers-47e74bb0', 'english-university-and-mcc-cricket', 'england', '2003', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jj-weatherley-a05d0552', 'english-university-and-mcc-cricket', 'england', '2014', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jl-finnie-1ccf9e7e', 'plunket-shield', 'new-zealand-national', '2016', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('jl-solozano-cbc9af54', 'west-indies-first-class-championship', 'west-indies', '2013', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('jm-tashkoff-afe7d695', 'plunket-shield', 'new-zealand-national', '2019', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('jn-mohammed-773cec26', 'west-indies-first-class-championship', 'west-indies', '2006', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('john-murtagh-q6249989', 'plunket-shield', 'new-zealand-national', '1986', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('john-murtagh-q6249989', 'plunket-shield', 'new-zealand-national', '1987', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('jonty-sidhu-b3309131', 'ranji-trophy', 'india-national', '2017', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('joshua-dorne', 'west-indies-first-class-championship', 'west-indies', '2025', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('jp-crawley-c16b33fa', 'english-university-and-mcc-cricket', 'england', '1990', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('jr-doran-9cebb612', 'sheffield-shield', 'australia-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('jr-doran-9cebb612', 'sheffield-shield', 'australia-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('js-floros-79765f6f', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('jyoti-yadav-q6319431', 'ranji-trophy', 'india-national', '1996', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('k-cotani-0867d81f', 'csa-4-day-series', 'south-africa-national', '2019', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('k-verreynne-bf814547', 'csa-4-day-series', 'south-africa-national', '2015', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('kane-williamson', 'plunket-shield', 'new-zealand-national', '2008', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('kasim-farid', 'english-university-and-mcc-cricket', 'scotland-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Scotland_national_cricket_captains'),
  ('kaylum-boshier-q103716449', 'plunket-shield', 'new-zealand-national', '2018', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('kc-brathwaite-7d5af2ea', 'west-indies-first-class-championship', 'west-indies', '2011', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('kd-karthik-c03f1114', 'ranji-trophy', 'india-national', '2004', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('kevin-sharp-q6397475', 'english-university-and-mcc-cricket', 'england', '1977', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('kevin-sharp-q6397475', 'english-university-and-mcc-cricket', 'england', '1978', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('khalid-latif-5eea345c', 'pakistan-first-class-domestic', 'pakistan-national', '2003', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('kic-asalanka-732c038e', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('kr-patterson-e3bf8356', 'sheffield-shield', 'australia-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ks-melius-efcd6d23', 'west-indies-first-class-championship', 'west-indies', '2019', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('kyg-ottley-e5a8f7c3', 'west-indies-first-class-championship', 'west-indies', '2010', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('l-gregory-06c2de82', 'english-university-and-mcc-cricket', 'england', '2010', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('l-gregory-06c2de82', 'english-university-and-mcc-cricket', 'england', '2011', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('la-dawson-4a461c24', 'english-university-and-mcc-cricket', 'england', '2008', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('la-doran-f201593c', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('laurie-potter-q6501691', 'english-university-and-mcc-cricket', 'england', '1982', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('laurie-potter-q6501691', 'sheffield-shield', 'australia-national', '1980', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ld-chandimal-8dd02a98', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('ld-mcmanus-6feb46a4', 'english-university-and-mcc-cricket', 'england', '2013', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('lj-carter-dfb51f40', 'plunket-shield', 'new-zealand-national', '2013', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('lm-benkenstein-c2e5539b', 'english-university-and-mcc-cricket', 'england', '2023', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('lr-johnson-b8f3362a', 'west-indies-first-class-championship', 'west-indies', '2006', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('lrpl-taylor-b61a3e1a', 'plunket-shield', 'new-zealand-national', '2002', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('m-kaif-d84378a4', 'ranji-trophy', 'india-national', '1999', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('m-klinger-b970a03f', 'sheffield-shield', 'australia-national', '1999', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('m-montgomery-7671203a', 'csa-4-day-series', 'south-africa-national', '2019', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('m-nandu-64f5120c', 'west-indies-first-class-championship', 'west-indies', '2022', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('m-van-buuren-46e4a4e0', 'csa-4-day-series', 'south-africa-national', '2017', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('ma-atherton-fe10f92d', 'english-university-and-mcc-cricket', 'england', '1986', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ma-gough-76752ac8', 'english-university-and-mcc-cricket', 'england', '1998', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ma-wallace-cabf72cc', 'english-university-and-mcc-cricket', 'england', '2000', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mahmudul-hasan-8c783a97', 'bangladesh-national-cricket-league', 'bangladesh-national', '2007', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('maisam-hasnain-q6736980', 'pakistan-first-class-domestic', 'pakistan-national', '1994', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('malintha-gajanayake-q6743789', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1999', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('manoj-joglekar-q10971097', 'ranji-trophy', 'india-national', '1992', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('marlon-tucker-q101441360', 'west-indies-first-class-championship', 'west-indies', '1979', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('matthew-street-q27996762', 'csa-4-day-series', 'south-africa-national', '1997', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('mc-henriques-32198ae0', 'sheffield-shield', 'australia-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('md-fisher-8f2dfebf', 'english-university-and-mcc-cricket', 'england', '2016', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mde-holden-d34a2268', 'english-university-and-mcc-cricket', 'england', '2016', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('me-trescothick-ea42ddb9', 'english-university-and-mcc-cricket', 'england', '1994', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mike-roseberry-q6848623', 'english-university-and-mcc-cricket', 'england', '1986', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mj-ackerman-6287d981', 'csa-4-day-series', 'south-africa-national', '2014', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('mj-clarke-f842c2cf', 'sheffield-shield', 'australia-national', '1999', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('mj-walker-ff7001c4', 'english-university-and-mcc-cricket', 'england', '1992', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mk-tiwary-26e5cabf', 'ranji-trophy', 'india-national', '2005', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ml-nkala-be8eec9c', 'zimbabwe-logan-cup', 'zimbabwe-national', '2000', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('mm-ali-bb351c23', 'english-university-and-mcc-cricket', 'england', '2005', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mn-samuels-f846de6a', 'west-indies-first-class-championship', 'west-indies', '2000', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('mohammad-rizwan-2f26ac1a', 'pakistan-first-class-domestic', 'pakistan-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('mohammad-wasim-1e4ef774', 'pakistan-first-class-domestic', 'pakistan-national', '1996', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('mp-ellison-c9e66e00', 'plunket-shield', 'new-zealand-national', '2006', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('mp-vaughan-6e1b1ec0', 'english-university-and-mcc-cricket', 'england', '1993', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mr-marsh-3d8feaf8', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('mr-ramprakash-4bd33839', 'english-university-and-mcc-cricket', 'england', '1989', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('mrj-veletta-fcf1f139', 'sheffield-shield', 'australia-national', '1981', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('mrj-veletta-fcf1f139', 'sheffield-shield', 'australia-national', '1983', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ms-bisla-5afd4539', 'ranji-trophy', 'india-national', '2002', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('mw-hill-1952e660', 'sheffield-shield', 'australia-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('myluahanan-senthilnathan-q6947784', 'ranji-trophy', 'india-national', '1987', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('n-deonarine-caf1b14c', 'west-indies-first-class-championship', 'west-indies', '2002', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('n-sindhu-3cea23da', 'ranji-trophy', 'india-national', '2022', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('nafees-iqbal-c5b87d8c', 'bangladesh-national-cricket-league', 'bangladesh-national', '2001', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('nasir-nawaz-13dd482e', 'pakistan-first-class-domestic', 'pakistan-national', '2016', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('nathan-ashley-q6968866', 'sheffield-shield', 'australia-national', '1992', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('neil-lenham-q16196129', 'english-university-and-mcc-cricket', 'england', '1984', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('nicky-peng-q7028662', 'english-university-and-mcc-cricket', 'england', '2001', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('nigel-briers-q7032265', 'english-university-and-mcc-cricket', 'england', '1974', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('nigel-felton-q7032374', 'english-university-and-mcc-cricket', 'england', '1978', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('nm-hauritz-8ea6e670', 'sheffield-shield', 'australia-national', '1999', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('nm-hauritz-8ea6e670', 'sheffield-shield', 'australia-national', '2000', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('nv-knight-d2f3829d', 'english-university-and-mcc-cricket', 'england', '1989', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('oa-shah-7bf96684', 'english-university-and-mcc-cricket', 'england', '1996', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('oa-shah-7bf96684', 'english-university-and-mcc-cricket', 'england', '1997', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('op-stone-3f659464', 'english-university-and-mcc-cricket', 'england', '2013', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('oscar-jackson', 'plunket-shield', 'new-zealand-national', '2024', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('p-subrayen-7ec9711d', 'csa-4-day-series', 'south-africa-national', '2012', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('pa-de-silva-34ff9e07', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1983', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('pa-patel-b5da6c24', 'ranji-trophy', 'india-national', '2002', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('paddy-sadler-q58754441', 'english-university-and-mcc-cricket', 'scotland-national', '2012', 'https://en.wikipedia.org/wiki/List_of_Scotland_national_cricket_captains'),
  ('pbb-rajapaksa-6c882e9a', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('pbb-rajapaksa-6c882e9a', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('philip-hearle-q103810091', 'csa-4-day-series', 'south-africa-national', '1997', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('pj-franks-ddb6445c', 'english-university-and-mcc-cricket', 'england', '1997', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('pj-hughes-004c9e85', 'sheffield-shield', 'australia-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('pj-mcmahon-9f5fa054', 'english-university-and-mcc-cricket', 'england', '2002', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('pj-moor-a1d3540a', 'zimbabwe-logan-cup', 'zimbabwe-national', '2010', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('pk-garg-bb965e9a', 'ranji-trophy', 'india-national', '2019', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('pm-best-e3db0e03', 'english-university-and-mcc-cricket', 'england', '2009', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('pm-best-e3db0e03', 'english-university-and-mcc-cricket', 'england', '2010', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('pp-chawla-98ae73b1', 'ranji-trophy', 'india-national', '2006', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ps-masvaure-c4d740b3', 'zimbabwe-logan-cup', 'zimbabwe-national', '2008', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('pwa-mulder-c96f6ac5', 'csa-4-day-series', 'south-africa-national', '2016', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('q-de-kock-372455c4', 'csa-4-day-series', 'south-africa-national', '2012', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('r-dravid-0184dc35', 'ranji-trophy', 'india-national', '1992', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('r-kaia-e3dd0d8e', 'zimbabwe-logan-cup', 'zimbabwe-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('r-van-tonder-0ba03cec', 'csa-4-day-series', 'south-africa-national', '2017', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('ra-harper-e18aab66', 'west-indies-first-class-championship', 'west-indies', '1982', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('ra-jadeja-fe93fd9d', 'ranji-trophy', 'india-national', '2007', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ra-jones-0a4735b4', 'plunket-shield', 'new-zealand-national', '1993', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('ra-jones-0a4735b4', 'plunket-shield', 'new-zealand-national', '1994', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('ra-lewis-65be8bb2', 'west-indies-first-class-championship', 'west-indies', '2013', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('ra-mariu-6d816d13', 'plunket-shield', 'new-zealand-national', '2019', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('rachin-ravindra', 'plunket-shield', 'new-zealand-national', '2016', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('rakibul-hasan-77768f72', 'bangladesh-national-cricket-league', 'bangladesh-national', '2021', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('ramiz-raja-832a4c23', 'pakistan-first-class-domestic', 'pakistan-national', '1980', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('ranjib-biswal-q7293136', 'ranji-trophy', 'india-national', '1989', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ravikant-shukla-q7296696', 'ranji-trophy', 'india-national', '2005', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('rivash-gobind-q24006268', 'csa-4-day-series', 'south-africa-national', '2001', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('rj-hamilton-brown-2c86c8f2', 'english-university-and-mcc-cricket', 'england', '2007', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('rk-bhui-b63e358a', 'ranji-trophy', 'india-national', '2015', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ro-hinds-d5afc103', 'west-indies-first-class-championship', 'west-indies', '2000', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('rohan-weerakkody-q7359718', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1987', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('ross-mclean-q7369511', 'english-university-and-mcc-cricket', 'scotland-national', '2014', 'https://en.wikipedia.org/wiki/List_of_Scotland_national_cricket_captains'),
  ('rr-o-donnell-2742086d', 'plunket-shield', 'new-zealand-national', '2014', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('rr-pant-919a3be2', 'ranji-trophy', 'india-national', '2015', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('rs-sodhi-a3ecf01f', 'ranji-trophy', 'india-national', '1998', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('rs-sodhi-a3ecf01f', 'ranji-trophy', 'india-national', '1999', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('s-pillay-09497f5a', 'csa-4-day-series', 'south-africa-national', '2011', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('s-samarawickrama-9ab2914d', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2014', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('saif-hassan-bb95564b', 'bangladesh-national-cricket-league', 'bangladesh-national', '2016', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('saleem-malik-58aa6ab1', 'pakistan-first-class-domestic', 'pakistan-national', '1981', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('sameera-de-zoysa-q24006189', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('sanitha-de-mel-q28965313', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2012', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('sarfraz-ahmed-2254ab79', 'pakistan-first-class-domestic', 'pakistan-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('sc-joseph-1eff8625', 'west-indies-first-class-championship', 'west-indies', '1998', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('sd-robson-76cb1a7f', 'sheffield-shield', 'australia-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('se-gotch-9a0e4ca5', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('se-gotch-9a0e4ca5', 'sheffield-shield', 'australia-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('sg-law-545a1b97', 'sheffield-shield', 'australia-national', '1987', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('shadab-kabir-97d2ba22', 'pakistan-first-class-domestic', 'pakistan-national', '1996', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('shahriar-nafees-b9c225c2', 'bangladesh-national-cricket-league', 'bangladesh-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('sharear-sakib', 'bangladesh-national-cricket-league', 'bangladesh-national', '2023', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('shirley-clarke-q101554992', 'west-indies-first-class-championship', 'west-indies', '1996', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('shubhang-hedge', 'ranji-trophy', 'india-national', '2019', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('sjc-keen-e3882f9a', 'sheffield-shield', 'australia-national', '2006', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('sl-campbell-9f04da0d', 'west-indies-first-class-championship', 'west-indies', '1990', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('sm-davies-8fc65c2b', 'english-university-and-mcc-cricket', 'england', '2004', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('sm-meherob-f146c339', 'bangladesh-national-cricket-league', 'bangladesh-national', '2021', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('so-hetmyer-48a1d7b7', 'west-indies-first-class-championship', 'west-indies', '2015', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('sp-fleming-eea6b7f1', 'plunket-shield', 'new-zealand-national', '1992', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('sp-fleming-eea6b7f1', 'plunket-shield', 'new-zealand-national', '1993', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('sr-patel-18fac429', 'english-university-and-mcc-cricket', 'england', '2002', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ss-karim-c60dea3a', 'ranji-trophy', 'india-national', '1984', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ss-raul-4cfdf1d0', 'ranji-trophy', 'india-national', '1996', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('stephan-pascal-q132307823', 'west-indies-first-class-championship', 'west-indies', '2023', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('stephen-lynch-q7609835', 'plunket-shield', 'new-zealand-national', '1994', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('stephen-lynch-q7609835', 'plunket-shield', 'new-zealand-national', '1995', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('suchithra-alexander-q7632911', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1992', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('suhrawadi-shuvo-8fb49ef8', 'bangladesh-national-cricket-league', 'bangladesh-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('suhrawadi-shuvo-8fb49ef8', 'bangladesh-national-cricket-league', 'bangladesh-national', '2007', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_national_cricket_captains'),
  ('suraj-ahuja-a0d05c98', 'ranji-trophy', 'india-national', '2019', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('sv-samson-a4cc73aa', 'ranji-trophy', 'india-national', '2014', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('t-de-zorzi-d3a1c63d', 'csa-4-day-series', 'south-africa-national', '2015', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('t-westley-25a42048', 'english-university-and-mcc-cricket', 'england', '2007', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('t-westley-25a42048', 'english-university-and-mcc-cricket', 'england', '2008', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('tc-jones-8f1ee082', 'plunket-shield', 'new-zealand-national', '2026', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('td-paine-5748e866', 'sheffield-shield', 'australia-national', '2003', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ths-rew-a8ffcd4f', 'english-university-and-mcc-cricket', 'england', '2024', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ths-rew-a8ffcd4f', 'english-university-and-mcc-cricket', 'england', '2025', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('tif-triffitt-593513d5', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tim-anderson-q101080258', 'sheffield-shield', 'australia-national', '1997', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tim-buszard', 'sheffield-shield', 'australia-national', '2007', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tim-welsford-q7804469', 'sheffield-shield', 'australia-national', '2000', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tj-armstrong-30811a4b', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tj-boon-0bdf177a', 'english-university-and-mcc-cricket', 'england', '1979', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('tj-boon-0bdf177a', 'english-university-and-mcc-cricket', 'england', '1981', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('tj-friend-3e91a87f', 'zimbabwe-logan-cup', 'zimbabwe-national', '2000', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('tj-prest-0207ff32', 'english-university-and-mcc-cricket', 'england', '2021', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('tl-seifert-4663bd23', 'plunket-shield', 'new-zealand-national', '2013', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('tm-beaton-f0ec8597', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tm-srivastava-a76d10ba', 'ranji-trophy', 'india-national', '2006', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('tmk-mawoyo-3fb197cd', 'zimbabwe-logan-cup', 'zimbabwe-national', '2004', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('tr-ward-ce8bcb47', 'english-university-and-mcc-cricket', 'england', '1986', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ubt-chand-0c94f480', 'ranji-trophy', 'india-national', '2011', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('upekha-fernando-q7898231', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1998', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('ut-khawaja-331ea488', 'sheffield-shield', 'australia-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('v-chopra-54745c20', 'english-university-and-mcc-cricket', 'england', '2005', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('vh-zol-6dbcf855', 'ranji-trophy', 'india-national', '2013', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('vh-zol-6dbcf855', 'ranji-trophy', 'india-national', '2014', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('virat-kohli', 'ranji-trophy', 'india-national', '2008', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('virat-singh-26d76ad9', 'ranji-trophy', 'india-national', '2015', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('w-makwetu-ae53180e', 'csa-4-day-series', 'south-africa-national', '2018', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('w-sutherland-bc2d4f2e', 'sheffield-shield', 'australia-national', '2017', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('wa-young-8afe73e2', 'plunket-shield', 'new-zealand-national', '2012', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('wc-ludick-2a802bfd', 'csa-4-day-series', 'south-africa-national', '2015', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('wd-parnell-3a60e0b5', 'csa-4-day-series', 'south-africa-national', '2007', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('wd-parnell-3a60e0b5', 'csa-4-day-series', 'south-africa-national', '2008', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('wg-bosisto-04ef663a', 'sheffield-shield', 'australia-national', '2012', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('wg-jacks-9caf69a1', 'english-university-and-mcc-cricket', 'england', '2017', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('wmh-rhodes-f54dbda7', 'english-university-and-mcc-cricket', 'england', '2013', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('wmh-rhodes-f54dbda7', 'english-university-and-mcc-cricket', 'england', '2014', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('y-gnaneswara-rao-bae11797', 'ranji-trophy', 'india-national', '2002', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('y-valli-ba844d54', 'csa-4-day-series', 'south-africa-national', '2013', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('yashodha-lanka-600dce49', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('yv-dhull-dd7e9b3b', 'ranji-trophy', 'india-national', '2021', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('zac-morris-q8063717', 'english-university-and-mcc-cricket', 'england', '1997', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('zahoor-elahi-d2b4983e', 'pakistan-first-class-domestic', 'pakistan-national', '1987', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('zeeshan-malik-6e140182', 'pakistan-first-class-domestic', 'pakistan-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('zorol-barthley-q8074516', 'west-indies-first-class-championship', 'west-indies', '1984', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains')
) AS yw(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.slug = yw.person_slug
  AND c.slug = yw.comp_slug
  AND t.slug = yw.team_slug
  AND ps.season_label = yw.season_label
  AND ps.source_url = yw.source_url;

-- 5s. Delete 111 verified stale diff_yr wikipedia_lists rows (incl. captain File/ref/vice-captain/2025-2026 leaks,
--     edward-bligh 1872, Kent 1806 end-years, MCC 1787-1826 end-years, Hampshire FC/LA/T20 ref/Image leaks;
--     preserves real rajinder-pal-c519395e 1959 and Sally Barton s-barton-f7dd8b46 2024).
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, (VALUES
  ('a-flower-35aa26af', 'zimbabwe-logan-cup', 'zimbabwe-national', '2025', 'https://en.wikipedia.org/wiki/List_of_Zimbabwe_national_cricket_captains'),
  ('a-ranatunga-0af655cd', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('a-ranatunga-0af655cd', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('abhimanyu-chauhan-539d9b74', 'ranji-trophy', 'chhattisgarh', '2022', 'https://en.wikipedia.org/wiki/List_of_Chhattisgarh_cricketers'),
  ('ac-voges-864c199e', 'county-championship', 'hampshire', '2010', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('ad-mascarenhas-3edb58fc', 'county-championship', 'hampshire', '2010', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('ad-mathews-896d78ad', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2013', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('ad-nourse-0091b29e', 'csa-4-day-series', 'south-africa-national', '1935', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('ae-stoddart-028b7f77', 'english-university-and-mcc-cricket', 'england', '1897', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ag-steel-809ecb9d', 'english-university-and-mcc-cricket', 'england', '1897', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('ajay-mandal-31ee319e', 'ranji-trophy', 'chhattisgarh', '2023', 'https://en.wikipedia.org/wiki/List_of_Chhattisgarh_cricketers'),
  ('ak-markram-6a26221c', 'csa-4-day-series', 'south-africa-national', '2025', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('am-rahane-29e95537', 'ranji-trophy', 'india-national', '2016', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('anura-tennekoon-q3529593', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('babar-azam', 'pakistan-first-class-domestic', 'pakistan-national', '2023', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('bac-howell-0bec3a6c', 'county-championship', 'hampshire', '2011', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('basil-melle-q4867221', 'county-championship', 'hampshire', '1910', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_first-class_players'),
  ('billy-beldham-q4912183', 'county-championship', 'kent', '1806', 'https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842'),
  ('billy-beldham-q4912183', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1818', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('bkg-mendis-5d1e7582', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2021', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('bn-jarman-04119c26', 'sheffield-shield', 'australia-national', '1957', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ck-kapugedera-cfad138c', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2016', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('da-warner-dcce6f09', 'sheffield-shield', 'australia-national', '2015', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('dan-piachaud-q5214205', 'county-championship', 'hampshire', '1951', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_first-class_players'),
  ('denzil-onslow-q5259916', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1804', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('dj-bravo-87e562a9', 'west-indies-first-class-championship', 'west-indies', '2010', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('dm-de-silva-7d608e12', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2017', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('dpmd-jayawardene-d18f9182', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('ds-de-silva-86ee8d10', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('edward-bligh-q15999780', 'english-university-and-mcc-cricket', 'cambridge-university-cricket-club', '1872', 'https://en.wikipedia.org/wiki/List_of_Cambridge_University_Cricket_Club_players'),
  ('edward-bligh-q5341919', 'county-championship', 'kent', '1806', 'https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842'),
  ('edward-bligh-q5341919', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1814', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('eoin-morgan', 'english-university-and-mcc-cricket', 'england', '2005', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('eric-olivier-q3537494', 'county-championship', 'hampshire', '1910', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_first-class_players'),
  ('f-du-plessis-3355b542', 'csa-4-day-series', 'south-africa-national', '2019', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('fdm-karunaratne-400e2d4d', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2016', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('frederick-matthews', 'ranji-trophy', 'europeans', '1895', 'https://en.wikipedia.org/wiki/List_of_Europeans_first-class_cricketers'),
  ('fs-jackson-47b6da87', 'english-university-and-mcc-cricket', 'england', '1897', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('g-gambhir-bb345e0b', 'ranji-trophy', 'india-national', '2014', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ga-gooch-70b37e7b', 'english-university-and-mcc-cricket', 'england', '2005', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('george-leycester-q5541718', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1809', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('gp-howarth-2329d3ee', 'plunket-shield', 'new-zealand-national', '1978', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('hdg-leveson-gower-717b88f1', 'english-university-and-mcc-cricket', 'england', '1897', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('henry-bentley-q5718080', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1818', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('henry-richard-hoare-q5723075', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1823', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('ia-healy-541db522', 'sheffield-shield', 'australia-national', '1994', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('ij-harvey-3227beb4', 'county-championship', 'hampshire', '2010', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('imran-khan-158066a2', 'pakistan-first-class-domestic', 'pakistan-national', '1992', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('jasprit-bumrah', 'ranji-trophy', 'india-national', '2021', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('jg-myburgh-47b4ad09', 'county-championship', 'hampshire', '2011', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('jg-myburgh-47b4ad09', 'county-championship', 'hampshire', '2012', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_List_A_players'),
  ('jg-wright-f3e8ad66', 'plunket-shield', 'new-zealand-national', '1990', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('jj-crowe-2e760301', 'plunket-shield', 'new-zealand-national', '2026', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('john-hammond-q6237501', 'county-championship', 'kent', '1806', 'https://en.wikipedia.org/wiki/List_of_Kent_county_cricketers_to_1842'),
  ('john-hammond-q6237501', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1814', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('john-lambert-q1700775', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1803', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('john-wells-q6263446', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1804', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('jr-hazlewood-03806cf8', 'sheffield-shield', 'australia-national', '2018', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('jr-ratnayeke-bd4626a9', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('k-srikkanth-ddb1069f', 'ranji-trophy', 'india-national', '2025', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('kc-brathwaite-7d5af2ea', 'west-indies-first-class-championship', 'west-indies', '2022', 'https://en.wikipedia.org/wiki/List_of_West_Indies_cricket_captains'),
  ('kc-sangakkara-6b71e6cf', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('kj-hughes-8924f3a6', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('lord-frederick-beauclerk-q3524858', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1825', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('lrd-mendis-32f95581', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('m-hayward-61ca2dbb', 'county-championship', 'hampshire', '2010', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('ma-butcher-8fb88ee3', 'english-university-and-mcc-cricket', 'england', '2007', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('matt-gibson', 'plunket-shield', 'auckland', '1999', 'https://en.wikipedia.org/wiki/List_of_Auckland_representative_cricketers'),
  ('md-crowe-ed7f7d09', 'plunket-shield', 'new-zealand-national', '2011', 'https://en.wikipedia.org/wiki/List_of_New_Zealand_national_cricket_captains'),
  ('mj-brown-d726665b', 'county-championship', 'hampshire', '2010', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('ms-dhoni-4a8a2e3b', 'ranji-trophy', 'india-national', '2026', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('nltc-perera-0f12f9df', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2016', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('pa-de-silva-34ff9e07', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('pat-cummins', 'sheffield-shield', 'australia-national', '2020', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('peregrine-maitland-q3357230', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1808', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('r-benaud-8f85a32b', 'sheffield-shield', 'australia-national', '1956', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('r-dravid-0184dc35', 'ranji-trophy', 'india-national', '2012', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('ras-lakmal-2f28dc94', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2017', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('robert-robinson-q7349328', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1817', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('rohit-sharma', 'ranji-trophy', 'india-national', '2021', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('rohit-sharma', 'ranji-trophy', 'india-national', '2026', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('rs-madugalle-766b5798', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('rt-ponting-7d415ea5', 'sheffield-shield', 'australia-national', '2026', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('s-dhawan-0a476045', 'ranji-trophy', 'india-national', '2016', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('saeed-anwar-0aa14354', 'pakistan-first-class-domestic', 'pakistan-national', '2023', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('se-gregory-3a2698c9', 'sheffield-shield', 'australia-national', '1896', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('shaheen-shah-afridi', 'pakistan-first-class-domestic', 'pakistan-national', '2023', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('shahid-afridi-0dc00542', 'pakistan-first-class-domestic', 'pakistan-national', '2017', 'https://en.wikipedia.org/wiki/List_of_Pakistan_national_cricket_captains'),
  ('shubman-gill', 'ranji-trophy', 'india-national', '2023', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('sj-snooke-7b08fd5a', 'csa-4-day-series', 'south-africa-national', '1935', 'https://en.wikipedia.org/wiki/List_of_South_Africa_national_cricket_captains'),
  ('sk-warne-bb18be76', 'county-championship', 'hampshire', '1999', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_List_A_players'),
  ('sl-malinga-a12e1d51', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2016', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('sr-watson-4329fbb5', 'sheffield-shield', 'australia-national', '2009', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('sr-watson-4329fbb5', 'sheffield-shield', 'australia-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('st-jayasuriya-f233bbb4', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '1988', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('steve-smith', 'sheffield-shield', 'australia-national', '2018', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('td-paine-5748e866', 'sheffield-shield', 'australia-national', '2019', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('thomas-boxall-q7787797', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1802', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('thomas-lord-q3525370', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1817', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('thomas-mellish-q7792375', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1815', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('thomas-shackle-q7793888', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1809', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('tj-ravenscroft-0b8be981', 'county-championship', 'hampshire', '2012', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_List_A_players'),
  ('tm-head-12b610c2', 'sheffield-shield', 'australia-national', '2019', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tm-head-12b610c2', 'sheffield-shield', 'australia-national', '2023', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('tom-walker-q16225779', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1808', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('tw-graveney-38f51873', 'english-university-and-mcc-cricket', 'england', '1954', 'https://en.wikipedia.org/wiki/List_of_England_cricket_captains'),
  ('william-barton-q8005148', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1802', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281787%E2%80%931826%29'),
  ('william-green-q8010149', 'county-championship', 'kent', '1834', 'https://en.wikipedia.org/wiki/List_of_Kent_County_Cricket_Club_players'),
  ('william-webb-q24845802', 'plunket-shield', 'otago', '1872', 'https://en.wikipedia.org/wiki/List_of_Otago_representative_cricketers'),
  ('wm-woodfull-e9002f0d', 'sheffield-shield', 'australia-national', '1934', 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains'),
  ('wpujc-vaas-bcce309e', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2011', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains')
) AS dy(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.slug = dy.person_slug
  AND c.slug = dy.comp_slug
  AND t.slug = dy.team_slug
  AND ps.season_label = dy.season_label
  AND ps.source_url = dy.source_url;

-- 5t. Delete verified redirect-collision, homonym, book-author, and age-10..12 bogus wikipedia_lists rows
--     (Q104424018 Dudley Gradwell 18 rows -> EP list sitelink; Q16197955 Walter Cooper 51 rows -> Border list sitelink,
--     KEEP genuine 1922 Border; Sadiq Kirmani -> Syed Kirmani#Family 2015; Thomas Shackle 1868 Middlesex;
--     Andrew Radd 2001 book author; Malintha Gajanayake 2005 U19 ref leak; 8 bogus age 10-12 rows incl. Mujeeb 2013 {{cr}}).
DELETE FROM player_seasons ps
USING persons p
WHERE ps.person_id = p.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.slug = 'dudley-gradwell-q104424018'
  AND ps.season_label <> '1964';

DELETE FROM player_seasons ps
USING persons p, teams t
WHERE ps.person_id = p.id
  AND ps.team_id = t.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.slug = 'walter-cooper-q16197955'
  AND NOT (t.slug = 'border' AND ps.season_label = '1922' AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Border_representative_cricketers');

DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, (VALUES
  ('smh-kirmani-f1b6307c', 'ranji-trophy', 'karnataka', '2015', 'https://en.wikipedia.org/wiki/List_of_Karnataka_cricketers'),
  ('thomas-shackle-q7793888', 'county-championship', 'middlesex', '1868', 'https://en.wikipedia.org/wiki/List_of_Middlesex_County_Cricket_Club_players'),
  ('andrew-radd', 'county-championship', 'northamptonshire', '2001', 'https://en.wikipedia.org/wiki/List_of_Northamptonshire_cricket_captains'),
  ('malintha-gajanayake-q6743789', 'sri-lanka-major-league-tournament', 'sri-lanka-national', '2005', 'https://en.wikipedia.org/wiki/List_of_Sri_Lanka_national_cricket_captains'),
  ('ba-carse-cad40f5e', 'csa-4-day-series', 'eastern-province', '2007', 'https://en.wikipedia.org/wiki/List_of_Eastern_Province_representative_cricketers'),
  ('mujeeb-ur-rahman-7d92277a', 'county-championship', 'hampshire', '2013', 'https://en.wikipedia.org/wiki/List_of_Hampshire_County_Cricket_Club_Twenty20_players'),
  ('rkj-dawson-d1d0b5ed', 'county-championship', 'gloucestershire', '1991', 'https://en.wikipedia.org/wiki/List_of_Gloucestershire_County_Cricket_Club_players'),
  ('david-price-q65548670', 'english-university-and-mcc-cricket', 'oxford-university-cricket-club', '1975', 'https://en.wikipedia.org/wiki/List_of_Oxford_University_Cricket_Club_players'),
  ('thomas-craven-q85809186', 'english-university-and-mcc-cricket', 'marylebone-cricket-club', '1842', 'https://en.wikipedia.org/wiki/List_of_Marylebone_Cricket_Club_players_%281827%E2%80%931863%29'),
  ('joseph-holt-q6284040', 'west-indies-first-class-championship', 'jamaican', '1905', 'https://en.wikipedia.org/wiki/List_of_Jamaican_representative_cricketers'),
  ('matthew-smith-q6791244', 'national-counties-championship', 'hertfordshire-county-cricket-club', '2001', 'https://en.wikipedia.org/wiki/List_of_Hertfordshire_County_Cricket_Club_List_A_players'),
  ('nasir-hossain-6eea0b32', 'bangladesh-national-cricket-league', 'sylhet-division-cricket-team', '2002', 'https://en.wikipedia.org/wiki/List_of_Sylhet_Division_cricketers')
) AS bad(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.slug = bad.person_slug
  AND c.slug = bad.comp_slug
  AND t.slug = bad.team_slug
  AND ps.season_label = bad.season_label
  AND ps.source_url = bad.source_url;

-- 5u. Remove zero-stint unindexable wikipedia_lists-only stubs from stripped Youth/Women captains & book author
--     (Strictly guarded: preserves any person with player_seasons, archive, honors, or non-wikipedia_lists ext IDs.)
DELETE FROM persons p
WHERE p.slug IN (
  'ahrar-amin', 'aich-mollah', 'andrew-radd', 'bennie-hansen', 'chandimali-samanthi',
  'damien-mortimer', 'daniel-burns', 'dean-reynolds', 'giovonte-depeiza', 'greg-hunt',
  'jack-carney', 'jamie-mcphee', 'joshua-dorne', 'kasim-farid', 'oscar-jackson',
  'sharear-sakib', 'shubhang-hedge', 'tim-buszard'
)
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM person_external_ids ei WHERE ei.person_id = p.id AND ei.source_id <> 'wikipedia_lists');

-- 5w. Delete 14 confirmed bogus wikipedia_lists roster_only rows:
--     - 3 wrong-person {{sortname|...|dab=...}} T20I homonyms (keeps shahadat-hossain-090f9211 2006 Sr!)
--     - 4 Notes/Team-column wikilink hijacks (keeps tom-faulkner-q7815760 1744!)
--     - 4 live-verified age 57-65 wrong-entity rows (keeps reginald-moss, william-beecham, ck-nayudu, etc.!)
--     - 3 chal2 bogus rows (Lala Amarnath 1936.jpg, Bob Crisp flag 1928, William Ayling 1825 refn)
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, competition_seasons cs, (VALUES
  -- 3 dab= T20I homonym rows (all rightful owners already hold cricsheet full_stats T20I seasons & t20i_cap honors):
  ('imran-khan-158066a2',       'icc-t20i-caps-archive',              'pakistan',                       '2015', 'https://en.wikipedia.org/wiki/List_of_Pakistan_Twenty20_International_cricketers'),
  ('ramiz-raja-832a4c23',       'icc-t20i-caps-archive',              'pakistan',                       '2011', 'https://en.wikipedia.org/wiki/List_of_Pakistan_Twenty20_International_cricketers'),
  ('shahadat-hossain-090f9211', 'icc-t20i-caps-archive',              'bangladesh',                     '2023', 'https://en.wikipedia.org/wiki/List_of_Bangladesh_Twenty20_International_cricketers'),
  -- 4 Notes/Team-column wikilink hijack rows:
  ('asif-iqbal-79ef7d54',       'national-counties-championship',     'kent-cricket-board',             '1999', 'https://en.wikipedia.org/wiki/List_of_Kent_Cricket_Board_List_A_players'),
  ('nayyar-hussain-q17306043',  'pakistan-first-class-domestic',      'pakistan-air-force',             '1970', 'https://en.wikipedia.org/wiki/List_of_Pakistan_Air_Force_cricketers'),
  ('tom-faulkner-q7815760',     'english-university-and-mcc-cricket', 'english-xi-historical',          '1749', 'https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29'),
  ('thomas-white-q7795050',     'english-university-and-mcc-cricket', 'english-xi-historical',          '1761', 'https://en.wikipedia.org/wiki/List_of_English_cricketers_%281701%E2%80%931786%29'),
  -- 4 live-verified age 57-65 wrong-entity rows (Walter Hughes d.1917, Arthur Sellers 1890-99, Vinoo->Rahul Mankad 1975, Narendra<->Nitin Menon swap):
  ('walter-hughes-q39071040',   'english-university-and-mcc-cricket', 'oxford-university-cricket-club', '1947', 'https://en.wikipedia.org/wiki/List_of_Oxford_University_Cricket_Club_players'),
  ('arthur-sellers-q4800255',   'english-university-and-mcc-cricket', 'gentlemen',                      '1934', 'https://en.wikipedia.org/wiki/List_of_Gentlemen_cricketers_%281841%E2%80%931962%29'),
  ('mh-mankad-a3f4eb7d',        'ranji-trophy',                       'mumbai',                         '1975', 'https://en.wikipedia.org/wiki/List_of_Mumbai_cricketers'),
  ('nn-menon-d7867306',         'ranji-trophy',                       'madhya-pradesh',                 '2003', 'https://en.wikipedia.org/wiki/List_of_Madhya_Pradesh_cricketers'),
  -- 3 chal2 bogus rows:
  ('l-amarnath-2aa020d3',       'ranji-trophy',                       'india-national',                 '1936', 'https://en.wikipedia.org/wiki/List_of_India_national_cricket_captains'),
  ('rj-crisp-8343738d',         'county-championship',                'worcestershire',                 '1928', 'https://en.wikipedia.org/wiki/List_of_Worcestershire_cricket_captains'),
  ('william-ayling-q8004731',   'county-championship',                'sussex-cricketers-to-1838',      '1825', 'https://en.wikipedia.org/wiki/List_of_Sussex_cricketers_to_1838')
) AS bad(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.competition_season_id = cs.id
  AND ps.source_id = 'wikipedia_lists'
  AND cs.coverage_status = 'roster_only'
  AND p.slug = bad.person_slug
  AND c.slug = bad.comp_slug
  AND t.slug = bad.team_slug
  AND ps.season_label = bad.season_label
  AND ps.source_url = bad.source_url
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons fs
    JOIN competition_seasons fcs ON fcs.id = fs.competition_season_id
    WHERE fs.person_id = ps.person_id
      AND fs.competition_id = ps.competition_id
      AND fs.team_id = ps.team_id
      AND fs.season_label = ps.season_label
      AND fcs.coverage_status = 'full_stats'
  );

-- 5x. Fix debopratim-halder birth-year leak: idempotently replace 2002 -> 2023 (Bengal 2023/24 Ranji squad; preserves birth_date=NULL)
INSERT INTO player_seasons (person_id, competition_id, competition_season_id, team_id, season_label, season_start_year, format, matches, source_id, source_url)
SELECT p.id, c.id, cs.id, t.id, '2023', 2023, 'first_class', 0, 'wikipedia_lists', 'https://en.wikipedia.org/wiki/List_of_Bengal_cricketers'
FROM persons p
JOIN competitions c ON c.slug = 'ranji-trophy'
JOIN competition_seasons cs ON cs.competition_id = c.id AND cs.season_label = '2023'
JOIN teams t ON t.slug = 'bengal'
WHERE p.slug = 'debopratim-halder'
  AND EXISTS (
    SELECT 1 FROM player_seasons old_ps
    WHERE old_ps.person_id = p.id AND old_ps.competition_id = c.id AND old_ps.team_id = t.id
      AND old_ps.season_label = '2002' AND old_ps.source_id = 'wikipedia_lists'
  )
ON CONFLICT (person_id, competition_season_id, team_id) DO NOTHING;

DELETE FROM player_seasons ps
USING persons p, competitions c, teams t
WHERE ps.person_id = p.id AND ps.competition_id = c.id AND ps.team_id = t.id
  AND ps.source_id = 'wikipedia_lists'
  AND p.slug = 'debopratim-halder' AND c.slug = 'ranji-trophy' AND t.slug = 'bengal'
  AND ps.season_label = '2002'
  AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Bengal_cricketers'
  AND EXISTS (
    SELECT 1 FROM competition_seasons cs2
    JOIN competitions c2 ON c2.id = cs2.competition_id
    WHERE c2.slug = 'ranji-trophy' AND cs2.season_label = '2023'
  );

UPDATE person_external_ids ei
SET external_id = 'bengal:debopratim-halder:2023'
FROM persons p
WHERE ei.person_id = p.id AND p.slug = 'debopratim-halder'
  AND ei.source_id = 'wikipedia_lists' AND ei.external_id = 'bengal:debopratim-halder:2002'
  AND NOT EXISTS (
    SELECT 1 FROM person_external_ids ei2
    WHERE ei2.source_id = 'wikipedia_lists' AND ei2.external_id = 'bengal:debopratim-halder:2023'
  );

-- 5x-2. Merge verified exact duplicate nthabiseng-nini -> n-nini-c58d9c18
--       (Live enwiki List_of_South_Africa_women_Twenty20_International_cricketers L199 cites
--        cricinfo.com/cricketers/nthabiseng-nini-1205995; n-nini-c58d9c18 holds Q142898872,
--        cricsheet=c58d9c18, cricinfo_key=1205995, DOB=2005-09-09, 2026 W-T20I full_stats.)
UPDATE player_seasons ps
SET person_id = keep.id
FROM persons dup, persons keep, competitions c, teams t
WHERE ps.person_id = dup.id
  AND dup.slug = 'nthabiseng-nini'
  AND keep.slug = 'n-nini-c58d9c18'
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.source_id = 'wikipedia_lists'
  AND c.slug = 'icc-womens-t20i-caps-archive'
  AND t.slug = 'south-africa'
  AND ps.season_label = '2026'
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps2
    WHERE ps2.person_id = keep.id
      AND ps2.competition_season_id = ps.competition_season_id
      AND ps2.team_id = ps.team_id
  );

DELETE FROM player_seasons ps
USING persons dup, competition_seasons cs
WHERE ps.person_id = dup.id
  AND ps.competition_season_id = cs.id
  AND dup.slug = 'nthabiseng-nini'
  AND ps.source_id = 'wikipedia_lists'
  AND cs.coverage_status = 'roster_only'
  AND EXISTS (SELECT 1 FROM persons keep WHERE keep.slug = 'n-nini-c58d9c18')
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons fs
    JOIN competition_seasons fcs ON fcs.id = fs.competition_season_id
    WHERE fs.person_id = dup.id AND fcs.coverage_status = 'full_stats'
  );

UPDATE person_external_ids ei
SET person_id = keep.id
FROM persons dup, persons keep
WHERE ei.person_id = dup.id
  AND dup.slug = 'nthabiseng-nini'
  AND keep.slug = 'n-nini-c58d9c18'
  AND ei.source_id = 'wikipedia_lists'
  AND ei.external_id = 'south-africa-women:nthabiseng-nini:2026'
  AND NOT EXISTS (
    SELECT 1 FROM person_external_ids ei2
    WHERE ei2.person_id = keep.id
      AND ei2.source_id = ei.source_id
      AND ei2.external_id = ei.external_id
  );

DELETE FROM persons p
WHERE p.slug = 'nthabiseng-nini'
  AND EXISTS (SELECT 1 FROM persons keep WHERE keep.slug = 'n-nini-c58d9c18')
  AND NOT EXISTS (SELECT 1 FROM player_seasons ps WHERE ps.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_career_totals pct WHERE pct.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM player_honors ph WHERE ph.person_id = p.id)
  AND NOT EXISTS (SELECT 1 FROM person_external_ids ei WHERE ei.person_id = p.id AND ei.source_id <> 'wikipedia_lists');

-- 5y. Delete all 36 Australia === Test match vice-captains === section rows (33 strictly VC-only + 3 VC/refn-leaked
--     overlaps) for strict DB == parser parity. Live DB retains sk-warne 1998 and steve-smith
--     2014/2015/2016/2017/2025; note im-chappell-c65b6fe3 currently holds only 1975 on australia-national
--     (wikipedia_lists) in DB (1970 and 1972 are absent despite patched parse_list_wikitext emitting them;
--     thomas-white-q7795050 likewise has wl_cnt=0).
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, competition_seasons cs, (VALUES
  -- 33 strictly VC-only rows:
  ('wm-woodfull-e9002f0d','1928'),('vy-richardson-025e7fdf','1932'),('dg-bradman-73d630e7','1934'),
  ('sj-mccabe-b63e7d67','1934'),('al-hassett-668d33d5','1946'),('ar-morris-fa1bc15e','1949'),
  ('r-benaud-8f85a32b','1954'),('kr-miller-22cb756c','1955'),('rn-harvey-ef48b426','1957'),
  ('bc-booth-13da3a31','1964'),('wm-lawry-f35ece69','1966'),('im-chappell-c65b6fe3','1969'),
  ('ir-redpath-084e749c','1972'),('kr-stackpole-872ff7c8','1972'),('dw-hookes-c558317d','1976'),
  ('cs-serjeant-6f7f153b','1977'),('rw-marsh-8188e525','1977'),('gj-cosier-c54a4255','1978'),
  ('ja-maclean-8b6e2225','1978'),('jr-thomson-bba16a97','1978'),('amj-hilditch-6093e54d','1979'),
  ('ar-border-9a17b338','1982'),('rm-hogg-c77ae77d','1984'),('dw-hookes-c558317d','1985'),
  ('gm-wood-e53facfd','1985'),('dc-boon-e79a1fe3','1986'),('me-waugh-bac437e4','1999'),
  ('rt-ponting-7d415ea5','2000'),('ml-hayden-d8699ab7','2004'),('mek-hussey-48fd7349','2008'),
  ('bj-haddin-b0c772ee','2013'),('mr-marsh-3d8feaf8','2018'),('at-carey-69d03465','2022'),
  -- 3 VC/refn-emitted overlaps (strict DB == patched parser parity):
  ('im-chappell-c65b6fe3','1971'),('sk-warne-bb18be76','1999'),('steve-smith','2023')
) AS bad(person_slug, season_label)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.competition_season_id = cs.id
  AND ps.source_id = 'wikipedia_lists'
  AND cs.coverage_status = 'roster_only'
  AND c.slug = 'sheffield-shield'
  AND t.slug = 'australia-national'
  AND p.slug = bad.person_slug
  AND ps.season_label = bad.season_label
  AND ps.source_url = 'https://en.wikipedia.org/wiki/List_of_Australia_national_cricket_captains';

-- 5z. Delete 5 live-verified Wave-4 source_id='wikipedia' prose PM/PCB-chairman/death-year leaks
--     (ramiz-raja-832a4c23 2021 confirmed live enwiki: 35th Chairman of PCB, Sep 2021 - Dec 2022.)
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, competition_seasons cs, (VALUES
  ('imran-khan-158066a2',   'english-university-and-mcc-cricket', 'british-universities-cricket-team', '2018', 'https://en.wikipedia.org/wiki/Imran_Khan'),
  ('ramiz-raja-832a4c23',   'pakistan-first-class-domestic',      'islamabad-cricket-team',            '2021', 'https://en.wikipedia.org/wiki/Ramiz_Raja'),
  ('rj-crisp-8343738d',     'csa-4-day-series',                   'western-province',                  '1994', 'https://en.wikipedia.org/wiki/Bob_Crisp'),
  ('l-amarnath-2aa020d3',   'ranji-trophy',                       'gujarat',                           '2000', 'https://en.wikipedia.org/wiki/Lala_Amarnath'),
  ('edward-bligh-q5341919', 'english-university-and-mcc-cricket', 'marylebone-cricket-club',           '1840', 'https://en.wikipedia.org/wiki/Edward_Bligh_%28British_Army_officer%29')
) AS bad(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.competition_season_id = cs.id
  AND ps.source_id = 'wikipedia'
  AND cs.coverage_status = 'roster_only'
  AND p.slug = bad.person_slug
  AND c.slug = bad.comp_slug
  AND t.slug = bad.team_slug
  AND ps.season_label = bad.season_label
  AND ps.source_url = bad.source_url;

-- 5w-2. Delete 3 bullet-line {{efn}} wikilink-hijack rows (m8_iter4_chal2 Challenge 1) and
--       1 upstream homonym wrong-entity row (nicholas-meadows-q100906749 Oxford 2010, Challenge 2).
--       (dale-womersley-q105422051 pre-existing wikidata/cricketarchive_key left out of scope for M9/M10.)
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, competition_seasons cs, (VALUES
  ('stephen-lynch-q7609835',    'plunket-shield',                     'auckland',                       '2001', 'https://en.wikipedia.org/wiki/List_of_Auckland_representative_cricketers'),
  ('sam-meston-q15999492',      'county-championship',                'essex',                          '1926', 'https://en.wikipedia.org/wiki/List_of_Essex_County_Cricket_Club_players'),
  ('dale-womersley-q105422051', 'county-championship',                'essex',                          '1910', 'https://en.wikipedia.org/wiki/List_of_Essex_County_Cricket_Club_players'),
  ('nicholas-meadows-q100906749','english-university-and-mcc-cricket','oxford-university-cricket-club', '2010', 'https://en.wikipedia.org/wiki/List_of_Oxford_University_Cricket_Club_players')
) AS bad(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.competition_season_id = cs.id
  AND ps.source_id = 'wikipedia_lists'
  AND cs.coverage_status = 'roster_only'
  AND p.slug = bad.person_slug
  AND c.slug = bad.comp_slug
  AND t.slug = bad.team_slug
  AND ps.season_label = bad.season_label
  AND ps.source_url = bad.source_url
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons fs
    JOIN competition_seasons fcs ON fcs.id = fs.competition_season_id
    WHERE fs.person_id = ps.person_id
      AND fs.competition_id = ps.competition_id
      AND fs.team_id = ps.team_id
      AND fs.season_label = ps.season_label
      AND fcs.coverage_status = 'full_stats'
  );

-- 5w-3. Delete 2 HTML-comment wikilink-hijack rows on sanjeewa-silva-q7418532 (m8_iter5_rev2/chal1/chal2)
--       and 2 unlinked-player 's XI team-link hijack rows (m8_iter5_chal2 Challenge 2).
--       (sanjeewa-silva-q7418532 pre-existing Wave-4 wikipedia auckland 1993 / nationality='New Zealand' left for M9/M10.)
DELETE FROM player_seasons ps
USING persons p, competitions c, teams t, competition_seasons cs, (VALUES
  ('sanjeewa-silva-q7418532',                     'plunket-shield',                     'central-districts',     '2000', 'https://en.wikipedia.org/wiki/List_of_Central_Districts_representative_cricketers'),
  ('sanjeewa-silva-q7418532',                     'plunket-shield',                     'auckland',              '2001', 'https://en.wikipedia.org/wiki/List_of_Auckland_representative_cricketers'),
  ('lord-frederick-beauclerk-q3524858',           'english-university-and-mcc-cricket', 'english-xi-historical', '1802', 'https://en.wikipedia.org/wiki/List_of_English_cricketers_%281787%E2%80%931825%29'),
  ('charles-lennox-4th-duke-of-richmond-q335394', 'english-university-and-mcc-cricket', 'english-xi-historical', '1795', 'https://en.wikipedia.org/wiki/List_of_English_cricketers_%281787%E2%80%931825%29')
) AS bad(person_slug, comp_slug, team_slug, season_label, source_url)
WHERE ps.person_id = p.id
  AND ps.competition_id = c.id
  AND ps.team_id = t.id
  AND ps.competition_season_id = cs.id
  AND ps.source_id = 'wikipedia_lists'
  AND cs.coverage_status = 'roster_only'
  AND p.slug = bad.person_slug
  AND c.slug = bad.comp_slug
  AND t.slug = bad.team_slug
  AND ps.season_label = bad.season_label
  AND ps.source_url = bad.source_url
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons fs
    JOIN competition_seasons fcs ON fcs.id = fs.competition_season_id
    WHERE fs.person_id = ps.person_id
      AND fs.competition_id = ps.competition_id
      AND fs.team_id = ps.team_id
      AND fs.season_label = ps.season_label
      AND fcs.coverage_status = 'full_stats'
  );

-- 5v. Prune empty orphan wikipedia_lists roster_only competition_seasons rows (113 pre-existing + any newly emptied above)
DELETE FROM competition_seasons cs
WHERE cs.source_id = 'wikipedia_lists'
  AND cs.coverage_status = 'roster_only'
  AND NOT EXISTS (
    SELECT 1 FROM player_seasons ps
    WHERE ps.competition_id = cs.competition_id
      AND ps.season_label = cs.season_label
  );

-- 6. Recompute all stale competition_seasons.players_tracked from COUNT(DISTINCT ps.person_id)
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
