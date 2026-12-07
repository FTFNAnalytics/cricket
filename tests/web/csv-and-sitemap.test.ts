import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  createPlayersCsvStream,
  PLAYERS_CSV_ATTRIBUTION,
  PLAYERS_CSV_COLUMNS,
  serializePlayerCsvRow,
} from '../../src/lib/csv';
import { escapeCsvCell } from '../../src/lib/format';
import { PostgresCricketRepository, SeedCricketRepository, type QueryablePool } from '../../src/lib/repository';
import {
  buildSitemapIndexXml,
  buildUrlSetXml,
  computeSafeSitemapOffset,
  escapeXml,
  MAX_SITEMAP_OFFSET,
  parseSitemapPage,
  SITEMAP_SHARD_SIZE,
} from '../../src/lib/sitemap';
import type { PlayerCsvCursor, PlayerCsvExportRow } from '../../src/lib/types';

function makeExportRow(slug: string, totalMatches: number, fullName = slug): PlayerCsvExportRow {
  return {
    slug,
    fullName,
    nationality: 'India',
    nationalTeamCodes: ['IND'],
    gender: 'men',
    role: 'batter',
    totalStints: 2,
    fullStatsStints: 2,
    matchdayStints: 0,
    formatsPlayed: ['test', 'first_class'],
    highestTierReached: 1,
    testMatches: 10,
    testRuns: 800,
    testWickets: 0,
    odiMatches: 0,
    odiRuns: 0,
    odiWickets: 0,
    t20iMatches: 0,
    t20iRuns: 0,
    t20iWickets: 0,
    firstClassMatches: totalMatches - 10,
    firstClassRuns: 1000,
    firstClassWickets: 2,
    listAMatches: 0,
    listARuns: 0,
    listAWickets: 0,
    franchiseT20Matches: 0,
    franchiseT20Runs: 0,
    franchiseT20Wickets: 0,
    domesticT20Matches: 0,
    domesticT20Runs: 0,
    domesticT20Wickets: 0,
    totalMatches,
    totalRuns: 1800,
    totalWickets: 2,
    totalCatches: 12,
    totalStumpings: 0,
    careerFirstYear: 2010,
    careerLastYear: 2024,
    battingHand: 'Right-hand bat',
    bowlingStyle: 'Right-arm medium',
    birthDate: '1988-11-05',
    birthCity: 'Delhi, NCT',
    birthRegion: 'Delhi',
    birthCitySlug: 'delhi-nct',
    hasCareerArchive: true,
    distinctT20Leagues: 0,
    distinctT20Countries: 0,
    t20LeagueCodes: [],
    evidenceTier: 'A',
    isIndexable: true,
    isAllFormat: false,
    isDualNational: false,
    isAssociateBreakthrough: false,
    cricsheetId: 'ba607b88',
    wikidataId: 'Q213854',
    cricinfoId: '253802',
    cricbuzzId: '1413',
    cricketArchiveId: '12345',
  };
}

describe('RFC 4180 CSV serialization & streaming', () => {
  it('escapeCsvCell properly quotes commas, double-quotes, and newlines', () => {
    assert.equal(escapeCsvCell('plain'), 'plain');
    assert.equal(escapeCsvCell('Delhi, India'), '"Delhi, India"');
    assert.equal(escapeCsvCell('He said "six"'), '"He said ""six"""');
    assert.equal(escapeCsvCell('line1\nline2'), '"line1\nline2"');
    assert.equal(escapeCsvCell(null), '');
    assert.equal(escapeCsvCell(undefined), '');
    assert.equal(escapeCsvCell(42), '42');
    assert.equal(escapeCsvCell(true), 'true');
  });

  it('createPlayersCsvStream iterates multi-batch keyset cursors with zero duplicates or truncation', async () => {
    const dataset = [
      makeExportRow('alpha', 100, 'Alpha "The Bat" One'),
      makeExportRow('beta', 80, 'Beta, Two'),
      makeExportRow('gamma', 80, 'Gamma Three'),
      makeExportRow('delta', 50, 'Delta Four'),
      makeExportRow('epsilon', 10, 'Epsilon Five'),
    ];
    let calls = 0;
    const stream = createPlayersCsvStream(async (cursor: PlayerCsvCursor | null, batchSize: number) => {
      calls += 1;
      const filtered = cursor
        ? dataset.filter(
            (r) =>
              r.totalMatches < cursor.lastTotalMatches ||
              (r.totalMatches === cursor.lastTotalMatches && r.slug > cursor.lastSlug),
          )
        : dataset;
      return filtered.slice(0, batchSize);
    }, 2);

    const text = await new Response(stream).text();
    const lines = text.trimEnd().split('\n');
    assert.equal(calls, 3);
    assert.equal(lines[0], PLAYERS_CSV_ATTRIBUTION);
    assert.equal(lines[1], PLAYERS_CSV_COLUMNS.join(','));
    assert.equal(lines.length, 2 + dataset.length);
    assert.ok(lines[2].includes('"Alpha ""The Bat"" One"'));
    assert.ok(lines[3].includes('"Beta, Two"'));
    assert.equal(serializePlayerCsvRow(dataset[0]).split(',').length >= PLAYERS_CSV_COLUMNS.length, true);
  });

  it('SeedCricketRepository.fetchPlayersCsvBatch streams all indexable seed players and omits stub', async () => {
    const repo = new SeedCricketRepository();
    const stats = await repo.getSiteStats();
    const stream = createPlayersCsvStream((cursor, bs) => repo.fetchPlayersCsvBatch(cursor, bs), 15);
    const text = await new Response(stream).text();
    const dataLines = text
      .trimEnd()
      .split('\n')
      .filter((l) => l.length > 0 && !l.startsWith('#'))
      .slice(1);
    assert.equal(dataLines.length, stats.indexablePlayers);
    assert.ok(!text.includes('unverified-stub-cricketer'));
  });
});

