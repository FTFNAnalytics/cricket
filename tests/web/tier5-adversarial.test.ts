import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  containsControlChars,
  PostgresCricketRepository,
  SeedCricketRepository,
  type QueryablePool,
} from '../../src/lib/repository';
import { SEED_PATHWAY_TEMPLATES } from '../../src/lib/seed-data';
import { serializeJsonLd } from '../../src/lib/seo';
import { parseSitemapPage } from '../../src/lib/sitemap';
import { hasAdvancedDetails } from '../../src/lib/format';
import { renderCompareOgPng } from '../../src/lib/og';
import type { PlayerCareerArchiveRow, PlayerCareerSummary, PlayerRecord } from '../../src/lib/types';

class RecordingPool implements QueryablePool {
  readonly calls: Array<{ text: string; values?: unknown[] }> = [];
  private readonly responder: (text: string, values?: unknown[]) => Record<string, any>[];

  constructor(responder: (text: string, values?: unknown[]) => Record<string, any>[] = () => []) {
    this.responder = responder;
  }

  async query(
    text: string | { text: string; values?: unknown[] },
    values?: unknown[],
  ): Promise<{ rows: Record<string, any>[] }> {
    const sql = typeof text === 'string' ? text : text.text;
    const vals = typeof text === 'string' ? values : text.values;
    this.calls.push({ text: sql, values: vals });
    return { rows: this.responder(sql, vals) };
  }

  async end(): Promise<void> {}
}

class ErrorPool implements QueryablePool {
  async query(): Promise<{ rows: Record<string, any>[] }> {
    throw new Error('unexpected_sql_execution');
  }
  async end(): Promise<void> {}
}

