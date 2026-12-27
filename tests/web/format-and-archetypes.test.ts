import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { ARCHETYPE_DEFINITIONS, slugifySegment } from '../../src/lib/archetypes';
import { serializePlayerCsvRow } from '../../src/lib/csv';
import {
  buildPlayerPathwaySummary,
  formatFormatLabel,
  formatIsoDate,
  formatRoleLabel,
  getCoverageBadgeVariant,
  summarizeCoverage,
} from '../../src/lib/format';
import {
  hasAssociateTeamCode,
  ICC_FULL_MEMBER_CODES_LIST,
  isFullMemberCode,
  resolveNationMeta,
} from '../../src/lib/nations';
import { PostgresCricketRepository, type QueryablePool } from '../../src/lib/repository';
import { SEED_COMPETITIONS } from '../../src/lib/seed-catalog';
import type { PlayerCareerSummary, PlayerCsvExportRow, PlayerRecord } from '../../src/lib/types';

function makeDummyPlayer(overrides: Partial<PlayerRecord>): PlayerRecord {
  return {
    id: 'p-1',
    slug: 'dummy-player',
    fullName: 'Dummy Player',
    normalizedName: 'dummy player',
    nationality: 'Australia',
    nationalTeamCodes: ['AUS'],
    gender: 'men',
    role: 'bowler',
    isAllFormat: false,
    externalIds: {},
    stints: [],
    honors: [],
    pathwaySummary: '',
    ...overrides,
  };
}

describe('slugifySegment (Bug 2 diacritic parity)', () => {
  it('strips Unicode diacritics identically to PostgreSQL cricket_slugify', () => {
    assert.equal(slugifySegment('Whangārei'), 'whangarei');
    assert.equal(slugifySegment('São Paulo'), 'sao-paulo');
    assert.equal(slugifySegment('Gqeberha (Port Elizabeth)'), 'gqeberha-port-elizabeth');
    assert.equal(slugifySegment('  Ōtāhuhu  '), 'otahuhu');
    assert.equal(slugifySegment('Łódź'), 'odz'); // NFKD strips combining acute on ó
  });
});

describe('format & coverage helpers', () => {
  it('maps all 8 archive formats including t20_all', () => {
    assert.equal(formatFormatLabel('test'), 'Test');
    assert.equal(formatFormatLabel('first_class'), 'First-Class');
    assert.equal(formatFormatLabel('list_a'), 'List A');
    assert.equal(formatFormatLabel('franchise_t20'), 'Franchise T20');
    assert.equal(formatFormatLabel('domestic_t20'), 'Domestic T20');
    assert.equal(formatFormatLabel('t20_all'), 'T20 (All)');
  });

  it('returns 4 distinct badge variants for 4 coverage statuses', () => {
    const variants = new Set([
      getCoverageBadgeVariant('full_stats'),
      getCoverageBadgeVariant('matchday_sheets'),
      getCoverageBadgeVariant('roster_only'),
      getCoverageBadgeVariant('planned'),
    ]);
    assert.equal(variants.size, 4);
  });

  it('formats ISO dates cleanly without JS Date string leakage', () => {
    assert.equal(formatIsoDate('1988-11-05'), '1988-11-05');
    assert.equal(formatIsoDate('1988-11-05T00:00:00.000Z'), '1988-11-05');
    assert.equal(formatIsoDate(new Date('1908-08-27T00:00:00.000Z')), '1908-08-27');
    assert.equal(formatIsoDate(null), undefined);
    assert.equal(formatIsoDate(''), undefined);
  });

  it('summarizeCoverage counts all 4 coverage statuses separately', () => {
    const summary = summarizeCoverage(SEED_COMPETITIONS);
    assert.ok(summary.full_stats > 0);
    assert.ok(summary.matchday_sheets > 0);
    assert.ok(summary.roster_only > 0);
    assert.equal(
      summary.full_stats + summary.matchday_sheets + summary.roster_only + summary.planned,
      summary.totalSeasons,
    );
  });
});

describe('ICC nations classification (Bug 6)', () => {
  it('recognizes exactly 12 ICC Full Members including AFG and IRE', () => {
    assert.equal(ICC_FULL_MEMBER_CODES_LIST.length, 12);
    assert.equal(isFullMemberCode('AFG'), true);
    assert.equal(isFullMemberCode('IRE'), true);
    assert.equal(isFullMemberCode('IND'), true);
    assert.equal(isFullMemberCode('NEP'), false);
    assert.equal(isFullMemberCode('USA'), false);
    assert.equal(isFullMemberCode('SIN'), false);
  });

  it('hasAssociateTeamCode excludes Full-Member-only players and accepts true Associates', () => {
    assert.equal(hasAssociateTeamCode(['AFG']), false);
    assert.equal(hasAssociateTeamCode(['IRE']), false);
    assert.equal(hasAssociateTeamCode(['ENG', 'IRE']), false);
    assert.equal(hasAssociateTeamCode(['NEP']), true);
    assert.equal(hasAssociateTeamCode(['USA']), true);
    assert.equal(hasAssociateTeamCode(['SIN', 'AUS']), true); // Tim David played for Singapore + Australia
  });

  it('resolveNationMeta prevents code mislabeling for SIN, HKG, BHR, MEX, BAR', () => {
    assert.equal(resolveNationMeta('SIN', 'Australia').name, 'Singapore');
    assert.equal(resolveNationMeta('HKG', 'New Zealand').name, 'Hong Kong');
    assert.equal(resolveNationMeta('BHR', 'Pakistan').name, 'Bahrain');
    assert.equal(resolveNationMeta('MEX', 'England').name, 'Mexico');
    assert.equal(resolveNationMeta('BAR', 'West Indies').name, 'Barbados');
  });
});

