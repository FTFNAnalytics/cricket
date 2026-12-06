# The Long Road: Cricket

A global, polycentric, evidence-backed talent pathway and multi-format career database tracing men’s and women’s cricketers from **Grade/club cricket, cricket schools, youth academies, U19 World Cups, and domestic First-Class/List A/T20 circuits** into **International Cricket (Test, ODI, T20I)** and the world’s premier **Franchise T20 leagues (IPL, WPL, BBL, WBBL, PSL, CPL, WCPL, SA20, The Hundred, ILT20, MLC)** across all 12 ICC Full Members and Associate Nations.

## Stack & Architecture
- **Web App:** Astro 5 SSR (`@astrojs/node` standalone, port `3630`), TypeScript strict mode, `pg`, `satori` + `@resvg/resvg-js` dynamic `1200×630` OpenGraph PNG cards.
- **Database:** PostgreSQL 16 (`supabase/migrations/001_core_schema.sql` + `002_materialized_views.sql`) with `pg_trgm` trigram search and 5 materialized views.
- **Open Data Scrapers:** Python 3.12 package under `scrapers/cricket_scrapers/` (SHA-256 snapshot cache, 4-step deterministic resolver anchored on Cricsheet 8-character hex IDs, Wave A Cricsheet People/Intl/Franchises, Wave B Domestic/U19, Wave C Wikidata/Associates).
- **Local-First Fallback:** When `DATABASE_URL` is unset, automatically serves an in-repo multi-format pilot seed dataset (28+ iconic men’s, women’s, globetrotter, dual-national, and Associate players + 1 deliberate zero-stint stub for `noindex` verification).

## Quickstart
```bash
npm install
npm run dev              # Starts Astro SSR locally on port 3630 with pilot seed fallback
npm run verify:release   # Runs astro check + astro build + full SSR/SEO/OG/CSS verification
npm run test:scrapers    # Runs Python 3.12 unittest suite (normalizer, 4-step resolver, cache, adapters)
```

## Production VPS Deploy
See [`deploy/README.md`](deploy/README.md) and [`scripts/deploy-vps.sh`](scripts/deploy-vps.sh).

## Open Data Attribution
Underlying match and player registry data incorporates openly licensed datasets from [Cricsheet.org](https://cricsheet.org) (CC-BY 4.0) and [Wikidata](https://www.wikidata.org) (CC0).
