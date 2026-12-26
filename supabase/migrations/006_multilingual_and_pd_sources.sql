-- 006_multilingual_and_pd_sources.sql
-- The Long Road: Cricket — Wave 4-6 Expansion Provenance Sources
-- Registers wikipedia_multilingual (CC-BY-SA 4.0) for non-English Wikipedia
-- cricketer articles (hi, ur, mr, ta, bn, te, pa) and wikisource_pd (Public Domain)
-- for pre-1929 historical biographical archives.

BEGIN;

INSERT INTO sources (id, name, base_url, license_note, attribution_required) VALUES
  (
    'wikipedia_multilingual',
    'Multilingual Wikipedia Cricketer Articles (ur, hi, mr, ta, bn, te, pa)',
    'https://www.wikipedia.org',
    'CC-BY-SA 4.0 Creative Commons Attribution-ShareAlike; attribution to Wikipedia contributors required',
    TRUE
  ),
  (
    'wikisource_pd',
    'Wikisource Pre-1929 Public Domain Cricket Biographies',
    'https://en.wikisource.org',
    'Public Domain (pre-1929 biographical reference works hosted on Wikisource)',
    TRUE
  )
ON CONFLICT (id) DO NOTHING;

COMMIT;
