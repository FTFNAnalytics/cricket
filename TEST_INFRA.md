# E2E Test Infrastructure & Specification — The Long Road: Cricket

**Track**: E2E Testing Track (Feature F11)  
**Repository**: `/home/antigravity/FTFNAnalytics/cricket`  
**Authoritative Requirements**:
- `/home/antigravity/FTFNAnalytics/cricket/.agents/teamwork/ORIGINAL_REQUEST.md`
- `/home/antigravity/FTFNAnalytics/cricket/PROJECT.md`

---

## 1. Test Philosophy

1. **Requirement-Driven & Opaque-Box**: Every test in `tests/e2e/` is derived directly from `ORIGINAL_REQUEST.md` and `PROJECT.md § Feature Inventory` (F1–F10) and `§ Interface Contracts`. Tests interact with the system strictly through external public interfaces:
   - **HTTP(S) Surface**: Requests to the built Astro 5 standalone SSR server (`node ./dist/server/entry.mjs`) across HTML pages, JSON APIs (`/healthz`, `/api/search.json`), CSV exports (`/exports/players.csv`, `/exports/pathways.csv`), dynamic 1200×630 OG PNG endpoints, XML sitemaps, and `robots.txt` — exercised in **both** Live PostgreSQL mode (`DATABASE_URL` set) and Pilot-Seed fallback mode (`DATABASE_URL` unset).
   - **Read-Only Database Invariants**: Direct SQL verification against PostgreSQL 16 (`longroad_cricket`) strictly under `default_transaction_read_only=on` (`options: '-c default_transaction_read_only=on'`), verified at connection startup (`current_setting('transaction_read_only') === 'on'`).
   - **Non-Mutating CLI Verification Gates**: Invocations of `PGOPTIONS='-c default_transaction_read_only=on' python3 scripts/audit-data-capture.py`, `npm run test:scrapers`, and `npm run test:web`.
2. **Zero White-Box Coupling**: `tests/e2e/` NEVER imports from `src/` or `scrapers/` internals. It verifies observable outputs, schemas, HTTP status codes, headers, HTML/JSON/XML/CSV/PNG payloads, and database invariants.
3. **Parallel-Track Honesty (Zero Weakened Assertions)**: Because the E2E Testing Track runs in parallel with Implementation Milestones M1–M5, tests assert the **full target requirements** defined in `PROJECT.md`. Unimplemented M1–M5 features MUST fail honestly with crisp diagnostics rather than being skipped, mocked, or weakened to pass early.
4. **Zero Fabrication & Strict Non-Brittleness**:
   - Tests NEVER hardcode exact transient database row counts that grow across refreshes (e.g., `persons === 45123`). Instead, tests assert requirement-anchored lower-bound floors (`>= 35,000` global players, `>= 100` distinct nations, `>= 5,000` batting/bowling styles), exact mathematical & cross-surface parity (`/healthz` == `/players` total == `/exports/players.csv` rows == sitemap player URL count; `mv_player_career_summary` == `SUM(player_seasons)` with zero `player_career_totals` double-counting), and stable domain entities (canonical slugs + verified Cricsheet 8-char hex / Cricinfo / Wikidata external IDs + dynamic `/api/search.json` discovery).
5. **Strict Isolation & Resource Safety**:
   - **Write ownership**: Only `tests/e2e/`, `TEST_INFRA.md`, and `TEST_READY.md`. Zero edits to `src/`, `scrapers/`, `supabase/`, `scripts/`, `package.json`, or PostgreSQL data.
   - **Port isolation**: Default SSR port is `E2E_PORT` (default `4730`; live mode binds `E2E_PORT`, seed mode binds `E2E_PORT + 1` in `--mode both`), never colliding with `verify-release.mjs` (`4630`) or dev (`3630`).
   - **Clean teardown**: Managed child processes are terminated cleanly (`SIGTERM` → `SIGKILL` fallback) and `pg.Pool` connections closed in `finally` blocks even on test failure or `SIGINT`.

---

## 2. Feature Inventory Mapped to `ORIGINAL_REQUEST.md` & `PROJECT.md`

