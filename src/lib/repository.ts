import { Pool } from 'pg';
import {
  SEED_COMPETITIONS,
  SEED_NATIONS,
  SEED_PATHWAY_TEMPLATES,
  SEED_PLAYERS,
  SEED_TEAMS,
  U19_TOURNAMENT_META,
} from './seed-data';
import type {
  CompetitionRecord,
  CricketFormat,
  EvidenceTier,
  FeederRankingEntry,
  NationRecord,
  PaginatedPlayers,
  PathwayDefinition,
  PlayerCareerSummary,
  PlayerFilterOptions,
  PlayerRecord,
  SearchResults,
  SiteStats,
  TeamRecord,
  U19CohortSummary,
} from './types';

export function summarizePlayer(player: PlayerRecord): PlayerCareerSummary {
  const formatsSet = new Set<CricketFormat>();
  const t20Leagues = new Set<string>();
  const t20Countries = new Set<string>();
  const t20Codes = new Set<string>();

  const compCountryBySlug = new Map(SEED_COMPETITIONS.map((c) => [c.slug, c.country]));

  let highestTier = 5;
  let testMatches = 0, testRuns = 0, testWickets = 0;
  let odiMatches = 0, odiRuns = 0, odiWickets = 0;
  let t20iMatches = 0, t20iRuns = 0, t20iWickets = 0;
  let franchiseT20Matches = 0, franchiseT20Runs = 0, franchiseT20Wickets = 0;
  let fullStatsStints = 0;
  let matchdayStints = 0;

  for (const s of player.stints) {
    formatsSet.add(s.format);
    if (s.tierLevel < highestTier) highestTier = s.tierLevel;
    if (s.coverageStatus === 'full_stats') fullStatsStints += 1;
    if (s.coverageStatus === 'matchday_sheets') matchdayStints += 1;

    if (s.format === 'test') {
      testMatches += s.matches;
      testRuns += s.runs ?? 0;
      testWickets += s.wickets ?? 0;
    } else if (s.format === 'odi') {
      odiMatches += s.matches;
      odiRuns += s.runs ?? 0;
      odiWickets += s.wickets ?? 0;
    } else if (s.format === 't20i') {
      t20iMatches += s.matches;
      t20iRuns += s.runs ?? 0;
      t20iWickets += s.wickets ?? 0;
    } else if (s.format === 'franchise_t20') {
      franchiseT20Matches += s.matches;
      franchiseT20Runs += s.runs ?? 0;
      franchiseT20Wickets += s.wickets ?? 0;
      t20Leagues.add(s.competitionSlug);
      t20Codes.add(s.competitionShortName);
      const ctry = compCountryBySlug.get(s.competitionSlug);
      if (ctry) t20Countries.add(ctry);
    }
  }

  let evidenceTier: EvidenceTier = 'D';
  if (fullStatsStints >= 2) evidenceTier = 'A';
  else if (fullStatsStints >= 1 || matchdayStints >= 2) evidenceTier = 'B';
  else if (player.stints.length >= 1) evidenceTier = 'C';

  const isDualNational = player.nationalTeamCodes.length >= 2;
  const isAllFormat =
    player.isAllFormat || (testMatches > 0 && odiMatches > 0 && t20iMatches > 0);
  const assocCodes = new Set(['USA', 'NEP', 'NED', 'SCO', 'NAM', 'CAN', 'SIN', 'UAE', 'OMA', 'PNG', 'AFG', 'IRE']);
  const isAssociateBreakthrough =
    Boolean(player.isAssociateBreakthrough) ||
    (player.nationalTeamCodes.some((c) => assocCodes.has(c)) && franchiseT20Matches > 0);

  return {
    slug: player.slug,
    fullName: player.fullName,
    nationality: player.nationality,
    nationalTeamCodes: player.nationalTeamCodes,
    gender: player.gender,
    role: player.role,
    totalStints: player.stints.length,
    formatsPlayed: Array.from(formatsSet),
    highestTierReached: highestTier,
    testMatches,
    testRuns,
    testWickets,
    odiMatches,
    odiRuns,
    odiWickets,
    t20iMatches,
    t20iRuns,
    t20iWickets,
    franchiseT20Matches,
    franchiseT20Runs,
    franchiseT20Wickets,
    distinctT20Leagues: t20Leagues.size,
    distinctT20Countries: t20Countries.size,
    t20LeagueCodes: Array.from(t20Codes).sort(),
    evidenceTier,
    isIndexable: player.stints.length > 0,
    isAllFormat,
    isDualNational,
    isAssociateBreakthrough,
    originClubSlug: player.originClubSlug,
    originSchoolSlug: player.originSchoolSlug,
  };
}

export interface CricketRepository {
  getSiteStats(): Promise<SiteStats>;
  listPlayers(limit?: number, offset?: number): Promise<PlayerCareerSummary[]>;
  listPlayersFiltered(options?: PlayerFilterOptions): Promise<PaginatedPlayers>;
  listIndexablePlayerSlugs(page: number, pageSize?: number): Promise<string[]>;
  getPlayerBySlug(slug: string): Promise<{ player: PlayerRecord; summary: PlayerCareerSummary } | null>;
  listCompetitions(): Promise<CompetitionRecord[]>;
  getCompetitionBySlug(slug: string): Promise<{ competition: CompetitionRecord; alumni: PlayerCareerSummary[] } | null>;
  listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]>;
  getTeamBySlug(slug: string): Promise<{ team: TeamRecord; alumni: PlayerCareerSummary[] } | null>;
  listNations(): Promise<NationRecord[]>;
  getNationByCode(code: string): Promise<{ nation: NationRecord; players: PlayerCareerSummary[]; competitions: CompetitionRecord[]; teams: TeamRecord[] } | null>;
  listPathways(): Promise<PathwayDefinition[]>;
  getPathwayBySlug(slug: string): Promise<PathwayDefinition | null>;
  listU19Cohorts(): Promise<U19CohortSummary[]>;
  getU19Cohort(year: number): Promise<U19CohortSummary | null>;
  getGlobetrotters(minLeagues?: number): Promise<PlayerCareerSummary[]>;
  getMultiFormatAndDualNationals(): Promise<{ allFormat: PlayerCareerSummary[]; dualNationals: PlayerCareerSummary[] }>;
  getAssociateBreakthroughs(): Promise<{ players: PlayerCareerSummary[]; nations: NationRecord[] }>;
  getFeederRankings(): Promise<FeederRankingEntry[]>;
  search(query: string): Promise<SearchResults>;
}

