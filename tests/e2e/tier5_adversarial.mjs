#!/usr/bin/env node
/**
 * Standalone Dual-Mode Tier 5 White-Box Adversarial Regression Suite.
 *
 * Covers every actionable Tier 5 fix end-to-end across HTTP SSR + read-only PostgreSQL 16:
 *   - T5-WEB-01..T5-WEB-14 (Web / SSR / Repository / Security / UI / Parity)
 *   - T5-DATA-01..T5-DATA-06 (Live DB integrity & audit Check 9.26 invariants)
 *
 * Strictly read-only DB (`default_transaction_read_only=on`), guaranteed SSR cleanup on exit.
 *
 * Usage:
 *   node tests/e2e/tier5_adversarial.mjs --mode <live|seed|both> --port <n> [--database-url <uri>]
 */
import assert from 'node:assert/strict';
import { createReadOnlyDb, DEFAULT_DATABASE_URL } from './lib/db.mjs';
import { startServer } from './lib/server.mjs';
import { decodeHtmlEntities, getCsv, getHtml, getPng, getText, getXml } from './lib/http.mjs';
import { runAuditScript } from './lib/cli.mjs';

function parseArgs(argv) {
  let mode = 'both';
  let port = 4748;
  let databaseUrl = process.env.DATABASE_URL || DEFAULT_DATABASE_URL;

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--mode' && argv[i + 1]) {
      mode = argv[++i];
    } else if (arg === '--port' && argv[i + 1]) {
      port = Number.parseInt(argv[++i], 10);
    } else if (arg === '--database-url' && argv[i + 1]) {
      databaseUrl = argv[++i];
    } else if (arg === '--help' || arg === '-h') {
      console.log('Usage: node tests/e2e/tier5_adversarial.mjs --mode <live|seed|both> --port <n>');
      process.exit(0);
    } else {
      console.error(`Unknown argument: ${arg}`);
      process.exit(2);
    }
  }

  if (!['live', 'seed', 'both'].includes(mode)) {
    console.error(`Invalid --mode "${mode}"; expected live | seed | both`);
    process.exit(2);
  }
  if (!Number.isInteger(port) || port < 1024 || port > 65534) {
    console.error(`Invalid --port "${port}"`);
    process.exit(2);
  }
  return { mode, port, databaseUrl };
}

function extractHrefs(html) {
  const out = [];
  const re = /href="([^"]+)"/gi;
  let m;
  while ((m = re.exec(html)) !== null) {
    out.push(decodeHtmlEntities(m[1]));
  }
  return out;
}

function assertOptionSelected(html, selectName, optionValue) {
  const selRe = new RegExp(`<select[^>]*name="${selectName}"[^>]*>([\\s\\S]*?)<\\/select>`, 'i');
  const selMatch = selRe.exec(html);
  assert.ok(selMatch, `Expected <select name="${selectName}"> in HTML`);
  const optRe = new RegExp(`<option[^>]*value="${optionValue}"[^>]*>`, 'i');
  const optMatch = optRe.exec(selMatch[1]);
  assert.ok(optMatch, `Expected <option value="${optionValue}"> in <select name="${selectName}">`);
  assert.ok(/\bselected\b/i.test(optMatch[0]), `Expected option value="${optionValue}" to be selected, got: ${optMatch[0]}`);
}

