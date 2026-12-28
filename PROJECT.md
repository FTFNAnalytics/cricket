# Project: The Long Road: Cricket — Global Professional Cricketers, Full Statistics & Site Foundations

**Repository**: `/home/antigravity/FTFNAnalytics/cricket` (branch `main`)
**Live PostgreSQL 16**: `postgresql://longroad:longroad_dev@127.0.0.1:5432/longroad_cricket`
**Original Request**: `/home/antigravity/FTFNAnalytics/cricket/.agents/teamwork/ORIGINAL_REQUEST.md`

---

## Non-Negotiable Guardrails
1. **Zero fabricated data or silent estimates**: Every competition-season carries an explicit `coverage_status` (`planned | roster_only | matchday_sheets | full_stats`). Career-level historical archive records (`player_career_totals`) are stored strictly separately from ball-by-ball `player_seasons` with explicit `source_id` and `as_of_date` — NEVER synthesize season splits or double-count career totals into season sums.
2. **Deterministic identity resolution (zero silent homonym merges)**: Anchor on deterministic external IDs (`cricsheet` 8-char hex → `wikidata` QID → `cricinfo_key` → `cricketarchive_key`). Route all ambiguous matches or ID collisions (e.g., `P2697=1059030`) to `entity_resolution_queue` (`status = 'pending'`).
3. **Open/permitted data sources only**: Cricsheet (CC-BY 4.0), Wikidata (CC0), Wikimedia / English Wikipedia API (CC-BY-SA 4.0, attributed in `sources`), and unblocked official board archives. Never bypass Cloudflare/anti-bot gates.
4. **Multi-format DNA across Men's & Women's cricket**: All 7 formats (`test`, `odi`, `t20i`, `first_class`, `list_a`, `franchise_t20`, `domestic_t20`), Men's & Women's, 12 ICC Full Members, and 90+ Associate Nations.
5. **Honest unknowns & dual-mode verification**: Live Postgres mode NEVER silently falls back to `SeedCricketRepository` on empty queries; pilot-seed mode (`DATABASE_URL` unset) remains intact for offline/CI verification.

---

## Architecture

```
Open Data Sources (SHA-256 cached in .raw_cache/)
 ├── Cricsheet CC-BY 4.0 (people.csv, names.csv, venues.csv, 54 match zips deduplicated)
 ├── Wikidata CC0 (SPARQL bulk P2697/P2698/P106, P21/P569/P19/P131/P1532/P27/P69/P54/P166)
 └── Wikimedia API CC-BY-SA 4.0 (enwiki {{Infobox cricketer}} via QID sitelinks, Cap Lists, U19 WC)
          │
          ▼
Python 3.12 Scrapers & Deterministic Resolver (scrapers/cricket_scrapers/)
 ├── resolver.py + entity_resolution_queue (4-step deterministic matching, zero silent merges)
 ├── loader.py (COPY staging + multi-key upsert + advanced_stats + player_career_totals + CONCURRENT MV refresh)
 └── cli.py (waves: people, intl, franchises, domestic, honors, wikidata-bulk, wikipedia-infobox, wikipedia-caps, u19, associates, enrich, all)
          │
          ▼
PostgreSQL 16 (longroad_cricket) — supabase/migrations/001..003
 ├── Core Tables: sources, teams, persons, person_external_ids, entity_resolution_queue,
 │                competitions, competition_seasons, player_seasons (+ advanced_stats JSONB),
 │                player_honors, player_career_totals (NEW), venues (NEW), person_aliases (NEW)
 └── Materialized Views (CONCURRENTLY refreshed):
     mv_player_career_summary (ALL 7 formats + totals + bio/style + archive flags),
     mv_player_format_career (NEW: per-player-per-format career matrix),
     mv_team_alumni, mv_competition_pathways, mv_t20_globetrotters, mv_all_format_players
          │
          ▼
Astro 5 SSR Web App (src/) — @astrojs/node standalone (port 3630)
 ├── src/lib/repository.ts (PostgresCricketRepository [no silent seed fallback] & SeedCricketRepository)
 ├── 57+ SSR routes/API/OG PNG/Sitemap/CSV endpoints (full 7-format profiles, pagination, typeahead, leaderboards, coverage)
 └── Verification: npm run test:scrapers, npm run test:web, scripts/audit-data-capture.py,
                   scripts/verify-release.mjs (live + seed), tests/e2e/ (4-tier opaque-box + Tier 5)
```

---

## Code Layout & Write Ownership

| Directory / File Pattern | Purpose | Exclusive Owner |
|---|---|---|
| `supabase/migrations/001_core_schema.sql`, `002_materialized_views.sql` | Baseline schema (immutable; extend via `003_*.sql`) | Read-only baseline |
| `supabase/migrations/003_full_stats_and_archive.sql` | New sources, `player_career_totals`, `venues`, `person_aliases`, expanded MVs, indexes, concurrent refresh | **M1** |
| `src/lib/seed-players.ts`, `scripts/seed-postgres.py` | Pilot-seed dataset & seeder (fix 3 hex collisions, 30 fake hexes, double-counted ranges) | **M1** |
| `scrapers/cricket_scrapers/adapters/cricsheet_domestic.py` | Domestic match ingestion + `mdms`/`odms` deduplication | **M1** |
| `scrapers/cricket_scrapers/adapters/cricsheet_common.py`, `cricsheet_people.py`, `cricsheet_honors.py`, `cricsheet_intl.py`, `cricsheet_franchises.py`, `models.py` | Deep ball-by-ball `advanced_stats`, `caught and bowled` fix, `people.csv` cross-keys, `names.csv`/`venues.csv`, expanded finals honors | **M2** |
| `scrapers/cricket_scrapers/loader.py`, `resolver.py`, `cli.py`, `normalize.py` | Core loader, deterministic resolver integration, CLI orchestration | **M1** → **M2** → **M3** → **M4** (strictly sequential) |
| `scrapers/cricket_scrapers/adapters/wikidata_bulk.py`, `wikidata_origins.py`, `u19_world_cups.py`, `associate_nations.py` | Wikidata global registry (~45k pros), schools/clubs/honors, U19 refresh, Associates | **M3** |
| `scrapers/cricket_scrapers/adapters/wikipedia_infobox.py`, `wikipedia_caps.py` | Deterministic Wikimedia infobox enrichment, `player_career_totals`, official cap numbers | **M4** |
| `scrapers/tests/` | Python unit tests (`npm run test:scrapers`) | **M1–M4** (corresponding modules) |
| `scripts/audit-data-capture.py` | Live PostgreSQL integrity & coverage audit | **M1** (extended in **M2–M5**) |
| `src/lib/` (except `seed-players.ts`), `src/pages/`, `src/components/`, `src/layouts/`, `src/styles/`, `tests/web/`, `scripts/verify-release.mjs`, `package.json` | Astro 5 SSR site foundations, repository, UI, OG cards, sitemaps, CSV exports, TS unit tests, release verification | **M5** |
| `tests/e2e/`, `TEST_INFRA.md`, `TEST_READY.md` | Requirement-driven opaque-box E2E test suite (Tiers 1–4) | **E2E Testing Track** (Tier 5 additions in **M6**) |