export class SeedCricketRepository implements CricketRepository {
  private readonly summaries: PlayerCareerSummary[];
  private readonly playersBySlug: Map<string, PlayerRecord>;
  private readonly summaryBySlug: Map<string, PlayerCareerSummary>;

  constructor() {
    this.summaries = SEED_PLAYERS.map(summarizePlayer);
    this.playersBySlug = new Map(SEED_PLAYERS.map((p) => [p.slug, p]));
    this.summaryBySlug = new Map(this.summaries.map((s) => [s.slug, s]));
  }

  async getSiteStats(): Promise<SiteStats> {
    const indexable = this.summaries.filter((s) => s.isIndexable);
    return {
      dataBackend: 'pilot-seed',
      totalPlayers: SEED_PLAYERS.length,
      indexablePlayers: indexable.length,
      totalCompetitions: SEED_COMPETITIONS.length,
      totalTeams: SEED_TEAMS.length,
      totalNations: SEED_NATIONS.length,
      totalStints: SEED_PLAYERS.reduce((acc, p) => acc + p.stints.length, 0),
      allFormatCount: indexable.filter((s) => s.isAllFormat).length,
      globetrotterCount: indexable.filter((s) => s.distinctT20Leagues >= 4).length,
      associateCount: indexable.filter((s) => s.isAssociateBreakthrough).length,
    };
  }

  async listPlayers(limit = 100, offset = 0): Promise<PlayerCareerSummary[]> {
    return this.summaries.slice(offset, offset + limit);
  }

  async listPlayersFiltered(options: PlayerFilterOptions = {}): Promise<PaginatedPlayers> {
    const format = options.format ?? 'all';
    const gender = options.gender ?? 'all';
    const pageSize = Math.min(Math.max(options.pageSize ?? 50, 10), 200);
    const page = Math.max(options.page ?? 1, 1);

    let filtered = this.summaries.filter((s) => s.isIndexable);
    if (gender !== 'all') filtered = filtered.filter((s) => s.gender === gender);
    if (format === 'all_format') filtered = filtered.filter((s) => s.isAllFormat);
    else if (format === 'test') filtered = filtered.filter((s) => s.testMatches > 0);
    else if (format === 'odi') filtered = filtered.filter((s) => s.odiMatches > 0);
    else if (format === 't20i') filtered = filtered.filter((s) => s.t20iMatches > 0);
    else if (format === 'franchise_t20') filtered = filtered.filter((s) => s.franchiseT20Matches > 0);
    else if (format === 'associate') filtered = filtered.filter((s) => s.isAssociateBreakthrough);

    const total = filtered.length;
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const safePage = Math.min(page, totalPages);
    const start = (safePage - 1) * pageSize;

    return {
      items: filtered.slice(start, start + pageSize),
      total,
      page: safePage,
      pageSize,
      totalPages,
    };
  }

  async listIndexablePlayerSlugs(page: number, pageSize = 10000): Promise<string[]> {
    const indexable = this.summaries.filter((s) => s.isIndexable).map((s) => s.slug);
    const start = Math.max(0, page - 1) * pageSize;
    return indexable.slice(start, start + pageSize);
  }

  async getPlayerBySlug(slug: string): Promise<{ player: PlayerRecord; summary: PlayerCareerSummary } | null> {
    const player = this.playersBySlug.get(slug);
    if (!player) return null;
    const summary = this.summaryBySlug.get(slug) ?? summarizePlayer(player);
    return { player, summary };
  }

  async listCompetitions(): Promise<CompetitionRecord[]> {
    return SEED_COMPETITIONS;
  }

  async getCompetitionBySlug(slug: string): Promise<{ competition: CompetitionRecord; alumni: PlayerCareerSummary[] } | null> {
    const competition = SEED_COMPETITIONS.find((c) => c.slug === slug);
    if (!competition) return null;
    const alumni = SEED_PLAYERS
      .filter((p) => p.stints.some((s) => s.competitionSlug === slug))
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .sort((a, b) => (b.testMatches + b.odiMatches + b.franchiseT20Matches) - (a.testMatches + a.odiMatches + a.franchiseT20Matches));
    return { competition, alumni };
  }

