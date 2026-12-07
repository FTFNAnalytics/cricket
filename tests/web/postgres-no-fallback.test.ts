import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  containsNullByte,
  FORMAT_MATCH_COLUMN,
  getFormatMatchColumn,
  hasSearchSyntaxMetachars,
  parseU19YearParam,
  PostgresCricketRepository,
  resolveNationFilter,
  shouldUseFuzzyNameMatch,
  type QueryablePool,
} from '../../src/lib/repository';
import { CANONICAL_FORMAT_ORDER } from '../../src/lib/format';

class EmptyPool implements QueryablePool {
  async query(): Promise<{ rows: Record<string, any>[] }> {
    return { rows: [] };
  }
  async end(): Promise<void> {}
}

class ErrorPool implements QueryablePool {
  async query(): Promise<{ rows: Record<string, any>[] }> {
    throw new Error('simulated_db_connection_failure');
  }
  async end(): Promise<void> {}
}

describe('PostgresCricketRepository zero silent pilot-seed fallback invariant', () => {
  const emptyRepo = new PostgresCricketRepository('postgresql://unused', new EmptyPool());
  const errorRepo = new PostgresCricketRepository('postgresql://unused', new ErrorPool());

  it('static guard: PostgresCricketRepository source code contains zero references to this.fallback', () => {
    const repoPath = path.resolve(process.cwd(), 'src/lib/repository.ts');
    const source = fs.readFileSync(repoPath, 'utf-8');
    const pgStart = source.indexOf('export class PostgresCricketRepository');
    assert.ok(pgStart > 0, 'Expected PostgresCricketRepository class in repository.ts');
    const pgSlice = source.slice(pgStart);
    assert.ok(!pgSlice.includes('this.fallback'), 'PostgresCricketRepository must never reference this.fallback');
    assert.ok(!pgSlice.includes('SeedCricketRepository'), 'PostgresCricketRepository must never reference SeedCricketRepository');
    assert.ok(!pgSlice.includes('SEED_PLAYERS'), 'PostgresCricketRepository must never reference SEED_PLAYERS');
    assert.ok(!pgSlice.includes('SEED_COMPETITIONS'), 'PostgresCricketRepository must never reference SEED_COMPETITIONS');
    assert.ok(!pgSlice.includes('SEED_TEAMS'), 'PostgresCricketRepository must never reference SEED_TEAMS');
    assert.ok(!pgSlice.includes('SEED_NATIONS'), 'PostgresCricketRepository must never reference SEED_NATIONS');
  });

  it('returns null (never seed Virat Kohli / IPL / MI / IND / Delhi) when DB returns 0 rows', async () => {
    assert.equal(await emptyRepo.getPlayerBySlug('virat-kohli'), null);
    assert.equal(await emptyRepo.getCompetitionBySlug('indian-premier-league'), null);
    assert.equal(await emptyRepo.getTeamBySlug('mumbai-indians'), null);
    assert.equal(await emptyRepo.getNationByCode('IND'), null);
    assert.equal(await emptyRepo.getCityBySlug('delhi'), null);
    assert.equal(await emptyRepo.getU19Cohort(2018, 'men'), null);
  });

  it('returns honest empty collections (never seed rows) when DB returns 0 rows', async () => {
    const players = await emptyRepo.listPlayersFiltered({ q: 'zzz-does-not-exist' });
    assert.deepEqual(players, { items: [], total: 0, page: 1, pageSize: 50, totalPages: 1 });

    const typeahead = await emptyRepo.typeaheadSearch('virat', { type: 'player' });
    assert.deepEqual(typeahead, []);

    const lb = await emptyRepo.getLeaderboard({ format: 'wpl', gender: 'men' });
    assert.deepEqual(lb, []);

    const search = await emptyRepo.search('kohli');
    assert.deepEqual(search, { query: 'kohli', players: [], competitions: [], teams: [], nations: [] });
  });

  it('propagates DB connectivity errors honestly rather than silently switching to seed mode', async () => {
    await assert.rejects(() => errorRepo.getSiteStats({ fresh: true }), /simulated_db_connection_failure/);
    await assert.rejects(() => errorRepo.getPlayerBySlug('virat-kohli'), /simulated_db_connection_failure/);
  });

  it('getTeamBySlug computes unfiltered TeamAlumniStats over full linked alumni set even at pageSize=1 (Defect 1)', async () => {
    const calls: Array<{ text: string; params?: unknown[] }> = [];
    const mockPool: QueryablePool = {
      async query(text: string, params?: unknown[]) {
        calls.push({ text, params });
        if (text.includes('FROM teams WHERE slug')) {
          return {
            rows: [
              {
                id: 'team-surrey',
                slug: 'surrey',
                name: 'Surrey',
                short_name: 'SUR',
                team_type: 'county',
                country: 'England',
              },
            ],
          };
        }
        if (text.includes('international_graduates')) {
          return {
            rows: [
              {
                cnt: 508,
                international_graduates: 115,
                test_graduates: 87,
                franchise_graduates: 110,
              },
            ],
          };
        }
        return {
          rows: [
            {
              slug: 'sample-player',
              full_name: 'Sample Player',
              nationality: 'England',
              national_team_codes: ['ENG'],
              gender: 'men',
              role: 'batter',
              total_stints: 5,
              full_stats_stints: 5,
              matchday_stints: 0,
              formats_played: ['test'],
              highest_tier_reached: 1,
              test_matches: 10,
              total_matches: 10,
              is_indexable: true,
              evidence_tier: 'A',
            },
          ],
        };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', mockPool);
    const res = await repo.getTeamBySlug('surrey', { page: 1, pageSize: 1 });
    assert.ok(res);
    assert.equal(res.alumni.items.length, 1);
    assert.equal(res.alumni.total, 508);
    assert.deepEqual(res.stats, {
      internationalGraduates: 115,
      testGraduates: 87,
      franchiseGraduates: 110,
    });
    assert.ok(calls.some((c) => c.text.includes('FILTER (WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0)')));
  });

  it('listNationDirectory & getNationByCode align national_team_codes + nationality predicate and hydrate unfiltered counts (Defect 2)', async () => {
    const calls: Array<{ text: string; params?: unknown[] }> = [];
    const mockPool: QueryablePool = {
      async query(text: string, params?: unknown[]) {
        calls.push({ text, params });
        if (text.includes('nat_only_counts')) {
          return {
            rows: [
              {
                code: 'ENG',
                canonical_name: 'England',
                player_count: 9177,
                women_count: 395,
                all_format_count: 114,
              },
            ],
          };
        }
        if (text.includes('unfiltered_total')) {
          return {
            rows: [
              {
                unfiltered_total: 9177,
                unfiltered_women: 395,
                unfiltered_all_format: 114,
                cnt: 395,
              },
            ],
          };
        }
        return { rows: [] };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', mockPool);
    const dir = await repo.listNationDirectory();
    assert.equal(dir.length, 1);
    assert.equal(dir[0].code, 'ENG');
    assert.equal(dir[0].playerCount, 9177);
    assert.ok(calls.some((c) => c.text.includes('LOWER(pcs.nationality) = LOWER(an.canonical_name)')));

    const detail = await repo.getNationByCode('eng', { gender: 'women' });
    assert.ok(detail);
    assert.equal(detail.nation.playerCount, 9177);
    assert.equal(detail.nation.womenCount, 395);
    assert.equal(detail.nation.allFormatCount, 114);
    assert.equal(detail.players.total, 395);
  });

  it('typeaheadSearch & listCities match diacritic cities via birth_city_slug and tier player ranking with archive matches (Defects 3 & 4)', async () => {
    const calls: Array<{ text: string; params?: unknown[] }> = [];
    const mockPool: QueryablePool = {
      async query(text: string, params?: unknown[]) {
        calls.push({ text, params });
        return { rows: [] };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', mockPool);

    await repo.typeaheadSearch('whangarei', { type: 'city', limit: 5 });
    const cityTypeahead = calls.find((c) => c.text.includes('birth_city_slug ILIKE'));
    assert.ok(cityTypeahead, 'Expected birth_city_slug ILIKE in city typeahead query');
    assert.ok(cityTypeahead.params?.includes('%whangarei%'));

    await repo.listCities({ q: 'pointe a pierre' });
    const cityList = calls.find((c) => c.text.includes('pcs.birth_city_slug ILIKE'));
    assert.ok(cityList, 'Expected pcs.birth_city_slug ILIKE in listCities query');
    assert.ok(cityList.params?.includes('%pointe-a-pierre%'));

    await repo.typeaheadSearch('bradman', { type: 'player', limit: 5 });
    const playerTypeahead = calls.find((c) => c.text.includes('effective_matches'));
    assert.ok(playerTypeahead, 'Expected effective_matches via player_career_totals in player typeahead query');
    assert.ok(playerTypeahead.text.includes('WHEN LOWER(pcs.full_name) = $2 THEN 0'));
    assert.ok(playerTypeahead.text.includes('WHEN m.is_direct_match THEN 1'));
    assert.ok(playerTypeahead.text.includes('player_career_totals'));
  });

  it('parseU19YearParam validates strict 4-digit years in [1900, 2100] and getU19Cohort short-circuits with 0 SQL queries on invalid years', async () => {
    for (const [raw, expected] of [
      ['2008', 2008],
      ['2018', 2018],
      ['2023', 2023],
      ['2025', 2025],
      ['1901', 1901],
    ] as const) {
      assert.equal(parseU19YearParam(raw), expected);
    }

    for (const bad of [
      '99999',
      '-40000',
      '2018.5',
      '0x7e2',
      '2018e0',
      ' 2018 ',
      '99999999999999999999',
      'abc',
      '',
      undefined,
    ]) {
      assert.equal(parseU19YearParam(bad), null, `Expected null for ${String(bad)}`);
    }

    // errorRepo throws on ANY SQL query — proves 0 queries executed!
    for (const invalidYear of [
      99999,
      -40000,
      32768,
      -32769,
      2147483648,
      Number.MAX_SAFE_INTEGER,
      1e20,
      2018.5,
      Number.NaN,
      Number.POSITIVE_INFINITY,
      0,
      1899,
      2101,
    ]) {
      assert.equal(
        await errorRepo.getU19Cohort(invalidYear, 'men'),
        null,
        `Expected null with 0 SQL queries for year=${invalidYear}`,
      );
    }
  });

  it('listPlayersFiltered short-circuits out-of-range pages in O(1) with 0 OFFSET queries (T2-F10-01)', async () => {
    const calls: string[] = [];
    const countOnlyPool: QueryablePool = {
      async query(text: string) {
        calls.push(text);
        if (text.includes('COUNT(*)::int AS cnt')) {
          return { rows: [{ cnt: 120 }] };
        }
        throw new Error(`Unexpected query on out-of-range page: ${text}`);
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', countOnlyPool);
    const res = await repo.listPlayersFiltered({ page: 999999, pageSize: 50 });
    assert.equal(calls.length, 1);
    assert.deepEqual(res, {
      items: [],
      total: 120,
      page: 999999,
      pageSize: 50,
      totalPages: 3,
    });
  });

  it('shouldUseFuzzyNameMatch gates pg_trgm (%) and city slug matching for XSS/SQLi payloads while preserving real names (T2-F10-03)', async () => {
    for (const bad of [
      '"><script>alert(1)</script>',
      "' OR 1=1--",
      "'; DROP TABLE persons;--",
      '<london>',
      'ab',
      '12345',
    ]) {
      assert.equal(shouldUseFuzzyNameMatch(bad), false, `Expected false for ${bad}`);
    }

    for (const good of [
      'Suné Luus',
      'Sune Luus',
      'Virat Kholi',
      "Max O'Dowd",
      'Nat Sciver-Brunt',
      'SR Tendulkar',
    ]) {
      assert.equal(shouldUseFuzzyNameMatch(good), true, `Expected true for ${good}`);
    }

    const calls: string[] = [];
    const recordingPool: QueryablePool = {
      async query(text: string) {
        calls.push(text);
        return { rows: [] };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', recordingPool);

    const xssPayload = '"><script>alert(1)</script>';
    const taRes = await repo.typeaheadSearch(xssPayload, { type: 'all', limit: 10 });
    assert.deepEqual(taRes, []);
    const sRes = await repo.search(xssPayload);
    assert.deepEqual(sRes.players, []);

    assert.ok(calls.length > 0);
    assert.ok(!calls.some((sql) => sql.includes('p.full_name % $2')), 'Must not use pg_trgm % on XSS payload');
    assert.ok(!calls.some((sql) => sql.includes('birth_city_slug ILIKE')), 'Must not use slug-stripped city match on XSS payload');
  });

  it('containsNullByte & NUL-byte guards short-circuit all PostgresCricketRepository lookups/filters with 0 SQL queries (PG 22021 prevention)', async () => {
    assert.equal(containsNullByte('a\0b'), true);
    assert.equal(containsNullByte('\0'), true);
    assert.equal(containsNullByte('mumbai\0'), true);
    assert.equal(containsNullByte('virat-kohli'), false);
    assert.equal(containsNullByte(''), false);
    assert.equal(containsNullByte(null), false);
    assert.equal(containsNullByte(undefined), false);

    assert.equal(hasSearchSyntaxMetachars('a\0b'), true);
    assert.equal(shouldUseFuzzyNameMatch('virat\0kohli'), false);

    // errorRepo throws on ANY pool.query() call — proves STRICTLY 0 SQL queries executed!
    assert.equal(await errorRepo.getPlayerBySlug('virat\0kohli'), null);
    assert.equal(await errorRepo.getTeamBySlug('mumbai\0indians'), null);
    assert.deepEqual(await errorRepo.getTeamSeasonBreakdown('mumbai\0indians'), {
      seasons: [],
      honors: [],
    });
    assert.equal(await errorRepo.getCompetitionBySlug('ipl\0'), null);
    assert.equal(await errorRepo.getCompetitionSeason('ipl\0', '2024'), null);
    assert.equal(await errorRepo.getCompetitionSeason('indian-premier-league', '2024\0'), null);
    assert.equal(await errorRepo.getCityBySlug('mumbai\0'), null);
    assert.equal(await errorRepo.getNationByCode('IN\0'), null);
    assert.equal(await errorRepo.getHonorsBySlug('world-cup\0'), null);
    assert.equal(await errorRepo.getPathwayBySlug('u19-world-cup-to-test\0'), null);
    assert.equal(await errorRepo.getArchetypeBySlug('all-rounders\0'), null);
    assert.deepEqual(await errorRepo.getRelatedPlayers('virat\0kohli'), []);
    assert.equal(await errorRepo.getU19Cohort(2020, 'men\0' as any), null);

    // Search, typeahead, directories, leaderboards, globetrotters, multi-format & CSV cursor
    assert.deepEqual(await errorRepo.search('a\0b'), {
      query: 'a\0b',
      players: [],
      competitions: [],
      teams: [],
      nations: [],
    });
    assert.deepEqual(await errorRepo.typeaheadSearch('a\0b'), []);
    assert.deepEqual(await errorRepo.typeaheadSearch('kohli', { type: 'player\0' as any }), []);

    const empty50 = { items: [], total: 0, page: 1, pageSize: 50, totalPages: 1 };
    assert.deepEqual(await errorRepo.listPlayersFiltered({ q: 'a\0b' }), empty50);
    assert.deepEqual(await errorRepo.listPlayersFiltered({ nation: 'a\0b' }), empty50);
    assert.deepEqual(await errorRepo.listTeams(['franchise\0' as any]), []);
    assert.deepEqual(await errorRepo.listTeamsPaginated({ q: 'a\0b' }), {
      teams: empty50,
      countries: [],
    });
    assert.deepEqual(await errorRepo.listTeamsPaginated({ country: 'a\0b' }), {
      teams: empty50,
      countries: [],
    });
    assert.deepEqual(await errorRepo.listSchoolsDirectory({ q: 'a\0b' }), {
      schools: empty50,
      countries: [],
    });
    assert.deepEqual(await errorRepo.listCities({ q: 'a\0b' }), {
      cities: empty50,
      countries: [],
    });
    assert.deepEqual(await errorRepo.getLeaderboard({ nation: 'a\0b' }), []);
    assert.deepEqual(await errorRepo.getGlobetrotters({ gender: 'men\0' as any }), empty50);
    assert.deepEqual(await errorRepo.getMultiFormatAndDualNationals({ gender: 'women\0' as any }), {
      allFormat: empty50,
      dualNationals: empty50,
    });
    assert.deepEqual(
      await errorRepo.fetchPlayersCsvBatch({ lastTotalMatches: 100, lastSlug: 'virat\0kohli' }),
      [],
    );
  });

  it('never binds NUL-byte secondary filters to PostgreSQL on valid entity lookups', async () => {
    const nullRejectingPool: QueryablePool = {
      async query(text: string | { text: string; values?: unknown[] }, values?: unknown[]) {
        const params = typeof text === 'string' ? (values ?? []) : (text.values ?? []);
        for (const v of params) {
          if (typeof v === 'string' && v.includes('\0')) {
            throw new Error(`NUL byte leaked into SQL parameter: ${JSON.stringify(v)}`);
          }
          if (Array.isArray(v) && v.some((el) => typeof el === 'string' && el.includes('\0'))) {
            throw new Error(`NUL byte leaked into SQL array parameter`);
          }
        }
        const sql = typeof text === 'string' ? text : text.text;
        if (sql.includes('nat_only_counts')) {
          return {
            rows: [
              {
                code: 'IND',
                canonical_name: 'India',
                player_count: 100,
                women_count: 20,
                all_format_count: 10,
              },
            ],
          };
        }
        if (sql.includes('unfiltered_total')) {
          return {
            rows: [{ unfiltered_total: 100, unfiltered_women: 20, unfiltered_all_format: 10, cnt: 0 }],
          };
        }
        if (sql.includes('FROM player_honors')) {
          return { rows: [{ honor_type: 'world_cup_winner', cnt: 50, uniq: 40 }] };
        }
        if (sql.includes('women_cnt')) {
          return { rows: [{ cnt: 100, women_cnt: 25 }] };
        }
        return { rows: [] };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', nullRejectingPool);

    const honorRes = await repo.getHonorsBySlug('world-cup-winners', { q: 'a\0b' });
    assert.ok(honorRes);
    assert.equal(honorRes.recipients.total, 0);
    assert.deepEqual(honorRes.recipients.items, []);

    const nationRes = await repo.getNationByCode('IND', { format: 'test\0' as any });
    assert.ok(nationRes);
    assert.equal(nationRes.players.total, 0);
    assert.deepEqual(nationRes.players.items, []);

    const archRes = await repo.getArchetypeBySlug('all-rounders', { gender: 'men\0' as any });
    assert.ok(archRes);
    assert.equal(archRes.players.total, 0);
    assert.deepEqual(archRes.players.items, []);
  });

  it('resolveNationFilter resolves ICC codes <-> country names case-insensitively with clean unknown fallback (F-CHAL1-01)', () => {
    const dir = [
      { code: 'ENG', name: 'England' },
      { code: 'IND', name: 'India' },
      { code: 'AUS', name: 'Australia' },
      { code: 'WI', name: 'West Indies' },
      { code: 'NEP', name: 'Nepal' },
      { code: 'USA', name: 'United States' },
    ];

    // Code -> { code, name }
    assert.deepEqual(resolveNationFilter('ENG', dir), { code: 'ENG', name: 'England' });
    assert.deepEqual(resolveNationFilter(' eng ', dir), { code: 'ENG', name: 'England' });
    assert.deepEqual(resolveNationFilter('wi', dir), { code: 'WI', name: 'West Indies' });
    assert.deepEqual(resolveNationFilter('NEP', dir), { code: 'NEP', name: 'Nepal' });
    assert.deepEqual(resolveNationFilter('usa', dir), { code: 'USA', name: 'United States' });

    // Name -> { code, name }
    assert.deepEqual(resolveNationFilter('England', dir), { code: 'ENG', name: 'England' });
    assert.deepEqual(resolveNationFilter('ENGLAND', dir), { code: 'ENG', name: 'England' });
    assert.deepEqual(resolveNationFilter('  west indies  ', dir), { code: 'WI', name: 'West Indies' });
    assert.deepEqual(resolveNationFilter('Nepal', dir), { code: 'NEP', name: 'Nepal' });
    assert.deepEqual(resolveNationFilter('united states', dir), { code: 'USA', name: 'United States' });

    // Unknown & empty fallbacks
    assert.deepEqual(resolveNationFilter('ZZZ', dir), { code: 'ZZZ', name: 'ZZZ' });
    assert.deepEqual(resolveNationFilter('Atlantis', dir), { code: 'ATLANTIS', name: 'Atlantis' });
    assert.deepEqual(resolveNationFilter('   ', dir), { code: '', name: '' });
  });

  it('PostgresCricketRepository binds resolved [code, name] on listPlayersFiltered & getLeaderboard (fast MV + dynamic) and preserves 0-query NUL guard (F-CHAL1-01)', async () => {
    const calls: Array<{ text: string; params?: unknown[] }> = [];
    const mockPool: QueryablePool = {
      async query(text: string, params?: unknown[]) {
        calls.push({ text, params });
        if (text.includes('nat_only_counts')) {
          return {
            rows: [
              { code: 'ENG', canonical_name: 'England', player_count: 9153, women_count: 395, all_format_count: 114 },
              { code: 'IND', canonical_name: 'India', player_count: 2511, women_count: 140, all_format_count: 88 },
              { code: 'WI', canonical_name: 'West Indies', player_count: 1500, women_count: 120, all_format_count: 60 },
              { code: 'NEP', canonical_name: 'Nepal', player_count: 120, women_count: 50, all_format_count: 0 },
            ],
          };
        }
        if (text.includes('SELECT COUNT(*)::int AS cnt FROM mv_player_career_summary')) {
          return { rows: [{ cnt: 0 }] };
        }
        return { rows: [] };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', mockPool);

    // 1. listPlayersFiltered: code ('ENG') & name ('ENGLAND') both bind ['ENG', 'England']
    await repo.listPlayersFiltered({ nation: 'ENG', format: 'first_class' });
    const fcCodeCall = calls.findLast((c) => c.text.includes('FROM mv_player_career_summary WHERE'));
    assert.ok(fcCodeCall);
    assert.deepEqual(fcCodeCall.params, ['ENG', 'England']);

    await repo.listPlayersFiltered({ nation: 'ENGLAND', format: 'first_class' });
    const fcNameCall = calls.findLast((c) => c.text.includes('FROM mv_player_career_summary WHERE'));
    assert.ok(fcNameCall);
    assert.deepEqual(fcNameCall.params, ['ENG', 'England']);

    await repo.listPlayersFiltered({ nation: 'ZZZ' });
    const unknownCall = calls.findLast((c) => c.text.includes('FROM mv_player_career_summary WHERE'));
    assert.ok(unknownCall);
    assert.deepEqual(unknownCall.params, ['ZZZ', 'ZZZ']);

    // 2. getLeaderboard fast MV path (format='first_class', era='all')
    await repo.getLeaderboard({ format: 'first_class', nation: 'ENG', metric: 'runs', limit: 25 });
    const lbFastCode = calls.findLast((c) => c.text.includes('FROM mv_player_format_career pfc'));
    assert.ok(lbFastCode);
    assert.deepEqual(lbFastCode.params, ['first_class', 'ENG', 'England', 25]);

    await repo.getLeaderboard({ format: 'first_class', nation: 'England', metric: 'runs', limit: 25 });
    const lbFastName = calls.findLast((c) => c.text.includes('FROM mv_player_format_career pfc'));
    assert.ok(lbFastName);
    assert.deepEqual(lbFastName.params, ['first_class', 'ENG', 'England', 25]);

    // 3. getLeaderboard dynamic path (format='county' and format='all')
    await repo.getLeaderboard({ format: 'county', nation: 'ENG', metric: 'runs', limit: 50 });
    const lbCountyCode = calls.findLast((c) => c.text.includes('FROM player_seasons ps'));
    assert.ok(lbCountyCode);
    assert.deepEqual(lbCountyCode.params, ['ENG', 'England', 'county-championship', 50]);

    await repo.getLeaderboard({ format: 'all', nation: 'West Indies', metric: 'runs', limit: 50 });
    const lbWiName = calls.findLast((c) => c.text.includes('FROM player_seasons ps'));
    assert.ok(lbWiName);
    assert.deepEqual(lbWiName.params, ['WI', 'West Indies', 50]);

    // 4. NUL-byte guard still executes 0 SQL queries on errorRepo (before listNationDirectory!)
    assert.deepEqual(await errorRepo.listPlayersFiltered({ nation: 'ENG\0' }), {
      items: [],
      total: 0,
      page: 1,
      pageSize: 50,
      totalPages: 1,
    });
    assert.deepEqual(await errorRepo.getLeaderboard({ format: 'first_class', nation: 'ENG\0' }), []);
    assert.deepEqual(await errorRepo.getLeaderboard({ format: 'county', nation: 'England\0' }), []);
  });

  it('FORMAT_MATCH_COLUMN & getFormatMatchColumn cover all 7 canonical formats and reject unknown/prototype keys (DEF-T4-04-01)', () => {
    assert.deepEqual(Object.keys(FORMAT_MATCH_COLUMN), [...CANONICAL_FORMAT_ORDER]);
    assert.deepEqual(FORMAT_MATCH_COLUMN, {
      test: 'test_matches',
      odi: 'odi_matches',
      t20i: 't20i_matches',
      first_class: 'first_class_matches',
      list_a: 'list_a_matches',
      franchise_t20: 'franchise_t20_matches',
      domestic_t20: 'domestic_t20_matches',
    });

    for (const fmt of CANONICAL_FORMAT_ORDER) {
      assert.equal(getFormatMatchColumn(fmt), FORMAT_MATCH_COLUMN[fmt]);
    }
    for (const invalid of [
      '',
      'all',
      'all_format',
      'associate',
      'bogus_format',
      'toString',
      'constructor',
      '__proto__',
      'first_class\0',
    ]) {
      assert.equal(getFormatMatchColumn(invalid), null, `Expected null for format=${JSON.stringify(invalid)}`);
    }
  });

  it('listPlayersFiltered & getNationByCode emit strict *_matches > 0 SQL predicates (never ANY(formats_played)) across all 7 formats, safely handle unknown formats, and preserve NUL guards (DEF-T4-04-01)', async () => {
    const calls: Array<{ text: string; params?: unknown[] }> = [];
    const mockPool: QueryablePool = {
      async query(text: string, params?: unknown[]) {
        calls.push({ text, params });
        if (text.includes('nat_only_counts')) {
          return {
            rows: [
              { code: 'ENG', canonical_name: 'England', player_count: 9153, women_count: 395, all_format_count: 114 },
            ],
          };
        }
        if (text.includes('SELECT COUNT(*)::int AS cnt FROM mv_player_career_summary')) {
          const isFalse = text.includes('AND FALSE');
          return { rows: [{ cnt: isFalse ? 0 : 12 }] };
        }
        if (text.includes('unfiltered_total')) {
          const isZero = text.includes('FILTER (WHERE FALSE)') || text.includes('0::int AS cnt');
          return {
            rows: [
              {
                unfiltered_total: 9153,
                unfiltered_women: 395,
                unfiltered_all_format: 114,
                cnt: isZero ? 0 : 12,
              },
            ],
          };
        }
        return { rows: [] };
      },
      async end() {},
    };
    const repo = new PostgresCricketRepository('postgresql://unused', mockPool);

    for (const fmt of CANONICAL_FORMAT_ORDER) {
      const expectedCol = FORMAT_MATCH_COLUMN[fmt];
      const expectedPredicate = `${expectedCol} > 0`;

      calls.length = 0;
      await repo.listPlayersFiltered({ format: fmt });
      const playerCountSql = calls.find((c) => c.text.includes('SELECT COUNT(*)::int AS cnt'));
      const playerListSql = calls.find((c) => c.text.includes('SELECT * FROM mv_player_career_summary'));
      assert.ok(playerCountSql, `Expected count query for listPlayersFiltered(format=${fmt})`);
      assert.ok(playerListSql, `Expected list query for listPlayersFiltered(format=${fmt})`);
      assert.ok(
        playerCountSql.text.includes(expectedPredicate),
        `Expected ${expectedPredicate} in listPlayersFiltered count SQL for ${fmt}`,
      );
      assert.ok(
        playerListSql.text.includes(expectedPredicate),
        `Expected ${expectedPredicate} in listPlayersFiltered list SQL for ${fmt}`,
      );
      assert.ok(
        !playerCountSql.text.includes('formats_played') && !playerListSql.text.includes('formats_played'),
        `listPlayersFiltered(format=${fmt}) must never fall back to ANY(formats_played)`,
      );

      calls.length = 0;
      await repo.getNationByCode('ENG', { format: fmt });
      const nationCountSql = calls.find((c) => c.text.includes('unfiltered_total'));
      const nationListSql = calls.find((c) => c.text.includes('SELECT * FROM mv_player_career_summary'));
      assert.ok(nationCountSql, `Expected count query for getNationByCode(ENG, format=${fmt})`);
      assert.ok(nationListSql, `Expected list query for getNationByCode(ENG, format=${fmt})`);
      assert.ok(
        nationCountSql.text.includes(`FILTER (WHERE ${expectedPredicate})`),
        `Expected FILTER (WHERE ${expectedPredicate}) in getNationByCode count SQL for ${fmt}`,
      );
      assert.ok(
        nationListSql.text.includes(expectedPredicate),
        `Expected ${expectedPredicate} in getNationByCode list SQL for ${fmt}`,
      );
      assert.ok(
        !nationCountSql.text.includes('formats_played') && !nationListSql.text.includes('formats_played'),
        `getNationByCode(ENG, format=${fmt}) must never use ANY(formats_played)`,
      );
      assert.deepEqual(nationCountSql.params, ['ENG', 'England']);

      // Combined gender + canonical format preserves parameter numbering
      calls.length = 0;
      await repo.getNationByCode('ENG', { gender: 'women', format: fmt });
      const nationCombinedCount = calls.find((c) => c.text.includes('unfiltered_total'));
      assert.ok(nationCombinedCount);
      assert.ok(nationCombinedCount.text.includes(`FILTER (WHERE gender = $3 AND ${expectedPredicate})`));
      assert.deepEqual(nationCombinedCount.params, ['ENG', 'England', 'women']);
    }

    // Unknown / prototype-property format strings safely evaluate to FALSE (0 rows, no SQL error)
    for (const badFmt of ['invalid_format', 'toString', 'DROP TABLE persons'] as const) {
      calls.length = 0;
      const listRes = await repo.listPlayersFiltered({ format: badFmt as any });
      assert.equal(listRes.total, 0);
      assert.deepEqual(listRes.items, []);
      const countSql = calls.find((c) => c.text.includes('SELECT COUNT(*)::int AS cnt'));
      assert.ok(countSql?.text.includes('AND FALSE'));
      assert.ok(!countSql?.text.includes(badFmt));
      assert.ok(!countSql?.text.includes('formats_played'));

      calls.length = 0;
      const nationRes = await repo.getNationByCode('ENG', { format: badFmt as any });
      assert.ok(nationRes);
      assert.equal(nationRes.players.total, 0);
      assert.deepEqual(nationRes.players.items, []);
      const nationCountSql = calls.find((c) => c.text.includes('unfiltered_total'));
      assert.ok(nationCountSql?.text.includes('FILTER (WHERE FALSE)'));
      assert.ok(!nationCountSql?.text.includes(badFmt));
      assert.ok(!nationCountSql?.text.includes('formats_played'));
    }

    // NUL-byte 0-query short-circuiting preserved on errorRepo
    assert.deepEqual(await errorRepo.listPlayersFiltered({ format: 'first_class\0' as any }), {
      items: [],
      total: 0,
      page: 1,
      pageSize: 50,
      totalPages: 1,
    });
    assert.equal(await errorRepo.getNationByCode('EN\0', { format: 'first_class' }), null);
  });
});