---

## Feature Inventory

Every Survey feature (from Surveys 1, 2, 3) is assigned to a Milestone (0 unassigned):

| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F1 | Data Integrity Remediation (Seed Collisions & Double-Counting) | Fix 3 wrong-person hex collisions (`yashasvi-jaiswal`, `glenn-maxwell`, `meg-lanning`), 8 double-counted legends (remove overlapping multi-year pilot-seed stints), 30 split flagship rows (transfer clean slugs onto verified Cricsheet IDs; preserve `unverified-stub-cricketer`), purge 242 hyphenated range-season rows in `competition_seasons`, and fix `src/lib/seed-players.ts` + `scripts/seed-postgres.py`. | M1 | survey_1, survey_2 |
| F2 | Cricsheet Domestic Overlap Deduplication & Associate Competitions | Deduplicate `mdms_male`, `odms_male`, `odms_female` in `cricsheet_domestic.py` by Cricsheet match ID (eliminating 3,828 duplicate matches) and split the 523 unique matches into accurately named/typed competitions (ICC Intercontinental Cup/Shield, ICC WCL / CWC Challenge League, ACC Premier/Elite Cup, ICC Women's WC Qualifier). | M1 | survey_1 |
| F3 | Core Schema & Materialized View Expansion (`003_full_stats_and_archive.sql`) | Add `sources` (`wikipedia`, `cricketarchive_key`, `bcci_key`, `pulse_key`, `nvplay_key`), `player_career_totals` (dedicated career-aggregate table with `source_id`, `as_of_date`, `coverage_status` — separate from `player_seasons`), `venues`, `person_aliases`; expand `mv_player_career_summary` with `first_class_*`, `list_a_*`, `domestic_t20_*`, `total_matches/runs/wickets/dismissals`, `career_first_year/last_year`, `batting_hand`, `bowling_style`, `birth_city`, `birth_city_slug` (diacritic-safe), plus `mv_player_format_career`; add MV/leaderboard indexes and switch `refresh_cricket_materialized_views()` to `CONCURRENTLY`. | M1 | survey_1, survey_2, survey_3 |
| F4 | Deep Cricsheet Ball-by-Ball Stats, `caught and bowled` Fix, Register Cross-Keys & Expanded Honors | Refresh Cricsheet bundles; fix `caught and bowled` bowler-catch bug (`cricsheet_common.py`); persist `player_seasons.advanced_stats` JSONB (`balls_faced`, `not_outs`, `fours`, `sixes`, `ducks`, `dot_balls_faced`, `innings_bowled`, `balls_bowled`, `runs_conceded`, `maidens`, `four_wickets`, `ten_wickets`, `best_bowling`, `bowling_strike_rate`, `run_outs`, `player_of_match`, dismissal splits, The Hundred 5-ball sets); ingest `people.csv` cross-keys (`key_cricinfo_2/3`, `key_cricketarchive`, `key_pulse`, `key_bcci`, `key_nvplay`, `unique_name`), `names.csv`, `venues.csv`; expand `cricsheet_honors.py` to all franchise/domestic/ICC finals. | M2 | survey_1, survey_2 |
| F5 | Production Identity Resolution & Generalized Multi-Key Upsert | Wire `resolver.py` + `entity_resolution_queue` into generalized `loader.py:upsert_people` (`cricsheet -> wikidata -> cricinfo_key -> cricketarchive_key` priority cascade); route multi-QID collisions (`P2697=1059030`) & conflicting IDs to `entity_resolution_queue` with zero silent merges; fix abbreviated name expansion for already-linked Wikidata players (e.g. `SR Tendulkar`). | M3 | survey_1, survey_2 |
| F6 | Global Professional Cricketer Registry Expansion (Wikidata CC0) | Bulk-ingest ~26,000+ net-new ID-anchored global professional cricketers (`P2697` + `P2698`-only, Men's & Women's, 12 Full Members & 90+ Associates, keyed by `wikidata` QID `<name>-q<num>`) and enrich ALL existing 19k + new `persons` (removing `is_indexable = TRUE` filter) with `P21` gender, `P569` DOB, `P19`+`P131` birthplace/region, `P1532` + normalized `P27` cricket nationality (eliminating `'United Kingdom'` split & reducing `'Unknown'`), `P69` schools, expanded `P54` domestic/county/state/university/grade clubs, expanded `P166` honors, re-run U19 World Cups, and wire `associate_nations.py` into `cli.py`. | M3 | survey_1, survey_2 |
| F7 | Deterministic Wikimedia `{{Infobox cricketer}}` Enrichment | Build polite, SHA-256-cached `wikipedia_infobox.py` (CC-BY-SA `wikipedia` source, `httpx`, 50 pages/req `rvsection=0`, strictly QID → `enwiki` sitelink joined, balanced-brace wikitext parser) extracting & canonicalizing `batting_hand`, `bowling_style` (aligned with `archetypes.ts`), `role` (fixing 67.5% `all_rounder` skew alongside refined stint heuristics), `fullname`, `birth_date`, `birth_city`/`birth_region`, `gender`, cricket `country`, and `club1..N`+`year1..N` `roster_only` timelines. | M4 | survey_1, survey_2 |
| F8 | Verified Multi-Format Career Stats Archive & Official International Cap Numbers | Extract structured multi-format career summary tables (`Test`, `ODI`, `T20I`, `First-Class`, `List A`, `T20`) from `{{Infobox cricketer}}` into `player_career_totals` (with `source_id='wikipedia'`, `as_of_date`, covering pre-2001 legends, Afghanistan internationals, and non-Cricsheet domestic circuits without double-counting Cricsheet seasons); build `wikipedia_caps.py` parsing `List of [Country] [women] Test/ODI/T20I cricketers` (Men's & Women's, Full Members & Associates) via QIDs to populate `player_honors.cap_number` and pre-2003 international cap honors. | M4 | survey_1, survey_2 |
| F9 | Repository Data Integrity, Pagination & Performance Overhaul | Eliminate silent pilot-seed fallback on 0-row Postgres queries; expose `catches`, `stumpings`, `advanced_stats`, `cricinfo_key`, `cricbuzz_key`, `cricketarchive_key`, all 7 formats, and `player_career_totals` archive records; eliminate N+1 loops (`listSchoolsDirectory`, `getFeederRankings`, `listPathways`, `listU19Cohorts`, `listArchetypes`); standardize `PaginatedResult<T>` with true totals; fix all 6 correctness bugs (`getRelatedPlayers` prio order, diacritic-safe `getCityBySlug`, `teams/[slug]` `comp+season` selector, real U19 career summaries & `(gender, year)` cohorts, hyphen/space-tolerant `ARCHETYPE_DEFINITIONS`, dynamic 12 Full Members vs all true Associates). | M5 | survey_1, survey_2, survey_3 |
| F10 | Site Foundations UI, Profile Career Matrix, Scale UX, Coverage & SEO | Upgrade `players/[slug].astro` with **Career Summary by Format** table (all 7 formats: Mat, Inns, Runs, HS, Avg, SR, 100s/50s, Overs, Wkts, BAvg, Econ, 5w, Ct/St + Verified Career Archive panel with source/as-of badge), interactive/URL-backed **Format Filter Tabs**, advanced stats display, dynamic `pathwaySummary`, and fixed all-format totals across profile/OG PNG/`ComparisonBars`/`roles`; paginate `/players`, `/teams`, `/clubs`, `/schools`, `/cities`, `/nations/[code]`, `/competitions/[slug]`, `/honors/[slug]`, `/multi-format`, `/globetrotters`, `/roles/[slug]` with honest totals; add `/api/search.json?type=player` typeahead to `/compare`; un-cap/stream `/exports/players.csv` with all 7 formats + bios/IDs; dynamic nav/hero stats; distinct 4-status badges & per-season breakdown on `/coverage`; shard city/club sitemaps + update `robots.txt.ts`; extend `/leaderboards` with averages/100s/50s/5w/nation filters; add TS unit tests (`npm run test:web`) and upgrade `verify-release.mjs` (dual-mode live + seed). | M5 | survey_3 |
| F11 | Requirement-Driven Opaque-Box E2E Test Suite (Tiers 1–4) | Independent E2E Testing Track designing `TEST_INFRA.md`, test harness, and 4-tier opaque-box E2E tests (Feature Coverage, Boundary & Corner Cases, Cross-Feature Combinations, Real-World Application Scenarios) covering F1–F10, publishing `TEST_READY.md`. | E2E Track | Project Pattern |
| F12 | Final Milestone: 100% E2E Pass (Tiers 1–4) & Tier 5 Adversarial Hardening | Phase 1: Sequentially pass Tiers 1 → 2 → 3 → 4 E2E tests (100% green) + full regression checks (`audit-data-capture.py`, `test:scrapers`, `test:web`, `verify-release.mjs` live + seed). Phase 2: Inverted Tier 5 white-box adversarial Challenger → Worker → Reviewer loop until zero gaps remain. | M6 | Project Pattern |

---

## Milestones

| # | Name | Scope | Dependencies | Status | Sub-Orchestrator Conv ID |
|---|---|---|---|---|---|
| M1 | Schema, Materialized Views & Data Integrity Remediation | F1, F2, F3 (`003_full_stats_and_archive.sql`, seed collision & double-count cleanup, `mdms`/`odms` deduplication, concurrent MVs, upgraded `audit-data-capture.py`) | none | DONE (`23,541` exact 54-zip matches / 600 seasons, 0 collisions, 6 concurrent MVs, 32/32 tests, 49/49 dual-mode) | 54d45c281da28a0358c075b89625e01d |
| M2 | Deep Cricsheet Ball-by-Ball Stats, Register Keys & Honors | F4 (`caught and bowled` fix, `advanced_stats` JSONB, `people.csv` cross-keys, `names.csv`/`venues.csv`, expanded finals honors, live DB re-ingest) | M1 | DONE (`100,823/100,823` 20-key `advanced_stats`, `23,554` exact matches, `54,718` ext IDs, `7,920` aliases, `597` venues, `2,968` finals honors, `004` migration, 55/55 tests, 49/49 dual-mode) | 12351c741ae3184932d70b1713094572 |
| M3 | Global Cricketer Registry & Identity Resolution (Wikidata CC0) | F5, F6 (`resolver.py` in `loader.py`, `entity_resolution_queue`, ~26k net-new `P2697`/`P2698` global pros + full bio/school/club/honor/U19/Associate enrichment) | M2 | DONE (**5/5 PASS Iter 3**: `44,785` persons, `36,321` Wikidata QIDs, `120,312` ext IDs, `110` national team codes, `0` unmapped/collisions, `82` pending ERQ / `0` silent merges, `34,807` `enwiki` sitelinks, `96/96` tests, `0` audit violations, `49/49` dual-mode) | 174c53491c307c635a20377474640bb7 (`sub_orch_m3_gen3`) |
| M4 | Wikimedia Infobox Enrichment, Career Stats Archive & Official Caps | F7, F8 (`wikipedia_infobox.py` styles/roles/bios/clubs + `player_career_totals` archive + `wikipedia_caps.py` official cap numbers + full live harvest) | M3 | DONE (**5/5 PASS Iter 2**: `31,482` indexable, `20,491` `batting_hand`, `15,432` 12-value `bowling_style`, indexable `all_rounder` `22.4%`, `38,601` `player_career_totals` across `19,952` players, `11,361` numbered caps, `8,379` Wiki roster stints, `128/128` tests, `0` audit violations, `49/49` dual-mode) | d376ecabcbebadacd361b513d44eda2a (`sub_orch_m4`) |
| M5 | Web App Foundations, Repository Overhaul & Site Verification | F9, F10 (`repository.ts`, `types.ts`, `archetypes.ts`, `og.ts`, all core Astro pages/components, pagination, `/compare` typeahead, uncapped CSV, sitemaps, `test:web`, `verify-release.mjs`) | M4 | DONE (**5/5 PASS Iter 2**: `48/48` `test:web`, `0` check/build errors, `79/79` seed + `94/94` live `verify-release.mjs`, `128/128` `test:scrapers`, `0` audit violations, `0/110` nation parity mismatches, `31,482` uncapped CSV & `11` sitemap shards, strict opaque-box) | 45213a65331621063b12e220ba9674cc (`sub_orch_m5`) |
| E2E | E2E Testing Track (Opaque-Box Tiers 1–4) | F11 (`TEST_INFRA.md`, `tests/e2e/` runner + Tiers 1–4 test cases across all features, `TEST_READY.md`) | none (parallel) | DONE (`TEST_READY.md` published; E2E-1 + E2E-2 **5/5 PASS**: 12 pure ESM files, **136** unique tests [55 T1 + 55 T2 + 18 T3 + 8 T4 = 164 dual-mode execs], 15/15 `self-test.mjs`) | bccd49e15e1dc61bdb1881c5cb4107fb (`sub_orch_e2e_2_gen2`) |
| M6 | Final Milestone: E2E Pass (Tiers 1–4) & Tier 5 Hardening | F12 (Phase 1: 100% E2E Tiers 1–4 sequentially; Phase 2: Tier 5 white-box adversarial hardening) | M5, E2E (`TEST_READY.md`) | DONE (**UNANIMOUS 5/5 PASS Phase 1 + Phase 2 + Whole-Project Forensic Audit `CLEAN`**: `164/164` Tiers 1–4 E2E [`71` T1 + `63` T2 + `21` T3 + `9` T4], `21/21` Tier 5 Adversarial E2E, `15/15` `self-test.mjs`, `79/79` `test:web`, `155/155` `test:scrapers`, `80/80` seed + `95/95` live `verify-release.mjs`, `0 VIOLATIONS` `audit-data-capture.py` [Check `9.26`], `0` remaining actionable gaps across `22 -> 3 -> 2 -> 0` Tier 5 convergence) | e65bc8bef74d61a0849801b95bbf2c45 (`sub_orch_m6_t5`) |

---

## Clean Pause & Resume Checkpoint (`2026-12-07T07:36:00Z`)

Paused cleanly at user request with zero partial writes, zero unverified edits, zero running subagents, and zero active crons/background tasks.

### Completed & Unanimously Verified (5/5 PASS Gates)
1. **Milestone M1 — Schema, Materialized Views & Data Integrity Remediation**: **DONE (PASS 5/5, Iteration 2)**
   - Handoff: `.agents/teamwork/sub_orch_m1/handoff.md` | Gate: `.agents/teamwork/sub_orch_m1/GATE_STATUS.md`
   - Artifacts: `supabase/migrations/003_full_stats_and_archive.sql`, remediated `src/lib/seed-players.ts` & `scripts/seed-postgres.py`, deduplicated `cricsheet_domestic.py`, upgraded `scripts/audit-data-capture.py`, `scrapers/tests/test_domestic_dedup.py`, `test_seed_integrity.py`.
2. **Milestone M2 — Deep Cricsheet Ball-by-Ball Stats, Register Keys & Honors**: **DONE (PASS 5/5, Iteration 2)**
   - Handoff: `.agents/teamwork/sub_orch_m2/handoff.md` | Gate: `.agents/teamwork/sub_orch_m2/GATE_STATUS.md`
   - Artifacts: `supabase/migrations/004_expanded_honor_types.sql`, 20-key `advanced_stats` JSONB on `100,823/100,823` Cricsheet `full_stats` stints, `caught and bowled` fix, The Hundred 5-ball sets, exact `23,554 == 23,554` matches across 600 seasons, `persons=19,037`, `person_external_ids=54,718`, `person_aliases=7,920`, `venues=597`, `2,968` verified finals honors, majority-gender fix, `55/55` `npm run test:scrapers`, `0` violations on `audit-data-capture.py`, `49/49` `verify:release` (both pilot-seed & live Postgres).
3. **E2E Testing Track — `TEST_INFRA.md` + Milestone E2E-1 (Shared Harness + Tier 1 + Tier 2)**: **DONE (PASS 5/5, Iteration 5)**
   - Handoff: `.agents/teamwork/sub_orch_e2e_1/handoff.md` | Gate: `.agents/teamwork/sub_orch_e2e_1/GATE_STATUS.md`
   - Artifacts: `TEST_INFRA.md` + 10 pure Node 22 ESM `.mjs` files under `tests/e2e/` (`lib/db.mjs`, `lib/server.mjs`, `lib/http.mjs`, `lib/cli.mjs`, `lib/fixtures.mjs`, `lib/registry.mjs`, `run-e2e.mjs`, `self-test.mjs` [14/14 PASS], `tier1_features.mjs` [55 unique tests], `tier2_boundaries.mjs` [55 unique tests] = **110 unique Tier 1+2 tests**).

### Paused Cleanly (3/3 Explorers Saved — Ready to Resume Directly at Worker / Test Writer)
- **Milestone M3 (Wikidata CC0 Global Registry & Identity Resolution)**: Zero code/DB mutations made. All 3 Iteration 1 Explorer blueprints are saved on disk:
  - `.agents/teamwork/m3_iter1_exp1/handoff.md` (36.7 KB — Loader, Resolver, Collision Queue & Cache Hardening)
  - `.agents/teamwork/m3_iter1_exp2/handoff.md` (44.4 KB — Wikidata CC0 Bulk Registry Sweep, Nationality Normalization & `enwiki` Sitelinks)
  - `.agents/teamwork/m3_iter1_exp3/handoff.md` (41.2 KB — Expanded `P69`/`P54`/`P166`, U19 Refresh, `associate_nations.py` CLI & Audit Gates)
  - **Resume action**: Dispatch fresh `sub_orch_m3` passing these 3 completed Explorer handoffs directly to M3 Iteration 1 Worker (skipping duplicate Explorers).
- **E2E Testing Track — Milestone E2E-2 (Tiers 3–4 + Whole-Track Audit + `TEST_READY.md`)**: Zero code/test mutations made. All 3 Iteration 1 Explorer blueprints are saved on disk:
  - `.agents/teamwork/sub_orch_e2e_2/iter1/explorer_1/handoff.md` (47.3 KB)
  - `.agents/teamwork/sub_orch_e2e_2/iter1/explorer_2/handoff.md` (39.9 KB)
  - `.agents/teamwork/sub_orch_e2e_2/iter1/explorer_3/handoff.md` (33.4 KB)
  - **Resume action**: Dispatch fresh `sub_orch_e2e_2` passing these 3 completed Explorer handoffs directly to E2E-2 Iteration 1 Test Writer, run 5-agent Verification Wave + Whole-Track Audit, and publish `TEST_READY.md`.
- **Remaining Planned Milestones**: **M4** (Wikimedia Infobox Enrichment, Career Stats Archive & Official Caps) → **M5** (Web App Foundations, Repository Overhaul & Site Verification) → **M6** (Final Milestone: Phase 1 E2E Tiers 1–4 100% pass + Phase 2 Tier 5 Adversarial Hardening).

---

## Interface Contracts

### 1. Database Schema Contract (`supabase/migrations/003_full_stats_and_archive.sql`)
- **`sources` additions**: `'wikipedia'` (CC-BY-SA 4.0, `attribution_required = TRUE`), `'cricketarchive_key'`, `'bcci_key'`, `'pulse_key'`, `'nvplay_key'`.
- **`player_career_totals` table** (strictly separated from `player_seasons` to guarantee zero double-counting):
  - `id UUID PK`, `person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE`
  - `format TEXT NOT NULL CHECK (format IN ('test','odi','t20i','first_class','list_a','franchise_t20','domestic_t20','t20_all'))`
  - `matches INT NOT NULL DEFAULT 0`, `innings_batted INT`, `not_outs INT`, `runs INT`, `highest_score TEXT`, `batting_avg NUMERIC(7,2)`, `strike_rate NUMERIC(7,2)`, `hundreds INT`, `fifties INT`, `balls_bowled INT`, `overs_bowled NUMERIC(8,1)`, `runs_conceded INT`, `wickets INT`, `bowling_avg NUMERIC(7,2)`, `economy NUMERIC(6,2)`, `best_bowling TEXT`, `five_wickets INT`, `ten_wickets INT`, `catches INT`, `stumpings INT`
  - `coverage_status TEXT NOT NULL DEFAULT 'career_summary' CHECK (coverage_status IN ('career_summary','full_stats','partial'))`
  - `source_id TEXT NOT NULL REFERENCES sources(id)`, `source_url TEXT`, `as_of_date DATE`
  - `UNIQUE (person_id, format, source_id)`
- **`venues` & `person_aliases` tables**:
  - `venues(id UUID PK, slug UNIQUE, name, city, country, cricinfo_venue_id, source_id)`
  - `person_aliases(id UUID PK, person_id FK, alias_name, normalized_alias, source_id, UNIQUE(person_id, normalized_alias))`
- **`mv_player_career_summary` columns (expanded)**:
  - Retains all existing columns (`person_id`, `slug`, `full_name`, `nationality`, `national_team_codes`, `gender`, `role`, `is_all_format`, `test_matches`, `test_runs`, `test_wickets`, `odi_matches`, `odi_runs`, `odi_wickets`, `t20i_matches`, `t20i_runs`, `t20i_wickets`, `franchise_t20_matches`, `franchise_t20_runs`, `franchise_t20_wickets`, `total_stints`, `full_stats_stints`, `matchday_stints`, `evidence_tier`, `is_indexable`)
  - **Adds**: `first_class_matches`, `first_class_runs`, `first_class_wickets`, `list_a_matches`, `list_a_runs`, `list_a_wickets`, `domestic_t20_matches`, `domestic_t20_runs`, `domestic_t20_wickets`, `total_matches`, `total_runs`, `total_wickets`, `total_catches`, `total_stumpings`, `career_first_year`, `career_last_year`, `batting_hand`, `bowling_style`, `birth_city`, `birth_city_slug`, `has_career_archive BOOLEAN`
  - `is_indexable`: `TRUE` if `total_stints > 0 OR has_career_archive = TRUE` (keeping `unverified-stub-cricketer` with 0 stints and 0 archive rows non-indexable!)
  - Unique index on `(person_id)` + indexes on `(slug)`, `(is_indexable, total_matches DESC, slug ASC)`, `(gender)`, `(nationality)`, `GIN(national_team_codes)`, `(role)`, `(birth_city_slug)`.
- **`mv_player_format_career`**:
  - Grain: `(person_id, format)` aggregated from `player_seasons` (`matches`, `innings_batted`, `runs`, `highest_score`, `batting_avg`, `strike_rate`, `fifties`, `hundreds`, `overs_bowled`, `wickets`, `bowling_avg`, `economy`, `five_wickets`, `catches`, `stumpings`, `first_year`, `last_year`, `full_stats_seasons`, `total_seasons`). Unique index on `(person_id, format)`.
- **`refresh_cricket_materialized_views()`**: Uses `REFRESH MATERIALIZED VIEW CONCURRENTLY` for all MVs.

### 2. Python Scraper & Loader Contract (`scrapers/cricket_scrapers/`)
- `python -m cricket_scrapers.cli all --cache-dir <dir>` remains the canonical end-to-end refresh entrypoint (for `deploy/long-road-cricket-refresh.service`).
- Individual waves supported: `people`, `intl`, `franchises`, `domestic`, `honors`, `wikidata`, `wikidata-bulk`, `wikipedia-infobox`, `wikipedia-caps`, `u19`, `associates`, `enrich`, `all`.
- `PostgresLoader.upsert_people` matches via priority cascade `cricsheet -> wikidata -> cricinfo_key -> cricketarchive_key` and delegates conflicts/ambiguous matches to `resolver.py` → `entity_resolution_queue`.
- Canonical `bowling_style` strings emitted by scrapers (matching `src/lib/archetypes.ts` AND widened SQL filters): `Right-arm fast`, `Right-arm fast-medium`, `Right-arm medium-fast`, `Right-arm medium`, `Left-arm fast`, `Left-arm fast-medium`, `Left-arm medium`, `Right-arm offbreak`, `Legbreak`, `Legbreak googly`, `Slow left-arm orthodox`, `Left-arm wrist-spin`.
- `advanced_stats` JSONB keys on `player_seasons`: `balls_faced`, `not_outs`, `fours`, `sixes`, `ducks`, `dot_balls_faced`, `innings_bowled`, `balls_bowled`, `runs_conceded`, `maidens`, `four_wickets`, `ten_wickets`, `best_bowling`, `bowling_strike_rate`, `run_outs`, `player_of_match`, `dismissals`, `balls_per_over`.

### 3. Web Repository, API & UI Contracts (`src/lib/` & `src/pages/`)
- **`PlayerCareerSummary`** (`src/lib/types.ts`): adds `firstClassMatches/Runs/Wickets`, `listAMatches/Runs/Wickets`, `domesticT20Matches/Runs/Wickets`, `totalMatches/Runs/Wickets/Catches/Stumpings`, `careerFirstYear?`, `careerLastYear?`, `battingHand?`, `bowlingStyle?`, `birthCity?`, `hasCareerArchive?`.
- **`PlayerFormatCareerRow`** (`src/lib/types.ts`): per-format career row for `players/[slug].astro` Career Summary by Format table (`format`, `matches`, `inningsBatted`, `runs`, `highestScore`, `battingAvg`, `strikeRate`, `hundreds`, `fifties`, `oversBowled`, `wickets`, `bowlingAvg`, `economy`, `fiveWickets`, `catches`, `stumpings`, `firstYear`, `lastYear`, `fullStatsSeasons`, `totalSeasons`).
- **`PlayerCareerArchiveRow`** (`src/lib/types.ts`): verified career-level archive row from `player_career_totals` (`format`, `matches`, `inningsBatted`, `notOuts`, `runs`, `highestScore`, `battingAvg`, `strikeRate`, `hundreds`, `fifties`, `oversBowled`, `wickets`, `bowlingAvg`, `economy`, `bestBowling`, `fiveWickets`, `tenWickets`, `catches`, `stumpings`, `sourceId`, `sourceUrl`, `asOfDate`, `coverageStatus`).
- **`PaginatedResult<T>`**: `{ items: T[]; total: number; page: number; pageSize: number; totalPages: number }`.
- **Routes & Endpoints**:
  - `GET /healthz` → JSON `{ ok: true, backend: "postgres" | "seed", counts: { indexablePlayers, totalPlayers, competitions, competitionSeasons, teams, playerSeasons, ... } }`.
  - `GET /api/search.json?q=<term>&type=<all|player|competition|team|school|nation|city>&limit=<n>` → JSON search hits.
  - `GET /players/[slug]` → HTTP 200 for existing players (with `noindex` meta when `!isIndexable`), HTTP 404 for unknown slugs (never silent seed fallback in Postgres mode). Includes Career Summary by Format table, Format Filter Tabs (`?format=`), season-by-season matrix with full stat columns, and Career Archive section when present.
  - `GET /players?format=&gender=&role=&nation=&tier=&q=&sort=&page=` → paginated player directory across all 7 formats + `all_format` + `associate`.
  - `GET /teams/[slug]?comp=<competitionSlug>&season=<seasonLabel>` → disambiguated squad selector (backwards-compatible with `?season=`).
  - `GET /exports/players.csv` → uncapped/streamed CSV export of all indexable players with all 7 formats + bio/external IDs.
  - `GET /compare?a=<slug>&b=<slug>` → head-to-head comparison with typeahead picker backed by `/api/search.json?type=player`.
  - `GET /coverage` → live coverage ledger showing distinct `full_stats`, `matchday_sheets`, `roster_only`, `planned` counts per competition.

### 4. Verification Gates
- `npm run test:scrapers` (Python unit tests — all green)
- `npm run test:web` (Node/TS unit tests via `node --test` — all green)
- `DATABASE_URL=... python3 scripts/audit-data-capture.py` (0 integrity violations, 0 double-counting, 0 duplicate match IDs, coverage/enrichment metrics verified)
- `npm run build && npm run verify:release` (passes in BOTH pilot-seed mode AND live Postgres mode)
- `tests/e2e/` runner (defined in `TEST_INFRA.md` / `TEST_READY.md` — Tiers 1–4 100% pass in M6 Phase 1, Tier 5 0 remaining gaps in M6 Phase 2)

---

## Phase 2: Global Expansion, Hygiene & Scaling (`M7–M10`, Base `facc0d5` / `57,100` persons)

### Realistic Open/PD Ceiling Assessment
- **Baseline (`facc0d5`)**: `57,100` persons (`48,164` indexable, `50,430` men, `6,670` women, `5,145` Unknown nationality [9.01%], `186,390` `player_seasons`, `40,191` `player_career_totals`, `81,127` `person_aliases`, `0` audit violations). Doubling target: `~114,200`.
- **Empirical Ceiling Finding**: Pure open-licensed (`CC0`/`CC-BY`/`CC-BY-SA`) modern structured sources are ~98% exhausted (`Wikidata` `41,183/41,602`, `enwiki Infobox cricketer` `38,819` cached vs `31,380` transclusions, `Cricsheet` `23,661/23,661` matches). Major board archives carry explicit anti-extraction/copyright restrictions (excluded below without written permission). Permitted open + IA/Wikisource pre-1929 PD expansion yields **`~+2,500–5,500+`** clean net-new players (reaching `~59.5k–62.5k+`, after removing `~265` hygiene-defect rows). Unlocking larger historical volume (`+4,000–12,000+` initial-only PD players) requires **ACS courtesy outreach/approval** for pre-1929 *Cricket: A Weekly Record of the Game* (1882–1914) & *JLCA* (1872–1900) (`archive.acscricket.com`), and unlocking modern pools requires written board permissions (`BCCI`, `NZC`/`CricketArchive`, `Cricket Scotland`) or API keys (`Trove`, `Europeana`, `DPLA`).

### Phase 2 Feature Inventory (0 Unassigned)

| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F13 | `wikipedia_lists` & `internet_archive_pd` Data Hygiene Cleanup | Remove `205` exclusive non-cricket `wikipedia_lists` persons (`195` `F.C.` + `10` museum/people/Kent/British_Pakistanis), remove bogus `F.C.` `player_seasons` from `24` real cricketers (keeping those `24` persons), fix malformed team mappings (`australian-rules-footballers-and`, `IPL personnel changes`, `british-pakistanis`, `british-muslims`, `combined-services-united-kingdom`), remove `~59–61` verified non-person/press-blurb/OCR-typo/cross-DB-duplicate `internet_archive_pd` rows (spot-checking 6 remaining full-first, 6 `victoria-bc-cricket-club`, `C. D. Mclver`; keeping `Zug` & `Llewellyn`). Harden `wikipedia_lists.py` exclusions and `internet_archive_pd.py` (drop `page0009`, country-scope `victoria`/`london`, move `oxford`/`cambridge` out of stopwords, press-blurb stopwords, club format accuracy, `hOCR` `x_wconf >= 35` per-occurrence gate + edit-distance-1 collapse). | M7 | `exp_gap_modern`, `exp_gap_pd` |
| F14 | `007` Schema Plumbing, Audit Headroom & Web/Refresh Scalability | Add `supabase/migrations/007_expansion_hygiene_and_sources.sql` (new Cricsheet cross-key sources if stored, `GIN gin_trgm_ops` index on `mv_player_career_summary`, honest `'unknown'` role evaluation vs `persons.role CHECK`, `audit-data-capture.py` allowlists `416`/`1900` & headroom review for `542`/`1549`/`1942`, `loader.py`/`normalize.py` slug regex updates, `data-sources.astro` attributions). Fix `repository.ts` `LIMIT 6000` (`getTeamSeasonBreakdown`, MCC=`4,917`), `LIMIT 10000` (`getCompetitionSeason`, County Champ=`6,050`), and `fetchPlayersCsvBatch` (`Seq Scan` + `LATERAL` → set-based/tuple cursor). Document/evaluate weekly refresh coverage (`cli.py all`). | M7 | `exp_survey2_1`, `exp_gap_modern` |
| F15 | Open Modern / Wiki / Wikidata / Cricsheet / U19 Expansion | Ingest Cricsheet `people.csv` `+6` delta + `755` (`+1` `key_opta_2`) unused cross-keys (`key_bigbash`, `key_cricingif`, `key_cricketworld`, `key_cricheroes`, `key_opta`, `key_crichq`); clean Wikidata `P2697` no-P106 & cross-script-deduped `P106` non-en/mul deltas + `104` net-new `Infobox cricketer` QIDs + `10–15` Associate cat QIDs; add `pa` (and alias-only other notable wikis without noisy `newQ` dupes) to `wikipedia_multilingual.py`; lift `wikipedia_lists.py` `min_yr=1801` + unlinked non-T20I wikitables w/ year/team anchors + missed minor-county/BPL/regional cricket lists (preserving `KNOWN_MISLINKED_T20I_CAP_LINKS`!); extend `u19_world_cups.py` to `1998–2010` men's U19 WC squads (`roster_only`). | M8 | `exp_survey2_2`, `exp_gap_modern` |
| F16 | Pre-1929 Public Domain OCR Expansion (`internet_archive_pd` & `wikisource_pd`) | Re-parse 45 cached IA volumes with hardened `internet_archive_pd.py` (Patterns D/E/F + `hOCR` `x_wconf >= 35` + fuzzy collapse + `cities`-table exclusion + alias-aware homonym guard); expand `PUBLIC_DOMAIN_VOLUMES` with verified `<= 1928` books from `exp_gap_pd §1.5` (swap `sixtyyearsofcana00halluoft` → `cihm_05337` for `18.4 MB` hOCR; skip 5 dups & 7 excluded items incl. Gujarati `412709`/`249622`/`418616`/`317367` & copyrighted `460809`) + remaining verified pre-1929 books from `exp_survey2_3`'s `101–121` pool (title-page year `<= 1928` check!). Expand `wikisource_pd.py` beyond DNB (`DNB 1927`, `Indian Bio 1915`, `Thom's Irish Who's Who`, `Alumni Oxonienses`, `Australasian Bio`) with cricketer-role verification & middle-name matching. Strictly `roster_only`, `matches=0`, stat cols `NULL`. | M9 | `exp_survey2_3`, `exp_gap_pd` |
| F17 | Final Verification Gates, VPS Migration, Atomic Deploy & Victory Audit | Pass `audit-data-capture.py` (0 violations), `npm run test:scrapers`, `npm run test:web`, `npm run verify:release` (seed + Postgres), `node tests/e2e/run-e2e.mjs --tier all --mode both`. Apply `007_*.sql` explicitly on VPS Postgres, run `scripts/deploy-vps.sh` atomically preserving sibling services & `/etc/long-road-cricket/env`, verify origin at `http://127.0.0.1:3630` over SSH, document every explored/ingested/skipped source with licensing rationale, and pass independent Victory Audit. | M10 | `ORIGINAL_REQUEST.md` |

### Phase 2 Milestones Table

| # | Name | Scope | Dependencies | Status |
|---|---|---|---|---|
| M7 | Hygiene Cleanup, `007` Schema/Audit Plumbing & Web Scaling | F13, F14 | M6 (`facc0d5`) | **DONE (5/5 PASS Iter 4)**: `persons=56,800`, `indexable=47,852`, `unknown_role=5,221`, `all_rounder=39.4% tot / 43.4% classified`, `unknown_nat=5,145 (9.1%)`, `sources=26`, `player_seasons=184,923`, `190/190` `test:scrapers`, `81/81` `test:web`, `80/80` seed + `95/95` live `verify:release`, `164/164` `run-e2e.mjs`, `0 VIOLATIONS` audit |
| M8 | Open Modern, Wiki, Wikidata, Cricsheet & Pre-2012 U19 Expansion | F15 | M7 | **DONE (5/5 PASS Iter 6)**: `persons=56,894`, `indexable=47,973`, `women=6,672`, `player_seasons=183,783` (`wl=44,455`), `pre-1801=207`, `0` hijacks across `482` Track A + `1,176` Track B pages, `217/217` `test:scrapers`, `82/82` `test:web`, `80/80` seed + `95/95` live `verify:release`, `164/164` E2E, `21/21` Tier 5, `0 VIOLATIONS` default + `--check-raw-cache` |
| M9 | Pre-1929 Public Domain OCR Expansion (`IA` + `Wikisource`) | F16 | M7, M8 | **DONE (5/5 PASS Iter 2)**: `persons=57,347`, `indexable=48,426`, `women=6,672`, `player_seasons=184,236` (`ia=1,506`, `ws=2`), `cs=2,611`, `aliases=86,719`, `erq_pending=394`, `unknown_role=5,765`, `75/75` pre-1929 PD (`239200`/`233369` purged & banned), `229/229` `test:scrapers`, `82/82` `test:web`, `80/80`+`95/95` `verify:release`, `164/164` E2E, `21/21` Tier 5, `0 VIOLATIONS` default + `--check-raw-cache` |
| M10 | Full Verification Gates, VPS Migration & Atomic Deploy | F17 | M8, M9 | **DONE (5/5 PASS Iter 2 — `m10_iter2_auditor` Whole-Project Audit `CLEAN`)**: `f9aa7a3` (app release `2026-12-27-154926-57aea45` `755` + venv `cricket_scrapers_current.pth` `644 longroad:longroad`, `RELEASES_INITIAL_REFS=0`), PG `16.15===18.6` parity (`persons=57,347` [`50.22%` of `114,200` target], `indexable=48,426`, `women=6,672`, `unknown_nat=5,146 [8.97%]`, `player_seasons=184,236`, `player_career_totals=40,215`, `person_aliases=86,719`, `person_external_ids=133,724`, `erq_pending=394`, `sources=26`, `0 VIOLATIONS`), `SIBLING_SERVICES_DIFF=EMPTY`, `GA4_ENV=EXACT_MATCH`, timer `Wed 2026-12-30 06:00:00 UTC` |

### Blocked / Restricted / Skipped Sources (Do Not Bypass or Scrape Without Permission)
- **Explicit ToS / Copyright Prohibitions**: BCCI `bcci.tv` (`© BCCI`, bans systematic database retrieval), IPL/WPL (`© IPL/WPL`, BCCI-owned), SA20 (`3.1.6`, All Rights Reserved), Cricket Australia (`© 2026 CA`, bans copying), `archive.nzc.nz` (`Copyright © 2003-2026 CricketArchive` + NZC ToU §7.1), `archive.cricketscotland.com` (`Cricket Scotland © 2025 - All Rights Reserved`), `womenscrickethistory.org` (`© 2013-2026` WCA, 1934–2014).
- **Courtesy Outreach / Pending Permission**: `archive.acscricket.com` pre-1929 *Cricket: A Weekly Record of the Game* (1882–1914) & *JLCA* (1872–1900) — public PD works marked free to use, `robots.txt` allows `*` (blocks LLM training); contact `secretary@acscricket.com` / `webmaster@acscricket.com` before bulk 25k-page fetch; exclude modern `© ACS` PDFs.
- **Anti-Bot / Paywall / Key-Gated / Dead**: ESPNcricinfo (`403`), CricketArchive (`403`), Cricbuzz (`403`), CricHeroes (`403` CF), CricClubs (`403` CF), HowSTAT (`403` CF), PlayHQ (`403`), CSA (`403`), PCB (`403`), Play-Cricket API (`403` + token), Minor League Cricket (`403` CF), CricketWorld/CAN/CHK (`403` CF), Japan (`429`), Zimbabwe (timeout), MyCricket (SSL dead), Trove v3 (`401` key), Papers Past (Incapsula), LOC Chronicling America (`520`/timeout), HathiTrust `babel` (`403`), Gallica (`403`), Europeana (`401` key), NLW (`403`), BNA (`403`), Cambridge Digital Library (`403`), Google Books (`429`), DPLA (`403` key), Kaggle `exilour/cricinfo-cricketer` & `zeefuzooly/...` (unreliable/unknown license), `crickethistory.website/books/cricketers_handbook_1866/` (image-only), IA `page0009` (`emptyfiles`), IA DLI `412709`/`249622`/`418616`/`317367` (non-cricket/garbled Gujarati), `460809` (`1963+` copyrighted Arlott), `in.ernet.dli.2015.239200` (`1960` © Eyre & Spottiswoode / Alan Ross, misdated `1793` by DLI, OCR `i960`), `in.ernet.dli.2015.233369` (`1949` 5th imp. of `1948` 4th rev. ed. Altham & Swanton, misdated `1926` by DLI, OCR `I938/I947/I948/I949`), `dli.ernet.5689` (dup of `233369`), `dli.ernet.27900` (dup of `239200`), `india.history.resource.87471`, `memoriesetonand01lubbgoog`, `britcher-samuel_1800` (sentinel year `1800`).

### M10 Post-Release Notes & Deferred M11+ Backlog
- **`scripts/deploy-vps.sh` `0700 → 755` permissions fix**: Prior releases packaged `mktemp -d` (`0700`) directly via `tar -C "$STAGE_DIR" .`, causing Nginx (`www-data`) `13: Permission denied` (`HTTP 403`) on `/_astro/*.css`. M10 adds `chmod 755 "$STAGE_DIR"`, `chmod 755 "$REL_DIR"`, `chmod -R a+rX "$REL_DIR/dist/client"`, a 15-second `/healthz` readiness loop, and a `sudo -u www-data test -r` assertion on a CSS sample.
- **M10 Iter 2 VPS venv `.pth` fix (`m10_chal2`)**: The initial editable install left `__editable___cricket_scrapers_0_1_0_finder.py:9` hardcoded to `/srv/long-road-cricket/releases/initial/scrapers/cricket_scrapers` while `direct_url.json` recorded `current/scrapers` (masking `pip show`), which would run pre-M7/M8/M9 code on Wed `2026-12-30 06:00 UTC` and crash once `deploy-vps.sh` pruned `releases/initial`. Uninstalled the stale editable dist from `site-packages/`, installed an atomic symlink-preserving `cricket_scrapers_current.pth` (`/srv/long-road-cricket/current/scrapers`, `0644 longroad:longroad`; `pip show` continues to resolve `cricket-scrapers` from `current/scrapers/cricket_scrapers.egg-info`), and updated `scripts/deploy-vps.sh` to scope uninstall strictly to `importlib.metadata.distributions(path=[purelib])`, clean stale editable/finder/dist-info/`.pth` files, atomically maintain `cricket_scrapers_current.pth`, and run a post-swap runtime import/parser assertion as `longroad` from `/` without `PYTHONPATH`.
- **Weekly refresh scope (`long-road-cricket-refresh.timer`, Wed 06:00 UTC)**: `cli.py all --refresh` runs the 11 core waves only (`people`, `intl`, `franchises`, `domestic`, `honors`, `wikidata-bulk`, `venues-enrich`, `u19`, `associates`, `wikipedia-infobox`, `wikipedia-caps`). It does **not** run `wikidata`, `wikidata-delta`, `wikipedia-lists`, `wikipedia-prose`, `wikipedia-multilingual`, `erq-audit`, `public-domain-ocr`, or `wikisource-pd` (preserving M8/M9 data; those remain periodic/manual waves). Operational caveat: `cli.py:255` (`wikidata-bulk`) overwrites `wikidata_enwiki_sitelinks.json` with bulk-query sitelinks only, and `args.refresh` only forwards to the 5 Cricsheet adapters.
- **M10 freeze & VPS ownership note**: `scrapers/`, `scripts/audit-data-capture.py`, `supabase/migrations/`, `src/lib/`, `tests/`, `deploy/`, and the `6` dormant board rows in `sources` remain untouched at verified M7/M8/M9 state (`008_pre1801_mv_filter.sql:384` checks role `longroad`, so VPS PG `18.6` staging restore explicitly reassigns all `public` tables/views/MVs/non-extension functions to `longroad_cricket` + `ANALYZE`).
- **Deferred M11+ backlog (`0` live-DB blocking defects in M10)**:
  - `wikisource_pd.py`: counterfactual regexes (`_CLAUSE_SPLIT_RE` `re.I` on `W. G.`/`Dr.`, `_CLAUSE_BEFORE_BAD_RE` missing `never`/`not`/`might have played`/`captain` in `m.group(0)`, paren swallow, `", though his brother was"`).
  - `internet_archive_pd.py`: global `"LC"` (plus `"SE"`/`"GA"`/`"VT"`) dropping `L. C. Braund`/`Palairet`, US `"victoria ..., B. C."` suffix bypass, `collapse_dropped_middle_initials` dict-order dependence & same-volume distinct-club merge, `_ocr_skeleton` `l->i` before `im->un`, Pattern F `CC`/`FC` trailing digit, `default_year` labels on `spalding00..08`/`americancricketa00..01`.
  - `scripts/audit-data-capture.py`: `BTRIM(source_url) = ''`, stricter `britcher-samuel_1800` / percent-encoded / double-slash URL checks, Check `9.24c` standalone comment regex & wikitable pcell comment check.
  - Pre-existing data hygiene/backlog: `16` pre-M9 Wave-6 dropped-MI pairs (plus `I. Winrow`, `A. Gunn`/`M. Harris`), Wave-4 `wikipedia` death-year `>60y` rows (`1,873` rows, `171` pre-1929), `sanjeewa-silva-q7418532` (Wave-4 `New Zealand` / `plunket-shield`), `born_link_adv=8`, `4` conservatively unmerged T20I splits (`t20i_sym_split_adv=2`, `t20i_active_span_adv=2`), `78` zero-stint non-indexable `wikipedia_lists`-only stubs, and `pune-warriors-india` (`45` `wl` `ranji-trophy` rows vs `pune-warriors` `74` `cricsheet` `ipl` rows).