  async listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]> {
    if (!types || types.length === 0) return SEED_TEAMS;
    const set = new Set(types);
    return SEED_TEAMS.filter((t) => set.has(t.teamType));
  }

  async getTeamBySlug(slug: string): Promise<{ team: TeamRecord; alumni: PlayerCareerSummary[] } | null> {
    const team = SEED_TEAMS.find((t) => t.slug === slug);
    if (!team) return null;
    const alumni = SEED_PLAYERS
      .filter(
        (p) =>
          p.originClubSlug === slug ||
          p.originSchoolSlug === slug ||
          p.stints.some((s) => s.teamSlug === slug),
      )
      .map((p) => this.summaryBySlug.get(p.slug)!);
    return { team, alumni };
  }

  async listNations(): Promise<NationRecord[]> {
    return SEED_NATIONS;
  }

  async getNationByCode(code: string) {
    const upper = code.toUpperCase();
    const nation = SEED_NATIONS.find((n) => n.code.toUpperCase() === upper);
    if (!nation) return null;
    const players = this.summaries.filter(
      (p) =>
        p.isIndexable &&
        (p.nationalTeamCodes.includes(upper) ||
          p.nationality.toLowerCase() === nation.name.toLowerCase()),
    );
    const competitions = SEED_COMPETITIONS.filter(
      (c) => c.country.toLowerCase() === nation.name.toLowerCase(),
    );
    const teams = SEED_TEAMS.filter(
      (t) => t.country.toLowerCase() === nation.name.toLowerCase(),
    );
    return { nation, players, competitions, teams };
  }

  async listPathways(): Promise<PathwayDefinition[]> {
    return SEED_PATHWAY_TEMPLATES.map((tpl) => {
      const graduates: PlayerCareerSummary[] = [];
      let totalYears = 0;
      let yearSamples = 0;

      for (const player of SEED_PLAYERS) {
        const fromStints = player.stints.filter((s) => s.competitionSlug === tpl.fromSlug);
        const toStints =
          tpl.slug === 'associate-t20i-to-franchise-t20'
            ? player.stints.filter((s) => s.format === 'franchise_t20')
            : player.stints.filter((s) => s.competitionSlug === tpl.toSlug);

        if (fromStints.length > 0 && toStints.length > 0) {
          graduates.push(this.summaryBySlug.get(player.slug)!);
          const minFrom = Math.min(...fromStints.map((s) => s.seasonStartYear));
          const minTo = Math.min(...toStints.map((s) => s.seasonStartYear));
          if (minTo >= minFrom) {
            totalYears += minTo - minFrom;
            yearSamples += 1;
          }
        }
      }

      return {
        ...tpl,
        avgYearsToStepUp: yearSamples > 0 ? Number((totalYears / yearSamples).toFixed(1)) : 2.5,
        graduates,
      };
    });
  }

  async getPathwayBySlug(slug: string): Promise<PathwayDefinition | null> {
    const all = await this.listPathways();
    return all.find((p) => p.slug === slug) ?? null;
  }

  async listU19Cohorts(): Promise<U19CohortSummary[]> {
    const years = Object.keys(U19_TOURNAMENT_META)
      .map(Number)
      .sort((a, b) => b - a);
    return years.map((year) => this.buildU19Cohort(year));
  }

  async getU19Cohort(year: number): Promise<U19CohortSummary | null> {
    if (!U19_TOURNAMENT_META[year]) return null;
    return this.buildU19Cohort(year);
  }

  private buildU19Cohort(year: number): U19CohortSummary {
    const meta = U19_TOURNAMENT_META[year] ?? { hostCountry: 'Global', winner: 'TBD' };
    const players = SEED_PLAYERS.filter((p) => p.u19WorldCupYears?.includes(year));
    let testDebuts = 0;
    let internationalDebuts = 0;
    let iplWplGraduates = 0;

    for (const p of players) {
      const s = this.summaryBySlug.get(p.slug)!;
      if (s.testMatches > 0) testDebuts += 1;
      if (s.testMatches > 0 || s.odiMatches > 0 || s.t20iMatches > 0) internationalDebuts += 1;
      if (p.stints.some((st) => st.competitionSlug === 'indian-premier-league' || st.competitionSlug === 'womens-premier-league')) {
        iplWplGraduates += 1;
      }
    }

    return {
      year,
      hostCountry: meta.hostCountry,
      winner: meta.winner,
      players,
      testDebuts,
      internationalDebuts,
      iplWplGraduates,
    };
  }

  async getGlobetrotters(minLeagues = 3): Promise<PlayerCareerSummary[]> {
    return this.summaries
      .filter((s) => s.isIndexable && s.distinctT20Leagues >= minLeagues)
      .sort((a, b) => b.distinctT20Leagues - a.distinctT20Leagues || b.franchiseT20Matches - a.franchiseT20Matches);
  }

  async getMultiFormatAndDualNationals() {
    const indexable = this.summaries.filter((s) => s.isIndexable);
    return {
      allFormat: indexable
        .filter((s) => s.isAllFormat)
        .sort((a, b) => (b.testMatches + b.odiMatches + b.t20iMatches) - (a.testMatches + a.odiMatches + a.t20iMatches)),
      dualNationals: indexable.filter((s) => s.isDualNational),
    };
  }

  async getAssociateBreakthroughs() {
    return {
      players: this.summaries.filter((s) => s.isIndexable && s.isAssociateBreakthrough),
      nations: SEED_NATIONS.filter((n) => n.status === 'associate'),
    };
  }

  async getFeederRankings(): Promise<FeederRankingEntry[]> {
    const feederTypes = new Set<TeamRecord['teamType']>([
      'grade_club',
      'school',
      'academy',
      'domestic_state',
      'county',
      'university',
    ]);
    const feeders = SEED_TEAMS.filter((t) => feederTypes.has(t.teamType));
    const entries: FeederRankingEntry[] = [];

    for (const team of feeders) {
      const alumni = SEED_PLAYERS
        .filter(
          (p) =>
            p.originClubSlug === team.slug ||
            p.originSchoolSlug === team.slug ||
            p.stints.some((s) => s.teamSlug === team.slug),
        )
        .map((p) => this.summaryBySlug.get(p.slug)!);

      if (alumni.length === 0) continue;

      entries.push({
        team,
        totalAlumni: alumni.length,
        internationalGraduates: alumni.filter((a) => a.testMatches > 0 || a.odiMatches > 0 || a.t20iMatches > 0).length,
        testGraduates: alumni.filter((a) => a.testMatches > 0).length,
        franchiseGraduates: alumni.filter((a) => a.franchiseT20Matches > 0).length,
        notableAlumni: alumni,
      });
    }

    return entries.sort(
      (a, b) =>
        b.internationalGraduates - a.internationalGraduates ||
        b.testGraduates - a.testGraduates ||
        b.totalAlumni - a.totalAlumni,
    );
  }

  async search(query: string): Promise<SearchResults> {
    const q = query.trim().toLowerCase();
    if (!q) {
      return { query, players: [], competitions: [], teams: [], nations: [] };
    }

    const players = this.summaries.filter(
      (p) =>
        p.fullName.toLowerCase().includes(q) ||
        p.nationality.toLowerCase().includes(q) ||
        p.nationalTeamCodes.some((c) => c.toLowerCase() === q) ||
        p.t20LeagueCodes.some((c) => c.toLowerCase().includes(q)),
    );
    const competitions = SEED_COMPETITIONS.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.shortName.toLowerCase().includes(q) ||
        c.country.toLowerCase().includes(q),
    );
    const teams = SEED_TEAMS.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        t.shortName.toLowerCase().includes(q) ||
        t.country.toLowerCase().includes(q) ||
        (t.region?.toLowerCase().includes(q) ?? false),
    );
    const nations = SEED_NATIONS.filter(
      (n) => n.name.toLowerCase().includes(q) || n.code.toLowerCase() === q,
    );

    return { query, players, competitions, teams, nations };
  }
}

