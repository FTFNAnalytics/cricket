import assert from 'node:assert/strict';
import { defineTest } from './lib/registry.mjs';

function stripScriptsAndStyles(html) {
  return String(html || '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, ' ');
}

function assertNoBadStatTokens(page, label) {
  const visible = stripScriptsAndStyles(page.text);
  assert.doesNotMatch(
    visible,
    /\bNaN\b|\bInfinity\b/,
    `${label}: rendered HTML leaked NaN or Infinity`,
  );
  assert.equal(
    page.jsonLdErrors.length,
    0,
    `${label}: malformed JSON-LD blocks: ${JSON.stringify(page.jsonLdErrors)}`,
  );
  const ldStr = JSON.stringify(page.jsonLd);
  assert.doesNotMatch(ldStr, /\bNaN\b|\bInfinity\b/, `${label}: JSON-LD leaked NaN or Infinity`);
}

function hasJsonLdType(jsonLdList, expectedType) {
  const checkObj = (obj) => {
    if (!obj || typeof obj !== 'object') return false;
    const t = obj['@type'];
    if (t === expectedType || (Array.isArray(t) && t.includes(expectedType))) return true;
    if (Array.isArray(obj['@graph'])) return obj['@graph'].some(checkObj);
    return false;
  };
  return Array.isArray(jsonLdList) && jsonLdList.some(checkObj);
}

function formatNumberVariants(n) {
  const plain = String(n);
  const grouped = Number(n).toLocaleString('en-US');
  return plain === grouped ? [plain] : [grouped, plain];
}

function extractTbodyHtml(html) {
  const match = /<tbody\b[^>]*>([\s\S]*?)<\/tbody>/i.exec(html);
  return match ? match[1] : '';
}

function extractEntityLinks(html, prefix) {
  const re = new RegExp(`href=["'](${prefix.replace(/\//g, '\\/')}[a-z0-9-]+)(?:[?#][^"']*)?["']`, 'gi');
  const found = new Set();
  let m;
  while ((m = re.exec(html)) !== null) {
    found.add(m[1]);
  }
  return found;
}

function extractEntityLinksFromMatchingTbody(html, prefix) {
  const tbodies = [...String(html || '').matchAll(/<tbody\b[^>]*>([\s\S]*?)<\/tbody>/gi)].map((m) => m[1]);
  for (const tb of tbodies) {
    const links = extractEntityLinks(tb, prefix);
    if (links.size > 0) return links;
  }
  return extractEntityLinks(html, prefix);
}

export const tests = [
  // =========================================================================
  // FEATURE F1 — Data Integrity Remediation (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F1-01',
    tier: 1,
    feature: 'F1',
    title: 'Zero hyphenated multi-year pilot-seed range seasons in competition_seasons and player_seasons',
    modes: ['live'],
    async run({ db }) {
      const badCs = await db.scalarNumber(`
        SELECT COUNT(*)::int AS bad_cs
        FROM competition_seasons
        WHERE CASE
          WHEN season_label ~ '^[0-9]{4}-[0-9]{2,4}$' THEN
            matches_tracked = 0
            OR (
              CASE
                WHEN LENGTH(SPLIT_PART(season_label, '-', 2)) = 2
                  THEN ((season_start_year / 100) * 100) + SPLIT_PART(season_label, '-', 2)::int
                ELSE SPLIT_PART(season_label, '-', 2)::int
              END
            ) - season_start_year > 1
          ELSE FALSE
        END
      `);
      assert.equal(
        badCs,
        0,
        `Expected 0 hyphenated multi-year range rows in competition_seasons, found ${badCs}`,
      );

      const badPs = await db.scalarNumber(`
        SELECT COUNT(*)::int AS bad_ps
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE cs.season_label ~ '^[0-9]{4}-[0-9]{2,4}$'
          AND cs.matches_tracked = 0
      `);
      assert.equal(
        badPs,
        0,
        `Expected 0 player_seasons attached to 0-match hyphenated range seasons, found ${badPs}`,
      );
    },
  }),

  defineTest({
    id: 'T1-F1-02',
    tier: 1,
    feature: 'F1',
    title: 'Core flagship profiles exist in DB with verified cricinfo_key and non-zero player_seasons stints',
    modes: ['live'],
    async run({ db }) {
      const coreSlugs = [
        'virat-kohli',
        'rohit-sharma',
        'jasprit-bumrah',
        'pat-cummins',
        'joe-root',
        'kane-williamson',
        'babar-azam',
        'rashid-khan',
        'steve-smith',
        'ben-stokes',
        'ellyse-perry',
        'smriti-mandhana',
      ];
      const rows = await db.rows(
        `SELECT p.slug,
                p.full_name,
                ci.external_id AS cricinfo_key,
                COUNT(ps.id)::int AS stint_count
         FROM persons p
         LEFT JOIN person_external_ids ci
           ON ci.person_id = p.id AND ci.source_id = 'cricinfo_key'
         LEFT JOIN player_seasons ps
           ON ps.person_id = p.id
         WHERE p.slug = ANY($1::text[])
         GROUP BY p.id, p.slug, p.full_name, ci.external_id`,
        [coreSlugs],
      );
      const bySlug = new Map(rows.map((r) => [r.slug, r]));
      for (const slug of coreSlugs) {
        const rec = bySlug.get(slug);
        assert.ok(rec, `Core flagship slug "${slug}" missing from persons`);
        assert.match(
          String(rec.cricinfo_key || ''),
          /^[0-9]+$/,
          `Core flagship "${slug}" missing valid numeric cricinfo_key (got ${JSON.stringify(rec.cricinfo_key)})`,
        );
        assert.ok(
          Number(rec.stint_count) >= 10,
          `Core flagship "${slug}" expected >= 10 verified player_seasons stints, got ${rec.stint_count}`,
        );
      }
    },
  }),

  defineTest({
    id: 'T1-F1-03',
    tier: 1,
    feature: 'F1',
    title: 'Dual-mode flagship profiles render HTTP 200 with valid JSON-LD and real Cricsheet hexes',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const anchors = [
        ['virat-kohli', /Virat Kohli/i, 'ba607b88'],
        ['ellyse-perry', /Ellyse Perry/i, 'be150fc8'],
        ['rashid-khan', /Rashid Khan/i, '5f547c8b'],
      ];
      for (const [slug, nameRe, expectedHex] of anchors) {
        const page = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(page.status, 200, `/players/${slug}: expected HTTP 200, got ${page.status}`);
        assert.match(page.title || '', nameRe, `/players/${slug}: unexpected title "${page.title}"`);
        assert.ok(
          !(page.robots || '').toLowerCase().includes('noindex'),
          `/players/${slug}: flagship profile must not be noindex (robots="${page.robots}")`,
        );
        assert.ok(
          (page.canonical || '').endsWith(`/players/${slug}`),
          `/players/${slug}: canonical "${page.canonical}" must end with /players/${slug}`,
        );
        assert.ok(
          hasJsonLdType(page.jsonLd, 'Person'),
          `/players/${slug}: missing Person JSON-LD`,
        );
        assert.ok(
          hasJsonLdType(page.jsonLd, 'BreadcrumbList'),
          `/players/${slug}: missing BreadcrumbList JSON-LD`,
        );
        assert.ok(
          page.text.includes(expectedHex),
          `/players/${slug}: expected verified Cricsheet hex "${expectedHex}" in rendered HTML`,
        );
        assertNoBadStatTokens(page, `/players/${slug}`);
      }
    },
  }),

  defineTest({
    id: 'T1-F1-04',
    tier: 1,
    feature: 'F1',
    title: 'Read-only scripts/audit-data-capture.py CLI gate exits 0 with all assertions passed',
    modes: ['live'],
    async run({ cli, databaseUrl }) {
      const res = await cli.runAuditScript({ databaseUrl });
      assert.equal(
        res.exitCode,
        0,
        `audit-data-capture.py exited with ${res.exitCode}: ${res.stderr || res.stdout.slice(-500)}`,
      );
      assert.match(
        res.stdout,
        /ALL DATA INTEGRITY ASSERTIONS PASSED/,
        'audit-data-capture.py stdout missing "ALL DATA INTEGRITY ASSERTIONS PASSED"',
      );
    },
  }),

  defineTest({
    id: 'T1-F1-05',
    tier: 1,
    feature: 'F1',
    title: 'Live HTTP /players/[slug] totals match DB mv_player_career_summary with single-season rows',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const slugs = ['virat-kohli', 'rohit-sharma', 'jasprit-bumrah', 'pat-cummins'];
      const dbRows = await db.rows(
        `SELECT slug, total_matches, total_runs, total_wickets
         FROM mv_player_career_summary
         WHERE slug = ANY($1::text[])`,
        [slugs],
      );
      assert.equal(dbRows.length, slugs.length, 'Expected all 4 flagship rows in mv_player_career_summary');

      for (const row of dbRows) {
        const page = await http.getHtml(baseUrl, `/players/${row.slug}`);
        assert.equal(page.status, 200, `/players/${row.slug}: expected HTTP 200, got ${page.status}`);
        assertNoBadStatTokens(page, `/players/${row.slug}`);

        const visible = stripScriptsAndStyles(page.text);
        const matchTokens = formatNumberVariants(row.total_matches);
        assert.ok(
          matchTokens.some((tok) => visible.includes(tok)),
          `/players/${row.slug}: expected DB total_matches (${row.total_matches}) in rendered HTML`,
        );

        const runTokens = formatNumberVariants(row.total_runs);
        assert.ok(
          runTokens.some((tok) => visible.includes(tok)),
          `/players/${row.slug}: expected DB total_runs (${row.total_runs}) in rendered HTML`,
        );

        // Must not display hyphenated pilot-seed multi-year range season labels
        assert.doesNotMatch(
          visible,
          /\b20(0[6-9]|1[0-5])-2[0-6]\b/,
          `/players/${row.slug}: rendered HTML still contains multi-year range season label`,
        );
      }
    },
  }),

  // =========================================================================
  // FEATURE F2 — Cricsheet Domestic Overlap Deduplication & Associate Competitions (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F2-01',
    tier: 1,
    feature: 'F2',
    title: 'Catch-all mdms/odms tour competitions deduplicated below 1,000 tracked matches',
    modes: ['live'],
    async run({ db }) {
      const catchallMatches = await db.scalarNumber(`
        SELECT COALESCE(SUM(cs.matches_tracked), 0)::int AS catchall_matches
        FROM competitions c
        JOIN competition_seasons cs ON cs.competition_id = c.id
        WHERE c.slug IN (
          'first-class-a-team-and-tour-matches',
          'list-a-a-team-and-tour-matches',
          'womens-list-a-and-tour-matches'
        )
      `);
      assert.ok(
        catchallMatches < 1000,
        `Expected deduplicated mdms/odms catch-all tracked matches < 1000 (down from 4,351), got ${catchallMatches}`,
      );
    },
  }),

  defineTest({
    id: 'T1-F2-02',
    tier: 1,
    feature: 'F2',
    title: 'Split Associate & ICC Qualifier competitions exist across FC/List-A/Women with HTTP 200 detail page',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const rows = await db.rows(`
        WITH cs_agg AS (
          SELECT competition_id,
                 COUNT(*)::int AS seasons,
                 COALESCE(SUM(matches_tracked), 0)::int AS matches
          FROM competition_seasons
          GROUP BY competition_id
        ),
        ps_agg AS (
          SELECT competition_id,
                 COUNT(DISTINCT person_id)::int AS players
          FROM player_seasons
          GROUP BY competition_id
        )
        SELECT c.slug, c.name, c.format, c.gender,
               COALESCE(cs_agg.seasons, 0)::int AS seasons,
               COALESCE(cs_agg.matches, 0)::int AS matches,
               COALESCE(ps_agg.players, 0)::int AS players
        FROM competitions c
        LEFT JOIN cs_agg ON cs_agg.competition_id = c.id
        LEFT JOIN ps_agg ON ps_agg.competition_id = c.id
        WHERE c.name ~* '(Intercontinental Cup|World Cricket League|Challenge League|ACC Premier|ACC.*Cup|Women.*Qualifier)'
           OR c.slug ~* '(intercontinental|wcl|challenge-league|acc-premier|acc-.*cup|womens-.*qualifier)'
        ORDER BY matches DESC, c.slug ASC
      `);

      assert.ok(
        rows.length >= 3,
        `Expected >= 3 split Associate/ICC Qualifier competitions from mdms/odms, found ${rows.length}`,
      );
      for (const r of rows) {
        assert.ok(
          Number(r.seasons) >= 1 && Number(r.matches) > 0 && Number(r.players) > 0,
          `Split competition "${r.slug}" must have seasons (>=1), tracked matches (>0), and players (>0), got seasons=${r.seasons}, matches=${r.matches}, players=${r.players}`,
        );
      }
      const totalSplitMatches = rows.reduce((acc, r) => acc + Number(r.matches), 0);
      assert.ok(
        totalSplitMatches >= 300,
        `Expected >= 300 total deduplicated tracked matches across split Associate/ICC competitions, got ${totalSplitMatches}`,
      );

      const hasFc = rows.some((r) => /intercontinental/i.test(`${r.name} ${r.slug}`) && r.format === 'first_class');
      const hasListA = rows.some(
        (r) => /(world cricket league|challenge league|acc|wcl)/i.test(`${r.name} ${r.slug}`) && r.format === 'list_a',
      );
      const hasWomenQual = rows.some(
        (r) => /qualifier/i.test(`${r.name} ${r.slug}`) && r.gender === 'women',
      );
      assert.ok(hasFc, 'Missing split First-Class Intercontinental Cup competition');
      assert.ok(hasListA, 'Missing split List-A WCL/Challenge League/ACC competition');
      assert.ok(hasWomenQual, 'Missing split Women\'s Qualifier competition');

      const detail = await http.getHtml(baseUrl, `/competitions/${rows[0].slug}`);
      assert.equal(
        detail.status,
        200,
        `/competitions/${rows[0].slug}: expected HTTP 200, got ${detail.status}`,
      );
      assertNoBadStatTokens(detail, `/competitions/${rows[0].slug}`);
    },
  }),

  defineTest({
    id: 'T1-F2-03',
    tier: 1,
    feature: 'F2',
    title: 'Major named domestic leagues populated with tracked seasons and players',
    modes: ['live'],
    async run({ db }) {
      const leagues = [
        'county-championship',
        'sheffield-shield',
        'plunket-shield',
        'metro-bank-one-day-cup',
        'vitality-t20-blast',
        'ranji-trophy',
      ];
      const rows = await db.rows(
        `WITH cs_agg AS (
           SELECT competition_id,
                  COUNT(*)::int AS season_cnt,
                  COALESCE(SUM(matches_tracked), 0)::int AS matches_cnt
           FROM competition_seasons
           GROUP BY competition_id
         ),
         ps_agg AS (
           SELECT competition_id,
                  COUNT(DISTINCT person_id)::int AS player_cnt
           FROM player_seasons
           GROUP BY competition_id
         )
         SELECT c.slug,
                COALESCE(cs_agg.season_cnt, 0)::int AS season_cnt,
                COALESCE(cs_agg.matches_cnt, 0)::int AS matches_cnt,
                COALESCE(ps_agg.player_cnt, 0)::int AS player_cnt
         FROM competitions c
         LEFT JOIN cs_agg ON cs_agg.competition_id = c.id
         LEFT JOIN ps_agg ON ps_agg.competition_id = c.id
         WHERE c.slug = ANY($1::text[])`,
        [leagues],
      );
      const bySlug = new Map(rows.map((r) => [r.slug, r]));
      for (const slug of leagues) {
        const rec = bySlug.get(slug);
        assert.ok(rec, `Named domestic competition "${slug}" missing from competitions table`);
        assert.ok(
          Number(rec.season_cnt) >= 1,
          `Named domestic competition "${slug}" expected >= 1 season, got ${rec.season_cnt}`,
        );
        assert.ok(
          Number(rec.player_cnt) >= 100,
          `Named domestic competition "${slug}" expected >= 100 tracked players, got ${rec.player_cnt}`,
        );
        if (slug !== 'ranji-trophy') {
          assert.ok(
            Number(rec.season_cnt) >= 5,
            `Cricsheet domestic league "${slug}" expected >= 5 seasons, got ${rec.season_cnt}`,
          );
          assert.ok(
            Number(rec.matches_cnt) >= 100,
            `Cricsheet domestic league "${slug}" expected >= 100 tracked matches, got ${rec.matches_cnt}`,
          );
        }
      }
    },
  }),

  defineTest({
    id: 'T1-F2-04',
    tier: 1,
    feature: 'F2',
    title: 'All 7 cricket formats and both genders populated across competitions and player_seasons',
    modes: ['live'],
    async run({ db, fixtures }) {
      const fmtRows = await db.rows(`
        SELECT c.format,
               COUNT(DISTINCT c.id)::int AS comps,
               COUNT(ps.id)::int AS stints
        FROM competitions c
        LEFT JOIN player_seasons ps ON ps.competition_id = c.id
        GROUP BY c.format
      `);
      const byFmt = new Map(fmtRows.map((r) => [r.format, r]));
      for (const fmt of fixtures.ALL_SEVEN_FORMATS) {
        const rec = byFmt.get(fmt);
        assert.ok(rec, `Format "${fmt}" missing from competitions`);
        assert.ok(Number(rec.comps) >= 1, `Format "${fmt}" has 0 competitions`);
        assert.ok(
          Number(rec.stints) >= 100,
          `Format "${fmt}" expected >= 100 player_seasons stints, got ${rec.stints}`,
        );
      }

      const genderRows = await db.rows(
        `SELECT gender, COUNT(*)::int AS comps FROM competitions GROUP BY gender`,
      );
      const byGender = new Map(genderRows.map((r) => [r.gender, Number(r.comps)]));
      assert.ok((byGender.get('men') || 0) >= 20, `Expected >= 20 men's competitions, got ${byGender.get('men')}`);
      assert.ok((byGender.get('women') || 0) >= 10, `Expected >= 10 women's competitions, got ${byGender.get('women')}`);
    },
  }),

  defineTest({
    id: 'T1-F2-05',
    tier: 1,
    feature: 'F2',
    title: '/competitions directory, format filter, competition detail & 2024 IPL season scorecard SSR',
    modes: ['live', 'seed'],
    async run({ baseUrl, http, mode }) {
      const dir = await http.getHtml(baseUrl, '/competitions');
      assert.equal(dir.status, 200, `/competitions expected 200, got ${dir.status}`);
      assert.ok(hasJsonLdType(dir.jsonLd, 'ItemList'), '/competitions missing ItemList JSON-LD');
      assert.ok(!(dir.robots || '').toLowerCase().includes('noindex'), '/competitions canonical page must be indexable');
      for (const name of ['Indian Premier League', 'County Championship', 'Sheffield Shield']) {
        assert.ok(dir.text.includes(name), `/competitions missing "${name}"`);
      }
      const compLinks = extractEntityLinks(dir.text, '/competitions/');
      const minComps = mode === 'live' ? 50 : 25;
      assert.ok(
        compLinks.size >= minComps,
        `/competitions (${mode}): expected >= ${minComps} distinct competition links, got ${compLinks.size}`,
      );

      const filtered = await http.getHtml(baseUrl, '/competitions?format=first_class&gender=men');
      assert.equal(filtered.status, 200);
      assert.ok((filtered.robots || '').toLowerCase().includes('noindex'), 'Filtered /competitions must be noindex');
      assert.ok(filtered.text.includes('County Championship') && filtered.text.includes('Sheffield Shield'));

      const detail = await http.getHtml(baseUrl, '/competitions/indian-premier-league');
      assert.equal(detail.status, 200);
      assert.ok(hasJsonLdType(detail.jsonLd, 'SportsOrganization'), 'IPL detail missing SportsOrganization JSON-LD');
      assert.ok(detail.text.includes('/competitions/indian-premier-league/2024'), 'IPL detail missing 2024 season link');

      const season = await http.getHtml(baseUrl, '/competitions/indian-premier-league/2024');
      assert.equal(season.status, 200);
      assert.ok(hasJsonLdType(season.jsonLd, 'SportsEvent'), 'IPL 2024 missing SportsEvent JSON-LD');
      const minIplTeams = mode === 'live' ? 8 : 1;
      assert.ok(
        extractEntityLinks(season.text, '/teams/').size >= minIplTeams,
        `IPL 2024 (${mode}): expected >= ${minIplTeams} participating team links`,
      );
      assert.ok(extractEntityLinks(season.text, '/players/').size >= 1, 'IPL 2024 missing player links');
      assertNoBadStatTokens(season, '/competitions/indian-premier-league/2024');
    },
  }),

  // =========================================================================
  // FEATURE F3 — Core Schema & Materialized View Expansion (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F3-01',
    tier: 1,
    feature: 'F3',
    title: 'All 12 core tables and 6 materialized views exist in PostgreSQL public schema',
    modes: ['live'],
    async run({ db }) {
      const tableRows = await db.rows(`
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
      `);
      const tables = new Set(tableRows.map((r) => r.table_name));
      const requiredTables = [
        'sources',
        'teams',
        'persons',
        'person_external_ids',
        'entity_resolution_queue',
        'competitions',
        'competition_seasons',
        'player_seasons',
        'player_honors',
        'player_career_totals',
        'venues',
        'person_aliases',
      ];
      const missingTables = requiredTables.filter((t) => !tables.has(t));
      assert.deepEqual(missingTables, [], `Missing core tables: ${missingTables.join(', ')}`);

      const mvRows = await db.rows(`
        SELECT matviewname FROM pg_matviews WHERE schemaname = 'public'
      `);
      const mvs = new Set(mvRows.map((r) => r.matviewname));
      const requiredMvs = [
        'mv_player_career_summary',
        'mv_player_format_career',
        'mv_team_alumni',
        'mv_competition_pathways',
        'mv_t20_globetrotters',
        'mv_all_format_players',
      ];
      const missingMvs = requiredMvs.filter((m) => !mvs.has(m));
      assert.deepEqual(missingMvs, [], `Missing materialized views: ${missingMvs.join(', ')}`);
    },
  }),

  defineTest({
    id: 'T1-F3-02',
    tier: 1,
    feature: 'F3',
    title: 'sources table includes wikipedia (CC-BY-SA, attribution_required=TRUE) and 4 cross-key sources',
    modes: ['live'],
    async run({ db }) {
      const rows = await db.rows(`SELECT id, attribution_required, license_note FROM sources`);
      const byId = new Map(rows.map((r) => [r.id, r]));
      const required = [
        'cricsheet',
        'wikidata',
        'cricinfo_key',
        'cricbuzz_key',
        'wikipedia',
        'cricketarchive_key',
        'bcci_key',
        'pulse_key',
        'nvplay_key',
      ];
      const missing = required.filter((id) => !byId.has(id));
      assert.deepEqual(missing, [], `Missing required sources rows: ${missing.join(', ')}`);

      const wiki = byId.get('wikipedia');
      assert.equal(wiki.attribution_required, true, 'wikipedia source must have attribution_required = TRUE');
      assert.match(String(wiki.license_note || ''), /CC-BY-SA/i, `wikipedia license_note missing CC-BY-SA: ${wiki.license_note}`);
      assert.equal(byId.get('cricsheet').attribution_required, true);
      assert.equal(byId.get('wikidata').attribution_required, false);
    },
  }),

  defineTest({
    id: 'T1-F3-03',
    tier: 1,
    feature: 'F3',
    title: 'player_career_totals, venues, and person_aliases columns and constraints match 003 contract',
    modes: ['live'],
    async run({ db }) {
      const getCols = async (table) => {
        const rows = await db.rows(
          `SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = $1`,
          [table],
        );
        return new Set(rows.map((r) => r.column_name));
      };

      const pctCols = await getCols('player_career_totals');
      const expectedPct = [
        'id', 'person_id', 'format', 'matches', 'innings_batted', 'not_outs', 'runs',
        'highest_score', 'batting_avg', 'strike_rate', 'hundreds', 'fifties',
        'balls_bowled', 'overs_bowled', 'runs_conceded', 'wickets', 'bowling_avg',
        'economy', 'best_bowling', 'five_wickets', 'ten_wickets', 'catches', 'stumpings',
        'coverage_status', 'source_id', 'source_url', 'as_of_date',
      ];
      assert.deepEqual(
        expectedPct.filter((c) => !pctCols.has(c)),
        [],
        'player_career_totals missing required columns',
      );

      const venueCols = await getCols('venues');
      assert.deepEqual(
        ['id', 'slug', 'name', 'city', 'country', 'cricinfo_venue_id', 'source_id'].filter((c) => !venueCols.has(c)),
        [],
        'venues missing required columns',
      );

      const aliasCols = await getCols('person_aliases');
      assert.deepEqual(
        ['id', 'person_id', 'alias_name', 'normalized_alias', 'source_id'].filter((c) => !aliasCols.has(c)),
        [],
        'person_aliases missing required columns',
      );

      const constraints = await db.rows(`
        SELECT conname, contype, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.player_career_totals'::regclass
          AND contype IN ('u', 'c')
      `);
      const defs = constraints.map((c) => c.def).join('\n');
      assert.match(defs, /UNIQUE\s*\([^)]*person_id[^)]*format[^)]*source_id/i, 'Missing UNIQUE(person_id, format, source_id) on player_career_totals');
      assert.match(defs, /t20_all/i, 'Missing t20_all format CHECK on player_career_totals');
      assert.match(defs, /career_summary/i, 'Missing career_summary coverage_status CHECK on player_career_totals');

      const venueUnique = await db.rows(`
        SELECT pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.venues'::regclass AND contype = 'u'
        UNION ALL
        SELECT indexdef AS def
        FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = 'venues' AND indexdef ILIKE 'CREATE UNIQUE INDEX%'
      `);
      assert.ok(
        venueUnique.some((r) => /\(\s*slug\s*\)/i.test(r.def)),
        'Missing UNIQUE (slug) constraint/index on venues',
      );

      const aliasUnique = await db.rows(`
        SELECT pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.person_aliases'::regclass AND contype = 'u'
        UNION ALL
        SELECT indexdef AS def
        FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = 'person_aliases' AND indexdef ILIKE 'CREATE UNIQUE INDEX%'
      `);
      assert.ok(
        aliasUnique.some((r) => /\(\s*person_id\s*,\s*normalized_alias\s*\)/i.test(r.def)),
        'Missing UNIQUE (person_id, normalized_alias) constraint/index on person_aliases',
      );
    },
  }),

  defineTest({
    id: 'T1-F3-04',
    tier: 1,
    feature: 'F3',
    title: 'mv_player_career_summary exposes all 7 formats, totals, bio/style fields, archive flag, and indexes',
    modes: ['live'],
    async run({ db }) {
      const colRows = await db.rows(`
        SELECT attname
        FROM pg_attribute
        WHERE attrelid = 'public.mv_player_career_summary'::regclass
          AND attnum > 0
          AND NOT attisdropped
      `);
      const cols = new Set(colRows.map((r) => r.attname));
      const requiredCols = [
        'person_id', 'slug', 'full_name', 'nationality', 'national_team_codes', 'gender', 'role',
        'is_all_format', 'full_stats_stints', 'matchday_stints',
        'test_matches', 'test_runs', 'test_wickets',
        'odi_matches', 'odi_runs', 'odi_wickets',
        't20i_matches', 't20i_runs', 't20i_wickets',
        'first_class_matches', 'first_class_runs', 'first_class_wickets',
        'list_a_matches', 'list_a_runs', 'list_a_wickets',
        'franchise_t20_matches', 'franchise_t20_runs', 'franchise_t20_wickets',
        'domestic_t20_matches', 'domestic_t20_runs', 'domestic_t20_wickets',
        'total_matches', 'total_runs', 'total_wickets', 'total_catches', 'total_stumpings',
        'career_first_year', 'career_last_year', 'batting_hand', 'bowling_style',
        'birth_city', 'birth_city_slug', 'has_career_archive', 'is_indexable', 'evidence_tier',
      ];
      const missing = requiredCols.filter((c) => !cols.has(c));
      assert.deepEqual(missing, [], `mv_player_career_summary missing columns: ${missing.join(', ')}`);

      const idxRows = await db.rows(`
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = 'mv_player_career_summary'
      `);
      assert.ok(
        idxRows.some((r) => /CREATE UNIQUE INDEX/i.test(r.indexdef) && /\(\s*person_id\s*\)/i.test(r.indexdef)),
        'mv_player_career_summary missing UNIQUE index on (person_id)',
      );
      assert.ok(
        idxRows.some((r) => /USING\s+gin\s*\(\s*national_team_codes\s*\)/i.test(r.indexdef)),
        'mv_player_career_summary missing GIN index USING gin (national_team_codes)',
      );
      assert.ok(
        idxRows.some((r) => /\(\s*is_indexable\s*,\s*total_matches\s+DESC\s*,\s*slug(?:\s+ASC)?\s*\)/i.test(r.indexdef)),
        'mv_player_career_summary missing composite index on (is_indexable, total_matches DESC, slug ASC)',
      );
      for (const col of ['slug', 'birth_city_slug', 'role', 'gender', 'nationality']) {
        assert.ok(
          idxRows.some((r) => new RegExp(`\\(\\s*${col}\\b`, 'i').test(r.indexdef)),
          `mv_player_career_summary missing index leading on "${col}"`,
        );
      }
    },
  }),

  defineTest({
    id: 'T1-F3-05',
    tier: 1,
    feature: 'F3',
    title: 'mv_player_format_career schema columns, UNIQUE index, and population across all 7 formats',
    modes: ['live'],
    async run({ db, fixtures }) {
      const colRows = await db.rows(`
        SELECT attname
        FROM pg_attribute
        WHERE attrelid = 'public.mv_player_format_career'::regclass
          AND attnum > 0
          AND NOT attisdropped
      `);
      const cols = new Set(colRows.map((r) => r.attname));
      const requiredCols = [
        'person_id', 'format', 'matches', 'innings_batted', 'runs', 'highest_score',
        'batting_avg', 'strike_rate', 'fifties', 'hundreds', 'overs_bowled',
        'wickets', 'bowling_avg', 'economy', 'five_wickets', 'catches', 'stumpings',
        'first_year', 'last_year', 'full_stats_seasons', 'total_seasons',
      ];
      const missing = requiredCols.filter((c) => !cols.has(c));
      assert.deepEqual(missing, [], `mv_player_format_career missing columns: ${missing.join(', ')}`);

      const idxRows = await db.rows(`
        SELECT indexdef FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = 'mv_player_format_career'
      `);
      assert.ok(
        idxRows.some((r) => /CREATE UNIQUE INDEX/i.test(r.indexdef) && /person_id.*format/i.test(r.indexdef)),
        'mv_player_format_career missing UNIQUE index on (person_id, format)',
      );

      const fmtCounts = await db.rows(`
        SELECT format, COUNT(*)::int AS cnt FROM mv_player_format_career GROUP BY format
      `);
      const totalRows = fmtCounts.reduce((acc, r) => acc + Number(r.cnt), 0);
      assert.ok(totalRows >= 15000, `Expected >= 15,000 rows in mv_player_format_career, got ${totalRows}`);
      const fmtSet = new Set(fmtCounts.map((r) => r.format));
      for (const fmt of fixtures.ALL_SEVEN_FORMATS) {
        assert.ok(fmtSet.has(fmt), `mv_player_format_career missing format "${fmt}"`);
      }
    },
  }),

  defineTest({
    id: 'T1-F3-06',
    tier: 1,
    feature: 'F3',
    title: 'refresh_cricket_materialized_views() uses CONCURRENTLY across all 6 MVs with UNIQUE indexes',
    modes: ['live'],
    async run({ db }) {
      const def = await db.scalar(
        `SELECT pg_get_functiondef('public.refresh_cricket_materialized_views()'::regprocedure)`,
      );
      assert.ok(typeof def === 'string' && def.length > 0, 'refresh_cricket_materialized_views() missing');
      const concurrentMatches = def.match(/REFRESH\s+MATERIALIZED\s+VIEW\s+CONCURRENTLY/gi) || [];
      assert.ok(
        concurrentMatches.length >= 6,
        `Expected >= 6 CONCURRENTLY refreshes in refresh_cricket_materialized_views(), found ${concurrentMatches.length}`,
      );

      const allSixMvs = [
        'mv_player_career_summary',
        'mv_player_format_career',
        'mv_team_alumni',
        'mv_competition_pathways',
        'mv_t20_globetrotters',
        'mv_all_format_players',
      ];
      for (const mv of allSixMvs) {
        assert.ok(def.includes(mv), `refresh_cricket_materialized_views() does not refresh ${mv}`);
      }

      const uniqueIdxRows = await db.rows(`
        SELECT DISTINCT tablename
        FROM pg_indexes
        WHERE schemaname = 'public'
          AND tablename = ANY($1::text[])
          AND indexdef ILIKE 'CREATE UNIQUE INDEX%'
      `, [allSixMvs]);
      const indexedSet = new Set(uniqueIdxRows.map((r) => r.tablename));
      const unindexed = allSixMvs.filter((m) => !indexedSet.has(m));
      assert.deepEqual(unindexed, [], `MVs missing UNIQUE index for CONCURRENTLY refresh: ${unindexed.join(', ')}`);
    },
  }),

  // =========================================================================
  // FEATURE F4 — Deep Ball-by-Ball Stats, c&b Fix, Cross-Keys & Honors (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F4-01',
    tier: 1,
    feature: 'F4',
    title: 'player_seasons.advanced_stats JSONB populated across full_stats stints with canonical keys',
    modes: ['live'],
    async run({ db }) {
      const stats = await db.one(`
        SELECT
          COUNT(*)::int AS populated,
          COUNT(*) FILTER (WHERE advanced_stats ? 'balls_faced')::int AS balls_faced,
          COUNT(*) FILTER (WHERE advanced_stats ? 'not_outs')::int AS not_outs,
          COUNT(*) FILTER (WHERE advanced_stats ? 'fours')::int AS fours,
          COUNT(*) FILTER (WHERE advanced_stats ? 'sixes')::int AS sixes,
          COUNT(*) FILTER (WHERE advanced_stats ? 'ducks')::int AS ducks,
          COUNT(*) FILTER (WHERE advanced_stats ? 'dot_balls_faced')::int AS dot_balls_faced,
          COUNT(*) FILTER (WHERE advanced_stats ? 'innings_bowled')::int AS innings_bowled,
          COUNT(*) FILTER (WHERE advanced_stats ? 'balls_bowled')::int AS balls_bowled,
          COUNT(*) FILTER (WHERE advanced_stats ? 'runs_conceded')::int AS runs_conceded,
          COUNT(*) FILTER (WHERE advanced_stats ? 'maidens')::int AS maidens,
          COUNT(*) FILTER (
            WHERE advanced_stats ? 'four_wickets'
              AND CASE WHEN (advanced_stats->>'four_wickets') ~ '^[0-9]+$'
                       THEN (advanced_stats->>'four_wickets')::int > 0 ELSE FALSE END
          )::int AS four_wickets,
          COUNT(*) FILTER (
            WHERE advanced_stats ? 'ten_wickets'
              AND CASE WHEN (advanced_stats->>'ten_wickets') ~ '^[0-9]+$'
                       THEN (advanced_stats->>'ten_wickets')::int > 0 ELSE FALSE END
          )::int AS ten_wickets,
          COUNT(*) FILTER (WHERE advanced_stats ? 'best_bowling')::int AS best_bowling,
          COUNT(*) FILTER (
            WHERE advanced_stats ? 'bowling_strike_rate'
              AND CASE WHEN (advanced_stats->>'bowling_strike_rate') ~ '^[0-9]+(\\.[0-9]+)?$'
                       THEN (advanced_stats->>'bowling_strike_rate')::numeric > 0 ELSE FALSE END
          )::int AS bowling_strike_rate,
          COUNT(*) FILTER (WHERE advanced_stats ? 'player_of_match')::int AS player_of_match,
          COUNT(*) FILTER (WHERE advanced_stats ? 'run_outs')::int AS run_outs,
          COUNT(*) FILTER (WHERE advanced_stats ? 'dismissals')::int AS dismissals
        FROM player_seasons
        WHERE advanced_stats <> '{}'::jsonb
      `);

      assert.ok(Number(stats.populated) >= 50000, `Expected >= 50,000 non-empty advanced_stats rows, got ${stats.populated}`);
      for (const key of ['balls_faced', 'balls_bowled', 'runs_conceded']) {
        assert.ok(
          Number(stats[key]) >= 20000,
          `advanced_stats key "${key}" expected >= 20,000 rows, got ${stats[key]}`,
        );
      }
      assert.ok(
        Number(stats.bowling_strike_rate) >= 10000,
        `advanced_stats key "bowling_strike_rate" (>0) expected >= 10,000 rows, got ${stats.bowling_strike_rate}`,
      );
      for (const key of [
        'not_outs', 'fours', 'sixes', 'ducks', 'dot_balls_faced',
        'innings_bowled', 'maidens', 'best_bowling', 'player_of_match',
        'run_outs', 'dismissals',
      ]) {
        assert.ok(
          Number(stats[key]) >= 1000,
          `advanced_stats key "${key}" expected >= 1,000 rows, got ${stats[key]}`,
        );
      }
      assert.ok(
        Number(stats.four_wickets) >= 500,
        `advanced_stats key "four_wickets" (>0) expected >= 500 rows, got ${stats.four_wickets}`,
      );
      assert.ok(
        Number(stats.ten_wickets) >= 50,
        `advanced_stats key "ten_wickets" (>0) expected >= 50 rows, got ${stats.ten_wickets}`,
      );
    },
  }),

  defineTest({
    id: 'T1-F4-02',
    tier: 1,
    feature: 'F4',
    title: 'Fielding catches and stumpings populated in mv_player_career_summary including MS Dhoni',
    modes: ['live'],
    async run({ db }) {
      const agg = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE role = 'bowler' AND total_catches > 0)::int AS bowlers_with_catches,
          COUNT(*) FILTER (WHERE total_stumpings > 0)::int AS players_with_stumpings
        FROM mv_player_career_summary
      `);
      assert.ok(
        Number(agg.bowlers_with_catches) >= 1000,
        `Expected >= 1,000 bowlers with catches in MV, got ${agg.bowlers_with_catches}`,
      );
      assert.ok(
        Number(agg.players_with_stumpings) >= 500,
        `Expected >= 500 players with stumpings in MV, got ${agg.players_with_stumpings}`,
      );

      const dhoni = await db.one(`
        SELECT pcs.slug, pcs.total_catches, pcs.total_stumpings
        FROM mv_player_career_summary pcs
        JOIN person_external_ids pei ON pei.person_id = pcs.person_id
        WHERE pei.source_id = 'cricsheet' AND pei.external_id = '4a8a2e3b'
      `);
      assert.ok(dhoni, 'MS Dhoni (4a8a2e3b) missing from mv_player_career_summary');
      assert.ok(Number(dhoni.total_catches) >= 500, `MS Dhoni expected >= 500 catches, got ${dhoni.total_catches}`);
      assert.ok(Number(dhoni.total_stumpings) >= 150, `MS Dhoni expected >= 150 stumpings, got ${dhoni.total_stumpings}`);
    },
  }),

  defineTest({
    id: 'T1-F4-03',
    tier: 1,
    feature: 'F4',
    title: 'Cricsheet people.csv register cross-keys populated (cricketarchive_key, bcci_key, pulse_key, nvplay_key)',
    modes: ['live'],
    async run({ db }) {
      const rows = await db.rows(`
        SELECT source_id, COUNT(*)::int AS cnt
        FROM person_external_ids
        WHERE source_id IN ('cricsheet', 'cricinfo_key', 'cricketarchive_key', 'pulse_key', 'bcci_key', 'nvplay_key')
        GROUP BY source_id
      `);
      const counts = new Map(rows.map((r) => [r.source_id, Number(r.cnt)]));
      assert.ok((counts.get('cricsheet') || 0) >= 19000, `cricsheet expected >= 19,000, got ${counts.get('cricsheet')}`);
      assert.ok((counts.get('cricinfo_key') || 0) >= 18500, `cricinfo_key expected >= 18,500, got ${counts.get('cricinfo_key')}`);
      assert.ok(
        (counts.get('cricketarchive_key') || 0) >= 1000,
        `cricketarchive_key expected >= 1,000, got ${counts.get('cricketarchive_key') || 0}`,
      );
      const secondaryPopulated = ['pulse_key', 'bcci_key', 'nvplay_key'].filter(
        (k) => (counts.get(k) || 0) >= 50,
      );
      assert.ok(
        secondaryPopulated.length >= 2,
        `Expected >= 2 of (pulse_key, bcci_key, nvplay_key) with >= 50 rows; counts=${JSON.stringify(Object.fromEntries(counts))}`,
      );
    },
  }),

  defineTest({
    id: 'T1-F4-04',
    tier: 1,
    feature: 'F4',
    title: 'person_aliases (>= 5,000) and venues (>= 200) populated with clean non-blank rows',
    modes: ['live'],
    async run({ db }) {
      const alias = await db.one(`
        SELECT COUNT(*)::int AS alias_cnt,
               COUNT(DISTINCT person_id)::int AS alias_persons,
               COUNT(*) FILTER (WHERE BTRIM(COALESCE(alias_name, '')) = '' OR BTRIM(COALESCE(normalized_alias, '')) = '')::int AS blank_aliases
        FROM person_aliases
      `);
      assert.ok(Number(alias.alias_cnt) >= 5000, `Expected >= 5,000 person_aliases, got ${alias.alias_cnt}`);
      assert.ok(Number(alias.alias_persons) >= 3000, `Expected >= 3,000 distinct aliased persons, got ${alias.alias_persons}`);
      assert.equal(Number(alias.blank_aliases), 0, `Found ${alias.blank_aliases} blank person_aliases`);

      const venue = await db.one(`
        SELECT COUNT(*)::int AS venue_cnt,
               COUNT(DISTINCT country)::int AS venue_countries,
               COUNT(*) FILTER (WHERE BTRIM(COALESCE(name, '')) = '' OR BTRIM(COALESCE(slug, '')) = '')::int AS blank_venues
        FROM venues
      `);
      assert.ok(Number(venue.venue_cnt) >= 200, `Expected >= 200 venues, got ${venue.venue_cnt}`);
      assert.ok(Number(venue.venue_countries) >= 15, `Expected >= 15 venue countries, got ${venue.venue_countries}`);
      assert.equal(Number(venue.blank_venues), 0, `Found ${venue.blank_venues} blank venues`);
    },
  }),

  defineTest({
    id: 'T1-F4-05',
    tier: 1,
    feature: 'F4',
    title: 'Expanded Cricsheet finals honors populated across ICC, IPL, WPL, U19, and women',
    modes: ['live'],
    async run({ db }) {
      const h = await db.one(`
        SELECT
          COUNT(*)::int AS total_honors,
          COUNT(*) FILTER (WHERE ph.honor_type = 'world_cup_winner')::int AS wc_winners,
          COUNT(*) FILTER (WHERE ph.honor_type = 'ipl_title')::int AS ipl_titles,
          COUNT(*) FILTER (WHERE ph.honor_type = 'wpl_title')::int AS wpl_titles,
          COUNT(*) FILTER (WHERE ph.honor_type = 'u19_world_cup')::int AS u19_honors,
          COUNT(*) FILTER (WHERE p.gender = 'women')::int AS women_honors
        FROM player_honors ph
        JOIN persons p ON p.id = ph.person_id
      `);
      assert.ok(Number(h.total_honors) >= 16000, `Expected >= 16,000 total honors, got ${h.total_honors}`);
      assert.ok(Number(h.wc_winners) >= 80, `Expected >= 80 world_cup_winner honors, got ${h.wc_winners}`);
      assert.ok(Number(h.ipl_titles) >= 100, `Expected >= 100 ipl_title honors, got ${h.ipl_titles}`);
      assert.ok(Number(h.wpl_titles) >= 20, `Expected >= 20 wpl_title honors, got ${h.wpl_titles}`);
      assert.ok(Number(h.u19_honors) >= 500, `Expected >= 500 u19_world_cup honors, got ${h.u19_honors}`);
      assert.ok(Number(h.women_honors) >= 1000, `Expected >= 1,000 women honors, got ${h.women_honors}`);
    },
  }),

  defineTest({
    id: 'T1-F4-06',
    tier: 1,
    feature: 'F4',
    title: 'Python scraper unit test suite CLI gate passes (npm run test:scrapers)',
    modes: ['live'],
    async run({ cli }) {
      const res = await cli.runScraperTests();
      assert.equal(res.exitCode, 0, `npm run test:scrapers failed (exit=${res.exitCode}): ${res.stderr}`);
      const combined = `${res.stdout}\n${res.stderr}`;
      assert.match(combined, /\bOK\b/, 'Expected unittest OK summary');
      const ranMatch = /Ran\s+(\d+)\s+tests?/i.exec(combined);
      assert.ok(ranMatch && Number(ranMatch[1]) >= 18, `Expected >= 18 Python scraper tests, got ${ranMatch?.[1]}`);
    },
  }),

  // =========================================================================
  // FEATURE F5 — Production Identity Resolution & Multi-Key Upsert (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F5-01',
    tier: 1,
    feature: 'F5',
    title: '4-tier external ID backbone populated and zero unanchored non-stub persons',
    modes: ['live'],
    async run({ db, fixtures }) {
      const unanchored = await db.scalarNumber(
        `SELECT COUNT(*)::int
         FROM persons p
         WHERE p.slug <> $1
           AND NOT EXISTS (SELECT 1 FROM person_external_ids pei WHERE pei.person_id = p.id)`,
        [fixtures.STUB_PLAYER.slug],
      );
      assert.equal(unanchored, 0, `Expected 0 unanchored non-stub persons, found ${unanchored}`);

      const rows = await db.rows(`
        SELECT source_id, COUNT(*)::int AS cnt
        FROM person_external_ids
        WHERE source_id IN ('cricsheet', 'wikidata', 'cricinfo_key', 'cricketarchive_key')
        GROUP BY source_id
      `);
      const counts = new Map(rows.map((r) => [r.source_id, Number(r.cnt)]));
      assert.ok((counts.get('cricsheet') || 0) >= 19000, `cricsheet expected >= 19,000, got ${counts.get('cricsheet') || 0}`);
      assert.ok((counts.get('wikidata') || 0) >= 25000, `wikidata expected >= 25,000, got ${counts.get('wikidata') || 0}`);
      assert.ok((counts.get('cricinfo_key') || 0) >= 25000, `cricinfo_key expected >= 25,000, got ${counts.get('cricinfo_key') || 0}`);
      assert.ok((counts.get('cricketarchive_key') || 0) >= 1000, `cricketarchive_key expected >= 1,000, got ${counts.get('cricketarchive_key') || 0}`);
    },
  }),

  defineTest({
    id: 'T1-F5-02',
    tier: 1,
    feature: 'F5',
    title: 'Canonical legends (Tendulkar, Warne, Lara, Muralitharan) multi-key linked with expanded full names',
    modes: ['live'],
    async run({ db, fixtures }) {
      const anchors = [
        [fixtures.HISTORICAL_LEGENDS.tendulkar.cricsheet, /Sachin.*Tendulkar/i, fixtures.HISTORICAL_LEGENDS.tendulkar.cricinfo, fixtures.HISTORICAL_LEGENDS.tendulkar.wikidata],
        [fixtures.HISTORICAL_LEGENDS.warne.cricsheet, /Shane.*Warne/i, fixtures.HISTORICAL_LEGENDS.warne.cricinfo, fixtures.HISTORICAL_LEGENDS.warne.wikidata],
        [fixtures.HISTORICAL_LEGENDS.lara.cricsheet, /Brian.*Lara/i, fixtures.HISTORICAL_LEGENDS.lara.cricinfo, fixtures.HISTORICAL_LEGENDS.lara.wikidata],
        [fixtures.HISTORICAL_LEGENDS.muralitharan.cricsheet, /Muttiah.*Muralitharan/i, fixtures.HISTORICAL_LEGENDS.muralitharan.cricinfo, fixtures.HISTORICAL_LEGENDS.muralitharan.wikidata],
      ];

      for (const [hex, nameRe, expectedCricinfo, expectedQid] of anchors) {
        const rec = await db.one(
          `SELECT p.full_name,
                  ci.external_id AS cricinfo_key,
                  wd.external_id AS wikidata_id
           FROM person_external_ids cs
           JOIN persons p ON p.id = cs.person_id
           LEFT JOIN person_external_ids ci ON ci.person_id = p.id AND ci.source_id = 'cricinfo_key'
           LEFT JOIN person_external_ids wd ON wd.person_id = p.id AND wd.source_id = 'wikidata'
           WHERE cs.source_id = 'cricsheet' AND cs.external_id = $1`,
          [hex],
        );
        assert.ok(rec, `Legend with Cricsheet hex ${hex} not found`);
        assert.match(rec.full_name, nameRe, `Hex ${hex}: expected expanded name matching ${nameRe}, got "${rec.full_name}"`);
        assert.equal(rec.cricinfo_key, expectedCricinfo, `Hex ${hex}: cricinfo_key mismatch`);
        assert.equal(rec.wikidata_id, expectedQid, `Hex ${hex}: wikidata QID mismatch`);
      }
    },
  }),

  defineTest({
    id: 'T1-F5-03',
    tier: 1,
    feature: 'F5',
    title: '/api/search.json honors ?q=, ?type=player, and ?limit= contract in live and seed modes',
    modes: ['live', 'seed'],
    async run({ baseUrl, http, mode }) {
      const kohli = await http.getJson(baseUrl, '/api/search.json?q=Kohli&type=player&limit=5');
      assert.equal(kohli.status, 200);
      assert.equal(kohli.parseError, null);
      assert.match(kohli.headers['content-type'] || '', /application\/json/i);
      assert.equal(kohli.data.query, 'Kohli');
      assert.ok(Array.isArray(kohli.data.items), 'items must be array');
      assert.ok(kohli.data.items.length >= 1 && kohli.data.items.length <= 5, `Expected 1..5 items, got ${kohli.data.items.length}`);
      for (const item of kohli.data.items) {
        assert.equal(item.type, 'player', `Expected type=player, got ${item.type}`);
        assert.ok(item.label && item.sublabel && item.href?.startsWith('/players/'), `Malformed search item: ${JSON.stringify(item)}`);
      }
      assert.ok(kohli.data.items.some((i) => i.href === '/players/virat-kohli'), 'Expected /players/virat-kohli in search hits');

      const perry = await http.getJson(baseUrl, '/api/search.json?q=Perry&type=player&limit=3');
      assert.equal(perry.status, 200);
      assert.ok(perry.data.items.length >= 1 && perry.data.items.length <= 3);
      assert.ok(perry.data.items.every((i) => i.type === 'player'));
      assert.ok(perry.data.items.some((i) => i.href === '/players/ellyse-perry'));

      // Multi-entity query ("ra" matches >=10 players by full_name AND >=12 non-player entities in both live & seed)
      const multi = await http.getJson(baseUrl, '/api/search.json?q=ra&type=player&limit=3');
      assert.equal(multi.status, 200);
      assert.equal(multi.parseError, null);
      assert.ok(Array.isArray(multi.data?.items), 'multi-entity search items must be array');
      assert.ok(
        multi.data.items.length >= 1 && multi.data.items.length <= 3,
        `q=ra&type=player&limit=3 (${mode}): expected 1..3 items, got ${multi.data.items.length}`,
      );
      for (const item of multi.data.items) {
        assert.equal(item.type, 'player', `q=ra&type=player (${mode}) leaked non-player type=${item.type}`);
        assert.ok(item.href?.startsWith('/players/'), `q=ra&type=player unexpected href "${item.href}"`);
      }

      if (mode === 'live') {
        const tendulkar = await http.getJson(baseUrl, '/api/search.json?q=Sachin+Tendulkar&type=player&limit=5');
        assert.equal(tendulkar.status, 200);
        assert.ok(
          tendulkar.data.items.some((i) => /Sachin.*Tendulkar/i.test(i.label || '')),
          'Expected expanded "Sachin Tendulkar" in live /api/search.json results',
        );
      }
    },
  }),

  defineTest({
    id: 'T1-F5-04',
    tier: 1,
    feature: 'F5',
    title: '/api/search.json honors entity type filters (competition, team, school, nation, city, all)',
    modes: ['live', 'seed'],
    async run({ baseUrl, http, mode }) {
      const cases = [
        ['Premier+League', 'competition', ['/competitions/']],
        ['Mumbai', 'team', ['/teams/', '/clubs/']],
        ['Stithians', 'school', ['/clubs/', '/schools/']],
        ['Nepal', 'nation', ['/nations/']],
        ['Delhi', 'city', ['/cities/']],
      ];
      for (const [q, type, hrefPrefixes] of cases) {
        const res = await http.getJson(baseUrl, `/api/search.json?q=${q}&type=${type}&limit=5`);
        assert.equal(res.status, 200, `type=${type} returned HTTP ${res.status}`);
        assert.equal(res.parseError, null);
        assert.ok(Array.isArray(res.data?.items), `type=${type} items must be array`);
        assert.ok(
          res.data.items.length >= 1 && res.data.items.length <= 5,
          `type=${type} q=${q} (${mode}): expected 1..5 items, got ${res.data.items.length}`,
        );
        for (const item of res.data.items) {
          assert.equal(item.type, type, `type=${type} filter leaked item.type=${item.type}`);
          assert.ok(
            typeof item.href === 'string' && hrefPrefixes.some((p) => item.href.startsWith(p)),
            `type=${type} unexpected href "${item.href}"`,
          );
        }
      }

      const validTypes = new Set(['player', 'competition', 'team', 'school', 'nation', 'city']);
      const allRes = await http.getJson(baseUrl, '/api/search.json?q=India&type=all&limit=10');
      assert.equal(allRes.status, 200, `type=all returned HTTP ${allRes.status}`);
      assert.equal(allRes.parseError, null);
      assert.ok(Array.isArray(allRes.data?.items), 'type=all items must be array');
      assert.ok(
        allRes.data.items.length >= 2 && allRes.data.items.length <= 10,
        `type=all q=India&limit=10 (${mode}): expected 2..10 items, got ${allRes.data.items.length}`,
      );
      const distinctTypes = new Set();
      for (const item of allRes.data.items) {
        assert.ok(validTypes.has(item.type), `type=all returned unknown entity type "${item.type}"`);
        distinctTypes.add(item.type);
      }
      assert.ok(
        distinctTypes.size >= 2,
        `type=all q=India (${mode}): expected >= 2 distinct entity types, got [${[...distinctTypes].join(', ')}]`,
      );
    },
  }),

  defineTest({
    id: 'T1-F5-05',
    tier: 1,
    feature: 'F5',
    title: 'persons.slug uniqueness, strict ASCII slug format, and non-empty normalized_name across entire registry',
    modes: ['live'],
    async run({ db }) {
      const checks = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM (SELECT slug FROM persons GROUP BY slug HAVING COUNT(*) > 1) d) AS dup_slugs,
          (SELECT COUNT(*)::int FROM persons WHERE slug !~ '^[a-z0-9]+(-[a-z0-9]+)*$') AS bad_slugs,
          (SELECT COUNT(*)::int FROM persons WHERE BTRIM(COALESCE(normalized_name, '')) = '' OR BTRIM(COALESCE(full_name, '')) = '') AS blank_names
      `);
      assert.equal(Number(checks.dup_slugs), 0, `Found ${checks.dup_slugs} duplicate persons.slug values`);
      assert.equal(Number(checks.bad_slugs), 0, `Found ${checks.bad_slugs} malformed non-ASCII persons.slug values`);
      assert.equal(Number(checks.blank_names), 0, `Found ${checks.blank_names} blank full_name/normalized_name rows`);
    },
  }),

  // =========================================================================
  // FEATURE F6 — Global Professional Cricketer Registry Expansion (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F6-01',
    tier: 1,
    feature: 'F6',
    title: 'Global cricketer registry expanded to >= 35,000 persons with >= 15,000 net-new Wikidata pros',
    modes: ['live'],
    async run({ db }) {
      const row = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM persons) AS total_persons,
          (
            SELECT COUNT(*)::int
            FROM persons p
            WHERE EXISTS (SELECT 1 FROM person_external_ids pei WHERE pei.person_id = p.id AND pei.source_id = 'wikidata')
              AND NOT EXISTS (SELECT 1 FROM person_external_ids pei WHERE pei.person_id = p.id AND pei.source_id = 'cricsheet')
          ) AS wikidata_net_new
      `);
      assert.ok(Number(row.total_persons) >= 35000, `Expected >= 35,000 persons, got ${row.total_persons}`);
      assert.ok(Number(row.wikidata_net_new) >= 15000, `Expected >= 15,000 net-new Wikidata pros, got ${row.wikidata_net_new}`);
    },
  }),

  defineTest({
    id: 'T1-F6-02',
    tier: 1,
    feature: 'F6',
    title: 'Women\'s cricket registry expanded (>= 4,000 women, >= 3,000 indexable) and /womens-cricket hub renders',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const row = await db.one(`
        SELECT
          COUNT(*)::int AS women_total,
          COUNT(*) FILTER (WHERE is_indexable = TRUE)::int AS women_indexable
        FROM mv_player_career_summary
        WHERE gender = 'women'
      `);
      assert.ok(Number(row.women_total) >= 4000, `Expected >= 4,000 women in registry, got ${row.women_total}`);
      assert.ok(Number(row.women_indexable) >= 3000, `Expected >= 3,000 indexable women, got ${row.women_indexable}`);

      const hub = await http.getHtml(baseUrl, '/womens-cricket');
      assert.equal(hub.status, 200);
      assert.ok(!(hub.robots || '').toLowerCase().includes('noindex'));
      assert.ok(hasJsonLdType(hub.jsonLd, 'Dataset'), '/womens-cricket missing Dataset JSON-LD');
      assert.match(
        hub.text,
        /Women(?:'|&#39;|&#x27;|’|&rsquo;|&#8217;)s Premier League/,
        "/womens-cricket missing Women's Premier League",
      );
      assert.match(
        hub.text,
        /Women(?:'|&#39;|&#x27;|’|&rsquo;|&#8217;)s Big Bash League/,
        "/womens-cricket missing Women's Big Bash League",
      );
      assertNoBadStatTokens(hub, '/womens-cricket');
    },
  }),

  defineTest({
    id: 'T1-F6-03',
    tier: 1,
    feature: 'F6',
    title: '12 ICC Full Members and 90+ Associate Nations (>= 100 distinct national_team_codes) represented',
    modes: ['live'],
    async run({ db, fixtures }) {
      const rows = await db.rows(`
        SELECT code, COUNT(DISTINCT id)::int AS cnt
        FROM (SELECT id, UNNEST(national_team_codes) AS code FROM persons) t
        WHERE code IS NOT NULL AND BTRIM(code) <> ''
        GROUP BY code
      `);
      assert.ok(rows.length >= 100, `Expected >= 100 distinct national_team_codes, got ${rows.length}`);
      const byCode = new Map(rows.map((r) => [r.code, Number(r.cnt)]));
      for (const fm of fixtures.ICC_FULL_MEMBERS) {
        assert.ok((byCode.get(fm) || 0) >= 50, `Full Member ${fm} expected >= 50 players, got ${byCode.get(fm) || 0}`);
      }
      for (const assoc of ['NEP', 'NED', 'SCO', 'NAM', 'USA', 'UAE', 'OMA', 'PNG', 'UGA', 'THA', 'CAN']) {
        assert.ok((byCode.get(assoc) || 0) >= 10, `Associate ${assoc} expected >= 10 players, got ${byCode.get(assoc) || 0}`);
      }
    },
  }),

  defineTest({
    id: 'T1-F6-04',
    tier: 1,
    feature: 'F6',
    title: 'Biographical and origin-pathway coverage floors (DOB, birthplace, origin schools, origin clubs)',
    modes: ['live'],
    async run({ db }) {
      const row = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE birth_date IS NOT NULL)::int AS with_dob,
          COUNT(*) FILTER (WHERE birth_city IS NOT NULL AND BTRIM(birth_city) <> '')::int AS with_city,
          COUNT(*) FILTER (WHERE origin_school_id IS NOT NULL)::int AS with_school,
          COUNT(*) FILTER (WHERE origin_club_id IS NOT NULL)::int AS with_club
        FROM persons
      `);
      assert.ok(Number(row.with_dob) >= 20000, `birth_date floor expected >= 20,000, got ${row.with_dob}`);
      assert.ok(Number(row.with_city) >= 12000, `birth_city floor expected >= 12,000, got ${row.with_city}`);
      assert.ok(Number(row.with_school) >= 2500, `origin_school_id floor expected >= 2,500, got ${row.with_school}`);
      assert.ok(Number(row.with_club) >= 500, `origin_club_id floor expected >= 500, got ${row.with_club}`);
    },
  }),

  defineTest({
    id: 'T1-F6-05',
    tier: 1,
    feature: 'F6',
    title: 'Origin pathways and Associate nation SSR pages (/schools, /feeder-rankings, /nations/nep, /nations/usa)',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const routes = [
        ['/schools', 'ItemList', /school/i],
        ['/feeder-rankings', 'ItemList', /feeder/i],
        ['/nations/nep', 'CollectionPage', /Nepal/i],
        ['/nations/usa', 'CollectionPage', /United States|USA/i],
      ];
      for (const [route, ldType, textRe] of routes) {
        const page = await http.getHtml(baseUrl, route);
        assert.equal(page.status, 200, `${route}: expected HTTP 200, got ${page.status}`);
        assert.ok(!(page.robots || '').toLowerCase().includes('noindex'), `${route} must be indexable`);
        assert.ok(hasJsonLdType(page.jsonLd, ldType), `${route}: missing ${ldType} JSON-LD`);
        assert.match(page.text, textRe, `${route}: expected content matching ${textRe}`);
        assertNoBadStatTokens(page, route);
      }
    },
  }),

  defineTest({
    id: 'T1-F6-06',
    tier: 1,
    feature: 'F6',
    title: 'Men\'s and Women\'s U19 World Cup cohorts populated in DB and rendered on /world-cup/u19 & /2018',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const rows = await db.rows(`
        SELECT c.slug, c.gender,
               COUNT(DISTINCT cs.season_start_year)::int AS editions,
               COUNT(DISTINCT ps.person_id)::int AS players
        FROM competitions c
        JOIN competition_seasons cs ON cs.competition_id = c.id
        JOIN player_seasons ps ON ps.competition_season_id = cs.id
        WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
        GROUP BY c.slug, c.gender
      `);
      const bySlug = new Map(rows.map((r) => [r.slug, r]));
      const men = bySlug.get('icc-u19-world-cup');
      const women = bySlug.get('icc-womens-u19-t20-world-cup');
      assert.ok(men && Number(men.editions) >= 14 && Number(men.players) >= 1000, `Men's U19 floor unmet: ${JSON.stringify(men)}`);
      assert.ok(women && Number(women.editions) >= 2 && Number(women.players) >= 60, `Women's U19 floor unmet: ${JSON.stringify(women)}`);

      const hub = await http.getHtml(baseUrl, '/world-cup/u19');
      assert.equal(hub.status, 200);
      assert.ok(hasJsonLdType(hub.jsonLd, 'Dataset'));
      assertNoBadStatTokens(hub, '/world-cup/u19');

      const y2018 = await http.getHtml(baseUrl, '/world-cup/u19/2018');
      assert.equal(y2018.status, 200);
      assert.ok(hasJsonLdType(y2018.jsonLd, 'Dataset'));
      assert.match(y2018.text, /Shubman Gill/i, '/world-cup/u19/2018 missing Shubman Gill');
      assert.match(y2018.text, /Shaheen Shah Afridi/i, '/world-cup/u19/2018 missing Shaheen Shah Afridi');
      assertNoBadStatTokens(y2018, '/world-cup/u19/2018');
    },
  }),

  // =========================================================================
  // FEATURE F7 — Deterministic Wikimedia {{Infobox cricketer}} Enrichment (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F7-01',
    tier: 1,
    feature: 'F7',
    title: 'batting_hand and bowling_style coverage floors (>= 5,000 each) populated via Wikimedia infoboxes',
    modes: ['live'],
    async run({ db }) {
      const row = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE batting_hand IS NOT NULL AND BTRIM(batting_hand) <> '')::int AS with_bat,
          COUNT(*) FILTER (WHERE bowling_style IS NOT NULL AND BTRIM(bowling_style) <> '')::int AS with_bowl
        FROM persons
      `);
      assert.ok(Number(row.with_bat) >= 5000, `Expected >= 5,000 batting_hand rows, got ${row.with_bat}`);
      assert.ok(Number(row.with_bowl) >= 5000, `Expected >= 5,000 bowling_style rows, got ${row.with_bowl}`);
    },
  }),

  defineTest({
    id: 'T1-F7-02',
    tier: 1,
    feature: 'F7',
    title: 'Canonical bowling_style vocabulary (>= 85%), all 4 style archetype floors, and /roles lists all 11 archetypes',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const vocab = await db.one(
        `SELECT
           COUNT(*)::int AS total_styled,
           COUNT(*) FILTER (WHERE bowling_style = ANY($1::text[]))::int AS canonical_styled
         FROM persons
         WHERE bowling_style IS NOT NULL AND BTRIM(bowling_style) <> ''`,
        [fixtures.CANONICAL_BOWLING_STYLES],
      );
      assert.ok(Number(vocab.total_styled) >= 5000, `Expected >= 5,000 styled bowlers, got ${vocab.total_styled}`);
      const ratio = Number(vocab.canonical_styled) / Number(vocab.total_styled);
      assert.ok(
        ratio >= 0.85,
        `Expected >= 85% canonical bowling_style vocabulary, got ${(ratio * 100).toFixed(1)}% (${vocab.canonical_styled}/${vocab.total_styled})`,
      );

      const buckets = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE batting_hand ILIKE '%left%')::int AS left_batters,
          COUNT(*) FILTER (WHERE bowling_style ILIKE '%fast%')::int AS express_pace,
          COUNT(*) FILTER (WHERE bowling_style ~* '(off[- ]?break|orthodox)')::int AS finger_spin,
          COUNT(*) FILTER (WHERE bowling_style ~* '(leg[- ]?break|wrist|chinaman)')::int AS wrist_leg_spin
        FROM persons
      `);
      assert.ok(Number(buckets.left_batters) >= 1000, `left_batters expected >= 1,000, got ${buckets.left_batters}`);
      assert.ok(Number(buckets.express_pace) >= 1000, `express_pace expected >= 1,000, got ${buckets.express_pace}`);
      assert.ok(Number(buckets.finger_spin) >= 1000, `finger_spin expected >= 1,000, got ${buckets.finger_spin}`);
      assert.ok(Number(buckets.wrist_leg_spin) >= 500, `wrist_leg_spin expected >= 500, got ${buckets.wrist_leg_spin}`);

      const rolesPage = await http.getHtml(baseUrl, '/roles');
      assert.equal(rolesPage.status, 200);
      const roleLinks = extractEntityLinks(rolesPage.text, '/roles/');
      assert.ok(roleLinks.size >= 11, `/roles expected all 11 archetype links, found ${roleLinks.size}`);
    },
  }),

  defineTest({
    id: 'T1-F7-03',
    tier: 1,
    feature: 'F7',
    title: 'Specialist role floors (batter >= 5000, bowler >= 5000, wicketkeeper >= 1500) and flagship roles',
    modes: ['live'],
    async run({ db }) {
      const counts = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE role = 'batter')::int AS batters,
          COUNT(*) FILTER (WHERE role = 'bowler')::int AS bowlers,
          COUNT(*) FILTER (WHERE role = 'wicketkeeper')::int AS keepers
        FROM persons
      `);
      assert.ok(Number(counts.batters) >= 5000, `Expected >= 5,000 batters, got ${counts.batters}`);
      assert.ok(Number(counts.bowlers) >= 5000, `Expected >= 5,000 bowlers, got ${counts.bowlers}`);
      assert.ok(Number(counts.keepers) >= 1500, `Expected >= 1,500 wicketkeepers, got ${counts.keepers}`);

      const flagships = await db.rows(`
        SELECT slug, role FROM persons
        WHERE slug IN ('virat-kohli', 'joe-root', 'smriti-mandhana', 'jasprit-bumrah')
      `);
      const bySlug = new Map(flagships.map((r) => [r.slug, r.role]));
      assert.equal(bySlug.get('virat-kohli'), 'batter', `virat-kohli role expected batter, got ${bySlug.get('virat-kohli')}`);
      assert.equal(bySlug.get('joe-root'), 'batter', `joe-root role expected batter, got ${bySlug.get('joe-root')}`);
      assert.equal(bySlug.get('smriti-mandhana'), 'batter', `smriti-mandhana role expected batter, got ${bySlug.get('smriti-mandhana')}`);
      assert.equal(bySlug.get('jasprit-bumrah'), 'bowler', `jasprit-bumrah role expected bowler, got ${bySlug.get('jasprit-bumrah')}`);
    },
  }),

  defineTest({
    id: 'T1-F7-04',
    tier: 1,
    feature: 'F7',
    title: 'Wikimedia roster_only domestic/club timelines and roster_only season coverage populated (>= 25 seasons)',
    modes: ['live'],
    async run({ db }) {
      const row = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM competition_seasons WHERE coverage_status = 'roster_only') AS roster_seasons,
          (SELECT COUNT(*)::int FROM player_seasons WHERE source_id = 'wikipedia') AS wiki_stints
      `);
      assert.ok(
        Number(row.roster_seasons) >= 25,
        `Expected >= 25 roster_only competition_seasons, got ${row.roster_seasons}`,
      );
      assert.ok(
        Number(row.wiki_stints) >= 50,
        `Expected >= 50 Wikimedia roster_only club/domestic stints in player_seasons, got ${row.wiki_stints}`,
      );
    },
  }),

  defineTest({
    id: 'T1-F7-05',
    tier: 1,
    feature: 'F7',
    title: '/data-sources and /methodology render Cricsheet CC-BY, Wikidata CC0, and Wikimedia CC-BY-SA attribution',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const ds = await http.getHtml(baseUrl, '/data-sources');
      assert.equal(ds.status, 200);
      assert.ok(!(ds.robots || '').toLowerCase().includes('noindex'));
      assert.ok((ds.canonical || '').endsWith('/data-sources'));
      assert.match(ds.text, /Cricsheet/i);
      assert.match(ds.text, /CC-BY/i);
      assert.match(ds.text, /Wikidata/i);
      assert.match(ds.text, /CC0/i);
      assert.match(ds.text, /Wikipedia|Wikimedia/i, '/data-sources missing Wikipedia/Wikimedia mention');
      assert.match(ds.text, /CC-BY-SA/i, '/data-sources missing CC-BY-SA license attribution');

      const meth = await http.getHtml(baseUrl, '/methodology');
      assert.equal(meth.status, 200);
      assert.ok(!(meth.robots || '').toLowerCase().includes('noindex'));
      assert.match(meth.text, /coverage_status|Full Stats/i);
      assert.match(meth.text, /Cricsheet/i);
    },
  }),

  // =========================================================================
  // FEATURE F8 — Verified Multi-Format Career Stats Archive & Official Caps (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F8-01',
    tier: 1,
    feature: 'F8',
    title: 'player_career_totals populated (>= 5,000 rows, >= 2,500 players, >= 4 formats, wikipedia + as_of_date)',
    modes: ['live'],
    async run({ db }) {
      const row = await db.one(`
        SELECT
          COUNT(*)::int AS total_rows,
          COUNT(DISTINCT person_id)::int AS unique_players,
          COUNT(DISTINCT format)::int AS formats_cnt,
          COUNT(*) FILTER (WHERE source_id = 'wikipedia')::int AS wiki_rows,
          COUNT(*) FILTER (WHERE as_of_date IS NULL)::int AS null_as_of
        FROM player_career_totals
      `);
      assert.ok(Number(row.total_rows) >= 5000, `Expected >= 5,000 player_career_totals rows, got ${row.total_rows}`);
      assert.ok(Number(row.unique_players) >= 2500, `Expected >= 2,500 distinct players in archive, got ${row.unique_players}`);
      assert.ok(Number(row.formats_cnt) >= 4, `Expected >= 4 formats in player_career_totals, got ${row.formats_cnt}`);
      assert.ok(Number(row.wiki_rows) >= 5000, `Expected >= 5,000 wikipedia rows in player_career_totals, got ${row.wiki_rows}`);
      assert.equal(Number(row.null_as_of), 0, `Expected 0 NULL as_of_date rows, found ${row.null_as_of}`);
    },
  }),

  defineTest({
    id: 'T1-F8-02',
    tier: 1,
    feature: 'F8',
    title: 'Post-1980 legends (Warne, Lara, Muralitharan) and Afghanistan international (Rashid Khan) carry verified career records in player_career_totals',
    modes: ['live'],
    async run({ db, fixtures }) {
      const targets = [
        [fixtures.HISTORICAL_LEGENDS.warne.cricsheet, 145, null, 708, 'Shane Warne'],
        [fixtures.HISTORICAL_LEGENDS.lara.cricsheet, 131, 11953, null, 'Brian Lara'],
        [fixtures.HISTORICAL_LEGENDS.muralitharan.cricsheet, 133, null, 800, 'Muttiah Muralitharan'],
      ];
      for (const [hex, expectedMatches, expectedRuns, expectedWickets, name] of targets) {
        const rec = await db.one(
          `SELECT pct.matches, pct.runs, pct.wickets, pct.source_id, pct.as_of_date
           FROM person_external_ids pei
           JOIN player_career_totals pct ON pct.person_id = pei.person_id
           WHERE pei.source_id = 'cricsheet' AND pei.external_id = $1 AND pct.format = 'test'`,
          [hex],
        );
        assert.ok(rec, `${name} (${hex}) missing Test record in player_career_totals`);
        assert.equal(Number(rec.matches), expectedMatches, `${name}: expected ${expectedMatches} Tests, got ${rec.matches}`);
        if (expectedRuns !== null) {
          assert.equal(Number(rec.runs), expectedRuns, `${name}: expected ${expectedRuns} Test runs, got ${rec.runs}`);
        }
        if (expectedWickets !== null) {
          assert.equal(Number(rec.wickets), expectedWickets, `${name}: expected ${expectedWickets} Test wickets, got ${rec.wickets}`);
        }
        assert.equal(rec.source_id, 'wikipedia', `${name}: expected source_id=wikipedia`);
        assert.ok(rec.as_of_date, `${name}: expected non-null as_of_date`);
      }

      const rashidHex = fixtures.FLAGSHIP_PLAYERS.men.find((p) => p.slug === 'rashid-khan').cricsheet;
      const rashidRows = await db.rows(
        `SELECT pct.format, pct.matches, pct.wickets, pct.source_id, pct.as_of_date
         FROM person_external_ids pei
         JOIN player_career_totals pct ON pct.person_id = pei.person_id
         WHERE pei.source_id = 'cricsheet'
           AND pei.external_id = $1
           AND pct.format IN ('test', 'odi', 't20i')`,
        [rashidHex],
      );
      const rashidByFmt = new Map(rashidRows.map((r) => [r.format, r]));
      const rashidFloors = [
        ['test', 5, 30],
        ['odi', 90, 170],
        ['t20i', 80, 130],
      ];
      for (const [fmt, minMatches, minWickets] of rashidFloors) {
        const rec = rashidByFmt.get(fmt);
        assert.ok(rec, `Afghanistan international Rashid Khan (${rashidHex}) missing ${fmt} row in player_career_totals`);
        assert.ok(
          Number(rec.matches) >= minMatches,
          `Rashid Khan ${fmt}: expected >= ${minMatches} matches, got ${rec.matches}`,
        );
        assert.ok(
          Number(rec.wickets) >= minWickets,
          `Rashid Khan ${fmt}: expected >= ${minWickets} wickets, got ${rec.wickets}`,
        );
        assert.equal(rec.source_id, 'wikipedia', `Rashid Khan ${fmt}: expected source_id=wikipedia`);
        assert.ok(rec.as_of_date, `Rashid Khan ${fmt}: expected non-null as_of_date`);
      }
    },
  }),

  defineTest({
    id: 'T1-F8-03',
    tier: 1,
    feature: 'F8',
    title: 'player_honors.cap_number populated (>= 1,000) across Test, ODI, T20I and Men\'s/Women\'s',
    modes: ['live'],
    async run({ db, fixtures }) {
      const row = await db.one(`
        SELECT
          COUNT(*)::int AS total_caps,
          COUNT(*) FILTER (WHERE ph.honor_type = 'test_cap')::int AS test_caps,
          COUNT(*) FILTER (WHERE ph.honor_type = 'odi_cap')::int AS odi_caps,
          COUNT(*) FILTER (WHERE ph.honor_type = 't20i_cap')::int AS t20i_caps,
          COUNT(*) FILTER (WHERE p.gender = 'men')::int AS men_caps,
          COUNT(*) FILTER (WHERE p.gender = 'women')::int AS women_caps
        FROM player_honors ph
        JOIN persons p ON p.id = ph.person_id
        WHERE ph.cap_number IS NOT NULL
      `);
      assert.ok(Number(row.total_caps) >= 1000, `Expected >= 1,000 numbered caps, got ${row.total_caps}`);
      assert.ok(Number(row.test_caps) >= 300, `Expected >= 300 Test caps, got ${row.test_caps}`);
      assert.ok(Number(row.odi_caps) >= 300, `Expected >= 300 ODI caps, got ${row.odi_caps}`);
      assert.ok(Number(row.t20i_caps) >= 100, `Expected >= 100 T20I caps, got ${row.t20i_caps}`);
      assert.ok(Number(row.men_caps) >= 500, `Expected >= 500 men's caps, got ${row.men_caps}`);
      assert.ok(Number(row.women_caps) >= 100, `Expected >= 100 women's caps, got ${row.women_caps}`);

      const tendulkarCap = await db.one(
        `SELECT ph.cap_number
         FROM person_external_ids pei
         JOIN player_honors ph ON ph.person_id = pei.person_id
         WHERE pei.source_id = 'cricsheet'
           AND pei.external_id = $1
           AND ph.honor_type = 'test_cap'
           AND ph.cap_number IS NOT NULL
         LIMIT 1`,
        [fixtures.HISTORICAL_LEGENDS.tendulkar.cricsheet],
      );
      assert.ok(
        tendulkarCap,
        `Sachin Tendulkar (${fixtures.HISTORICAL_LEGENDS.tendulkar.cricsheet}) missing numbered test_cap in player_honors`,
      );
      assert.equal(
        Number(tendulkarCap.cap_number),
        fixtures.HISTORICAL_LEGENDS.tendulkar.testCapNumber,
        `Sachin Tendulkar expected official Test cap #${fixtures.HISTORICAL_LEGENDS.tendulkar.testCapNumber}, got ${tendulkarCap.cap_number}`,
      );
    },
  }),

  defineTest({
    id: 'T1-F8-04',
    tier: 1,
    feature: 'F8',
    title: '/honors/test-caps, /honors/odi-caps, and /honors/t20i-caps render numbered cap entries',
    modes: ['live'],
    async run({ baseUrl, http }) {
      for (const route of ['/honors/test-caps', '/honors/odi-caps', '/honors/t20i-caps']) {
        const page = await http.getHtml(baseUrl, route);
        assert.equal(page.status, 200, `${route}: expected HTTP 200, got ${page.status}`);
        assert.ok(hasJsonLdType(page.jsonLd, 'ItemList'), `${route}: missing ItemList JSON-LD`);
        const tbody = extractTbodyHtml(page.text);
        const trCount = (tbody.match(/<tr\b/gi) || []).length;
        assert.ok(trCount >= 10, `${route}: expected >= 10 cap rows in tbody, got ${trCount}`);
        const hasCapEntry =
          /#\d+|Cap\s*#?\d+/i.test(tbody) ||
          /<td\b[^>]*data-label=["'][^"']*Cap[^"']*["'][^>]*>\s*(?:<[^>]+>\s*)*#?\d+/i.test(tbody);
        assert.ok(
          hasCapEntry,
          `${route}: expected numbered cap entries (e.g. #187, Cap #187, or <td data-label="Cap #">187</td>) in rendered table`,
        );
        assertNoBadStatTokens(page, route);
      }
    },
  }),

  defineTest({
    id: 'T1-F8-05',
    tier: 1,
    feature: 'F8',
    title: 'Verified Career Archive SSR panel renders on archive-enriched legend profiles (Warne/Lara) with Wikipedia attribution',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const checks = [
        [fixtures.HISTORICAL_LEGENDS.warne.cricsheet, /708/, 'Shane Warne'],
        [fixtures.HISTORICAL_LEGENDS.lara.cricsheet, /11,?953/, 'Brian Lara'],
      ];
      for (const [hex, statRe, name] of checks) {
        const slug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', hex);
        assert.ok(slug, `${name} (${hex}) could not be resolved by cricsheet hex`);
        const page = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(page.status, 200, `/players/${slug}: expected HTTP 200, got ${page.status}`);
        assert.ok(!(page.robots || '').toLowerCase().includes('noindex'), `/players/${slug}: archive legend must be indexable`);
        const visible = stripScriptsAndStyles(page.text);
        assert.match(visible, /Career Archive|Career Summary Archive/i, `/players/${slug}: missing Career Archive panel heading`);
        assert.match(visible, statRe, `/players/${slug}: missing expected Test archive stat (${statRe})`);
        assert.match(visible, /Wikipedia/i, `/players/${slug}: Career Archive panel missing Wikipedia attribution`);
        assert.match(visible, /20\d{2}-\d{2}-\d{2}|as of/i, `/players/${slug}: Career Archive panel missing as_of_date`);
        assertNoBadStatTokens(page, `/players/${slug}`);
      }
    },
  }),

  // =========================================================================
  // FEATURE F9 — Repository Data Integrity, Pagination & Performance Overhaul (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F9-01',
    tier: 1,
    feature: 'F9',
    title: 'GET /healthz adheres to M5 { ok, backend, counts } contract with exact live DB / seed parity',
    modes: ['live', 'seed'],
    async run({ baseUrl, db, http, mode }) {
      const res = await http.getJson(baseUrl, '/healthz');
      assert.equal(res.status, 200);
      assert.equal(res.parseError, null);
      assert.match(res.headers['cache-control'] || '', /no-store/i, '/healthz must send Cache-Control: no-store');
      assert.equal(res.data?.ok, true);
      assert.ok(res.data?.counts && typeof res.data.counts === 'object', '/healthz missing M5 "counts" object');

      const c = res.data.counts;
      for (const key of ['indexablePlayers', 'totalPlayers', 'competitions', 'competitionSeasons', 'teams', 'playerSeasons']) {
        assert.ok(
          Number.isInteger(c[key]) && c[key] > 0,
          `/healthz counts.${key} must be positive integer, got ${JSON.stringify(c[key])}`,
        );
      }

      if (mode === 'live') {
        assert.equal(res.data.backend, 'postgres');
        const dbCounts = await db.one(`
          SELECT
            (SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE) AS indexable_players,
            (SELECT COUNT(*)::int FROM persons) AS total_players,
            (SELECT COUNT(*)::int FROM competitions) AS competitions,
            (SELECT COUNT(*)::int FROM competition_seasons) AS competition_seasons,
            (SELECT COUNT(*)::int FROM teams) AS teams,
            (SELECT COUNT(*)::int FROM player_seasons) AS player_seasons
        `);
        assert.equal(c.indexablePlayers, Number(dbCounts.indexable_players), 'healthz indexablePlayers DB mismatch');
        assert.equal(c.totalPlayers, Number(dbCounts.total_players), 'healthz totalPlayers DB mismatch');
        assert.equal(c.competitions, Number(dbCounts.competitions), 'healthz competitions DB mismatch');
        assert.equal(c.competitionSeasons, Number(dbCounts.competition_seasons), 'healthz competitionSeasons DB mismatch');
        assert.equal(c.teams, Number(dbCounts.teams), 'healthz teams DB mismatch');
        assert.equal(c.playerSeasons, Number(dbCounts.player_seasons), 'healthz playerSeasons DB mismatch');
      } else {
        assert.ok(['seed', 'pilot-seed'].includes(res.data.backend), `Unexpected seed backend "${res.data.backend}"`);
        assert.equal(c.indexablePlayers, 41);
        assert.equal(c.totalPlayers, 42);
        assert.equal(c.competitions, 28);
        assert.equal(c.teams, 66);
      }
    },
  }),

  defineTest({
    id: 'T1-F9-02',
    tier: 1,
    feature: 'F9',
    title: 'Live player profiles expose catches, stumpings, advanced_stats, cricinfo_key, and cricketarchive_key',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const kohli = await http.getHtml(baseUrl, '/players/virat-kohli');
      assert.equal(kohli.status, 200);
      assertNoBadStatTokens(kohli, '/players/virat-kohli');
      const kVis = stripScriptsAndStyles(kohli.text);
      assert.ok(kVis.includes('ba607b88'), '/players/virat-kohli missing Cricsheet hex ba607b88');
      assert.ok(kVis.includes('253802'), '/players/virat-kohli missing Cricinfo ID 253802');
      assert.match(kVis, /Catches|\bCt\b/i, '/players/virat-kohli missing catches display');
      const advChecks = [
        (s) => /\b4s\b/i.test(s) || /\bFours\b/i.test(s),
        (s) => /\b6s\b/i.test(s) || /\bSixes\b/i.test(s),
        (s) => /\bNO\b/.test(s) || /\bNot\s+Outs?\b/i.test(s),
        (s) => /\bBF\b/.test(s) || /\bBalls\s+Faced\b/i.test(s),
        (s) => /\bPOTM\b|\bPOM\b/.test(s) || /Player\s+of\s+the\s+Match/i.test(s),
      ];
      const advHits = advChecks.filter((fn) => fn(kVis));
      assert.ok(advHits.length >= 2, `/players/virat-kohli expected >= 2 advanced_stats labels rendered, found ${advHits.length}`);

      const dhoniSlug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', '4a8a2e3b');
      assert.ok(dhoniSlug, 'Could not resolve MS Dhoni by cricsheet hex 4a8a2e3b');
      const dhoni = await http.getHtml(baseUrl, `/players/${dhoniSlug}`);
      assert.equal(dhoni.status, 200);
      assertNoBadStatTokens(dhoni, `/players/${dhoniSlug}`);
      const dVis = stripScriptsAndStyles(dhoni.text);
      assert.match(dVis, /Stumpings|\bSt\b/i, `/players/${dhoniSlug} missing stumpings label`);
      assert.match(dVis, /Catches|\bCt\b/i, `/players/${dhoniSlug} missing catches label`);

      const caRow = await db.one(`
        SELECT p.slug, pei.external_id AS ca_key
        FROM person_external_ids pei
        JOIN persons p ON p.id = pei.person_id
        JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
        WHERE pei.source_id = 'cricketarchive_key'
          AND pcs.is_indexable = TRUE
        ORDER BY (p.slug = 'virat-kohli') DESC, pcs.total_matches DESC
        LIMIT 1
      `);
      assert.ok(caRow, 'Expected at least 1 indexable player with cricketarchive_key in person_external_ids');
      const caPage = caRow.slug === 'virat-kohli'
        ? kohli
        : await http.getHtml(baseUrl, `/players/${caRow.slug}`);
      assert.equal(caPage.status, 200, `/players/${caRow.slug}: expected HTTP 200`);
      assertNoBadStatTokens(caPage, `/players/${caRow.slug}`);
      const caVis = stripScriptsAndStyles(caPage.text);
      assert.ok(
        caVis.includes(String(caRow.ca_key)),
        `/players/${caRow.slug}: missing cricketarchive_key "${caRow.ca_key}" in rendered profile`,
      );
    },
  }),

  defineTest({
    id: 'T1-F9-03',
    tier: 1,
    feature: 'F9',
    title: '/nations directory renders all 12 ICC Full Members and Associate Nation links',
    modes: ['live', 'seed'],
    async run({ baseUrl, http, mode }) {
      const page = await http.getHtml(baseUrl, '/nations');
      assert.equal(page.status, 200);
      assert.ok(!(page.robots || '').toLowerCase().includes('noindex'));
      assert.ok(hasJsonLdType(page.jsonLd, 'ItemList'), '/nations missing ItemList JSON-LD');
      const fullMembers = [
        'India', 'Australia', 'England', 'Pakistan', 'New Zealand', 'South Africa',
        'West Indies', 'Sri Lanka', 'Bangladesh', 'Afghanistan', 'Ireland', 'Zimbabwe',
      ];
      for (const fm of fullMembers) {
        assert.ok(page.text.includes(fm), `/nations missing Full Member "${fm}"`);
      }
      const nationLinks = extractEntityLinks(page.text, '/nations/');
      assert.ok(nationLinks.has('/nations/nep') && nationLinks.has('/nations/usa'), '/nations missing core Associate links');
      if (mode === 'live') {
        assert.ok(
          nationLinks.size >= 30,
          `/nations (live): expected >= 30 nation links (12 Full Members + Associates), got ${nationLinks.size}`,
        );
      }
      assertNoBadStatTokens(page, '/nations');
    },
  }),

  defineTest({
    id: 'T1-F9-04',
    tier: 1,
    feature: 'F9',
    title: '/pathways, /pathways/u19-world-cup-to-test, /multi-format, and /globetrotters core SSR views',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const routes = [
        ['/pathways', 'Dataset', /exports\/pathways\.csv/i],
        ['/pathways/u19-world-cup-to-test', 'Dataset', /Virat Kohli|Kane Williamson/i],
        ['/multi-format', 'Dataset', /Virat Kohli|Ellyse Perry/i],
        ['/globetrotters', 'Dataset', /Rashid Khan|Andre Russell/i],
      ];
      for (const [route, ldType, pattern] of routes) {
        const page = await http.getHtml(baseUrl, route);
        assert.equal(page.status, 200, `${route}: expected HTTP 200, got ${page.status}`);
        assert.ok(!(page.robots || '').toLowerCase().includes('noindex'), `${route} canonical page must be indexable`);
        assert.ok(hasJsonLdType(page.jsonLd, ldType), `${route}: missing ${ldType} JSON-LD`);
        assert.match(page.text, pattern, `${route}: missing expected domain anchor (${pattern})`);
        assertNoBadStatTokens(page, route);
      }
    },
  }),

  defineTest({
    id: 'T1-F9-05',
    tier: 1,
    feature: 'F9',
    title: 'Standardized pagination (?page=1 vs ?page=2) across directories and all-7-format filters on /players',
    modes: ['live', 'seed'],
    async run({ baseUrl, http, mode }) {
      for (const dir of ['/players', '/teams', '/clubs', '/schools', '/cities']) {
        const p1 = await http.getHtml(baseUrl, dir);
        assert.equal(p1.status, 200, `${dir}: expected HTTP 200, got ${p1.status}`);
        assert.ok(!(p1.robots || '').toLowerCase().includes('noindex'), `${dir} page 1 must be indexable`);
        assertNoBadStatTokens(p1, dir);
      }

      // All 3 domestic formats must work in BOTH live and seed modes
      for (const fmt of ['first_class', 'list_a', 'domestic_t20']) {
        const fp = await http.getHtml(baseUrl, `/players?format=${fmt}`);
        assert.equal(fp.status, 200, `/players?format=${fmt} (${mode}) returned ${fp.status}`);
        assert.ok(
          (fp.robots || '').toLowerCase().includes('noindex'),
          `/players?format=${fmt} (${mode}) must be noindex (format param must not be ignored)`,
        );
        const links = extractEntityLinksFromMatchingTbody(fp.text, '/players/');
        assert.ok(links.size >= 1, `/players?format=${fmt} (${mode}) returned 0 players`);
        if (mode === 'seed') {
          assert.ok(
            links.size < 41,
            `/players?format=${fmt} (seed) returned ${links.size} players (expected strict subset of 41)`,
          );
        }
      }

      if (mode === 'live') {
        const paginatedDirs = [
          ['/players', '/players/'],
          ['/teams', '/teams/'],
          ['/clubs', '/clubs/'],
          ['/schools', '/clubs/'],
          ['/cities', '/cities/'],
          ['/nations/ind', '/players/'],
          ['/competitions/indian-premier-league', '/players/'],
          ['/honors/world-cup-winners', '/players/'],
          ['/multi-format', '/players/'],
          ['/globetrotters', '/players/'],
          ['/roles/all-rounders', '/players/'],
        ];
        for (const [dir, prefix] of paginatedDirs) {
          const p1 = await http.getHtml(baseUrl, `${dir}?page=1`);
          const p2 = await http.getHtml(baseUrl, `${dir}?page=2`);
          assert.equal(p1.status, 200, `${dir}?page=1 returned ${p1.status}`);
          assert.equal(p2.status, 200, `${dir}?page=2 returned ${p2.status}`);
          assert.ok((p2.robots || '').toLowerCase().includes('noindex'), `${dir}?page=2 must be noindex`);
          const links1 = extractEntityLinksFromMatchingTbody(p1.text, prefix);
          const links2 = extractEntityLinksFromMatchingTbody(p2.text, prefix);
          assert.ok(links1.size >= 1, `${dir}?page=1 returned 0 entity links (${prefix})`);
          assert.ok(links2.size >= 1, `${dir}?page=2 returned 0 entity links (${prefix})`);
          const overlap = [...links2].filter((l) => links1.has(l));
          assert.ok(
            overlap.length < links2.size,
            `${dir}?page=2 returned identical entities to page=1 (pagination not applied)`,
          );
        }
      } else {
        const p1 = await http.getHtml(baseUrl, '/players');
        assert.match(stripScriptsAndStyles(p1.text), /\b41\b/, 'Seed /players expected total count 41');

        const t1 = await http.getHtml(baseUrl, '/teams?page=1');
        const t2 = await http.getHtml(baseUrl, '/teams?page=2');
        assert.equal(t1.status, 200);
        assert.equal(t2.status, 200);
        assert.ok((t2.robots || '').toLowerCase().includes('noindex'), 'Seed /teams?page=2 must be noindex');
        const tLinks1 = extractEntityLinksFromMatchingTbody(t1.text, '/teams/');
        const tLinks2 = extractEntityLinksFromMatchingTbody(t2.text, '/teams/');
        if (tLinks1.size > 0 && tLinks1.size < 56) {
          assert.ok(tLinks2.size >= 1, 'Seed /teams?page=2 returned 0 team links despite pageSize < 56');
          const overlap = [...tLinks2].filter((l) => tLinks1.has(l));
          assert.ok(
            overlap.length < tLinks2.size,
            'Seed /teams?page=2 returned identical teams to page=1 (pagination not applied)',
          );
        }
      }
    },
  }),

  defineTest({
    id: 'T1-F9-06',
    tier: 1,
    feature: 'F9',
    title: 'Web TypeScript unit test suite CLI gate passes (npm run test:web)',
    modes: ['live'],
    async run({ cli }) {
      const res = await cli.runWebTests();
      assert.equal(
        res.exitCode,
        0,
        `npm run test:web failed (exit=${res.exitCode}): ${res.stderr || res.stdout.slice(-500)}`,
      );
      const combined = `${res.stdout}\n${res.stderr}`;
      const passMatch = /pass\s+(\d+)/i.exec(combined);
      const failMatch = /fail\s+(\d+)/i.exec(combined);
      assert.ok(passMatch && Number(passMatch[1]) >= 5, `Expected >= 5 passing web unit tests, output:\n${combined.slice(-600)}`);
      if (failMatch) {
        assert.equal(Number(failMatch[1]), 0, `Expected 0 failing web unit tests, got ${failMatch[1]}`);
      }
    },
  }),

  // =========================================================================
  // FEATURE F10 — Site Foundations UI, Career Matrix, Scale UX, Coverage & SEO (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T1-F10-01',
    tier: 1,
    feature: 'F10',
    title: '/players/[slug] renders Career Summary by Format (7 formats) and functional ?format= filter tabs',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const page = await http.getHtml(baseUrl, '/players/virat-kohli');
      assert.equal(page.status, 200);
      assertNoBadStatTokens(page, '/players/virat-kohli');
      const visible = stripScriptsAndStyles(page.text);
      assert.match(visible, /Career Summary by Format/i, 'Missing "Career Summary by Format" table section');
      for (const colRe of [/\bMat\b/i, /\bInns\b/i, /\bRuns\b/i, /\bHS\b/i, /\bAvg\b/i, /\bSR\b/i, /\bWkts\b/i]) {
        assert.match(visible, colRe, `Career Summary table missing column matching ${colRe}`);
      }
      for (const fmtLabel of ['Test', 'ODI', 'T20I', 'Franchise T20']) {
        assert.ok(visible.includes(fmtLabel), `Career Summary missing format "${fmtLabel}"`);
      }
      for (const tab of ['?format=test', '?format=odi', '?format=t20i', '?format=franchise_t20']) {
        assert.ok(page.text.includes(tab), `/players/virat-kohli missing format filter tab link "${tab}"`);
      }

      const testOnly = await http.getHtml(baseUrl, '/players/virat-kohli?format=test');
      assert.equal(testOnly.status, 200);
      assertNoBadStatTokens(testOnly, '/players/virat-kohli?format=test');
      const tables = [...testOnly.text.matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)].map((m) => m[1]);
      assert.ok(tables.length >= 1, 'Expected at least 1 <table> on /players/virat-kohli?format=test');
      const seasonTable = tables.find((tbl) => {
        const thead = /<thead\b[^>]*>([\s\S]*?)<\/thead>/i.exec(tbl)?.[1] || '';
        const tbody = /<tbody\b[^>]*>([\s\S]*?)<\/tbody>/i.exec(tbl)?.[1] || '';
        return (/Competition/i.test(thead) && /Season/i.test(thead)) || /href=["']\/competitions\//i.test(tbody);
      });
      assert.ok(
        seasonTable,
        'Could not locate season-by-season <table> (Competition/Season headers or /competitions/ links) on /players/virat-kohli?format=test',
      );
      const seasonTbody = extractTbodyHtml(seasonTable);
      assert.ok(seasonTbody.length > 0, 'Season-by-season <table> missing <tbody> on /players/virat-kohli?format=test');
      assert.match(seasonTbody, /Test/i, 'Filtered ?format=test season table must include Test rows');
      assert.doesNotMatch(
        seasonTbody,
        /Indian Premier League/i,
        'Filtered ?format=test season table leaked Indian Premier League franchise rows',
      );
    },
  }),

  defineTest({
    id: 'T1-F10-02',
    tier: 1,
    feature: 'F10',
    title: '/compare?a=&b= renders requested pair with /api/search.json?type=player typeahead picker',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const page = await http.getHtml(baseUrl, '/compare?a=virat-kohli&b=kane-williamson');
      assert.equal(page.status, 200);
      assert.ok((page.robots || '').toLowerCase().includes('noindex'), 'Parameterized /compare must be noindex');
      const visible = stripScriptsAndStyles(page.text);
      assert.match(visible, /Virat Kohli/i, '/compare?a=virat-kohli&b=kane-williamson missing Virat Kohli');
      assert.match(visible, /Kane Williamson/i, '/compare?a=virat-kohli&b=kane-williamson missing Kane Williamson');
      assert.ok(
        page.text.includes('/api/search.json') && /type=player/i.test(page.text),
        '/compare missing /api/search.json?type=player typeahead integration',
      );
      assert.ok(
        (page.ogImage || '').includes('/compare/og.png'),
        `/compare og:image expected /compare/og.png, got "${page.ogImage}"`,
      );
      assertNoBadStatTokens(page, '/compare?a=virat-kohli&b=kane-williamson');

      const search = await http.getJson(baseUrl, '/api/search.json?q=Williamson&type=player&limit=5');
      assert.equal(search.status, 200);
      assert.ok(search.data.items.every((i) => i.type === 'player'));
      assert.ok(search.data.items.some((i) => i.href === '/players/kane-williamson'));
    },
  }),

  defineTest({
    id: 'T1-F10-03',
    tier: 1,
    feature: 'F10',
    title: 'Uncapped /exports/players.csv matches /healthz indexablePlayers with all 7 formats + bio/IDs (+ pathways.csv)',
    modes: ['live', 'seed'],
    async run({ baseUrl, http, mode }) {
      const hz = await http.getJson(baseUrl, '/healthz');
      assert.equal(hz.status, 200);
      const expectedCount = hz.data?.counts?.indexablePlayers;
      assert.ok(Number.isInteger(expectedCount) && expectedCount > 0, '/healthz missing counts.indexablePlayers');

      const csv = await http.getCsv(baseUrl, '/exports/players.csv');
      assert.equal(csv.status, 200);
      assert.match(csv.headers['content-type'] || '', /text\/csv/i);
      assert.match(csv.headers['content-disposition'] || '', /attachment/i);
      assert.equal(csv.parseErrors.length, 0, `players.csv RFC-4180 parse errors: ${csv.parseErrors.slice(0, 5).join('; ')}`);
      const commentBlob = csv.comments.join('\n');
      assert.match(commentBlob, /Cricsheet/i, 'players.csv missing Cricsheet attribution comment');
      assert.match(commentBlob, /CC-BY/i, 'players.csv missing CC-BY license comment');

      const colSet = new Set(csv.columns);
      const requiredCols = [
        'test_matches', 'odi_matches', 't20i_matches',
        'first_class_matches', 'list_a_matches', 'franchise_t20_matches', 'domestic_t20_matches',
        'total_matches', 'total_runs', 'total_wickets',
        'batting_hand', 'bowling_style',
      ];
      const missingCols = requiredCols.filter((c) => !colSet.has(c));
      assert.deepEqual(missingCols, [], `players.csv missing columns: ${missingCols.join(', ')}`);
      assert.ok(
        csv.columns.some((c) => /^(cricsheet|cricinfo|wikidata)_?(id|key)?$/i.test(c)),
        `players.csv missing external ID column; columns=${csv.columns.join(',')}`,
      );

      assert.equal(
        csv.rows.length,
        expectedCount,
        `players.csv row count (${csv.rows.length}) !== /healthz counts.indexablePlayers (${expectedCount})`,
      );
      if (mode === 'live') {
        assert.ok(csv.rows.length >= 14000, `Live players.csv appears capped (rows=${csv.rows.length})`);
      }

      const pathways = await http.getCsv(baseUrl, '/exports/pathways.csv');
      assert.equal(pathways.status, 200);
      assert.equal(pathways.parseErrors.length, 0);
      assert.equal(pathways.rows.length, 10, `Expected 10 pathway rows, got ${pathways.rows.length}`);
      assert.match(pathways.comments.join('\n'), /Cricsheet/i);
    },
  }),

  defineTest({
    id: 'T1-F10-04',
    tier: 1,
    feature: 'F10',
    title: '/coverage renders 4 distinct coverage_status buckets (full_stats, matchday_sheets, roster_only, planned) with DB parity',
    modes: ['live', 'seed'],
    async run({ baseUrl, db, http, mode }) {
      const page = await http.getHtml(baseUrl, '/coverage');
      assert.equal(page.status, 200);
      assert.ok(!(page.robots || '').toLowerCase().includes('noindex'));
      assert.ok(hasJsonLdType(page.jsonLd, 'Dataset'), '/coverage missing Dataset JSON-LD');
      const visible = stripScriptsAndStyles(page.text);

      assert.doesNotMatch(
        visible,
        /Roster Only\s*\/\s*Planned/i,
        '/coverage still collapses "Roster Only / Planned" into one bucket',
      );
      for (const label of ['Full Stats', 'Matchday Sheets', 'Roster Only', 'Planned']) {
        assert.ok(visible.includes(label), `/coverage missing distinct status bucket "${label}"`);
      }

      if (mode === 'live') {
        const dbBuckets = await db.rows(
          `SELECT coverage_status, COUNT(*)::int AS cnt FROM competition_seasons GROUP BY coverage_status`,
        );
        for (const r of dbBuckets) {
          if (['full_stats', 'matchday_sheets', 'roster_only'].includes(r.coverage_status)) {
            const tokens = formatNumberVariants(Number(r.cnt));
            assert.ok(
              tokens.some((t) => visible.includes(t)),
              `/coverage missing live DB count ${r.cnt} for coverage_status=${r.coverage_status}`,
            );
          }
        }
      }
      assertNoBadStatTokens(page, '/coverage');
    },
  }),

  defineTest({
    id: 'T1-F10-05',
    tier: 1,
    feature: 'F10',
    title: '/leaderboards exposes extended metrics (avg, 100s, 50s, 5w) and functional nation filter',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const lb = await http.getHtml(baseUrl, '/leaderboards');
      assert.equal(lb.status, 200);
      assert.ok(hasJsonLdType(lb.jsonLd, 'CollectionPage'), '/leaderboards missing CollectionPage JSON-LD');

      const metricSelectMatch = /<select\b[^>]*name=["']metric["'][^>]*>([\s\S]*?)<\/select>/i.exec(lb.text);
      assert.ok(metricSelectMatch, '/leaderboards missing <select name="metric">');
      const optionValues = [...metricSelectMatch[1].matchAll(/<option\b[^>]*value=["']([^"']+)["']/gi)].map((m) => m[1]);
      const findMetric = (re) => optionValues.find((v) => re.test(v));

      assert.ok(findMetric(/avg|average/i), `/leaderboards metric options missing average: [${optionValues.join(', ')}]`);
      const hundredsMetric = findMetric(/100|hundred|centur/i);
      assert.ok(hundredsMetric, `/leaderboards metric options missing hundreds: [${optionValues.join(', ')}]`);
      assert.ok(findMetric(/50|fift/i), `/leaderboards metric options missing fifties: [${optionValues.join(', ')}]`);
      assert.ok(findMetric(/5w|five_w|five/i), `/leaderboards metric options missing 5w: [${optionValues.join(', ')}]`);
      assert.match(lb.text, /name=["']nation["']/i, '/leaderboards missing nation filter control');

      const indTest = await http.getHtml(baseUrl, '/leaderboards?format=test&metric=runs&nation=IND');
      assert.equal(indTest.status, 200);
      assert.ok((indTest.robots || '').toLowerCase().includes('noindex'));
      const tbody = extractTbodyHtml(indTest.text);
      assert.match(tbody, /Virat Kohli/i, '/leaderboards?format=test&metric=runs&nation=IND missing Virat Kohli');
      assert.doesNotMatch(tbody, /Joe Root|Kane Williamson/i, 'nation=IND leaderboard leaked non-Indian players');

      const odiHundreds = await http.getHtml(
        baseUrl,
        `/leaderboards?format=odi&metric=${encodeURIComponent(hundredsMetric)}&nation=IND`,
      );
      assert.equal(odiHundreds.status, 200);
      assert.ok((extractTbodyHtml(odiHundreds.text).match(/<tr\b/gi) || []).length >= 1, 'ODI hundreds leaderboard empty');
      assertNoBadStatTokens(odiHundreds, '/leaderboards?format=odi&metric=hundreds');
    },
  }),

  defineTest({
    id: 'T1-F10-06',
    tier: 1,
    feature: 'F10',
    title: 'All 7 1200x630 OG PNGs, sharded XML sitemaps parity, updated robots.txt, and dynamic homepage nav/hero stats',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const ogPaths = [
        '/players/virat-kohli/og.png',
        '/competitions/indian-premier-league/og.png',
        '/clubs/penrith-cricket-club/og.png',
        '/nations/nep/og.png',
        '/world-cup/u19/2018/og.png',
        '/cities/delhi/og.png',
        '/compare/og.png?a=virat-kohli&b=rashid-khan',
      ];
      for (const p of ogPaths) {
        const png = await http.getPng(baseUrl, p);
        assert.equal(png.status, 200, `${p}: expected HTTP 200, got ${png.status}`);
        assert.match(png.headers['content-type'] || '', /image\/png/i, `${p}: invalid content-type`);
        assert.equal(png.validOgDimensions, true, `${p}: expected valid 1200x630 PNG, got ${png.width}x${png.height}`);
        assert.ok(png.byteLength > 5000, `${p}: suspiciously small PNG (${png.byteLength} bytes)`);
      }

      const robots = await http.getText(baseUrl, '/robots.txt');
      assert.equal(robots.status, 200);
      assert.match(robots.headers['content-type'] || '', /text\/plain/i);
      assert.match(robots.text, /Sitemap:\s*https?:\/\/[^\s]+\/sitemap-index\.xml/i);
      for (const dis of ['/api/', '/search?', '/players?', '/compare?', '/leaderboards?']) {
        assert.ok(robots.text.includes(dis), `robots.txt missing Disallow for ${dis}`);
      }
      assert.ok(
        robots.text.includes('/teams?') || robots.text.includes('/clubs?'),
        'robots.txt missing Disallow for newly paginated /teams? or /clubs?',
      );

      const hz = await http.getJson(baseUrl, '/healthz');
      const indexablePlayers = hz.data?.counts?.indexablePlayers;
      assert.ok(Number.isInteger(indexablePlayers) && indexablePlayers > 0, '/healthz missing counts.indexablePlayers');

      const idx = await http.getXml(baseUrl, '/sitemap-index.xml');
      assert.equal(idx.status, 200);
      assert.equal(idx.wellFormed, true, `/sitemap-index.xml malformed: ${idx.xmlErrors.join('; ')}`);
      assert.equal(idx.rootTag, 'sitemapindex');

      const localLocs = idx.locs.map((l) => http.toLocalPath(l));
      const playerShards = localLocs.filter((p) => /^\/sitemap-players-\d+\.xml$/.test(p));
      const expectedShards = Math.max(1, Math.ceil(indexablePlayers / 10000));
      assert.equal(
        playerShards.length,
        expectedShards,
        `Expected ${expectedShards} player sitemap shard(s), found ${playerShards.length}`,
      );
      assert.ok(localLocs.some((p) => p === '/sitemap-leagues.xml'), 'Missing /sitemap-leagues.xml in index');
      const clubShards = localLocs.filter((p) => /^\/sitemap-clubs-\d+\.xml$/.test(p));
      const cityShards = localLocs.filter((p) => /^\/sitemap-cities-\d+\.xml$/.test(p));
      assert.ok(
        clubShards.length >= 1,
        `Expected sharded club sitemap(s) matching /sitemap-clubs-<n>.xml in sitemap-index.xml; found ${JSON.stringify(localLocs)}`,
      );
      assert.ok(
        cityShards.length >= 1,
        `Expected sharded city sitemap(s) matching /sitemap-cities-<n>.xml in sitemap-index.xml; found ${JSON.stringify(localLocs)}`,
      );

      let totalPlayerUrls = 0;
      for (const loc of localLocs) {
        const sm = await http.getXml(baseUrl, loc);
        assert.equal(sm.status, 200, `${loc}: expected HTTP 200, got ${sm.status}`);
        assert.equal(sm.wellFormed, true, `${loc}: malformed XML: ${sm.xmlErrors.join('; ')}`);
        assert.equal(sm.rootTag, 'urlset', `${loc}: expected <urlset>, got <${sm.rootTag}>`);
        if (playerShards.includes(loc)) {
          totalPlayerUrls += sm.locs.length;
        }
      }
      assert.equal(
        totalPlayerUrls,
        indexablePlayers,
        `Player sitemap URL sum (${totalPlayerUrls}) !== /healthz indexablePlayers (${indexablePlayers})`,
      );

      const home = await http.getHtml(baseUrl, '/');
      assert.equal(home.status, 200, `Homepage /: expected HTTP 200, got ${home.status}`);
      assertNoBadStatTokens(home, '/');
      const homeVisible = stripScriptsAndStyles(home.text);
      for (const staleRe of [
        /14,200\+\s+indexed/i,
        /1,500\+\s+(?:verified\s+birth\s+cities|cricket\s+cities)/i,
        /850\+\s+cricket\s+schools/i,
        /120\+\s+ICC\s+Nations/i,
        /60\s+competitions\s*(?:&amp;|&)\s*830\+/i,
      ]) {
        assert.doesNotMatch(
          homeVisible,
          staleRe,
          `Homepage / still contains hardcoded stale nav/hero stat matching ${staleRe}`,
        );
      }
      assert.ok(
        formatNumberVariants(indexablePlayers).some((tok) => homeVisible.includes(tok)),
        `Homepage / hero stats missing live /healthz indexablePlayers (${indexablePlayers})`,
      );
      assert.ok(
        formatNumberVariants(hz.data.counts.competitions).some((tok) => homeVisible.includes(tok)),
        `Homepage / missing live /healthz competitions count (${hz.data.counts.competitions})`,
      );
    },
  }),
];

export default tests;