Every requirement across `F1–F10` is explicitly covered by **>= 5 Tier 1 tests**, **>= 5 Tier 2 boundary tests**, plus cross-feature Tier 3 combinations and Tier 4 real-world journeys:

| ID | Feature Area (`PROJECT.md`) | Primary Verification Channels | Target Requirement Contract |
|---|---|---|---|
| **F1** | Data Integrity Remediation (Seed Collisions, Double-Counting & Range Seasons) | Read-only SQL + HTTP `/players/[slug]` + Seed Mode | 3 wrong-person hex collisions fixed (`yashasvi-jaiswal`, `glenn-maxwell`, `meg-lanning`); 8 double-counted legends cleaned (`virat-kohli`, `rohit-sharma`, `jasprit-bumrah`, `pat-cummins`, `joe-root`, `kane-williamson`, `babar-azam`, `rashid-khan`); 30 split flagship rows unified on real Cricsheet hexes; 0 hyphenated multi-year range seasons (`matches_tracked=0`) in live DB; `unverified-stub-cricketer` preserved (`is_indexable=FALSE`); zero negative stats. |
| **F2** | Cricsheet Domestic Overlap Deduplication & Associate Competitions | Read-only SQL + HTTP `/competitions`, `/competitions/[slug]` | `mdms_male`, `odms_male`, `odms_female` deduplicated by Cricsheet match ID (eliminating ~3,828 duplicate matches); zero duplicate `(season, team, matches, runs, wickets)` between named domestic leagues (County Championship, One-Day Cup, Sheffield Shield) and tour/overlap competitions; unique Associate/ICC competitions accurately split (Intercontinental Cup, WCL / CWC Challenge League, ACC Premier/Elite Cup, Women's WC Qualifier); all 7 formats represented. |
| **F3** | Core Schema & Materialized View Expansion (`003_full_stats_and_archive.sql`) | Read-only SQL (`information_schema`, `pg_matviews`, `pg_proc`, MVs) | New `sources` (`wikipedia` with `attribution_required=TRUE`, `cricketarchive_key`, `bcci_key`, `pulse_key`, `nvplay_key`); new tables `player_career_totals`, `venues`, `person_aliases`; expanded `mv_player_career_summary` (all 7 formats + totals + bio/style + `birth_city_slug` + `has_career_archive`); new `mv_player_format_career`; `refresh_cricket_materialized_views()` uses `CONCURRENTLY`; 100% MV-to-`player_seasons` parity. |
| **F4** | Deep Cricsheet Ball-by-Ball Stats, `caught and bowled` Fix, Register Cross-Keys & Expanded Honors | Read-only SQL + HTTP `/players/[slug]`, `/honors/[slug]` + CLI `test:scrapers` | `player_seasons.advanced_stats` JSONB populated across `full_stats` stints (`balls_faced`, `not_outs`, `fours`, `sixes`, `ducks`, `dot_balls_faced`, `innings_bowled`, `balls_bowled`, `runs_conceded`, `maidens`, `four_wickets`, `ten_wickets`, `best_bowling`, `bowling_strike_rate`, `run_outs`, `player_of_match`, `dismissals`, `balls_per_over`); The Hundred 5-ball sets; `caught and bowled` bowler catches fixed; `people.csv` cross-keys (`cricketarchive_key`, etc.), `person_aliases`, `venues` populated; expanded finals honors. |
| **F5** | Production Identity Resolution & Generalized Multi-Key Upsert | Read-only SQL + HTTP `/api/search.json`, `/players/[slug]` | Deterministic 4-step identity cascade (`cricsheet` -> `wikidata` -> `cricinfo_key` -> `cricketarchive_key`); zero duplicate `(source_id, external_id)` and zero persons holding >1 `cricsheet` hex; homonym clusters preserved (`Imran Khan >= 6`, `Muhammad Irfan >= 6`, `Rashid Khan >= 5`, `Rohit Sharma >= 4`, `Amit Mishra >= 3`, `Wasim Akram >= 2`); multi-QID collisions (`P2697=1059030`) routed to `entity_resolution_queue` (`status='pending'`); abbreviated Wikidata-linked names expanded (e.g., `SR Tendulkar` -> `Sachin Tendulkar`). |
| **F6** | Global Professional Cricketer Registry Expansion (Wikidata CC0) | Read-only SQL + HTTP `/players`, `/nations`, `/associates`, `/womens-cricket`, `/schools`, `/world-cup/u19` | Global registry expanded (`persons >= 35,000`); Women's cricket (`>= 4,000` women); 12 ICC Full Members + 90+ Associate Nations (`distinct_nations >= 100`); `'United Kingdom'` nationality eliminated (`= 0`) & `'Unknown'` reduced; expanded DOB, birthplace, origin schools (`> 1,786`), origin clubs (`> 220`), honors, and Men's + Women's U19 World Cup cohorts. |
| **F7** | Deterministic Wikimedia `{{Infobox cricketer}}` Enrichment | Read-only SQL + HTTP `/players/[slug]`, `/roles/[slug]`, `/data-sources` | Substantial `batting_hand` (`>= 5,000`) and canonical `bowling_style` (`>= 5,000`) coverage aligned with `ARCHETYPE_DEFINITIONS`; `all_rounder` skew reduced well below 67.5% baseline (`< 50%`); `roster_only` club timelines never fabricate runs/wickets; Wikimedia CC-BY-SA attribution present in `sources` and `/data-sources`. |
| **F8** | Verified Multi-Format Career Stats Archive & Official International Cap Numbers | Read-only SQL + HTTP `/players/[slug]`, `/honors/test-caps`, `/honors/odi-caps`, `/honors/t20i-caps` | `player_career_totals` populated (`>= 5,000` rows, `source_id='wikipedia'`, `as_of_date IS NOT NULL`, `coverage_status='career_summary'`); strictly separated from `player_seasons` (zero double-counting into `mv_player_career_summary.total_matches`); pre-2001 legends (`Don Bradman`, `Sachin Tendulkar`, `Shane Warne`, `Wasim Akram`, `Brian Lara`, `Muttiah Muralitharan`, pre-Cricsheet legends like `Viv Richards`) indexable with verified career archive; official `player_honors.cap_number` populated (`>= 1,000`) across Men's & Women's Test/ODI/T20I. |
| **F9** | Repository Data Integrity, Pagination & Performance Overhaul | HTTP Live + Seed Modes + CLI `audit-data-capture.py`, `test:web` | Zero silent pilot-seed fallback on 0-row/unknown Postgres queries (strict HTTP 404s, 0-item search/filter results, 404 out-of-range sitemap shards); `catches`, `stumpings`, `advanced_stats`, `cricinfo_key`/`cricketarchive_key`, all 7 formats & `player_career_totals` exposed; diacritic-safe `/cities/[slug]`; `/teams/[slug]?comp=<slug>&season=<label>` disambiguation; real U19 `(gender, year)` cohorts & career totals; hyphen/space-tolerant style archetypes; dynamic 12 Full Members vs true Associates (excluding AFG/IRE from Associates); standardized pagination. |
| **F10** | Site Foundations UI, Profile Career Matrix, Scale UX, Coverage & SEO | HTTP Live + Seed Modes (HTML, JSON, CSV, XML, PNG, `robots.txt`) | `/players/[slug]` renders Career Summary by Format (all 7 formats), `?format=` filter tabs, Career Archive panel with source/as-of badge, `advanced_stats`, and all-7-format totals (matching OG PNG); paginated directories (`/players`, `/teams`, `/clubs`, `/schools`, `/cities`, `/nations/[code]`, `/competitions/[slug]`, `/honors/[slug]`, `/multi-format`, `/globetrotters`, `/roles/[slug]`); `/compare?a=&b=` + `/api/search.json?type=player&limit=` typeahead; uncapped `/exports/players.csv` (all indexable players, 7 formats, bio/IDs); `/coverage` with 4 distinct status badges & per-season breakdown; sharded sitemaps + updated `robots.txt`; `/leaderboards` extended metrics & nation filter; `/healthz` `{ ok, backend, counts }` contract; dual-mode live & seed parity. |

---

## 3. Test Architecture (`tests/e2e/`)

Zero external npm packages added — pure Node.js 22 ESM (`.mjs`) using Node built-ins (`node:assert/strict`, `node:child_process`, `node:fs`, `node:net`, `node:path`, `fetch`) plus the already-installed `pg` client (`pg@^8.13.1`).

```
tests/e2e/
├── run-e2e.mjs                 # Unified CLI runner (--tier 1|2|3|4|all, --mode live|seed|both, --port, --filter, --json, --list)
├── self-test.mjs               # Harness self-test (verifies CLI parsing, read-only DB rejection SQLSTATE 25006, HTTP/CSV/XML/PNG parsers, port isolation, structured reporter)
├── lib/
│   ├── server.mjs              # Isolated Astro 5 SSR lifecycle manager (live Postgres mode + seed mode with DATABASE_URL unset, healthz polling, guaranteed SIGTERM/SIGKILL cleanup)
│   ├── db.mjs                  # Strictly read-only pg.Pool wrapper (options: '-c default_transaction_read_only=on' + startup transaction_read_only='on' assertion)
│   ├── http.mjs                # Opaque-box HTTP clients & parsers: getHtml (title/canonical/robots/og:image/JSON-LD), getJson, getXml (well-formedness + <loc> extraction), getCsv (RFC-4180 + # comments), getPng (signature + IHDR 1200x630)
│   ├── cli.mjs                 # Non-mutating subprocess runner (PGOPTIONS='-c default_transaction_read_only=on' for audit-data-capture.py, npm run test:scrapers, npm run test:web)
│   ├── fixtures.mjs            # Canonical stable domain fixtures (verified Cricsheet hexes, clean slugs, homonym clusters, Associate/domestic/historical anchors, dynamic /api/search.json resolver helper)
│   └── registry.mjs            # Deterministic test registry, metadata validator (id/tier/feature/modes), execution engine, structured JSON & tabular terminal reporter
├── tier1_features.mjs          # Tier 1 — Feature Coverage (>= 50 tests: >= 5 per F1–F10)
├── tier2_boundaries.mjs        # Tier 2 — Boundary & Corner Cases (>= 50 tests: >= 5 per F1–F10)
├── tier3_combinations.mjs      # Tier 3 — Cross-Feature Combinations (>= 15 pairwise tests)
└── tier4_scenarios.mjs         # Tier 4 — Real-World Application Scenarios (>= 8 multi-step end-user journeys)
```

### 3.1 Runner CLI Specification (`tests/e2e/run-e2e.mjs`)
- `node tests/e2e/run-e2e.mjs --tier <1|2|3|4|all> --mode <live|seed|both> [--port <n>] [--database-url <uri>] [--filter <regex>] [--json <path>] [--list]`
- **Default port**: `Number(process.env.E2E_PORT || 4730)` (`live` binds `port`; `seed` binds `port + 1` in `--mode both`, or `port` in `--mode seed`).
- **Precondition checks**: Fails fast with exit code `2` if `dist/server/entry.mjs` is missing (telling caller to run `npm run build`) or if CLI flags are invalid.
- **Mode scoping**: Each test declares `modes: ['live']`, `['seed']`, or `['live', 'seed']`.
  - Live-only tests (SQL invariants, global scale, live homonym clusters, `audit-data-capture.py`) execute only when live mode is active.
  - Dual-mode tests execute against live mode when `--mode live` or `--mode both`, and against seed mode when `--mode seed` or `--mode both` (with mode-aware context `ctx.mode` and `ctx.baseUrl`).
  - Excluded tests (due to `--mode` or `--filter`) are NOT counted as passed.
- **Exit codes**: `0` = all executed tests passed (and `> 0` executed); `1` = one or more test failures; `2` = invalid CLI usage or missing build/infrastructure precondition.

### 3.2 Contract Notes & Backwards-Compatibility Guardrails
- **`/healthz`**: Target M5 contract (`PROJECT.md:142`) requires `{ ok: true, backend: "postgres" | "seed", counts: { indexablePlayers, totalPlayers, competitions, competitionSeasons, teams, playerSeasons, ... } }`. (Seed backend may be `"seed"` or `"pilot-seed"`, while `counts` MUST be present with positive integer metrics matching DB/seed totals.)
- **`/compare`**: Target M5 contract (`PROJECT.md:148`) specifies `GET /compare?a=<slug>&b=<slug>` with typeahead backed by `/api/search.json?type=player`. Tier 1/3 verify `?a=&b=` and typeahead; Tier 2 additionally checks backwards-compatibility with legacy `?p1=&p2=` links.
- **`/players/[slug]`**: Must render HTTP 200 for existing players, HTTP 404 for unknown slugs in live Postgres mode (zero silent seed fallback), `noindex` meta for `unverified-stub-cricketer`, Career Summary by Format (all 7 formats), `?format=` filter tabs, Career Archive panel (when `has_career_archive = TRUE`) with source + `as_of_date`, and zero `NaN`/`Infinity` strings.

---

## 4. Tier 4 Real-World Application Scenarios (>= 8 End-User Workloads)

| # | Scenario ID | User Persona & End-to-End Multi-Step Journey |
|---|---|---|
| 1 | `T4-01` | **Test Cricket Historian — Pre-2001 Legends & Archive Boundary**: Searches for `Don Bradman` and `Sachin Tendulkar` via `/api/search.json?type=player`, loads profiles, verifies Bradman is indexable via Career Archive (`99.94` avg, `wikipedia` attribution + `as_of_date`, 0 fabricated Cricsheet seasons), verifies Tendulkar's expanded full name + Career Archive (`200` Tests / `463` ODIs) + official Test cap #187 strictly separated from post-2002 Cricsheet ball-by-ball seasons, and compares Tendulkar vs `virat-kohli` on `/compare` + `/compare/og.png`. |
| 2 | `T4-02` | **Women's Cricket Analyst — Multi-Format Global Discovery**: Navigates `/womens-cricket` hub → filters `/players?gender=women&format=all_format` → loads `ellyse-perry` and `smriti-mandhana` profiles → toggles `?format=t20i` & `?format=franchise_t20` tabs → checks `/leaderboards?gender=women&format=odi&metric=runs` → verifies Women's U19 cohort (`2023`/`2025`) separation and `/players/ellyse-perry/og.png`. |
| 3 | `T4-03` | **Associate Cricket Scout — Emerging Nations Pathway**: Explores `/associates` (verifying 12 Full Members including AFG/IRE are NOT listed as Associates) → opens `/nations/nep`, `/nations/usa`, and Thailand/Scotland women (`/api/search.json` → `Chanida Sutthiruang`, `Sarah Bryce`, `Saurabh Netravalkar`) → follows competition links (`icc-associate-t20i-and-cwc-league-2`, `womens-associate-t20i`) → verifies `/nations/nep/og.png` and player presence in `/exports/players.csv`. |
| 4 | `T4-04` | **County / Domestic Scout — Pure Domestic Grinders**: Filters `/players?format=first_class` → discovers pure domestic-only batter (`Sam Northeast`) and seamer (`Jamie Porter` or `Chris Rushworth`) via `/api/search.json?type=player` → verifies non-zero all-7-format career totals on profile header, Career Summary by Format (`First-Class`, `List A`, `Domestic T20`), `/players/[slug]/og.png` rendering, absence of `'United Kingdom'` nationality, and `/teams/yorkshire?comp=county-championship&season=...` vs `vitality-t20-blast` squad disambiguation. |
| 5 | `T4-05` | **Talent Pathway Researcher — U19 World Cup to Senior International**: Opens `/pathways` & `/pathways/u19-world-cup-to-test` → downloads `/exports/pathways.csv` → inspects `/world-cup/u19` & `/world-cup/u19/2008` + `/world-cup/u19/2018` (verifying real non-fabricated career totals & `distinctT20Leagues` > 1 for graduates) → follows graduate profiles (`virat-kohli`, `kane-williamson`, `shubman-gill`) → opens origin school/club pages (`/schools`, `/clubs/penrith-cricket-club`, `/feeder-rankings`). |
| 6 | `T4-06` | **Franchise T20 Recruitment Director — Globetrotters & Tactical Archetypes**: Opens `/globetrotters` (paginated, players with 3+ T20 leagues) → checks `/roles` & `/roles/wrist-and-leg-spinners`, `/roles/express-pace-bowlers`, `/roles/true-dual-threat-all-rounders` → loads `rashid-khan` profile & `?format=franchise_t20` tab → compares `rashid-khan` vs `andre-russell` on `/compare?a=rashid-khan&b=andre-russell` → verifies `/compare/og.png` and `/competitions/indian-premier-league/2024` season scorecard. |
| 7 | `T4-07` | **Data Journalist — Bulk CSV, Sitemap & API Analytics Pipeline**: Queries `/healthz` for authoritative live counts → downloads uncapped `/exports/players.csv` (verifying row count == `counts.indexablePlayers`, > 10,000 rows, all 7 format columns + bio/IDs, Cricsheet CC-BY comment, `unverified-stub-cricketer` excluded) → crawls `/robots.txt` → `/sitemap-index.xml` → all child player/league/club/city sitemaps (verifying XML well-formedness & player URL count parity) → cross-checks live DB `mv_player_career_summary`. |
| 8 | `T4-08` | **Data Integrity Auditor — Coverage Transparency, Homonyms & Dual-Mode Verification**: Inspects `/coverage` (verifying 4 distinct status buckets `full_stats`, `matchday_sheets`, `roster_only`, `planned` matching DB `competition_seasons`) & `/methodology` & `/data-sources` (including Wikimedia CC-BY-SA) → searches homonyms (`Imran Khan`, `Rashid Khan`, `Rohit Sharma`) via `/api/search.json?type=player` and opens multiple distinct profiles confirming distinct external IDs → runs read-only `scripts/audit-data-capture.py` → verifies pilot-seed mode (`DATABASE_URL` unset) independently passes core site & stub `noindex` contracts. |

---

## 5. Coverage Thresholds & Quality Bar

| Tier | Scope | Minimum Required | Target in `tests/e2e/` |
|---|---|---:|---:|
| **Tier 1** | Isolated Feature Coverage (`F1–F10`, >= 5 per feature) | >= 50 | **55** (5–6 per feature F1–F10) |
| **Tier 2** | Boundary & Corner Cases (`F1–F10`, >= 5 per feature) | >= 50 | **55** (5–6 per feature F1–F10) |
| **Tier 3** | Cross-Feature Pairwise Combinations | >= 15 | **18** |
| **Tier 4** | Real-World End-User Application Scenarios | >= 8 | **8** |
| **Total** | **Full 4-Tier Opaque-Box E2E Suite** | **>= 123** | **136** |

### Verification Gate for Publishing `TEST_READY.md`
`TEST_READY.md` may ONLY be published after ALL of the following pass:
1. `node tests/e2e/self-test.mjs` passes 100% (proving harness CLI, read-only DB SQLSTATE `25006` enforcement, parsers, port isolation, and clean process teardown).
2. `node tests/e2e/run-e2e.mjs --list` confirms >= 123 unique, non-duplicate tests meeting every per-tier and per-feature threshold.
3. Smoke execution of `node tests/e2e/run-e2e.mjs --tier all --mode both` completes cleanly with structured pass/fail reporting, zero uncaught harness crashes, zero orphan processes, and honest failures on unimplemented M1–M5 requirements.
4. Independent Verification Wave across ALL of `tests/e2e/` and `TEST_INFRA.md`: **2 Reviewers = APPROVE**, **2 Challengers = CONFIRMED**, **1 Forensic Auditor = CLEAN** (zero tautological/weakened tests, zero working-tree violations outside exclusive ownership, 100% read-only DB enforcement).
