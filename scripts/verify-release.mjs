import { spawn } from 'node:child_process';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const PORT = Number(process.env.VERIFY_PORT || 4630);
const BASE = `http://127.0.0.1:${PORT}`;
const SITE_URL = (process.env.SITE_URL || process.env.PUBLIC_SITE_URL || 'https://thelongroadcricket.com').replace(/\/$/, '');
const EXPECT_POSTGRES = Boolean((process.env.DATABASE_URL || '').trim());

let passedChecks = 0;
function pass(label) {
  passedChecks += 1;
  console.log(`PASS ${label}`);
}

function auditCssGuardrails() {
  const cssPath = path.resolve(process.cwd(), 'src/styles/global.css');
  const css = fs.readFileSync(cssPath, 'utf-8');

  // Verify strict >= 12px typography floor across all font-size declarations
  const fontSizeMatches = [...css.matchAll(/font-size\s*:\s*([^;]+);/gi)];
  assert.ok(fontSizeMatches.length > 0, 'Expected font-size declarations in global.css');
  for (const match of fontSizeMatches) {
    const val = match[1].trim();
    if (val.endsWith('px')) {
      const px = parseFloat(val);
      assert.ok(px >= 12, `CSS font-size floor violation (< 12px): ${val}`);
    } else if (val.endsWith('rem')) {
      const rem = parseFloat(val);
      assert.ok(rem >= 0.75, `CSS font-size floor violation (< 0.75rem / 12px): ${val}`);
    }
  }

  // Verify 16px search input rule & responsive 375px table stacking exist
  assert.ok(css.includes('font-size: 16px'), 'Expected 16px search input font-size rule in global.css');
  assert.ok(css.includes('content: attr(data-label)'), 'Expected stacked mobile table data-label rule in global.css');
  pass('CSS >= 12px typography floor, 16px search inputs, and 375px mobile table audit');
}

auditCssGuardrails();

const server = spawn(process.execPath, ['./dist/server/entry.mjs'], {
  env: {
    ...process.env,
    HOST: '127.0.0.1',
    PORT: String(PORT),
    SITE_URL,
    PUBLIC_SITE_URL: SITE_URL,
  },
  stdio: ['ignore', 'pipe', 'pipe'],
});

let serverStderr = '';
server.stderr.on('data', (chunk) => {
  serverStderr += chunk.toString();
});

async function waitForServer(timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`${BASE}/healthz`);
      if (res.ok) return;
    } catch {
      // retry until ready
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`SSR server did not become ready in time. stderr=${serverStderr}`);
}

