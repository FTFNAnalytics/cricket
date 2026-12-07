import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  computeFormatCareerFromStints,
  hasFormatMatches,
  SeedCricketRepository,
  selectTeamSquad,
  summarizePlayer,
} from '../../src/lib/repository';
import { CANONICAL_FORMAT_ORDER } from '../../src/lib/format';
import { isFullMemberCode } from '../../src/lib/nations';
import type { PlayerCareerArchiveRow, PlayerCareerSummary, TeamSeasonSquad } from '../../src/lib/types';

describe('SeedCricketRepository contract & bug-fix regression suite', () => {
  const repo = new SeedCricketRepository();

  it('getSiteStats reports dataBackend="seed" and consistent counts', async () => {
    const stats = await repo.getSiteStats();
    assert.equal(stats.dataBackend, 'seed');
    assert.ok(stats.totalPlayers >= stats.indexablePlayers);
    assert.ok(stats.indexablePlayers > 0);
    assert.ok(stats.totalCompetitions > 0);
    assert.ok(stats.totalCompetitionSeasons >= stats.totalCompetitions);
    assert.ok(stats.totalNations > 12);
  });

  it('getPlayerBySlug returns full 7-format profile for virat-kohli, Tier D stub for unverified-stub-cricketer, and null for unknown', async () => {
    const virat = await repo.getPlayerBySlug('virat-kohli');
    assert.ok(virat);
    assert.equal(virat.summary.isIndexable, true);
    assert.ok(virat.formatCareer.length >= 4);
    assert.equal(
      virat.summary.totalMatches,
      virat.summary.testMatches +
        virat.summary.odiMatches +
        virat.summary.t20iMatches +
        virat.summary.firstClassMatches +
        virat.summary.listAMatches +
        virat.summary.franchiseT20Matches +
        virat.summary.domesticT20Matches,
    );

    const stub = await repo.getPlayerBySlug('unverified-stub-cricketer');
    assert.ok(stub);
    assert.equal(stub.summary.isIndexable, false);
    assert.equal(stub.summary.evidenceTier, 'D');
    assert.equal(stub.summary.totalStints, 0);

    const missing = await repo.getPlayerBySlug('nonexistent-player-slug-xyz-999');
    assert.equal(missing, null);
  });

  it('summarizePlayer treats archive-only legends as Tier C indexable without double-counting into season matches', async () => {
    const stub = await repo.getPlayerBySlug('unverified-stub-cricketer');
    assert.ok(stub);
    const archive: PlayerCareerArchiveRow[] = [
      {
        format: 'test',
        matches: 52,
        runs: 6996,
        battingAvg: 99.94,
        sourceId: 'wikipedia',
        coverageStatus: 'career_summary',
      },
    ];
    const summary = summarizePlayer(stub.player, archive);
    assert.equal(summary.hasCareerArchive, true);
    assert.equal(summary.isIndexable, true);
    assert.equal(summary.evidenceTier, 'C');
    assert.equal(summary.totalMatches, 0); // zero double-counting!
    assert.equal(summary.testMatches, 0);
  });

  it('listPlayersFiltered excludes unverified stub and supports format, gender, role, sort & clamping', async () => {
    const all = await repo.listPlayersFiltered({ page: 1, pageSize: 200 });
    assert.ok(!all.items.some((p) => p.slug === 'unverified-stub-cricketer'));

    const women = await repo.listPlayersFiltered({ gender: 'women', format: 'all_format' });
    assert.ok(women.items.length > 0);
    assert.ok(women.items.every((p) => p.gender === 'women' && p.isAllFormat));

    const outOfRange = await repo.listPlayersFiltered({ page: 999999, pageSize: 10 });
    assert.equal(outOfRange.page, 999999);
    assert.deepEqual(outOfRange.items, []);
    assert.equal(outOfRange.total, all.total);
  });

  it('getAssociateBreakthroughs strictly excludes all 12 ICC Full Members including AFG and IRE (Bug 6)', async () => {
    const { players, nations } = await repo.getAssociateBreakthroughs({ page: 1, pageSize: 100 });
    assert.ok(nations.length > 0);
    assert.ok(nations.every((n) => !isFullMemberCode(n.code) && n.status === 'associate'));
    assert.ok(!players.items.some((p) => p.slug === 'rashid-khan'));
    assert.ok(players.items.some((p) => p.slug === 'sandeep-lamichhane' || p.slug === 'saurabh-netravalkar'));
  });

  it('selectTeamSquad disambiguates (comp, season) pairs and remains backwards-compatible with ?season= (Bug 3)', () => {
    const squads: TeamSeasonSquad[] = [
      { seasonLabel: '2023/24', seasonStartYear: 2023, competitionSlug: 'icc-world-test-championship', competitionName: 'Test', competitionShortName: 'Test', players: [] },
      { seasonLabel: '2023/24', seasonStartYear: 2023, competitionSlug: 'womens-odi-international', competitionName: 'W-ODI', competitionShortName: 'W-ODI', players: [] },
      { seasonLabel: '2022/23', seasonStartYear: 2022, competitionSlug: 'icc-world-test-championship', competitionName: 'Test', competitionShortName: 'Test', players: [] },
    ];
    assert.equal(
      selectTeamSquad(squads, 'womens-odi-international', '2023/24')?.competitionSlug,
      'womens-odi-international',
    );
    assert.equal(selectTeamSquad(squads, '', '2022/23')?.seasonLabel, '2022/23');
    assert.equal(selectTeamSquad(squads, 'womens-odi-international', '')?.competitionSlug, 'womens-odi-international');
    assert.equal(selectTeamSquad(squads, '', '')?.seasonLabel, '2023/24');
  });

  it('listU19Cohorts separates Men’s and Women’s cohorts with real PlayerCareerSummary rows (Bug 4)', async () => {
    const cohorts = await repo.listU19Cohorts();
    assert.ok(cohorts.some((c) => c.gender === 'men'));
    assert.ok(cohorts.some((c) => c.gender === 'women'));
    const c2018 = await repo.getU19Cohort(2018, 'men');
    assert.ok(c2018);
    assert.equal(c2018.gender, 'men');
    assert.ok(c2018.totalPlayers > 0);
  });

  it('getLeaderboard sorts batting_avg DESC and bowling_avg ASC with nation filter', async () => {
    const batAvg = await repo.getLeaderboard({ format: 'all', metric: 'batting_avg', limit: 20 });
    assert.ok(batAvg.length > 1);
    for (let i = 1; i < batAvg.length; i += 1) {
      assert.ok((batAvg[i - 1].battingAvg ?? 0) >= (batAvg[i].battingAvg ?? 0));
    }

    const bowlAvg = await repo.getLeaderboard({ format: 'all', metric: 'bowling_avg', limit: 20 });
    assert.ok(bowlAvg.length > 1);
    for (let i = 1; i < bowlAvg.length; i += 1) {
      assert.ok((bowlAvg[i - 1].bowlingAvg ?? 9999) <= (bowlAvg[i].bowlingAvg ?? 9999));
    }

    const indOnly = await repo.getLeaderboard({ format: 'all', metric: 'runs', nation: 'IND' });
    assert.ok(indOnly.length > 0);
    assert.ok(indOnly.every((e) => e.nationalTeamCodes.includes('IND') || e.nationality === 'India'));
  });

  it('typeaheadSearch supports type filtering, limit clamping, <2 char guard, and returns slug', async () => {
    assert.deepEqual(await repo.typeaheadSearch('k'), []);
    const playersOnly = await repo.typeaheadSearch('kohli', { type: 'player', limit: 5 });
    assert.ok(playersOnly.length >= 1 && playersOnly.length <= 5);
    assert.ok(playersOnly.every((i) => i.type === 'player' && i.slug.length > 0));
    assert.ok(playersOnly.some((i) => i.slug === 'virat-kohli'));

    const compsOnly = await repo.typeaheadSearch('indian', { type: 'competition', limit: 3 });
    assert.ok(compsOnly.length >= 1 && compsOnly.length <= 3);
    assert.ok(compsOnly.every((i) => i.type === 'competition'));
  });

  it('computeFormatCareerFromStints aggregates cricket base-6 overs properly', () => {
    const rows = computeFormatCareerFromStints([
      {
        competitionSlug: 'ipl',
        competitionName: 'IPL',
        competitionShortName: 'IPL',
        teamSlug: 'mi',
        teamName: 'MI',
        seasonLabel: '2023',
        seasonStartYear: 2023,
        format: 'franchise_t20',
        tierLevel: 1,
        coverageStatus: 'full_stats',
        matches: 10,
        oversBowled: 30.4,
        wickets: 12,
        economy: 7.5,
        sourceId: 'cricsheet',
      },
      {
        competitionSlug: 'ipl',
        competitionName: 'IPL',
        competitionShortName: 'IPL',
        teamSlug: 'mi',
        teamName: 'MI',
        seasonLabel: '2024',
        seasonStartYear: 2024,
        format: 'franchise_t20',
        tierLevel: 1,
        coverageStatus: 'full_stats',
        matches: 10,
        oversBowled: 20.4,
        wickets: 10,
        economy: 7.5,
        sourceId: 'cricsheet',
      },
    ]);
    assert.equal(rows.length, 1);
    // 30.4 (184 balls) + 20.4 (124 balls) = 308 balls = 51.2 overs!
    assert.equal(rows[0].oversBowled, 51.2);
    assert.equal(rows[0].wickets, 22);
  });

  it('getTeamBySlug returns true unfiltered TeamAlumniStats even when pageSize=1 (Defect 1)', async () => {
    const full = await repo.getTeamBySlug('mumbai-indians', { page: 1, pageSize: 50 });
    const page1 = await repo.getTeamBySlug('mumbai-indians', { page: 1, pageSize: 1 });
    assert.ok(full && page1);
    assert.equal(page1.alumni.items.length, 1);
    assert.equal(page1.alumni.total, full.alumni.total);
    assert.ok(full.alumni.total > 1);
    assert.deepEqual(page1.stats, full.stats);
    assert.ok(page1.stats.internationalGraduates > 1);
    assert.ok(page1.stats.testGraduates > 1);
    assert.ok(page1.stats.franchiseGraduates > 1);
  });

  it('listNationDirectory and getNationByCode return identical playerCount, womenCount, and allFormatCount (Defect 2)', async () => {
    const dir = await repo.listNationDirectory();
    assert.ok(dir.length > 12);
    for (const entry of dir) {
      const detail = await repo.getNationByCode(entry.code);
      assert.ok(detail, `Expected nation detail for ${entry.code}`);
      assert.equal(detail.nation.playerCount, entry.playerCount);
      assert.equal(detail.players.total, entry.playerCount);
      assert.equal(detail.nation.womenCount, entry.womenCount);
      assert.equal(detail.nation.allFormatCount, entry.allFormatCount);
    }
  });

  it('listCities and typeaheadSearch match diacritic/accented city queries via slug normalization (Defect 3)', async () => {
    const listed = await repo.listCities({ q: 'Mumbāi' });
    assert.ok(listed.cities.items.some((c) => c.slug === 'mumbai'));

    const typeahead = await repo.typeaheadSearch('Mumbāi', { type: 'city', limit: 5 });
    assert.ok(typeahead.some((i) => i.type === 'city' && i.slug === 'mumbai'));

    const accentedDelhi = await repo.typeaheadSearch('Délhi', { type: 'city', limit: 5 });
    assert.ok(accentedDelhi.some((i) => i.type === 'city' && i.slug === 'delhi'));
  });

  it('typeaheadSearch ranks exact full-name and direct name substring matches ahead of nationality-only matches (Defect 4)', async () => {
    const exact = await repo.typeaheadSearch('virat kohli', { type: 'player', limit: 5 });
    assert.equal(exact[0]?.slug, 'virat-kohli');

    const surname = await repo.typeaheadSearch('kohli', { type: 'player', limit: 5 });
    assert.equal(surname[0]?.slug, 'virat-kohli');

    const perry = await repo.typeaheadSearch('perry', { type: 'player', limit: 5 });
    assert.equal(perry[0]?.slug, 'ellyse-perry');
  });

  it('enforces U19 year bounds and XSS city-slug parity with PostgresCricketRepository', async () => {
    assert.equal(await repo.getU19Cohort(99999, 'men'), null);
    assert.equal(await repo.getU19Cohort(2018.5, 'men'), null);
    assert.equal(await repo.getU19Cohort(-40000, 'men'), null);

    assert.deepEqual(await repo.typeaheadSearch('<mumbai>', { type: 'city', limit: 5 }), []);
    assert.deepEqual(await repo.typeaheadSearch('"><script>alert(1)</script>', { type: 'all', limit: 10 }), []);
  });

  it('maintains exact NUL-byte parity with PostgresCricketRepository across lookups and filters', async () => {
    assert.equal(await repo.getCityBySlug('mumbai\0'), null);
    assert.equal(await repo.getPlayerBySlug('virat\0kohli'), null);
    assert.equal(await repo.getTeamBySlug('mumbai\0indians'), null);
    assert.deepEqual(await repo.getTeamSeasonBreakdown('mumbai\0indians'), {
      seasons: [],
      honors: [],
    });
    assert.equal(await repo.getCompetitionBySlug('indian-premier-league\0'), null);
    assert.equal(await repo.getCompetitionSeason('indian-premier-league', '2024\0'), null);
    assert.equal(await repo.getNationByCode('IN\0'), null);
    assert.equal(await repo.getHonorsBySlug('world-cup-winners\0'), null);
    assert.equal(await repo.getPathwayBySlug('u19-world-cup-to-test\0'), null);
    assert.equal(await repo.getArchetypeBySlug('all-rounders\0'), null);
    assert.equal(await repo.getU19Cohort(2018, 'men\0' as any), null);
    assert.deepEqual(await repo.getRelatedPlayers('virat\0kohli'), []);

    const honorFiltered = await repo.getHonorsBySlug('world-cup-winners', { q: 'a\0b' });
    assert.ok(honorFiltered);
    assert.equal(honorFiltered.recipients.total, 0);
    assert.deepEqual(honorFiltered.recipients.items, []);

    assert.deepEqual(await repo.search('virat\0kohli'), {
      query: 'virat\0kohli',
      players: [],
      competitions: [],
      teams: [],
      nations: [],
    });
    assert.deepEqual(await repo.typeaheadSearch('virat\0kohli'), []);
    assert.equal((await repo.listPlayersFiltered({ q: 'virat\0' })).total, 0);
    assert.equal((await repo.listPlayersFiltered({ nation: 'IND\0' })).total, 0);
    assert.deepEqual(await repo.listTeams(['franchise\0' as any]), []);
    assert.equal((await repo.listTeamsPaginated({ q: 'mumbai\0' })).teams.total, 0);
    assert.equal((await repo.listTeamsPaginated({ country: 'India\0' })).teams.total, 0);
    assert.equal((await repo.listSchoolsDirectory({ q: 'a\0b' })).schools.total, 0);
    assert.equal((await repo.listCities({ q: 'mumbai\0' })).cities.total, 0);
    assert.deepEqual(await repo.getLeaderboard({ nation: 'IND\0' }), []);
    assert.equal((await repo.getGlobetrotters({ gender: 'men\0' as any })).total, 0);
    assert.equal((await repo.getMultiFormatAndDualNationals({ gender: 'women\0' as any })).allFormat.total, 0);
    assert.deepEqual(
      await repo.fetchPlayersCsvBatch({ lastTotalMatches: 100, lastSlug: 'a\0b' }),
      [],
    );
  });

  it('listCities rejects XSS/SQLi metachar queries for slug matching and getGlobetrotters clamps minLeagues to [1, 100]', async () => {
    const xssCities = await repo.listCities({ q: '<mumbai>' });
    assert.deepEqual(xssCities.cities.items, []);
    const scriptCities = await repo.listCities({ q: '"><script>alert(1)</script>' });
    assert.deepEqual(scriptCities.cities.items, []);
    const legitCity = await repo.listCities({ q: 'Mumbāi' });
    assert.ok(legitCity.cities.items.some((c) => c.slug === 'mumbai'));

    const min1 = await repo.getGlobetrotters({ minLeagues: 1 });
    const negClamped = await repo.getGlobetrotters({ minLeagues: -5 });
    const zeroClamped = await repo.getGlobetrotters({ minLeagues: 0 });
    assert.equal(negClamped.total, min1.total);
    assert.equal(zeroClamped.total, min1.total);

    const min3 = await repo.getGlobetrotters({ minLeagues: 3 });
    const nanDefault = await repo.getGlobetrotters({ minLeagues: Number.NaN });
    const floatTrunc = await repo.getGlobetrotters({ minLeagues: 3.9 });
    assert.equal(nanDefault.total, min3.total);
    assert.equal(floatTrunc.total, min3.total);

    const highClamped = await repo.getGlobetrotters({ minLeagues: 999999 });
    assert.equal(highClamped.total, 0);
  });

  it('listPlayersFiltered and getLeaderboard resolve ICC codes <-> country names with 100% getNationByCode parity (F-CHAL1-01)', async () => {
    const dir = await repo.listNationDirectory();
    for (const entry of dir) {
      const [byNationPage, byCode, byName] = await Promise.all([
        repo.getNationByCode(entry.code, { page: 1, pageSize: 200 }),
        repo.listPlayersFiltered({ nation: entry.code, page: 1, pageSize: 200 }),
        repo.listPlayersFiltered({ nation: entry.name, page: 1, pageSize: 200 }),
      ]);
      assert.ok(byNationPage, `Expected getNationByCode(${entry.code})`);
      assert.equal(
        byCode.total,
        byNationPage.players.total,
        `listPlayersFiltered(nation=${entry.code}) must match getNationByCode(${entry.code})`,
      );
      assert.equal(
        byName.total,
        byNationPage.players.total,
        `listPlayersFiltered(nation=${entry.name}) must match getNationByCode(${entry.code})`,
      );
    }

    // Dual-national reverse-mapping check: Ireland / South Africa / Singapore
    const ireByCode = await repo.listPlayersFiltered({ nation: 'IRE', pageSize: 50 });
    const ireByName = await repo.listPlayersFiltered({ nation: 'Ireland', pageSize: 50 });
    assert.ok(ireByCode.items.some((p) => p.slug === 'eoin-morgan'));
    assert.deepEqual(
      ireByName.items.map((p) => p.slug),
      ireByCode.items.map((p) => p.slug),
    );

    const saByCode = await repo.listPlayersFiltered({ nation: 'SA', pageSize: 50 });
    const saByName = await repo.listPlayersFiltered({ nation: 'South Africa', pageSize: 50 });
    assert.ok(saByCode.items.some((p) => p.slug === 'roelof-van-der-merwe'));
    assert.deepEqual(
      saByName.items.map((p) => p.slug),
      saByCode.items.map((p) => p.slug),
    );

    const sinByCode = await repo.listPlayersFiltered({ nation: 'SIN', pageSize: 50 });
    const sinByName = await repo.listPlayersFiltered({ nation: 'Singapore', pageSize: 50 });
    assert.ok(sinByCode.items.some((p) => p.slug === 'tim-david'));
    assert.deepEqual(
      sinByName.items.map((p) => p.slug),
      sinByCode.items.map((p) => p.slug),
    );

    // Leaderboard parity for code vs country name (including dual-nationals & Associates)
    for (const [code, name] of [
      ['ENG', 'England'],
      ['IND', 'India'],
      ['IRE', 'Ireland'],
      ['SA', 'South Africa'],
      ['WI', 'West Indies'],
      ['NEP', 'Nepal'],
      ['USA', 'United States'],
    ] as const) {
      const lbCode = await repo.getLeaderboard({ format: 'all', metric: 'runs', nation: code, limit: 100 });
      const lbName = await repo.getLeaderboard({ format: 'all', metric: 'runs', nation: name, limit: 100 });
      assert.deepEqual(
        lbName.map((e) => e.slug),
        lbCode.map((e) => e.slug),
        `Leaderboard mismatch between nation=${code} and nation=${name}`,
      );
    }

    // Unknown nation returns 0 results cleanly
    assert.equal((await repo.listPlayersFiltered({ nation: 'ZZZ' })).total, 0);
    assert.deepEqual(await repo.getLeaderboard({ nation: 'ZZZ' }), []);
  });

  it('hasFormatMatches excludes 0-match roster_only formatsPlayed entries and SeedCricketRepository enforces strict *_matches > 0 parity across all 7 formats (DEF-T4-04-01)', async () => {
    // Synthetic summary simulating a player with 0-match roster_only domestic/U19 stints in formatsPlayed
    const rosterOnlyLeakCandidate: PlayerCareerSummary = {
      slug: 'ms-dhoni-synthetic',
      fullName: 'MS Dhoni (Synthetic)',
      nationality: 'India',
      nationalTeamCodes: ['IND'],
      gender: 'men',
      role: 'wicketkeeper',
      isAllFormat: false,
      isAssociateBreakthrough: false,
      totalStints: 5,
      fullStatsStints: 3,
      matchdayStints: 0,
      formatsPlayed: ['test', 'odi', 't20i', 'first_class', 'list_a', 'franchise_t20', 'domestic_t20'],
      highestTierReached: 1,
      testMatches: 90,
      testRuns: 4876,
      testWickets: 0,
      odiMatches: 350,
      odiRuns: 10773,
      odiWickets: 1,
      t20iMatches: 0,
      t20iRuns: 0,
      t20iWickets: 0,
      firstClassMatches: 0,
      firstClassRuns: 0,
      firstClassWickets: 0,
      listAMatches: 0,
      listARuns: 0,
      listAWickets: 0,
      franchiseT20Matches: 264,
      franchiseT20Runs: 5243,
      franchiseT20Wickets: 0,
      domesticT20Matches: 0,
      domesticT20Runs: 0,
      domesticT20Wickets: 0,
      totalMatches: 704,
      totalRuns: 20892,
      totalWickets: 1,
      totalCatches: 400,
      totalStumpings: 195,
      hasCareerArchive: false,
      distinctT20Leagues: 1,
      distinctT20Countries: 1,
      t20LeagueCodes: ['IPL'],
      isDualNational: false,
      isIndexable: true,
      evidenceTier: 'A',
    };

    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'test'), true);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'odi'), true);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'franchise_t20'), true);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 't20i'), false);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'first_class'), false);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'list_a'), false);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'domestic_t20'), false);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'invalid_format'), false);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'toString'), false);
    assert.equal(hasFormatMatches(rosterOnlyLeakCandidate, 'first_class\0'), false);

    // Every player returned by listPlayersFiltered(format) must strictly have > 0 matches in that format
    for (const fmt of CANONICAL_FORMAT_ORDER) {
      const res = await repo.listPlayersFiltered({ format: fmt, page: 1, pageSize: 200 });
      assert.ok(
        res.items.every((p) => hasFormatMatches(p, fmt)),
        `listPlayersFiltered(format=${fmt}) returned a player with 0 matches in ${fmt}`,
      );
    }

    // 100% parity between listPlayersFiltered({ nation, format }) and getNationByCode(code, { format })
    const dir = await repo.listNationDirectory();
    for (const entry of dir) {
      for (const fmt of CANONICAL_FORMAT_ORDER) {
        const [nationDetail, filteredPlayers] = await Promise.all([
          repo.getNationByCode(entry.code, { format: fmt, page: 1, pageSize: 200 }),
          repo.listPlayersFiltered({ nation: entry.code, format: fmt, page: 1, pageSize: 200 }),
        ]);
        assert.ok(nationDetail, `Expected getNationByCode(${entry.code}, format=${fmt})`);
        assert.equal(
          nationDetail.players.total,
          filteredPlayers.total,
          `Parity mismatch for nation=${entry.code} format=${fmt}: nation=${nationDetail.players.total} vs players=${filteredPlayers.total}`,
        );
        assert.deepEqual(
          nationDetail.players.items.map((p) => p.slug),
          filteredPlayers.items.map((p) => p.slug),
          `Ordered slug mismatch for nation=${entry.code} format=${fmt}`,
        );
        assert.ok(
          nationDetail.players.items.every((p) => hasFormatMatches(p, fmt)),
          `getNationByCode(${entry.code}, format=${fmt}) returned a 0-match player`,
        );
      }
    }

    // Unknown and NUL-byte formats safely return 0 players in both methods
    for (const badFmt of ['bogus_format', 'toString', 'first_class\0'] as const) {
      const listRes = await repo.listPlayersFiltered({ format: badFmt as any });
      assert.equal(listRes.total, 0);
      assert.deepEqual(listRes.items, []);

      const nationRes = await repo.getNationByCode('IND', { format: badFmt as any });
      assert.ok(nationRes);
      assert.equal(nationRes.players.total, 0);
      assert.deepEqual(nationRes.players.items, []);
    }
  });
});