describe('sharded sitemap XML utilities', () => {
  it('escapeXml escapes all 5 XML special characters', () => {
    assert.equal(escapeXml(`a&b<c>d"e'f`), 'a&amp;b&lt;c&gt;d&quot;e&apos;f');
  });

  it('parseSitemapPage accepts positive integers and rejects <=0/float/alpha', () => {
    assert.equal(parseSitemapPage('1'), 1);
    assert.equal(parseSitemapPage('7'), 7);
    assert.equal(parseSitemapPage('0'), null);
    assert.equal(parseSitemapPage('-1'), null);
    assert.equal(parseSitemapPage('1.5'), null);
    assert.equal(parseSitemapPage('abc'), null);
    assert.equal(parseSitemapPage(''), null);
    assert.equal(parseSitemapPage(undefined), null);
  });

  it('buildSitemapIndexXml and buildUrlSetXml produce valid escaped XML', () => {
    const idx = buildSitemapIndexXml(['https://example.com/sitemap-players-1.xml'], '2026-01-01T00:00:00Z');
    assert.ok(idx.startsWith('<?xml version="1.0" encoding="UTF-8"?>'));
    assert.ok(idx.includes('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'));
    assert.ok(idx.includes('<loc>https://example.com/sitemap-players-1.xml</loc>'));

    const urlset = buildUrlSetXml(['https://example.com/players/a&b']);
    assert.ok(urlset.includes('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'));
    assert.ok(urlset.includes('<loc>https://example.com/players/a&amp;b</loc>'));
  });

  it('SITEMAP_SHARD_SIZE matches the canonical 10,000-URL shard contract', () => {
    assert.equal(SITEMAP_SHARD_SIZE, 10000);
    assert.equal(MAX_SITEMAP_OFFSET, 2_147_483_647);
  });

  it('computeSafeSitemapOffset returns safe offsets and rejects overflow or invalid inputs', () => {
    assert.equal(computeSafeSitemapOffset(1, SITEMAP_SHARD_SIZE), 0);
    assert.equal(computeSafeSitemapOffset(4, SITEMAP_SHARD_SIZE), 30000);

    // Exact MAX_SITEMAP_OFFSET boundaries
    assert.equal(computeSafeSitemapOffset(MAX_SITEMAP_OFFSET + 1, 1), MAX_SITEMAP_OFFSET);
    assert.equal(computeSafeSitemapOffset(MAX_SITEMAP_OFFSET + 2, 1), null);
    assert.equal(computeSafeSitemapOffset(214749, SITEMAP_SHARD_SIZE), 2_147_480_000);
    assert.equal(computeSafeSitemapOffset(214750, SITEMAP_SHARD_SIZE), null);

    // PostgreSQL BIGINT overflow threshold and huge safe integers
    assert.equal(computeSafeSitemapOffset(922337203685478, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(922337203685479, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(1000000000000000, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(Number.MAX_SAFE_INTEGER, SITEMAP_SHARD_SIZE), null);

    // Invalid page values
    assert.equal(computeSafeSitemapOffset(0, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(-1, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(1.5, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(Number.NaN, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(Number.POSITIVE_INFINITY, SITEMAP_SHARD_SIZE), null);
    assert.equal(computeSafeSitemapOffset(Number.NEGATIVE_INFINITY, SITEMAP_SHARD_SIZE), null);

    // Huge or invalid pageSize values
    assert.equal(computeSafeSitemapOffset(2, MAX_SITEMAP_OFFSET + 1), null);
    assert.equal(computeSafeSitemapOffset(2, Number.MAX_SAFE_INTEGER), null);
    assert.equal(computeSafeSitemapOffset(1, 1e30), null);
    assert.equal(computeSafeSitemapOffset(1, Number.NaN), null);
    assert.equal(computeSafeSitemapOffset(1, Number.POSITIVE_INFINITY), null);
  });

  it('PostgresCricketRepository and SeedCricketRepository short-circuit overflowing sitemap pages without querying DB', async () => {
    let queryCount = 0;
    const failIfQueriedPool: QueryablePool = {
      async query() {
        queryCount += 1;
        throw new Error('DB query should not be executed for out-of-range sitemap offset');
      },
      async end() {},
    };
    const pgRepo = new PostgresCricketRepository('postgresql://unused', failIfQueriedPool);
    const seedRepo = new SeedCricketRepository();

    for (const badPage of [0, -1, 214750, 922337203685479, 1000000000000000, Number.MAX_SAFE_INTEGER]) {
      assert.deepEqual(await pgRepo.listIndexablePlayerSlugs(badPage), []);
      assert.deepEqual(await pgRepo.listTeamAndClubSitemapEntries(badPage), []);
      assert.deepEqual(await pgRepo.listCitySlugs(badPage), []);

      assert.deepEqual(await seedRepo.listIndexablePlayerSlugs(badPage), []);
      assert.deepEqual(await seedRepo.listTeamAndClubSitemapEntries(badPage), []);
      assert.deepEqual(await seedRepo.listCitySlugs(badPage), []);
    }
    assert.equal(queryCount, 0);
  });
});