describe('ARCHETYPE_DEFINITIONS (Bug 5)', () => {
  it('references only pcs.* in all 11 pgWhere clauses', () => {
    assert.equal(ARCHETYPE_DEFINITIONS.length, 11);
    for (const def of ARCHETYPE_DEFINITIONS) {
      assert.ok(!/\bp\./.test(def.pgWhere), `Expected ${def.slug} pgWhere not to reference persons alias p.`);
      assert.ok(/\bpcs\./.test(def.pgWhere), `Expected ${def.slug} pgWhere to reference pcs.`);
    }
  });

  it('matches hyphenated and spaced M4 canonical bowling styles cleanly', () => {
    const legSpin = ARCHETYPE_DEFINITIONS.find((d) => d.slug === 'wrist-and-leg-spinners')!;
    const fingerSpin = ARCHETYPE_DEFINITIONS.find((d) => d.slug === 'finger-spinners')!;
    const pace = ARCHETYPE_DEFINITIONS.find((d) => d.slug === 'express-pace-bowlers')!;

    assert.equal(legSpin.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Right-arm leg-break' })), true);
    assert.equal(legSpin.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Legbreak googly' })), true);
    assert.equal(legSpin.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Left-arm wrist spin' })), true);

    assert.equal(fingerSpin.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Right-arm off-break' })), true);
    assert.equal(fingerSpin.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Slow left-arm orthodox' })), true);

    assert.equal(pace.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Right-arm fast-medium' })), true);
    assert.equal(pace.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Left-arm medium-fast' })), true);
    assert.equal(pace.matchesSeed(makeDummyPlayer({ bowlingStyle: 'Right-arm medium' })), false);
  });
});

describe('M7 unknown role & scaling guards', () => {
  it('formats unknown role honestly in labels, pathway summary, and CSV export', () => {
    assert.equal(formatRoleLabel('unknown'), 'Unknown');
    const player = makeDummyPlayer({ role: 'unknown', nationality: 'England' });
    const summary: PlayerCareerSummary = {
      slug: 'dummy-player',
      fullName: 'Dummy Player',
      nationality: 'England',
      nationalTeamCodes: [],
      gender: 'men',
      role: 'unknown',
      totalStints: 1,
      fullStatsStints: 1,
      matchdayStints: 0,
      formatsPlayed: ['first_class'],
      highestTierReached: 2,
      testMatches: 0,
      testRuns: 0,
      testWickets: 0,
      odiMatches: 0,
      odiRuns: 0,
      odiWickets: 0,
      t20iMatches: 0,
      t20iRuns: 0,
      t20iWickets: 0,
      firstClassMatches: 5,
      firstClassRuns: 100,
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
      totalMatches: 5,
      totalRuns: 100,
      totalWickets: 0,
      totalCatches: 0,
      totalStumpings: 0,
      hasCareerArchive: false,
      distinctT20Leagues: 0,
      distinctT20Countries: 0,
      t20LeagueCodes: [],
      evidenceTier: 'A',
      isIndexable: true,
      isAllFormat: false,
      isDualNational: false,
      isAssociateBreakthrough: false,
    };
    const pathText = buildPlayerPathwaySummary(player, summary, []);
    assert.ok(pathText.includes('cricketer'));
    assert.ok(!pathText.includes('unknown'));

    const csvLine = serializePlayerCsvRow(summary as PlayerCsvExportRow);
    assert.ok(csvLine.includes(',unknown,'));
  });

  it('uses LIMIT 25000 on getCompetitionSeason and getTeamSeasonBreakdown and UNION ALL on CSV cursor', async () => {
    const calls: string[] = [];
    const pool: QueryablePool = {
      async end() {},
      async query(text: string) {
        calls.push(text);
        if (text.includes('FROM competitions') && text.includes('WHERE slug = $1')) {
          return {
            rows: [{ id: 'c1', slug: 'county-championship', name: 'CC', format: 'first_class', gender: 'men', tier_level: 2, country: 'England', governing_body: 'ECB' }],
          };
        }
        if (text.includes('FROM competition_seasons') && text.includes('WHERE competition_id = $1')) {
          return {
            rows: [{ season_label: 'Career Roster (Wikidata)', season_start_year: 1900, coverage_status: 'roster_only', matches_tracked: 0, players_tracked: 6050, source_id: 'wikidata' }],
          };
        }
        if (text.includes('FROM teams') && text.includes('WHERE slug = $1')) {
          return {
            rows: [{ id: 't1', slug: 'marylebone-cricket-club', name: 'MCC', team_type: 'grade_club', country: 'England' }],
          };
        }
        return { rows: [] };
      },
    };
    const repo = new PostgresCricketRepository('postgresql://unused', pool);
    await repo.getCompetitionSeason('county-championship', 'career-roster-wikidata');
    await repo.getTeamSeasonBreakdown('marylebone-cricket-club');
    await repo.fetchPlayersCsvBatch({ lastTotalMatches: 10, lastSlug: 'm' }, 50);

    const compQ = calls.find((s) => s.includes('WHERE c.slug = $1 AND ps.season_label = $2'));
    assert.ok(compQ && /LIMIT\s+25000\b/i.test(compQ));
    assert.ok(!calls.some((s) => /LIMIT\s+(?:6000|10000)\b/i.test(s)));
    const teamQ = calls.find((s) => s.includes('WHERE ps.team_id = $1'));
    assert.ok(teamQ && /LIMIT\s+25000\b/i.test(teamQ));
    const csvQ = calls.find((s) => s.includes('WITH page AS MATERIALIZED'));
    assert.ok(csvQ && csvQ.includes('UNION ALL') && csvQ.includes('ANY(ARRAY(SELECT person_id FROM page))'));
  });
});
