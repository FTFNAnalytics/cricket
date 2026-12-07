# E2E Test Suite Ready — The Long Road: Cricket (`TEST_READY.md`)

**Status**: **READY FOR FINAL MILESTONE M6** (Unanimous 5/5 Whole-Track Verification Gate PASSED)  
**Track**: E2E Testing Track (Feature F11 — Milestones E2E-1 & E2E-2)  
**Repository**: `/home/antigravity/FTFNAnalytics/cricket`  
**Authoritative Spec**: [`TEST_INFRA.md`](file:///home/antigravity/FTFNAnalytics/cricket/TEST_INFRA.md) | [`PROJECT.md`](file:///home/antigravity/FTFNAnalytics/cricket/PROJECT.md)

---

## 1. Test Runner Commands

Ensure the Astro 5 standalone SSR bundle (`dist/server/entry.mjs`) is built (`npm run build`) and PostgreSQL 16 (`longroad_cricket`) is reachable before running the suite.

### Primary Unified E2E Runner
```bash
# Run all 4 tiers across both Live PostgreSQL and Pilot-Seed fallback modes
node tests/e2e/run-e2e.mjs --tier all --mode both

# Sequential M6 Phase 1 tier execution (recommended per PROJECT.md F12)
node tests/e2e/run-e2e.mjs --tier 1 --mode both
node tests/e2e/run-e2e.mjs --tier 2 --mode both
node tests/e2e/run-e2e.mjs --tier 3 --mode both
node tests/e2e/run-e2e.mjs --tier 4 --mode both

# Inspect complete test inventory (136 unique tests) or emit JSON report
node tests/e2e/run-e2e.mjs --list
node tests/e2e/run-e2e.mjs --tier all --mode both --port 4730 --json /tmp/e2e-report.json

# Run filtered tests or single mode (live | seed)
node tests/e2e/run-e2e.mjs --tier 4 --mode live --filter '^T4-01$'
```

### Harness Self-Test Gate (`15/15 PASS`)
```bash
E2E_SELF_TEST_PORT=4736 node tests/e2e/self-test.mjs
```

### Key CLI Flags & Isolation Guarantees
- `--tier <1|2|3|4|all>`, `--mode <live|seed|both>`, `--port <n>` (default `E2E_PORT || 4730`; live binds `port`, seed binds `port + 1` in `--mode both`), `--database-url <uri>`, `--filter <regex>`, `--json <path>`, `--list`, `--help`.
- **Exit codes**: `0` = all executed tests passed (`> 0` executed); `1` = one or more test failures; `2` = invalid CLI usage, missing build (`dist/server/entry.mjs`), or missing/invalid/tier-mismatched tier module (`E2E_MISSING_TIER`, `E2E_INVALID_TIER_MODULE`, `E2E_TIER_MISMATCH`).
- **Strictly Opaque-Box & Read-Only**: Zero imports from `src/` or `scrapers/`, zero external npm packages added (pure Node.js 22 ESM `.mjs` + existing `pg`), 100% read-only PostgreSQL (`options: '-c default_transaction_read_only=on -c standard_conforming_strings=on'`, startup verification, lexical SQL guard, and `PGOPTIONS='-c default_transaction_read_only=on'` for CLI checks), and guaranteed `SIGTERM -> SIGKILL` server cleanup with zero orphan processes.

---

## 2. Coverage Summary Across Tiers 1–4

| Tier | Module | Minimum Required (`TEST_INFRA.md`) | Implemented (Unique) | Mode Breakdown | Dual-Mode Executions (`--mode both`) |
|---|---|---:|---:|---|---:|
| **Tier 1** | [`tests/e2e/tier1_features.mjs`](file:///home/antigravity/FTFNAnalytics/cricket/tests/e2e/tier1_features.mjs) | `>= 50` (`>= 5` / F1–F10) | **55** | 39 live-only, 16 dual | 71 |
| **Tier 2** | [`tests/e2e/tier2_boundaries.mjs`](file:///home/antigravity/FTFNAnalytics/cricket/tests/e2e/tier2_boundaries.mjs) | `>= 50` (`>= 5` / F1–F10) | **55** | 46 live-only, 1 seed-only, 8 dual | 63 |
| **Tier 3** | [`tests/e2e/tier3_combinations.mjs`](file:///home/antigravity/FTFNAnalytics/cricket/tests/e2e/tier3_combinations.mjs) | `>= 15` | **18** | 15 live-only, 3 dual (`T3-04`, `T3-07`, `T3-18`) | 21 |
| **Tier 4** | [`tests/e2e/tier4_scenarios.mjs`](file:///home/antigravity/FTFNAnalytics/cricket/tests/e2e/tier4_scenarios.mjs) | `>= 8` | **8** | 7 live-only, 1 dual (`T4-08`) | 9 |
| **Total** | **12 pure `.mjs` files under `tests/e2e/`** | **`>= 123`** | **136** (`0` duplicates) | **107 live-only, 1 seed-only, 28 dual** | **164** |

### Tier 4 Real-World End-User Application Scenarios (`T4-01`..`T4-08`)
- `T4-01`: Test Cricket Historian — Pre-2001 Legends (`Don Bradman`, `Sachin Tendulkar`) & Career Archive Boundary
- `T4-02`: Women's Cricket Analyst — Multi-Format Global Discovery (`/womens-cricket`, `ellyse-perry`, `smriti-mandhana`, leaderboards, Women's U19 `2023`/`2025`, OG PNG)
- `T4-03`: Associate Cricket Scout — Emerging Nations Pathway (`/associates` strict 12-Full-Member exclusion, `/nations/nep` & `/nations/usa`, Men's & Women's Associate stars, competition links, OG PNG & CSV)
- `T4-04`: County / Domestic Scout — Pure Domestic Grinders (`Sam Northeast`, `Jamie Porter`, 7-format totals, Career Summary, OG PNG, zero `'United Kingdom'`, Yorkshire `?comp=&season=` disambiguation)
- `T4-05`: Talent Pathway Researcher — U19 World Cup (`2008`/`2018`) to Senior International (`/pathways`, `/exports/pathways.csv`, graduate profiles, `/schools`, `/clubs/penrith-cricket-club`, `/feeder-rankings`)
- `T4-06`: Franchise T20 Recruitment Director — Globetrotters, Tactical Archetypes (`/roles/[slug]` exact DB parity), `rashid-khan` vs `andre-russell` Compare + OG PNG & IPL 2024 Scorecard
- `T4-07`: Data Journalist — Bulk Uncapped `/exports/players.csv`, `/robots.txt` → `/sitemap-index.xml` → All Sharded Sitemaps & 4-Way Live DB `mv_player_career_summary` Parity
- `T4-08`: Data Integrity Auditor — `/coverage` 4 Distinct Statuses, `/methodology`, `/data-sources`, Homonym Multi-Profile Separation, Read-Only `audit-data-capture.py` & Independent Pilot-Seed Dual-Mode Verification

---

## 3. Feature Checklist Across F1–F10

| Feature | Scope (`PROJECT.md`) | Tier 1 | Tier 2 | Tier 3 | Tier 4 | Status |
|---|---|---:|---:|---:|---:|---|
| **F1** | Data Integrity Remediation (Seed Collisions, Double-Counting & Range Seasons) | 5 | 6 | 4 | 2 | Covered |
| **F2** | Cricsheet Domestic Overlap Deduplication & Associate Competitions | 5 | 5 | 3 | 2 | Covered |
| **F3** | Core Schema & Materialized View Expansion (`003_full_stats_and_archive.sql`) | 6 | 5 | 7 | 1 | Covered |
| **F4** | Deep Cricsheet Ball-by-Ball Stats, `caught and bowled` Fix, Register Cross-Keys & Expanded Honors | 6 | 6 | 1 | 1 | Covered |
| **F5** | Production Identity Resolution & Generalized Multi-Key Upsert | 5 | 6 | 3 | 2 | Covered |
| **F6** | Global Professional Cricketer Registry Expansion (Wikidata CC0) | 6 | 5 | 4 | 4 | Covered |
| **F7** | Deterministic Wikimedia `{{Infobox cricketer}}` Enrichment | 5 | 5 | 2 | 2 | Covered |
| **F8** | Verified Multi-Format Career Stats Archive & Official International Cap Numbers | 5 | 5 | 2 | 1 | Covered |
| **F9** | Repository Data Integrity, Pagination & Performance Overhaul | 6 | 6 | 14 | 7 | Covered |
| **F10** | Site Foundations UI, Profile Career Matrix, Scale UX, Coverage & SEO | 6 | 6 | 17 | 8 | Covered |

*(Note: Tier 3 and Tier 4 tests declare 2–5 interacting features each, so per-feature counts in Tiers 3–4 reflect cross-feature participation while Tier 1 [55] and Tier 2 [55] are strictly 1-to-1 partitioned.)*

---

## 4. Whole-Track Verification Gate Evidence

- **E2E-1 Gate (Shared Harness + Tiers 1–2)**: Unanimous **5/5 PASS** (`.agents/teamwork/sub_orch_e2e_1/GATE_STATUS.md`).
- **E2E-2 Whole-Track Gate (Tiers 3–4 + Harness Wiring + Full Track Audit)**: Unanimous **5/5 PASS** (Iteration 2 — `.agents/teamwork/sub_orch_e2e_2_gen2/GATE_STATUS.md`):
  - **Forensic Auditor (Whole-Track Intermediate Audit)**: **`VERDICT: CLEAN`** — `12/12` pure `.mjs` syntax OK, `0` white-box imports, `0` ownership breaches, `0` cheating/weakened floors, 100% read-only DB enforcement (`lib/db.mjs` & `lib/cli.mjs` intact), exact `136` unique tests (`0` duplicates), `15/15` `self-test.mjs` PASS.
  - **Reviewer 1 (Primary)**: **`VERDICT: APPROVE`** — `15/15` `self-test.mjs` PASS, `136` unique tests, clean full 4-tier dual-mode smoke run (`164` executions: `65` pass / `99` honest pre-M4..M5 fail, `0` crashes, `0` non-assertion/SQL/RO-guard/timeout errors).
  - **Reviewer 2 (Secondary)**: **`VERDICT: APPROVE`** — `15/15` `self-test.mjs` PASS, Tier 3/4 + `T2-F8-01` clean, deep contract & SQL audit clean.
  - **Challenger 1 (Adversarial Harness & Parsers)**: **`VERDICT: PASS`** — `21/21` adversarial fail-fast, HTML/table/entity/regex, anti-vacuity, and SQL probes PASS, `15/15` `self-test.mjs` PASS.
  - **Challenger 2 (Adversarial SQL & Post-M5 Traps)**: **`VERDICT: PASS`** — `111/111` live read-only PG16 SQL variants PASS across 100% of all `92` SQL call sites, all synthetic post-M5 adversarial trap probes PASS/rejected cleanly, `15/15` `self-test.mjs` PASS.
