import assert from 'node:assert/strict';

/**
 * Live HTTPS production verification gate for The Long Road: Cricket.
 * Usage:
 *   SITE_URL=https://thelongroadcricket.com node scripts/verify-live.mjs
 */
const SITE_URL = (process.env.SITE_URL || process.argv[2] || 'https://thelongroadcricket.com').replace(/\/$/, '');

async function fetchText(path) {
  const res = await fetch(`${SITE_URL}${path}`, { redirect: 'follow' });
  const text = await res.text();
  return { res, text };
}

console.log(`==> Verifying live HTTPS production deployment at ${SITE_URL}`);

// 1. Verify HTTPS, HSTS, security headers, and Nginx microcache HIT on second request
const home1 = await fetchText('/');
assert.equal(home1.res.status, 200, `Expected 200 on /, got ${home1.res.status}`);
assert.ok(home1.text.includes('The Long Road: Cricket'), 'Homepage missing title');
assert.ok(home1.text.includes('Cricsheet.org'), 'Homepage missing Cricsheet CC-BY attribution');

const hsts = home1.res.headers.get('strict-transport-security') || '';
assert.ok(hsts.includes('max-age='), `Expected HSTS header, got "${hsts}"`);
console.log(`PASS / (200 OK, HSTS="${hsts}")`);

const home2 = await fetchText('/');
const cacheStatus = home2.res.headers.get('x-cache-status') || 'NONE';
console.log(`INFO Second request X-Cache-Status: ${cacheStatus}`);
if (process.env.REQUIRE_CACHE_HIT === '1') {
  assert.equal(cacheStatus, 'HIT', `Expected Nginx microcache HIT on repeat request, got ${cacheStatus}`);
}

// 2. Core + M1–M6 routes, SEO, JSON-LD, Cricsheet attribution, API, and sharded sitemaps
const routes = [
  ['/healthz', ['"ok":true', 'the-long-road-cricket']],
  ['/players/virat-kohli', ['Virat Kohli', 'BreadcrumbList', '/players/virat-kohli/og.png', 'Career Trajectory']],
  ['/players/ellyse-perry', ['Ellyse Perry', 'WPL']],
  ['/players/rashid-khan', ['Rashid Khan', 'T20 Globetrotter']],
  ['/leaderboards', ['All-Time &amp; Format Leaderboards']],
  ['/cities', ['Birthplace Talent Factories']],
  ['/cities/delhi', ['Delhi', 'Virat Kohli']],
  ['/roles', ['Batting &amp; Bowling Archetype Hubs']],
  ['/womens-cricket', ['Women’s Cricket Pathways Hub']],
  ['/schools', ['Global Cricket Schools']],
  ['/honors', ['Honors &amp; Champions Archive']],
  ['/competitions/indian-premier-league/2024', ['Indian Premier League (IPL)']],
  ['/globetrotters', ['The Global T20 Franchise Passport']],
  ['/associates', ['Associate Nations Breakthrough Hub']],
  ['/multi-format', ['Multi-Format']],
  ['/glossary', ['DefinedTermSet', 'First-Class vs. List A']],
  ['/data-sources', ['Cricsheet.org', 'CC-BY 4.0']],
  ['/api/search.json?q=kohli', ['Virat Kohli', '/players/virat-kohli']],
  ['/robots.txt', ['Sitemap:', `${SITE_URL}/sitemap-index.xml`]],
  ['/sitemap-index.xml', ['sitemap-players-1.xml', 'sitemap-leagues.xml', 'sitemap-clubs-1.xml', 'sitemap-cities-1.xml']],
  ['/sitemap-players-1.xml', ['virat-kohli']],
  ['/exports/players.csv', ['Cricsheet.org (CC-BY 4.0)', 'virat-kohli']],
];

for (const [path, needles] of routes) {
  const { res, text } = await fetchText(path);
  assert.equal(res.status, 200, `Expected 200 for ${path}, got ${res.status}`);
  for (const needle of needles) {
    assert.ok(text.includes(needle), `Expected ${path} to include "${needle}"`);
  }
  console.log(`PASS ${path}`);
}

// 3. Verify live dynamic 1200x630 OpenGraph PNGs
for (const ogPath of ['/players/virat-kohli/og.png', '/competitions/indian-premier-league/og.png', '/cities/delhi/og.png']) {
  const ogRes = await fetch(`${SITE_URL}${ogPath}`);
  assert.equal(ogRes.status, 200, `Expected 200 for ${ogPath}, got ${ogRes.status}`);
  assert.equal(ogRes.headers.get('content-type'), 'image/png', `Expected image/png content-type for ${ogPath}`);
  const ogBuf = Buffer.from(await ogRes.arrayBuffer());
  assert.equal(ogBuf.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', `Invalid PNG header for ${ogPath}`);
  assert.equal(ogBuf.readUInt32BE(16), 1200, `Expected OG width 1200 for ${ogPath}`);
  assert.equal(ogBuf.readUInt32BE(20), 630, `Expected OG height 630 for ${ogPath}`);
  console.log(`PASS ${ogPath} (1200x630, ${ogBuf.length} bytes)`);
}

console.log('\nLive production verification passed.');