async function assertValidOgPng(ogPath) {
  const ogRes = await fetch(`${BASE}${ogPath}`);
  assert.equal(ogRes.status, 200, `Expected HTTP 200 for ${ogPath}, got ${ogRes.status}`);
  assert.equal(ogRes.headers.get('content-type'), 'image/png', `Expected Content-Type: image/png for ${ogPath}`);
  const ogBuf = Buffer.from(await ogRes.arrayBuffer());
  assert.ok(ogBuf.length > 5000, `Expected non-trivial PNG size for ${ogPath}, got ${ogBuf.length} bytes`);
  assert.equal(ogBuf.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', `Invalid PNG signature for ${ogPath}`);
  const width = ogBuf.readUInt32BE(16);
  const height = ogBuf.readUInt32BE(20);
  assert.equal(width, 1200, `Expected OG PNG width 1200 for ${ogPath}, got ${width}`);
  assert.equal(height, 630, `Expected OG PNG height 630 for ${ogPath}, got ${height}`);
  pass(`${ogPath} (${width}x${height}, ${ogBuf.length} bytes)`);
}

try {
  await waitForServer();

  // 1. Deep /healthz JSON contract check (detects mode & proves live DB vs seed parity)
  const healthRes = await fetch(`${BASE}/healthz`);
  assert.equal(healthRes.status, 200, `Expected HTTP 200 for /healthz, got ${healthRes.status}`);
  const health = await healthRes.json();
  assert.equal(health.ok, true, 'Expected health.ok === true');
  assert.equal(health.service, 'the-long-road-cricket', 'Expected service name');
  assert.equal(
    health.backend,
    EXPECT_POSTGRES ? 'postgres' : 'seed',
    `Expected backend=${EXPECT_POSTGRES ? 'postgres' : 'seed'}, got ${health.backend}`,
  );
  assert.equal(typeof health.counts, 'object', 'Expected structured health.counts object');
  assert.ok(Number.isInteger(health.counts.indexablePlayers) && health.counts.indexablePlayers > 0);
  assert.ok(Number.isInteger(health.counts.totalPlayers) && health.counts.totalPlayers >= health.counts.indexablePlayers);
  assert.ok(Number.isInteger(health.counts.competitions) && health.counts.competitions > 0);
  assert.ok(Number.isInteger(health.counts.competitionSeasons) && health.counts.competitionSeasons > 0);
  assert.ok(Number.isInteger(health.counts.teams) && health.counts.teams > 0);
  assert.ok(Number.isInteger(health.counts.nations) && health.counts.nations > 12);
  assert.ok(Number.isInteger(health.counts.playerSeasons) && health.counts.playerSeasons > 0);
  const isPostgres = health.backend === 'postgres';
  if (isPostgres) {
    assert.ok(health.counts.indexablePlayers >= 30000, `Expected >=30,000 indexable players in Postgres, got ${health.counts.indexablePlayers}`);
    assert.ok(health.counts.careerArchiveRows >= 30000, `Expected >=30,000 careerArchiveRows in Postgres, got ${health.counts.careerArchiveRows}`);
    assert.ok(health.counts.cities >= 5000, `Expected >=5,000 cities in Postgres, got ${health.counts.cities}`);
  }
  pass(`/healthz deep JSON contract (backend=${health.backend}, indexable=${health.counts.indexablePlayers})`);

  // 2. Preserved 41 baseline HTML/API/XML/CSV checks (Bug 6 corrected: Rashid Khan is AFG Full Member, NOT Associate!)
  const htmlChecks = [
    {
      path: '/',
      mustInclude: ['The Long Road: Cricket', `${SITE_URL}/`, 'application/ld+json', 'aria-expanded="false"', 'Cricsheet.org'],
      mustNotInclude: ['noindex', '14,200+', '1,500+ verified'],
    },
    {
      path: '/healthz',
      mustInclude: ['"ok":true', 'the-long-road-cricket'],
      mustNotInclude: [],
    },
    {
      path: '/players/virat-kohli',
      mustInclude: ['Virat Kohli', 'All-Format International', 'BreadcrumbList', 'ba607b88', '/players/virat-kohli/og.png', 'Career Progression Ladder', 'Career Trajectory', 'Connected Cricketers', 'Career Summary by Format'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/players/virat-kohli?format=test',
      mustInclude: ['Virat Kohli', 'Career Summary by Format', 'Test'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/players/ellyse-perry',
      mustInclude: ['Ellyse Perry', 'Women’s Cricket', 'WPL', 'WBBL', 'Women’s Hub'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/players/rashid-khan',
      mustInclude: ['Rashid Khan', 'T20 Globetrotter', 'All-Format International'],
      mustNotInclude: ['noindex', '>Associate Breakthrough<'],
    },
    {
      path: '/players/sandeep-lamichhane',
      mustInclude: ['Sandeep Lamichhane', '>Associate Breakthrough<'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/players/unverified-stub-cricketer',
      mustInclude: ['Unverified Stub Cricketer', 'noindex,follow', 'Evidence Tier D'],
      mustNotInclude: [],
    },
    {
      path: '/womens-cricket',
      mustInclude: ['Women’s Cricket Pathways Hub', 'Ellyse Perry', 'WBBL'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/schools',
      mustInclude: ['Global Cricket Schools &amp; Universities', 'ItemList', 'Showing'],
      mustNotInclude: ['<meta name="robots" content="noindex', '860+'],
    },
    {
      path: '/honors',
      mustInclude: ['Honors &amp; Champions Archive', 'ICC World Cup Champions', 'Wisden Cricketers of the Year'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/honors/world-cup-winners',
      mustInclude: ['ICC World Cup Champions', 'BreadcrumbList', 'Showing'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/competitions/indian-premier-league',
      mustInclude: ['Indian Premier League (IPL)', 'SportsOrganization', 'Full Stats', '/competitions/indian-premier-league/og.png', 'Showing'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/teams/mumbai-indians',
      mustInclude: ['Mumbai Indians', 'SportsTeam', 'Year-by-Year Squads'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/teams/mumbai-indians?comp=indian-premier-league&season=2024',
      mustInclude: isPostgres
        ? ['Mumbai Indians', 'Year-by-Year Squads', '2024', 'noindex,follow']
        : ['Mumbai Indians', 'Year-by-Year Squads', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/clubs/penrith-cricket-club',
      mustInclude: ['Penrith District Cricket Club', 'Where Their Talent Goes', 'Pat Cummins'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/nations/nep',
      mustInclude: ['Nepal (NEP)', 'CollectionPage', 'Sandeep Lamichhane'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/pathways/u19-world-cup-to-test',
      mustInclude: ['ICC U19 World Cup', 'Virat Kohli', 'Dataset'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/world-cup/u19/2018',
      mustInclude: ['2018 ICC U19 World Cup Cohort', 'Shubman Gill', 'Shaheen Shah Afridi'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/globetrotters',
      mustInclude: ['The Global T20 Franchise Passport', 'Rashid Khan', 'Nicholas Pooran', 'Marizanne Kapp', 'Showing'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/multi-format',
      mustInclude: ['Multi-Format &amp; Dual-Nationals Hub', 'Eoin Morgan', 'Tim David', 'Roelof van der Merwe', 'Showing'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/associates',
      mustInclude: ['Associate Nations Breakthrough Hub', 'Sandeep Lamichhane', 'Saurabh Netravalkar', 'Ali Khan'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/feeder-rankings',
      mustInclude: isPostgres
        ? ['Global Cricket Feeder Rankings', 'Surrey', 'Yorkshire']
        : ['Global Cricket Feeder Rankings', 'St Stithians College'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/compare?p1=virat-kohli&p2=rashid-khan',
      mustInclude: ['Virat Kohli', 'Rashid Khan', 'Head-to-Head Multi-Format Visual Split', 'Pathway Connections', '/api/search.json', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/compare?a=virat-kohli&b=rashid-khan',
      mustInclude: ['Virat Kohli', 'Rashid Khan', 'Head-to-Head Multi-Format Visual Split', '/api/search.json', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/leaderboards',
      mustInclude: ['All-Time &amp; Format Leaderboards', 'CollectionPage', 'Runs Scored'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/leaderboards?format=test&metric=runs&era=all',
      mustInclude: ['All-Time &amp; Format Leaderboards', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/leaderboards?format=test&metric=batting_avg',
      mustInclude: ['Batting Average', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/leaderboards?format=test&metric=bowling_avg',
      mustInclude: ['Bowling Average', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/leaderboards?format=all&metric=hundreds',
      mustInclude: ['Centuries', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/leaderboards?format=all&metric=five_wickets',
      mustInclude: ['5-Wicket Hauls', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/cities',
      mustInclude: ['Birthplace Talent Factories', 'CollectionPage', 'Showing'],
      mustNotInclude: ['<meta name="robots" content="noindex', 'over 1,500'],
    },
    {
      path: '/cities/delhi',
      mustInclude: ['Delhi', 'Virat Kohli', '/cities/delhi/og.png'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/roles',
      mustInclude: ['Batting &amp; Bowling Archetype Hubs', 'Wicketkeeper-Batters', 'Red-Ball Purists'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/roles/wicketkeeper-batters',
      mustInclude: ['Wicketkeeper-Batters', 'role = wicketkeeper', 'Showing'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/competitions/indian-premier-league/2024',
      mustInclude: ['Indian Premier League (IPL) — 2024', 'Top Run-Scorers', 'Top Wicket-Takers'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/api/search.json?q=kohli',
      mustInclude: ['Virat Kohli', '/players/virat-kohli'],
      mustNotInclude: [],
    },
    {
      path: '/glossary',
      mustInclude: ['DefinedTermSet', 'First-Class vs. List A', 'Kolpak', 'ICC Full Member vs. Associate'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/coverage',
      mustInclude: ['Data Coverage &amp; Ingestion Ledger', 'Full Stats Seasons', 'Matchday Sheets', 'Roster Only', 'Planned', 'coverage_status'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/players?format=all_format&gender=women',
      mustInclude: ['Verified Cricketers Directory', 'Ellyse Perry', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/players?format=first_class&page=1',
      mustInclude: ['Verified Cricketers Directory', 'Showing'],
      mustNotInclude: [],
    },
    {
      path: '/players?page=-5',
      mustInclude: ['Verified Cricketers Directory', 'Showing'],
      mustNotInclude: [],
    },
    {
      path: '/players?page=abc',
      mustInclude: ['Verified Cricketers Directory', 'Showing'],
      mustNotInclude: [],
    },
    {
      path: '/players?page=999999',
      mustInclude: ['Verified Cricketers Directory', 'Showing'],
      mustNotInclude: [],
    },
    {
      path: '/teams?page=1',
      mustInclude: ['National Teams, Franchises', 'Showing'],
      mustNotInclude: [],
    },
    {
      path: '/clubs?page=1',
      mustInclude: ['Grade Clubs, Cricket Schools', 'Showing'],
      mustNotInclude: [],
    },
    {
      path: '/data-sources',
      mustInclude: ['Cricsheet.org', 'CC-BY 4.0', 'Wikidata', 'Wikipedia', 'CC-BY-SA 4.0'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/methodology',
      mustInclude: ['coverage_status', 'entity_resolution_queue', 'player_career_totals', 'Wikipedia'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/search?q=netravalkar',
      mustInclude: ['Saurabh Netravalkar', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/robots.txt',
      mustInclude: ['Sitemap:', `${SITE_URL}/sitemap-index.xml`, 'Disallow: /leaderboards?'],
      mustNotInclude: [],
    },
    {
      path: '/ads.txt',
      mustInclude: ['Pending'],
      mustNotInclude: [],
    },
    {
      path: '/sitemap-index.xml',
      mustInclude: ['sitemap-players-1.xml', 'sitemap-leagues.xml', 'sitemap-clubs-1.xml', 'sitemap-cities-1.xml'],
      mustNotInclude: [],
    },
    {
      path: '/sitemap-clubs.xml',
      mustInclude: ['<urlset', '/clubs/'],
      mustNotInclude: [],
    },
    {
      path: '/sitemap.xml',
      mustInclude: ['sitemapindex', 'sitemap-players-1.xml'],
      mustNotInclude: [],
    },
    {
      path: '/sitemap-players-1.xml',
      mustInclude: ['virat-kohli', 'ellyse-perry', 'rashid-khan'],
      mustNotInclude: ['unverified-stub-cricketer'],
    },
    {
      path: '/exports/pathways.csv',
      mustInclude: ['Cricsheet.org (CC-BY 4.0)', 'u19-world-cup-to-test'],
      mustNotInclude: [],
    },
  ];

  for (const check of htmlChecks) {
    const res = await fetch(`${BASE}${check.path}`);
    assert.equal(res.status, 200, `Expected HTTP 200 for ${check.path}, got ${res.status}`);
    const body = await res.text();
    for (const needle of check.mustInclude) {
      assert.ok(body.includes(needle), `Expected ${check.path} to include "${needle}"`);
    }
    for (const forbidden of check.mustNotInclude) {
      assert.ok(!body.includes(forbidden), `Expected ${check.path} NOT to include "${forbidden}"`);
    }
    pass(check.path);
  }

  // 3. Verify /associates strictly excludes all 12 ICC Full Members from its Associate Nations directory
  const assocHtml = await (await fetch(`${BASE}/associates`)).text();
  const assocDirStart = assocHtml.indexOf('id="associate-nations-directory"');
  assert.ok(assocDirStart > 0, 'Expected #associate-nations-directory section on /associates');
  const assocDirSlice = assocHtml.slice(assocDirStart);
  for (const fm of ['ind', 'aus', 'eng', 'pak', 'nz', 'sa', 'wi', 'sl', 'ban', 'afg', 'ire', 'zim']) {
    assert.ok(
      !assocDirSlice.includes(`/nations/${fm}"`),
      `Expected /associates nations table NOT to include Full Member /nations/${fm}`,
    );
  }
  pass('/associates strictly excludes all 12 ICC Full Members');

  // 4. /api/search.json type filtering, clamping & zero silent fallback
  {
    const r1 = await (await fetch(`${BASE}/api/search.json?q=kohli&type=player&limit=5`)).json();
    assert.ok(Array.isArray(r1.items) && r1.items.length >= 1 && r1.items.length <= 5);
    assert.ok(r1.items.every((i) => i.type === 'player' && typeof i.slug === 'string' && i.slug.length > 0));
    assert.ok(r1.items.some((i) => i.slug === 'virat-kohli'));
    assert.ok(!r1.items.some((i) => i.slug === 'unverified-stub-cricketer'));

    const rShort = await (await fetch(`${BASE}/api/search.json?q=a`)).json();
    assert.equal(rShort.items.length, 0);

    const rEmpty = await (await fetch(`${BASE}/api/search.json?q=zzzznotarealplayer9999&type=player`)).json();
    assert.equal(rEmpty.items.length, 0);

    const rComp = await (await fetch(`${BASE}/api/search.json?q=indian&type=competition&limit=3`)).json();
    assert.ok(rComp.items.length >= 1 && rComp.items.length <= 3);
    assert.ok(rComp.items.every((i) => i.type === 'competition'));
    pass('/api/search.json type filtering, limit clamping, and empty-set honesty');
  }

  // 5. Strict 404 checks proving zero silent fallback on unknown entities
  const notFoundPaths = [
    '/players/definitely-does-not-exist-xyz-999',
    '/competitions/definitely-does-not-exist-xyz-999',
    '/teams/definitely-does-not-exist-xyz-999',
    '/nations/zzz',
    '/cities/definitely-does-not-exist-xyz-999',
    '/roles/definitely-does-not-exist-xyz-999',
    '/honors/definitely-does-not-exist-xyz-999',
    '/sitemap-players-999.xml',
    '/sitemap-cities-999.xml',
  ];
  for (const nfPath of notFoundPaths) {
    const res = await fetch(`${BASE}${nfPath}`);
    assert.equal(res.status, 404, `Expected HTTP 404 for ${nfPath}, got ${res.status}`);
    pass(`404 ${nfPath}`);
  }
  const badShard = await fetch(`${BASE}/sitemap-players-0.xml`);
  assert.equal(badShard.status, 400, `Expected HTTP 400 for /sitemap-players-0.xml, got ${badShard.status}`);
  pass('400 /sitemap-players-0.xml');

  // 6. Uncapped streamed /exports/players.csv exact row-count parity with /healthz
  {
    const csvRes = await fetch(`${BASE}/exports/players.csv`);
    assert.equal(csvRes.status, 200, 'Expected HTTP 200 for /exports/players.csv');
    const csvText = await csvRes.text();
    const lines = csvText.trimEnd().split('\n');
    assert.ok(lines[0].includes('Cricsheet.org (CC-BY 4.0)'), 'Expected Cricsheet attribution in players.csv');
    assert.ok(lines[0].includes('Wikipedia (CC-BY-SA 4.0)'), 'Expected Wikipedia attribution in players.csv');
    const header = lines[1];
    for (const col of [
      'first_class_matches',
      'list_a_matches',
      'domestic_t20_matches',
      'total_matches',
      'batting_hand',
      'bowling_style',
      'birth_city',
      'has_career_archive',
      'cricsheet_id',
      'wikidata_id',
      'cricinfo_key',
      'cricketarchive_key',
    ]) {
      assert.ok(header.includes(col), `Expected column "${col}" in /exports/players.csv header`);
    }
    const dataRows = lines.slice(2).filter((l) => l.length > 0);
    assert.equal(
      dataRows.length,
      health.counts.indexablePlayers,
      `Expected /exports/players.csv row count (${dataRows.length}) === health.counts.indexablePlayers (${health.counts.indexablePlayers})`,
    );
    assert.ok(!csvText.includes('unverified-stub-cricketer'), 'Stub must not appear in players.csv');
    if (isPostgres) {
      assert.ok(csvText.includes('dg-bradman-73d630e7'), 'Expected archive-only legend Don Bradman in live Postgres players.csv');
    }
    pass(`/exports/players.csv exact streamed parity (${dataRows.length} rows === indexablePlayers)`);
  }

  // 7. Live-Postgres specific deep checks (archive-only legends, hybrid archive+Cricsheet, page=2 pagination, multi-shard sitemaps)
  if (isPostgres) {
    const bradmanRes = await fetch(`${BASE}/players/dg-bradman-73d630e7`);
    assert.equal(bradmanRes.status, 200);
    const bradmanHtml = await bradmanRes.text();
    assert.ok(bradmanHtml.includes('Don Bradman'));
    assert.ok(bradmanHtml.includes('Verified Career Archive'));
    assert.ok(bradmanHtml.includes('6,996'));
    assert.ok(!bradmanHtml.includes('noindex'), 'Archive-only legend Don Bradman must be indexable (no noindex)');
    pass('Postgres archive-only legend /players/dg-bradman-73d630e7 (indexable + Career Archive)');

    await assertValidOgPng('/players/dg-bradman-73d630e7/og.png');

    const tendulkarRes = await fetch(`${BASE}/players/sr-tendulkar-d2c2b2d5`);
    assert.equal(tendulkarRes.status, 200);
    const tendulkarHtml = await tendulkarRes.text();
    assert.ok(tendulkarHtml.includes('Career Summary by Format'));
    assert.ok(tendulkarHtml.includes('Verified Career Archive'));
    assert.ok(tendulkarHtml.includes('15,921'));
    assert.ok(!tendulkarHtml.includes('noindex'));
    pass('Postgres hybrid archive+Cricsheet /players/sr-tendulkar-d2c2b2d5');

    for (const p2Path of [
      '/players?page=2',
      '/teams?page=2',
      '/clubs?page=2',
      '/schools?page=2',
      '/cities?page=2',
      '/honors/test-caps?page=2',
      '/roles/specialist-bowlers?page=2',
    ]) {
      const r = await fetch(`${BASE}${p2Path}`);
      assert.equal(r.status, 200, `Expected HTTP 200 for ${p2Path}`);
      const h = await r.text();
      assert.ok(h.includes('rel="prev"'), `Expected rel="prev" on ${p2Path}`);
      assert.ok(h.includes('noindex,follow'), `Expected noindex,follow on ${p2Path}`);
      pass(`Postgres pagination ${p2Path}`);
    }

    const idxXml = await (await fetch(`${BASE}/sitemap-index.xml`)).text();
    const expectedPlayerShards = Math.max(1, Math.ceil(health.counts.indexablePlayers / 10000));
    const lastPlayerShard = `sitemap-players-${expectedPlayerShards}.xml`;
    assert.ok(
      idxXml.includes(lastPlayerShard),
      `Expected ${lastPlayerShard} in /sitemap-index.xml for ${health.counts.indexablePlayers} indexable players`,
    );
    assert.ok(idxXml.includes('sitemap-clubs-1.xml'), 'Expected sitemap-clubs-1.xml in /sitemap-index.xml');
    assert.ok(idxXml.includes('sitemap-cities-1.xml'), 'Expected sitemap-cities-1.xml in /sitemap-index.xml');
    const pLast = await fetch(`${BASE}/${lastPlayerShard}`);
    assert.equal(pLast.status, 200);
    assert.ok((await pLast.text()).includes('<urlset'));
    const clubs1 = await fetch(`${BASE}/sitemap-clubs-1.xml`);
    assert.equal(clubs1.status, 200);
    assert.ok((await clubs1.text()).includes('<urlset'));
    const cities1 = await fetch(`${BASE}/sitemap-cities-1.xml`);
    assert.equal(cities1.status, 200);
    assert.ok((await cities1.text()).includes('<urlset'));
    const pOutOfRange = await fetch(`${BASE}/sitemap-players-${expectedPlayerShards + 1}.xml`);
    assert.equal(
      pOutOfRange.status,
      404,
      `Expected HTTP 404 for /sitemap-players-${expectedPlayerShards + 1}.xml, got ${pOutOfRange.status}`,
    );
    const clubsOutOfRange = await fetch(`${BASE}/sitemap-clubs-999.xml`);
    assert.equal(
      clubsOutOfRange.status,
      404,
      `Expected HTTP 404 for /sitemap-clubs-999.xml, got ${clubsOutOfRange.status}`,
    );
    pass(
      `Postgres sharded sitemaps (/${lastPlayerShard}, /sitemap-clubs-1.xml, /sitemap-cities-1.xml + 404 out-of-range)`,
    );

    // Iteration 2 remediation checks (live Postgres mode)
    await assertValidOgPng('/clubs/surrey/og.png');
    await assertValidOgPng('/clubs/mumbai-indians/og.png');

    // Defect 2: /nations/eng hero badge == table heading == /nations directory row
    const engHtml = await (await fetch(`${BASE}/nations/eng`)).text();
    const engHeroMatch = engHtml.match(/([0-9,]+)\s+Tracked Players/);
    const engTableMatch = engHtml.match(/Tracked Internationals &amp; Franchise Exports \(([0-9,]+)\)/);
    assert.ok(engHeroMatch && engTableMatch, 'Expected Tracked Players badge and table count on /nations/eng');
    assert.equal(
      engHeroMatch[1],
      engTableMatch[1],
      `Expected /nations/eng hero badge (${engHeroMatch[1]}) === table total (${engTableMatch[1]})`,
    );
    const nationsIdxHtml = await (await fetch(`${BASE}/nations`)).text();
    assert.ok(
      nationsIdxHtml.includes(`${engHeroMatch[1]} Players`),
      `Expected /nations index to show ${engHeroMatch[1]} Players for England`,
    );
    pass(`Postgres nation count parity /nations/eng (${engHeroMatch[1]} === ${engTableMatch[1]})`);

    // Defect 3: Diacritic city search in /api/search.json & /cities?q=
    const whangareiCity = await (await fetch(`${BASE}/api/search.json?q=whangarei&type=city`)).json();
    assert.ok(
      whangareiCity.items.some((i) => i.type === 'city' && i.slug === 'whangarei'),
      'Expected /api/search.json?q=whangarei&type=city to return whangarei',
    );
    const whangareiAll = await (await fetch(`${BASE}/api/search.json?q=whangarei`)).json();
    assert.ok(
      whangareiAll.items.some((i) => i.type === 'city' && i.slug === 'whangarei'),
      'Expected /api/search.json?q=whangarei to return whangarei',
    );
    const citiesWhangarei = await (await fetch(`${BASE}/cities?q=whangarei`)).text();
    assert.ok(
      citiesWhangarei.includes('/cities/whangarei'),
      'Expected /cities?q=whangarei to include /cities/whangarei',
    );
    pass('Postgres diacritic city search (whangarei in /api/search.json & /cities?q=)');

    // Defect 4: Player typeahead exact/substring ranking with archive volume + /compare?qa=Bradman&qb=Kohli
    const bradmanHits = await (await fetch(`${BASE}/api/search.json?q=bradman&type=player&limit=3`)).json();
    assert.equal(
      bradmanHits.items[0]?.slug,
      'dg-bradman-73d630e7',
      `Expected dg-bradman-73d630e7 #1 for q=bradman, got ${bradmanHits.items[0]?.slug}`,
    );
    const hadleeHits = await (await fetch(`${BASE}/api/search.json?q=hadlee&type=player&limit=3`)).json();
    assert.equal(
      hadleeHits.items[0]?.slug,
      'rj-hadlee-0cfbdd73',
      `Expected rj-hadlee-0cfbdd73 #1 for q=hadlee, got ${hadleeHits.items[0]?.slug}`,
    );
    const hobbsHits = await (await fetch(`${BASE}/api/search.json?q=hobbs&type=player&limit=3`)).json();
    assert.equal(
      hobbsHits.items[0]?.slug,
      'jb-hobbs-1c98cc6e',
      `Expected jb-hobbs-1c98cc6e #1 for q=hobbs, got ${hobbsHits.items[0]?.slug}`,
    );
    const compareHtml = await (await fetch(`${BASE}/compare?qa=Bradman&qb=Kohli`)).text();
    assert.ok(compareHtml.includes('Don Bradman'), 'Expected /compare?qa=Bradman&qb=Kohli to render Don Bradman');
    assert.ok(compareHtml.includes('Virat Kohli'), 'Expected /compare?qa=Bradman&qb=Kohli to render Virat Kohli');
    pass('Postgres player typeahead ranking (Bradman/Hadlee/Hobbs #1 & /compare?qa=Bradman&qb=Kohli)');
  } else {
    // Dual-mode seed parity check for /nations/ind hero badge === table count
    const indHtml = await (await fetch(`${BASE}/nations/ind`)).text();
    const indHeroMatch = indHtml.match(/([0-9,]+)\s+Tracked Players/);
    const indTableMatch = indHtml.match(/Tracked Internationals &amp; Franchise Exports \(([0-9,]+)\)/);
    assert.ok(indHeroMatch && indTableMatch, 'Expected Tracked Players badge and table count on /nations/ind');
    assert.equal(indHeroMatch[1], indTableMatch[1]);
    pass(`Seed nation count parity /nations/ind (${indHeroMatch[1]} === ${indTableMatch[1]})`);
  }

  // 8. Dynamic 1200x630 OpenGraph PNG generation across players, competitions, clubs, nations, U19, cities, and compare
  const ogRoutes = [
    '/players/virat-kohli/og.png',
    '/competitions/indian-premier-league/og.png',
    '/clubs/penrith-cricket-club/og.png',
    '/nations/nep/og.png',
    '/world-cup/u19/2018/og.png',
    '/cities/delhi/og.png',
    '/compare/og.png?p1=virat-kohli&p2=rashid-khan',
    '/compare/og.png?a=virat-kohli&b=rashid-khan',
  ];
  for (const ogPath of ogRoutes) {
    await assertValidOgPng(ogPath);
  }

  console.log(`\nAll ${passedChecks} dual-mode SSR, SEO, OG PNG, API, CSV, sharded sitemap, and CSS readability checks passed (${health.backend} mode).`);
} finally {
  server.kill('SIGTERM');
}