describe('Tier 5 White-Box Adversarial Regression Suite (T5-WEB-01..T5-WEB-14)', () => {
  const seedRepo = new SeedCricketRepository();
  const errorRepo = new PostgresCricketRepository('postgresql://unused', new ErrorPool());

  it('T5-WEB-01: SEED_PATHWAY_TEMPLATES maps national-a-tours-to-test to national-a-tours with zero legacy broken slug references', () => {
    const natA = SEED_PATHWAY_TEMPLATES.find((t) => t.slug === 'national-a-tours-to-test');
    assert.ok(natA, 'Expected national-a-tours-to-test template');
    assert.equal(natA.fromSlug, 'national-a-tours');
    assert.equal(natA.fromName, "National 'A' Tours");
    assert.ok(
      !SEED_PATHWAY_TEMPLATES.some(
        (t) =>
          t.fromSlug === 'first-class-a-team-and-tour-matches' ||
          t.toSlug === 'first-class-a-team-and-tour-matches',
      ),
      'No pathway template may reference obsolete slug first-class-a-team-and-tour-matches',
    );
  });

  it('T5-WEB-02: listSchoolsDirectory Postgres LATERAL uses 3-way UNION (player_seasons ∪ origin_club_id ∪ origin_school_id) & Seed parity', async () => {
    const pool = new RecordingPool((sql) => {
      if (sql.includes('SELECT COUNT(*)::int AS cnt')) return [{ cnt: 1 }];
      if (sql.includes('SELECT DISTINCT country')) return [{ country: 'United Kingdom' }];
      if (sql.includes('WITH page_schools AS')) {
        return [
          {
            team_id: '00000000-0000-0000-0000-000000000001',
            team_slug: 'oxford-university-cricket-club',
            team_name: 'Oxford University Cricket Club',
            team_type: 'university',
            country: 'United Kingdom',
            total_alumni: 1074,
            international_graduates: 6,
            test_graduates: 1,
            franchise_graduates: 0,
            notable_alumni: [{ slug: 'p-example-12345678', fullName: 'Example Oxonian' }],
          },
        ];
      }
      return [];
    });
    const pgRepo = new PostgresCricketRepository('postgresql://unused', pool);
    const res = await pgRepo.listSchoolsDirectory({ page: 1, pageSize: 50 });
    assert.equal(res.schools.items.length, 1);
    assert.equal(res.schools.items[0].notableAlumni.length, 1);

    const lateralCall = pool.calls.find((c) => c.text.includes('WITH page_schools AS'));
    assert.ok(lateralCall, 'Expected page_schools query');
    assert.ok(lateralCall.text.includes('player_seasons ps_in'), 'Must include player_seasons UNION branch');
    assert.ok(lateralCall.text.includes('origin_club_id = ps.team_id'), 'Must include origin_club_id UNION branch');
    assert.ok(lateralCall.text.includes('origin_school_id = ps.team_id'), 'Must include origin_school_id UNION branch');

    const seedRes = await seedRepo.listSchoolsDirectory({ page: 1, pageSize: 50 });
    assert.ok(seedRes.schools.items.length > 0);
  });

  it('T5-WEB-03: serializeJsonLd escapes script-breakout payloads and round-trips cleanly; JsonLd.astro uses serializeJsonLd', () => {
    const payload = {
      '@context': 'https://schema.org',
      name: '</script><script>alert(1)</script><!-- & \u2028 \u2029',
      nested: { bio: '<img src=x onerror=alert(1)>' },
    };
    const serialized = serializeJsonLd(payload);
    assert.ok(!serialized.includes('<'), 'Serialized JSON-LD must not contain raw <');
    assert.ok(!serialized.includes('>'), 'Serialized JSON-LD must not contain raw >');
    assert.ok(!serialized.includes('&'), 'Serialized JSON-LD must not contain raw &');
    assert.ok(!serialized.includes('\u2028'), 'Serialized JSON-LD must escape U+2028');
    assert.ok(!serialized.includes('\u2029'), 'Serialized JSON-LD must escape U+2029');
    assert.deepEqual(JSON.parse(serialized), payload);

    const componentSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/components/JsonLd.astro'),
      'utf-8',
    );
    assert.ok(componentSrc.includes('serializeJsonLd'), 'JsonLd.astro must invoke serializeJsonLd');
    assert.ok(!componentSrc.includes('JSON.stringify('), 'JsonLd.astro must not call raw JSON.stringify');
  });

  it('T5-WEB-04: containsControlChars blocks [\\x00-\\x1f\\x7f] with 0 SQL queries while preserving Unicode diacritics, and parseSitemapPage rejects surrounding whitespace', async () => {
    assert.equal(containsControlChars('mumbai'), false);
    assert.equal(containsControlChars('whangārei'), false);
    assert.equal(containsControlChars('malmö'), false);
    for (const bad of ['mumbai\x00', 'mumbai\x01', 'mumbai\t', 'mumbai\n', 'mumbai\x1f', 'mumbai\x7f', '\tind\n']) {
      assert.equal(containsControlChars(bad), true, `Expected control char detected in ${JSON.stringify(bad)}`);
      assert.equal(await errorRepo.getCityBySlug(bad), null, 'Postgres getCityBySlug must 0-query short-circuit');
      assert.equal(await errorRepo.getNationByCode(bad), null, 'Postgres getNationByCode must 0-query short-circuit');
      assert.equal(await seedRepo.getCityBySlug(bad), null, 'Seed getCityBySlug must reject control chars');
      assert.equal(await seedRepo.getNationByCode(bad), null, 'Seed getNationByCode must reject control chars');
    }

    // Diacritics remain valid
    const delhiSeed = await seedRepo.getCityBySlug('delhi');
    assert.ok(delhiSeed !== null);

    // parseSitemapPage rejects whitespace & control chars without trimming
    assert.equal(parseSitemapPage('1'), 1);
    assert.equal(parseSitemapPage('12'), 12);
    assert.equal(parseSitemapPage(' 1 '), null);
    assert.equal(parseSitemapPage('\t1\n'), null);
    assert.equal(parseSitemapPage('0'), null);
    assert.equal(parseSitemapPage('01'), null);
    assert.equal(parseSitemapPage('1 '), null);
  });

  it('T5-WEB-05: getLeaderboard enforces > 0 volume predicates in both Postgres paths (fast MV + dynamic) and Seed mode', async () => {
    for (const metric of ['runs', 'wickets', 'matches', 'dismissals'] as const) {
      const fastPool = new RecordingPool(() => []);
      const fastRepo = new PostgresCricketRepository('postgresql://unused', fastPool);
      await fastRepo.getLeaderboard({ format: 'first_class', metric, era: 'all' });
      const fastSql = fastPool.calls.find((c) => c.text.includes('FROM mv_player_format_career'))?.text ?? '';
      const expectedFast =
        metric === 'dismissals' ? '(pfc.catches + pfc.stumpings) > 0' : `pfc.${metric} > 0`;
      assert.ok(fastSql.includes(expectedFast), `Fast MV leaderboard for ${metric} must include ${expectedFast}`);

      const dynPool = new RecordingPool(() => []);
      const dynRepo = new PostgresCricketRepository('postgresql://unused', dynPool);
      await dynRepo.getLeaderboard({ format: 'all', metric, era: '2020s' });
      const dynSql = dynPool.calls.find((c) => c.text.includes('WITH base AS'))?.text ?? '';
      assert.ok(
        dynSql.includes(`WHERE total_${metric} > 0`),
        `Dynamic leaderboard for ${metric} must include WHERE total_${metric} > 0`,
      );

      const seedEntries = await seedRepo.getLeaderboard({ format: 'test', metric });
      for (const e of seedEntries) {
        const val =
          metric === 'runs'
            ? e.runs
            : metric === 'wickets'
              ? e.wickets
              : metric === 'matches'
                ? e.matches
                : e.dismissals;
        assert.ok(val > 0, `Seed leaderboard ${metric} must not return zero-value player ${e.slug}`);
      }
    }
  });

  it('T5-WEB-06: Postgres fetchPlayersCsvBatch uses ARRAY_AGG(ORDER BY created_at ASC, external_id ASC)[1] and Seed CSV cursor uses code-unit ordering with zero dropped rows', async () => {
    const pool = new RecordingPool(() => []);
    const pgRepo = new PostgresCricketRepository('postgresql://unused', pool);
    await pgRepo.fetchPlayersCsvBatch(null, 50);
    const sql = pool.calls[0]?.text ?? '';
    assert.ok(
      sql.includes("(ARRAY_AGG(external_id ORDER BY created_at ASC, external_id ASC) FILTER (WHERE source_id = 'cricinfo_key'))[1]"),
      'fetchPlayersCsvBatch must use ARRAY_AGG ORDER BY created_at ASC, external_id ASC for cricinfo_key parity',
    );
    assert.ok(!sql.includes('MAX(external_id)'), 'fetchPlayersCsvBatch must not use MAX(external_id)');

    // Seed batchSize=1 full pagination cursor walk: exact set equality & zero dropped rows
    const stats = await seedRepo.getSiteStats();
    const collected: string[] = [];
    let cursor: { lastTotalMatches: number; lastSlug: string } | null = null;
    for (let guard = 0; guard < 200; guard += 1) {
      const batch = await seedRepo.fetchPlayersCsvBatch(cursor, 1);
      if (batch.length === 0) break;
      collected.push(batch[0].slug);
      cursor = { lastTotalMatches: batch[0].totalMatches, lastSlug: batch[0].slug };
    }
    assert.equal(collected.length, stats.indexablePlayers, 'Seed CSV cursor pagination must yield every indexable player');
    assert.equal(new Set(collected).size, stats.indexablePlayers, 'Seed CSV cursor pagination must not emit duplicates');
  });

  it('T5-WEB-07: Postgres getCompetitionSeason does not artificially truncate at LIMIT 600', async () => {
    const pool = new RecordingPool((sql) => {
      if (sql.includes('FROM competitions') && sql.includes('WHERE slug = $1')) {
        return [{ id: 'c1', slug: 'icc-t20-international', name: 'T20I', format: 't20i', gender: 'men', tier_level: 1, country: 'Global', governing_body: 'ICC' }];
      }
      if (sql.includes('FROM competition_seasons') && sql.includes('WHERE competition_id = $1')) {
        return [{ season_label: '2026', season_start_year: 2026, coverage_status: 'full_stats', matches_tracked: 250, players_tracked: 1416, source_id: 'cricsheet' }];
      }
      return [];
    });
    const pgRepo = new PostgresCricketRepository('postgresql://unused', pool);
    await pgRepo.getCompetitionSeason('icc-t20-international', '2026');
    const seasonCall = pool.calls.find((c) => c.text.includes('WHERE c.slug = $1 AND ps.season_label = $2'));
    assert.ok(seasonCall, 'Expected competition season player query');
    assert.ok(!/LIMIT\s+600\b/i.test(seasonCall.text), 'getCompetitionSeason must not clamp to LIMIT 600');
  });

  it('T5-WEB-10: Postgres listPlayersFiltered({ q }) includes person_aliases EXISTS recall and preserves 0-query NUL guard', async () => {
    const pool = new RecordingPool(() => [{ cnt: 0 }]);
    const pgRepo = new PostgresCricketRepository('postgresql://unused', pool);
    await pgRepo.listPlayersFiltered({ q: 'MS Dhoni' });
    const countCall = pool.calls[0];
    assert.ok(countCall, 'Expected count query');
    assert.ok(
      countCall.text.includes('FROM person_aliases pa WHERE pa.person_id = mv_player_career_summary.person_id'),
      'listPlayersFiltered({ q }) must search person_aliases',
    );
    assert.ok(countCall.text.includes("ESCAPE '\\'"), 'person_aliases ILIKE must specify ESCAPE');

    // NUL byte still short-circuits with 0 SQL queries
    const nulRes = await errorRepo.listPlayersFiltered({ q: 'MS\0Dhoni' });
    assert.equal(nulRes.total, 0);
  });

  it('T5-WEB-11: Postgres getGlobetrotters routes minLeagues >= 3 to mv_t20_globetrotters and minLeagues < 3 to mv_player_career_summary', async () => {
    const pool3 = new RecordingPool(() => [{ cnt: 0 }]);
    const repo3 = new PostgresCricketRepository('postgresql://unused', pool3);
    await repo3.getGlobetrotters({ minLeagues: 3 });
    assert.ok(pool3.calls[0].text.includes('FROM mv_t20_globetrotters'), 'minLeagues=3 must use mv_t20_globetrotters');

    for (const minL of [1, 2]) {
      const poolLow = new RecordingPool(() => [{ cnt: 0 }]);
      const repoLow = new PostgresCricketRepository('postgresql://unused', poolLow);
      await repoLow.getGlobetrotters({ minLeagues: minL });
      const sql = poolLow.calls[0].text;
      assert.ok(sql.includes('FROM mv_player_career_summary pcs'), `minLeagues=${minL} must query mv_player_career_summary`);
      assert.ok(sql.includes('pcs.is_indexable = TRUE'), `minLeagues=${minL} must filter is_indexable = TRUE`);
      assert.ok(sql.includes('pcs.distinct_t20_leagues >= $1'), `minLeagues=${minL} must filter distinct_t20_leagues >= $1`);
    }
  });

  it('T5-WEB-12: hasAdvancedDetails detects 0-ball diamond ducks, 0-ball not-outs, wides, and noballs', () => {
    assert.equal(hasAdvancedDetails(undefined), false);
    assert.equal(hasAdvancedDetails({}), false);
    assert.equal(hasAdvancedDetails({ balls_faced: 0, not_outs: 0, ducks: 0, fours: 0, sixes: 0 }), false);
    assert.equal(hasAdvancedDetails({ balls_faced: 0, ducks: 1 }), true);
    assert.equal(hasAdvancedDetails({ balls_faced: 0, not_outs: 1 }), true);
    assert.equal(hasAdvancedDetails({ balls_bowled: 0, wides: 2 }), true);
    assert.equal(hasAdvancedDetails({ balls_bowled: 0, noballs: 1 }), true);
  });

  it('T5-WEB-13: Postgres getMultiFormatAndDualNationals enforces pcs.is_indexable = TRUE and getArchetypeBySlug preserves unfiltered topExamples on out-of-range page', async () => {
    const mfPool = new RecordingPool(() => [{ cnt: 0 }]);
    const mfRepo = new PostgresCricketRepository('postgresql://unused', mfPool);
    await mfRepo.getMultiFormatAndDualNationals({ gender: 'all' });
    assert.equal(mfPool.calls.length, 2);
    for (const call of mfPool.calls) {
      assert.ok(call.text.includes('pcs.is_indexable = TRUE'), 'getMultiFormatAndDualNationals must include pcs.is_indexable = TRUE');
    }

    const archPool = new RecordingPool((sql) => {
      if (sql.includes('COUNT(*)::int AS cnt')) return [{ cnt: 100, women_cnt: 20 }];
      if (sql.includes('SELECT pcs.slug, pcs.full_name')) {
        return [{ slug: 'virat-kohli', full_name: 'Virat Kohli' }];
      }
      return [];
    });
    const archRepo = new PostgresCricketRepository('postgresql://unused', archPool);
    const detail = await archRepo.getArchetypeBySlug('all-rounders', { page: 999999, pageSize: 50 });
    assert.ok(detail);
    assert.deepEqual(detail.players.items, []);
    assert.equal(detail.archetype.topExamples.length, 1);
    assert.equal(detail.archetype.topExamples[0].slug, 'virat-kohli');
  });

  it('T5-WEB-14: renderCompareOgPng handles archive-only legends cleanly (1200x630 valid PNG) without crashing on empty or populated careerArchive', async () => {
    const virat = await seedRepo.getPlayerBySlug('virat-kohli');
    assert.ok(virat);

    const bradmanPlayer: PlayerRecord = {
      id: 'bradman-1',
      slug: 'dg-bradman-73d630e7',
      fullName: 'Don Bradman',
      normalizedName: 'don bradman',
      nationality: 'Australia',
      nationalTeamCodes: ['AUS'],
      gender: 'men',
      role: 'batter',
      isAllFormat: false,
      pathwaySummary: 'Australian Test legend with verified career archive.',
      externalIds: { wikidataId: 'Q313591' },
      stints: [],
      honors: [],
    };
    const bradmanSummary: PlayerCareerSummary = {
      slug: bradmanPlayer.slug,
      fullName: bradmanPlayer.fullName,
      nationality: 'Australia',
      nationalTeamCodes: ['AUS'],
      gender: 'men',
      role: 'batter',
      isAllFormat: false,
      isDualNational: false,
      isAssociateBreakthrough: false,
      highestTierReached: 1,
      formatsPlayed: [],
      testMatches: 0,
      testRuns: 0,
      testWickets: 0,
      odiMatches: 0,
      odiRuns: 0,
      odiWickets: 0,
      t20iMatches: 0,
      t20iRuns: 0,
      t20iWickets: 0,
      firstClassMatches: 0,
      firstClassRuns: 0,
      firstClassWickets: 0,
      listAMatches: 0,
      listARuns: 0,
      listAWickets: 0,
      franchiseT20Matches: 0,
      franchiseT20Runs: 0,
      franchiseT20Wickets: 0,
      domesticT20Matches: 0,
      domesticT20Runs: 0,
      domesticT20Wickets: 0,
      totalMatches: 0,
      totalRuns: 0,
      totalWickets: 0,
      totalCatches: 0,
      totalStumpings: 0,
      distinctT20Leagues: 0,
      distinctT20Countries: 0,
      t20LeagueCodes: [],
      totalStints: 0,
      fullStatsStints: 0,
      matchdayStints: 0,
      evidenceTier: 'C',
      isIndexable: true,
      hasCareerArchive: true,
    };
    const bradmanArchive: PlayerCareerArchiveRow[] = [
      { format: 'test', matches: 52, runs: 6996, battingAvg: 99.94, wickets: 2, sourceId: 'wikipedia', coverageStatus: 'career_summary' },
      { format: 'first_class', matches: 234, runs: 28067, battingAvg: 95.14, wickets: 36, sourceId: 'wikipedia', coverageStatus: 'career_summary' },
    ];

    const pngWithArchive = await renderCompareOgPng(
      { player: bradmanPlayer, summary: bradmanSummary, careerArchive: bradmanArchive },
      virat,
    );
    const buf1 = Buffer.from(pngWithArchive);
    assert.ok(buf1.length > 5000);
    assert.equal(buf1.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
    assert.equal(buf1.readUInt32BE(16), 1200);
    assert.equal(buf1.readUInt32BE(20), 630);

    // Also works when careerArchive is empty / omitted (backwards-compatible)
    const pngWithoutArchive = await renderCompareOgPng(
      { player: bradmanPlayer, summary: bradmanSummary, careerArchive: [] },
      { player: virat.player, summary: virat.summary },
    );
    const buf2 = Buffer.from(pngWithoutArchive);
    assert.equal(buf2.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
    assert.equal(buf2.readUInt32BE(16), 1200);
    assert.equal(buf2.readUInt32BE(20), 630);
    // Ensure archive card differs from 0-stat card (renders real Bradman Test archive data!)
    assert.notDeepEqual(buf1, buf2, 'Archive-only legend compare OG card should render archive stats rather than all zeros');
  });
});