/**
 * PostgreSQL-backed repository querying 001_core_schema.sql and 002_materialized_views.sql.
 * Gracefully falls back to SeedCricketRepository if a specific analytical table has not been populated yet.
 */
export class PostgresCricketRepository implements CricketRepository {
  private readonly pool: Pool;
  private readonly fallback: SeedCricketRepository;

  constructor(databaseUrl: string) {
    this.pool = new Pool({ connectionString: databaseUrl, max: 10 });
    this.fallback = new SeedCricketRepository();
  }

  async getSiteStats(): Promise<SiteStats> {
    try {
      const { rows } = await this.pool.query(`
        SELECT
          (SELECT COUNT(*)::int FROM persons) AS total_players,
          (SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable) AS indexable_players,
          (SELECT COUNT(*)::int FROM competitions) AS total_competitions,
          (SELECT COUNT(*)::int FROM teams) AS total_teams,
          (SELECT COUNT(*)::int FROM player_seasons) AS total_stints,
          (SELECT COUNT(*)::int FROM mv_all_format_players WHERE has_all_three_intl) AS all_format_count,
          (SELECT COUNT(*)::int FROM mv_t20_globetrotters WHERE distinct_t20_leagues >= 4) AS globetrotter_count,
          (SELECT COUNT(*)::int FROM mv_player_career_summary
           WHERE is_indexable
             AND national_team_codes && ARRAY['USA','NEP','NED','SCO','NAM','CAN','SIN','UAE','OMA','PNG','AFG','IRE']::TEXT[]
             AND franchise_t20_matches > 0) AS associate_count
      `);
      const r = rows[0];
      if (!r || Number(r.total_players) === 0) {
        return this.fallback.getSiteStats();
      }
      return {
        dataBackend: 'postgres',
        totalPlayers: Number(r.total_players),
        indexablePlayers: Number(r.indexable_players),
        totalCompetitions: Number(r.total_competitions),
        totalTeams: Number(r.total_teams),
        totalNations: SEED_NATIONS.length,
        totalStints: Number(r.total_stints),
        allFormatCount: Number(r.all_format_count),
        globetrotterCount: Number(r.globetrotter_count),
        associateCount: Number(r.associate_count),
      };
    } catch {
      return this.fallback.getSiteStats();
    }
  }

  async listPlayers(limit = 100, offset = 0): Promise<PlayerCareerSummary[]> {
    try {
      const { rows } = await this.pool.query(
        `SELECT * FROM mv_player_career_summary ORDER BY is_indexable DESC, test_matches DESC, franchise_t20_matches DESC LIMIT $1 OFFSET $2`,
        [limit, offset],
      );
      if (rows.length === 0) return this.fallback.listPlayers(limit, offset);
      return rows.map((r) => this.mapSummaryRow(r));
    } catch {
      return this.fallback.listPlayers(limit, offset);
    }
  }

