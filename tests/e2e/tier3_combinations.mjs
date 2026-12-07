import assert from 'node:assert/strict';
import { decodeHtmlEntities } from './lib/http.mjs';
import { defineTest } from './lib/registry.mjs';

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

function extractTbodies(html) {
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
  const tbodies = extractTbodies(tableHtml);
  const sources = tbodies.length > 0 ? tbodies : [String(tableHtml || '')];
  for (const src of sources) {
    const rows = [...src.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)];
    for (const m of rows) {
      const text = stripHtmlTags(m[1]);
      if (rowRegex.test(text)) {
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
  const tbodies = extractTbodies(html);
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

export const tests = [
  // =========================================================================
  // T3-01 — Women's + Associate + T20I filtering, pagination, nation & player
  // =========================================================================
  defineTest({
    id: 'T3-01',
    tier: 3,
    feature: ['F6', 'F9', 'F10'],
    title: "Women's + Associate + T20I multi-filter pagination, nation profile, and player profile consistency",
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      const fullMembers = new Set(fixtures.ICC_FULL_MEMBERS);

      // 1. Women's Associate Pagination
      const p1 = await http.getHtml(baseUrl, '/players?gender=women&format=associate&page=1');
      const p2 = await http.getHtml(baseUrl, '/players?gender=women&format=associate&page=2');
      assert.equal(p1.status, 200, `page 1 expected HTTP 200, got ${p1.status}`);
      assert.equal(p2.status, 200, `page 2 expected HTTP 200, got ${p2.status}`);
      assertNoindex(p1, '/players?gender=women&format=associate&page=1');
      assertNoindex(p2, '/players?gender=women&format=associate&page=2');
      assertNoBadStatTokens(p1, '/players?gender=women&format=associate&page=1');
      assertNoBadStatTokens(p2, '/players?gender=women&format=associate&page=2');

      const slugs1 = extractOrderedEntitySlugs(extractTbodyHtml(p1.text), '/players/');
      const slugs2 = extractOrderedEntitySlugs(extractTbodyHtml(p2.text), '/players/');
      assert.ok(slugs1.length >= 10, `Expected >= 10 women associate slugs on page 1, got ${slugs1.length}`);
      assert.ok(slugs2.length >= 1, `Expected >= 1 women associate slug on page 2, got ${slugs2.length}`);
      const set1 = new Set(slugs1);
      const overlap = slugs2.filter((s) => set1.has(s)).length;
      assert.ok(
        overlap < slugs2.length,
        `Pagination inactive on /players?gender=women&format=associate: page 2 overlapped ${overlap}/${slugs2.length} with page 1`,
      );

      const sampleSlugs = slugs1.slice(0, 15);
      const dbSample = await db.rows(
        `SELECT slug, gender, is_indexable, national_team_codes
         FROM mv_player_career_summary
         WHERE slug = ANY($1::text[])`,
        [sampleSlugs],
      );
      assert.equal(
        dbSample.length,
        sampleSlugs.length,
        `Expected all ${sampleSlugs.length} sampled page-1 slugs in mv_player_career_summary, found ${dbSample.length}`,
      );
      for (const row of dbSample) {
        assert.equal(row.gender, 'women', `Non-women player leaked into women associate directory: ${row.slug} (${row.gender})`);
        assert.equal(row.is_indexable, true, `Non-indexable player leaked into directory: ${row.slug}`);
        const codes = Array.isArray(row.national_team_codes) ? row.national_team_codes : [];
        const hasAssociateCode = codes.some((c) => !fullMembers.has(String(c).toUpperCase()));
        assert.ok(
          hasAssociateCode,
          `Full-Member-only player leaked into associate filter: ${row.slug} codes=${JSON.stringify(codes)}`,
        );
      }

      // 2. Women's + Associate Nation + T20I Combined Filter
      const anchorSlugs = {};
      for (const [code, hex] of [
        ['NEP', 'dfdaca74'],
        ['THA', 'f6ddfe08'],
      ]) {
        const dbCount = await db.scalarNumber(
          `SELECT COUNT(*)::int
           FROM mv_player_career_summary
           WHERE is_indexable = TRUE
             AND gender = 'women'
             AND t20i_matches > 0
             AND $1 = ANY(national_team_codes)`,
          [code],
        );
        assert.ok(dbCount >= 20, `Expected >= 20 indexable women T20I players for ${code}, got ${dbCount}`);

        const dirPage = await http.getHtml(baseUrl, `/players?gender=women&format=t20i&nation=${code}`);
        assert.equal(dirPage.status, 200, `/players?gender=women&format=t20i&nation=${code} expected HTTP 200`);
        assertNoindex(dirPage, `/players?gender=women&format=t20i&nation=${code}`);
        assertNoBadStatTokens(dirPage, `/players?gender=women&format=t20i&nation=${code}`);

        const headerText = stripHtmlTags(extractHeaderBeforeFirstTable(dirPage.text));
        assert.ok(
          includesNumberVariant(headerText, dbCount),
          `/players?gender=women&format=t20i&nation=${code}: header summary did not display exact DB count ${dbCount}`,
        );

        const renderedSlugs = extractOrderedEntitySlugs(extractTbodyHtml(dirPage.text), '/players/');
        assert.ok(
          renderedSlugs.length >= 10,
          `/players?gender=women&format=t20i&nation=${code}: expected >= 10 rows in tbody, got ${renderedSlugs.length}`,
        );

        const renderedDb = await db.rows(
          `SELECT slug, gender, t20i_matches, national_team_codes
           FROM mv_player_career_summary
           WHERE slug = ANY($1::text[])`,
          [renderedSlugs],
        );
        assert.equal(renderedDb.length, renderedSlugs.length, `Missing DB rows for rendered ${code} women T20I slugs`);
        for (const r of renderedDb) {
          assert.equal(r.gender, 'women', `${code} women filter leaked gender=${r.gender} (${r.slug})`);
          assert.ok(Number(r.t20i_matches) > 0, `${code} t20i filter leaked 0-T20I player ${r.slug}`);
          assert.ok(
            Array.isArray(r.national_team_codes) && r.national_team_codes.includes(code),
            `${code} nation filter leaked player ${r.slug} with codes=${JSON.stringify(r.national_team_codes)}`,
          );
        }

        const anchorSlug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', hex);
        assert.ok(anchorSlug, `Could not resolve Cricsheet anchor ${hex} for ${code}`);
        anchorSlugs[code] = anchorSlug;
        assert.ok(
          renderedSlugs.includes(anchorSlug),
          `Expected anchor ${anchorSlug} (${hex}) in /players?gender=women&format=t20i&nation=${code}`,
        );
      }

      // 3. Nation Profile <-> Player Profile Consistency
      for (const codeLower of ['tha', 'nep']) {
        const nationPage = await http.getHtml(baseUrl, `/nations/${codeLower}`);
        assert.equal(nationPage.status, 200, `/nations/${codeLower} expected HTTP 200`);
        assertNoBadStatTokens(nationPage, `/nations/${codeLower}`);
        assert.ok(
          hasJsonLdType(nationPage.jsonLd, 'CollectionPage'),
          `/nations/${codeLower} missing CollectionPage JSON-LD`,
        );
        const vis = stripHtmlTags(nationPage.text);
        assert.match(vis, /Associate/i, `/nations/${codeLower} should identify as Associate`);
        assert.doesNotMatch(vis, /ICC\s+Full\s+Member/i, `/nations/${codeLower} must not claim Full Member`);
        assert.ok(
          nationPage.links.some((l) => l === '/associates' || l.startsWith('/associates?')),
          `/nations/${codeLower} missing link to /associates`,
        );
        assert.ok(
          nationPage.links.some((l) => l === '/womens-cricket' || l.startsWith('/womens-cricket?')),
          `/nations/${codeLower} missing link to /womens-cricket`,
        );
        const nationPlayerLinks = extractEntityLinks(extractTbodyHtml(nationPage.text), '/players/');
        assert.ok(
          nationPlayerLinks.size >= 10,
          `/nations/${codeLower}: expected >= 10 player links in tbody, got ${nationPlayerLinks.size}`,
        );
      }

      const thaSlug = anchorSlugs.THA;
      const thaMv = await db.one(
        `SELECT slug, t20i_matches FROM mv_player_career_summary WHERE slug = $1`,
        [thaSlug],
      );
      assert.ok(thaMv && Number(thaMv.t20i_matches) > 0, `Expected positive t20i_matches for ${thaSlug}`);

      const thaProfile = await http.getHtml(baseUrl, `/players/${thaSlug}`);
      assert.equal(thaProfile.status, 200, `/players/${thaSlug} expected HTTP 200`);
      assertIndexable(thaProfile, `/players/${thaSlug}`);
      assertNoBadStatTokens(thaProfile, `/players/${thaSlug}`);
      const profileVis = stripHtmlTags(thaProfile.text);
      assert.match(profileVis, /Women/i, `/players/${thaSlug} missing Women label`);
      assert.ok(
        thaProfile.links.some((l) => l.toLowerCase() === '/nations/tha'),
        `/players/${thaSlug} missing link href="/nations/tha"`,
      );
      assert.ok(
        thaProfile.links.some((l) => l.toLowerCase() === '/associates'),
        `/players/${thaSlug} missing link href="/associates"`,
      );
      assert.ok(
        includesNumberVariant(profileVis, Number(thaMv.t20i_matches)),
        `/players/${thaSlug} missing exact DB t20i_matches=${thaMv.t20i_matches}`,
      );
    },
  }),

  // =========================================================================
  // T3-02 — Historical legend Career Archive + Cricsheet separation + Cap + Name
  // =========================================================================
  defineTest({
    id: 'T3-02',
    tier: 3,
    feature: ['F5', 'F8', 'F10'],
    title: 'Historical legend Career Archive, Cricsheet separation, official cap number, and expanded full name',
    modes: ['live'],
    async run({ baseUrl, db, http, fixtures }) {
      const tendulkar = await db.one(
        `SELECT p.id, p.slug, p.full_name, mv.test_matches, mv.odi_matches,
                mv.total_stints, mv.total_matches, mv.has_career_archive, mv.is_indexable
         FROM persons p
         JOIN person_external_ids pei ON pei.person_id = p.id
         JOIN mv_player_career_summary mv ON mv.person_id = p.id
         WHERE pei.source_id = 'cricsheet' AND pei.external_id = $1`,
        [fixtures.HISTORICAL_LEGENDS.tendulkar.cricsheet],
      );
      const bradman = await db.one(
        `SELECT p.id, p.slug, p.full_name, mv.test_matches, mv.odi_matches,
                mv.full_stats_stints, mv.matchday_stints, mv.total_matches, mv.total_runs, mv.total_wickets,
                mv.has_career_archive, mv.is_indexable
         FROM persons p
         JOIN person_external_ids pei ON pei.person_id = p.id
         JOIN mv_player_career_summary mv ON mv.person_id = p.id
         WHERE pei.source_id = 'cricsheet' AND pei.external_id = $1`,
        [fixtures.HISTORICAL_LEGENDS.bradman.cricsheet],
      );
      assert.ok(tendulkar, 'Sachin Tendulkar (d2c2b2d5) missing from DB');
      assert.ok(bradman, 'Don Bradman (73d630e7) missing from DB');

      // 1. Expanded full names (F5)
      assert.match(
        tendulkar.full_name,
        /Sachin.*Tendulkar/i,
        `Expected expanded full_name for Tendulkar, got "${tendulkar.full_name}"`,
      );
      assert.match(
        bradman.full_name,
        /Don.*Bradman/i,
        `Expected expanded full_name for Bradman, got "${bradman.full_name}"`,
      );

      // 2. Search discovery via /api/search.json?type=player
      const tHit = await fixtures.resolvePlayerBySearch(
        baseUrl,
        'Sachin Tendulkar',
        (c) => c.slug === tendulkar.slug,
        { limit: 20 },
      );
      assert.ok(tHit, `Search "Sachin Tendulkar" did not return slug=${tendulkar.slug}`);
      const bHit = await fixtures.resolvePlayerBySearch(
        baseUrl,
        'Don Bradman',
        (c) => c.slug === bradman.slug,
        { limit: 20 },
      );
      assert.ok(bHit, `Search "Don Bradman" did not return slug=${bradman.slug}`);

      // 3. DB Separation & Official Cap Parity (F8)
      const tPs = await db.rows(
        `SELECT format, COALESCE(SUM(matches), 0)::int AS m
         FROM player_seasons
         WHERE person_id = $1 AND format IN ('test', 'odi')
         GROUP BY format`,
        [tendulkar.id],
      );
      const tPsMap = new Map(tPs.map((r) => [r.format, Number(r.m)]));
      const tTestMv = Number(tendulkar.test_matches);
      const tOdiMv = Number(tendulkar.odi_matches);
      assert.ok(
        tTestMv >= 70 && tTestMv <= 105,
        `Tendulkar mv.test_matches=${tTestMv} out of Cricsheet ball-by-ball window [70, 105]`,
      );
      assert.ok(
        tOdiMv >= 130 && tOdiMv <= 170,
        `Tendulkar mv.odi_matches=${tOdiMv} out of Cricsheet ball-by-ball window [130, 170]`,
      );
      assert.equal(tTestMv, tPsMap.get('test') || 0, 'Tendulkar mv.test_matches must equal SUM(player_seasons)');
      assert.equal(tOdiMv, tPsMap.get('odi') || 0, 'Tendulkar mv.odi_matches must equal SUM(player_seasons)');

      const tArchiveRows = await db.rows(
        `SELECT format, matches, runs, hundreds, source_id, as_of_date
         FROM player_career_totals
         WHERE person_id = $1 AND format IN ('test', 'odi')`,
        [tendulkar.id],
      );
      const tArch = new Map(tArchiveRows.map((r) => [r.format, r]));
      const tArchTest = tArch.get('test');
      const tArchOdi = tArch.get('odi');
      assert.ok(tArchTest, 'Tendulkar missing Test row in player_career_totals');
      assert.equal(Number(tArchTest.matches), 200, `Tendulkar archive test matches=${tArchTest.matches}`);
      assert.equal(Number(tArchTest.runs), 15921, `Tendulkar archive test runs=${tArchTest.runs}`);
      assert.equal(Number(tArchTest.hundreds), 51, `Tendulkar archive test hundreds=${tArchTest.hundreds}`);
      assert.equal(tArchTest.source_id, 'wikipedia', `Expected wikipedia source_id, got ${tArchTest.source_id}`);
      assert.ok(tArchTest.as_of_date, 'Tendulkar archive test row missing as_of_date');

      assert.ok(tArchOdi, 'Tendulkar missing ODI row in player_career_totals');
      assert.equal(Number(tArchOdi.matches), 463, `Tendulkar archive ODI matches=${tArchOdi.matches}`);
      assert.equal(Number(tArchOdi.runs), 18426, `Tendulkar archive ODI runs=${tArchOdi.runs}`);
      assert.equal(Number(tArchOdi.hundreds), 49, `Tendulkar archive ODI hundreds=${tArchOdi.hundreds}`);
      assert.equal(tArchOdi.source_id, 'wikipedia');
      assert.ok(tArchOdi.as_of_date, 'Tendulkar archive ODI row missing as_of_date');

      const tCap = await db.one(
        `SELECT cap_number FROM player_honors
         WHERE person_id = $1 AND honor_type = 'test_cap' AND cap_number = 187
         LIMIT 1`,
        [tendulkar.id],
      );
      assert.ok(tCap, 'Tendulkar missing official test_cap cap_number=187 in player_honors');

      assert.equal(Number(bradman.full_stats_stints), 0, `Bradman must have 0 full_stats_stints, got ${bradman.full_stats_stints}`);
      assert.equal(Number(bradman.matchday_stints), 0, `Bradman must have 0 matchday_stints, got ${bradman.matchday_stints}`);
      assert.equal(Number(bradman.total_matches), 0, `Bradman must have 0 Cricsheet matches, got ${bradman.total_matches}`);
      assert.equal(Number(bradman.total_runs), 0, `Bradman must have 0 Cricsheet runs, got ${bradman.total_runs}`);
      assert.equal(Number(bradman.total_wickets), 0, `Bradman must have 0 Cricsheet wickets, got ${bradman.total_wickets}`);
      assert.equal(bradman.has_career_archive, true, 'Bradman must have has_career_archive=true');
      assert.equal(bradman.is_indexable, true, 'Bradman must be indexable via career archive');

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
        [bradman.id],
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

      const bArchTest = await db.one(
        `SELECT matches, runs, batting_avg, hundreds, source_id, as_of_date
         FROM player_career_totals
         WHERE person_id = $1 AND format = 'test'
         LIMIT 1`,
        [bradman.id],
      );
      assert.ok(bArchTest, 'Bradman missing Test row in player_career_totals');
      assert.equal(Number(bArchTest.matches), 52);
      assert.equal(Number(bArchTest.runs), 6996);
      assert.ok(Math.abs(Number(bArchTest.batting_avg) - 99.94) < 0.02, `Bradman batting_avg=${bArchTest.batting_avg}`);
      assert.equal(Number(bArchTest.hundreds), 29);

      // 4. SSR Cross-Surface Verification (F10)
      const tPage = await http.getHtml(baseUrl, `/players/${tendulkar.slug}`);
      assert.equal(tPage.status, 200);
      assertIndexable(tPage, `/players/${tendulkar.slug}`);
      assertNoBadStatTokens(tPage, `/players/${tendulkar.slug}`);
      const tVis = stripHtmlTags(tPage.text);
      assert.match(tVis, /Sachin.*Tendulkar/i, 'Tendulkar profile missing expanded name');
      const tSummaryTbl = findCareerSummaryTable(tPage.text);
      assert.ok(tSummaryTbl, 'Tendulkar profile missing Career Summary by Format table');
      const tTestRow = extractRowMatchingText(tSummaryTbl, /\bTest\b/i);
      assert.ok(tTestRow && includesNumberVariant(stripHtmlTags(tTestRow), tTestMv), 'Tendulkar Career Summary Test row missing Cricsheet test_matches');
      assert.match(tVis, /15,?921/, 'Tendulkar profile missing Career Archive 15,921 Test runs');
      assert.match(tVis, /18,?426/, 'Tendulkar profile missing Career Archive 18,426 ODI runs');
      assert.match(tVis, /Wikipedia/i, 'Tendulkar profile missing Wikipedia attribution');
      assert.match(tVis, /20\d{2}-\d{2}-\d{2}|as of/i, 'Tendulkar profile missing archive as_of_date');
      assert.ok(
        tPage.links.some((l) => l.toLowerCase().includes('/honors/test-caps')) &&
          /(?:#\s*187\b|\bCap\s*#?\s*187\b)/i.test(tVis),
        'Tendulkar profile missing official Test cap #187 and /honors/test-caps link',
      );

      const testCapsPage = await http.getHtml(baseUrl, '/honors/test-caps');
      assert.equal(testCapsPage.status, 200);
      assertNoBadStatTokens(testCapsPage, '/honors/test-caps');
      assert.match(stripHtmlTags(testCapsPage.text), /(?:#\s*\d+|\bCap\s*#?\s*\d+)/i, '/honors/test-caps missing numbered cap entries');

      const bPage = await http.getHtml(baseUrl, `/players/${bradman.slug}`);
      assert.equal(bPage.status, 200);
      assertIndexable(bPage, `/players/${bradman.slug}`);
      assertNoBadStatTokens(bPage, `/players/${bradman.slug}`);
      const bVis = stripHtmlTags(bPage.text);
      assert.match(bVis, /Don.*Bradman/i, 'Bradman profile missing expanded name');
      assert.match(bVis, /99\.94/, 'Bradman profile missing 99.94 average');
      assert.match(bVis, /6,?996/, 'Bradman profile missing 6,996 runs');
      assert.match(bVis, /Wikipedia/i, 'Bradman profile missing Wikipedia attribution');
      assert.match(bVis, /20\d{2}-\d{2}-\d{2}|as of/i, 'Bradman profile missing archive as_of_date');
      const bSeasonTbl = findTableByHeaders(bPage.text, [/Competition/i, /Season/i]);
      if (bSeasonTbl) {
        const theadMatch = /<thead\b[^>]*>([\s\S]*?)<\/thead>/i.exec(bSeasonTbl);
        const thHeaders = theadMatch
          ? [...theadMatch[1].matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/gi)].map((m) => stripHtmlTags(m[1]))
          : [];
        const statColIndices = new Set();
        thHeaders.forEach((hdr, idx) => {
          if (/^(?:mat(?:ches)?|runs|wkt(?:s|ickets)?)$/i.test(hdr)) statColIndices.add(idx);
        });
        const bSeasonTrs = [...extractTbodyHtml(bSeasonTbl).matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)];
        for (const tr of bSeasonTrs) {
          const rowHtml = tr[1];
          const rowVis = stripHtmlTags(rowHtml);
          assert.doesNotMatch(
            rowVis,
            /Full\s+Stats|Matchday\s+Sheets/i,
            `Bradman season table must not show Full Stats/Matchday rows: "${rowVis}"`,
          );
          const labeledCells = [...rowHtml.matchAll(/<td\b[^>]*data-label=["']([^"']*)["'][^>]*>([\s\S]*?)<\/td>/gi)];
          if (labeledCells.length > 0) {
            for (const cell of labeledCells) {
              const label = decodeHtmlEntities(cell[1]).trim();
              if (/^(?:mat(?:ches)?|runs|wkt(?:s|ickets)?)$/i.test(label)) {
                const cellText = stripHtmlTags(cell[2]);
                const mNum = /\d+/.exec(cellText.replace(/,/g, ''));
                assert.ok(
                  !mNum || Number(mNum[0]) === 0,
                  `Bradman season row has fabricated non-zero ${label}="${cellText}": "${rowVis}"`,
                );
              }
            }
          } else if (statColIndices.size > 0) {
            const tds = [...rowHtml.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) => stripHtmlTags(m[1]));
            for (const idx of statColIndices) {
              const cellText = tds[idx] || '';
              const mNum = /\d+/.exec(cellText.replace(/,/g, ''));
              assert.ok(
                !mNum || Number(mNum[0]) === 0,
                `Bradman season row col[${idx}] (${thHeaders[idx]}) has fabricated non-zero value "${cellText}": "${rowVis}"`,
              );
            }
          }
        }
      }
    },
  }),

  // =========================================================================
  // T3-03 — Domestic-only players across profile, Career Summary, OG, CSV, /compare
  // =========================================================================
  defineTest({
    id: 'T3-03',
    tier: 3,
    feature: ['F3', 'F9', 'F10'],
    title: 'Domestic-only players (Sam Northeast, Jamie Porter) across 7-format header, Career Summary, OG PNG, CSV, and /compare',
    modes: ['live'],
    timeoutMs: 90_000,
    async run({ baseUrl, db, http }) {
      const anchors = [
        { label: 'Sam Northeast', hex: '7e4c8ba3', keyMetric: 'runs' },
        { label: 'Jamie Porter', hex: '5b6d248a', keyMetric: 'wickets' },
      ];

      const resolved = [];
      for (const a of anchors) {
        const mv = await db.one(
          `SELECT mv.*
           FROM mv_player_career_summary mv
           JOIN person_external_ids pei ON pei.person_id = mv.person_id
           WHERE pei.source_id = 'cricsheet' AND pei.external_id = $1`,
          [a.hex],
        );
        assert.ok(mv, `Missing mv_player_career_summary row for ${a.label} (${a.hex})`);
        assert.equal(Number(mv.test_matches), 0);
        assert.equal(Number(mv.odi_matches), 0);
        assert.equal(Number(mv.t20i_matches), 0);
        assert.equal(Number(mv.franchise_t20_matches), 0);
        assert.ok(Number(mv.first_class_matches) >= 100, `${a.label} first_class_matches=${mv.first_class_matches}`);
        assert.ok(Number(mv.list_a_matches) >= 30, `${a.label} list_a_matches=${mv.list_a_matches}`);
        assert.ok(Number(mv.domestic_t20_matches) >= 15, `${a.label} domestic_t20_matches=${mv.domestic_t20_matches}`);
        assert.equal(
          Number(mv.total_matches),
          Number(mv.first_class_matches) + Number(mv.list_a_matches) + Number(mv.domestic_t20_matches),
          `${a.label} total_matches mismatch with 3 domestic formats`,
        );
        if (a.keyMetric === 'runs') {
          assert.ok(Number(mv.total_runs) >= 10000, `${a.label} expected >= 10000 total_runs, got ${mv.total_runs}`);
        } else {
          assert.ok(Number(mv.total_wickets) >= 500, `${a.label} expected >= 500 total_wickets, got ${mv.total_wickets}`);
        }

        const fmtRows = await db.rows(
          `SELECT format, matches, runs, wickets
           FROM mv_player_format_career
           WHERE person_id = $1`,
          [mv.person_id],
        );
        const fmtMap = new Map(fmtRows.map((r) => [r.format, r]));
        assert.ok(fmtMap.has('first_class') && fmtMap.has('list_a') && fmtMap.has('domestic_t20'));

        // Profile header + Career Summary by Format
        const page = await http.getHtml(baseUrl, `/players/${mv.slug}`);
        assert.equal(page.status, 200, `/players/${mv.slug} expected HTTP 200`);
        assertIndexable(page, `/players/${mv.slug}`);
        assertNoBadStatTokens(page, `/players/${mv.slug}`);

        const headerText = stripHtmlTags(extractHeaderBeforeFirstTable(page.text));
        assert.doesNotMatch(
          headerText,
          /\b0\s+total\s+(?:runs|wickets)\b/i,
          `/players/${mv.slug}: header showed 0 total runs/wickets for domestic grinder`,
        );
        assert.ok(
          includesNumberVariant(headerText, Number(mv.total_matches)),
          `/players/${mv.slug}: header missing total_matches=${mv.total_matches}`,
        );
        const primaryVal = a.keyMetric === 'runs' ? Number(mv.total_runs) : Number(mv.total_wickets);
        assert.ok(
          includesNumberVariant(headerText, primaryVal),
          `/players/${mv.slug}: header missing total_${a.keyMetric}=${primaryVal}`,
        );

        const summaryTbl = findCareerSummaryTable(page.text);
        assert.ok(summaryTbl, `/players/${mv.slug}: missing Career Summary by Format table`);
        for (const [fmtKey, rowRe] of [
          ['first_class', /First[- ]?Class/i],
          ['list_a', /List\s+A/i],
          ['domestic_t20', /Domestic\s+T20/i],
        ]) {
          const fRow = fmtMap.get(fmtKey);
          const trHtml = extractRowMatchingText(summaryTbl, rowRe);
          assert.ok(trHtml, `/players/${mv.slug}: Career Summary missing ${fmtKey} row`);
          const trText = stripHtmlTags(trHtml);
          assert.ok(
            includesNumberVariant(trText, Number(fRow.matches)),
            `/players/${mv.slug}: Career Summary ${fmtKey} row missing matches=${fRow.matches}`,
          );
          const statVal = a.keyMetric === 'runs' ? Number(fRow.runs) : Number(fRow.wickets);
          assert.ok(
            includesNumberVariant(trText, statVal),
            `/players/${mv.slug}: Career Summary ${fmtKey} row missing ${a.keyMetric}=${statVal}`,
          );
        }

        // OG PNG
        const og = await http.getPng(baseUrl, `/players/${mv.slug}/og.png`);
        assertValidOgPng(og, `/players/${mv.slug}/og.png`);

        resolved.push({ ...a, mv });
      }

      // CSV Export Parity
      const csv = await http.getCsv(baseUrl, '/exports/players.csv', { timeoutMs: 90_000 });
      assert.equal(csv.status, 200);
      assert.equal(csv.parseErrors.length, 0, `CSV parse errors: ${csv.parseErrors.join('; ')}`);
      const csvBySlug = new Map(csv.rows.map((r) => [r.slug, r]));
      for (const item of resolved) {
        const row = csvBySlug.get(item.mv.slug);
        assert.ok(row, `${item.label} (${item.mv.slug}) missing from /exports/players.csv`);
        for (const col of [
          'first_class_matches',
          'list_a_matches',
          'domestic_t20_matches',
          'total_matches',
          'total_runs',
          'total_wickets',
        ]) {
          assert.ok(csv.columns.includes(col), `/exports/players.csv missing required column "${col}"`);
          assert.equal(
            Number(row[col]),
            Number(item.mv[col]),
            `CSV ${col} mismatch for ${item.mv.slug}: csv=${row[col]} vs mv=${item.mv[col]}`,
          );
        }
      }

      // /compare + /compare/og.png Parity
      const [northeast, porter] = resolved;
      const compareUrl = `/compare?a=${northeast.mv.slug}&b=${porter.mv.slug}`;
      const cmp = await http.getHtml(baseUrl, compareUrl);
      assert.equal(cmp.status, 200, `${compareUrl} expected HTTP 200`);
      assertNoindex(cmp, compareUrl);
      assertNoBadStatTokens(cmp, compareUrl);
      const cmpVis = stripHtmlTags(cmp.text);
      assert.match(cmpVis, /Northeast/i, `${compareUrl} missing Sam Northeast`);
      assert.match(cmpVis, /Porter/i, `${compareUrl} missing Jamie Porter`);
      assert.ok(
        includesNumberVariant(cmpVis, Number(northeast.mv.total_runs)),
        `${compareUrl} missing Northeast 7-format total_runs=${northeast.mv.total_runs} (legacy 4-format zero bug)`,
      );
      assert.ok(
        includesNumberVariant(cmpVis, Number(porter.mv.total_wickets)),
        `${compareUrl} missing Porter 7-format total_wickets=${porter.mv.total_wickets} (legacy 4-format zero bug)`,
      );

      const cmpOg = await http.getPng(baseUrl, `/compare/og.png?a=${northeast.mv.slug}&b=${porter.mv.slug}`);
      assertValidOgPng(cmpOg, `/compare/og.png?a=${northeast.mv.slug}&b=${porter.mv.slug}`);
    },
  }),

  // =========================================================================
  // T3-04 — Search typeahead -> /compare?a=&b= -> /compare/og.png (dual-mode)
  // =========================================================================
  defineTest({
    id: 'T3-04',
    tier: 3,
    feature: ['F5', 'F9', 'F10'],
    title: 'Search typeahead (/api/search.json?type=player&limit=) -> /compare?a=&b= -> /compare/og.png parity',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const pairs = [
        { qA: 'Perry', slugA: 'ellyse-perry', nameA: /Ellyse\s+Perry/i, qB: 'Mandhana', slugB: 'smriti-mandhana', nameB: /Smriti\s+Mandhana/i },
        { qA: 'Kohli', slugA: 'virat-kohli', nameA: /Virat\s+Kohli/i, qB: 'Bumrah', slugB: 'jasprit-bumrah', nameB: /Jasprit\s+Bumrah/i },
      ];

      for (const pair of pairs) {
        for (const [q, expectedSlug] of [
          [pair.qA, pair.slugA],
          [pair.qB, pair.slugB],
        ]) {
          const res = await http.getJson(
            baseUrl,
            `/api/search.json?q=${encodeURIComponent(q)}&type=player&limit=5`,
          );
          assert.equal(res.status, 200, `search "${q}" expected HTTP 200`);
          assert.equal(res.parseError, null, `search "${q}" JSON parse error: ${res.parseError}`);
          assert.ok(Array.isArray(res.data?.items), `search "${q}" missing items array`);
          assert.ok(
            res.data.items.length >= 1 && res.data.items.length <= 5,
            `search "${q}" limit=5 expected 1..5 items, got ${res.data.items.length}`,
          );
          for (const item of res.data.items) {
            assert.equal(item.type, 'player', `type=player search returned non-player item: ${JSON.stringify(item)}`);
            assert.ok(
              typeof item.href === 'string' && item.href.startsWith('/players/'),
              `type=player search returned invalid href: ${item.href}`,
            );
          }
          assert.ok(
            res.data.items.some((item) => item.href === `/players/${expectedSlug}`),
            `search "${q}" did not include /players/${expectedSlug}`,
          );
        }

        const cmpPath = `/compare?a=${pair.slugA}&b=${pair.slugB}`;
        const cmp = await http.getHtml(baseUrl, cmpPath);
        assert.equal(cmp.status, 200, `${cmpPath} expected HTTP 200`);
        assertNoindex(cmp, cmpPath);
        assertNoBadStatTokens(cmp, cmpPath);
        const vis = stripHtmlTags(cmp.text);
        assert.match(vis, pair.nameA, `${cmpPath} missing ${pair.slugA} name`);
        assert.match(vis, pair.nameB, `${cmpPath} missing ${pair.slugB} name`);
        assert.ok(cmp.links.includes(`/players/${pair.slugA}`), `${cmpPath} missing link to /players/${pair.slugA}`);
        assert.ok(cmp.links.includes(`/players/${pair.slugB}`), `${cmpPath} missing link to /players/${pair.slugB}`);
        assert.ok(
          cmp.text.includes('/api/search.json') && /type=player/i.test(cmp.text),
          `${cmpPath} missing /api/search.json?type=player typeahead picker integration`,
        );
        assert.ok(
          cmp.ogImage && cmp.ogImage.includes('/compare/og.png') && cmp.ogImage.includes(pair.slugA) && cmp.ogImage.includes(pair.slugB),
          `${cmpPath} og:image expected /compare/og.png with both slugs, got ${cmp.ogImage}`,
        );

        const ogFromMeta = await http.getPng(baseUrl, http.toLocalPath(cmp.ogImage));
        assertValidOgPng(ogFromMeta, `og:image (${cmp.ogImage})`);
        const ogDirect = await http.getPng(baseUrl, `/compare/og.png?a=${pair.slugA}&b=${pair.slugB}`);
        assertValidOgPng(ogDirect, `/compare/og.png?a=${pair.slugA}&b=${pair.slugB}`);

        const revPath = `/compare?a=${pair.slugB}&b=${pair.slugA}`;
        const rev = await http.getHtml(baseUrl, revPath);
        assert.equal(rev.status, 200, `${revPath} expected HTTP 200`);
        assertNoBadStatTokens(rev, revPath);
        const revVis = stripHtmlTags(rev.text);
        assert.match(revVis, pair.nameA, `${revPath} missing ${pair.slugA}`);
        assert.match(revVis, pair.nameB, `${revPath} missing ${pair.slugB}`);
      }
    },
  }),

  // =========================================================================
  // T3-05 — Competition -> Season -> Team disambiguated squad -> Player 4-hop
  // =========================================================================
  defineTest({
    id: 'T3-05',
    tier: 3,
    feature: ['F2', 'F9', 'F10'],
    title: 'Competition -> Season scorecard -> Team disambiguated squad (?comp=&season=) -> Player profile 4-hop round-trip',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      // Hop 1: Competition Detail
      const compPage = await http.getHtml(baseUrl, '/competitions/county-championship');
      assert.equal(compPage.status, 200);
      assertNoBadStatTokens(compPage, '/competitions/county-championship');
      assert.ok(
        hasJsonLdType(compPage.jsonLd, 'SportsOrganization'),
        '/competitions/county-championship missing SportsOrganization JSON-LD',
      );
      assert.ok(
        compPage.links.includes('/competitions/county-championship/2025'),
        '/competitions/county-championship missing link to /competitions/county-championship/2025',
      );

      // Hop 2: Season Scorecard
      const csRow = await db.one(
        `SELECT cs.matches_tracked, cs.players_tracked
         FROM competition_seasons cs
         JOIN competitions c ON c.id = cs.competition_id
         WHERE c.slug = 'county-championship' AND cs.season_label = '2025'`,
      );
      assert.ok(csRow && Number(csRow.matches_tracked) > 0, 'Missing county-championship 2025 in competition_seasons');

      const seasonPage = await http.getHtml(baseUrl, '/competitions/county-championship/2025');
      assert.equal(seasonPage.status, 200);
      assertNoBadStatTokens(seasonPage, '/competitions/county-championship/2025');
      assert.ok(
        hasJsonLdType(seasonPage.jsonLd, 'SportsEvent'),
        '/competitions/county-championship/2025 missing SportsEvent JSON-LD',
      );
      assert.ok(
        includesNumberVariant(stripHtmlTags(seasonPage.text), Number(csRow.matches_tracked)),
        `/competitions/county-championship/2025 missing DB matches_tracked=${csRow.matches_tracked}`,
      );
      const teamLinks = extractEntityLinks(seasonPage.text, '/teams/');
      assert.ok(teamLinks.has('/teams/yorkshire'), '/competitions/county-championship/2025 missing /teams/yorkshire link');
      assert.ok(teamLinks.size >= 10, `Expected >= 10 county teams on 2025 scorecard, got ${teamLinks.size}`);

      // Hop 3: Team Disambiguated Squad
      const ccDbRows = await db.rows(
        `SELECT DISTINCT p.slug
         FROM player_seasons ps
         JOIN persons p ON p.id = ps.person_id
         JOIN teams t ON t.id = ps.team_id
         JOIN competitions c ON c.id = ps.competition_id
         WHERE t.slug = 'yorkshire' AND c.slug = 'county-championship' AND ps.season_label = '2025'`,
      );
      const blastDbRows = await db.rows(
        `SELECT DISTINCT p.slug
         FROM player_seasons ps
         JOIN persons p ON p.id = ps.person_id
         JOIN teams t ON t.id = ps.team_id
         JOIN competitions c ON c.id = ps.competition_id
         WHERE t.slug = 'yorkshire' AND c.slug = 'vitality-t20-blast' AND ps.season_label = '2025'`,
      );
      const ccDbSlugs = new Set(ccDbRows.map((r) => r.slug));
      const blastDbSlugs = new Set(blastDbRows.map((r) => r.slug));
      assert.ok(ccDbSlugs.size >= 15, `Expected >= 15 Yorkshire CC 2025 DB players, got ${ccDbSlugs.size}`);
      assert.ok(blastDbSlugs.size >= 12, `Expected >= 12 Yorkshire Blast 2025 DB players, got ${blastDbSlugs.size}`);

      const ccTeamPage = await http.getHtml(baseUrl, '/teams/yorkshire?comp=county-championship&season=2025');
      const blastTeamPage = await http.getHtml(baseUrl, '/teams/yorkshire?comp=vitality-t20-blast&season=2025');
      assert.equal(ccTeamPage.status, 200);
      assert.equal(blastTeamPage.status, 200);
      assertNoindex(ccTeamPage, '/teams/yorkshire?comp=county-championship&season=2025');
      assertNoindex(blastTeamPage, '/teams/yorkshire?comp=vitality-t20-blast&season=2025');
      assertNoBadStatTokens(ccTeamPage, '/teams/yorkshire?comp=county-championship&season=2025');
      assertNoBadStatTokens(blastTeamPage, '/teams/yorkshire?comp=vitality-t20-blast&season=2025');

      const ccUiSlugs = extractOrderedEntitySlugs(extractTbodyHtml(ccTeamPage.text), '/players/');
      const blastUiSlugs = extractOrderedEntitySlugs(extractTbodyHtml(blastTeamPage.text), '/players/');
      assert.ok(ccUiSlugs.length >= 15, `Expected >= 15 Yorkshire CC 2025 UI squad rows, got ${ccUiSlugs.length}`);
      assert.ok(blastUiSlugs.length >= 12, `Expected >= 12 Yorkshire Blast 2025 UI squad rows, got ${blastUiSlugs.length}`);

      for (const s of ccUiSlugs) {
        assert.ok(
          ccDbSlugs.has(s),
          `Yorkshire ?comp=county-championship&season=2025 leaked non-CC player "${s}"`,
        );
      }
      const ccSet = new Set(ccUiSlugs);
      const blastSet = new Set(blastUiSlugs);
      const setsEqual = ccSet.size === blastSet.size && [...ccSet].every((s) => blastSet.has(s));
      assert.ok(!setsEqual, '?comp= failed to disambiguate Yorkshire 2025 County Championship vs Vitality T20 Blast squads');
      assert.ok(
        ccTeamPage.links.includes('/competitions/county-championship/2025'),
        '/teams/yorkshire?comp=county-championship&season=2025 missing back-link to /competitions/county-championship/2025',
      );

      // Hop 4: Player Profile Round-Trip
      const sampledSlug = ccUiSlugs[0];
      const playerPage = await http.getHtml(baseUrl, `/players/${sampledSlug}`);
      assert.equal(playerPage.status, 200, `/players/${sampledSlug} expected HTTP 200`);
      assertNoBadStatTokens(playerPage, `/players/${sampledSlug}`);
      const seasonTbody = extractSeasonTableTbody(playerPage.text);
      assert.ok(
        seasonTbody.includes('/competitions/county-championship'),
        `/players/${sampledSlug} season matrix missing /competitions/county-championship link`,
      );
      assert.ok(
        seasonTbody.includes('/teams/yorkshire'),
        `/players/${sampledSlug} season matrix missing /teams/yorkshire link`,
      );
      assert.ok(
        seasonTbody.includes('/competitions/county-championship/2025'),
        `/players/${sampledSlug} season matrix missing /competitions/county-championship/2025 link`,
      );
    },
  }),

  // =========================================================================
  // T3-06 — Leaderboards multi-filter combinations vs mv_player_format_career
  // =========================================================================
  defineTest({
    id: 'T3-06',
    tier: 3,
    feature: ['F3', 'F6', 'F9', 'F10'],
    title: 'Leaderboards multi-filter combinations (format + gender + nation + metric) vs mv_player_format_career DB parity',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const lbHome = await http.getHtml(baseUrl, '/leaderboards');
      assert.equal(lbHome.status, 200);
      assertNoBadStatTokens(lbHome, '/leaderboards');

      // Parse <select name="metric"> options dynamically
      const selectMatch = /<select\b[^>]*name=["']metric["'][^>]*>([\s\S]*?)<\/select>/i.exec(lbHome.text);
      assert.ok(selectMatch, '/leaderboards missing <select name="metric">');
      const options = [...selectMatch[1].matchAll(/<option\b[^>]*value=["']([^"']+)["'][^>]*>([\s\S]*?)<\/option>/gi)].map(
        (m) => ({ value: decodeHtmlEntities(m[1]).trim(), label: stripHtmlTags(m[2]) }),
      );
      assert.ok(options.length >= 5, `/leaderboards metric select expected >= 5 options, got ${options.length}`);

      const findOption = (re) => options.find((o) => re.test(`${o.value} ${o.label}`))?.value || null;
      const runsVal = findOption(/\bruns\b/i);
      const wicketsVal = findOption(/\bwickets\b/i);
      const avgVal =
        findOption(/batting[_ -]?avg|batting\s+average/i) ||
        options.find(
          (o) => /\bavg\b|\baverage\b/i.test(`${o.value} ${o.label}`) && !/bowl/i.test(`${o.value} ${o.label}`),
        )?.value ||
        null;
      const hundredsVal = findOption(/hundreds|100s|centur/i);
      const fiveWVal = findOption(/five[_ -]?wickets|5w|five[- ]?for/i);

      assert.ok(runsVal, `Missing runs metric option in ${JSON.stringify(options)}`);
      assert.ok(wicketsVal, `Missing wickets metric option in ${JSON.stringify(options)}`);
      assert.ok(avgVal, `Missing batting average metric option in ${JSON.stringify(options)}`);
      assert.ok(hundredsVal, `Missing hundreds/100s metric option in ${JSON.stringify(options)}`);
      assert.ok(fiveWVal, `Missing five-wickets/5w metric option in ${JSON.stringify(options)}`);

      const combos = [
        { format: 'odi', gender: 'women', nation: 'AUS', metric: runsVal, dbCol: 'runs' },
        { format: 'test', gender: 'men', nation: 'IND', metric: wicketsVal, dbCol: 'wickets' },
        { format: 't20i', gender: 'women', nation: null, metric: wicketsVal, dbCol: 'wickets' },
        { format: 'odi', gender: 'men', nation: 'IND', metric: hundredsVal, dbCol: 'hundreds' },
        { format: 'test', gender: 'men', nation: 'IND', metric: fiveWVal, dbCol: 'five_wickets' },
      ];

      for (const c of combos) {
        const params = [c.format, c.gender];
        const nationClause = c.nation ? (params.push(c.nation), `AND $3 = ANY(p.national_team_codes)`) : '';
        const dbTop = await db.rows(
          `SELECT p.slug, m.${c.dbCol} AS metric_val, m.matches
           FROM mv_player_format_career m
           JOIN mv_player_career_summary p ON p.person_id = m.person_id
           WHERE p.is_indexable = TRUE
             AND m.format = $1
             AND p.gender = $2
             ${nationClause}
             AND COALESCE(m.${c.dbCol}, 0) > 0
           ORDER BY m.${c.dbCol} DESC, m.matches DESC
           LIMIT 5`,
          params,
        );
        assert.ok(dbTop.length >= 5, `DB top 5 empty for ${JSON.stringify(c)}`);

        const qs = `format=${encodeURIComponent(c.format)}&gender=${encodeURIComponent(c.gender)}&metric=${encodeURIComponent(c.metric)}` +
          (c.nation ? `&nation=${encodeURIComponent(c.nation)}` : '');
        const page = await http.getHtml(baseUrl, `/leaderboards?${qs}`);
        assert.equal(page.status, 200, `/leaderboards?${qs} expected HTTP 200`);
        assertNoindex(page, `/leaderboards?${qs}`);
        assertNoBadStatTokens(page, `/leaderboards?${qs}`);

        const uiSlugs = extractOrderedEntitySlugs(extractTbodyHtml(page.text), '/players/');
        assert.ok(uiSlugs.length >= 5, `/leaderboards?${qs}: expected >= 5 rows, got ${uiSlugs.length}`);
        assert.ok(
          uiSlugs.slice(0, 3).includes(dbTop[0].slug),
          `/leaderboards?${qs}: DB #1 (${dbTop[0].slug}) not in UI top 3 (${uiSlugs.slice(0, 3).join(', ')})`,
        );

        const checkSlugs = uiSlugs.slice(0, 25);
        const uiDbRows = await db.rows(
          `SELECT p.slug, p.gender, p.national_team_codes, m.${c.dbCol} AS metric_val
           FROM mv_player_format_career m
           JOIN mv_player_career_summary p ON p.person_id = m.person_id
           WHERE p.slug = ANY($1::text[]) AND m.format = $2`,
          [checkSlugs, c.format],
        );
        const bySlug = new Map(uiDbRows.map((r) => [r.slug, r]));
        let prev = Number.POSITIVE_INFINITY;
        for (const s of checkSlugs) {
          const r = bySlug.get(s);
          assert.ok(r, `/leaderboards?${qs}: rendered slug "${s}" missing in mv_player_format_career (${c.format})`);
          assert.equal(r.gender, c.gender, `/leaderboards?${qs}: leaked gender=${r.gender} for ${s}`);
          if (c.nation) {
            assert.ok(
              Array.isArray(r.national_team_codes) && r.national_team_codes.includes(c.nation),
              `/leaderboards?${qs}: leaked nation for ${s}: ${JSON.stringify(r.national_team_codes)}`,
            );
          }
          const val = Number(r.metric_val);
          assert.ok(val > 0, `/leaderboards?${qs}: expected ${c.dbCol} > 0 for ${s}, got ${val}`);
          assert.ok(
            val <= prev,
            `/leaderboards?${qs}: ordering broken at ${s} (${val} > previous ${prev})`,
          );
          prev = val;
        }
      }

      // Batting average multi-filter combination (monotonic non-increasing without assuming hardcoded innings cutoff)
      const avgQs = `format=test&gender=men&nation=IND&metric=${encodeURIComponent(avgVal)}`;
      const avgPage = await http.getHtml(baseUrl, `/leaderboards?${avgQs}`);
      assert.equal(avgPage.status, 200, `/leaderboards?${avgQs} expected HTTP 200`);
      assertNoindex(avgPage, `/leaderboards?${avgQs}`);
      assertNoBadStatTokens(avgPage, `/leaderboards?${avgQs}`);
      const avgSlugs = extractOrderedEntitySlugs(extractTbodyHtml(avgPage.text), '/players/').slice(0, 20);
      assert.ok(avgSlugs.length >= 5, `/leaderboards?${avgQs}: expected >= 5 rows, got ${avgSlugs.length}`);

      const avgDbRows = await db.rows(
        `SELECT p.slug, p.gender, p.national_team_codes, m.batting_avg
         FROM mv_player_format_career m
         JOIN mv_player_career_summary p ON p.person_id = m.person_id
         WHERE p.slug = ANY($1::text[]) AND m.format = 'test'`,
        [avgSlugs],
      );
      const avgBySlug = new Map(avgDbRows.map((r) => [r.slug, r]));
      let prevAvg = Number.POSITIVE_INFINITY;
      for (const s of avgSlugs) {
        const r = avgBySlug.get(s);
        assert.ok(r, `/leaderboards?${avgQs}: slug "${s}" missing in mv_player_format_career`);
        assert.equal(r.gender, 'men', `/leaderboards?${avgQs}: leaked non-men ${s}`);
        assert.ok(
          Array.isArray(r.national_team_codes) && r.national_team_codes.includes('IND'),
          `/leaderboards?${avgQs}: leaked non-IND ${s}`,
        );
        assert.ok(r.batting_avg !== null && Number.isFinite(Number(r.batting_avg)), `${s} missing batting_avg`);
        const cur = Number(r.batting_avg);
        assert.ok(cur <= prevAvg + 0.01, `/leaderboards?${avgQs}: batting_avg not monotonic at ${s} (${cur} > ${prevAvg})`);
        prevAvg = cur;
      }
    },
  }),

  // =========================================================================
  // T3-07 — robots.txt -> sitemap index -> sharded sitemaps -> canonicals + stub
  // =========================================================================
  defineTest({
    id: 'T3-07',
    tier: 3,
    feature: ['F1', 'F9', 'F10'],
    title: 'robots.txt -> Sitemap index -> sharded player/league/club/city sitemaps -> canonicals & stub exclusion',
    modes: ['live', 'seed'],
    timeoutMs: 90_000,
    async run({ baseUrl, http, fixtures }) {
      const robots = await http.getText(baseUrl, '/robots.txt');
      assert.equal(robots.status, 200);
      const smMatch = /^Sitemap:\s*(\S+)/im.exec(robots.text);
      assert.ok(smMatch, '/robots.txt missing Sitemap: directive');
      const indexPath = http.toLocalPath(smMatch[1]);
      assert.equal(indexPath, '/sitemap-index.xml', `Expected /sitemap-index.xml, got ${indexPath}`);

      const indexXml = await http.getXml(baseUrl, indexPath);
      assert.equal(indexXml.status, 200);
      assert.equal(indexXml.wellFormed, true, `sitemap-index XML errors: ${indexXml.xmlErrors.join('; ')}`);
      assert.equal(indexXml.rootTag, 'sitemapindex');

      const childPaths = indexXml.locs.map((loc) => http.toLocalPath(loc));
      const playerShards = childPaths.filter((p) => /^\/sitemap-players-\d+\.xml$/.test(p));
      const leagueSitemaps = childPaths.filter((p) => p === '/sitemap-leagues.xml');
      const clubShards = childPaths.filter((p) => /^\/sitemap-clubs-\d+\.xml$/.test(p));
      const cityShards = childPaths.filter((p) => /^\/sitemap-cities-\d+\.xml$/.test(p));

      assert.ok(playerShards.length >= 1, `Expected >= 1 player sitemap shard in ${JSON.stringify(childPaths)}`);
      assert.ok(leagueSitemaps.length >= 1, `Expected /sitemap-leagues.xml in ${JSON.stringify(childPaths)}`);
      assert.ok(clubShards.length >= 1, `Expected >= 1 club sitemap shard in ${JSON.stringify(childPaths)}`);
      assert.ok(cityShards.length >= 1, `Expected >= 1 city sitemap shard in ${JSON.stringify(childPaths)}`);

      const childResults = new Map();
      const seenPlayerLocs = new Set();

      for (const cp of childPaths) {
        const xml = await http.getXml(baseUrl, cp);
        assert.equal(xml.status, 200, `${cp} expected HTTP 200, got ${xml.status}`);
        assert.equal(xml.wellFormed, true, `${cp} XML errors: ${xml.xmlErrors.join('; ')}`);
        assert.equal(xml.rootTag, 'urlset', `${cp} expected <urlset>, got <${xml.rootTag}>`);
        assert.ok(xml.locs.length >= 1, `${cp} returned 0 <loc> entries`);
        assert.ok(
          !xml.locs.some((l) => l.includes(fixtures.STUB_PLAYER.slug)),
          `${cp} leaked non-indexable stub ${fixtures.STUB_PLAYER.slug}`,
        );
        if (playerShards.includes(cp)) {
          for (const loc of xml.locs) {
            assert.ok(!seenPlayerLocs.has(loc), `Duplicate player <loc> across shards: ${loc}`);
            seenPlayerLocs.add(loc);
          }
        }
        childResults.set(cp, xml);
      }

      // Sample 3 player URLs + 1 league + 1 club + 1 city URL
      const firstPlayerShardLocs = childResults.get(playerShards[0]).locs;
      const lastPlayerShardLocs = childResults.get(playerShards[playerShards.length - 1]).locs;
      const sampledPlayers = [
        firstPlayerShardLocs[0],
        firstPlayerShardLocs[Math.floor(firstPlayerShardLocs.length / 2)],
        lastPlayerShardLocs[lastPlayerShardLocs.length - 1],
      ];
      const sampledOther = [
        childResults.get(leagueSitemaps[0]).locs[0],
        childResults.get(clubShards[0]).locs[0],
        childResults.get(cityShards[0]).locs[0],
      ];

      for (const loc of sampledPlayers) {
        const local = http.toLocalPath(loc);
        const p = await http.getHtml(baseUrl, local);
        assert.equal(p.status, 200, `Sampled sitemap player ${local} returned ${p.status}`);
        assertIndexable(p, local);
        assertNoBadStatTokens(p, local);
        assert.equal(
          http.toLocalPath(p.canonical),
          local,
          `Sampled player canonical mismatch: canonical=${p.canonical} vs loc=${loc}`,
        );
        assert.ok(hasJsonLdType(p.jsonLd, 'Person'), `Sampled player ${local} missing Person JSON-LD`);
      }

      for (const loc of sampledOther) {
        const local = http.toLocalPath(loc);
        const p = await http.getHtml(baseUrl, local);
        assert.equal(p.status, 200, `Sampled sitemap URL ${local} returned ${p.status}`);
        assertIndexable(p, local);
        assertNoBadStatTokens(p, local);
        assert.equal(
          http.toLocalPath(p.canonical),
          local,
          `Sampled URL canonical mismatch: canonical=${p.canonical} vs loc=${loc}`,
        );
      }

      // Stub Exclusion Cross-Check across CSV, /players?q=, and direct profile
      const csv = await http.getCsv(baseUrl, '/exports/players.csv', { timeoutMs: 90_000 });
      assert.equal(csv.status, 200);
      assert.equal(csv.parseErrors.length, 0);
      assert.ok(
        !csv.rows.some((r) => r.slug === fixtures.STUB_PLAYER.slug),
        `${fixtures.STUB_PLAYER.slug} leaked into /exports/players.csv`,
      );

      const qStub = await http.getHtml(baseUrl, '/players?q=unverified-stub');
      assert.equal(qStub.status, 200);
      assert.equal(
        extractEntityLinks(extractTbodyHtml(qStub.text), '/players/').size,
        0,
        '/players?q=unverified-stub leaked stub row into directory tbody',
      );

      const stubProfile = await http.getHtml(baseUrl, `/players/${fixtures.STUB_PLAYER.slug}`);
      assert.equal(stubProfile.status, 200);
      assertNoindex(stubProfile, `/players/${fixtures.STUB_PLAYER.slug}`);
    },
  }),

  // =========================================================================
  // T3-08 — 5-way cross-surface indexable player count parity
  // =========================================================================
  defineTest({
    id: 'T3-08',
    tier: 3,
    feature: ['F3', 'F9', 'F10'],
    title: '5-way cross-surface indexable player count parity (DB == /healthz == /players == CSV == player sitemaps)',
    modes: ['live'],
    timeoutMs: 90_000,
    async run({ baseUrl, db, http }) {
      // Surface 1: DB
      const dbCount = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE`,
      );
      const dbTotal = await db.scalarNumber(`SELECT COUNT(*)::int FROM persons`);
      assert.ok(dbCount >= 14000, `Expected >= 14,000 indexable players in DB, got ${dbCount}`);

      // Surface 2: /healthz
      const hz = await http.getJson(baseUrl, '/healthz');
      assert.equal(hz.status, 200);
      assert.equal(hz.data?.ok, true);
      assert.equal(hz.data?.backend, 'postgres');
      assert.equal(
        Number(hz.data?.counts?.indexablePlayers),
        dbCount,
        `/healthz indexablePlayers=${hz.data?.counts?.indexablePlayers} !== DB ${dbCount}`,
      );
      assert.equal(
        Number(hz.data?.counts?.totalPlayers),
        dbTotal,
        `/healthz totalPlayers=${hz.data?.counts?.totalPlayers} !== DB ${dbTotal}`,
      );

      // Surface 3: /players
      const dir = await http.getHtml(baseUrl, '/players');
      assert.equal(dir.status, 200);
      assertNoBadStatTokens(dir, '/players');
      const headerText = stripHtmlTags(extractHeaderBeforeFirstTable(dir.text));
      assert.ok(
        includesNumberVariant(headerText, dbCount),
        `/players header summary did not report exact DB indexable count ${dbCount}`,
      );
      const ofMatch = /Showing\s+[\d,]+(?:\s*[–-]\s*[\d,]+)?\s+of\s+([\d,]+)\b/i.exec(headerText);
      if (ofMatch) {
        const parsedTotal = Number(ofMatch[1].replace(/,/g, ''));
        assert.equal(parsedTotal, dbCount, `/players "Showing ... of ${ofMatch[1]}" !== DB ${dbCount}`);
      }

      // Surface 4: /exports/players.csv
      const csv = await http.getCsv(baseUrl, '/exports/players.csv', { timeoutMs: 90_000 });
      assert.equal(csv.status, 200);
      assert.equal(csv.parseErrors.length, 0, `CSV parse errors: ${csv.parseErrors.join('; ')}`);
      assert.equal(csv.rows.length, dbCount, `CSV row count ${csv.rows.length} !== DB ${dbCount}`);
      const csvUniqueSlugs = new Set(csv.rows.map((r) => r.slug));
      assert.equal(csvUniqueSlugs.size, dbCount, `CSV unique slug count ${csvUniqueSlugs.size} !== DB ${dbCount}`);

      // Surface 5: Sharded /sitemap-players-*.xml
      const indexXml = await http.getXml(baseUrl, '/sitemap-index.xml');
      assert.equal(indexXml.status, 200);
      assert.equal(indexXml.wellFormed, true);
      const playerShards = indexXml.locs
        .map((l) => http.toLocalPath(l))
        .filter((p) => /^\/sitemap-players-\d+\.xml$/.test(p));
      assert.ok(playerShards.length >= 2, `Expected >= 2 player sitemap shards, got ${playerShards.length}`);

      const allLocs = [];
      for (const shard of playerShards) {
        const xml = await http.getXml(baseUrl, shard);
        assert.equal(xml.status, 200, `${shard} returned HTTP ${xml.status}`);
        assert.equal(xml.wellFormed, true, `${shard} XML errors: ${xml.xmlErrors.join('; ')}`);
        for (const loc of xml.locs) {
          allLocs.push(http.toLocalPath(loc));
        }
      }
      const uniqueLocs = new Set(allLocs);
      assert.equal(allLocs.length, dbCount, `Player sitemap total URLs ${allLocs.length} !== DB ${dbCount}`);
      assert.equal(uniqueLocs.size, dbCount, `Player sitemap unique URLs ${uniqueLocs.size} !== DB ${dbCount}`);

      // Sample 10 evenly spaced rows from CSV and verify every slug is in player sitemaps
      const step = Math.max(1, Math.floor(csv.rows.length / 10));
      let checked = 0;
      for (let i = 0; i < csv.rows.length && checked < 10; i += step) {
        const slug = csv.rows[i].slug;
        assert.ok(
          uniqueLocs.has(`/players/${slug}`),
          `CSV row #${i} (/players/${slug}) missing from player sitemap shards`,
        );
        checked += 1;
      }
      assert.equal(checked, 10, 'Expected to spot-check 10 evenly spaced CSV rows');
    },
  }),

  // =========================================================================
  // T3-09 — 4-object DB/MV reconciliation & archive indexability
  // =========================================================================
  defineTest({
    id: 'T3-09',
    tier: 3,
    feature: ['F1', 'F3', 'F8'],
    title: '4-object DB/MV reconciliation (mv_player_career_summary, mv_player_format_career, player_seasons, player_career_totals)',
    modes: ['live'],
    async run({ db }) {
      // 1. MV-to-MV 7-format parity
      const mvMismatch = await db.scalarNumber(`
        WITH pivoted AS (
          SELECT
            person_id,
            COALESCE(SUM(matches) FILTER (WHERE format = 'test'), 0)::int AS test_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 'test'), 0)::int AS test_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 'test'), 0)::int AS test_w,
            COALESCE(SUM(matches) FILTER (WHERE format = 'odi'), 0)::int AS odi_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 'odi'), 0)::int AS odi_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 'odi'), 0)::int AS odi_w,
            COALESCE(SUM(matches) FILTER (WHERE format = 't20i'), 0)::int AS t20i_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 't20i'), 0)::int AS t20i_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 't20i'), 0)::int AS t20i_w,
            COALESCE(SUM(matches) FILTER (WHERE format = 'first_class'), 0)::int AS fc_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 'first_class'), 0)::int AS fc_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 'first_class'), 0)::int AS fc_w,
            COALESCE(SUM(matches) FILTER (WHERE format = 'list_a'), 0)::int AS la_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 'list_a'), 0)::int AS la_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 'list_a'), 0)::int AS la_w,
            COALESCE(SUM(matches) FILTER (WHERE format = 'franchise_t20'), 0)::int AS ft20_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 'franchise_t20'), 0)::int AS ft20_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 'franchise_t20'), 0)::int AS ft20_w,
            COALESCE(SUM(matches) FILTER (WHERE format = 'domestic_t20'), 0)::int AS dt20_m,
            COALESCE(SUM(runs) FILTER (WHERE format = 'domestic_t20'), 0)::int AS dt20_r,
            COALESCE(SUM(wickets) FILTER (WHERE format = 'domestic_t20'), 0)::int AS dt20_w
          FROM mv_player_format_career
          GROUP BY person_id
        )
        SELECT COUNT(*)::int
        FROM mv_player_career_summary s
        LEFT JOIN pivoted p ON p.person_id = s.person_id
        WHERE s.test_matches <> COALESCE(p.test_m, 0)
           OR s.test_runs <> COALESCE(p.test_r, 0)
           OR s.test_wickets <> COALESCE(p.test_w, 0)
           OR s.odi_matches <> COALESCE(p.odi_m, 0)
           OR s.odi_runs <> COALESCE(p.odi_r, 0)
           OR s.odi_wickets <> COALESCE(p.odi_w, 0)
           OR s.t20i_matches <> COALESCE(p.t20i_m, 0)
           OR s.t20i_runs <> COALESCE(p.t20i_r, 0)
           OR s.t20i_wickets <> COALESCE(p.t20i_w, 0)
           OR s.first_class_matches <> COALESCE(p.fc_m, 0)
           OR s.first_class_runs <> COALESCE(p.fc_r, 0)
           OR s.first_class_wickets <> COALESCE(p.fc_w, 0)
           OR s.list_a_matches <> COALESCE(p.la_m, 0)
           OR s.list_a_runs <> COALESCE(p.la_r, 0)
           OR s.list_a_wickets <> COALESCE(p.la_w, 0)
           OR s.franchise_t20_matches <> COALESCE(p.ft20_m, 0)
           OR s.franchise_t20_runs <> COALESCE(p.ft20_r, 0)
           OR s.franchise_t20_wickets <> COALESCE(p.ft20_w, 0)
           OR s.domestic_t20_matches <> COALESCE(p.dt20_m, 0)
           OR s.domestic_t20_runs <> COALESCE(p.dt20_r, 0)
           OR s.domestic_t20_wickets <> COALESCE(p.dt20_w, 0)
      `);
      assert.equal(mvMismatch, 0, `Found ${mvMismatch} MV-to-MV 7-format parity mismatches`);

      // 2. 7-Format Sum == Total Columns == SUM(player_seasons)
      const sumMismatch = await db.scalarNumber(`
        WITH ps_agg AS (
          SELECT
            person_id,
            COALESCE(SUM(matches), 0)::int AS ps_m,
            COALESCE(SUM(runs), 0)::int AS ps_r,
            COALESCE(SUM(wickets), 0)::int AS ps_w
          FROM player_seasons
          GROUP BY person_id
        )
        SELECT COUNT(*)::int
        FROM mv_player_career_summary s
        LEFT JOIN ps_agg a ON a.person_id = s.person_id
        WHERE (s.test_matches + s.odi_matches + s.t20i_matches + s.first_class_matches + s.list_a_matches + s.franchise_t20_matches + s.domestic_t20_matches) <> s.total_matches
           OR (s.test_runs + s.odi_runs + s.t20i_runs + s.first_class_runs + s.list_a_runs + s.franchise_t20_runs + s.domestic_t20_runs) <> s.total_runs
           OR (s.test_wickets + s.odi_wickets + s.t20i_wickets + s.first_class_wickets + s.list_a_wickets + s.franchise_t20_wickets + s.domestic_t20_wickets) <> s.total_wickets
           OR s.total_matches <> COALESCE(a.ps_m, 0)
           OR s.total_runs <> COALESCE(a.ps_r, 0)
           OR s.total_wickets <> COALESCE(a.ps_w, 0)
      `);
      assert.equal(sumMismatch, 0, `Found ${sumMismatch} 7-format sum / player_seasons reconciliation mismatches`);

      // 3. Hybrid Cohort Zero-Double-Counting
      const hybridCheck = await db.one(`
        WITH ps_pf AS (
          SELECT person_id, format, COALESCE(SUM(matches), 0)::int AS ps_matches
          FROM player_seasons
          GROUP BY person_id, format
        ),
        hybrid AS (
          SELECT DISTINCT pct.person_id, pct.format, ps_pf.ps_matches
          FROM player_career_totals pct
          JOIN ps_pf ON ps_pf.person_id = pct.person_id AND ps_pf.format = pct.format
        )
        SELECT
          COUNT(*)::int AS hybrid_pairs,
          COUNT(*) FILTER (WHERE COALESCE(mfc.matches, -1) <> h.ps_matches)::int AS double_counted
        FROM hybrid h
        LEFT JOIN mv_player_format_career mfc
          ON mfc.person_id = h.person_id AND mfc.format = h.format
      `);
      assert.ok(
        Number(hybridCheck.hybrid_pairs) >= 100,
        `Expected >= 100 hybrid (player_seasons + player_career_totals) pairs, got ${hybridCheck.hybrid_pairs}`,
      );
      assert.equal(
        Number(hybridCheck.double_counted),
        0,
        `Found ${hybridCheck.double_counted} hybrid pairs where player_career_totals double-counted into mv_player_format_career`,
      );

      // 4. Archive Indexability & Tier Invariant
      const archiveInv = await db.one(`
        WITH arch_persons AS (
          SELECT DISTINCT person_id FROM player_career_totals
        )
        SELECT
          COUNT(*)::int AS distinct_arch_players,
          COUNT(*) FILTER (WHERE s.has_career_archive IS DISTINCT FROM TRUE OR s.is_indexable IS DISTINCT FROM TRUE)::int AS bad_arch_flags
        FROM arch_persons ap
        JOIN mv_player_career_summary s ON s.person_id = ap.person_id
      `);
      assert.ok(
        Number(archiveInv.distinct_arch_players) >= 2500,
        `Expected >= 2,500 distinct players in player_career_totals, got ${archiveInv.distinct_arch_players}`,
      );
      assert.equal(
        Number(archiveInv.bad_arch_flags),
        0,
        `Found ${archiveInv.bad_arch_flags} archive players with has_career_archive<>TRUE or is_indexable<>TRUE`,
      );

      const archOnly = await db.one(`
        SELECT
          COUNT(*)::int AS total_arch_only,
          COUNT(*) FILTER (WHERE s.total_matches <> 0)::int AS bad_matches,
          COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM mv_player_format_career m WHERE m.person_id = s.person_id))::int AS bad_mfc,
          COUNT(*) FILTER (WHERE s.is_indexable IS DISTINCT FROM TRUE)::int AS bad_indexable,
          COUNT(*) FILTER (WHERE s.evidence_tier IS DISTINCT FROM 'C')::int AS bad_tier
        FROM mv_player_career_summary s
        WHERE s.total_stints = 0 AND s.has_career_archive = TRUE
      `);
      assert.ok(
        Number(archOnly.total_arch_only) >= 100,
        `Expected >= 100 archive-only players (total_stints=0, has_career_archive=TRUE), got ${archOnly.total_arch_only}`,
      );
      assert.equal(Number(archOnly.bad_matches), 0, `Archive-only players with total_matches<>0: ${archOnly.bad_matches}`);
      assert.equal(Number(archOnly.bad_mfc), 0, `Archive-only players with mv_player_format_career rows: ${archOnly.bad_mfc}`);
      assert.equal(Number(archOnly.bad_indexable), 0, `Archive-only players with is_indexable<>TRUE: ${archOnly.bad_indexable}`);
      assert.equal(Number(archOnly.bad_tier), 0, `Archive-only players with evidence_tier<>'C': ${archOnly.bad_tier}`);
    },
  }),

  // =========================================================================
  // T3-10 — U19 World Cup (gender, year) cohorts + senior pathway progression
  // =========================================================================
  defineTest({
    id: 'T3-10',
    tier: 3,
    feature: ['F6', 'F9', 'F10'],
    title: 'U19 World Cup (gender, year) cohort separation + senior pathway progression',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      // 1. Pathway MV <-> SSR Parity
      const pathwayRow = await db.one(
        `SELECT graduates_count, avg_years_to_step_up
         FROM mv_competition_pathways
         WHERE from_slug = 'icc-u19-world-cup' AND to_slug = 'icc-world-test-championship'`,
      );
      assert.ok(pathwayRow, 'Missing icc-u19-world-cup -> icc-world-test-championship in mv_competition_pathways');
      assert.ok(Number(pathwayRow.graduates_count) >= 300, `Expected >= 300 U19->Test graduates, got ${pathwayRow.graduates_count}`);
      assert.ok(Number(pathwayRow.avg_years_to_step_up) > 0, `Expected positive avg_years_to_step_up, got ${pathwayRow.avg_years_to_step_up}`);

      const pathwayPage = await http.getHtml(baseUrl, '/pathways/u19-world-cup-to-test');
      assert.equal(pathwayPage.status, 200);
      assertNoBadStatTokens(pathwayPage, '/pathways/u19-world-cup-to-test');
      assert.ok(hasJsonLdType(pathwayPage.jsonLd, 'Dataset'), '/pathways/u19-world-cup-to-test missing Dataset JSON-LD');
      assert.ok(pathwayPage.text.includes('/players/virat-kohli'), '/pathways/u19-world-cup-to-test missing virat-kohli');
      assert.ok(pathwayPage.text.includes('/players/kane-williamson'), '/pathways/u19-world-cup-to-test missing kane-williamson');
      const pathwayVis = stripHtmlTags(pathwayPage.text);
      assert.match(pathwayVis, /\b[1-9]\d*\b/, '/pathways/u19-world-cup-to-test missing non-zero graduate count');
      assert.match(
        pathwayVis,
        /\b(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)\s*(?:yrs?|years?)\b/i,
        '/pathways/u19-world-cup-to-test missing avg step-up years',
      );

      // 2. Hub (gender, year) Cohort Discovery
      const hub = await http.getHtml(baseUrl, '/world-cup/u19');
      assert.equal(hub.status, 200);
      assertNoBadStatTokens(hub, '/world-cup/u19');
      const hubVis = stripHtmlTags(hub.text);
      assert.match(hubVis, /Men['’]s/i, '/world-cup/u19 missing Men\'s cohort labeling');
      assert.match(hubVis, /Women['’]s/i, '/world-cup/u19 missing Women\'s cohort labeling');

      const cohortAnchors = [
        ...hub.text.matchAll(/<a\b[^>]*href=["'](\/world-cup\/u19\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi),
      ].map((m) => ({
        href: decodeHtmlEntities(m[1]),
        text: stripHtmlTags(m[2]),
      }));
      const men2008 =
        cohortAnchors.find((a) => /2008/.test(a.href) && !/women/i.test(`${a.href} ${a.text}`)) ||
        cohortAnchors.find((a) => /2008/.test(a.href));
      const women2023 =
        cohortAnchors.find((a) => /2023/.test(a.href) && /women/i.test(`${a.href} ${a.text}`)) ||
        cohortAnchors.find((a) => /2023/.test(a.href));
      assert.ok(men2008, 'Could not discover Men\'s 2008 U19 cohort href on /world-cup/u19');
      assert.ok(women2023, 'Could not discover Women\'s 2023 U19 cohort href on /world-cup/u19');

      // 3. 2008 Men's Cohort <-> Senior Career & Pathway Consistency
      const m2008Page = await http.getHtml(baseUrl, men2008.href);
      assert.equal(m2008Page.status, 200, `${men2008.href} expected HTTP 200`);
      assertNoBadStatTokens(m2008Page, men2008.href);
      const m2008Tbody = extractTbodyHtml(m2008Page.text);
      const m2008Slugs = extractOrderedEntitySlugs(m2008Tbody, '/players/');
      assert.ok(m2008Slugs.length >= 20, `${men2008.href} expected >= 20 player slugs, got ${m2008Slugs.length}`);
      assert.ok(m2008Slugs.includes('virat-kohli'), `${men2008.href} missing virat-kohli`);
      assert.ok(m2008Slugs.includes('kane-williamson'), `${men2008.href} missing kane-williamson`);

      const womenIn2008 = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM persons WHERE slug = ANY($1::text[]) AND gender <> 'men'`,
        [m2008Slugs],
      );
      assert.equal(womenIn2008, 0, `${men2008.href} contaminated with ${womenIn2008} non-men players`);

      for (const starSlug of ['virat-kohli', 'kane-williamson']) {
        const starMv = await db.one(
          `SELECT test_matches, odi_matches, t20i_matches FROM mv_player_career_summary WHERE slug = $1`,
          [starSlug],
        );
        const starRow = extractRowMatchingText(m2008Page.text, new RegExp(starSlug.replace('-', '\\s+'), 'i'));
        assert.ok(starRow, `${men2008.href} missing table row for ${starSlug}`);
        const rowText = stripHtmlTags(starRow);
        assert.ok(
          includesNumberVariant(rowText, Number(starMv.test_matches)),
          `${men2008.href}: ${starSlug} row missing real DB test_matches=${starMv.test_matches}`,
        );
        assert.ok(
          includesNumberVariant(rowText, Number(starMv.odi_matches)),
          `${men2008.href}: ${starSlug} row missing real DB odi_matches=${starMv.odi_matches}`,
        );
        assert.ok(
          includesNumberVariant(rowText, Number(starMv.t20i_matches)),
          `${men2008.href}: ${starSlug} row missing real DB t20i_matches=${starMv.t20i_matches}`,
        );
      }

      const seniorTestGrads = await db.scalarNumber(
        `SELECT COUNT(DISTINCT p.id)::int
         FROM persons p
         JOIN player_seasons ps ON ps.person_id = p.id
         JOIN competitions c ON c.id = ps.competition_id
         WHERE p.slug = ANY($1::text[]) AND c.slug = 'icc-world-test-championship'`,
        [m2008Slugs],
      );
      assert.ok(
        seniorTestGrads >= 5,
        `Expected >= 5 players from 2008 U19 cohort in icc-world-test-championship, got ${seniorTestGrads}`,
      );

      const u19Og = await http.getPng(baseUrl, '/world-cup/u19/2008/og.png');
      assertValidOgPng(u19Og, '/world-cup/u19/2008/og.png');

      // 4. 2023 Women's Cohort <-> Player Profile Round-Trip
      const w2023Page = await http.getHtml(baseUrl, women2023.href);
      assert.equal(w2023Page.status, 200, `${women2023.href} expected HTTP 200`);
      assertNoBadStatTokens(w2023Page, women2023.href);
      const h1Match = /<h1\b[^>]*>([\s\S]*?)<\/h1>/i.exec(w2023Page.text);
      const titleAndH1 = `${w2023Page.title || ''} ${h1Match ? stripHtmlTags(h1Match[1]) : ''}`;
      assert.match(titleAndH1, /Women/i, `${women2023.href} title/h1 must identify Women's U19: "${titleAndH1}"`);

      const w2023Slugs = extractOrderedEntitySlugs(extractTbodyHtml(w2023Page.text), '/players/');
      assert.ok(w2023Slugs.length >= 10, `${women2023.href} expected >= 10 women slugs, got ${w2023Slugs.length}`);
      const menInW2023 = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM persons WHERE slug = ANY($1::text[]) AND gender <> 'women'`,
        [w2023Slugs],
      );
      assert.equal(menInW2023, 0, `${women2023.href} contaminated with ${menInW2023} non-women players`);

      const firstWSlug = w2023Slugs[0];
      const wDb = await db.one(`SELECT gender FROM persons WHERE slug = $1`, [firstWSlug]);
      assert.equal(wDb?.gender, 'women', `Expected women gender for ${firstWSlug}`);
      const wProfile = await http.getHtml(baseUrl, `/players/${firstWSlug}`);
      assert.equal(wProfile.status, 200);
      assertNoBadStatTokens(wProfile, `/players/${firstWSlug}`);
      const wVis = stripHtmlTags(wProfile.text);
      assert.match(wVis, /2023/, `/players/${firstWSlug} missing 2023 U19 stint`);
      assert.match(wVis, /U19|Under-19/i, `/players/${firstWSlug} missing U19 tournament reference`);
    },
  }),

  // =========================================================================
  // T3-11 — Wikimedia styles <-> /roles/[slug] 5 tactical archetypes parity
  // =========================================================================
  defineTest({
    id: 'T3-11',
    tier: 3,
    feature: ['F7', 'F9', 'F10'],
    title: 'Wikimedia bowling_style/batting_hand enrichment <-> /roles/[slug] 5 tactical archetypes pagination & DB parity',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const archetypes = [
        {
          slug: 'wrist-and-leg-spinners',
          where: `bowling_style ~* '(leg[- ]?break|wrist|chinaman)'`,
          floor: 300,
        },
        {
          slug: 'finger-spinners',
          where: `bowling_style ~* '(off[- ]?break|orthodox)'`,
          floor: 500,
        },
        {
          slug: 'express-pace-bowlers',
          where: `bowling_style ILIKE '%fast%'`,
          floor: 800,
        },
        {
          slug: 'left-hand-batters',
          where: `batting_hand ILIKE '%left%'`,
          floor: 800,
        },
        {
          slug: 'true-dual-threat-all-rounders',
          where: `total_runs >= 500 AND total_wickets >= 50`,
          floor: 500,
        },
      ];

      for (const arch of archetypes) {
        const dbCount = await db.scalarNumber(
          `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE AND ${arch.where}`,
        );
        assert.ok(
          dbCount >= arch.floor,
          `Archetype "${arch.slug}": expected DB count >= ${arch.floor}, got ${dbCount}`,
        );

        const p1 = await http.getHtml(baseUrl, `/roles/${arch.slug}`);
        const p2 = await http.getHtml(baseUrl, `/roles/${arch.slug}?page=2`);
        assert.equal(p1.status, 200, `/roles/${arch.slug} expected HTTP 200`);
        assert.equal(p2.status, 200, `/roles/${arch.slug}?page=2 expected HTTP 200`);
        assertIndexable(p1, `/roles/${arch.slug}`);
        assertNoindex(p2, `/roles/${arch.slug}?page=2`);
        assertNoBadStatTokens(p1, `/roles/${arch.slug}`);
        assertNoBadStatTokens(p2, `/roles/${arch.slug}?page=2`);

        const p1Vis = stripHtmlTags(p1.text);
        assert.ok(
          includesNumberVariant(p1Vis, dbCount),
          `/roles/${arch.slug}: page 1 did not report exact DB count ${dbCount}`,
        );

        const slugs1 = extractOrderedEntitySlugs(extractTbodyHtml(p1.text), '/players/');
        const slugs2 = extractOrderedEntitySlugs(extractTbodyHtml(p2.text), '/players/');
        assert.ok(slugs1.length >= 10, `/roles/${arch.slug} page 1 expected >= 10 players, got ${slugs1.length}`);
        assert.ok(slugs2.length >= 1, `/roles/${arch.slug} page 2 expected >= 1 player, got ${slugs2.length}`);
        const set1 = new Set(slugs1);
        const overlap = slugs2.filter((s) => set1.has(s)).length;
        assert.ok(
          overlap < slugs2.length,
          `/roles/${arch.slug}: pagination inactive (page 2 overlapped ${overlap}/${slugs2.length} with page 1)`,
        );

        const sample = slugs1.slice(0, 5);
        const matchingSample = await db.scalarNumber(
          `SELECT COUNT(*)::int
           FROM mv_player_career_summary
           WHERE slug = ANY($1::text[]) AND is_indexable = TRUE AND ${arch.where}`,
          [sample],
        );
        assert.equal(
          matchingSample,
          sample.length,
          `/roles/${arch.slug}: only ${matchingSample}/${sample.length} sampled players matched SQL predicate`,
        );
      }
    },
  }),

  // =========================================================================
  // T3-12 — Diacritic birth_city_slug <-> /cities <-> /cities/[slug] <-> player
  // =========================================================================
  defineTest({
    id: 'T3-12',
    tier: 3,
    feature: ['F3', 'F6', 'F9', 'F10'],
    title: 'Diacritic birth_city_slug <-> /cities?country= directory <-> /cities/[slug] + OG PNG <-> player birthplace round-trip',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const cities = [
        { slug: 'whangarei', label: 'Whangārei', country: 'New Zealand', minPlayers: 5 },
        { slug: 'yaounde', label: 'Yaoundé', country: 'Cameroon', minPlayers: 1 },
        { slug: 'balangoda', label: 'Baḷangoḍa', country: 'Sri Lanka', minPlayers: 1 },
      ];

      // 1. DB birth_city_slug verification
      for (const c of cities) {
        const cnt = await db.scalarNumber(
          `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE AND birth_city_slug = $1`,
          [c.slug],
        );
        assert.ok(cnt >= c.minPlayers, `Expected >= ${c.minPlayers} indexable players in ${c.slug}, got ${cnt}`);
      }

      // 2. Country-filtered /cities directory links (pagination-safe)
      for (const c of cities.slice(0, 2)) {
        const dirPath = `/cities?country=${encodeURIComponent(c.country)}`;
        const dirPage = await http.getHtml(baseUrl, dirPath);
        assert.equal(dirPage.status, 200, `${dirPath} expected HTTP 200`);
        assertNoindex(dirPage, dirPath);
        assertNoBadStatTokens(dirPage, dirPath);
        assert.ok(
          dirPage.links.includes(`/cities/${c.slug}`),
          `${dirPath} missing href="/cities/${c.slug}"`,
        );
        assert.ok(
          stripHtmlTags(dirPage.text).includes(c.label),
          `${dirPath} missing UTF-8 diacritic label "${c.label}"`,
        );
      }

      // 3. City Page + OG PNG + Bidirectional Player Round-Trip
      for (const c of cities) {
        const cityPath = `/cities/${c.slug}`;
        const cityPage = await http.getHtml(baseUrl, cityPath);
        assert.equal(cityPage.status, 200, `${cityPath} expected HTTP 200, got ${cityPage.status}`);
        assertIndexable(cityPage, cityPath);
        assertNoBadStatTokens(cityPage, cityPath);
        assert.ok(
          cityPage.canonical && http.toLocalPath(cityPage.canonical) === cityPath,
          `${cityPath}: expected canonical ending with ${cityPath}, got ${cityPage.canonical}`,
        );
        const vis = stripHtmlTags(cityPage.text);
        assert.ok(vis.includes(c.label), `${cityPath}: missing UTF-8 label "${c.label}"`);
        assert.ok(!vis.includes('\uFFFD'), `${cityPath}: UTF-8 replacement character detected`);
        assert.doesNotMatch(vis, /Ã[\x80-\xBF]|Ä[\x80-\xBF]/, `${cityPath}: Latin-1 mojibake detected`);
        assert.ok(
          cityPage.ogImage && cityPage.ogImage.includes(`/cities/${c.slug}/og.png`),
          `${cityPath}: og:image expected /cities/${c.slug}/og.png, got ${cityPage.ogImage}`,
        );

        const cityOg = await http.getPng(baseUrl, `/cities/${c.slug}/og.png`);
        assertValidOgPng(cityOg, `/cities/${c.slug}/og.png`);

        const cityPlayerSlugs = extractOrderedEntitySlugs(extractTbodyHtml(cityPage.text), '/players/');
        assert.ok(
          cityPlayerSlugs.length >= c.minPlayers,
          `${cityPath}: expected >= ${c.minPlayers} player links in tbody, got ${cityPlayerSlugs.length}`,
        );

        const firstSlug = cityPlayerSlugs[0];
        const firstDb = await db.one(
          `SELECT birth_city_slug FROM mv_player_career_summary WHERE slug = $1`,
          [firstSlug],
        );
        assert.equal(
          firstDb?.birth_city_slug,
          c.slug,
          `First player ${firstSlug} on ${cityPath} has DB birth_city_slug=${firstDb?.birth_city_slug}`,
        );

        const playerPage = await http.getHtml(baseUrl, `/players/${firstSlug}`);
        assert.equal(playerPage.status, 200);
        assertNoBadStatTokens(playerPage, `/players/${firstSlug}`);
        assert.ok(
          playerPage.links.includes(cityPath),
          `/players/${firstSlug} missing bidirectional birthplace link href="${cityPath}"`,
        );
        assert.ok(
          stripHtmlTags(playerPage.text).includes(c.label),
          `/players/${firstSlug} missing UTF-8 birthplace label "${c.label}"`,
        );
      }
    },
  }),

  // =========================================================================
  // T3-13 — /coverage 4 distinct badges <-> DB competition_seasons <-> roster_only
  // =========================================================================
  defineTest({
    id: 'T3-13',
    tier: 3,
    feature: ['F2', 'F7', 'F10'],
    title: '/coverage 4 distinct status badges + per-season breakdown <-> DB competition_seasons <-> roster_only zero-fabrication',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const statusRows = await db.rows(
        `SELECT coverage_status, COUNT(*)::int AS cnt
         FROM competition_seasons
         GROUP BY coverage_status`,
      );
      const statusCounts = new Map(statusRows.map((r) => [r.coverage_status, Number(r.cnt)]));
      const totalComps = await db.scalarNumber(`SELECT COUNT(*)::int FROM competitions`);
      assert.ok(totalComps >= 60, `Expected >= 60 competitions, got ${totalComps}`);

      // Roster-only zero-fabrication invariant:
      // 1) Zero ball-by-ball advanced_stats fabricated on ANY roster_only season
      // 2) Wikimedia/Wikidata roster_only club timelines never fabricate runs, wickets, or averages
      const fabricatedRosterAdv = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE cs.coverage_status = 'roster_only'
          AND ps.advanced_stats IS NOT NULL
          AND ps.advanced_stats <> '{}'::jsonb
      `);
      assert.equal(
        fabricatedRosterAdv,
        0,
        `Found ${fabricatedRosterAdv} roster_only player_seasons rows with fabricated advanced_stats`,
      );

      const wikiRosterStats = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE ps.source_id = 'wikipedia')::int AS wiki_roster_rows,
          COUNT(*) FILTER (
            WHERE COALESCE(ps.runs, 0) > 0
               OR COALESCE(ps.wickets, 0) > 0
               OR ps.batting_avg IS NOT NULL
               OR ps.bowling_avg IS NOT NULL
          )::int AS fabricated_stats
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE cs.coverage_status = 'roster_only'
          AND ps.source_id IN ('wikipedia', 'wikidata')
      `);
      assert.ok(
        Number(wikiRosterStats.wiki_roster_rows) >= 50,
        `Expected >= 50 wikipedia roster_only player_seasons rows (F7), got ${wikiRosterStats.wiki_roster_rows}`,
      );
      assert.equal(
        Number(wikiRosterStats.fabricated_stats),
        0,
        `Found ${wikiRosterStats.fabricated_stats} wikipedia/wikidata roster_only rows with fabricated runs/wickets/averages`,
      );

      const rosterComp = await db.one(`
        SELECT c.slug, c.name,
               COUNT(*) FILTER (WHERE cs.coverage_status = 'roster_only')::int AS roster_cnt,
               COUNT(*) FILTER (WHERE cs.coverage_status = 'full_stats')::int AS full_cnt
        FROM competitions c
        JOIN competition_seasons cs ON cs.competition_id = c.id
        GROUP BY c.id, c.slug, c.name
        HAVING COUNT(*) FILTER (WHERE cs.coverage_status = 'roster_only') >= 1
           AND COUNT(*) FILTER (WHERE cs.coverage_status = 'full_stats') = 0
        ORDER BY roster_cnt DESC, c.slug ASC
        LIMIT 1
      `);
      assert.ok(rosterComp, 'Expected at least 1 pure roster_only competition in DB');

      const iplFull = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM competition_seasons cs
        JOIN competitions c ON c.id = cs.competition_id
        WHERE c.slug = 'indian-premier-league' AND cs.coverage_status = 'full_stats'
      `);
      assert.ok(iplFull >= 10, `Expected >= 10 full_stats IPL seasons, got ${iplFull}`);

      // /coverage Ledger & 4-Status Badges
      const covPage = await http.getHtml(baseUrl, '/coverage');
      assert.equal(covPage.status, 200);
      assertIndexable(covPage, '/coverage');
      assertNoBadStatTokens(covPage, '/coverage');
      assert.ok(hasJsonLdType(covPage.jsonLd, 'Dataset'), '/coverage missing Dataset JSON-LD');

      const covVis = stripHtmlTags(covPage.text);
      assert.doesNotMatch(
        covVis,
        /Roster\s+Only\s*\/\s*Planned/i,
        '/coverage must NOT collapse Roster Only / Planned into a single badge',
      );
      for (const labelRe of [/Full\s+Stats/i, /Matchday\s+Sheets/i, /Roster\s+Only/i, /\bPlanned\b/i]) {
        assert.match(covVis, labelRe, `/coverage missing distinct status label ${labelRe}`);
      }

      for (const [label, val] of [
        ['full_stats', statusCounts.get('full_stats') || 0],
        ['matchday_sheets', statusCounts.get('matchday_sheets') || 0],
        ['roster_only', statusCounts.get('roster_only') || 0],
        ['competitions', totalComps],
      ]) {
        assert.ok(
          includesNumberVariant(covVis, val),
          `/coverage missing DB ${label} count (${val})`,
        );
      }

      assert.ok(
        covPage.links.includes('/competitions/indian-premier-league'),
        '/coverage missing link to /competitions/indian-premier-league',
      );
      assert.ok(
        covPage.links.includes(`/competitions/${rosterComp.slug}`),
        `/coverage missing link to /competitions/${rosterComp.slug}`,
      );

      const covLedgerTable = findTableByHeaders(covPage.text, [/Competition/i]);
      const covRowSources = covLedgerTable
        ? [extractTbodyHtml(covLedgerTable) || covLedgerTable]
        : extractTbodies(covPage.text);
      const covRows = covRowSources.flatMap((src) =>
        [...src.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) => m[0]),
      );
      const rosterCompNameRe = new RegExp(rosterComp.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i');
      const rosterCompHrefRe = new RegExp(
        `href=["']\\/competitions\\/${rosterComp.slug.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?:[?#][^"']*)?["']`,
        'i',
      );
      const rosterRowHtml =
        covRows.find((tr) => rosterCompHrefRe.test(tr) || rosterCompNameRe.test(stripHtmlTags(tr))) || null;
      assert.ok(rosterRowHtml, `/coverage missing ledger row for ${rosterComp.slug}`);
      const rosterRowText = stripHtmlTags(rosterRowHtml);
      assert.ok(
        /Roster\s+Only/i.test(rosterRowText) ||
          includesNumberVariant(rosterRowText, Number(rosterComp.roster_cnt)),
        `/coverage row for ${rosterComp.slug} missing Roster Only indicator or roster_cnt (${rosterComp.roster_cnt}): "${rosterRowText}"`,
      );

      const compDetail = await http.getHtml(baseUrl, `/competitions/${rosterComp.slug}`);
      assert.equal(compDetail.status, 200);
      assertNoBadStatTokens(compDetail, `/competitions/${rosterComp.slug}`);
      assert.match(
        stripHtmlTags(compDetail.text),
        /Roster\s+Only/i,
        `/competitions/${rosterComp.slug} missing Roster Only badge`,
      );
    },
  }),

  // =========================================================================
  // T3-14 — Homonym separation across DB <-> /api/search.json <-> distinct profiles
  // =========================================================================
  defineTest({
    id: 'T3-14',
    tier: 3,
    feature: ['F5', 'F9', 'F10'],
    title: 'Homonym separation (Imran Khan, Rashid Khan, Rohit Sharma) across DB <-> /api/search.json <-> distinct profiles & external IDs',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const clusters = [
        { name: 'Imran Khan', norm: 'imran khan', dbMin: 6, searchMin: 4 },
        { name: 'Rashid Khan', norm: 'rashid khan', dbMin: 5, searchMin: 3 },
        { name: 'Rohit Sharma', norm: 'rohit sharma', dbMin: 4, searchMin: 2 },
      ];

      for (const cl of clusters) {
        const dbRows = await db.rows(
          `SELECT p.id, p.slug, mv.is_indexable,
                  MAX(CASE WHEN pei.source_id = 'cricsheet' THEN pei.external_id END) AS cricsheet_id,
                  MAX(CASE WHEN pei.source_id = 'wikidata' THEN pei.external_id END) AS wikidata_id,
                  MAX(CASE WHEN pei.source_id = 'cricinfo_key' THEN pei.external_id END) AS cricinfo_id
           FROM persons p
           LEFT JOIN mv_player_career_summary mv ON mv.person_id = p.id
           LEFT JOIN person_external_ids pei ON pei.person_id = p.id
           WHERE p.normalized_name = $1
           GROUP BY p.id, p.slug, mv.is_indexable`,
          [cl.norm],
        );
        assert.ok(
          dbRows.length >= cl.dbMin,
          `Homonym "${cl.name}": expected >= ${cl.dbMin} distinct DB persons, got ${dbRows.length}`,
        );

        const hexes = dbRows.map((r) => r.cricsheet_id).filter(Boolean);
        assert.equal(
          new Set(hexes).size,
          hexes.length,
          `Homonym "${cl.name}": duplicate Cricsheet hexes detected across person_ids`,
        );
        const dbBySlug = new Map(dbRows.map((r) => [r.slug, r]));

        const search = await http.getJson(
          baseUrl,
          `/api/search.json?q=${encodeURIComponent(cl.name)}&type=player&limit=20`,
        );
        assert.equal(search.status, 200);
        assert.equal(search.parseError, null);
        assert.ok(Array.isArray(search.data?.items), `search "${cl.name}" missing items`);
        for (const item of search.data.items) {
          assert.equal(item.type, 'player', `type=player search "${cl.name}" leaked type=${item.type}`);
        }
        const hitSlugs = [
          ...new Set(
            search.data.items
              .filter((i) => typeof i.href === 'string' && i.href.startsWith('/players/'))
              .map((i) => i.href.replace(/^\/players\//, '').split(/[?#]/)[0]),
          ),
        ];
        assert.ok(
          hitSlugs.length >= cl.searchMin,
          `Search "${cl.name}": expected >= ${cl.searchMin} distinct player hits, got ${hitSlugs.length}`,
        );

        // Pick 2 distinct slugs from search hits that exist in DB cluster with distinct deterministic IDs
        const matched = hitSlugs
          .map((slug) => dbBySlug.get(slug))
          .filter((r) => r && (r.cricsheet_id || r.wikidata_id));
        assert.ok(
          matched.length >= 2,
          `Search "${cl.name}": expected >= 2 matched DB homonyms with cricsheet/wikidata IDs, got ${matched.length}`,
        );

        const [a, b] = matched;
        const idA = a.cricsheet_id || a.wikidata_id;
        const idB = b.cricsheet_id || b.wikidata_id;
        assert.notEqual(a.slug, b.slug);
        assert.notEqual(idA, idB, `Homonyms ${a.slug} and ${b.slug} must have distinct deterministic IDs`);

        const pageA = await http.getHtml(baseUrl, `/players/${a.slug}`);
        const pageB = await http.getHtml(baseUrl, `/players/${b.slug}`);
        assert.equal(pageA.status, 200);
        assert.equal(pageB.status, 200);
        assertNoBadStatTokens(pageA, `/players/${a.slug}`);
        assertNoBadStatTokens(pageB, `/players/${b.slug}`);
        assert.notEqual(
          http.toLocalPath(pageA.canonical),
          http.toLocalPath(pageB.canonical),
          `Homonyms ${a.slug} and ${b.slug} share canonical URL`,
        );

        const visA = stripHtmlTags(pageA.text);
        const visB = stripHtmlTags(pageB.text);
        const aIds = [a.cricsheet_id, a.wikidata_id, a.cricinfo_id].filter(Boolean);
        const bIds = [b.cricsheet_id, b.wikidata_id, b.cricinfo_id].filter(Boolean);
        assert.ok(
          aIds.some((id) => visA.includes(id)),
          `/players/${a.slug} does not render any of its verified external IDs (${aIds.join(', ')})`,
        );
        assert.ok(
          !visA.includes(idB),
          `/players/${a.slug} leaked homonym ${b.slug}'s external ID (${idB})`,
        );
        assert.ok(
          bIds.some((id) => visB.includes(id)),
          `/players/${b.slug} does not render any of its verified external IDs (${bIds.join(', ')})`,
        );
        assert.ok(
          !visB.includes(idA),
          `/players/${b.slug} leaked homonym ${a.slug}'s external ID (${idA})`,
        );
      }
    },
  }),

  // =========================================================================
  // T3-15 — T20 Globetrotters + All-Format / Dual-Nationals parity
  // =========================================================================
  defineTest({
    id: 'T3-15',
    tier: 3,
    feature: ['F1', 'F3', 'F9', 'F10'],
    title: 'mv_t20_globetrotters + mv_all_format_players <-> paginated /globetrotters & /multi-format & zero false dual-nationals',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      // 1. DB MVs
      const globCount = await db.scalarNumber(`SELECT COUNT(*)::int FROM mv_t20_globetrotters`);
      assert.ok(globCount >= 300, `Expected >= 300 globetrotters, got ${globCount}`);
      const badGlob = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM mv_t20_globetrotters WHERE distinct_t20_leagues < 3`,
      );
      assert.equal(badGlob, 0, `Found ${badGlob} mv_t20_globetrotters rows with distinct_t20_leagues < 3`);

      for (const star of ['rashid-khan', 'andre-russell', 'nicholas-pooran']) {
        const r = await db.one(
          `SELECT distinct_t20_leagues FROM mv_t20_globetrotters WHERE slug = $1`,
          [star],
        );
        assert.ok(r && Number(r.distinct_t20_leagues) >= 5, `${star} expected >= 5 T20 leagues, got ${r?.distinct_t20_leagues}`);
      }

      const afStats = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE has_all_three_intl = TRUE)::int AS all_three,
          COUNT(*) FILTER (WHERE is_dual_national = TRUE)::int AS dual_nat
        FROM mv_all_format_players
      `);
      assert.ok(Number(afStats.all_three) >= 500, `Expected >= 500 all-three-intl players, got ${afStats.all_three}`);
      assert.ok(Number(afStats.dual_nat) >= 30, `Expected >= 30 dual-nationals, got ${afStats.dual_nat}`);

      for (const dn of ['eoin-morgan', 'tim-david', 'roelof-van-der-merwe']) {
        const r = await db.one(`SELECT is_dual_national FROM mv_all_format_players WHERE slug = $1`, [dn]);
        assert.equal(r?.is_dual_national, true, `Expected genuine dual-national ${dn} to have is_dual_national=TRUE`);
      }

      // Zero collision regression
      for (const colSlug of ['yashasvi-jaiswal', 'glenn-maxwell', 'meg-lanning']) {
        const pRow = await db.one(
          `SELECT CARDINALITY(national_team_codes)::int AS cnt FROM persons WHERE slug = $1`,
          [colSlug],
        );
        assert.ok(pRow && Number(pRow.cnt) <= 1, `Collision target ${colSlug} has ${pRow?.cnt} national_team_codes`);
        const afRow = await db.one(
          `SELECT is_dual_national FROM mv_all_format_players WHERE slug = $1`,
          [colSlug],
        );
        assert.ok(!afRow || afRow.is_dual_national !== true, `Collision target ${colSlug} regressed to is_dual_national=TRUE`);
      }

      // 2. Paginated /globetrotters
      const g1 = await http.getHtml(baseUrl, '/globetrotters?page=1');
      const g2 = await http.getHtml(baseUrl, '/globetrotters?page=2');
      assert.equal(g1.status, 200);
      assert.equal(g2.status, 200);
      assertNoindex(g2, '/globetrotters?page=2');
      assertNoBadStatTokens(g1, '/globetrotters?page=1');
      assertNoBadStatTokens(g2, '/globetrotters?page=2');
      assert.ok(
        includesNumberVariant(stripHtmlTags(g1.text), globCount),
        `/globetrotters page 1 missing exact DB mv_t20_globetrotters count ${globCount}`,
      );

      const gSlugs1 = extractOrderedEntitySlugs(extractTbodyHtml(g1.text), '/players/');
      const gSlugs2 = extractOrderedEntitySlugs(extractTbodyHtml(g2.text), '/players/');
      assert.ok(gSlugs1.length >= 10, `/globetrotters page 1 expected >= 10 rows, got ${gSlugs1.length}`);
      assert.ok(gSlugs2.length >= 1, `/globetrotters page 2 expected >= 1 row, got ${gSlugs2.length}`);
      const gSet1 = new Set(gSlugs1);
      assert.ok(
        gSlugs2.some((s) => !gSet1.has(s)),
        '/globetrotters page 2 is identical to page 1 (pagination inactive)',
      );

      const gSample = gSlugs1.slice(0, 5);
      const gVerified = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM mv_t20_globetrotters WHERE slug = ANY($1::text[]) AND distinct_t20_leagues >= 3`,
        [gSample],
      );
      assert.equal(gVerified, gSample.length, 'Sampled /globetrotters page-1 players missing from mv_t20_globetrotters');

      // 3. Paginated /multi-format & Dual-Nationals Integrity
      const mf1 = await http.getHtml(baseUrl, '/multi-format?page=1');
      const mf2 = await http.getHtml(baseUrl, '/multi-format?page=2');
      assert.equal(mf1.status, 200);
      assert.equal(mf2.status, 200);
      assertNoindex(mf2, '/multi-format?page=2');
      assertNoBadStatTokens(mf1, '/multi-format?page=1');
      assertNoBadStatTokens(mf2, '/multi-format?page=2');

      const mfSlugs1 = extractOrderedEntitySlugs(extractTbodyHtml(mf1.text), '/players/');
      const mfSlugs2 = extractOrderedEntitySlugs(extractTbodyHtml(mf2.text), '/players/');
      assert.ok(mfSlugs1.length >= 10, `/multi-format page 1 expected >= 10 rows, got ${mfSlugs1.length}`);
      assert.ok(mfSlugs2.length >= 1, `/multi-format page 2 expected >= 1 row, got ${mfSlugs2.length}`);
      const mfSet1 = new Set(mfSlugs1);
      assert.ok(
        mfSlugs2.some((s) => !mfSet1.has(s)),
        '/multi-format page 2 is identical to page 1 (pagination inactive)',
      );

      const dnTable = findTableByHeaders(mf1.text, [/National\s+Boards/i]);
      const allTbodies = extractTbodies(mf1.text);
      const dnScope = dnTable ? extractTbodyHtml(dnTable) : allTbodies[1] || '';
      assert.ok(dnScope.length > 0, '/multi-format missing Dual-Nationals table');
      const dnLinks = extractEntityLinks(dnScope, '/players/');
      assert.ok(
        dnLinks.has('/players/eoin-morgan') ||
          dnLinks.has('/players/tim-david') ||
          dnLinks.has('/players/roelof-van-der-merwe'),
        '/multi-format Dual-Nationals table missing genuine dual-nationals (eoin-morgan / tim-david / roelof-van-der-merwe)',
      );
      for (const badSlug of ['yashasvi-jaiswal', 'glenn-maxwell', 'meg-lanning']) {
        assert.ok(
          !dnLinks.has(`/players/${badSlug}`),
          `Collision target /players/${badSlug} leaked into /multi-format Dual-Nationals table`,
        );
      }
    },
  }),

  // =========================================================================
  // T3-16 — F2 domestic deduplication <-> mv_player_format_career <-> UI
  // =========================================================================
  defineTest({
    id: 'T3-16',
    tier: 3,
    feature: ['F2', 'F3', 'F10'],
    title: 'F2 domestic deduplication (mdms/odms) <-> mv_player_format_career FC/List A totals <-> /players/[slug] Career Summary & ?format=first_class',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      // 1. Zero overlapping (person_id, team_id, season_label, format) between named domestic & catch-all tour comps
      const overlapCount = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons a
        JOIN competitions ca ON ca.id = a.competition_id
        JOIN player_seasons b
          ON b.person_id = a.person_id
         AND b.team_id = a.team_id
         AND b.season_label = a.season_label
         AND b.format = a.format
        JOIN competitions cb ON cb.id = b.competition_id
        JOIN person_external_ids pei ON pei.person_id = a.person_id
        WHERE pei.source_id = 'cricsheet'
          AND pei.external_id IN ('7e4c8ba3', '5b6d248a', 'a089f93f')
          AND ca.slug IN ('county-championship', 'metro-bank-one-day-cup')
          AND cb.slug IN ('first-class-a-team-and-tour-matches', 'list-a-a-team-and-tour-matches')
      `);
      assert.equal(overlapCount, 0, `Found ${overlapCount} duplicate domestic/tour overlap rows after F2 deduplication`);

      // 2. mv_player_format_career reconciliation + deduplicated sanity bounds + UI parity
      const checks = [
        {
          label: 'Sam Northeast',
          hex: '7e4c8ba3',
          fcMatches: [100, 230],
          laMatches: [40, 120],
          keyStat: 'runs',
        },
        {
          label: 'Jamie Porter',
          hex: '5b6d248a',
          fcMatches: [100, 210],
          fcWickets: [400, 750],
          keyStat: 'wickets',
        },
      ];

      for (const c of checks) {
        const person = await db.one(
          `SELECT p.id, p.slug
           FROM persons p
           JOIN person_external_ids pei ON pei.person_id = p.id
           WHERE pei.source_id = 'cricsheet' AND pei.external_id = $1`,
          [c.hex],
        );
        assert.ok(person, `Missing ${c.label} (${c.hex})`);

        const mfcRows = await db.rows(
          `SELECT format, matches, runs, wickets
           FROM mv_player_format_career
           WHERE person_id = $1 AND format IN ('first_class', 'list_a')`,
          [person.id],
        );
        const psRows = await db.rows(
          `SELECT format, COALESCE(SUM(matches), 0)::int AS matches,
                  COALESCE(SUM(runs), 0)::int AS runs,
                  COALESCE(SUM(wickets), 0)::int AS wickets
           FROM player_seasons
           WHERE person_id = $1 AND format IN ('first_class', 'list_a')
           GROUP BY format`,
          [person.id],
        );
        const mfcMap = new Map(mfcRows.map((r) => [r.format, r]));
        const psMap = new Map(psRows.map((r) => [r.format, r]));

        for (const fmt of ['first_class', 'list_a']) {
          const m = mfcMap.get(fmt);
          const s = psMap.get(fmt);
          assert.ok(m && s, `${c.label} missing ${fmt} in mv_player_format_career or player_seasons`);
          assert.equal(Number(m.matches), Number(s.matches), `${c.label} ${fmt} matches drift`);
          assert.equal(Number(m.runs), Number(s.runs), `${c.label} ${fmt} runs drift`);
          assert.equal(Number(m.wickets), Number(s.wickets), `${c.label} ${fmt} wickets drift`);
        }

        const fc = mfcMap.get('first_class');
        const la = mfcMap.get('list_a');
        assert.ok(
          Number(fc.matches) >= c.fcMatches[0] && Number(fc.matches) <= c.fcMatches[1],
          `${c.label} FC matches=${fc.matches} outside deduplicated bounds ${JSON.stringify(c.fcMatches)}`,
        );
        if (c.laMatches) {
          assert.ok(
            Number(la.matches) >= c.laMatches[0] && Number(la.matches) <= c.laMatches[1],
            `${c.label} List A matches=${la.matches} outside bounds ${JSON.stringify(c.laMatches)}`,
          );
        }
        if (c.fcWickets) {
          assert.ok(
            Number(fc.wickets) >= c.fcWickets[0] && Number(fc.wickets) <= c.fcWickets[1],
            `${c.label} FC wickets=${fc.wickets} outside bounds ${JSON.stringify(c.fcWickets)}`,
          );
        }

        // UI Career Summary & ?format=first_class
        const profile = await http.getHtml(baseUrl, `/players/${person.slug}`);
        assert.equal(profile.status, 200);
        assertNoBadStatTokens(profile, `/players/${person.slug}`);
        const summaryTbl = findCareerSummaryTable(profile.text);
        assert.ok(summaryTbl, `/players/${person.slug} missing Career Summary by Format table`);

        const fcRow = extractRowMatchingText(summaryTbl, /First[- ]?Class/i);
        const laRow = extractRowMatchingText(summaryTbl, /List\s+A/i);
        assert.ok(fcRow && laRow, `/players/${person.slug} Career Summary missing First-Class or List A row`);
        assert.ok(
          includesNumberVariant(stripHtmlTags(fcRow), Number(fc.matches)),
          `/players/${person.slug} Career Summary First-Class row missing matches=${fc.matches}`,
        );
        assert.ok(
          includesNumberVariant(stripHtmlTags(fcRow), Number(fc[c.keyStat])),
          `/players/${person.slug} Career Summary First-Class row missing ${c.keyStat}=${fc[c.keyStat]}`,
        );
        assert.ok(
          includesNumberVariant(stripHtmlTags(laRow), Number(la.matches)),
          `/players/${person.slug} Career Summary List A row missing matches=${la.matches}`,
        );
        assert.ok(
          includesNumberVariant(stripHtmlTags(laRow), Number(la[c.keyStat])),
          `/players/${person.slug} Career Summary List A row missing ${c.keyStat}=${la[c.keyStat]}`,
        );

        const fcTab = await http.getHtml(baseUrl, `/players/${person.slug}?format=first_class`);
        assert.equal(fcTab.status, 200);
        assertNoBadStatTokens(fcTab, `/players/${person.slug}?format=first_class`);
        const fcSeasonText = stripHtmlTags(extractSeasonTableTbody(fcTab.text));
        assert.match(fcSeasonText, /County\s+Championship|First[- ]?Class/i, `${person.slug}?format=first_class missing County Championship / First-Class rows`);
        assert.doesNotMatch(
          fcSeasonText,
          /One[- ]?Day\s+Cup|Vitality\s+T20\s+Blast|T20\s+Blast/i,
          `${person.slug}?format=first_class leaked One-Day Cup or T20 Blast rows`,
        );
      }
    },
  }),

  // =========================================================================
  // T3-17 — Deep advanced_stats (F4) + catches/stumpings (F9) <-> UI & tabs
  // =========================================================================
  defineTest({
    id: 'T3-17',
    tier: 3,
    feature: ['F4', 'F9', 'F10'],
    title: 'Deep advanced_stats (F4) + catches/stumpings (F9) <-> /players/[slug] UI rendering & ?format= filter tabs',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const anchors = [
        { label: 'Virat Kohli', hex: 'ba607b88', checkBowlerKeys: false },
        { label: 'MS Dhoni', hex: '4a8a2e3b', checkBowlerKeys: false },
        { label: 'Ellyse Perry', hex: 'be150fc8', checkBowlerKeys: true },
      ];

      const info = {};
      for (const a of anchors) {
        const mv = await db.one(
          `SELECT mv.person_id, mv.slug, mv.total_catches, mv.total_stumpings
           FROM mv_player_career_summary mv
           JOIN person_external_ids pei ON pei.person_id = mv.person_id
           WHERE pei.source_id = 'cricsheet' AND pei.external_id = $1`,
          [a.hex],
        );
        assert.ok(mv, `Missing ${a.label} (${a.hex}) in mv_player_career_summary`);

        const advCount = await db.scalarNumber(
          `SELECT COUNT(*)::int
           FROM player_seasons
           WHERE person_id = $1
             AND advanced_stats ? 'balls_faced'
             AND advanced_stats ? 'fours'
             AND advanced_stats ? 'sixes'
             AND advanced_stats ? 'not_outs'` +
            (a.checkBowlerKeys
              ? ` AND advanced_stats ? 'balls_bowled' AND advanced_stats ? 'runs_conceded'`
              : ''),
          [mv.person_id],
        );
        assert.ok(advCount >= 10, `${a.label}: expected >= 10 stints with deep advanced_stats keys, got ${advCount}`);

        const mfcFielding = await db.one(
          `SELECT COALESCE(SUM(catches), 0)::int AS c, COALESCE(SUM(stumpings), 0)::int AS s
           FROM mv_player_format_career
           WHERE person_id = $1`,
          [mv.person_id],
        );
        assert.equal(Number(mv.total_catches), Number(mfcFielding.c), `${a.label} total_catches mismatch with mv_player_format_career`);
        assert.equal(Number(mv.total_stumpings), Number(mfcFielding.s), `${a.label} total_stumpings mismatch with mv_player_format_career`);
        info[a.hex] = mv;
      }

      // 2. Virat Kohli — Advanced Stats + ?format=odi & ?format=franchise_t20
      const kohli = await http.getHtml(baseUrl, '/players/virat-kohli');
      assert.equal(kohli.status, 200);
      assertNoBadStatTokens(kohli, '/players/virat-kohli');
      const kohliVis = stripHtmlTags(kohli.text);
      assert.match(kohliVis, /\bCatches\b|\bCt\b/i, '/players/virat-kohli missing Catches/Ct display');
      const advLabelChecks = [
        (s) => /\b4s\b/i.test(s) || /\bFours\b/i.test(s),
        (s) => /\b6s\b/i.test(s) || /\bSixes\b/i.test(s),
        (s) => /\bNO\b/.test(s) || /\bNot\s+Outs?\b/i.test(s),
        (s) => /\bBF\b/.test(s) || /\bBalls\s+Faced\b/i.test(s),
        (s) => /\bPOTM\b/.test(s) || /\bPlayer\s+of\s+the\s+Match\b/i.test(s),
      ];
      const matchedAdvLabels = advLabelChecks.filter((fn) => fn(kohliVis)).length;
      assert.ok(
        matchedAdvLabels >= 2,
        `/players/virat-kohli expected >= 2 advanced_stats labels rendered, matched ${matchedAdvLabels}`,
      );

      const kohliOdi = await http.getHtml(baseUrl, '/players/virat-kohli?format=odi');
      assert.equal(kohliOdi.status, 200);
      assertNoBadStatTokens(kohliOdi, '/players/virat-kohli?format=odi');
      const kohliOdiTbody = stripHtmlTags(extractSeasonTableTbody(kohliOdi.text));
      assert.match(kohliOdiTbody, /\bODI\b|One[- ]?Day/i, 'Kohli ?format=odi missing ODI rows');
      assert.doesNotMatch(kohliOdiTbody, /Indian\s+Premier\s+League|\bTest\b/i, 'Kohli ?format=odi leaked IPL or Test rows');

      const kohliFt20 = await http.getHtml(baseUrl, '/players/virat-kohli?format=franchise_t20');
      assert.equal(kohliFt20.status, 200);
      assertNoBadStatTokens(kohliFt20, '/players/virat-kohli?format=franchise_t20');
      const kohliFt20Tbody = stripHtmlTags(extractSeasonTableTbody(kohliFt20.text));
      assert.match(kohliFt20Tbody, /Indian\s+Premier\s+League/i, 'Kohli ?format=franchise_t20 missing IPL rows');
      assert.doesNotMatch(kohliFt20Tbody, /World\s+Test|One[- ]?Day\s+International|\bODI\b/i, 'Kohli ?format=franchise_t20 leaked Test/ODI rows');

      // 3. MS Dhoni — Catches + Stumpings + ?format=odi
      const dhoniMv = info['4a8a2e3b'];
      const dhoni = await http.getHtml(baseUrl, `/players/${dhoniMv.slug}`);
      assert.equal(dhoni.status, 200);
      assertNoBadStatTokens(dhoni, `/players/${dhoniMv.slug}`);
      const dhoniVis = stripHtmlTags(dhoni.text);
      assert.match(dhoniVis, /\bCatches\b|\bCt\b/i, 'MS Dhoni profile missing Catches/Ct');
      assert.match(dhoniVis, /\bStumpings\b|\bSt\b/i, 'MS Dhoni profile missing Stumpings/St');
      assert.ok(
        includesNumberVariant(dhoniVis, Number(dhoniMv.total_catches)) ||
          includesNumberVariant(dhoniVis, Number(dhoniMv.total_stumpings)),
        `MS Dhoni profile missing DB total_catches (${dhoniMv.total_catches}) or total_stumpings (${dhoniMv.total_stumpings})`,
      );

      const dhoniOdi = await http.getHtml(baseUrl, `/players/${dhoniMv.slug}?format=odi`);
      assert.equal(dhoniOdi.status, 200);
      const dhoniOdiTbody = stripHtmlTags(extractSeasonTableTbody(dhoniOdi.text));
      assert.match(dhoniOdiTbody, /\bODI\b|One[- ]?Day/i, 'MS Dhoni ?format=odi missing ODI rows');
      assert.doesNotMatch(dhoniOdiTbody, /Indian\s+Premier\s+League/i, 'MS Dhoni ?format=odi leaked IPL rows');

      // 4. Ellyse Perry — Women's Multi-Format ?format=t20i Tab
      const perryT20i = await http.getHtml(baseUrl, '/players/ellyse-perry?format=t20i');
      assert.equal(perryT20i.status, 200);
      assertNoBadStatTokens(perryT20i, '/players/ellyse-perry?format=t20i');
      const perryT20iTbody = stripHtmlTags(extractSeasonTableTbody(perryT20i.text));
      assert.match(perryT20iTbody, /T20I|T20\s+International/i, 'Ellyse Perry ?format=t20i missing T20I rows');
      assert.doesNotMatch(
        perryT20iTbody,
        /Big\s+Bash|Premier\s+League/i,
        'Ellyse Perry ?format=t20i leaked WBBL/WPL franchise rows',
      );
    },
  }),

  // =========================================================================
  // T3-18 — Dual-mode consistency (live Postgres vs pilot-seed)
  // =========================================================================
  defineTest({
    id: 'T3-18',
    tier: 3,
    feature: ['F1', 'F9', 'F10'],
    title: 'Dual-mode consistency (live Postgres vs pilot-seed): core routes, OG PNGs, CSV, JSON-LD, stub noindex & zero silent fallback',
    modes: ['live', 'seed'],
    timeoutMs: 90_000,
    async run({ mode, baseUrl, db, http, fixtures }) {
      // 1. /healthz Backend Identity
      const hz = await http.getJson(baseUrl, '/healthz');
      assert.equal(hz.status, 200);
      assert.match(hz.headers['cache-control'] || '', /no-store/i, '/healthz missing Cache-Control: no-store');
      assert.equal(hz.data?.ok, true);
      if (mode === 'live') {
        assert.equal(hz.data?.backend, 'postgres');
        const dbCount = await db.scalarNumber(
          `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE`,
        );
        assert.ok(
          Number(hz.data?.counts?.indexablePlayers) >= 14000,
          `[live] /healthz expected counts.indexablePlayers >= 14000, got ${hz.data?.counts?.indexablePlayers}`,
        );
        assert.equal(
          Number(hz.data?.counts?.indexablePlayers),
          dbCount,
          `[live] /healthz counts.indexablePlayers (${hz.data?.counts?.indexablePlayers}) !== DB (${dbCount})`,
        );
      } else {
        assert.ok(
          ['seed', 'pilot-seed'].includes(hz.data?.backend),
          `Expected seed/pilot-seed backend, got ${hz.data?.backend}`,
        );
        assert.equal(
          Number(hz.data?.counts?.indexablePlayers),
          41,
          `[seed] /healthz expected counts.indexablePlayers === 41, got ${hz.data?.counts?.indexablePlayers}`,
        );
        assert.equal(
          Number(hz.data?.counts?.totalPlayers),
          42,
          `[seed] /healthz expected counts.totalPlayers === 42, got ${hz.data?.counts?.totalPlayers}`,
        );
      }

      // 2. Core Routes & JSON-LD Structural Parity
      const routes = [
        ['/', null],
        ['/players', 'ItemList'],
        ['/players/virat-kohli', 'Person'],
        ['/players/ellyse-perry', 'Person'],
        ['/compare?a=virat-kohli&b=rashid-khan', null],
        ['/competitions/indian-premier-league', 'SportsOrganization'],
        ['/nations/nep', 'CollectionPage'],
        ['/coverage', 'Dataset'],
        ['/leaderboards', 'CollectionPage'],
        ['/data-sources', null],
      ];
      for (const [route, expectedLd] of routes) {
        const page = await http.getHtml(baseUrl, route);
        assert.equal(page.status, 200, `[${mode}] ${route} expected HTTP 200, got ${page.status}`);
        assertNoBadStatTokens(page, `[${mode}] ${route}`);
        assert.ok(page.canonical && page.canonical.startsWith('http'), `[${mode}] ${route} missing canonical URL`);
        if (expectedLd) {
          assert.ok(
            hasJsonLdType(page.jsonLd, expectedLd),
            `[${mode}] ${route} missing JSON-LD @type=${expectedLd}`,
          );
        }
      }

      // 3. Core 1200x630 OG PNG Parity
      for (const ogPath of [
        '/players/virat-kohli/og.png',
        '/nations/nep/og.png',
        '/compare/og.png?a=virat-kohli&b=rashid-khan',
      ]) {
        const png = await http.getPng(baseUrl, ogPath);
        assertValidOgPng(png, `[${mode}] ${ogPath}`);
      }

      // 4. CSV Export Structure Parity
      const csv = await http.getCsv(baseUrl, '/exports/players.csv', { timeoutMs: 90_000 });
      assert.equal(csv.status, 200);
      assert.equal(csv.parseErrors.length, 0, `[${mode}] CSV parse errors: ${csv.parseErrors.join('; ')}`);
      assert.equal(
        csv.rows.length,
        Number(hz.data.counts.indexablePlayers),
        `[${mode}] CSV row count ${csv.rows.length} !== healthz.counts.indexablePlayers ${hz.data.counts.indexablePlayers}`,
      );
      for (const reqCol of [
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
      ]) {
        assert.ok(csv.columns.includes(reqCol), `[${mode}] /exports/players.csv missing column "${reqCol}"`);
      }
      assert.ok(
        csv.columns.some((c) => /^(cricsheet|cricinfo|wikidata)_?(id|key)?$/i.test(c)),
        `[${mode}] /exports/players.csv missing external ID column`,
      );
      const commentBlob = csv.comments.join('\n');
      assert.match(commentBlob, /Cricsheet/i, `[${mode}] CSV missing Cricsheet comment`);
      assert.match(commentBlob, /CC-BY/i, `[${mode}] CSV missing CC-BY attribution comment`);
      assert.ok(
        !csv.rows.some((r) => r.slug === fixtures.STUB_PLAYER.slug),
        `[${mode}] CSV leaked ${fixtures.STUB_PLAYER.slug}`,
      );

      // 5. Stub noindex Guardrail
      const stub = await http.getHtml(baseUrl, `/players/${fixtures.STUB_PLAYER.slug}`);
      assert.equal(stub.status, 200);
      assertNoindex(stub, `[${mode}] /players/${fixtures.STUB_PLAYER.slug}`);

      // 6. Strict 404 & Zero Silent Seed Fallback
      const missing = await http.getHtml(baseUrl, '/players/nonexistent-dualmode-probe-999');
      assert.equal(missing.status, 404, `[${mode}] nonexistent player expected strict 404, got ${missing.status}`);

      if (mode === 'live') {
        const emptyNation = await http.getHtml(baseUrl, '/players?gender=women&nation=ZZZ');
        assert.equal(emptyNation.status, 200);
        assert.equal(
          extractEntityLinks(extractTbodyHtml(emptyNation.text), '/players/').size,
          0,
          'Live /players?gender=women&nation=ZZZ leaked rows (silent seed fallback suspected)',
        );

        const emptySearch = await http.getJson(baseUrl, '/api/search.json?q=zzzzqxjw999');
        assert.equal(emptySearch.status, 200);
        assert.deepEqual(emptySearch.data?.items, [], 'Live search for nonsense query must return []');

        const northeastMv = await db.one(
          `SELECT mv.slug, mv.total_runs
           FROM mv_player_career_summary mv
           JOIN person_external_ids pei ON pei.person_id = mv.person_id
           WHERE pei.source_id = 'cricsheet' AND pei.external_id = '7e4c8ba3'`,
        );
        assert.ok(northeastMv, 'Missing Sam Northeast (7e4c8ba3) in live DB');
        const liveOnlyPage = await http.getHtml(baseUrl, `/players/${northeastMv.slug}`);
        assert.equal(liveOnlyPage.status, 200, 'Live-only player Sam Northeast returned non-200');
        assert.ok(
          includesNumberVariant(stripHtmlTags(liveOnlyPage.text), Number(northeastMv.total_runs)),
          `Live-only player ${northeastMv.slug} missing real DB total_runs=${northeastMv.total_runs}`,
        );
      }
    },
  }),
];

export default tests;
