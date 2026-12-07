import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { renderCompareOgPng, renderPlayerOgPng } from '../../src/lib/og';
import { resetRepository } from '../../src/lib/db';
import { SeedCricketRepository, summarizePlayer } from '../../src/lib/repository';
import { GET as getCompareOgPng } from '../../src/pages/compare/og.png';
import type { PlayerCareerArchiveRow } from '../../src/lib/types';

function assertValidOgPng(png: Uint8Array) {
  const buf = Buffer.from(png);
  assert.ok(buf.length > 5000, `Expected PNG > 5000 bytes, got ${buf.length}`);
  assert.equal(buf.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(buf.readUInt32BE(16), 1200);
  assert.equal(buf.readUInt32BE(20), 630);
}

describe('OpenGraph PNG generation (active multi-format + archive-only legend + compare)', () => {
  const repo = new SeedCricketRepository();

  it('renderPlayerOgPng produces valid 1200x630 PNG for active multi-format player', async () => {
    const virat = await repo.getPlayerBySlug('virat-kohli');
    assert.ok(virat);
    const png = await renderPlayerOgPng(virat.player, virat.summary, 'thelongroadcricket.com', []);
    assertValidOgPng(png);
  });

  it('renderPlayerOgPng produces valid 1200x630 PNG for archive-only legend (0 stints, Career Archive rows)', async () => {
    const stub = await repo.getPlayerBySlug('unverified-stub-cricketer');
    assert.ok(stub);
    const legendPlayer = {
      ...stub.player,
      slug: 'dg-bradman-73d630e7',
      fullName: 'Don Bradman',
      nationality: 'Australia',
      nationalTeamCodes: ['AUS'],
      role: 'batter' as const,
      stints: [],
    };
    const archive: PlayerCareerArchiveRow[] = [
      {
        format: 'test',
        matches: 52,
        runs: 6996,
        battingAvg: 99.94,
        hundreds: 29,
        fifties: 13,
        sourceId: 'wikipedia',
        asOfDate: '1948-08-18',
        coverageStatus: 'career_summary',
      },
      {
        format: 'first_class',
        matches: 234,
        runs: 28067,
        battingAvg: 95.14,
        hundreds: 117,
        fifties: 69,
        sourceId: 'wikipedia',
        coverageStatus: 'career_summary',
      },
    ];
    const summary = summarizePlayer(legendPlayer, archive);
    const png = await renderPlayerOgPng(legendPlayer, summary, 'thelongroadcricket.com', archive);
    assertValidOgPng(png);
  });

  it('renderCompareOgPng produces valid 1200x630 PNG using all-7-format totals', async () => {
    const [left, right] = await Promise.all([
      repo.getPlayerBySlug('virat-kohli'),
      repo.getPlayerBySlug('rashid-khan'),
    ]);
    assert.ok(left && right);
    const png = await renderCompareOgPng(left, right, 'thelongroadcricket.com');
    assertValidOgPng(png);
  });

  it('GET /compare/og.png trims whitespace on a/b/p1/p2 query params to match /compare.astro (F-CHAL1-02)', async () => {
    const prevDbUrl = process.env.DATABASE_URL;
    const prevSiteUrl = process.env.SITE_URL;
    process.env.DATABASE_URL = '';
    process.env.SITE_URL = 'https://thelongroadcricket.com';
    resetRepository();
    try {
      const site = new URL('https://thelongroadcricket.com');

      const paddedAB = await getCompareOgPng({
        url: new URL('https://thelongroadcricket.com/compare/og.png?a=%20virat-kohli%20&b=%20rashid-khan%20'),
        site,
      } as any);
      assert.equal(paddedAB.status, 200);
      assert.equal(paddedAB.headers.get('Content-Type'), 'image/png');
      assertValidOgPng(new Uint8Array(await paddedAB.arrayBuffer()));

      const paddedLegacy = await getCompareOgPng({
        url: new URL('https://thelongroadcricket.com/compare/og.png?p1=%20ellyse-perry%20&p2=%20smriti-mandhana%20'),
        site,
      } as any);
      assert.equal(paddedLegacy.status, 200);
      assertValidOgPng(new Uint8Array(await paddedLegacy.arrayBuffer()));

      const whitespaceOnly = await getCompareOgPng({
        url: new URL('https://thelongroadcricket.com/compare/og.png?a=%20%20&b=%20%20'),
        site,
      } as any);
      assert.equal(whitespaceOnly.status, 200);
      assertValidOgPng(new Uint8Array(await whitespaceOnly.arrayBuffer()));

      const unknownSlug = await getCompareOgPng({
        url: new URL('https://thelongroadcricket.com/compare/og.png?a=nonexistent-slug&b=rashid-khan'),
        site,
      } as any);
      assert.equal(unknownSlug.status, 404);

      const nulSlug = await getCompareOgPng({
        url: new URL('https://thelongroadcricket.com/compare/og.png?a=virat-kohli%00&b=rashid-khan'),
        site,
      } as any);
      assert.equal(nulSlug.status, 404);
    } finally {
      if (prevDbUrl === undefined) delete process.env.DATABASE_URL;
      else process.env.DATABASE_URL = prevDbUrl;
      if (prevSiteUrl === undefined) delete process.env.SITE_URL;
      else process.env.SITE_URL = prevSiteUrl;
      resetRepository();
    }
  });
});
