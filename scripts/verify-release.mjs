import { spawn } from 'node:child_process';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const PORT = 4630;
const BASE = `http://127.0.0.1:${PORT}`;
const SITE_URL = (process.env.SITE_URL || process.env.PUBLIC_SITE_URL || 'https://thelongroadcricket.com').replace(/\/$/, '');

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
  console.log('PASS CSS >= 12px typography floor, 16px search inputs, and 375px mobile table audit');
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

try {
  await waitForServer();

  const htmlChecks = [
    {
      path: '/',
      mustInclude: ['The Long Road: Cricket', `${SITE_URL}/`, 'application/ld+json', 'aria-expanded="false"', 'Cricsheet.org'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/healthz',
      mustInclude: ['"ok":true', 'the-long-road-cricket'],
      mustNotInclude: [],
    },
    {
      path: '/players/virat-kohli',
      mustInclude: ['Virat Kohli', 'All-Format International', 'BreadcrumbList', 'ba607b88', '/players/virat-kohli/og.png', 'Career Progression Ladder', 'Career Trajectory', 'Connected Cricketers'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/players/ellyse-perry',
      mustInclude: ['Ellyse Perry', 'Women’s Cricket', 'WPL', 'WBBL', 'Women’s Hub'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/players/rashid-khan',
      mustInclude: ['Rashid Khan', 'T20 Globetrotter', 'Associate Breakthrough'],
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
      mustInclude: ['Global Cricket Schools &amp; Universities', 'ItemList'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/honors',
      mustInclude: ['Honors &amp; Champions Archive', 'ICC World Cup Champions', 'Wisden Cricketers of the Year'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/honors/world-cup-winners',
      mustInclude: ['ICC World Cup Champions', 'BreadcrumbList'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/competitions/indian-premier-league',
      mustInclude: ['Indian Premier League (IPL)', 'SportsOrganization', 'Full Stats', '/competitions/indian-premier-league/og.png'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/teams/mumbai-indians',
      mustInclude: ['Mumbai Indians', 'SportsTeam', 'Year-by-Year Squads'],
      mustNotInclude: ['noindex'],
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
      mustInclude: ['The Global T20 Franchise Passport', 'Rashid Khan', 'Nicholas Pooran', 'Marizanne Kapp'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/multi-format',
      mustInclude: ['Multi-Format &amp; Dual-Nationals Hub', 'Eoin Morgan', 'Tim David', 'Roelof van der Merwe'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/associates',
      mustInclude: ['Associate Nations Breakthrough Hub', 'Sandeep Lamichhane', 'Saurabh Netravalkar', 'Ali Khan'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/feeder-rankings',
      mustInclude: ['Global Cricket Feeder Rankings', 'St Stithians College'],
      mustNotInclude: ['noindex'],
    },
    {
      path: '/compare?p1=virat-kohli&p2=rashid-khan',
      mustInclude: ['Virat Kohli', 'Rashid Khan', 'Head-to-Head Multi-Format Visual Split', 'Pathway Connections', 'noindex,follow'],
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
      path: '/cities',
      mustInclude: ['Birthplace Talent Factories', 'CollectionPage'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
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
      mustInclude: ['Wicketkeeper-Batters', 'role = wicketkeeper'],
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
      mustInclude: ['Data Coverage &amp; Ingestion Ledger', 'Full Stats Seasons', 'coverage_status'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/players?format=all_format&gender=women',
      mustInclude: ['Verified Cricketers Directory', 'Ellyse Perry', 'noindex,follow'],
      mustNotInclude: [],
    },
    {
      path: '/data-sources',
      mustInclude: ['Cricsheet.org', 'CC-BY 4.0', 'Wikidata'],
      mustNotInclude: ['<meta name="robots" content="noindex'],
    },
    {
      path: '/methodology',
      mustInclude: ['coverage_status', 'entity_resolution_queue'],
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
      mustInclude: ['sitemap-players-1.xml', 'sitemap-leagues.xml', 'sitemap-clubs.xml'],
      mustNotInclude: [],
    },
    {
      path: '/sitemap-players-1.xml',
      mustInclude: ['virat-kohli', 'ellyse-perry', 'rashid-khan'],
      mustNotInclude: ['unverified-stub-cricketer'],
    },
    {
      path: '/exports/players.csv',
      mustInclude: ['Cricsheet.org (CC-BY 4.0)', 'virat-kohli', 'ellyse-perry'],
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
    console.log(`PASS ${check.path}`);
  }

  // Verify dynamic 1200x630 OpenGraph PNG generation across players, competitions, clubs, nations, U19, cities, and compare
  const ogRoutes = [
    '/players/virat-kohli/og.png',
    '/competitions/indian-premier-league/og.png',
    '/clubs/penrith-cricket-club/og.png',
    '/nations/nep/og.png',
    '/world-cup/u19/2018/og.png',
    '/cities/delhi/og.png',
    '/compare/og.png?p1=virat-kohli&p2=rashid-khan',
  ];

  for (const ogPath of ogRoutes) {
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
    console.log(`PASS ${ogPath} (${width}x${height}, ${ogBuf.length} bytes)`);
  }

  console.log(`\nAll ${htmlChecks.length + ogRoutes.length + 1} SSR, SEO, OG PNG, API, CSV, and CSS readability checks passed.`);
} finally {
  server.kill('SIGTERM');
}
