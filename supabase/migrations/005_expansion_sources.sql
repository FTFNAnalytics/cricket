-- 005_expansion_sources.sql
-- The Long Road: Cricket — Additional Open-Licensed & Public-Domain Data Sources
-- Registers dedicated provenance source_ids for Wikipedia team/squad lists (CC-BY-SA 4.0)
-- and pre-1929 Public Domain digitized cricket almanacks/annuals (Internet Archive OCR).

BEGIN;

INSERT INTO sources (id, name, base_url, license_note, attribution_required) VALUES
  (
    'wikipedia_lists',
    'English Wikipedia Cricketer Team & Squad Lists',
    'https://en.wikipedia.org',
    'CC-BY-SA 4.0 Creative Commons Attribution-ShareAlike; attribution to Wikipedia contributors required',
    TRUE
  ),
  (
    'internet_archive_pd',
    'Internet Archive Pre-1929 Public Domain Cricket Archives (OCR)',
    'https://archive.org',
    'Public Domain (pre-1929 historical cricket guides, annuals & directories digitized via Internet Archive)',
    TRUE
  )
ON CONFLICT (id) DO NOTHING;

COMMIT;
