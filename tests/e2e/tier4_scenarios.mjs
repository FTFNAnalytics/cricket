import assert from 'node:assert/strict';
import { decodeHtmlEntities } from './lib/http.mjs';
import { defineTest } from './lib/registry.mjs';
import { findFreePort, startServer } from './lib/server.mjs';

function stripScriptsAndStyles(html) {
  return String(html || '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, ' ');
}

function stripHtmlTags(html) {
  return decodeHtmlEntities(stripScriptsAndStyles(html).replace(/<[^>]+>/g, ' '))
    .replace(/&rsquo;/gi, '\u2019')
    .replace(/&lsquo;/gi, '\u2018')
    .replace(/&ndash;/gi, '\u2013')
    .replace(/&mdash;/gi, '\u2014')
    .replace(/\s+/g, ' ')
    .trim();
}

function assertNoBadStatTokens(page, label) {
  const visible = stripScriptsAndStyles(page.text);
  assert.doesNotMatch(
    visible,
    /\bNaN\b|\bInfinity\b|\bundefined\b/,
    `${label}: rendered HTML leaked NaN, Infinity, or undefined`,
  );
  assert.equal(
    page.jsonLdErrors.length,
    0,
    `${label}: malformed JSON-LD blocks: ${JSON.stringify(page.jsonLdErrors)}`,
  );
  const ldStr = JSON.stringify(page.jsonLd);
  assert.doesNotMatch(ldStr, /\bNaN\b|\bInfinity\b/, `${label}: JSON-LD leaked NaN or Infinity`);
}

function assertNoindex(page, label) {
  assert.ok(
    typeof page.robots === 'string' && page.robots.toLowerCase().includes('noindex'),
    `${label}: expected robots meta containing noindex, got ${JSON.stringify(page.robots)}`,
  );
}

function assertIndexable(page, label) {
  assert.ok(
    !page.robots || !page.robots.toLowerCase().includes('noindex'),
    `${label}: expected indexable page (no noindex), got robots=${JSON.stringify(page.robots)}`,
  );
}

function assertValidOgPng(png, label) {
  assert.equal(png.status, 200, `${label}: expected HTTP 200, got ${png.status}`);
  assert.match(
    png.headers['content-type'] || '',
    /image\/png/i,
    `${label}: expected Content-Type image/png, got ${png.headers['content-type']}`,
  );
  assert.equal(
    png.validOgDimensions,
    true,
    `${label}: expected valid 1200x630 PNG, got ${png.width}x${png.height} (sig=${png.validSignature})`,
  );
  assert.ok(
    png.byteLength > 5000,
    `${label}: expected non-trivial OG PNG (>5000 bytes), got ${png.byteLength}`,
  );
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

function includesNumberVariant(text, n) {
  const s = String(text || '');
  const isDecimal = String(n).includes('.');
  const leftBound = '(?<![\\d,.])';
  const rightBound = isDecimal ? '(?![\\d,])' : '(?!\\.\\d)(?![\\d,])';
  return formatNumberVariants(n).some((variant) => {
    const escaped = variant.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp(`${leftBound}${escaped}${rightBound}`).test(s);
  });
}

function extractAllTbodies(html) {
  return [...String(html || '').matchAll(/<tbody\b[^>]*>([\s\S]*?)<\/tbody>/gi)].map((m) => m[1]);
}

function extractTbodyHtml(html) {
  const match = /<tbody\b[^>]*>([\s\S]*?)<\/tbody>/i.exec(String(html || ''));
  return match ? match[1] : '';
}

function extractEntityLinks(html, prefix) {
  const escaped = prefix.replace(/\//g, '\\/');
  const re = new RegExp(`href=["'](${escaped}[a-z0-9-]+)(?:[?#][^"']*)?["']`, 'gi');
  const found = new Set();
  let m;
  while ((m = re.exec(String(html || ''))) !== null) {
    found.add(m[1].toLowerCase());
  }
  return found;
}

function extractOrderedEntitySlugs(html, prefix) {
  const escaped = prefix.replace(/\//g, '\\/');
  const re = new RegExp(`href=["']${escaped}([a-z0-9-]+)(?:[?#][^"']*)?["']`, 'gi');
  const ordered = [];
  const seen = new Set();
  let m;
  while ((m = re.exec(String(html || ''))) !== null) {
    const slug = m[1].toLowerCase();
    if (!seen.has(slug)) {
      seen.add(slug);
      ordered.push(slug);
    }
  }
  return ordered;
}

function findTableByHeaders(html, headerRegexes, excludeHeaderRegexes = []) {
  const tables = [...String(html || '').matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)];
  for (const match of tables) {
    const tableHtml = match[0];
    const theadMatch = /<thead\b[^>]*>([\s\S]*?)<\/thead>/i.exec(tableHtml);
    const headerScope = theadMatch
      ? stripHtmlTags(theadMatch[1])
      : stripHtmlTags((/<tr\b[^>]*>[\s\S]*?<\/tr>/i.exec(tableHtml) || [''])[0]);
    if (
      headerRegexes.every((re) => re.test(headerScope)) &&
      excludeHeaderRegexes.every((re) => !re.test(headerScope))
    ) {
      return tableHtml;
    }
  }
  return null;
}

function findCareerSummaryTable(html) {
  return findTableByHeaders(html, [/Format/i, /Mat/i, /Runs/i], [/Competition/i, /\bTeam\b/i]);
}

function extractRowMatchingText(tableHtml, rowRegex) {
  const tbodies = extractAllTbodies(tableHtml);
  const sources = tbodies.length > 0 ? tbodies : [String(tableHtml || '')];
  for (const src of sources) {
    const rows = [...src.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)];
    for (const m of rows) {
      if (rowRegex.test(stripHtmlTags(m[1]))) {
        return m[0];
      }
    }
  }
  return null;
}

function extractSeasonTableTbody(html) {
  const seasonTable = findTableByHeaders(html, [/Competition/i, /Season/i]);
  if (seasonTable) {
    return extractTbodyHtml(seasonTable);
  }
  const tbodies = extractAllTbodies(html);
  for (const tb of tbodies) {
    if (/href=["']\/competitions\//i.test(tb)) {
      return tb;
    }
  }
  return tbodies.length > 0 ? tbodies[tbodies.length - 1] : '';
}

function extractHeaderBeforeFirstTable(html) {
  const visible = stripScriptsAndStyles(html);
  const idx = visible.search(/<table\b/i);
  return idx === -1 ? visible : visible.slice(0, idx);
}

/**
 * Shared pilot-seed auditor verification contract used by T4-08 across
 * `--mode seed`, `--mode live` (ephemeral seed server), and `--mode both` (reused seedBaseUrl).
 */
async function verifySeedAuditorContract(seedBaseUrl, http, fixtures) {
  // 1. /healthz seed counts
  const hz = await http.getJson(seedBaseUrl, '/healthz');
  assert.equal(hz.status, 200, `[seed] /healthz expected HTTP 200, got ${hz.status}`);
  assert.equal(hz.data?.ok, true, '[seed] /healthz ok must be true');
  assert.ok(
    ['seed', 'pilot-seed'].includes(hz.data?.backend),
    `[seed] expected backend seed/pilot-seed, got ${hz.data?.backend}`,
  );
  assert.equal(Number(hz.data?.counts?.indexablePlayers), 41, `[seed] expected 41 indexablePlayers, got ${hz.data?.counts?.indexablePlayers}`);
  assert.equal(Number(hz.data?.counts?.totalPlayers), 42, `[seed] expected 42 totalPlayers, got ${hz.data?.counts?.totalPlayers}`);
  assert.equal(Number(hz.data?.counts?.competitions), 28, `[seed] expected 28 competitions, got ${hz.data?.counts?.competitions}`);
  assert.equal(Number(hz.data?.counts?.teams), 66, `[seed] expected 66 teams, got ${hz.data?.counts?.teams}`);

  // 2. /coverage 4 distinct status buckets
  const cov = await http.getHtml(seedBaseUrl, '/coverage');
  assert.equal(cov.status, 200, '[seed] /coverage expected HTTP 200');
  assertIndexable(cov, '[seed] /coverage');
  assertNoBadStatTokens(cov, '[seed] /coverage');
  const covVis = stripHtmlTags(cov.text);
  assert.doesNotMatch(covVis, /Roster\s+Only\s*\/\s*Planned/i, '[seed] /coverage collapsed Roster Only / Planned');
  for (const re of [/Full\s+Stats/i, /Matchday\s+Sheets/i, /Roster\s+Only/i, /\bPlanned\b/i]) {
    assert.match(covVis, re, `[seed] /coverage missing distinct status label ${re}`);
  }

  // 3. /methodology & /data-sources
  const meth = await http.getHtml(seedBaseUrl, '/methodology');
  assert.equal(meth.status, 200, '[seed] /methodology expected HTTP 200');
  assertIndexable(meth, '[seed] /methodology');
  assertNoBadStatTokens(meth, '[seed] /methodology');

  const ds = await http.getHtml(seedBaseUrl, '/data-sources');
  assert.equal(ds.status, 200, '[seed] /data-sources expected HTTP 200');
  assertIndexable(ds, '[seed] /data-sources');
  assertNoBadStatTokens(ds, '[seed] /data-sources');
  const dsVis = stripHtmlTags(ds.text);
  assert.match(dsVis, /Cricsheet/i, '[seed] /data-sources missing Cricsheet');
  assert.match(dsVis, /CC-BY/i, '[seed] /data-sources missing CC-BY');
  assert.match(dsVis, /Wikidata/i, '[seed] /data-sources missing Wikidata');
  assert.match(dsVis, /CC0/i, '[seed] /data-sources missing CC0');
  assert.match(dsVis, /Wikipedia|Wikimedia/i, '[seed] /data-sources missing Wikipedia/Wikimedia');
  assert.match(dsVis, /CC-BY-SA/i, '[seed] /data-sources missing CC-BY-SA');

  // 4. Core site pages in seed mode
  const home = await http.getHtml(seedBaseUrl, '/');
  assert.equal(home.status, 200);
  assertNoBadStatTokens(home, '[seed] /');
  assert.ok(includesNumberVariant(stripHtmlTags(home.text), 41), '[seed] / missing 41 indexable count');

  const dir = await http.getHtml(seedBaseUrl, '/players');
  assert.equal(dir.status, 200);
  assertNoBadStatTokens(dir, '[seed] /players');
  assert.ok(!dir.text.includes(`/players/${fixtures.STUB_PLAYER.slug}`), '[seed] /players leaked stub');

  const kohli = await http.getHtml(seedBaseUrl, '/players/virat-kohli');
  assert.equal(kohli.status, 200);
  assertNoBadStatTokens(kohli, '[seed] /players/virat-kohli');
  assert.ok(
    findCareerSummaryTable(kohli.text),
    '[seed] /players/virat-kohli missing Career Summary by Format table',
  );
  const kohliTest = await http.getHtml(seedBaseUrl, '/players/virat-kohli?format=test');
  assert.equal(kohliTest.status, 200);
  assertNoBadStatTokens(kohliTest, '[seed] /players/virat-kohli?format=test');

  const cmp = await http.getHtml(seedBaseUrl, '/compare?a=virat-kohli&b=rashid-khan');
  assert.equal(cmp.status, 200);
  assertNoBadStatTokens(cmp, '[seed] /compare?a=virat-kohli&b=rashid-khan');

  const csv = await http.getCsv(seedBaseUrl, '/exports/players.csv');
  assert.equal(csv.status, 200);
  assert.equal(csv.parseErrors.length, 0, `[seed] CSV parse errors: ${csv.parseErrors.join('; ')}`);
  assert.equal(csv.rows.length, 41, `[seed] CSV expected 41 rows, got ${csv.rows.length}`);
  assert.ok(
    !csv.rows.some((r) => r.slug === fixtures.STUB_PLAYER.slug),
    '[seed] /exports/players.csv leaked stub',
  );

  // 5. Stub noindex contract in seed mode
  const stub = await http.getHtml(seedBaseUrl, `/players/${fixtures.STUB_PLAYER.slug}`);
  assert.equal(stub.status, 200);
  assertNoindex(stub, `[seed] /players/${fixtures.STUB_PLAYER.slug}`);
  assert.match(
    stripHtmlTags(stub.text),
    /Tier\s+D|unverified|stub|noindex/i,
    '[seed] stub profile missing Tier D / unverified notice',
  );

  const smIndex = await http.getXml(seedBaseUrl, '/sitemap-index.xml');
  assert.equal(smIndex.status, 200);
  assert.equal(smIndex.wellFormed, true);
  const playerShards = smIndex.locs
    .map((l) => http.toLocalPath(l))
    .filter((p) => /^\/sitemap-players-\d+\.xml$/.test(p));
  assert.ok(playerShards.length >= 1, '[seed] expected >= 1 player sitemap shard');
  for (const shard of playerShards) {
    const sm = await http.getXml(seedBaseUrl, shard);
    assert.equal(sm.status, 200);
    assert.equal(sm.wellFormed, true);
    assert.ok(
      !sm.locs.some((l) => l.includes(fixtures.STUB_PLAYER.slug)),
      `[seed] ${shard} leaked stub ${fixtures.STUB_PLAYER.slug}`,
    );
  }
}

export const tests = [
  // =========================================================================
  // T4-01 — Test Cricket Historian: Pre-2001 Legends & Archive Boundary
  // =========================================================================
  defineTest({
    id: 'T4-01',
    tier: 4,
    feature: ['F1', 'F5', 'F8', 'F10'],
    title: 'Test Cricket Historian — Pre-2001 Legends, Career Archive Boundary, Cap #187 & Head-to-Head Compare',
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      // 1. Typeahead Search Discovery (/api/search.json?type=player)
      const bradmanHit = await fixtures.resolvePlayerBySearch(baseUrl, 'Don Bradman', /Bradman/i, { limit: 10 });
      assert.ok(bradmanHit, 'Search "Don Bradman" returned no matching player hit');
      assert.equal(bradmanHit.item.type, 'player');
      assert.ok(bradmanHit.href.startsWith('/players/'));
      const bradmanSlug = bradmanHit.slug;

      const tendulkarHit = await fixtures.resolvePlayerBySearch(
        baseUrl,
        'Sachin Tendulkar',
        /Sachin.*Tendulkar/i,
        { limit: 10 },
      );
      assert.ok(tendulkarHit, 'Search "Sachin Tendulkar" returned no expanded-name player hit');
      assert.equal(tendulkarHit.item.type, 'player');
      assert.ok(tendulkarHit.href.startsWith('/players/'));
      const tendulkarSlug = tendulkarHit.slug;

      // Cross-check DB external IDs for discovered slugs
      const bIds = await db.rows(
        `SELECT pei.source_id, pei.external_id
         FROM persons p
         JOIN person_external_ids pei ON pei.person_id = p.id
         WHERE p.slug = $1`,
        [bradmanSlug],
      );
      assert.ok(
        bIds.some(
          (r) =>
            (r.source_id === 'cricsheet' && r.external_id === '73d630e7') ||
            (r.source_id === 'cricinfo_key' && r.external_id === '4188'),
        ),
        `Discovered slug "${bradmanSlug}" does not match Don Bradman external IDs (73d630e7 / 4188)`,
      );

      const tIds = await db.rows(
        `SELECT pei.source_id, pei.external_id
         FROM persons p
         JOIN person_external_ids pei ON pei.person_id = p.id
         WHERE p.slug = $1`,
        [tendulkarSlug],
      );
      assert.ok(
        tIds.some((r) => r.source_id === 'cricsheet' && r.external_id === 'd2c2b2d5'),
        `Discovered slug "${tendulkarSlug}" does not match Sachin Tendulkar cricsheet hex d2c2b2d5`,
      );

      // 2. Pre-2001 Archive-Only Legend Profile (Don Bradman)
      const bPage = await http.getHtml(baseUrl, `/players/${bradmanSlug}`);
      assert.equal(bPage.status, 200);
      assertIndexable(bPage, `/players/${bradmanSlug}`);
      assertNoBadStatTokens(bPage, `/players/${bradmanSlug}`);
      assert.ok(hasJsonLdType(bPage.jsonLd, 'Person'), `/players/${bradmanSlug} missing Person JSON-LD`);
      const bVis = stripHtmlTags(bPage.text);
      assert.match(bVis, /Career\s+(?:Summary\s+)?Archive/i, 'Bradman profile missing Career Archive section');
      assert.match(bVis, /99\.94/, 'Bradman profile missing 99.94 batting average');
      assert.match(bVis, /6,?996/, 'Bradman profile missing 6,996 Test runs');
      assert.ok(includesNumberVariant(bVis, 52), 'Bradman profile missing 52 Tests');
      assert.match(bVis, /Wikipedia/i, 'Bradman profile missing Wikipedia attribution');
      assert.match(bVis, /20\d{2}-\d{2}-\d{2}|as of/i, 'Bradman profile missing archive as_of_date');

      const bMv = await db.one(
        `SELECT person_id, full_stats_stints, matchday_stints, total_matches, total_runs, total_wickets,
                has_career_archive, is_indexable
         FROM mv_player_career_summary
         WHERE slug = $1`,
        [bradmanSlug],
      );
      assert.equal(Number(bMv.full_stats_stints), 0, `Bradman must have 0 full_stats_stints, got ${bMv.full_stats_stints}`);
      assert.equal(Number(bMv.matchday_stints), 0, `Bradman must have 0 matchday_stints, got ${bMv.matchday_stints}`);
      assert.equal(Number(bMv.total_matches), 0, `Bradman must have 0 total_matches, got ${bMv.total_matches}`);
      assert.equal(Number(bMv.total_runs), 0, `Bradman must have 0 total_runs, got ${bMv.total_runs}`);
      assert.equal(Number(bMv.total_wickets), 0, `Bradman must have 0 total_wickets, got ${bMv.total_wickets}`);
      assert.equal(bMv.has_career_archive, true);
      assert.equal(bMv.is_indexable, true);

      const bradmanPs = await db.one(
        `SELECT
           COUNT(*) FILTER (
             WHERE ps.source_id = 'cricsheet'
                OR cs.coverage_status IN ('full_stats', 'matchday_sheets')
           )::int AS non_roster_rows,
           COUNT(*) FILTER (
             WHERE COALESCE(ps.matches, 0) > 0
                OR COALESCE(ps.runs, 0) > 0
                OR COALESCE(ps.wickets, 0) > 0
                OR ps.advanced_stats <> '{}'::jsonb
           )::int AS fabricated_stat_rows
         FROM player_seasons ps
         JOIN competition_seasons cs ON cs.id = ps.competition_season_id
         WHERE ps.person_id = $1`,
        [bMv.person_id],
      );
      assert.equal(
        Number(bradmanPs.non_roster_rows),
        0,
        `Bradman must have 0 cricsheet/full_stats/matchday_sheets rows, got ${bradmanPs.non_roster_rows}`,
      );
      assert.equal(
        Number(bradmanPs.fabricated_stat_rows),
        0,
        `Bradman must have 0 player_seasons rows with fabricated stats, got ${bradmanPs.fabricated_stat_rows}`,
      );

      const bArch = await db.one(
        `SELECT matches, runs, batting_avg, source_id, as_of_date, coverage_status
         FROM player_career_totals
         WHERE person_id = $1 AND format = 'test'
         LIMIT 1`,
        [bMv.person_id],
      );
      assert.ok(bArch, 'Bradman missing Test row in player_career_totals');
      assert.equal(Number(bArch.matches), 52);
      assert.equal(Number(bArch.runs), 6996);
      assert.ok(Math.abs(Number(bArch.batting_avg) - 99.94) < 0.02);
      assert.equal(bArch.source_id, 'wikipedia');
      assert.ok(bArch.as_of_date !== null);
      assert.equal(bArch.coverage_status, 'career_summary');

      // 3. Hybrid Legend Profile (Sachin Tendulkar)
      const tPage = await http.getHtml(baseUrl, `/players/${tendulkarSlug}`);
      assert.equal(tPage.status, 200);
      assertIndexable(tPage, `/players/${tendulkarSlug}`);
      assertNoBadStatTokens(tPage, `/players/${tendulkarSlug}`);
      assert.ok(hasJsonLdType(tPage.jsonLd, 'Person'), `/players/${tendulkarSlug} missing Person JSON-LD`);

      const h1Match = /<h1\b[^>]*>([\s\S]*?)<\/h1>/i.exec(tPage.text);
      assert.ok(
        h1Match && /Sachin.*Tendulkar/i.test(stripHtmlTags(h1Match[1])),
        `Expected <h1>Sachin Tendulkar</h1>, got "${h1Match ? stripHtmlTags(h1Match[1]) : 'none'}"`,
      );
      const tVis = stripHtmlTags(tPage.text);
      assert.ok(includesNumberVariant(tVis, 200), 'Tendulkar profile missing 200 archive Tests');
      assert.match(tVis, /15,?921/, 'Tendulkar profile missing 15,921 archive Test runs');
      assert.ok(includesNumberVariant(tVis, 463), 'Tendulkar profile missing 463 archive ODIs');
      assert.match(tVis, /18,?426/, 'Tendulkar profile missing 18,426 archive ODI runs');
      assert.match(tVis, /Wikipedia/i, 'Tendulkar profile missing Wikipedia attribution');
      assert.match(tVis, /20\d{2}-\d{2}-\d{2}|as of/i, 'Tendulkar profile missing archive as_of_date');
      assert.match(tVis, /#187\b|\bCap\s*#?\s*187\b/i, 'Tendulkar profile missing official Test cap #187');

      const tMv = await db.one(
        `SELECT person_id, test_matches, odi_matches, has_career_archive, is_indexable
         FROM mv_player_career_summary
         WHERE slug = $1`,
        [tendulkarSlug],
      );
      assert.equal(tMv.has_career_archive, true);
      assert.equal(tMv.is_indexable, true);
      assert.ok(Number(tMv.test_matches) >= 70 && Number(tMv.test_matches) <= 105, `Tendulkar mv.test_matches=${tMv.test_matches} (double-counted?)`);
      assert.ok(Number(tMv.odi_matches) >= 130 && Number(tMv.odi_matches) <= 170, `Tendulkar mv.odi_matches=${tMv.odi_matches} (double-counted?)`);

      const tArchRows = await db.rows(
        `SELECT format, matches, runs, hundreds
         FROM player_career_totals
         WHERE person_id = $1 AND format IN ('test', 'odi')`,
        [tMv.person_id],
      );
      const tArchByFmt = new Map(tArchRows.map((r) => [r.format, r]));
      assert.equal(Number(tArchByFmt.get('test')?.matches), 200);
      assert.equal(Number(tArchByFmt.get('test')?.runs), 15921);
      assert.equal(Number(tArchByFmt.get('test')?.hundreds), 51);
      assert.equal(Number(tArchByFmt.get('odi')?.matches), 463);
      assert.equal(Number(tArchByFmt.get('odi')?.runs), 18426);
      assert.equal(Number(tArchByFmt.get('odi')?.hundreds), 49);

      const tCap = await db.one(
        `SELECT cap_number FROM player_honors WHERE person_id = $1 AND honor_type = 'test_cap' AND cap_number = 187 LIMIT 1`,
        [tMv.person_id],
      );
      assert.ok(tCap, 'Tendulkar missing test_cap=187 in player_honors');

      const tTestTab = await http.getHtml(baseUrl, `/players/${tendulkarSlug}?format=test`);
      assert.equal(tTestTab.status, 200);
      assertNoBadStatTokens(tTestTab, `/players/${tendulkarSlug}?format=test`);
      const tTestTbody = stripHtmlTags(extractSeasonTableTbody(tTestTab.text));
      assert.match(tTestTbody, /\bTest\b/i, 'Tendulkar ?format=test missing Test rows');
      assert.doesNotMatch(tTestTbody, /Indian\s+Premier\s+League|One[- ]?Day/i, 'Tendulkar ?format=test leaked IPL/ODI rows');

      // 4. Head-to-Head Compare + OG PNG
      const cmpPath = `/compare?a=${tendulkarSlug}&b=virat-kohli`;
      const cmp = await http.getHtml(baseUrl, cmpPath);
      assert.equal(cmp.status, 200);
      assertNoindex(cmp, cmpPath);
      assertNoBadStatTokens(cmp, cmpPath);
      const cmpVis = stripHtmlTags(cmp.text);
      assert.match(cmpVis, /Sachin.*Tendulkar/i);
      assert.match(cmpVis, /Virat\s+Kohli/i);
      assert.ok(cmp.links.includes(`/players/${tendulkarSlug}`), `${cmpPath} missing link to /players/${tendulkarSlug}`);
      assert.ok(cmp.links.includes('/players/virat-kohli'), `${cmpPath} missing link to /players/virat-kohli`);
      assert.ok(cmp.ogImage && cmp.ogImage.includes('/compare/og.png'), `${cmpPath} missing /compare/og.png og:image`);

      assertValidOgPng(await http.getPng(baseUrl, http.toLocalPath(cmp.ogImage)), `compare og:image (${cmp.ogImage})`);
      assertValidOgPng(
        await http.getPng(baseUrl, `/compare/og.png?a=${tendulkarSlug}&b=virat-kohli`),
        `/compare/og.png?a=${tendulkarSlug}&b=virat-kohli`,
      );
    },
  }),

  // =========================================================================
  // T4-02 — Women's Cricket Analyst: Multi-Format Global Discovery
  // =========================================================================
  defineTest({
    id: 'T4-02',
    tier: 4,
    feature: ['F6', 'F9', 'F10'],
    title: "Women's Cricket Analyst — Multi-Format Global Discovery, Format Tabs, Leaderboards & Women's U19",
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      // 1. Women's Cricket Hub
      const hub = await http.getHtml(baseUrl, '/womens-cricket');
      assert.equal(hub.status, 200);
      assertIndexable(hub, '/womens-cricket');
      assertNoBadStatTokens(hub, '/womens-cricket');
      assert.ok(hasJsonLdType(hub.jsonLd, 'Dataset'), '/womens-cricket missing Dataset JSON-LD');
      const hubVis = stripHtmlTags(hub.text);
      assert.match(hubVis, /Women['’]s\s+Premier\s+League|\bWPL\b/i, '/womens-cricket missing WPL');
      assert.match(hubVis, /Women['’]s\s+Big\s+Bash|\bWBBL\b/i, '/womens-cricket missing WBBL');
      assert.ok(
        hub.links.some((l) => l.includes('/players') && l.includes('gender=women')),
        '/womens-cricket missing link to /players?gender=women',
      );
      assert.ok(
        extractEntityLinks(hub.text, '/players/').size >= 5,
        '/womens-cricket missing featured women player profiles',
      );

      // 2. Filtered Directory (/players?gender=women&format=all_format)
      const dir = await http.getHtml(baseUrl, '/players?gender=women&format=all_format');
      assert.equal(dir.status, 200);
      assertNoindex(dir, '/players?gender=women&format=all_format');
      assertNoBadStatTokens(dir, '/players?gender=women&format=all_format');
      const page1Slugs = extractOrderedEntitySlugs(extractTbodyHtml(dir.text), '/players/');
      assert.ok(page1Slugs.length >= 10, `Expected >= 10 women all_format players on page 1, got ${page1Slugs.length}`);
      assert.ok(page1Slugs.includes('ellyse-perry'), 'ellyse-perry missing from page 1 of women all_format');
      assert.ok(page1Slugs.includes('smriti-mandhana'), 'smriti-mandhana missing from page 1 of women all_format');

      const dirDb = await db.rows(
        `SELECT slug, gender, is_all_format FROM mv_player_career_summary WHERE slug = ANY($1::text[])`,
        [page1Slugs],
      );
      assert.equal(dirDb.length, page1Slugs.length);
      for (const r of dirDb) {
        assert.equal(r.gender, 'women', `Non-women player leaked into women all_format: ${r.slug}`);
        assert.equal(r.is_all_format, true, `Non-all-format player leaked into all_format: ${r.slug}`);
      }

      // 3. Follow Flagship Profiles & Toggle ?format=t20i / ?format=franchise_t20 Tabs
      let perryPage = null;
      for (const slug of ['ellyse-perry', 'smriti-mandhana']) {
        const profile = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(profile.status, 200);
        assertIndexable(profile, `/players/${slug}`);
        assertNoBadStatTokens(profile, `/players/${slug}`);
        assert.ok(hasJsonLdType(profile.jsonLd, 'Person'), `/players/${slug} missing Person JSON-LD`);
        assert.ok(
          findCareerSummaryTable(profile.text),
          `/players/${slug} missing Career Summary by Format table`,
        );
        assert.ok(
          profile.links.some((l) => l.includes('format=t20i')),
          `/players/${slug} missing ?format=t20i tab link`,
        );
        assert.ok(
          profile.links.some((l) => l.includes('format=franchise_t20')),
          `/players/${slug} missing ?format=franchise_t20 tab link`,
        );
        assert.ok(
          profile.ogImage && profile.ogImage.includes(`/players/${slug}/og.png`),
          `/players/${slug} missing og:image for /players/${slug}/og.png`,
        );
        if (slug === 'ellyse-perry') perryPage = profile;

        const t20iTab = await http.getHtml(baseUrl, `/players/${slug}?format=t20i`);
        assert.equal(t20iTab.status, 200);
        assertNoBadStatTokens(t20iTab, `/players/${slug}?format=t20i`);
        const t20iSeason = stripHtmlTags(extractSeasonTableTbody(t20iTab.text));
        assert.match(t20iSeason, /T20I|T20\s+International/i, `${slug}?format=t20i missing T20I rows`);
        assert.doesNotMatch(
          t20iSeason,
          /Women['’]s\s+Premier\s+League|Women['’]s\s+Big\s+Bash\s+League|Women['’]s.*Test/i,
          `${slug}?format=t20i leaked WPL/WBBL/Test rows`,
        );

        const ft20Tab = await http.getHtml(baseUrl, `/players/${slug}?format=franchise_t20`);
        assert.equal(ft20Tab.status, 200);
        assertNoBadStatTokens(ft20Tab, `/players/${slug}?format=franchise_t20`);
        const ft20Season = stripHtmlTags(extractSeasonTableTbody(ft20Tab.text));
        assert.match(
          ft20Season,
          /Women['’]s\s+Premier\s+League|Women['’]s\s+Big\s+Bash\s+League|The\s+Hundred/i,
          `${slug}?format=franchise_t20 missing franchise league rows`,
        );
        assert.doesNotMatch(
          ft20Season,
          /Women['’]s\s+International\s+Test|One[- ]?Day\s+Internationals/i,
          `${slug}?format=franchise_t20 leaked international Test/ODI rows`,
        );
      }

      // 4. Women's ODI Runs Leaderboard
      const lb = await http.getHtml(baseUrl, '/leaderboards?gender=women&format=odi&metric=runs');
      assert.equal(lb.status, 200);
      assertNoindex(lb, '/leaderboards?gender=women&format=odi&metric=runs');
      assertNoBadStatTokens(lb, '/leaderboards?gender=women&format=odi&metric=runs');
      const lbTbody = extractTbodyHtml(lb.text);
      const lbSlugs = extractOrderedEntitySlugs(lbTbody, '/players/');
      assert.ok(lbSlugs.length >= 10, `Women ODI runs leaderboard expected >= 10 rows, got ${lbSlugs.length}`);

      const lbDb = await db.rows(
        `SELECT slug, gender FROM persons WHERE slug = ANY($1::text[])`,
        [lbSlugs],
      );
      assert.equal(lbDb.length, lbSlugs.length);
      for (const r of lbDb) {
        assert.equal(r.gender, 'women', `Women ODI leaderboard leaked non-women player ${r.slug}`);
      }
      assert.ok(
        ['ellyse-perry', 'smriti-mandhana', 'meg-lanning', 'nat-sciver-brunt'].some((s) => lbSlugs.includes(s)),
        'Women ODI runs leaderboard missing expected flagship women batters',
      );

      // Parse Runs cell across top 10 rows (preferring data-label="Runs", falling back to DB mv_player_format_career)
      const trList = [...lbTbody.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)].slice(0, 10);
      const parsedRuns = [];
      for (const tr of trList) {
        const m = /<td\b[^>]*data-label=["']Runs["'][^>]*>([\s\S]*?)<\/td>/i.exec(tr[1]);
        if (m) {
          const num = Number(stripHtmlTags(m[1]).replace(/,/g, ''));
          if (Number.isFinite(num)) parsedRuns.push(num);
        }
      }
      if (parsedRuns.length >= 10) {
        assert.ok(parsedRuns[0] > 2000, `Expected #1 women ODI runs > 2000, got ${parsedRuns[0]}`);
        for (let i = 0; i < parsedRuns.length - 1; i += 1) {
          assert.ok(
            parsedRuns[i] >= parsedRuns[i + 1],
            `Women ODI runs leaderboard out of order at row ${i}: ${parsedRuns[i]} < ${parsedRuns[i + 1]}`,
          );
        }
      } else {
        const top10Slugs = lbSlugs.slice(0, 10);
        const mfc = await db.rows(
          `SELECT p.slug, m.runs
           FROM mv_player_format_career m
           JOIN persons p ON p.id = m.person_id
           WHERE p.slug = ANY($1::text[]) AND m.format = 'odi'`,
          [top10Slugs],
        );
        const runsBySlug = new Map(mfc.map((r) => [r.slug, Number(r.runs)]));
        const topRuns = top10Slugs.map((s) => runsBySlug.get(s));
        assert.ok(topRuns[0] > 2000, `Expected #1 women ODI runs > 2000, got ${topRuns[0]}`);
        for (let i = 0; i < topRuns.length - 1; i += 1) {
          assert.ok(topRuns[i] >= topRuns[i + 1], `Women ODI runs out of order: ${topRuns[i]} < ${topRuns[i + 1]}`);
        }
      }

      // 5. Women's U19 Cohort (2023 & 2025) Separation
      const u19Hub = await http.getHtml(baseUrl, '/world-cup/u19');
      assert.equal(u19Hub.status, 200);
      assertIndexable(u19Hub, '/world-cup/u19');
      assertNoBadStatTokens(u19Hub, '/world-cup/u19');

      const anchors = [
        ...u19Hub.text.matchAll(/<a\b[^>]*href=["'](\/world-cup\/u19\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi),
      ].map((m) => ({ href: decodeHtmlEntities(m[1]), text: stripHtmlTags(m[2]) }));

      for (const [yr, minRows] of [
        ['2023', 10],
        ['2025', 5],
      ]) {
        const link =
          anchors.find((a) => a.href.includes(yr) && /women/i.test(`${a.href} ${a.text}`)) ||
          anchors.find((a) => a.href.includes(yr));
        assert.ok(link, `Could not discover Women's U19 ${yr} link on /world-cup/u19`);
        const page = await http.getHtml(baseUrl, link.href);
        assert.equal(page.status, 200, `${link.href} expected HTTP 200`);
        assertNoBadStatTokens(page, link.href);
        const h1 = /<h1\b[^>]*>([\s\S]*?)<\/h1>/i.exec(page.text);
        const titleH1 = `${page.title || ''} ${h1 ? stripHtmlTags(h1[1]) : ''}`;
        assert.match(titleH1, /Women/i, `${link.href} title/h1 must identify Women's U19: "${titleH1}"`);

        const slugs = extractOrderedEntitySlugs(extractTbodyHtml(page.text), '/players/');
        assert.ok(slugs.length >= minRows, `${link.href} expected >= ${minRows} women players, got ${slugs.length}`);
        const badGender = await db.scalarNumber(
          `SELECT COUNT(*)::int FROM persons WHERE slug = ANY($1::text[]) AND gender <> 'women'`,
          [slugs],
        );
        assert.equal(badGender, 0, `${link.href} contaminated with ${badGender} non-women players`);
      }

      // 6. OG PNG Verification
      const perryOgPath = http.toLocalPath(perryPage.ogImage);
      assert.equal(perryOgPath, '/players/ellyse-perry/og.png');
      assertValidOgPng(await http.getPng(baseUrl, perryOgPath), perryOgPath);
    },
  }),

  // =========================================================================
  // T4-03 — Associate Cricket Scout: Emerging Nations Pathway
  // =========================================================================
  defineTest({
    id: 'T4-03',
    tier: 4,
    feature: ['F2', 'F6', 'F9', 'F10'],
    title: 'Associate Cricket Scout — Emerging Nations Pathway, Full-Member Exclusion, Competitions, OG & CSV',
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      // 1. /associates Hub & Strict 12-Full-Member Exclusion
      const assoc = await http.getHtml(baseUrl, '/associates');
      assert.equal(assoc.status, 200);
      assertIndexable(assoc, '/associates');
      assertNoBadStatTokens(assoc, '/associates');
      assert.ok(hasJsonLdType(assoc.jsonLd, 'Dataset'), '/associates missing Dataset JSON-LD');

      const nationLinks = extractEntityLinks(assoc.text, '/nations/');
      for (const fm of fixtures.ICC_FULL_MEMBERS) {
        assert.ok(
          !nationLinks.has(`/nations/${fm.toLowerCase()}`),
          `/associates leaked ICC Full Member /nations/${fm.toLowerCase()}`,
        );
      }
      assert.ok(nationLinks.size >= 15, `/associates expected >= 15 Associate nation links, got ${nationLinks.size}`);
      assert.ok(nationLinks.has('/nations/nep'), '/associates missing /nations/nep');
      assert.ok(nationLinks.has('/nations/usa'), '/associates missing /nations/usa');

      const assocTbody = extractTbodyHtml(assoc.text);
      const btSlugs = extractOrderedEntitySlugs(assocTbody, '/players/');
      assert.ok(btSlugs.length >= 1, '/associates breakthroughs tbody has 0 player rows');
      for (const fmPlayer of ['rashid-khan', 'paul-stirling', 'eoin-morgan']) {
        assert.ok(!btSlugs.includes(fmPlayer), `/associates breakthroughs leaked Full Member player ${fmPlayer}`);
      }
      const btVis = stripHtmlTags(assocTbody);
      assert.doesNotMatch(btVis, /\bAfghanistan\b|\bIreland\b|\bAFG\b|\bIRE\b/, '/associates breakthroughs leaked AFG/IRE');

      // 2. Follow /nations/nep & /nations/usa
      const nepPage = await http.getHtml(baseUrl, '/nations/nep');
      assert.equal(nepPage.status, 200);
      assertIndexable(nepPage, '/nations/nep');
      assertNoBadStatTokens(nepPage, '/nations/nep');
      assert.ok(hasJsonLdType(nepPage.jsonLd, 'CollectionPage'));
      const nepVis = stripHtmlTags(nepPage.text);
      assert.match(nepVis, /\bNepal\b/i);
      assert.match(nepVis, /ICC\s+Associate|Associate/i);
      assert.ok(extractEntityLinks(nepPage.text, '/players/').size >= 5, '/nations/nep expected >= 5 players');
      assert.ok(nepPage.ogImage && nepPage.ogImage.includes('/nations/nep/og.png'));

      const usaPage = await http.getHtml(baseUrl, '/nations/usa');
      assert.equal(usaPage.status, 200);
      assertIndexable(usaPage, '/nations/usa');
      assertNoBadStatTokens(usaPage, '/nations/usa');
      assert.ok(hasJsonLdType(usaPage.jsonLd, 'CollectionPage'));
      const usaVis = stripHtmlTags(usaPage.text);
      assert.match(usaVis, /United\s+States|\bUSA\b/i);
      assert.match(usaVis, /ICC\s+Associate|Associate/i);
      assert.ok(extractEntityLinks(usaPage.text, '/players/').size >= 5, '/nations/usa expected >= 5 players');

      // 3. Search Discovery & Profiles for Men's & Women's Associate Stars
      const starSpecs = [
        { query: 'Chanida Sutthiruang', matcher: /Sutthiruang/i, hex: 'f6ddfe08', gender: 'women', expectedComp: '/competitions/womens-associate-t20i' },
        { query: 'Sarah Bryce', matcher: /Bryce/i, hex: '2ca65aee', gender: 'women', expectedComp: '/competitions/womens-associate-t20i' },
        { query: 'Saurabh Netravalkar', matcher: /Netravalkar/i, hex: 'c8a3f688', gender: 'men', expectedComp: '/competitions/icc-associate-t20i-and-cwc-league-2' },
      ];

      const discoveredSlugs = [];
      for (const spec of starSpecs) {
        const hit = await fixtures.resolvePlayerBySearch(baseUrl, spec.query, spec.matcher, { limit: 10 });
        assert.ok(hit, `Search "${spec.query}" failed to find Associate star`);
        const dbCheck = await db.one(
          `SELECT p.gender, pei.external_id
           FROM persons p
           JOIN person_external_ids pei ON pei.person_id = p.id
           WHERE p.slug = $1 AND pei.source_id = 'cricsheet'`,
          [hit.slug],
        );
        assert.equal(dbCheck?.external_id, spec.hex, `${spec.query} (${hit.slug}) Cricsheet hex mismatch`);
        assert.equal(dbCheck?.gender, spec.gender, `${spec.query} gender mismatch`);

        const prof = await http.getHtml(baseUrl, `/players/${hit.slug}`);
        assert.equal(prof.status, 200);
        assertIndexable(prof, `/players/${hit.slug}`);
        assertNoBadStatTokens(prof, `/players/${hit.slug}`);
        assert.ok(!prof.text.includes('\uFFFD'), `/players/${hit.slug} contains UTF-8 replacement char`);
        assert.ok(
          prof.links.some((l) => l === spec.expectedComp || l.startsWith(`${spec.expectedComp}/`)),
          `/players/${hit.slug} missing link to ${spec.expectedComp}`,
        );
        discoveredSlugs.push(hit.slug);
      }

      // 4. Follow Discovered Associate Competition Links
      for (const compSlug of [
        fixtures.KEY_COMPETITION_SLUGS.associateMensT20i,
        fixtures.KEY_COMPETITION_SLUGS.associateWomensT20i,
      ]) {
        const compPath = `/competitions/${compSlug}`;
        const page = await http.getHtml(baseUrl, compPath);
        assert.equal(page.status, 200);
        assertIndexable(page, compPath);
        assertNoBadStatTokens(page, compPath);
        assert.match(stripHtmlTags(page.text), /Full\s+Stats/i, `${compPath} missing Full Stats coverage`);
        const seasonLinks = new Set(page.links.filter((l) => l.startsWith(`${compPath}/`)));
        assert.ok(seasonLinks.size >= 2, `${compPath} expected >= 2 season scorecard links, got ${seasonLinks.size}`);
        assert.ok(
          extractEntityLinks(page.text, '/players/').size >= 5,
          `${compPath} expected >= 5 player links`,
        );
      }

      // 5. Nation OG PNG & Bulk CSV Presence
      const nepOgPath = http.toLocalPath(nepPage.ogImage);
      assert.equal(nepOgPath, '/nations/nep/og.png');
      assertValidOgPng(await http.getPng(baseUrl, nepOgPath), nepOgPath);

      const csv = await http.getCsv(baseUrl, '/exports/players.csv', { timeoutMs: 90_000 });
      assert.equal(csv.status, 200);
      assert.equal(csv.parseErrors.length, 0);
      const csvSlugs = new Set(csv.rows.map((r) => r.slug));
      for (const slug of discoveredSlugs) {
        assert.ok(csvSlugs.has(slug), `Associate star "${slug}" missing from /exports/players.csv`);
      }
    },
  }),

  // =========================================================================
  // T4-04 — County / Domestic Scout: Pure Domestic Grinders
  // =========================================================================
  defineTest({
    id: 'T4-04',
    tier: 4,
    feature: ['F2', 'F6', 'F9', 'F10'],
    title: "County / Domestic Scout — Pure Domestic Grinders, Zero 'United Kingdom' & Yorkshire Squad Disambiguation",
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      // 1. Filter /players?format=first_class
      const fcDir = await http.getHtml(baseUrl, '/players?format=first_class');
      assert.equal(fcDir.status, 200);
      assertNoindex(fcDir, '/players?format=first_class');
      assertNoBadStatTokens(fcDir, '/players?format=first_class');
      const fcSlugs = extractOrderedEntitySlugs(extractTbodyHtml(fcDir.text), '/players/');
      assert.ok(fcSlugs.length >= 10, `/players?format=first_class expected >= 10 rows, got ${fcSlugs.length}`);

      const fcDb = await db.rows(
        `SELECT slug, first_class_matches FROM mv_player_career_summary WHERE slug = ANY($1::text[])`,
        [fcSlugs],
      );
      assert.equal(fcDb.length, fcSlugs.length);
      for (const r of fcDb) {
        assert.ok(Number(r.first_class_matches) > 0, `/players?format=first_class leaked 0-FC player ${r.slug}`);
      }

      // 2. Search Discovery of Pure Domestic Grinders
      const grinders = [
        { query: 'Sam Northeast', matcher: /Northeast/i, hex: '7e4c8ba3', keyMetric: 'total_runs' },
        { query: 'Jamie Porter', matcher: /Porter/i, hex: '5b6d248a', keyMetric: 'total_wickets' },
      ];

      // 3. Pure Domestic Profile Verification
      for (const g of grinders) {
        const hit = await fixtures.resolvePlayerBySearch(baseUrl, g.query, g.matcher, { limit: 10 });
        assert.ok(hit, `Search "${g.query}" returned no hit`);

        const mv = await db.one(
          `SELECT mv.*, pei.external_id AS cricsheet_hex
           FROM mv_player_career_summary mv
           JOIN person_external_ids pei ON pei.person_id = mv.person_id AND pei.source_id = 'cricsheet'
           WHERE mv.slug = $1`,
          [hit.slug],
        );
        assert.ok(mv, `Missing mv_player_career_summary for ${hit.slug}`);
        assert.equal(mv.cricsheet_hex, g.hex, `${g.query} (${hit.slug}) expected hex ${g.hex}, got ${mv.cricsheet_hex}`);
        assert.equal(Number(mv.test_matches), 0);
        assert.equal(Number(mv.odi_matches), 0);
        assert.equal(Number(mv.t20i_matches), 0);
        assert.equal(Number(mv.franchise_t20_matches), 0);
        assert.ok(Number(mv.first_class_matches) > 0);
        assert.ok(Number(mv.list_a_matches) > 0);
        assert.ok(Number(mv.domestic_t20_matches) > 0);
        assert.ok(Number(mv.total_matches) >= 100);
        assert.notEqual(mv.nationality, 'United Kingdom', `${g.query} still has nationality='United Kingdom'`);

        const page = await http.getHtml(baseUrl, `/players/${hit.slug}`);
        assert.equal(page.status, 200);
        assertIndexable(page, `/players/${hit.slug}`);
        assertNoBadStatTokens(page, `/players/${hit.slug}`);
        assert.ok(hasJsonLdType(page.jsonLd, 'Person'));

        const headerText = stripHtmlTags(extractHeaderBeforeFirstTable(page.text));
        assert.doesNotMatch(headerText, /\b0\s+total\s+runs\b/i, `${hit.slug} header displayed 0 total runs`);
        assert.ok(
          includesNumberVariant(headerText, Number(mv.total_matches)),
          `${hit.slug} header missing total_matches=${mv.total_matches}`,
        );
        assert.ok(
          includesNumberVariant(headerText, Number(mv[g.keyMetric])),
          `${hit.slug} header missing ${g.keyMetric}=${mv[g.keyMetric]}`,
        );

        const summaryTbl = findCareerSummaryTable(page.text);
        assert.ok(summaryTbl, `${hit.slug} missing Career Summary by Format table`);
        const summaryVis = stripHtmlTags(summaryTbl);
        assert.match(summaryVis, /First[- ]?Class/i);
        assert.match(summaryVis, /List\s+A/i);
        assert.match(summaryVis, /Domestic\s+T20/i);
        assert.doesNotMatch(stripHtmlTags(page.text), /United\s+Kingdom/i, `${hit.slug} displays legacy 'United Kingdom' nationality`);

        const ogPath = http.toLocalPath(page.ogImage);
        assert.equal(ogPath, `/players/${hit.slug}/og.png`);
        assertValidOgPng(await http.getPng(baseUrl, ogPath), ogPath);
      }

      // 4. Global 'United Kingdom' Nationality Absence Check
      const ukCount = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM persons WHERE nationality = 'United Kingdom'`,
      );
      assert.equal(ukCount, 0, `Expected 0 persons with nationality='United Kingdom', found ${ukCount}`);

      // 5. Yorkshire Multi-Competition Squad Disambiguation
      const sharedSeasonRow = await db.one(`
        SELECT season_label
        FROM (
          SELECT ps.season_label,
                 COUNT(DISTINCT ps.person_id) FILTER (WHERE c.slug = 'county-championship')::int AS cc_cnt,
                 COUNT(DISTINCT ps.person_id) FILTER (WHERE c.slug = 'vitality-t20-blast')::int AS blast_cnt
          FROM player_seasons ps
          JOIN teams t ON t.id = ps.team_id
          JOIN competitions c ON c.id = ps.competition_id
          WHERE t.slug = 'yorkshire'
            AND c.slug IN ('county-championship', 'vitality-t20-blast')
          GROUP BY ps.season_label
        ) s
        WHERE cc_cnt >= 11 AND blast_cnt >= 11
        ORDER BY season_label DESC
        LIMIT 1
      `);
      assert.ok(sharedSeasonRow, 'No shared Yorkshire season with >= 11 players in both CC and Blast');
      const sharedSeason = sharedSeasonRow.season_label;

      const yorkBase = await http.getHtml(baseUrl, '/teams/yorkshire');
      assert.equal(yorkBase.status, 200);
      assertIndexable(yorkBase, '/teams/yorkshire');
      assertNoBadStatTokens(yorkBase, '/teams/yorkshire');

      const ccUrl = `/teams/yorkshire?comp=county-championship&season=${encodeURIComponent(sharedSeason)}`;
      const blastUrl = `/teams/yorkshire?comp=vitality-t20-blast&season=${encodeURIComponent(sharedSeason)}`;
      const ccPage = await http.getHtml(baseUrl, ccUrl);
      const blastPage = await http.getHtml(baseUrl, blastUrl);
      assert.equal(ccPage.status, 200);
      assert.equal(blastPage.status, 200);
      assertNoindex(ccPage, ccUrl);
      assertNoindex(blastPage, blastUrl);
      assertNoBadStatTokens(ccPage, ccUrl);
      assertNoBadStatTokens(blastPage, blastUrl);

      // Verify specific squad <h2> heading (excluding pill bar) and active scorecard back-links
      const extractSquadHeading = (html) => {
        const h2s = [...stripScriptsAndStyles(html).matchAll(/<h2\b[^>]*>([\s\S]*?)<\/h2>/gi)].map((m) =>
          stripHtmlTags(m[1]),
        );
        return h2s.find((h) => /Squad/i.test(h)) || '';
      };
      const ccSquadH2 = extractSquadHeading(ccPage.text);
      const blastSquadH2 = extractSquadHeading(blastPage.text);
      assert.match(ccSquadH2, /County(?:\s+Championship)?/i, `${ccUrl} squad <h2> missing County: "${ccSquadH2}"`);
      assert.doesNotMatch(ccSquadH2, /Blast/i, `${ccUrl} squad <h2> unexpectedly matched Blast: "${ccSquadH2}"`);
      assert.match(blastSquadH2, /Blast|Vitality\s+T20/i, `${blastUrl} squad <h2> missing Blast: "${blastSquadH2}"`);
      assert.doesNotMatch(blastSquadH2, /County/i, `${blastUrl} squad <h2> unexpectedly matched County: "${blastSquadH2}"`);
      const encodedSeason = encodeURIComponent(sharedSeason);
      assert.ok(
        ccPage.text.includes(`/competitions/county-championship/${sharedSeason}`) ||
          ccPage.text.includes(`/competitions/county-championship/${encodedSeason}`),
        `${ccUrl} missing active season scorecard back-link /competitions/county-championship/${sharedSeason}`,
      );
      assert.ok(
        blastPage.text.includes(`/competitions/vitality-t20-blast/${sharedSeason}`) ||
          blastPage.text.includes(`/competitions/vitality-t20-blast/${encodedSeason}`),
        `${blastUrl} missing active season scorecard back-link /competitions/vitality-t20-blast/${sharedSeason}`,
      );

      // Extract Table 1 (Year-by-Year Squads, NOT Table 2 All-Time Alumni)
      const ccSquad = new Set(extractOrderedEntitySlugs(extractTbodyHtml(ccPage.text), '/players/'));
      const blastSquad = new Set(extractOrderedEntitySlugs(extractTbodyHtml(blastPage.text), '/players/'));
      assert.ok(ccSquad.size >= 11, `${ccUrl} Table 1 expected >= 11 players, got ${ccSquad.size}`);
      assert.ok(blastSquad.size >= 11, `${blastUrl} Table 1 expected >= 11 players, got ${blastSquad.size}`);

      const symDiff =
        [...ccSquad].filter((s) => !blastSquad.has(s)).length +
        [...blastSquad].filter((s) => !ccSquad.has(s)).length;
      assert.ok(
        symDiff > 0,
        `Yorkshire ${sharedSeason} CC vs Blast Table-1 squads were identical (symmetric diff=0; ?comp= failed to disambiguate)`,
      );
    },
  }),

  // =========================================================================
  // T4-05 — Talent Pathway Researcher: U19 World Cup to Senior International
  // =========================================================================
  defineTest({
    id: 'T4-05',
    tier: 4,
    feature: ['F6', 'F9', 'F10'],
    title: 'Talent Pathway Researcher — U19 World Cup to Senior International, CSV, Graduate Profiles & Origin Schools/Clubs',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      // 1. /pathways & /pathways/u19-world-cup-to-test
      const pwIndex = await http.getHtml(baseUrl, '/pathways');
      assert.equal(pwIndex.status, 200);
      assertIndexable(pwIndex, '/pathways');
      assertNoBadStatTokens(pwIndex, '/pathways');
      assert.ok(hasJsonLdType(pwIndex.jsonLd, 'Dataset'), '/pathways missing Dataset JSON-LD');
      assert.ok(pwIndex.links.includes('/pathways/u19-world-cup-to-test'), '/pathways missing /pathways/u19-world-cup-to-test');
      assert.ok(pwIndex.links.includes('/exports/pathways.csv'), '/pathways missing /exports/pathways.csv');

      const u19ToTest = await http.getHtml(baseUrl, '/pathways/u19-world-cup-to-test');
      assert.equal(u19ToTest.status, 200);
      assertIndexable(u19ToTest, '/pathways/u19-world-cup-to-test');
      assertNoBadStatTokens(u19ToTest, '/pathways/u19-world-cup-to-test');
      assert.ok(hasJsonLdType(u19ToTest.jsonLd, 'Dataset'));
      const pwGradLinks = extractEntityLinks(extractTbodyHtml(u19ToTest.text), '/players/');
      assert.ok(pwGradLinks.size >= 10, `/pathways/u19-world-cup-to-test expected >= 10 graduates, got ${pwGradLinks.size}`);
      assert.ok(pwGradLinks.has('/players/virat-kohli'));
      assert.ok(pwGradLinks.has('/players/kane-williamson'));

      // 2. Bulk Pathways CSV
      const csv = await http.getCsv(baseUrl, '/exports/pathways.csv');
      assert.equal(csv.status, 200);
      assert.match(csv.headers['content-type'] || '', /text\/csv/i);
      assert.equal(csv.parseErrors.length, 0, `pathways.csv parse errors: ${csv.parseErrors.join('; ')}`);
      const commentText = csv.comments.join('\n');
      assert.match(commentText, /Cricsheet/i);
      assert.match(commentText, /CC-BY/i);
      assert.ok(csv.rows.length >= 10, `Expected >= 10 rows in /exports/pathways.csv, got ${csv.rows.length}`);
      const u19Row = csv.rows.find((r) => r.pathway_slug === 'u19-world-cup-to-test');
      assert.ok(u19Row, 'pathways.csv missing u19-world-cup-to-test row');
      assert.ok(Number(u19Row.graduates_count) >= 10, `u19-world-cup-to-test graduates_count=${u19Row.graduates_count}`);
      assert.ok(Number(u19Row.avg_years_to_step_up) > 0, `avg_years_to_step_up=${u19Row.avg_years_to_step_up}`);
      assert.ok(String(u19Row.notable_graduates || '').trim().length > 0, 'notable_graduates is empty');

      // 3. U19 World Cup Cohorts (/world-cup/u19 -> 2008 & 2018 Real Career Totals)
      const u19Hub = await http.getHtml(baseUrl, '/world-cup/u19');
      assert.equal(u19Hub.status, 200);
      assertIndexable(u19Hub, '/world-cup/u19');
      assertNoBadStatTokens(u19Hub, '/world-cup/u19');
      assert.ok(hasJsonLdType(u19Hub.jsonLd, 'Dataset'));

      const cohortAnchors = [
        ...u19Hub.text.matchAll(/<a\b[^>]*href=["'](\/world-cup\/u19\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi),
      ].map((m) => ({ href: decodeHtmlEntities(m[1]), text: stripHtmlTags(m[2]) }));

      const link2008 = cohortAnchors.find((a) => /2008/.test(a.href) && !/women/i.test(`${a.href} ${a.text}`));
      const link2018 = cohortAnchors.find((a) => /2018/.test(a.href) && !/women/i.test(`${a.href} ${a.text}`));
      assert.ok(link2008, 'Could not discover 2008 Men\'s U19 link on /world-cup/u19');
      assert.ok(link2018, 'Could not discover 2018 Men\'s U19 link on /world-cup/u19');

      const y2008 = await http.getHtml(baseUrl, link2008.href);
      const y2018 = await http.getHtml(baseUrl, link2018.href);
      assert.equal(y2008.status, 200);
      assert.equal(y2018.status, 200);
      assertNoBadStatTokens(y2008, link2008.href);
      assertNoBadStatTokens(y2018, link2018.href);
      assert.ok(hasJsonLdType(y2008.jsonLd, 'Dataset'));
      assert.ok(hasJsonLdType(y2018.jsonLd, 'Dataset'));
      assert.ok(y2008.text.includes('/players/virat-kohli') && y2008.text.includes('/players/kane-williamson'));
      assert.ok(y2018.text.includes('/players/shubman-gill'));

      // Parse Franchise T20 / Leagues cells (excluding T20I) across 2008 & 2018 tbody rows
      const combinedTbody = `${extractTbodyHtml(y2008.text)}\n${extractTbodyHtml(y2018.text)}`;
      const rows = [...combinedTbody.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) => m[1]);
      let inspectedLeagueCells = 0;
      let multiLeagueCount = 0;
      for (const tr of rows) {
        const tdMatches = tr.matchAll(/<td\b[^>]*data-label=["']([^"']*)["'][^>]*>([\s\S]*?)<\/td>/gi);
        for (const m of tdMatches) {
          const label = m[1].trim();
          if (/^t20i\b/i.test(label)) continue;
          if (!/(?:franchise|league)/i.test(label)) continue;
          const cellText = stripHtmlTags(m[2]);
          inspectedLeagueCells += 1;
          let leagues = null;
          const explicit =
            /\(\s*(\d+)\s*(?:Lgs?|Leagues?)\s*\)/i.exec(cellText) ||
            /(\d+)\s*(?:Lgs?|Leagues?)\b/i.exec(cellText);
          if (explicit) {
            leagues = Number(explicit[1]);
          } else if (/league/i.test(label) && !/franchise|match/i.test(label)) {
            const bareInt = /^\s*(\d+)\s*$/.exec(cellText);
            if (bareInt) leagues = Number(bareInt[1]);
          }
          if (leagues !== null && leagues >= 2) multiLeagueCount += 1;
        }
      }
      assert.ok(inspectedLeagueCells >= 10, `Expected >= 10 Franchise/League cells on U19 2008/2018, inspected ${inspectedLeagueCells}`);
      assert.ok(multiLeagueCount >= 2, `Expected >= 2 graduates with >= 2 distinct T20 leagues, found ${multiLeagueCount}`);

      // Cross-check Kohli & Williamson rendered Test matches against live DB
      for (const slug of ['virat-kohli', 'kane-williamson']) {
        const mv = await db.one(`SELECT test_matches FROM mv_player_career_summary WHERE slug = $1`, [slug]);
        const trHtml = extractRowMatchingText(y2008.text, new RegExp(slug.replace('-', '\\s+'), 'i'));
        assert.ok(trHtml, `2008 U19 cohort missing row for ${slug}`);
        assert.ok(
          includesNumberVariant(stripHtmlTags(trHtml), Number(mv.test_matches)),
          `2008 U19 cohort ${slug} row missing real DB test_matches=${mv.test_matches}`,
        );
      }

      // 4. Follow Graduate Profiles
      for (const [slug, cohortYr] of [
        ['virat-kohli', '2008'],
        ['kane-williamson', '2008'],
        ['shubman-gill', '2018'],
      ]) {
        const p = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(p.status, 200);
        assertIndexable(p, `/players/${slug}`);
        assertNoBadStatTokens(p, `/players/${slug}`);
        assert.ok(hasJsonLdType(p.jsonLd, 'Person'));
        assert.ok(
          findCareerSummaryTable(p.text),
          `/players/${slug} missing Career Summary by Format table`,
        );
        const vis = stripHtmlTags(p.text);
        assert.match(vis, /U19|Under-19/i, `/players/${slug} missing U19 cohort reference`);
        assert.ok(vis.includes(cohortYr), `/players/${slug} missing U19 year ${cohortYr}`);
      }

      // 5. Origin Schools, Feeder Club & Feeder Rankings
      const schools = await http.getHtml(baseUrl, '/schools');
      assert.equal(schools.status, 200);
      assertIndexable(schools, '/schools');
      assertNoBadStatTokens(schools, '/schools');
      assert.ok(hasJsonLdType(schools.jsonLd, 'ItemList'), '/schools missing ItemList JSON-LD');
      const schoolClubLinks = [...extractEntityLinks(schools.text, '/clubs/')];
      assert.ok(schoolClubLinks.length >= 10, `/schools expected >= 10 /clubs/ links, got ${schoolClubLinks.length}`);

      const firstSchoolPage = await http.getHtml(baseUrl, schoolClubLinks[0]);
      assert.equal(firstSchoolPage.status, 200, `${schoolClubLinks[0]} expected HTTP 200`);
      assertNoBadStatTokens(firstSchoolPage, schoolClubLinks[0]);
      assert.ok(
        extractEntityLinks(firstSchoolPage.text, '/players/').size >= 1,
        `${schoolClubLinks[0]} expected >= 1 graduate /players/ link`,
      );

      const penrith = await http.getHtml(baseUrl, '/clubs/penrith-cricket-club');
      assert.equal(penrith.status, 200);
      assertIndexable(penrith, '/clubs/penrith-cricket-club');
      assertNoBadStatTokens(penrith, '/clubs/penrith-cricket-club');
      assert.match(stripHtmlTags(penrith.text), /Penrith/i);
      assert.ok(
        penrith.links.includes('/players/pat-cummins'),
        '/clubs/penrith-cricket-club missing alumnus link /players/pat-cummins',
      );

      const feeder = await http.getHtml(baseUrl, '/feeder-rankings');
      assert.equal(feeder.status, 200);
      assertIndexable(feeder, '/feeder-rankings');
      assertNoBadStatTokens(feeder, '/feeder-rankings');
      assert.ok(hasJsonLdType(feeder.jsonLd, 'ItemList'), '/feeder-rankings missing ItemList JSON-LD');
      const feederRows = [...extractTbodyHtml(feeder.text).matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)];
      assert.ok(feederRows.length >= 10, `/feeder-rankings expected >= 10 ranked rows, got ${feederRows.length}`);
      assert.match(stripHtmlTags(feederRows[0][1]), /\b[1-9]\d*\b/, '/feeder-rankings top row missing non-zero graduate count');
    },
  }),

  // =========================================================================
  // T4-06 — Franchise T20 Recruitment Director: Globetrotters & Archetypes
  // =========================================================================
  defineTest({
    id: 'T4-06',
    tier: 4,
    feature: ['F4', 'F7', 'F9', 'F10'],
    title: 'Franchise T20 Recruitment Director — Globetrotters, Tactical Archetypes, Rashid Khan vs Andre Russell & IPL 2024',
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      // 1. /globetrotters Paginated Leaderboard
      const g1 = await http.getHtml(baseUrl, '/globetrotters');
      const g2 = await http.getHtml(baseUrl, '/globetrotters?page=2');
      assert.equal(g1.status, 200);
      assert.equal(g2.status, 200);
      assertIndexable(g1, '/globetrotters');
      assertNoindex(g2, '/globetrotters?page=2');
      assertNoBadStatTokens(g1, '/globetrotters');
      assertNoBadStatTokens(g2, '/globetrotters?page=2');
      assert.ok(hasJsonLdType(g1.jsonLd, 'Dataset'), '/globetrotters missing Dataset JSON-LD');

      const gSlugs1 = extractOrderedEntitySlugs(extractTbodyHtml(g1.text), '/players/');
      const gSlugs2 = extractOrderedEntitySlugs(extractTbodyHtml(g2.text), '/players/');
      assert.ok(gSlugs1.length >= 10, `/globetrotters page 1 expected >= 10 players, got ${gSlugs1.length}`);
      assert.ok(gSlugs2.length >= 10, `/globetrotters page 2 expected >= 10 players, got ${gSlugs2.length}`);
      const gSet1 = new Set(gSlugs1);
      const gOverlap = gSlugs2.filter((s) => gSet1.has(s)).length;
      assert.ok(gOverlap < gSlugs2.length, '/globetrotters page 2 identical to page 1');
      assert.ok(gSlugs1.includes('rashid-khan'), '/globetrotters page 1 missing rashid-khan');
      assert.ok(gSlugs1.includes('andre-russell'), '/globetrotters page 1 missing andre-russell');

      const gDb = await db.rows(
        `SELECT slug, distinct_t20_leagues FROM mv_t20_globetrotters WHERE slug = ANY($1::text[])`,
        [gSlugs1],
      );
      assert.equal(gDb.length, gSlugs1.length, 'Some /globetrotters page-1 players missing from mv_t20_globetrotters');
      for (const r of gDb) {
        assert.ok(Number(r.distinct_t20_leagues) >= 3, `${r.slug} has < 3 T20 leagues`);
      }

      // 2. /roles & 3 Tactical Archetype Pages
      const rolesHub = await http.getHtml(baseUrl, '/roles');
      assert.equal(rolesHub.status, 200);
      assertIndexable(rolesHub, '/roles');
      assertNoBadStatTokens(rolesHub, '/roles');
      assert.ok(hasJsonLdType(rolesHub.jsonLd, 'CollectionPage'), '/roles missing CollectionPage JSON-LD');
      const roleLinks = extractEntityLinks(rolesHub.text, '/roles/');
      assert.ok(roleLinks.size >= 11, `/roles expected >= 11 archetype links, got ${roleLinks.size}`);
      for (const archSlug of fixtures.ARCHETYPE_ROLE_SLUGS) {
        assert.ok(roleLinks.has(`/roles/${archSlug}`), `/roles missing /roles/${archSlug}`);
      }

      const archChecks = [
        {
          slug: 'wrist-and-leg-spinners',
          where: `bowling_style ~* '(leg[- ]?break|wrist|chinaman)'`,
          minLinks: 25,
          minReported: 300,
        },
        {
          slug: 'express-pace-bowlers',
          where: `bowling_style ILIKE '%fast%'`,
          minLinks: 25,
          minReported: 800,
        },
        {
          slug: 'true-dual-threat-all-rounders',
          where: `total_runs >= 500 AND total_wickets >= 50`,
          minLinks: 20,
          minReported: 500,
        },
      ];
      for (const ac of archChecks) {
        const dbCount = await db.scalarNumber(
          `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE AND ${ac.where}`,
        );
        assert.ok(
          dbCount >= ac.minReported,
          `/roles/${ac.slug}: expected DB count >= ${ac.minReported}, got ${dbCount}`,
        );
        const page = await http.getHtml(baseUrl, `/roles/${ac.slug}`);
        assert.equal(page.status, 200);
        assertIndexable(page, `/roles/${ac.slug}`);
        assertNoBadStatTokens(page, `/roles/${ac.slug}`);
        const slugs = extractOrderedEntitySlugs(extractTbodyHtml(page.text), '/players/');
        assert.ok(slugs.length >= ac.minLinks, `/roles/${ac.slug} expected >= ${ac.minLinks} player links on page 1, got ${slugs.length}`);
        const preTableHtml = extractHeaderBeforeFirstTable(page.text);
        const h1Close = /<\/h1>/i.exec(preTableHtml);
        assert.ok(h1Close, `/roles/${ac.slug} missing <h1> before player table`);
        const afterH1Text = stripHtmlTags(preTableHtml.slice(h1Close.index + h1Close[0].length));
        assert.ok(
          includesNumberVariant(afterH1Text, dbCount),
          `/roles/${ac.slug} header after <h1> did not report exact DB count ${dbCount} (got: "${afterH1Text.slice(0, 200)}")`,
        );
      }

      // 3. Follow rashid-khan Profile & ?format=franchise_t20 Tab
      const rashid = await http.getHtml(baseUrl, '/players/rashid-khan');
      assert.equal(rashid.status, 200);
      assertIndexable(rashid, '/players/rashid-khan');
      assertNoBadStatTokens(rashid, '/players/rashid-khan');
      assert.ok(hasJsonLdType(rashid.jsonLd, 'Person'));
      assert.ok(findCareerSummaryTable(rashid.text), 'rashid-khan missing Career Summary by Format');
      assert.match(stripHtmlTags(rashid.text), /Legbreak/i, 'rashid-khan missing Legbreak bowling style');
      assert.ok(rashid.links.some((l) => l.includes('format=franchise_t20')), 'rashid-khan missing ?format=franchise_t20 tab');
      assert.ok(
        rashid.links.includes('/competitions/indian-premier-league/2024'),
        'rashid-khan missing link to /competitions/indian-premier-league/2024',
      );

      const rashidFt20 = await http.getHtml(baseUrl, '/players/rashid-khan?format=franchise_t20');
      assert.equal(rashidFt20.status, 200);
      assertNoBadStatTokens(rashidFt20, '/players/rashid-khan?format=franchise_t20');
      const rSeason = stripHtmlTags(extractSeasonTableTbody(rashidFt20.text));
      assert.match(rSeason, /Indian\s+Premier\s+League/i, 'rashid-khan?format=franchise_t20 missing IPL');
      const otherLeagues = [
        /Big\s+Bash\s+League/i,
        /\bSA20\b/i,
        /Pakistan\s+Super\s+League/i,
        /Caribbean\s+Premier\s+League/i,
        /The\s+Hundred/i,
        /Major\s+League\s+Cricket/i,
        /\bILT20\b/i,
      ].filter((re) => re.test(rSeason));
      assert.ok(
        otherLeagues.length >= 2,
        `rashid-khan?format=franchise_t20 expected >= 2 additional franchise leagues beyond IPL, matched ${otherLeagues.length}`,
      );
      assert.doesNotMatch(
        rSeason,
        /ICC\s+Test|World\s+Test\s+Championship|One[- ]?Day\s+Internationals/i,
        'rashid-khan?format=franchise_t20 leaked international Test/ODI rows',
      );

      // 4. Head-to-Head Compare (rashid-khan vs andre-russell) + OG PNG
      const cmpPath = '/compare?a=rashid-khan&b=andre-russell';
      const cmp = await http.getHtml(baseUrl, cmpPath);
      assert.equal(cmp.status, 200);
      assertNoindex(cmp, cmpPath);
      assertNoBadStatTokens(cmp, cmpPath);
      const cmpVis = stripHtmlTags(cmp.text);
      assert.match(cmpVis, /Rashid\s+Khan/i);
      assert.match(cmpVis, /Andre\s+Russell/i);
      assert.match(cmpVis, /Indian\s+Premier\s+League|\bIPL\b/i, `${cmpPath} missing shared league (IPL)`);
      assert.ok(cmp.text.includes('/api/search.json'), `${cmpPath} missing /api/search.json typeahead`);
      assert.ok(cmp.ogImage && cmp.ogImage.includes('/compare/og.png'));

      assertValidOgPng(await http.getPng(baseUrl, http.toLocalPath(cmp.ogImage)), `compare og:image (${cmp.ogImage})`);
      assertValidOgPng(
        await http.getPng(baseUrl, '/compare/og.png?a=rashid-khan&b=andre-russell'),
        '/compare/og.png?a=rashid-khan&b=andre-russell',
      );

      // 5. Follow /competitions/indian-premier-league/2024 Season Scorecard
      const ipl2024 = await http.getHtml(baseUrl, '/competitions/indian-premier-league/2024');
      assert.equal(ipl2024.status, 200);
      assertIndexable(ipl2024, '/competitions/indian-premier-league/2024');
      assertNoBadStatTokens(ipl2024, '/competitions/indian-premier-league/2024');
      assert.ok(hasJsonLdType(ipl2024.jsonLd, 'SportsEvent'), 'IPL 2024 missing SportsEvent JSON-LD');
      assert.match(stripHtmlTags(ipl2024.text), /Full\s+Stats/i);

      const tbodies = extractAllTbodies(ipl2024.text);
      const populatedPlayerTables = tbodies.filter((tb) => extractEntityLinks(tb, '/players/').size >= 10);
      assert.ok(
        populatedPlayerTables.length >= 2,
        `IPL 2024 expected >= 2 leaderboard tables (runs & wickets) with >= 10 rows each, found ${populatedPlayerTables.length}`,
      );
      const iplTeams = extractEntityLinks(ipl2024.text, '/teams/');
      assert.equal(iplTeams.size, 10, `IPL 2024 expected 10 participating teams, found ${iplTeams.size}`);

      const topIpl2024Batter = await db.one(`
        SELECT p.slug, ps.runs
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        JOIN competitions c ON c.id = cs.competition_id
        JOIN persons p ON p.id = ps.person_id
        WHERE c.slug = 'indian-premier-league' AND cs.season_label = '2024'
          AND ps.runs IS NOT NULL
        ORDER BY ps.runs DESC, ps.matches DESC, p.slug ASC
        LIMIT 1
      `);
      const topIpl2024Bowler = await db.one(`
        SELECT p.slug, ps.wickets
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        JOIN competitions c ON c.id = cs.competition_id
        JOIN persons p ON p.id = ps.person_id
        WHERE c.slug = 'indian-premier-league' AND cs.season_label = '2024'
          AND ps.wickets IS NOT NULL
        ORDER BY ps.wickets DESC, ps.matches DESC, p.slug ASC
        LIMIT 1
      `);
      assert.ok(topIpl2024Batter?.slug, 'Live DB missing #1 IPL 2024 run-scorer');
      assert.ok(topIpl2024Bowler?.slug, 'Live DB missing #1 IPL 2024 wicket-taker');
      assert.ok(ipl2024.text.includes('/players/andre-russell'), 'IPL 2024 scorecard missing andre-russell');
      assert.ok(
        ipl2024.text.includes(`/players/${topIpl2024Batter.slug}`),
        `IPL 2024 scorecard missing #1 run-scorer /players/${topIpl2024Batter.slug} (${topIpl2024Batter.runs} runs)`,
      );
      assert.ok(
        ipl2024.text.includes(`/players/${topIpl2024Bowler.slug}`),
        `IPL 2024 scorecard missing #1 wicket-taker /players/${topIpl2024Bowler.slug} (${topIpl2024Bowler.wickets} wkts)`,
      );
    },
  }),

  // =========================================================================
  // T4-07 — Data Journalist: Bulk CSV, Sitemap & API Analytics Pipeline
  // =========================================================================
  defineTest({
    id: 'T4-07',
    tier: 4,
    feature: ['F3', 'F9', 'F10'],
    title: 'Data Journalist — Bulk CSV, Sitemap Crawl, /healthz & DB mv_player_career_summary 4-Way Parity Pipeline',
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      // 1. Authoritative Live Counts (/healthz)
      const hz = await http.getJson(baseUrl, '/healthz');
      assert.equal(hz.status, 200);
      assert.match(hz.headers['cache-control'] || '', /no-store/i);
      assert.equal(hz.data?.ok, true);
      assert.equal(hz.data?.backend, 'postgres');

      const counts = hz.data?.counts;
      assert.ok(counts && typeof counts === 'object', '/healthz missing counts object');
      for (const k of ['indexablePlayers', 'totalPlayers', 'competitions', 'competitionSeasons', 'teams', 'playerSeasons']) {
        assert.ok(
          Number.isInteger(counts[k]) && counts[k] > 0,
          `/healthz counts.${k} expected positive integer, got ${counts[k]}`,
        );
      }
      assert.ok(counts.indexablePlayers >= 14000, `/healthz indexablePlayers expected >= 14,000, got ${counts.indexablePlayers}`);

      // 2. Uncapped Bulk Export (/exports/players.csv)
      const csv = await http.getCsv(baseUrl, '/exports/players.csv', { timeoutMs: 90_000 });
      assert.equal(csv.status, 200);
      assert.match(csv.headers['content-type'] || '', /text\/csv/i);
      assert.match(csv.headers['content-disposition'] || '', /attachment/i);
      assert.equal(csv.parseErrors.length, 0, `CSV parse errors: ${csv.parseErrors.join('; ')}`);

      const commentBlob = csv.comments.join('\n');
      assert.match(commentBlob, /Cricsheet/i);
      assert.match(commentBlob, /CC-BY/i);

      const requiredCols = [
        'test_matches',
        'odi_matches',
        't20i_matches',
        'first_class_matches',
        'list_a_matches',
        'franchise_t20_matches',
        'domestic_t20_matches',
        'total_matches',
        'total_runs',
        'total_wickets',
        'batting_hand',
        'bowling_style',
      ];
      for (const col of requiredCols) {
        assert.ok(csv.columns.includes(col), `/exports/players.csv missing required column "${col}"`);
      }
      assert.ok(
        csv.columns.some((c) => /^(cricsheet|cricinfo|wikidata)_?(id|key)?$/i.test(c)),
        '/exports/players.csv missing external ID column',
      );
      assert.equal(csv.rows.length, counts.indexablePlayers, `CSV rows (${csv.rows.length}) !== healthz.indexablePlayers (${counts.indexablePlayers})`);
      assert.ok(csv.rows.length > 10000);

      const csvBySlug = new Map();
      for (const r of csv.rows) {
        assert.ok(!csvBySlug.has(r.slug), `Duplicate slug "${r.slug}" in /exports/players.csv`);
        csvBySlug.set(r.slug, r);
      }
      assert.ok(!csvBySlug.has(fixtures.STUB_PLAYER.slug), 'Stub player leaked into /exports/players.csv');

      // 3. Robots -> Sitemap Index -> All Child Sitemaps Crawl
      const robots = await http.getText(baseUrl, '/robots.txt');
      assert.equal(robots.status, 200);
      assert.match(robots.headers['content-type'] || '', /text\/plain/i);
      const smMatch = /^Sitemap:\s*(\S+)/im.exec(robots.text);
      assert.ok(smMatch, '/robots.txt missing Sitemap: directive');
      const indexPath = http.toLocalPath(smMatch[1]);
      assert.equal(indexPath, '/sitemap-index.xml');

      const smIndex = await http.getXml(baseUrl, indexPath);
      assert.equal(smIndex.status, 200);
      assert.equal(smIndex.wellFormed, true, `sitemap-index XML errors: ${smIndex.xmlErrors.join('; ')}`);
      assert.equal(smIndex.rootTag, 'sitemapindex');

      const childPaths = smIndex.locs.map((l) => http.toLocalPath(l));
      const playerShards = childPaths.filter((p) => /^\/sitemap-players-\d+\.xml$/.test(p));
      const leagueSitemaps = childPaths.filter((p) => p === '/sitemap-leagues.xml');
      const clubShards = childPaths.filter((p) => /^\/sitemap-clubs-\d+\.xml$/.test(p));
      const cityShards = childPaths.filter((p) => /^\/sitemap-cities-\d+\.xml$/.test(p));

      const expectedPlayerShards = Math.max(1, Math.ceil(counts.indexablePlayers / 10000));
      assert.equal(
        playerShards.length,
        expectedPlayerShards,
        `Expected ${expectedPlayerShards} player sitemap shards for ${counts.indexablePlayers} players, got ${playerShards.length}`,
      );
      assert.ok(playerShards.length >= 2);
      assert.equal(leagueSitemaps.length, 1, 'Expected /sitemap-leagues.xml in sitemap-index');
      assert.ok(clubShards.length >= 1, 'Expected >= 1 club sitemap shard');
      assert.ok(cityShards.length >= 1, 'Expected >= 1 city sitemap shard');

      const sitemapPlayerSlugs = new Set();
      for (const cp of childPaths) {
        const xml = await http.getXml(baseUrl, cp);
        assert.equal(xml.status, 200, `${cp} returned HTTP ${xml.status}`);
        assert.equal(xml.wellFormed, true, `${cp} XML errors: ${xml.xmlErrors.join('; ')}`);
        assert.equal(xml.xmlErrors.length, 0);
        assert.equal(xml.rootTag, 'urlset');
        assert.ok(xml.locs.length >= 1, `${cp} had 0 URLs`);

        if (playerShards.includes(cp)) {
          for (const loc of xml.locs) {
            const local = http.toLocalPath(loc);
            assert.ok(local.startsWith('/players/'), `${cp} contained non-player URL ${local}`);
            const slug = local.replace(/^\/players\//, '').split(/[?#]/)[0];
            assert.ok(!sitemapPlayerSlugs.has(slug), `Duplicate player slug "${slug}" across sitemap shards`);
            sitemapPlayerSlugs.add(slug);
          }
        }
      }
      assert.ok(!sitemapPlayerSlugs.has(fixtures.STUB_PLAYER.slug), 'Stub leaked into player sitemaps');
      assert.equal(sitemapPlayerSlugs.size, counts.indexablePlayers);
      assert.equal(sitemapPlayerSlugs.size, csv.rows.length);

      // 4. Live DB mv_player_career_summary 4-Way Cross-Check
      const dbIndexable = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE`,
      );
      assert.equal(dbIndexable, counts.indexablePlayers, 'DB indexable count !== /healthz');
      assert.equal(dbIndexable, csv.rows.length, 'DB indexable count !== CSV rows');
      assert.equal(dbIndexable, sitemapPlayerSlugs.size, 'DB indexable count !== sitemap player URLs');

      const northeastSlug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', '7e4c8ba3');
      assert.ok(northeastSlug, 'Could not resolve Sam Northeast (7e4c8ba3)');
      const spotSlugs = ['virat-kohli', 'ellyse-perry', 'rashid-khan', 'saurabh-netravalkar', northeastSlug];

      const spotRows = await db.rows(
        `SELECT slug, test_matches, odi_matches, t20i_matches,
                first_class_matches, list_a_matches, franchise_t20_matches, domestic_t20_matches,
                total_matches, total_runs, total_wickets
         FROM mv_player_career_summary
         WHERE slug = ANY($1::text[])`,
        [spotSlugs],
      );
      assert.equal(spotRows.length, spotSlugs.length, 'Missing spot-check slugs in mv_player_career_summary');

      const compareCols = [
        'test_matches',
        'odi_matches',
        't20i_matches',
        'first_class_matches',
        'list_a_matches',
        'franchise_t20_matches',
        'domestic_t20_matches',
        'total_matches',
        'total_runs',
        'total_wickets',
      ];
      for (const mv of spotRows) {
        assert.ok(sitemapPlayerSlugs.has(mv.slug), `Spot-check slug ${mv.slug} missing from player sitemaps`);
        const csvRow = csvBySlug.get(mv.slug);
        assert.ok(csvRow, `Spot-check slug ${mv.slug} missing from /exports/players.csv`);
        for (const col of compareCols) {
          assert.equal(
            Number(csvRow[col]),
            Number(mv[col]),
            `Drift on ${mv.slug}.${col}: CSV=${csvRow[col]} vs DB=${mv[col]}`,
          );
        }
      }
    },
  }),

  // =========================================================================
  // T4-08 — Data Integrity Auditor: Coverage, Homonyms, Audit CLI & Dual-Mode
  // =========================================================================
  defineTest({
    id: 'T4-08',
    tier: 4,
    feature: ['F1', 'F5', 'F7', 'F9', 'F10'],
    title: 'Data Integrity Auditor — Coverage Transparency, Homonyms, Read-Only Audit CLI & Pilot-Seed Dual-Mode Verification',
    modes: ['live', 'seed'],
    async run({ mode, baseUrl, seedBaseUrl, db, databaseUrl, http, cli, fixtures }) {
      if (mode === 'seed') {
        await verifySeedAuditorContract(baseUrl, http, fixtures);
        return;
      }

      // 1. Transparency Ledger & DB Parity (/coverage, /methodology, /data-sources)
      const cov = await http.getHtml(baseUrl, '/coverage');
      assert.equal(cov.status, 200);
      assertIndexable(cov, '/coverage');
      assertNoBadStatTokens(cov, '/coverage');
      assert.ok(hasJsonLdType(cov.jsonLd, 'Dataset'), '/coverage missing Dataset JSON-LD');

      const covVis = stripHtmlTags(cov.text);
      assert.doesNotMatch(covVis, /Roster\s+Only\s*\/\s*Planned/i, '/coverage collapsed Roster Only / Planned');
      for (const re of [/Full\s+Stats/i, /Matchday\s+Sheets/i, /Roster\s+Only/i, /\bPlanned\b/i]) {
        assert.match(covVis, re, `/coverage missing distinct status bucket ${re}`);
      }

      const dbStatusRows = await db.rows(
        `SELECT coverage_status, COUNT(*)::int AS cnt FROM competition_seasons GROUP BY coverage_status`,
      );
      const byStatus = new Map(dbStatusRows.map((r) => [r.coverage_status, Number(r.cnt)]));
      for (const st of fixtures.FOUR_COVERAGE_STATUSES) {
        const val = byStatus.get(st) || 0;
        assert.ok(includesNumberVariant(covVis, val), `/coverage missing DB count ${val} for status=${st}`);
      }

      assert.ok(cov.links.includes('/data-sources'), '/coverage missing link to /data-sources');
      const ds = await http.getHtml(baseUrl, '/data-sources');
      assert.equal(ds.status, 200);
      assertIndexable(ds, '/data-sources');
      assertNoBadStatTokens(ds, '/data-sources');
      const dsVis = stripHtmlTags(ds.text);
      assert.match(dsVis, /Cricsheet/i);
      assert.match(dsVis, /CC-BY/i);
      assert.match(dsVis, /Wikidata/i);
      assert.match(dsVis, /CC0/i);
      assert.match(dsVis, /Wikipedia|Wikimedia/i);
      assert.match(dsVis, /CC-BY-SA/i);

      const meth = await http.getHtml(baseUrl, '/methodology');
      assert.equal(meth.status, 200);
      assertIndexable(meth, '/methodology');
      assertNoBadStatTokens(meth, '/methodology');
      const methVis = stripHtmlTags(meth.text);
      assert.match(methVis, /coverage[_ ]status|Full\s+Stats/i, '/methodology missing coverage_status documentation');
      assert.match(methVis, /entity\s+resolution|deterministic/i, '/methodology missing deterministic entity resolution docs');
      assert.match(methVis, /entity_resolution_queue|resolution\s+queue/i, '/methodology missing entity_resolution_queue docs');
      assert.match(methVis, /Tier\s+D/i, '/methodology missing Tier D documentation');
      assert.match(methVis, /noindex/i, '/methodology missing noindex documentation');

      // 2. Homonym Search -> Multi-Profile Inspection -> Distinct External IDs Proof
      for (const [query, minHits] of [
        ['Imran Khan', 5],
        ['Rashid Khan', 3],
        ['Rohit Sharma', 3],
      ]) {
        const search = await http.getJson(
          baseUrl,
          `/api/search.json?q=${encodeURIComponent(query)}&type=player&limit=20`,
        );
        assert.equal(search.status, 200);
        assert.equal(search.parseError, null);
        assert.ok(Array.isArray(search.data?.items));
        for (const item of search.data.items) {
          assert.equal(item.type, 'player', `type=player search "${query}" leaked type=${item.type}`);
        }
        const uniqueSlugs = [
          ...new Set(
            search.data.items
              .filter((i) => typeof i.href === 'string' && i.href.startsWith('/players/'))
              .map((i) => i.href.replace(/^\/players\//, '').split(/[?#]/)[0]),
          ),
        ];
        assert.ok(
          uniqueSlugs.length >= minHits,
          `Homonym search "${query}": expected >= ${minHits} distinct slugs, got ${uniqueSlugs.length}`,
        );

        const pair = uniqueSlugs.slice(0, 2);
        const dbExtRows = await db.rows(
          `SELECT p.id AS person_id, p.slug, pei.source_id, pei.external_id
           FROM persons p
           LEFT JOIN person_external_ids pei ON pei.person_id = p.id
           WHERE p.slug = ANY($1::text[])`,
          [pair],
        );

        const bySlug = new Map();
        for (const r of dbExtRows) {
          if (!bySlug.has(r.slug)) {
            bySlug.set(r.slug, { personId: r.person_id, pairs: new Set(), displayIds: [] });
          }
          if (r.source_id && r.external_id) {
            bySlug.get(r.slug).pairs.add(`${r.source_id}:${r.external_id}`);
            if (['cricsheet', 'wikidata', 'cricinfo_key'].includes(r.source_id)) {
              bySlug.get(r.slug).displayIds.push(r.external_id);
            }
          }
        }
        assert.equal(bySlug.size, 2, `Homonym "${query}" pair ${pair.join(', ')} missing from DB`);
        const infoA = bySlug.get(pair[0]);
        const infoB = bySlug.get(pair[1]);
        assert.notEqual(infoA.personId, infoB.personId, `Homonyms ${pair[0]} & ${pair[1]} share person_id!`);
        for (const key of infoA.pairs) {
          assert.ok(!infoB.pairs.has(key), `Homonyms ${pair[0]} & ${pair[1]} share external ID ${key}`);
        }

        for (const slug of pair) {
          const prof = await http.getHtml(baseUrl, `/players/${slug}`);
          assert.equal(prof.status, 200);
          assertNoBadStatTokens(prof, `/players/${slug}`);
          const info = bySlug.get(slug);
          assert.ok(info.displayIds.length >= 1, `Homonym ${slug} has no deterministic external IDs in DB`);
          const vis = stripHtmlTags(prof.text);
          assert.ok(
            info.displayIds.some((id) => vis.includes(id)),
            `Homonym profile /players/${slug} did not visibly render any deterministic external ID (${info.displayIds.join(', ')})`,
          );
        }
      }

      // 3. Read-Only scripts/audit-data-capture.py CLI Gate
      const audit = await cli.runAuditScript({ databaseUrl });
      assert.equal(audit.timedOut, false, 'scripts/audit-data-capture.py timed out');
      assert.equal(
        audit.exitCode,
        0,
        `scripts/audit-data-capture.py failed (exit=${audit.exitCode}): ${audit.stderr || audit.stdout}`,
      );
      assert.match(
        audit.stdout,
        /ALL DATA INTEGRITY ASSERTIONS PASSED \(0 VIOLATIONS\)/i,
        'audit-data-capture.py stdout missing ALL DATA INTEGRITY ASSERTIONS PASSED (0 VIOLATIONS)',
      );
      assert.doesNotMatch(audit.stderr, /INTEGRITY VIOLATION/i, 'audit-data-capture.py stderr reported INTEGRITY VIOLATION');

      // 4. Pilot-Seed Mode Independent Verification (reuse seedBaseUrl or spawn isolated ephemeral seed server)
      if (seedBaseUrl) {
        await verifySeedAuditorContract(seedBaseUrl, http, fixtures);
      } else {
        const freePort = await findFreePort();
        const ephemeral = await startServer({ mode: 'seed', port: freePort });
        try {
          await verifySeedAuditorContract(ephemeral.baseUrl, http, fixtures);
        } finally {
          await ephemeral.stop();
        }
      }
    },
  }),
];

export default tests;