const TESTS = [
  // T5-WEB-01: All 10 pathway pages have zero 404 competition links (live & seed), and live national-a-tours-to-test has >=12 graduates
  {
    id: 'T5-E2E-WEB-01',
    modes: ['live', 'seed'],
    title: 'All 10 /pathways/<slug> pages have zero 404 competition links; Live national-a-tours-to-test matches PG16 (>=12 grads, 0.7 yrs)',
    async run({ baseUrl, mode, db }) {
      const idx = await getHtml(baseUrl, '/pathways');
      assert.equal(idx.status, 200);
      const pwHrefs = Array.from(new Set(extractHrefs(idx.text).filter((h) => /^\/pathways\/[a-z0-9-]+$/i.test(h))));
      assert.equal(pwHrefs.length, 10, `Expected 10 pathway links, got ${pwHrefs.length}`);

      for (const pwPath of pwHrefs) {
        const res = await getHtml(baseUrl, pwPath);
        assert.equal(res.status, 200, `Expected 200 for ${pwPath}`);
        const compLinks = Array.from(
          new Set(extractHrefs(res.text).filter((h) => /^\/competitions\/[a-z0-9-]+$/i.test(h))),
        );
        for (const compPath of compLinks) {
          const cres = await getText(baseUrl, compPath);
          assert.equal(cres.status, 200, `Broken competition link ${compPath} on ${pwPath} (${mode})`);
        }
      }

      if (mode === 'live') {
        const natA = await getHtml(baseUrl, '/pathways/national-a-tours-to-test');
        assert.equal(natA.status, 200);
        assert.ok(natA.text.includes('/competitions/national-a-tours'), 'Expected live /competitions/national-a-tours link');
        const [gradRes, mvRes] = await Promise.all([
          db.query(
            `SELECT COUNT(*)::int AS cnt
             FROM (
               SELECT DISTINCT ps1.person_id
               FROM player_seasons ps1
               JOIN competitions c1 ON c1.id = ps1.competition_id AND c1.slug = 'national-a-tours'
               JOIN player_seasons ps2 ON ps2.person_id = ps1.person_id
               JOIN competitions c2 ON c2.id = ps2.competition_id AND c2.slug = 'icc-world-test-championship'
             ) sub
             JOIN mv_player_career_summary pcs ON pcs.person_id = sub.person_id`,
          ),
          db.query(
            `SELECT avg_years_to_step_up
             FROM mv_competition_pathways
             WHERE from_slug = 'national-a-tours' AND to_slug = 'icc-world-test-championship'`,
          ),
        ]);
        const expectedGrads = Number(gradRes.rows[0].cnt);
        const expectedAvgYears = Number(mvRes.rows[0].avg_years_to_step_up);
        assert.ok(expectedGrads >= 12, `Expected >= 12 graduates in PG16, got ${expectedGrads}`);
        assert.ok(natA.text.includes(`${expectedGrads} Verified Graduates`), `Expected ${expectedGrads} Verified Graduates on page`);
        assert.ok(natA.text.includes(`Avg ${expectedAvgYears} Years Step-Up`), `Expected Avg ${expectedAvgYears} Years Step-Up on page`);

        const csv = await getCsv(baseUrl, '/exports/pathways.csv');
        assert.equal(csv.status, 200);
        const natARow = csv.rows.find((r) => r.pathway_slug === 'national-a-tours-to-test');
        assert.ok(natARow, 'Expected national-a-tours-to-test row in /exports/pathways.csv');
        assert.equal(Number(natARow.graduates_count), expectedGrads);
        assert.equal(Number(natARow.avg_years_to_step_up), expectedAvgYears);
      }
    },
  },

  // T5-WEB-02: /schools Page 1 & ?type=university have zero blank Notable Graduates rows
  {
    id: 'T5-E2E-WEB-02',
    modes: ['live'],
    title: 'Live /schools Page 1 and /schools?type=university have zero blank Notable Graduates cells (Oxford, Cambridge, Durham MCCU, Loughborough MCCU)',
    async run({ baseUrl }) {
      for (const url of ['/schools', '/schools?type=university']) {
        const res = await getHtml(baseUrl, url);
        assert.equal(res.status, 200);
        const tbodyMatch = /<tbody[^>]*>([\s\S]*?)<\/tbody>/i.exec(res.text);
        assert.ok(tbodyMatch, `Expected <tbody> on ${url}`);
        const rowMatches = [...tbodyMatch[1].matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/gi)];
        assert.ok(rowMatches.length > 0, `Expected rows on ${url}`);
        for (const rm of rowMatches) {
          const tdMatches = [...rm[1].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/gi)];
          const lastCell = tdMatches[tdMatches.length - 1]?.[1] ?? '';
          assert.ok(
            /href="\/players\/[^"]+"/.test(lastCell),
            `Blank Notable Graduates cell detected on ${url}: row=${rm[1].slice(0, 160)}`,
          );
        }
      }
      const uni = await getHtml(baseUrl, '/schools?type=university');
      for (const name of [
        'Oxford University Cricket Club',
        'Cambridge University Cricket Club',
        'Durham MCC University',
        'Loughborough MCC University',
      ]) {
        assert.ok(uni.text.includes(name), `Expected ${name} on /schools?type=university`);
      }
    },
  },

  // T5-WEB-03: JSON-LD script blocks contain zero unescaped < or </script> sequences and parse cleanly
  {
    id: 'T5-E2E-WEB-03',
    modes: ['live', 'seed'],
    title: 'JSON-LD blocks across core pages parse cleanly and contain zero raw < / > inside script text',
    async run({ baseUrl }) {
      for (const p of ['/', '/players/virat-kohli', '/competitions/indian-premier-league', '/nations/ind']) {
        const res = await getHtml(baseUrl, p);
        assert.equal(res.status, 200);
        assert.equal(res.jsonLdErrors.length, 0, `JSON-LD parse errors on ${p}: ${res.jsonLdErrors.join('; ')}`);
        assert.ok(res.jsonLd.length > 0, `Expected JSON-LD on ${p}`);
        const scriptRe = /<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi;
        let sm;
        while ((sm = scriptRe.exec(res.text)) !== null) {
          assert.ok(!sm[1].includes('<'), `Raw '<' found in JSON-LD script block on ${p}`);
          assert.ok(!sm[1].includes('>'), `Raw '>' found in JSON-LD script block on ${p}`);
        }
      }
    },
  },

  // T5-WEB-04: Control characters on /cities & /nations return 404, whitespace on sitemaps returns 400
  {
    id: 'T5-E2E-WEB-04',
    modes: ['live', 'seed'],
    title: 'Control chars on /cities & /nations (including /og.png) return 404 and padded sitemap page params return 400',
    async run({ baseUrl }) {
      const bad404 = [
        '/cities/mumbai%01',
        '/cities/mumbai%09',
        '/cities/mumbai%0a',
        '/cities/mumbai%1f',
        '/cities/mumbai%7f',
        '/cities/mumbai%01/og.png',
        '/nations/ind%09',
        '/nations/%09ind%0a',
        '/nations/ind%09/og.png',
      ];
      for (const path of bad404) {
        const res = await getText(baseUrl, path);
        assert.equal(res.status, 404, `Expected 404 for ${path}, got ${res.status}`);
      }

      const bad400 = [
        '/sitemap-players-%201%20.xml',
        '/sitemap-players-%091%0a.xml',
        '/sitemap-clubs-%201%20.xml',
        '/sitemap-cities-%201%20.xml',
      ];
      for (const path of bad400) {
        const res = await getXml(baseUrl, path);
        assert.equal(res.status, 400, `Expected 400 for ${path}, got ${res.status}`);
      }
    },
  },

  // T5-WEB-05: Sparse volume leaderboards never return zero-value rows; Seed vs Live qualification labels accurate
  {
    id: 'T5-E2E-WEB-05',
    modes: ['live', 'seed'],
    title: 'Volume leaderboards exclude 0-value rows and batting/bowling avg qualification labels match backend thresholds',
    async run({ baseUrl, mode }) {
      if (mode === 'live') {
        const sparse = await getHtml(baseUrl, '/leaderboards?format=first_class&metric=wickets&nation=NEP');
        assert.equal(sparse.status, 200);
        assert.ok(sparse.text.includes('Top 0 ·'), 'Expected Top 0 honest empty state for NEP first_class wickets');

        for (const metric of ['runs', 'wickets', 'matches', 'dismissals']) {
          const lb = await getHtml(baseUrl, `/leaderboards?format=first_class&metric=${metric}&nation=USA`);
          assert.equal(lb.status, 200);
          const colLabel =
            metric === 'runs'
              ? 'Runs'
              : metric === 'wickets'
                ? 'Wkts'
                : metric === 'matches'
                  ? 'Mat'
                  : 'Dis';
          const cellRe = new RegExp(`data-label="${colLabel}"[^>]*>\\s*<strong>([^<]+)<\\/strong>`, 'gi');
          let cm;
          while ((cm = cellRe.exec(lb.text)) !== null) {
            const num = Number(cm[1].replace(/,/g, ''));
            assert.ok(num > 0, `Expected positive ${metric} on leaderboard row, got ${cm[1]}`);
          }
        }
      }

      const batAvg = await getHtml(baseUrl, '/leaderboards?format=test&metric=batting_avg');
      assert.equal(batAvg.status, 200);
      if (mode === 'seed') {
        assert.ok(batAvg.text.includes('min 5 inns/matches &amp; 100 runs') || batAvg.text.includes('min 5 inns/matches & 100 runs'));
      } else {
        assert.ok(batAvg.text.includes('min 10 inns &amp; 200 runs') || batAvg.text.includes('min 10 inns & 200 runs'));
      }
    },
  },

  // T5-WEB-06: Live CSV cricinfo_key matches profile page for multi-cricinfo_key players
  {
    id: 'T5-E2E-WEB-06',
    modes: ['live'],
    title: 'Live /exports/players.csv cricinfo_key matches /players/<slug> for multi-key players (abhishek-sharma-f29185a1, aahan-achar-797f52cc)',
    async run({ baseUrl, db }) {
      const targetSlugs = ['abhishek-sharma-f29185a1', 'aahan-achar-797f52cc'];
      const expected = new Map();
      for (const slug of targetSlugs) {
        const res = await db.query(
          `SELECT (ARRAY_AGG(e.external_id ORDER BY e.created_at ASC, e.external_id ASC))[1] AS cid
           FROM person_external_ids e
           JOIN persons p ON p.id = e.person_id
           WHERE p.slug = $1 AND e.source_id = 'cricinfo_key'`,
          [slug],
        );
        const cid = String(res.rows[0]?.cid ?? '');
        assert.ok(cid.length > 0, `Expected cricinfo_key for ${slug}`);
        expected.set(slug, cid);

        const html = await getHtml(baseUrl, `/players/${slug}`);
        assert.equal(html.status, 200);
        assert.ok(html.text.includes(cid), `Expected profile /players/${slug} to show ${cid}`);
      }

      const csv = await getCsv(baseUrl, '/exports/players.csv');
      assert.equal(csv.status, 200);
      for (const slug of targetSlugs) {
        const row = csv.rows.find((r) => r.slug === slug);
        assert.ok(row, `Expected ${slug} in /exports/players.csv`);
        assert.equal(row.cricinfo_key, expected.get(slug), `CSV cricinfo_key mismatch for ${slug}`);
      }
    },
  },

  // T5-WEB-07: Large competition season (icc-t20-international/2026) is NOT truncated at 600
  {
    id: 'T5-E2E-WEB-07',
    modes: ['live'],
    title: 'Live /competitions/icc-t20-international/2026 displays exact untruncated Players Logged (> 600) and supports deep pagination',
    async run({ baseUrl, db }) {
      const cntRes = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM (
           SELECT DISTINCT ps.person_id, ps.team_id
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           WHERE c.slug = 'icc-t20-international' AND ps.season_label = '2026'
         ) s`,
      );
      const exactCount = Number(cntRes.rows[0].cnt);
      assert.ok(exactCount > 1000, `Expected > 1000 players in icc-t20-international/2026, got ${exactCount}`);

      const res = await getHtml(baseUrl, '/competitions/icc-t20-international/2026');
      assert.equal(res.status, 200);
      const formatted = new Intl.NumberFormat('en-US').format(exactCount);
      assert.ok(res.text.includes(`${formatted} Players Logged`), `Expected "${formatted} Players Logged" on page`);

      const lastPage = Math.ceil(exactCount / 50);
      const pRes = await getHtml(baseUrl, `/competitions/icc-t20-international/2026?page=${lastPage}`);
      assert.equal(pRes.status, 200);
    },
  },

  // T5-WEB-08: Country-name nation query params pre-select the matching dropdown option
  {
    id: 'T5-E2E-WEB-08',
    modes: ['live', 'seed'],
    title: 'Country-name ?nation=England / west+indies / india pre-select matching <option> on /players and /leaderboards',
    async run({ baseUrl }) {
      const checks = [
        ['/players?nation=England', 'ENG'],
        ['/players?nation=west+indies', 'WI'],
        ['/leaderboards?nation=England', 'ENG'],
        ['/leaderboards?nation=india', 'IND'],
      ];
      for (const [url, expectedCode] of checks) {
        const res = await getHtml(baseUrl, url);
        assert.equal(res.status, 200);
        assertOptionSelected(res.text, 'nation', expectedCode);
      }
    },
  },

  // T5-WEB-09: Season scorecard Top Run-Scorers & Top Wicket-Takers team links include ?comp=&season=
  {
    id: 'T5-E2E-WEB-09',
    modes: ['live', 'seed'],
    title: 'Season scorecard Top Run-Scorers & Top Wicket-Takers team links include ?comp=&season=',
    async run({ baseUrl, mode }) {
      const paths =
        mode === 'live'
          ? ['/competitions/indian-premier-league/2024', '/competitions/county-championship/2025']
          : ['/competitions/indian-premier-league/2024'];

      for (const path of paths) {
        const res = await getHtml(baseUrl, path);
        assert.equal(res.status, 200);
        const teamHrefs = extractHrefs(res.text).filter((h) => h.startsWith('/teams/'));
        assert.ok(teamHrefs.length > 0, `Expected /teams/ links on ${path}`);
        for (const href of teamHrefs) {
          assert.ok(
            href.includes('?comp=') && href.includes('&season='),
            `Team link on ${path} missing ?comp=&season=: ${href}`,
          );
        }
      }
    },
  },

  // T5-WEB-10: /players?q=MS+Dhoni recalls ms-dhoni-4a8a2e3b via person_aliases while XSS returns 0
  {
    id: 'T5-E2E-WEB-10',
    modes: ['live'],
    title: 'Live /players?q=MS+Dhoni recalls ms-dhoni-4a8a2e3b via person_aliases and rejects XSS payloads with 0 results',
    async run({ baseUrl }) {
      const dhoni = await getHtml(baseUrl, '/players?q=MS+Dhoni');
      assert.equal(dhoni.status, 200);
      assert.ok(dhoni.text.includes('/players/ms-dhoni-4a8a2e3b'), 'Expected ms-dhoni-4a8a2e3b on /players?q=MS+Dhoni');

      const xss = await getHtml(baseUrl, '/players?q=%22%3E%3Cscript%3Ealert(1)%3C/script%3E');
      assert.equal(xss.status, 200);
      assert.ok(xss.text.includes('Verified Cricketers Directory (0)'), 'Expected 0 results for XSS query');
    },
  },

  // T5-WEB-12: 0-ball diamond duck player renders Ball-by-ball breakdown & Ducks 1
  {
    id: 'T5-E2E-WEB-12',
    modes: ['live'],
    title: 'Live /players/mahani-ahyar-c2386b11 surfaces 0-ball diamond duck (Ball-by-ball breakdown & Ducks 1)',
    async run({ baseUrl }) {
      const res = await getHtml(baseUrl, '/players/mahani-ahyar-c2386b11');
      assert.equal(res.status, 200);
      assert.ok(res.text.includes('Ball-by-ball breakdown'), 'Expected Ball-by-ball breakdown details on mahani-ahyar-c2386b11');
      assert.ok(res.text.includes('Ducks 1'), 'Expected Ducks 1 pill on mahani-ahyar-c2386b11');
    },
  },

  // T5-WEB-13: /competitions?format=invalid&gender=invalid&tier=99 sanitizes params to full list
  {
    id: 'T5-E2E-WEB-13',
    modes: ['live', 'seed'],
    title: '/competitions?format=invalid&gender=invalid&tier=99 sanitizes invalid params and shows full competition directory',
    async run({ baseUrl }) {
      const base = await getHtml(baseUrl, '/competitions');
      assert.equal(base.status, 200);
      const mBase = /Global Cricket Competitions \((\d+) of (\d+)\)/.exec(base.text);
      assert.ok(mBase, 'Expected competitions count heading');
      const totalComps = Number(mBase[2]);
      assert.ok(totalComps > 0);

      const inv = await getHtml(baseUrl, '/competitions?format=invalid&gender=invalid&tier=99');
      assert.equal(inv.status, 200);
      assert.ok(
        inv.text.includes(`Global Cricket Competitions (${totalComps} of ${totalComps})`),
        `Expected sanitized full list (${totalComps} of ${totalComps})`,
      );
    },
  },

  // T5-WEB-14: /compare/og.png with archive-only legend Don Bradman vs Virat Kohli renders valid 1200x630 PNG
  {
    id: 'T5-E2E-WEB-14',
    modes: ['live'],
    title: 'Live /compare/og.png?a=dg-bradman-73d630e7&b=virat-kohli returns valid 1200x630 PNG (>5000 bytes)',
    async run({ baseUrl }) {
      const png = await getPng(baseUrl, '/compare/og.png?a=dg-bradman-73d630e7&b=virat-kohli');
      assert.equal(png.status, 200);
      assert.equal(png.headers['content-type'], 'image/png');
      assert.equal(png.validOgDimensions, true);
      assert.ok(png.byteLength > 5000, `Expected PNG > 5000 bytes, got ${png.byteLength}`);
    },
  },

  // T5-DATA-01..06 & T5-DATA-R1..R3: Live read-only PG16 invariants & audit-data-capture.py Check 9.26
  {
    id: 'T5-E2E-DATA-INVARIANTS',
    modes: ['live'],
    title: 'Live PG16 enforces 0 format mismatches, 0 impossible career totals (incl. 10w>5w), 0 cross-person archive & wiki-stint source_urls, clean Austin Waugh & 11 restored names, and audit Check 9.26 passes with 0 VIOLATIONS',
    async run({ db, databaseUrl }) {
      const fmtRes = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM player_seasons ps JOIN competitions c ON c.id = ps.competition_id WHERE ps.format <> c.format`,
      );
      assert.equal(Number(fmtRes.rows[0].cnt), 0, 'Expected 0 ps.format <> c.format rows');

      const impRes = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM player_career_totals
         WHERE (five_wickets > 0 AND (wickets IS NULL OR five_wickets * 5 > wickets))
            OR (ten_wickets > 0 AND (wickets IS NULL OR ten_wickets * 10 > wickets))
            OR (ten_wickets > 0 AND five_wickets IS NOT NULL AND ten_wickets > five_wickets)
            OR (hundreds > 0 AND ((runs IS NOT NULL AND hundreds * 100 > runs) OR hundreds > matches * 2))
            OR (fifties > 0 AND ((runs IS NOT NULL AND fifties * 50 > runs) OR fifties > matches * 2))
            OR (hundreds IS NOT NULL AND fifties IS NOT NULL AND (hundreds + fifties) > matches * 2)`,
      );
      assert.equal(Number(impRes.rows[0].cnt), 0, 'Expected 0 mathematically impossible player_career_totals rows');

      const dupUrlRes = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM (
           SELECT source_url FROM player_career_totals
           WHERE source_url IS NOT NULL AND source_url <> ''
           GROUP BY source_url HAVING COUNT(DISTINCT person_id) > 1
         ) d`,
      );
      assert.equal(Number(dupUrlRes.rows[0].cnt), 0, 'Expected 0 cross-person duplicate source_url in player_career_totals');

      const dupWikiStintRes = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM (
           SELECT source_url FROM player_seasons
           WHERE source_id = 'wikipedia'
             AND source_url IS NOT NULL
             AND source_url <> ''
             AND source_url <> 'https://en.wikipedia.org'
           GROUP BY source_url HAVING COUNT(DISTINCT person_id) > 1
         ) d`,
      );
      assert.equal(Number(dupWikiStintRes.rows[0].cnt), 0, 'Expected 0 cross-person duplicate source_url in wikipedia player_seasons');

      const waughU19 = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM player_seasons ps
         JOIN persons p ON p.id = ps.person_id
         JOIN competitions c ON c.id = ps.competition_id
         WHERE p.slug = 'sr-waugh-622dee94' AND c.slug = 'icc-u19-world-cup'`,
      );
      assert.equal(Number(waughU19.rows[0].cnt), 0, 'Expected 0 U19 rows for Steve Waugh');

      const austinPct = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM player_career_totals pct
         JOIN persons p ON p.id = pct.person_id
         WHERE p.slug = 'austin-waugh-q47308244'`,
      );
      assert.equal(Number(austinPct.rows[0].cnt), 0, 'Expected 0 Steve Waugh archive rows on austin-waugh-q47308244');

      const austinWikiStints = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM player_seasons ps
         JOIN persons p ON p.id = ps.person_id
         WHERE p.slug = 'austin-waugh-q47308244' AND ps.source_id = 'wikipedia'`,
      );
      assert.equal(Number(austinWikiStints.rows[0].cnt), 0, 'Expected 0 wikipedia player_seasons on austin-waugh-q47308244');

      const austinBadAlias = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM person_aliases pa
         JOIN persons p ON p.id = pa.person_id
         WHERE p.slug = 'austin-waugh-q47308244' AND pa.alias_name = 'Stephen Rodger Waugh'`,
      );
      assert.equal(Number(austinBadAlias.rows[0].cnt), 0, 'Expected 0 Stephen Rodger Waugh alias on austin-waugh-q47308244');

      const stevePct = await db.query(
        `SELECT COUNT(*)::int AS cnt FROM player_career_totals pct
         JOIN persons p ON p.id = pct.person_id
         WHERE p.slug = 'sr-waugh-622dee94'`,
      );
      assert.equal(Number(stevePct.rows[0].cnt), 4, 'Canonical owner sr-waugh-622dee94 must retain all 4 archive rows');

      const expectedRestoredNames = {
        'f-roques-q3780345': 'F. Roques',
        'l-green-q24266498': 'L. Green',
        'j-brooks-q6104864': 'J. Brooks',
        'h-sutcliffe-q24266608': 'H. Sutcliffe',
        'j-adlam-q16151146': 'J. Adlam',
        'g-e-baker-q16153422': 'G. E. Baker',
        'p-girton-q16199012': 'P. Girton',
        'e-hogg-q16224347': 'E. Hogg',
        'j-knill-q16224610': 'J. Knill',
        'g-wright-q16849785': 'G. Wright',
        'm-balagalla-q6712429': 'M. Balagalla',
      };
      const restoredSlugs = Object.keys(expectedRestoredNames);
      const restoredRes = await db.query(
        `SELECT slug, full_name FROM persons WHERE slug = ANY($1::text[])`,
        [restoredSlugs],
      );
      assert.equal(restoredRes.rows.length, restoredSlugs.length, 'Expected all 11 restored persons rows to exist');
      for (const row of restoredRes.rows) {
        assert.equal(
          row.full_name,
          expectedRestoredNames[row.slug],
          `Expected restored full_name for ${row.slug}`,
        );
      }

      // T5-DATA-R1b: Verify pre-fix blocked-redirect bio/club/role contamination is cleared while preserving Wikidata-backed fields
      const bioSlugs = [
        'h-sutcliffe-q24266608',
        'austin-waugh-q47308244',
        'rishav-3e47a8f8',
        'arslan-anwar-9e894c5a',
        'sunny-kashyap-73d49fe6',
        'umar-alam-f55016e8',
        'sadiq-kirmani-q21872569',
      ];
      const bioRes = await db.query(
        `SELECT slug, to_char(birth_date, 'YYYY-MM-DD') AS dob, birth_city, birth_region, origin_club_id, role
         FROM persons WHERE slug = ANY($1::text[])`,
        [bioSlugs],
      );
      assert.equal(bioRes.rows.length, bioSlugs.length, 'Expected all 7 T5-DATA-R1b checked persons to exist');
      const bySlug = Object.fromEntries(bioRes.rows.map((r) => [r.slug, r]));

      assert.equal(bySlug['h-sutcliffe-q24266608'].dob, null, 'h-sutcliffe-q24266608 birth_date must be NULL');
      assert.equal(bySlug['h-sutcliffe-q24266608'].birth_city, null, 'h-sutcliffe-q24266608 birth_city must be NULL');
      assert.equal(bySlug['h-sutcliffe-q24266608'].birth_region, null, 'h-sutcliffe-q24266608 birth_region must be NULL');
      assert.equal(bySlug['h-sutcliffe-q24266608'].origin_club_id, null, 'h-sutcliffe-q24266608 origin_club_id must be NULL');
      assert.equal(bySlug['h-sutcliffe-q24266608'].role, 'all_rounder', 'h-sutcliffe-q24266608 role must be all_rounder');

      assert.equal(bySlug['austin-waugh-q47308244'].birth_city, null, 'austin-waugh-q47308244 birth_city must be NULL');
      assert.equal(bySlug['austin-waugh-q47308244'].birth_region, null, 'austin-waugh-q47308244 birth_region must be NULL');
      assert.equal(bySlug['austin-waugh-q47308244'].dob, '1999-11-11', 'austin-waugh-q47308244 must preserve Wikidata DOB 1999-11-11');
      assert.equal(bySlug['austin-waugh-q47308244'].role, 'all_rounder', 'austin-waugh-q47308244 role must be all_rounder');

      assert.equal(bySlug['rishav-3e47a8f8'].birth_city, null, 'rishav-3e47a8f8 birth_city must be NULL');
      assert.equal(bySlug['rishav-3e47a8f8'].birth_region, null, 'rishav-3e47a8f8 birth_region must be NULL');
      assert.equal(bySlug['rishav-3e47a8f8'].dob, '1996-02-03', 'rishav-3e47a8f8 must preserve Wikidata DOB 1996-02-03');
      assert.equal(bySlug['rishav-3e47a8f8'].role, 'batter', 'rishav-3e47a8f8 must preserve Cricsheet role batter');

      assert.equal(bySlug['arslan-anwar-9e894c5a'].dob, null, 'arslan-anwar-9e894c5a birth_date must be NULL');
      assert.equal(bySlug['arslan-anwar-9e894c5a'].birth_city, null, 'arslan-anwar-9e894c5a birth_city must be NULL');
      assert.equal(bySlug['arslan-anwar-9e894c5a'].birth_region, null, 'arslan-anwar-9e894c5a birth_region must be NULL');

      assert.equal(bySlug['sunny-kashyap-73d49fe6'].dob, null, 'sunny-kashyap-73d49fe6 birth_date must be NULL');
      assert.equal(bySlug['sunny-kashyap-73d49fe6'].birth_city, null, 'sunny-kashyap-73d49fe6 birth_city must be NULL');
      assert.equal(bySlug['sunny-kashyap-73d49fe6'].birth_region, null, 'sunny-kashyap-73d49fe6 birth_region must be NULL');

      assert.equal(bySlug['umar-alam-f55016e8'].birth_city, null, 'umar-alam-f55016e8 birth_city must be NULL');
      assert.equal(bySlug['umar-alam-f55016e8'].birth_region, null, 'umar-alam-f55016e8 birth_region must be NULL');

      assert.equal(bySlug['sadiq-kirmani-q21872569'].role, 'all_rounder', 'sadiq-kirmani-q21872569 role must be all_rounder');
      assert.equal(bySlug['sadiq-kirmani-q21872569'].dob, '1989-05-21', 'sadiq-kirmani-q21872569 must preserve Wikidata DOB 1989-05-21');
      assert.equal(bySlug['sadiq-kirmani-q21872569'].birth_city, 'Bengaluru', 'sadiq-kirmani-q21872569 must preserve Wikidata birth_city Bengaluru');

      const audit = await runAuditScript({ databaseUrl });
      assert.equal(audit.exitCode, 0, `audit-data-capture.py failed:\n${audit.stderr}\n${audit.stdout.slice(-1000)}`);
      assert.ok(audit.stdout.includes('9.26 Tier 5 Integrity Guard'), 'Expected Check 9.26 output in audit-data-capture.py');
      assert.ok(audit.stdout.includes('dup_wiki_stint_urls=0'), 'Expected dup_wiki_stint_urls=0 in Check 9.26');
      assert.ok(audit.stdout.includes('0 VIOLATIONS'), 'Expected 0 VIOLATIONS in audit-data-capture.py');
    },
  },
];

async function runMode(targetMode, port, databaseUrl) {
  const server = await startServer({ mode: targetMode, port, databaseUrl });
  let db = null;
  let passed = 0;
  let failed = 0;

  try {
    if (targetMode === 'live') {
      db = await createReadOnlyDb(databaseUrl);
    }

    const applicable = TESTS.filter((t) => t.modes.includes(targetMode));
    for (const t of applicable) {
      const start = Date.now();
      try {
        await t.run({ baseUrl: server.baseUrl, mode: targetMode, db, databaseUrl });
        passed += 1;
        console.log(`PASS [${targetMode}] ${t.id} (${Date.now() - start}ms) — ${t.title}`);
      } catch (err) {
        failed += 1;
        console.error(`FAIL [${targetMode}] ${t.id} (${Date.now() - start}ms) — ${t.title}`);
        console.error(`  ${err?.stack || err?.message || err}`);
      }
    }

    const logs = server.getLogs();
    if (logs.stderr.trim().length > 0) {
      failed += 1;
      console.error(`FAIL [${targetMode}] SERVER-STDERR — Non-empty SSR stderr:\n${logs.stderr.slice(-1000)}`);
    }
  } finally {
    if (db) await db.close().catch(() => {});
    await server.stop().catch(() => {});
  }

  return { passed, failed };
}

async function main() {
  const { mode, port, databaseUrl } = parseArgs(process.argv.slice(2));
  let totalPassed = 0;
  let totalFailed = 0;

  if (mode === 'live' || mode === 'both') {
    const r = await runMode('live', port, databaseUrl);
    totalPassed += r.passed;
    totalFailed += r.failed;
  }
  if (mode === 'seed' || mode === 'both') {
    const seedPort = mode === 'both' ? port + 1 : port;
    const r = await runMode('seed', seedPort, databaseUrl);
    totalPassed += r.passed;
    totalFailed += r.failed;
  }

  console.log(`\nTier 5 Adversarial E2E Summary: ${totalPassed} passed, ${totalFailed} failed`);
  process.exit(totalFailed === 0 && totalPassed > 0 ? 0 : 1);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