  async listPlayersFiltered(options: PlayerFilterOptions = {}): Promise<PaginatedPlayers> {
    try {
      const format = options.format ?? 'all';
      const gender = options.gender ?? 'all';
      const pageSize = Math.min(Math.max(options.pageSize ?? 50, 10), 200);
      const page = Math.max(options.page ?? 1, 1);

      const where: string[] = ['is_indexable = TRUE'];
      const params: unknown[] = [];

      if (gender !== 'all') {
        params.push(gender);
        where.push(`gender = $${params.length}`);
      }
      if (format === 'all_format') {
        where.push('test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0');
      } else if (format === 'test') {
        where.push('test_matches > 0');
      } else if (format === 'odi') {
        where.push('odi_matches > 0');
      } else if (format === 't20i') {
        where.push('t20i_matches > 0');
      } else if (format === 'franchise_t20') {
        where.push('franchise_t20_matches > 0');
      } else if (format === 'associate') {
        where.push(
          `national_team_codes && ARRAY['USA','NEP','NED','SCO','NAM','CAN','SIN','UAE','OMA','PNG','AFG','IRE']::TEXT[] AND franchise_t20_matches > 0`,
        );
      }

      const whereSql = where.join(' AND ');
      const countRes = await this.pool.query(
        `SELECT COUNT(*)::int AS cnt FROM mv_player_career_summary WHERE ${whereSql}`,
        params,
      );
      const total = Number(countRes.rows[0]?.cnt ?? 0);
      if (total === 0) return this.fallback.listPlayersFiltered(options);

      const totalPages = Math.max(1, Math.ceil(total / pageSize));
      const safePage = Math.min(page, totalPages);
      const offset = (safePage - 1) * pageSize;

      const listParams = [...params, pageSize, offset];
      const { rows } = await this.pool.query(
        `SELECT * FROM mv_player_career_summary
         WHERE ${whereSql}
         ORDER BY (test_matches + odi_matches + t20i_matches + franchise_t20_matches) DESC, slug ASC
         LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
        listParams,
      );

      return {
        items: rows.map((r) => this.mapSummaryRow(r)),
        total,
        page: safePage,
        pageSize,
        totalPages,
      };
    } catch {
      return this.fallback.listPlayersFiltered(options);
    }
  }

  async listIndexablePlayerSlugs(page: number, pageSize = 10000): Promise<string[]> {
    try {
      const offset = Math.max(0, page - 1) * pageSize;
      const { rows } = await this.pool.query(
        `SELECT slug FROM mv_player_career_summary
         WHERE is_indexable = TRUE
         ORDER BY (test_matches + odi_matches + t20i_matches + franchise_t20_matches) DESC, slug ASC
         LIMIT $1 OFFSET $2`,
        [pageSize, offset],
      );
      if (rows.length === 0) return this.fallback.listIndexablePlayerSlugs(page, pageSize);
      return rows.map((r) => String(r.slug));
    } catch {
      return this.fallback.listIndexablePlayerSlugs(page, pageSize);
    }
  }

  async getPlayerBySlug(slug: string) {
    try {
      const { rows } = await this.pool.query(
        `SELECT p.*, oc.slug AS origin_club_slug, os.slug AS origin_school_slug
         FROM persons p
         LEFT JOIN teams oc ON oc.id = p.origin_club_id
         LEFT JOIN teams os ON os.id = p.origin_school_id
         WHERE p.slug = $1 LIMIT 1`,
        [slug],
      );
      if (rows.length === 0) return this.fallback.getPlayerBySlug(slug);
      const p = rows[0];
      const stintsRes = await this.pool.query(
        `SELECT ps.*, c.slug AS comp_slug, c.name AS comp_name, c.short_name AS comp_short, c.tier_level,
                cs.coverage_status, t.slug AS team_slug, t.name AS team_name
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN competition_seasons cs ON cs.id = ps.competition_season_id
         JOIN teams t ON t.id = ps.team_id
         WHERE ps.person_id = $1
         ORDER BY ps.season_start_year DESC`,
        [p.id],
      );
      const honorsRes = await this.pool.query(
        `SELECT * FROM player_honors WHERE person_id = $1 ORDER BY year DESC NULLS LAST`,
        [p.id],
      );
      const extRes = await this.pool.query(
        `SELECT source_id, external_id FROM person_external_ids WHERE person_id = $1`,
        [p.id],
      );
      const externalIds: PlayerRecord['externalIds'] = {};
      for (const e of extRes.rows) {
        if (e.source_id === 'cricsheet') externalIds.cricsheetId = e.external_id;
        if (e.source_id === 'wikidata') externalIds.wikidataId = e.external_id;
      }
      const record: PlayerRecord = {
        id: p.id,
        slug: p.slug,
        fullName: p.full_name,
        normalizedName: p.normalized_name,
        birthDate: p.birth_date ? String(p.birth_date).slice(0, 10) : undefined,
        birthCity: p.birth_city ?? undefined,
        birthRegion: p.birth_region ?? undefined,
        nationality: p.nationality,
        nationalTeamCodes: p.national_team_codes ?? [],
        gender: p.gender,
        role: p.role,
        battingHand: p.batting_hand ?? undefined,
        bowlingStyle: p.bowling_style ?? undefined,
        isAllFormat: Boolean(p.is_all_format),
        originClubSlug: p.origin_club_slug ?? undefined,
        originSchoolSlug: p.origin_school_slug ?? undefined,
        externalIds,
        pathwaySummary: `${p.full_name} (${p.nationality}) — verified multi-format cricket pathway profile.`,
        honors: honorsRes.rows.map((h) => ({
          honorType: h.honor_type,
          title: h.title,
          year: h.year ? Number(h.year) : undefined,
          teamOrNation: h.team_or_nation ?? p.nationality,
          capNumber: h.cap_number ? Number(h.cap_number) : undefined,
          sourceId: h.source_id ?? 'cricsheet',
        })),
        stints: stintsRes.rows.map((s) => ({
          competitionSlug: s.comp_slug,
          competitionName: s.comp_name,
          competitionShortName: s.comp_short ?? s.comp_name,
          teamSlug: s.team_slug,
          teamName: s.team_name,
          seasonLabel: s.season_label,
          seasonStartYear: Number(s.season_start_year),
          format: s.format,
          tierLevel: Number(s.tier_level) as 1 | 2 | 3 | 4 | 5,
          coverageStatus: s.coverage_status,
          matches: Number(s.matches),
          inningsBatted: s.innings_batted !== null ? Number(s.innings_batted) : undefined,
          runs: s.runs !== null ? Number(s.runs) : undefined,
          highestScore: s.highest_score ?? undefined,
          battingAvg: s.batting_avg !== null ? Number(s.batting_avg) : undefined,
          strikeRate: s.strike_rate !== null ? Number(s.strike_rate) : undefined,
          fifties: s.fifties !== null ? Number(s.fifties) : undefined,
          hundreds: s.hundreds !== null ? Number(s.hundreds) : undefined,
          oversBowled: s.overs_bowled !== null ? Number(s.overs_bowled) : undefined,
          wickets: s.wickets !== null ? Number(s.wickets) : undefined,
          bowlingAvg: s.bowling_avg !== null ? Number(s.bowling_avg) : undefined,
          economy: s.economy !== null ? Number(s.economy) : undefined,
          fiveWickets: s.five_wickets !== null ? Number(s.five_wickets) : undefined,
          sourceId: s.source_id ?? 'cricsheet',
          sourceUrl: s.source_url ?? undefined,
        })),
      };
      return { player: record, summary: summarizePlayer(record) };
    } catch {
      return this.fallback.getPlayerBySlug(slug);
    }
  }

  private mapSummaryRow(r: Record<string, unknown>, leagueCodes: string[] = []): PlayerCareerSummary {
    const teamCodes = Array.isArray(r.national_team_codes) ? (r.national_team_codes as string[]) : [];
    const testM = Number(r.test_matches ?? 0);
    const odiM = Number(r.odi_matches ?? 0);
    const t20iM = Number(r.t20i_matches ?? 0);
    const assocCodes = new Set(['USA', 'NEP', 'NED', 'SCO', 'NAM', 'CAN', 'SIN', 'UAE', 'OMA', 'PNG', 'AFG', 'IRE']);
    return {
      slug: String(r.slug),
      fullName: String(r.full_name),
      nationality: String(r.nationality ?? 'Unknown'),
      nationalTeamCodes: teamCodes,
      gender: (r.gender === 'women' ? 'women' : 'men') as PlayerCareerSummary['gender'],
      role: (r.role ?? 'all_rounder') as PlayerCareerSummary['role'],
      totalStints: Number(r.total_stints ?? 0),
      formatsPlayed: Array.isArray(r.formats_played) ? (r.formats_played as CricketFormat[]) : [],
      highestTierReached: Number(r.highest_tier_reached ?? 5),
      testMatches: testM,
      testRuns: Number(r.test_runs ?? 0),
      testWickets: Number(r.test_wickets ?? 0),
      odiMatches: odiM,
      odiRuns: Number(r.odi_runs ?? 0),
      odiWickets: Number(r.odi_wickets ?? 0),
      t20iMatches: t20iM,
      t20iRuns: Number(r.t20i_runs ?? 0),
      t20iWickets: Number(r.t20i_wickets ?? 0),
      franchiseT20Matches: Number(r.franchise_t20_matches ?? 0),
      franchiseT20Runs: Number(r.franchise_t20_runs ?? 0),
      franchiseT20Wickets: Number(r.franchise_t20_wickets ?? 0),
      distinctT20Leagues: Number(r.distinct_t20_leagues ?? 0),
      distinctT20Countries: Number(r.distinct_t20_countries ?? 0),
      t20LeagueCodes: leagueCodes,
      evidenceTier: (r.evidence_tier ?? 'D') as EvidenceTier,
      isIndexable: Boolean(r.is_indexable),
      isAllFormat: testM > 0 && odiM > 0 && t20iM > 0,
      isDualNational: teamCodes.length >= 2,
      isAssociateBreakthrough:
        teamCodes.some((c) => assocCodes.has(c)) && Number(r.franchise_t20_matches ?? 0) > 0,
    };
  }

  async listCompetitions(): Promise<CompetitionRecord[]> {
    try {
      const { rows: compRows } = await this.pool.query(
        `SELECT id, slug, name, short_name, format, gender, tier_level, country, governing_body, official_url, description_md
         FROM competitions ORDER BY tier_level ASC, name ASC`,
      );
      if (compRows.length === 0) return this.fallback.listCompetitions();

      const { rows: seasonRows } = await this.pool.query(
        `SELECT competition_id, season_label, season_start_year, coverage_status, matches_tracked, players_tracked, source_id, source_url
         FROM competition_seasons ORDER BY season_start_year DESC, season_label DESC`,
      );
      const seasonsByComp = new Map<string, CompetitionRecord['seasons']>();
      for (const s of seasonRows) {
        const list = seasonsByComp.get(s.competition_id) ?? [];
        list.push({
          seasonLabel: s.season_label,
          seasonStartYear: Number(s.season_start_year),
          coverageStatus: s.coverage_status,
          matchesTracked: Number(s.matches_tracked),
          playersTracked: Number(s.players_tracked),
          sourceId: s.source_id ?? 'cricsheet',
          sourceUrl: s.source_url ?? undefined,
        });
        seasonsByComp.set(s.competition_id, list);
      }

      return compRows.map((c) => ({
        id: c.id,
        slug: c.slug,
        name: c.name,
        shortName: c.short_name ?? c.name,
        format: c.format,
        gender: c.gender,
        tierLevel: Number(c.tier_level) as 1 | 2 | 3 | 4 | 5,
        country: c.country,
        governingBody: c.governing_body ?? 'ICC',
        officialUrl: c.official_url ?? undefined,
        description: c.description_md ?? `${c.name} (${c.country})`,
        seasons: seasonsByComp.get(c.id) ?? [],
      }));
    } catch {
      return this.fallback.listCompetitions();
    }
  }

  async getCompetitionBySlug(slug: string) {
    try {
      const all = await this.listCompetitions();
      const competition = all.find((c) => c.slug === slug);
      if (!competition) return this.fallback.getCompetitionBySlug(slug);

      const { rows } = await this.pool.query(
        `SELECT DISTINCT pcs.*
         FROM mv_player_career_summary pcs
         JOIN player_seasons ps ON ps.person_id = pcs.person_id
         WHERE ps.competition_id = $1
         ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.franchise_t20_matches) DESC
         LIMIT 100`,
        [competition.id],
      );
      return {
        competition,
        alumni: rows.map((r) => this.mapSummaryRow(r)),
      };
    } catch {
      return this.fallback.getCompetitionBySlug(slug);
    }
  }

  async listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]> {
    try {
      const query =
        types && types.length > 0
          ? { text: `SELECT * FROM teams WHERE team_type = ANY($1) ORDER BY name ASC`, values: [types] }
          : { text: `SELECT * FROM teams ORDER BY name ASC`, values: [] };
      const { rows } = await this.pool.query(query);
      if (rows.length === 0) return this.fallback.listTeams(types);
      return rows.map((t) => ({
        id: t.id,
        slug: t.slug,
        name: t.name,
        shortName: t.short_name ?? t.name.slice(0, 8),
        teamType: t.team_type,
        country: t.country,
        region: t.region ?? undefined,
        boardBody: t.board_body ?? undefined,
        foundedYear: t.founded_year ? Number(t.founded_year) : undefined,
        officialUrl: t.official_url ?? undefined,
        summary: `${t.name} (${t.country}) — tracked cricket squad & talent pathway node.`,
      }));
    } catch {
      return this.fallback.listTeams(types);
    }
  }

  async getTeamBySlug(slug: string) {
    try {
      const { rows } = await this.pool.query(`SELECT * FROM teams WHERE slug = $1 LIMIT 1`, [slug]);
      if (rows.length === 0) return this.fallback.getTeamBySlug(slug);
      const t = rows[0];
      const { rows: alumniRows } = await this.pool.query(
        `SELECT DISTINCT pcs.*
         FROM mv_player_career_summary pcs
         JOIN persons p ON p.id = pcs.person_id
         LEFT JOIN player_seasons ps ON ps.person_id = p.id
         WHERE ps.team_id = $1 OR p.origin_club_id = $1 OR p.origin_school_id = $1
         ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.franchise_t20_matches) DESC
         LIMIT 100`,
        [t.id],
      );
      return {
        team: {
          id: t.id,
          slug: t.slug,
          name: t.name,
          shortName: t.short_name ?? t.name.slice(0, 8),
          teamType: t.team_type,
          country: t.country,
          region: t.region ?? undefined,
          boardBody: t.board_body ?? undefined,
          foundedYear: t.founded_year ? Number(t.founded_year) : undefined,
          officialUrl: t.official_url ?? undefined,
          summary: `${t.name} (${t.country}) — verified roster & pathway alumni.`,
        },
        alumni: alumniRows.map((r) => this.mapSummaryRow(r)),
      };
    } catch {
      return this.fallback.getTeamBySlug(slug);
    }
  }

  async listNations() {
    return this.fallback.listNations();
  }

  async getNationByCode(code: string) {
    try {
      const upper = code.toUpperCase();
      const nation = SEED_NATIONS.find((n) => n.code.toUpperCase() === upper);
      if (!nation) return null;

      const [playerRes, allComps, teamRes] = await Promise.all([
        this.pool.query(
          `SELECT * FROM mv_player_career_summary
           WHERE is_indexable = TRUE
             AND ($1 = ANY(national_team_codes) OR LOWER(nationality) = LOWER($2))
           ORDER BY (test_matches + odi_matches + t20i_matches + franchise_t20_matches) DESC
           LIMIT 100`,
          [upper, nation.name],
        ),
        this.listCompetitions(),
        this.pool.query(
          `SELECT * FROM teams WHERE LOWER(country) = LOWER($1) ORDER BY name ASC LIMIT 80`,
          [nation.name],
        ),
      ]);

      if (playerRes.rows.length === 0) return this.fallback.getNationByCode(code);

      return {
        nation,
        players: playerRes.rows.map((r) => this.mapSummaryRow(r)),
        competitions: allComps.filter((c) => c.country.toLowerCase() === nation.name.toLowerCase()),
        teams: teamRes.rows.map((t) => ({
          id: t.id,
          slug: t.slug,
          name: t.name,
          shortName: t.short_name ?? t.name.slice(0, 8),
          teamType: t.team_type,
          country: t.country,
          region: t.region ?? undefined,
          boardBody: t.board_body ?? undefined,
          foundedYear: t.founded_year ? Number(t.founded_year) : undefined,
          summary: `${t.name} (${t.country})`,
        })),
      };
    } catch {
      return this.fallback.getNationByCode(code);
    }
  }

  async listPathways(): Promise<PathwayDefinition[]> {
    try {
      const results: PathwayDefinition[] = [];
      for (const tpl of SEED_PATHWAY_TEMPLATES) {
        const pw = await this.getPathwayBySlug(tpl.slug);
        if (pw) results.push(pw);
      }
      return results.length > 0 ? results : this.fallback.listPathways();
    } catch {
      return this.fallback.listPathways();
    }
  }

  async getPathwayBySlug(slug: string): Promise<PathwayDefinition | null> {
    try {
      const tpl = SEED_PATHWAY_TEMPLATES.find((t) => t.slug === slug);
      if (!tpl) return null;

      const isAssoc = slug === 'associate-t20i-to-franchise-t20';
      const gradQuery = isAssoc
        ? `SELECT pcs.*
           FROM mv_player_career_summary pcs
           WHERE pcs.is_indexable = TRUE
             AND pcs.national_team_codes && ARRAY['USA','NEP','NED','SCO','NAM','CAN','SIN','UAE','OMA','PNG','AFG','IRE']::TEXT[]
             AND pcs.franchise_t20_matches > 0
           ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC
           LIMIT 100`
        : `SELECT DISTINCT pcs.*
           FROM mv_player_career_summary pcs
           WHERE EXISTS (
             SELECT 1 FROM player_seasons ps1
             JOIN competitions c1 ON c1.id = ps1.competition_id
             WHERE ps1.person_id = pcs.person_id AND c1.slug = $1
           )
           AND EXISTS (
             SELECT 1 FROM player_seasons ps2
             JOIN competitions c2 ON c2.id = ps2.competition_id
             WHERE ps2.person_id = pcs.person_id AND c2.slug = $2
           )
           ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
           LIMIT 100`;

      const gradRes = isAssoc
        ? await this.pool.query(gradQuery)
        : await this.pool.query(gradQuery, [tpl.fromSlug, tpl.toSlug]);

      if (gradRes.rows.length === 0) return this.fallback.getPathwayBySlug(slug);

      let avgYears = 2.5;
      if (!isAssoc) {
        const mvRes = await this.pool.query(
          `SELECT avg_years_to_step_up FROM mv_competition_pathways WHERE from_slug = $1 AND to_slug = $2 LIMIT 1`,
          [tpl.fromSlug, tpl.toSlug],
        );
        if (mvRes.rows[0]?.avg_years_to_step_up !== undefined && mvRes.rows[0]?.avg_years_to_step_up !== null) {
          avgYears = Number(mvRes.rows[0].avg_years_to_step_up);
        }
      }

      return {
        ...tpl,
        avgYearsToStepUp: avgYears,
        graduates: gradRes.rows.map((r) => this.mapSummaryRow(r)),
      };
    } catch {
      return this.fallback.getPathwayBySlug(slug);
    }
  }

  async listU19Cohorts() {
    return this.fallback.listU19Cohorts();
  }

  async getU19Cohort(year: number) {
    return this.fallback.getU19Cohort(year);
  }

  async getGlobetrotters(minLeagues = 3): Promise<PlayerCareerSummary[]> {
    try {
      const { rows } = await this.pool.query(
        `SELECT g.league_codes, pcs.*
         FROM mv_t20_globetrotters g
         JOIN mv_player_career_summary pcs ON pcs.person_id = g.person_id
         WHERE g.distinct_t20_leagues >= $1
         ORDER BY g.distinct_t20_leagues DESC, g.franchise_t20_matches DESC
         LIMIT 100`,
        [minLeagues],
      );
      if (rows.length === 0) return this.fallback.getGlobetrotters(minLeagues);
      return rows.map((r) =>
        this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
      );
    } catch {
      return this.fallback.getGlobetrotters(minLeagues);
    }
  }

  async getMultiFormatAndDualNationals() {
    try {
      const { rows } = await this.pool.query(
        `SELECT af.has_all_three_intl, af.is_dual_national, pcs.*
         FROM mv_all_format_players af
         JOIN mv_player_career_summary pcs ON pcs.person_id = af.person_id
         ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches) DESC
         LIMIT 150`,
      );
      if (rows.length === 0) return this.fallback.getMultiFormatAndDualNationals();
      return {
        allFormat: rows.filter((r) => r.has_all_three_intl).map((r) => this.mapSummaryRow(r)),
        dualNationals: rows.filter((r) => r.is_dual_national).map((r) => this.mapSummaryRow(r)),
      };
    } catch {
      return this.fallback.getMultiFormatAndDualNationals();
    }
  }

  async getAssociateBreakthroughs() {
    try {
      const { rows } = await this.pool.query(
        `SELECT pcs.*,
                ARRAY_AGG(DISTINCT c.short_name ORDER BY c.short_name) FILTER (WHERE ps.format = 'franchise_t20') AS league_codes
         FROM mv_player_career_summary pcs
         LEFT JOIN player_seasons ps ON ps.person_id = pcs.person_id
         LEFT JOIN competitions c ON c.id = ps.competition_id
         WHERE pcs.is_indexable = TRUE
           AND pcs.national_team_codes && ARRAY['USA','NEP','NED','SCO','NAM','CAN','SIN','UAE','OMA','PNG','AFG','IRE']::TEXT[]
           AND pcs.franchise_t20_matches > 0
         GROUP BY pcs.person_id, pcs.slug, pcs.full_name, pcs.nationality, pcs.national_team_codes,
                  pcs.gender, pcs.role, pcs.total_stints, pcs.formats_played, pcs.highest_tier_reached,
                  pcs.test_matches, pcs.test_runs, pcs.test_wickets, pcs.odi_matches, pcs.odi_runs,
                  pcs.odi_wickets, pcs.t20i_matches, pcs.t20i_runs, pcs.t20i_wickets,
                  pcs.franchise_t20_matches, pcs.franchise_t20_runs, pcs.franchise_t20_wickets,
                  pcs.distinct_t20_leagues, pcs.distinct_t20_countries, pcs.evidence_tier, pcs.is_indexable
         ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC
         LIMIT 100`,
      );
      if (rows.length === 0) return this.fallback.getAssociateBreakthroughs();
      return {
        players: rows.map((r) =>
          this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
        ),
        nations: SEED_NATIONS.filter((n) => n.status === 'associate'),
      };
    } catch {
      return this.fallback.getAssociateBreakthroughs();
    }
  }

  async getFeederRankings(): Promise<FeederRankingEntry[]> {
    try {
      const { rows } = await this.pool.query(
        `SELECT ta.*, t.short_name, t.region, t.board_body, t.founded_year
         FROM mv_team_alumni ta
         JOIN teams t ON t.id = ta.team_id
         WHERE ta.team_type IN ('grade_club', 'school', 'academy', 'domestic_state', 'county', 'university')
           AND ta.total_alumni > 0
         ORDER BY ta.international_graduates DESC, ta.test_graduates DESC, ta.total_alumni DESC
         LIMIT 50`,
      );
      if (rows.length === 0) return this.fallback.getFeederRankings();

      const entries: FeederRankingEntry[] = [];
      for (const r of rows) {
        const { rows: alumniRows } = await this.pool.query(
          `SELECT DISTINCT pcs.*
           FROM mv_player_career_summary pcs
           JOIN persons p ON p.id = pcs.person_id
           LEFT JOIN player_seasons ps ON ps.person_id = p.id
           WHERE ps.team_id = $1 OR p.origin_club_id = $1 OR p.origin_school_id = $1
           ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.franchise_t20_matches) DESC
           LIMIT 5`,
          [r.team_id],
        );
        entries.push({
          team: {
            id: r.team_id,
            slug: r.team_slug,
            name: r.team_name,
            shortName: r.short_name ?? r.team_name.slice(0, 8),
            teamType: r.team_type,
            country: r.country,
            region: r.region ?? undefined,
            boardBody: r.board_body ?? undefined,
            foundedYear: r.founded_year ? Number(r.founded_year) : undefined,
            summary: `${r.team_name} (${r.country})`,
          },
          totalAlumni: Number(r.total_alumni),
          internationalGraduates: Number(r.international_graduates),
          testGraduates: Number(r.test_graduates),
          franchiseGraduates: Number(r.franchise_graduates),
          notableAlumni: alumniRows.map((a) => this.mapSummaryRow(a)),
        });
      }
      return entries;
    } catch {
      return this.fallback.getFeederRankings();
    }
  }

  async search(query: string): Promise<SearchResults> {
    try {
      const q = query.trim();
      if (!q) return { query, players: [], competitions: [], teams: [], nations: [] };

      const [playerRes, compRes, teamRes] = await Promise.all([
        this.pool.query(
          `SELECT pcs.*
           FROM mv_player_career_summary pcs
           JOIN persons p ON p.id = pcs.person_id
           WHERE p.full_name ILIKE $1 OR p.normalized_name % $2 OR p.nationality ILIKE $1
           ORDER BY pcs.is_indexable DESC, similarity(p.normalized_name, $2) DESC, pcs.test_matches DESC
           LIMIT 25`,
          [`%${q}%`, q.toLowerCase()],
        ),
        this.pool.query(
          `SELECT * FROM competitions WHERE name ILIKE $1 OR short_name ILIKE $1 OR country ILIKE $1 ORDER BY tier_level ASC LIMIT 15`,
          [`%${q}%`],
        ),
        this.pool.query(
          `SELECT * FROM teams WHERE name ILIKE $1 OR short_name ILIKE $1 OR country ILIKE $1 ORDER BY name ASC LIMIT 20`,
          [`%${q}%`],
        ),
      ]);

      const nations = SEED_NATIONS.filter(
        (n) => n.name.toLowerCase().includes(q.toLowerCase()) || n.code.toLowerCase() === q.toLowerCase(),
      );

      if (playerRes.rows.length === 0 && compRes.rows.length === 0 && teamRes.rows.length === 0 && nations.length === 0) {
        return this.fallback.search(query);
      }

      return {
        query,
        players: playerRes.rows.map((r) => this.mapSummaryRow(r)),
        competitions: compRes.rows.map((c) => ({
          id: c.id,
          slug: c.slug,
          name: c.name,
          shortName: c.short_name ?? c.name,
          format: c.format,
          gender: c.gender,
          tierLevel: Number(c.tier_level) as 1 | 2 | 3 | 4 | 5,
          country: c.country,
          governingBody: c.governing_body ?? 'ICC',
          description: c.description_md ?? c.name,
          seasons: [],
        })),
        teams: teamRes.rows.map((t) => ({
          id: t.id,
          slug: t.slug,
          name: t.name,
          shortName: t.short_name ?? t.name.slice(0, 8),
          teamType: t.team_type,
          country: t.country,
          region: t.region ?? undefined,
          foundedYear: t.founded_year ? Number(t.founded_year) : undefined,
          summary: `${t.name} (${t.country})`,
        })),
        nations,
      };
    } catch {
      return this.fallback.search(query);
    }
  }
}
