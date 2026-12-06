import { Pool } from 'pg';
import { ARCHETYPE_DEFINITIONS, slugifySegment } from './archetypes';
import {
  HONOR_CATEGORIES,
  SEED_COMPETITIONS,
  SEED_NATIONS,
  SEED_PATHWAY_TEMPLATES,
  SEED_PLAYERS,
  SEED_TEAMS,
  U19_TOURNAMENT_META,
} from './seed-data';
import type {
  ArchetypeDetail,
  ArchetypeSummary,
  CityDetail,
  CityDirectoryEntry,
  CompetitionRecord,
  CompetitionSeasonScorecard,
  CricketFormat,
  EvidenceTier,
  FeederRankingEntry,
  HonorCategorySummary,
  HonorRecipientEntry,
  LeaderboardEntry,
  LeaderboardFormat,
  LeaderboardOptions,
  NationDirectoryEntry,
  NationRecord,
  PaginatedPlayers,
  PathwayDefinition,
  PlayerCareerSummary,
  PlayerFilterOptions,
  PlayerRecord,
  RelatedPlayerLink,
  SchoolDirectoryEntry,
  SearchResults,
  SeasonPlayerStat,
  SeasonTeamEntry,
  SiteStats,
  TeamHonorEntry,
  TeamRecord,
  TeamSeasonBreakdown,
  TeamSeasonSquad,
  TypeaheadItem,
  U19CohortSummary,
  WomensCricketHubData,
} from './types';

const LEADERBOARD_COMP_MAP: Partial<Record<LeaderboardFormat, string>> = {
  ipl: 'indian-premier-league',
  wpl: 'womens-premier-league',
  bbl: 'big-bash-league',
  county: 'county-championship',
  shield: 'sheffield-shield',
};

function matchesEraYear(year: number, era: LeaderboardOptions['era']): boolean {
  if (!era || era === 'all') return true;
  if (era === '2020s') return year >= 2020;
  if (era === '2010s') return year >= 2010 && year <= 2019;
  if (era === '2000s') return year >= 2000 && year <= 2009;
  if (era === 'pre2000') return year < 2000;
  return true;
}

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
  getCompetitionSeason(compSlug: string, seasonSlug: string): Promise<CompetitionSeasonScorecard | null>;
  listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]>;
  getTeamBySlug(slug: string): Promise<{ team: TeamRecord; alumni: PlayerCareerSummary[] } | null>;
  getTeamSeasonBreakdown(teamSlug: string): Promise<TeamSeasonBreakdown>;
  listNations(): Promise<NationRecord[]>;
  listNationDirectory(): Promise<NationDirectoryEntry[]>;
  getNationByCode(code: string): Promise<{ nation: NationRecord; players: PlayerCareerSummary[]; competitions: CompetitionRecord[]; teams: TeamRecord[] } | null>;
  listPathways(): Promise<PathwayDefinition[]>;
  getPathwayBySlug(slug: string): Promise<PathwayDefinition | null>;
  listU19Cohorts(): Promise<U19CohortSummary[]>;
  getU19Cohort(year: number): Promise<U19CohortSummary | null>;
  getGlobetrotters(minLeagues?: number): Promise<PlayerCareerSummary[]>;
  getMultiFormatAndDualNationals(): Promise<{ allFormat: PlayerCareerSummary[]; dualNationals: PlayerCareerSummary[] }>;
  getAssociateBreakthroughs(): Promise<{ players: PlayerCareerSummary[]; nations: NationRecord[] }>;
  getFeederRankings(): Promise<FeederRankingEntry[]>;
  listHonorCategories(): Promise<HonorCategorySummary[]>;
  getHonorsBySlug(slug: string, limit?: number): Promise<{ category: HonorCategorySummary; recipients: HonorRecipientEntry[] } | null>;
  getWomensCricketHub(): Promise<WomensCricketHubData>;
  listSchoolsDirectory(options?: { country?: string; type?: 'all' | 'school' | 'university'; limit?: number }): Promise<{ schools: SchoolDirectoryEntry[]; countries: string[] }>;
  getRelatedPlayers(playerSlug: string, limit?: number): Promise<RelatedPlayerLink[]>;
  getLeaderboard(options?: LeaderboardOptions): Promise<LeaderboardEntry[]>;
  listCities(options?: { country?: string; limit?: number }): Promise<{ cities: CityDirectoryEntry[]; countries: string[] }>;
  getCityBySlug(slug: string): Promise<CityDetail | null>;
  listArchetypes(): Promise<ArchetypeSummary[]>;
  getArchetypeBySlug(slug: string, limit?: number): Promise<ArchetypeDetail | null>;
  typeaheadSearch(query: string): Promise<TypeaheadItem[]>;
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

  async listNationDirectory(): Promise<NationDirectoryEntry[]> {
    const indexable = this.summaries.filter((s) => s.isIndexable);
    return SEED_NATIONS.map((n) => {
      const matched = indexable.filter(
        (p) =>
          p.nationalTeamCodes.includes(n.code) ||
          p.nationality.toLowerCase() === n.name.toLowerCase(),
      );
      return {
        ...n,
        playerCount: matched.length,
        womenCount: matched.filter((p) => p.gender === 'women').length,
        allFormatCount: matched.filter((p) => p.isAllFormat).length,
      };
    });
  }

  async listHonorCategories(): Promise<HonorCategorySummary[]> {
    return HONOR_CATEGORIES.map((cat) => {
      const matchingPlayers = new Set<string>();
      let count = 0;
      for (const p of SEED_PLAYERS) {
        for (const h of p.honors) {
          if (h.honorType === cat.honorType) {
            count += 1;
            matchingPlayers.add(p.slug);
          }
        }
      }
      return {
        ...cat,
        count,
        uniquePlayers: matchingPlayers.size,
      };
    });
  }

  async getHonorsBySlug(slug: string, limit = 200) {
    const categories = await this.listHonorCategories();
    const category = categories.find((c) => c.slug === slug);
    if (!category) return null;
    const recipients: HonorRecipientEntry[] = [];
    for (const p of SEED_PLAYERS) {
      for (const h of p.honors) {
        if (h.honorType === category.honorType) {
          recipients.push({
            playerSlug: p.slug,
            playerName: p.fullName,
            nationality: p.nationality,
            gender: p.gender,
            title: h.title,
            year: h.year,
            teamOrNation: h.teamOrNation,
            capNumber: h.capNumber,
          });
        }
      }
    }
    recipients.sort((a, b) => (b.year ?? 0) - (a.year ?? 0));
    return { category, recipients: recipients.slice(0, limit) };
  }

  async getWomensCricketHub(): Promise<WomensCricketHubData> {
    const women = this.summaries.filter((s) => s.isIndexable && s.gender === 'women');
    return {
      totalWomen: women.length,
      allFormatWomen: women.filter((w) => w.isAllFormat),
      globetrotterWomen: women
        .filter((w) => w.distinctT20Leagues >= 2)
        .sort((a, b) => b.distinctT20Leagues - a.distinctT20Leagues || b.franchiseT20Matches - a.franchiseT20Matches),
      womensCompetitions: SEED_COMPETITIONS.filter((c) => c.gender === 'women'),
      womensU19Cohorts: [],
    };
  }

  async listSchoolsDirectory(options?: { country?: string; type?: 'all' | 'school' | 'university'; limit?: number }) {
    const typeFilter = options?.type ?? 'all';
    const countryFilter = (options?.country ?? '').trim().toLowerCase();
    const limit = options?.limit ?? 100;
    const schoolTeams = SEED_TEAMS.filter((t) =>
      typeFilter === 'all' ? t.teamType === 'school' || t.teamType === 'university' : t.teamType === typeFilter,
    );
    const countries = Array.from(new Set(schoolTeams.map((t) => t.country))).sort();
    const entries: SchoolDirectoryEntry[] = [];
    for (const t of schoolTeams) {
      if (countryFilter && t.country.toLowerCase() !== countryFilter) continue;
      const alumni = SEED_PLAYERS
        .filter((p) => p.originSchoolSlug === t.slug)
        .map((p) => this.summaryBySlug.get(p.slug)!);
      entries.push({
        slug: t.slug,
        name: t.name,
        teamType: t.teamType as 'school' | 'university',
        country: t.country,
        totalAlumni: alumni.length,
        internationalGraduates: alumni.filter((a) => a.testMatches > 0 || a.odiMatches > 0 || a.t20iMatches > 0).length,
        testGraduates: alumni.filter((a) => a.testMatches > 0).length,
        franchiseGraduates: alumni.filter((a) => a.franchiseT20Matches > 0).length,
        notableAlumni: alumni.slice(0, 4).map((a) => ({ slug: a.slug, fullName: a.fullName })),
      });
    }
    entries.sort((a, b) => b.totalAlumni - a.totalAlumni || a.name.localeCompare(b.name));
    return { schools: entries.slice(0, limit), countries };
  }

  async getRelatedPlayers(playerSlug: string, limit = 6): Promise<RelatedPlayerLink[]> {
    const target = this.playersBySlug.get(playerSlug);
    if (!target) return [];
    const links: RelatedPlayerLink[] = [];
    const seen = new Set<string>([playerSlug]);
    const targetTeams = new Set(target.stints.map((s) => s.teamSlug));

    for (const p of SEED_PLAYERS) {
      if (seen.has(p.slug) || p.stints.length === 0) continue;
      let reason = '';
      if (target.originSchoolSlug && p.originSchoolSlug === target.originSchoolSlug) {
        reason = 'Same cricket school';
      } else if (target.originClubSlug && p.originClubSlug === target.originClubSlug) {
        reason = 'Same origin club / academy';
      } else if (
        target.u19WorldCupYears?.length &&
        p.u19WorldCupYears?.some((y) => target.u19WorldCupYears?.includes(y))
      ) {
        const yr = p.u19WorldCupYears.find((y) => target.u19WorldCupYears?.includes(y));
        reason = `${yr} U19 World Cup cohort`;
      } else if (p.nationality === target.nationality && p.gender === target.gender) {
        const sharedTeam = p.stints.find((s) => targetTeams.has(s.teamSlug) && s.format === 'franchise_t20');
        reason = sharedTeam ? `${sharedTeam.teamName} & ${p.nationality} teammate` : `${p.nationality} international peer`;
      }
      if (reason) {
        seen.add(p.slug);
        links.push({
          slug: p.slug,
          fullName: p.fullName,
          nationality: p.nationality,
          role: p.role,
          connectionReason: reason,
        });
      }
      if (links.length >= limit) break;
    }
    return links;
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

  async getLeaderboard(options: LeaderboardOptions = {}): Promise<LeaderboardEntry[]> {
    const format = options.format ?? 'all';
    const metric = options.metric ?? 'runs';
    const gender = options.gender ?? 'all';
    const era = options.era ?? 'all';
    const limit = Math.min(Math.max(options.limit ?? 50, 10), 200);
    const compSlugFilter = LEADERBOARD_COMP_MAP[format];

    const entries: LeaderboardEntry[] = [];
    for (const p of SEED_PLAYERS) {
      if (gender !== 'all' && p.gender !== gender) continue;
      const summary = this.summaryBySlug.get(p.slug);
      if (!summary || !summary.isIndexable) continue;

      const matchingStints = p.stints.filter((s) => {
        if (!matchesEraYear(s.seasonStartYear, era)) return false;
        if (compSlugFilter) return s.competitionSlug === compSlugFilter;
        if (format === 'all') return true;
        return s.format === format;
      });
      if (matchingStints.length === 0) continue;

      const matches = matchingStints.reduce((acc, s) => acc + s.matches, 0);
      const runs = matchingStints.reduce((acc, s) => acc + (s.runs ?? 0), 0);
      const wickets = matchingStints.reduce((acc, s) => acc + (s.wickets ?? 0), 0);
      const dismissals = matchingStints.reduce((acc, s) => acc + (s.catches ?? 0) + (s.stumpings ?? 0), 0);
      const years = matchingStints.map((s) => s.seasonStartYear).filter((y) => y > 1800);

      entries.push({
        rank: 0,
        slug: p.slug,
        fullName: p.fullName,
        nationality: p.nationality,
        nationalTeamCodes: p.nationalTeamCodes,
        gender: p.gender,
        role: p.role,
        matches,
        runs,
        wickets,
        dismissals,
        firstYear: years.length ? Math.min(...years) : undefined,
        lastYear: years.length ? Math.max(...years) : undefined,
        distinctLeagues: summary.distinctT20Leagues,
        evidenceTier: summary.evidenceTier,
      });
    }

    entries.sort((a, b) => {
      const diff =
        metric === 'wickets'
          ? b.wickets - a.wickets
          : metric === 'matches'
            ? b.matches - a.matches
            : metric === 'dismissals'
              ? b.dismissals - a.dismissals
              : b.runs - a.runs;
      return diff || b.matches - a.matches || a.fullName.localeCompare(b.fullName);
    });

    return entries.slice(0, limit).map((e, idx) => ({ ...e, rank: idx + 1 }));
  }

  async listCities(options?: { country?: string; limit?: number }): Promise<{ cities: CityDirectoryEntry[]; countries: string[] }> {
    const countryFilter = (options?.country ?? '').trim().toLowerCase();
    const limit = options?.limit ?? 100;
    const bySlug = new Map<string, { city: string; country: string; region?: string; players: PlayerCareerSummary[] }>();

    for (const p of SEED_PLAYERS) {
      if (!p.birthCity) continue;
      const summary = this.summaryBySlug.get(p.slug);
      if (!summary || !summary.isIndexable) continue;
      const slug = slugifySegment(p.birthCity);
      if (!slug) continue;
      const existing = bySlug.get(slug) ?? {
        city: p.birthCity,
        country: p.nationality,
        region: p.birthRegion,
        players: [],
      };
      existing.players.push(summary);
      bySlug.set(slug, existing);
    }

    const allCountries = Array.from(new Set(Array.from(bySlug.values()).map((c) => c.country))).sort();
    const cities: CityDirectoryEntry[] = [];
    for (const [slug, group] of bySlug.entries()) {
      if (countryFilter && group.country.toLowerCase() !== countryFilter) continue;
      const sorted = [...group.players].sort(
        (a, b) =>
          b.testMatches + b.odiMatches + b.t20iMatches + b.franchiseT20Matches -
          (a.testMatches + a.odiMatches + a.t20iMatches + a.franchiseT20Matches),
      );
      cities.push({
        slug,
        city: group.city,
        country: group.country,
        region: group.region,
        totalPlayers: sorted.length,
        womenPlayers: sorted.filter((p) => p.gender === 'women').length,
        testPlayers: sorted.filter((p) => p.testMatches > 0).length,
        internationalPlayers: sorted.filter((p) => p.testMatches > 0 || p.odiMatches > 0 || p.t20iMatches > 0).length,
        franchisePlayers: sorted.filter((p) => p.franchiseT20Matches > 0).length,
        notablePlayers: sorted.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
      });
    }

    cities.sort((a, b) => b.totalPlayers - a.totalPlayers || b.testPlayers - a.testPlayers || a.city.localeCompare(b.city));
    return { cities: cities.slice(0, limit), countries: allCountries };
  }

  async getCityBySlug(slug: string): Promise<CityDetail | null> {
    const { cities } = await this.listCities({ limit: 500 });
    const entry = cities.find((c) => c.slug === slug);
    if (!entry) return null;

    const players = SEED_PLAYERS.filter((p) => p.birthCity && slugifySegment(p.birthCity) === slug)
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .filter((s) => Boolean(s) && s.isIndexable)
      .sort(
        (a, b) =>
          b.testMatches + b.odiMatches + b.t20iMatches + b.franchiseT20Matches -
          (a.testMatches + a.odiMatches + a.t20iMatches + a.franchiseT20Matches),
      );

    const localSchoolsAndClubs = SEED_TEAMS.filter(
      (t) =>
        ['grade_club', 'school', 'university', 'academy'].includes(t.teamType) &&
        (t.country.toLowerCase() === entry.country.toLowerCase() ||
          (t.region && entry.region && t.region.toLowerCase() === entry.region.toLowerCase())),
    ).slice(0, 12);

    return { entry, players, localSchoolsAndClubs };
  }

  async getCompetitionSeason(compSlug: string, seasonSlug: string): Promise<CompetitionSeasonScorecard | null> {
    const competition = SEED_COMPETITIONS.find((c) => c.slug === compSlug);
    if (!competition) return null;

    const sortedSeasons = [...competition.seasons].sort((a, b) => b.seasonStartYear - a.seasonStartYear);
    const allSeasonLinks = sortedSeasons.map((s) => ({
      seasonLabel: s.seasonLabel,
      seasonSlug: slugifySegment(s.seasonLabel),
    }));
    const idx = allSeasonLinks.findIndex((s) => s.seasonSlug === seasonSlug);
    if (idx === -1) return null;

    const season = sortedSeasons[idx];
    const allPlayers: SeasonPlayerStat[] = [];
    const teamMap = new Map<string, SeasonTeamEntry>();

    for (const p of SEED_PLAYERS) {
      for (const s of p.stints) {
        if (s.competitionSlug === compSlug && slugifySegment(s.seasonLabel) === seasonSlug) {
          allPlayers.push({
            slug: p.slug,
            fullName: p.fullName,
            nationality: p.nationality,
            teamSlug: s.teamSlug,
            teamName: s.teamName,
            role: p.role,
            matches: s.matches,
            runs: s.runs ?? 0,
            wickets: s.wickets ?? 0,
            dismissals: (s.catches ?? 0) + (s.stumpings ?? 0),
          });
          const tEntry = teamMap.get(s.teamSlug) ?? {
            teamSlug: s.teamSlug,
            teamName: s.teamName,
            playersCount: 0,
            totalRuns: 0,
            totalWickets: 0,
          };
          tEntry.playersCount += 1;
          tEntry.totalRuns += s.runs ?? 0;
          tEntry.totalWickets += s.wickets ?? 0;
          teamMap.set(s.teamSlug, tEntry);
        }
      }
    }

    const topBatters = [...allPlayers].sort((a, b) => b.runs - a.runs || b.matches - a.matches).slice(0, 20);
    const topBowlers = [...allPlayers].sort((a, b) => b.wickets - a.wickets || b.matches - a.matches).slice(0, 20);

    return {
      competition,
      seasonLabel: season.seasonLabel,
      seasonSlug,
      seasonStartYear: season.seasonStartYear,
      coverageStatus: season.coverageStatus,
      matchesTracked: season.matchesTracked,
      playersTracked: season.playersTracked,
      sourceId: season.sourceId,
      prevSeasonSlug: allSeasonLinks[idx + 1]?.seasonSlug,
      nextSeasonSlug: allSeasonLinks[idx - 1]?.seasonSlug,
      allSeasonLinks,
      teams: Array.from(teamMap.values()).sort((a, b) => b.playersCount - a.playersCount),
      topBatters,
      topBowlers,
      allPlayers: [...allPlayers].sort((a, b) => b.matches - a.matches || b.runs - a.runs),
    };
  }

  async getTeamSeasonBreakdown(teamSlug: string): Promise<TeamSeasonBreakdown> {
    const team = SEED_TEAMS.find((t) => t.slug === teamSlug);
    if (!team) return { seasons: [], honors: [] };

    const seasonMap = new Map<string, TeamSeasonSquad>();
    const honorMap = new Map<string, TeamHonorEntry>();

    for (const p of SEED_PLAYERS) {
      for (const s of p.stints) {
        if (s.teamSlug !== teamSlug) continue;
        const key = `${s.competitionSlug}::${s.seasonLabel}`;
        const existing = seasonMap.get(key) ?? {
          seasonLabel: s.seasonLabel,
          seasonStartYear: s.seasonStartYear,
          competitionSlug: s.competitionSlug,
          competitionName: s.competitionName,
          competitionShortName: s.competitionShortName,
          players: [],
        };
        existing.players.push({
          slug: p.slug,
          fullName: p.fullName,
          nationality: p.nationality,
          teamSlug: s.teamSlug,
          teamName: s.teamName,
          role: p.role,
          matches: s.matches,
          runs: s.runs ?? 0,
          wickets: s.wickets ?? 0,
          dismissals: (s.catches ?? 0) + (s.stumpings ?? 0),
        });
        seasonMap.set(key, existing);
      }

      for (const h of p.honors) {
        if (h.teamOrNation.toLowerCase() === team.name.toLowerCase()) {
          const key = `${h.title}::${h.year ?? 0}`;
          const existing = honorMap.get(key) ?? {
            title: h.title,
            year: h.year,
            honorType: h.honorType,
            recipientsCount: 0,
          };
          existing.recipientsCount += 1;
          honorMap.set(key, existing);
        }
      }
    }

    const seasons = Array.from(seasonMap.values())
      .map((sq) => ({
        ...sq,
        players: sq.players.sort((a, b) => b.matches - a.matches || b.runs - a.runs),
      }))
      .sort((a, b) => b.seasonStartYear - a.seasonStartYear || a.competitionName.localeCompare(b.competitionName));

    const honors = Array.from(honorMap.values()).sort((a, b) => (b.year ?? 0) - (a.year ?? 0));
    return { seasons, honors };
  }

  async listArchetypes(): Promise<ArchetypeSummary[]> {
    return ARCHETYPE_DEFINITIONS.map((def) => {
      const matched = SEED_PLAYERS.filter((p) => {
        const s = this.summaryBySlug.get(p.slug);
        return Boolean(s?.isIndexable) && def.matchesSeed(p);
      });
      return {
        slug: def.slug,
        name: def.name,
        category: def.category,
        description: def.description,
        filterRule: def.filterRule,
        playerCount: matched.length,
        womenCount: matched.filter((p) => p.gender === 'women').length,
        topExamples: matched.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
      };
    });
  }

  async getArchetypeBySlug(slug: string, limit = 100): Promise<ArchetypeDetail | null> {
    const def = ARCHETYPE_DEFINITIONS.find((d) => d.slug === slug);
    if (!def) return null;
    const matched = SEED_PLAYERS.filter((p) => {
      const s = this.summaryBySlug.get(p.slug);
      return Boolean(s?.isIndexable) && def.matchesSeed(p);
    });
    const players = matched
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .sort(
        (a, b) =>
          b.testMatches + b.odiMatches + b.t20iMatches + b.franchiseT20Matches -
          (a.testMatches + a.odiMatches + a.t20iMatches + a.franchiseT20Matches),
      );
    return {
      archetype: {
        slug: def.slug,
        name: def.name,
        category: def.category,
        description: def.description,
        filterRule: def.filterRule,
        playerCount: players.length,
        womenCount: players.filter((p) => p.gender === 'women').length,
        topExamples: players.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
      },
      players: players.slice(0, limit),
    };
  }

  async typeaheadSearch(query: string): Promise<TypeaheadItem[]> {
    const q = query.trim().toLowerCase();
    if (q.length < 2) return [];

    const [res, cityDir] = await Promise.all([this.search(q), this.listCities({ limit: 100 })]);
    const items: TypeaheadItem[] = [];

    for (const p of res.players.slice(0, 6)) {
      items.push({
        type: 'player',
        label: p.fullName,
        sublabel: `${p.nationality} · ${p.gender === 'women' ? 'Women’s' : 'Men’s'} · ${p.role.replace('_', ' ')}`,
        href: `/players/${p.slug}`,
      });
    }
    for (const c of res.competitions.slice(0, 3)) {
      items.push({
        type: 'competition',
        label: c.name,
        sublabel: `${c.shortName} · ${c.country}`,
        href: `/competitions/${c.slug}`,
      });
    }
    for (const t of res.teams.slice(0, 4)) {
      const isSchoolOrClub = ['school', 'university', 'grade_club', 'academy'].includes(t.teamType);
      items.push({
        type: isSchoolOrClub ? 'school' : 'team',
        label: t.name,
        sublabel: `${t.country} · ${t.teamType.replace('_', ' ')}`,
        href: isSchoolOrClub ? `/clubs/${t.slug}` : `/teams/${t.slug}`,
      });
    }
    for (const n of res.nations.slice(0, 2)) {
      items.push({
        type: 'nation',
        label: `${n.name} (${n.code})`,
        sublabel: n.status === 'full_member' ? 'ICC Full Member' : 'ICC Associate Nation',
        href: `/nations/${n.code.toLowerCase()}`,
      });
    }
    for (const ct of cityDir.cities.filter((c) => c.city.toLowerCase().includes(q)).slice(0, 2)) {
      items.push({
        type: 'city',
        label: ct.city,
        sublabel: `${ct.country} · ${ct.totalPlayers} tracked cricketers`,
        href: `/cities/${ct.slug}`,
      });
    }

    return items.slice(0, 15);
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

  async listNations(): Promise<NationRecord[]> {
    const dir = await this.listNationDirectory();
    return dir;
  }

  async listNationDirectory(): Promise<NationDirectoryEntry[]> {
    try {
      const { rows } = await this.pool.query(
        `WITH code_counts AS (
           SELECT
             code,
             COUNT(DISTINCT person_id)::int AS player_count,
             COUNT(DISTINCT person_id) FILTER (WHERE gender = 'women')::int AS women_count,
             COUNT(DISTINCT person_id) FILTER (WHERE test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0)::int AS all_format_count,
             (ARRAY_AGG(nationality ORDER BY (test_matches + odi_matches + t20i_matches) DESC))[1] AS sample_name
           FROM mv_player_career_summary, UNNEST(national_team_codes) AS code
           WHERE is_indexable = TRUE
           GROUP BY code
         )
         SELECT * FROM code_counts ORDER BY player_count DESC, code ASC`,
      );
      if (rows.length === 0) return this.fallback.listNationDirectory();

      const seedByCode = new Map(SEED_NATIONS.map((n) => [n.code.toUpperCase(), n]));
      const entries: NationDirectoryEntry[] = [];
      const seen = new Set<string>();

      for (const r of rows) {
        const code = String(r.code).toUpperCase();
        if (!code || code.length < 2 || code.length > 4) continue;
        seen.add(code);
        const seed = seedByCode.get(code);
        const name = seed?.name ?? (r.sample_name && r.sample_name !== 'Unknown' ? String(r.sample_name) : code);
        entries.push({
          code,
          name,
          status: seed?.status ?? 'associate',
          region: seed?.region ?? 'Global ICC',
          boardName: seed?.boardName ?? `${name} Cricket Board`,
          testStatusYear: seed?.testStatusYear,
          summary:
            seed?.summary ??
            `${name} (${code}) — ICC Associate Nation tracked across international T20I/ODI and global franchise pathways.`,
          playerCount: Number(r.player_count),
          womenCount: Number(r.women_count),
          allFormatCount: Number(r.all_format_count),
        });
      }

      for (const s of SEED_NATIONS) {
        if (!seen.has(s.code.toUpperCase())) {
          entries.push({ ...s, playerCount: 0, womenCount: 0, allFormatCount: 0 });
        }
      }

      return entries.sort((a, b) => {
        if (a.status !== b.status) return a.status === 'full_member' ? -1 : 1;
        return b.playerCount - a.playerCount || a.name.localeCompare(b.name);
      });
    } catch {
      return this.fallback.listNationDirectory();
    }
  }

  async getNationByCode(code: string) {
    try {
      const upper = code.toUpperCase();
      const dir = await this.listNationDirectory();
      const nation = dir.find((n) => n.code.toUpperCase() === upper);
      if (!nation) return this.fallback.getNationByCode(code);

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

  async listU19Cohorts(): Promise<U19CohortSummary[]> {
    try {
      const { rows } = await this.pool.query(
        `SELECT
           ps.season_start_year::int AS yr,
           COUNT(DISTINCT ps.person_id)::int AS player_cnt,
           COUNT(DISTINCT ps.person_id) FILTER (WHERE pcs.test_matches > 0)::int AS test_debuts,
           COUNT(DISTINCT ps.person_id) FILTER (WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0)::int AS intl_debuts,
           COUNT(DISTINCT ps.person_id) FILTER (
             WHERE EXISTS (
               SELECT 1 FROM player_seasons ps2
               JOIN competitions c2 ON c2.id = ps2.competition_id
               WHERE ps2.person_id = ps.person_id AND c2.slug IN ('indian-premier-league', 'womens-premier-league')
             )
           )::int AS ipl_wpl
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = ps.person_id
         WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
         GROUP BY ps.season_start_year
         ORDER BY ps.season_start_year DESC`,
      );
      if (rows.length === 0) return this.fallback.listU19Cohorts();

      const cohorts: U19CohortSummary[] = [];
      for (const r of rows) {
        const year = Number(r.yr);
        const meta = U19_TOURNAMENT_META[year] ?? { hostCountry: 'Global', winner: 'ICC U19 Cohort' };
        const topRes = await this.pool.query(
          `SELECT DISTINCT p.id, p.slug, p.full_name, p.normalized_name, p.nationality, p.national_team_codes, p.gender, p.role,
                  (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) AS weight
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           JOIN persons p ON p.id = ps.person_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
           WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
             AND ps.season_start_year = $1
           ORDER BY weight DESC
           LIMIT 8`,
          [year],
        );
        cohorts.push({
          year,
          hostCountry: meta.hostCountry,
          winner: meta.winner,
          players: topRes.rows.map((p) => ({
            id: p.id,
            slug: p.slug,
            fullName: p.full_name,
            normalizedName: p.normalized_name,
            nationality: p.nationality,
            nationalTeamCodes: p.national_team_codes ?? [],
            gender: p.gender,
            role: p.role,
            isAllFormat: false,
            externalIds: {},
            stints: [],
            honors: [],
            pathwaySummary: '',
          })),
          testDebuts: Number(r.test_debuts),
          internationalDebuts: Number(r.intl_debuts),
          iplWplGraduates: Number(r.ipl_wpl),
        });
      }
      return cohorts;
    } catch {
      return this.fallback.listU19Cohorts();
    }
  }

  async getU19Cohort(year: number): Promise<U19CohortSummary | null> {
    try {
      const { rows } = await this.pool.query(
        `SELECT DISTINCT
           p.id, p.slug, p.full_name, p.normalized_name, p.nationality, p.national_team_codes, p.gender, p.role,
           pcs.test_matches, pcs.odi_matches, pcs.t20i_matches, pcs.franchise_t20_matches, pcs.distinct_t20_leagues,
           (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) AS weight,
           EXISTS (
             SELECT 1 FROM player_seasons ps2
             JOIN competitions c2 ON c2.id = ps2.competition_id
             WHERE ps2.person_id = p.id AND c2.slug IN ('indian-premier-league', 'womens-premier-league')
           ) AS has_ipl_wpl
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN persons p ON p.id = ps.person_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
           AND ps.season_start_year = $1
         ORDER BY weight DESC
         LIMIT 200`,
        [year],
      );
      if (rows.length === 0) return this.fallback.getU19Cohort(year);

      const meta = U19_TOURNAMENT_META[year] ?? { hostCountry: 'Global', winner: 'ICC U19 Cohort' };
      const players: PlayerRecord[] = rows.map((r) => ({
        id: r.id,
        slug: r.slug,
        fullName: r.full_name,
        normalizedName: r.normalized_name,
        nationality: r.nationality,
        nationalTeamCodes: r.national_team_codes ?? [],
        gender: r.gender,
        role: r.role,
        isAllFormat: Number(r.test_matches) > 0 && Number(r.odi_matches) > 0 && Number(r.t20i_matches) > 0,
        externalIds: {},
        honors: [],
        pathwaySummary: '',
        stints: [
          ...(Number(r.test_matches) > 0 ? [{ competitionSlug: 'icc-world-test-championship', competitionName: 'Test', competitionShortName: 'Test', teamSlug: 'intl', teamName: r.nationality, seasonLabel: String(year), seasonStartYear: year, format: 'test' as const, tierLevel: 1 as const, coverageStatus: 'full_stats' as const, matches: Number(r.test_matches), sourceId: 'cricsheet' }] : []),
          ...(Number(r.odi_matches) > 0 ? [{ competitionSlug: 'icc-odi-international', competitionName: 'ODI', competitionShortName: 'ODI', teamSlug: 'intl', teamName: r.nationality, seasonLabel: String(year), seasonStartYear: year, format: 'odi' as const, tierLevel: 1 as const, coverageStatus: 'full_stats' as const, matches: Number(r.odi_matches), sourceId: 'cricsheet' }] : []),
          ...(Number(r.t20i_matches) > 0 ? [{ competitionSlug: 'icc-t20-international', competitionName: 'T20I', competitionShortName: 'T20I', teamSlug: 'intl', teamName: r.nationality, seasonLabel: String(year), seasonStartYear: year, format: 't20i' as const, tierLevel: 1 as const, coverageStatus: 'full_stats' as const, matches: Number(r.t20i_matches), sourceId: 'cricsheet' }] : []),
          ...(Number(r.franchise_t20_matches) > 0 ? [{ competitionSlug: 'indian-premier-league', competitionName: 'Franchise T20', competitionShortName: 'T20', teamSlug: 'franchise', teamName: 'Franchise', seasonLabel: String(year), seasonStartYear: year, format: 'franchise_t20' as const, tierLevel: 1 as const, coverageStatus: 'full_stats' as const, matches: Number(r.franchise_t20_matches), sourceId: 'cricsheet' }] : []),
        ],
      }));

      return {
        year,
        hostCountry: meta.hostCountry,
        winner: meta.winner,
        players,
        testDebuts: rows.filter((r) => Number(r.test_matches) > 0).length,
        internationalDebuts: rows.filter((r) => Number(r.test_matches) > 0 || Number(r.odi_matches) > 0 || Number(r.t20i_matches) > 0).length,
        iplWplGraduates: rows.filter((r) => Boolean(r.has_ipl_wpl)).length,
      };
    } catch {
      return this.fallback.getU19Cohort(year);
    }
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

  async listHonorCategories(): Promise<HonorCategorySummary[]> {
    try {
      const { rows } = await this.pool.query(
        `SELECT honor_type, COUNT(*)::int AS cnt, COUNT(DISTINCT person_id)::int AS uniq
         FROM player_honors
         GROUP BY honor_type`,
      );
      if (rows.length === 0) return this.fallback.listHonorCategories();
      const map = new Map(rows.map((r) => [String(r.honor_type), { cnt: Number(r.cnt), uniq: Number(r.uniq) }]));
      return HONOR_CATEGORIES.map((cat) => {
        const hit = map.get(cat.honorType);
        return {
          ...cat,
          count: hit?.cnt ?? 0,
          uniquePlayers: hit?.uniq ?? 0,
        };
      });
    } catch {
      return this.fallback.listHonorCategories();
    }
  }

  async getHonorsBySlug(slug: string, limit = 200) {
    try {
      const categories = await this.listHonorCategories();
      const category = categories.find((c) => c.slug === slug);
      if (!category) return null;
      const { rows } = await this.pool.query(
        `SELECT p.slug AS player_slug, p.full_name AS player_name, p.nationality, p.gender,
                h.title, h.year, h.team_or_nation, h.cap_number
         FROM player_honors h
         JOIN persons p ON p.id = h.person_id
         WHERE h.honor_type = $1
         ORDER BY h.year DESC NULLS LAST, p.full_name ASC
         LIMIT $2`,
        [category.honorType, limit],
      );
      if (rows.length === 0) return this.fallback.getHonorsBySlug(slug, limit);
      return {
        category,
        recipients: rows.map((r) => ({
          playerSlug: String(r.player_slug),
          playerName: String(r.player_name),
          nationality: String(r.nationality ?? 'Unknown'),
          gender: (r.gender === 'women' ? 'women' : 'men') as HonorRecipientEntry['gender'],
          title: String(r.title),
          year: r.year !== null ? Number(r.year) : undefined,
          teamOrNation: String(r.team_or_nation ?? r.nationality ?? 'Global'),
          capNumber: r.cap_number !== null ? Number(r.cap_number) : undefined,
        })),
      };
    } catch {
      return this.fallback.getHonorsBySlug(slug, limit);
    }
  }

  async getWomensCricketHub(): Promise<WomensCricketHubData> {
    try {
      const [countRes, allFmtRes, globeRes, allComps, allCohorts] = await Promise.all([
        this.pool.query(`SELECT COUNT(*)::int AS cnt FROM mv_player_career_summary WHERE is_indexable = TRUE AND gender = 'women'`),
        this.pool.query(
          `SELECT * FROM mv_player_career_summary
           WHERE is_indexable = TRUE AND gender = 'women'
             AND test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0
           ORDER BY (test_matches + odi_matches + t20i_matches) DESC
           LIMIT 50`,
        ),
        this.pool.query(
          `SELECT pcs.*,
                  ARRAY_AGG(DISTINCT c.short_name ORDER BY c.short_name) FILTER (WHERE ps.format = 'franchise_t20') AS league_codes
           FROM mv_player_career_summary pcs
           JOIN player_seasons ps ON ps.person_id = pcs.person_id AND ps.format = 'franchise_t20'
           JOIN competitions c ON c.id = ps.competition_id
           WHERE pcs.is_indexable = TRUE AND pcs.gender = 'women' AND pcs.distinct_t20_leagues >= 2
           GROUP BY pcs.person_id, pcs.slug, pcs.full_name, pcs.nationality, pcs.national_team_codes,
                    pcs.gender, pcs.role, pcs.total_stints, pcs.formats_played, pcs.highest_tier_reached,
                    pcs.test_matches, pcs.test_runs, pcs.test_wickets, pcs.odi_matches, pcs.odi_runs,
                    pcs.odi_wickets, pcs.t20i_matches, pcs.t20i_runs, pcs.t20i_wickets,
                    pcs.franchise_t20_matches, pcs.franchise_t20_runs, pcs.franchise_t20_wickets,
                    pcs.distinct_t20_leagues, pcs.distinct_t20_countries, pcs.evidence_tier, pcs.is_indexable
           ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC
           LIMIT 50`,
        ),
        this.listCompetitions(),
        this.listU19Cohorts(),
      ]);

      const totalWomen = Number(countRes.rows[0]?.cnt ?? 0);
      if (totalWomen === 0) return this.fallback.getWomensCricketHub();

      return {
        totalWomen,
        allFormatWomen: allFmtRes.rows.map((r) => this.mapSummaryRow(r)),
        globetrotterWomen: globeRes.rows.map((r) =>
          this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
        ),
        womensCompetitions: allComps.filter((c) => c.gender === 'women'),
        womensU19Cohorts: allCohorts.filter((c) => c.year === 2023 || c.year === 2025),
      };
    } catch {
      return this.fallback.getWomensCricketHub();
    }
  }

  async listSchoolsDirectory(options?: { country?: string; type?: 'all' | 'school' | 'university'; limit?: number }) {
    try {
      const typeFilter = options?.type ?? 'all';
      const countryFilter = (options?.country ?? '').trim();
      const limit = options?.limit ?? 100;

      const countryRes = await this.pool.query(
        `SELECT DISTINCT country FROM mv_team_alumni
         WHERE team_type IN ('school', 'university') AND total_alumni > 0
         ORDER BY country ASC`,
      );
      const countries = countryRes.rows.map((r) => String(r.country));
      if (countries.length === 0) return this.fallback.listSchoolsDirectory(options);

      const where: string[] = ['ta.total_alumni > 0'];
      const params: unknown[] = [];

      if (typeFilter === 'all') {
        where.push(`ta.team_type IN ('school', 'university')`);
      } else {
        params.push(typeFilter);
        where.push(`ta.team_type = $${params.length}`);
      }
      if (countryFilter) {
        params.push(countryFilter);
        where.push(`LOWER(ta.country) = LOWER($${params.length})`);
      }

      params.push(limit);
      const { rows } = await this.pool.query(
        `SELECT ta.*
         FROM mv_team_alumni ta
         WHERE ${where.join(' AND ')}
         ORDER BY ta.total_alumni DESC, ta.test_graduates DESC, ta.team_name ASC
         LIMIT $${params.length}`,
        params,
      );

      const schools: SchoolDirectoryEntry[] = [];
      for (const r of rows) {
        const { rows: alumniRows } = await this.pool.query(
          `SELECT p.slug, p.full_name
           FROM persons p
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
           WHERE p.origin_school_id = $1
           ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
           LIMIT 4`,
          [r.team_id],
        );
        schools.push({
          slug: String(r.team_slug),
          name: String(r.team_name),
          teamType: (r.team_type === 'university' ? 'university' : 'school'),
          country: String(r.country),
          totalAlumni: Number(r.total_alumni),
          internationalGraduates: Number(r.international_graduates),
          testGraduates: Number(r.test_graduates),
          franchiseGraduates: Number(r.franchise_graduates),
          notableAlumni: alumniRows.map((a) => ({ slug: String(a.slug), fullName: String(a.full_name) })),
        });
      }

      return { schools, countries };
    } catch {
      return this.fallback.listSchoolsDirectory(options);
    }
  }

  async getRelatedPlayers(playerSlug: string, limit = 6): Promise<RelatedPlayerLink[]> {
    try {
      const { rows: pRows } = await this.pool.query(
        `SELECT id, nationality, gender, origin_school_id, origin_club_id FROM persons WHERE slug = $1 LIMIT 1`,
        [playerSlug],
      );
      if (pRows.length === 0) return this.fallback.getRelatedPlayers(playerSlug, limit);
      const target = pRows[0];

      const { rows } = await this.pool.query(
        `WITH shared_school AS (
           SELECT p.id, p.slug, p.full_name, p.nationality, p.role,
                  'Same school: ' || t.name AS reason, 1 AS prio
           FROM persons p
           JOIN teams t ON t.id = p.origin_school_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
           WHERE $2::uuid IS NOT NULL AND p.origin_school_id = $2::uuid AND p.id <> $1::uuid
           LIMIT 4
         ),
         shared_club AS (
           SELECT p.id, p.slug, p.full_name, p.nationality, p.role,
                  'Same origin club: ' || t.name AS reason, 2 AS prio
           FROM persons p
           JOIN teams t ON t.id = p.origin_club_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
           WHERE $3::uuid IS NOT NULL AND p.origin_club_id = $3::uuid AND p.id <> $1::uuid
           LIMIT 4
         ),
         shared_u19 AS (
           SELECT DISTINCT ON (p.id) p.id, p.slug, p.full_name, p.nationality, p.role,
                  ps.season_label || ' U19 WC cohort' AS reason, 3 AS prio
           FROM player_seasons ps_self
           JOIN competitions c ON c.id = ps_self.competition_id AND c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
           JOIN player_seasons ps ON ps.competition_season_id = ps_self.competition_season_id AND ps.team_id = ps_self.team_id AND ps.person_id <> $1::uuid
           JOIN persons p ON p.id = ps.person_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
           WHERE ps_self.person_id = $1::uuid
           ORDER BY p.id, (pcs.test_matches + pcs.odi_matches + pcs.franchise_t20_matches) DESC
           LIMIT 4
         ),
         shared_franchise AS (
           SELECT DISTINCT ON (p.id) p.id, p.slug, p.full_name, p.nationality, p.role,
                  t.name || ' teammate (' || ps.season_label || ')' AS reason, 4 AS prio
           FROM player_seasons ps_self
           JOIN player_seasons ps ON ps.team_id = ps_self.team_id AND ps.season_start_year = ps_self.season_start_year AND ps.person_id <> $1::uuid
           JOIN teams t ON t.id = ps.team_id
           JOIN persons p ON p.id = ps.person_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
           WHERE ps_self.person_id = $1::uuid AND ps_self.format = 'franchise_t20'
           ORDER BY p.id, (pcs.test_matches + pcs.odi_matches + pcs.franchise_t20_matches) DESC
           LIMIT 4
         ),
         combined AS (
           SELECT * FROM shared_school
           UNION ALL SELECT * FROM shared_club
           UNION ALL SELECT * FROM shared_u19
           UNION ALL SELECT * FROM shared_franchise
         )
         SELECT DISTINCT ON (id) slug, full_name, nationality, role, reason, prio
         FROM combined
         ORDER BY id, prio ASC
         LIMIT $4`,
        [target.id, target.origin_school_id, target.origin_club_id, limit],
      );

      if (rows.length === 0) return this.fallback.getRelatedPlayers(playerSlug, limit);
      return rows.map((r) => ({
        slug: String(r.slug),
        fullName: String(r.full_name),
        nationality: String(r.nationality ?? 'Unknown'),
        role: (r.role ?? 'all_rounder') as RelatedPlayerLink['role'],
        connectionReason: String(r.reason),
      }));
    } catch {
      return this.fallback.getRelatedPlayers(playerSlug, limit);
    }
  }

  async getLeaderboard(options: LeaderboardOptions = {}): Promise<LeaderboardEntry[]> {
    try {
      const format = options.format ?? 'all';
      const metric = options.metric ?? 'runs';
      const gender = options.gender ?? 'all';
      const era = options.era ?? 'all';
      const limit = Math.min(Math.max(options.limit ?? 50, 10), 200);
      const compSlugFilter = LEADERBOARD_COMP_MAP[format];

      const where: string[] = ['pcs.is_indexable = TRUE'];
      const params: unknown[] = [];

      if (gender !== 'all') {
        params.push(gender);
        where.push(`p.gender = $${params.length}`);
      }
      if (compSlugFilter) {
        params.push(compSlugFilter);
        where.push(`c.slug = $${params.length}`);
      } else if (format !== 'all') {
        params.push(format);
        where.push(`ps.format = $${params.length}`);
      }
      if (era === '2020s') {
        where.push('ps.season_start_year >= 2020');
      } else if (era === '2010s') {
        where.push('ps.season_start_year BETWEEN 2010 AND 2019');
      } else if (era === '2000s') {
        where.push('ps.season_start_year BETWEEN 2000 AND 2009');
      } else if (era === 'pre2000') {
        where.push('ps.season_start_year < 2000');
      }

      const orderCol =
        metric === 'wickets'
          ? 'total_wickets DESC, total_matches DESC'
          : metric === 'matches'
            ? 'total_matches DESC, total_runs DESC'
            : metric === 'dismissals'
              ? 'total_dismissals DESC, total_matches DESC'
              : 'total_runs DESC, total_matches DESC';

      params.push(limit);
      const { rows } = await this.pool.query(
        `SELECT
           p.slug,
           p.full_name,
           p.nationality,
           p.national_team_codes,
           p.gender,
           p.role,
           pcs.distinct_t20_leagues,
           pcs.evidence_tier,
           SUM(ps.matches)::int AS total_matches,
           SUM(COALESCE(ps.runs, 0))::int AS total_runs,
           SUM(COALESCE(ps.wickets, 0))::int AS total_wickets,
           SUM(COALESCE(ps.catches, 0) + COALESCE(ps.stumpings, 0))::int AS total_dismissals,
           MIN(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::int AS first_year,
           MAX(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::int AS last_year
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN persons p ON p.id = ps.person_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         WHERE ${where.join(' AND ')}
         GROUP BY p.id, p.slug, p.full_name, p.nationality, p.national_team_codes, p.gender, p.role,
                  pcs.distinct_t20_leagues, pcs.evidence_tier
         ORDER BY ${orderCol}, p.full_name ASC
         LIMIT $${params.length}`,
        params,
      );

      if (rows.length === 0) return this.fallback.getLeaderboard(options);
      return rows.map((r, idx) => ({
        rank: idx + 1,
        slug: String(r.slug),
        fullName: String(r.full_name),
        nationality: String(r.nationality ?? 'Unknown'),
        nationalTeamCodes: Array.isArray(r.national_team_codes) ? (r.national_team_codes as string[]) : [],
        gender: (r.gender === 'women' ? 'women' : 'men') as LeaderboardEntry['gender'],
        role: (r.role ?? 'all_rounder') as LeaderboardEntry['role'],
        matches: Number(r.total_matches),
        runs: Number(r.total_runs),
        wickets: Number(r.total_wickets),
        dismissals: Number(r.total_dismissals),
        firstYear: r.first_year !== null ? Number(r.first_year) : undefined,
        lastYear: r.last_year !== null ? Number(r.last_year) : undefined,
        distinctLeagues: Number(r.distinct_t20_leagues ?? 0),
        evidenceTier: (r.evidence_tier ?? 'C') as EvidenceTier,
      }));
    } catch {
      return this.fallback.getLeaderboard(options);
    }
  }

  async listCities(options?: { country?: string; limit?: number }): Promise<{ cities: CityDirectoryEntry[]; countries: string[] }> {
    try {
      const countryFilter = (options?.country ?? '').trim();
      const limit = options?.limit ?? 100;

      const countryRes = await this.pool.query(
        `SELECT DISTINCT p.nationality AS country
         FROM persons p
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
         WHERE p.birth_city IS NOT NULL AND TRIM(p.birth_city) <> '' AND p.nationality IS NOT NULL
         ORDER BY p.nationality ASC`,
      );
      const countries = countryRes.rows.map((r) => String(r.country));
      if (countries.length === 0) return this.fallback.listCities(options);

      const where: string[] = [
        `p.birth_city IS NOT NULL`,
        `TRIM(p.birth_city) <> ''`,
        `pcs.is_indexable = TRUE`,
      ];
      const params: unknown[] = [];
      if (countryFilter) {
        params.push(countryFilter);
        where.push(`LOWER(p.nationality) = LOWER($${params.length})`);
      }
      params.push(limit);

      const { rows } = await this.pool.query(
        `SELECT
           TRIM(p.birth_city) AS city,
           MODE() WITHIN GROUP (ORDER BY p.nationality) AS country,
           MODE() WITHIN GROUP (ORDER BY p.birth_region) FILTER (WHERE p.birth_region IS NOT NULL) AS region,
           COUNT(*)::int AS total_players,
           COUNT(*) FILTER (WHERE p.gender = 'women')::int AS women_players,
           COUNT(*) FILTER (WHERE pcs.test_matches > 0)::int AS test_players,
           COUNT(*) FILTER (WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0)::int AS intl_players,
           COUNT(*) FILTER (WHERE pcs.franchise_t20_matches > 0)::int AS franchise_players,
           (ARRAY_AGG(p.slug ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC))[1:4] AS top_slugs,
           (ARRAY_AGG(p.full_name ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC))[1:4] AS top_names
         FROM persons p
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         WHERE ${where.join(' AND ')}
         GROUP BY LOWER(TRIM(p.birth_city)), TRIM(p.birth_city)
         ORDER BY total_players DESC, test_players DESC, city ASC
         LIMIT $${params.length}`,
        params,
      );

      // Deduplicate by normalized slug in case two casing variants exist
      const bySlug = new Map<string, CityDirectoryEntry>();
      for (const r of rows) {
        const city = String(r.city);
        const slug = slugifySegment(city);
        if (!slug) continue;
        const slugs: string[] = Array.isArray(r.top_slugs) ? r.top_slugs : [];
        const names: string[] = Array.isArray(r.top_names) ? r.top_names : [];
        const notable = slugs.map((s, idx) => ({ slug: String(s), fullName: String(names[idx] ?? s) }));
        const prev = bySlug.get(slug);
        if (prev) {
          prev.totalPlayers += Number(r.total_players);
          prev.womenPlayers += Number(r.women_players);
          prev.testPlayers += Number(r.test_players);
          prev.internationalPlayers += Number(r.intl_players);
          prev.franchisePlayers += Number(r.franchise_players);
        } else {
          bySlug.set(slug, {
            slug,
            city,
            country: String(r.country ?? 'Global'),
            region: r.region ? String(r.region) : undefined,
            totalPlayers: Number(r.total_players),
            womenPlayers: Number(r.women_players),
            testPlayers: Number(r.test_players),
            internationalPlayers: Number(r.intl_players),
            franchisePlayers: Number(r.franchise_players),
            notablePlayers: notable,
          });
        }
      }

      const cities = Array.from(bySlug.values()).sort(
        (a, b) => b.totalPlayers - a.totalPlayers || b.testPlayers - a.testPlayers || a.city.localeCompare(b.city),
      );
      return { cities, countries };
    } catch {
      return this.fallback.listCities(options);
    }
  }

  async getCityBySlug(slug: string): Promise<CityDetail | null> {
    try {
      // Match players whose normalized birth_city slug matches the requested slug
      const { rows } = await this.pool.query(
        `SELECT pcs.*, p.birth_city, p.birth_region
         FROM persons p
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         WHERE p.birth_city IS NOT NULL
           AND pcs.is_indexable = TRUE
           AND TRIM(BOTH '-' FROM REGEXP_REPLACE(LOWER(p.birth_city), '[^a-z0-9]+', '-', 'g')) = $1
         ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
         LIMIT 200`,
        [slug],
      );
      if (rows.length === 0) return this.fallback.getCityBySlug(slug);

      const players = rows.map((r) => this.mapSummaryRow(r));
      const city = String(rows[0].birth_city).trim();
      const region = rows.find((r) => r.birth_region)?.birth_region
        ? String(rows.find((r) => r.birth_region)?.birth_region)
        : undefined;

      // Dominant nationality
      const countryCounts = new Map<string, number>();
      for (const p of players) {
        countryCounts.set(p.nationality, (countryCounts.get(p.nationality) ?? 0) + 1);
      }
      const country =
        Array.from(countryCounts.entries()).sort((a, b) => b[1] - a[1])[0]?.[0] ?? 'Global';

      const { rows: teamRows } = await this.pool.query(
        `SELECT DISTINCT t.*
         FROM teams t
         JOIN persons p ON (p.origin_school_id = t.id OR p.origin_club_id = t.id)
         WHERE p.birth_city IS NOT NULL
           AND TRIM(BOTH '-' FROM REGEXP_REPLACE(LOWER(p.birth_city), '[^a-z0-9]+', '-', 'g')) = $1
         ORDER BY t.name ASC
         LIMIT 20`,
        [slug],
      );

      const entry: CityDirectoryEntry = {
        slug,
        city,
        country,
        region,
        totalPlayers: players.length,
        womenPlayers: players.filter((p) => p.gender === 'women').length,
        testPlayers: players.filter((p) => p.testMatches > 0).length,
        internationalPlayers: players.filter((p) => p.testMatches > 0 || p.odiMatches > 0 || p.t20iMatches > 0).length,
        franchisePlayers: players.filter((p) => p.franchiseT20Matches > 0).length,
        notablePlayers: players.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
      };

      return {
        entry,
        players,
        localSchoolsAndClubs: teamRows.map((t) => ({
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
      };
    } catch {
      return this.fallback.getCityBySlug(slug);
    }
  }

  async getCompetitionSeason(compSlug: string, seasonSlug: string): Promise<CompetitionSeasonScorecard | null> {
    try {
      const compData = await this.getCompetitionBySlug(compSlug);
      if (!compData) return this.fallback.getCompetitionSeason(compSlug, seasonSlug);

      const { competition } = compData;
      const sortedSeasons = [...competition.seasons].sort((a, b) => b.seasonStartYear - a.seasonStartYear);
      const allSeasonLinks = sortedSeasons.map((s) => ({
        seasonLabel: s.seasonLabel,
        seasonSlug: slugifySegment(s.seasonLabel),
      }));
      const idx = allSeasonLinks.findIndex((s) => s.seasonSlug === seasonSlug);
      if (idx === -1) return this.fallback.getCompetitionSeason(compSlug, seasonSlug);

      const season = sortedSeasons[idx];
      const { rows } = await this.pool.query(
        `SELECT
           p.slug, p.full_name, p.nationality, p.role,
           t.slug AS team_slug, t.name AS team_name,
           SUM(ps.matches)::int AS matches,
           SUM(COALESCE(ps.runs, 0))::int AS runs,
           SUM(COALESCE(ps.wickets, 0))::int AS wickets,
           SUM(COALESCE(ps.catches, 0) + COALESCE(ps.stumpings, 0))::int AS dismissals
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN persons p ON p.id = ps.person_id
         JOIN teams t ON t.id = ps.team_id
         WHERE c.slug = $1 AND ps.season_label = $2
         GROUP BY p.slug, p.full_name, p.nationality, p.role, t.slug, t.name
         ORDER BY matches DESC, runs DESC, wickets DESC
         LIMIT 400`,
        [compSlug, season.seasonLabel],
      );

      const allPlayers: SeasonPlayerStat[] = rows.map((r) => ({
        slug: String(r.slug),
        fullName: String(r.full_name),
        nationality: String(r.nationality ?? 'Unknown'),
        teamSlug: String(r.team_slug),
        teamName: String(r.team_name),
        role: (r.role ?? 'all_rounder') as SeasonPlayerStat['role'],
        matches: Number(r.matches),
        runs: Number(r.runs),
        wickets: Number(r.wickets),
        dismissals: Number(r.dismissals),
      }));

      const teamMap = new Map<string, SeasonTeamEntry>();
      for (const pl of allPlayers) {
        const cur = teamMap.get(pl.teamSlug) ?? {
          teamSlug: pl.teamSlug,
          teamName: pl.teamName,
          playersCount: 0,
          totalRuns: 0,
          totalWickets: 0,
        };
        cur.playersCount += 1;
        cur.totalRuns += pl.runs;
        cur.totalWickets += pl.wickets;
        teamMap.set(pl.teamSlug, cur);
      }

      return {
        competition,
        seasonLabel: season.seasonLabel,
        seasonSlug,
        seasonStartYear: season.seasonStartYear,
        coverageStatus: season.coverageStatus,
        matchesTracked: season.matchesTracked,
        playersTracked: season.playersTracked,
        sourceId: season.sourceId,
        prevSeasonSlug: allSeasonLinks[idx + 1]?.seasonSlug,
        nextSeasonSlug: allSeasonLinks[idx - 1]?.seasonSlug,
        allSeasonLinks,
        teams: Array.from(teamMap.values()).sort((a, b) => b.playersCount - a.playersCount || b.totalRuns - a.totalRuns),
        topBatters: [...allPlayers].filter((p) => p.runs > 0).sort((a, b) => b.runs - a.runs || b.matches - a.matches).slice(0, 20),
        topBowlers: [...allPlayers].filter((p) => p.wickets > 0).sort((a, b) => b.wickets - a.wickets || b.matches - a.matches).slice(0, 20),
        allPlayers,
      };
    } catch {
      return this.fallback.getCompetitionSeason(compSlug, seasonSlug);
    }
  }

  async getTeamSeasonBreakdown(teamSlug: string): Promise<TeamSeasonBreakdown> {
    try {
      const { rows: teamRows } = await this.pool.query(
        `SELECT id, name FROM teams WHERE slug = $1 LIMIT 1`,
        [teamSlug],
      );
      if (teamRows.length === 0) return this.fallback.getTeamSeasonBreakdown(teamSlug);
      const team = teamRows[0];

      const [stintRes, honorRes] = await Promise.all([
        this.pool.query(
          `SELECT
             ps.season_label, ps.season_start_year,
             c.slug AS comp_slug, c.name AS comp_name, COALESCE(c.short_name, c.name) AS comp_short,
             p.slug AS player_slug, p.full_name, p.nationality, p.role,
             SUM(ps.matches)::int AS matches,
             SUM(COALESCE(ps.runs, 0))::int AS runs,
             SUM(COALESCE(ps.wickets, 0))::int AS wickets,
             SUM(COALESCE(ps.catches, 0) + COALESCE(ps.stumpings, 0))::int AS dismissals
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           JOIN persons p ON p.id = ps.person_id
           WHERE ps.team_id = $1
           GROUP BY ps.season_label, ps.season_start_year, c.slug, c.name, c.short_name,
                    p.slug, p.full_name, p.nationality, p.role
           ORDER BY ps.season_start_year DESC, c.name ASC, matches DESC, runs DESC
           LIMIT 2500`,
          [team.id],
        ),
        this.pool.query(
          `SELECT title, year, honor_type, COUNT(DISTINCT person_id)::int AS recipients_count
           FROM player_honors
           WHERE LOWER(team_or_nation) = LOWER($1)
           GROUP BY title, year, honor_type
           ORDER BY year DESC NULLS LAST, title ASC
           LIMIT 60`,
          [team.name],
        ),
      ]);

      const seasonMap = new Map<string, TeamSeasonSquad>();
      for (const r of stintRes.rows) {
        const key = `${r.comp_slug}::${r.season_label}`;
        const existing = seasonMap.get(key) ?? {
          seasonLabel: String(r.season_label),
          seasonStartYear: Number(r.season_start_year),
          competitionSlug: String(r.comp_slug),
          competitionName: String(r.comp_name),
          competitionShortName: String(r.comp_short),
          players: [],
        };
        existing.players.push({
          slug: String(r.player_slug),
          fullName: String(r.full_name),
          nationality: String(r.nationality ?? 'Unknown'),
          teamSlug,
          teamName: String(team.name),
          role: (r.role ?? 'all_rounder') as SeasonPlayerStat['role'],
          matches: Number(r.matches),
          runs: Number(r.runs),
          wickets: Number(r.wickets),
          dismissals: Number(r.dismissals),
        });
        seasonMap.set(key, existing);
      }

      const honors: TeamHonorEntry[] = honorRes.rows.map((h) => ({
        title: String(h.title),
        year: h.year !== null ? Number(h.year) : undefined,
        honorType: String(h.honor_type) as TeamHonorEntry['honorType'],
        recipientsCount: Number(h.recipients_count),
      }));

      return {
        seasons: Array.from(seasonMap.values()),
        honors,
      };
    } catch {
      return this.fallback.getTeamSeasonBreakdown(teamSlug);
    }
  }

  async listArchetypes(): Promise<ArchetypeSummary[]> {
    try {
      const results: ArchetypeSummary[] = [];
      for (const def of ARCHETYPE_DEFINITIONS) {
        const [cntRes, topRes] = await Promise.all([
          this.pool.query(
            `SELECT COUNT(*)::int AS cnt, COUNT(*) FILTER (WHERE p.gender = 'women')::int AS women_cnt
             FROM persons p
             JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
             WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})`,
          ),
          this.pool.query(
            `SELECT p.slug, p.full_name
             FROM persons p
             JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
             WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})
             ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
             LIMIT 4`,
          ),
        ]);
        results.push({
          slug: def.slug,
          name: def.name,
          category: def.category,
          description: def.description,
          filterRule: def.filterRule,
          playerCount: Number(cntRes.rows[0]?.cnt ?? 0),
          womenCount: Number(cntRes.rows[0]?.women_cnt ?? 0),
          topExamples: topRes.rows.map((r) => ({ slug: String(r.slug), fullName: String(r.full_name) })),
        });
      }
      return results;
    } catch {
      return this.fallback.listArchetypes();
    }
  }

  async getArchetypeBySlug(slug: string, limit = 100): Promise<ArchetypeDetail | null> {
    try {
      const def = ARCHETYPE_DEFINITIONS.find((d) => d.slug === slug);
      if (!def) return null;

      const [cntRes, rowsRes] = await Promise.all([
        this.pool.query(
          `SELECT COUNT(*)::int AS cnt, COUNT(*) FILTER (WHERE p.gender = 'women')::int AS women_cnt
           FROM persons p
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
           WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})`,
        ),
        this.pool.query(
          `SELECT pcs.*
           FROM persons p
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
           WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})
           ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
           LIMIT $1`,
          [limit],
        ),
      ]);

      const players = rowsRes.rows.map((r) => this.mapSummaryRow(r));
      return {
        archetype: {
          slug: def.slug,
          name: def.name,
          category: def.category,
          description: def.description,
          filterRule: def.filterRule,
          playerCount: Number(cntRes.rows[0]?.cnt ?? players.length),
          womenCount: Number(cntRes.rows[0]?.women_cnt ?? 0),
          topExamples: players.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
        },
        players,
      };
    } catch {
      return this.fallback.getArchetypeBySlug(slug, limit);
    }
  }

  async typeaheadSearch(query: string): Promise<TypeaheadItem[]> {
    try {
      const q = query.trim();
      if (q.length < 2) return [];
      const like = `%${q}%`;
      const qLower = q.toLowerCase();

      const [playerRes, compRes, teamRes, cityRes, nationDir] = await Promise.all([
        this.pool.query(
          `SELECT pcs.slug, pcs.full_name, pcs.nationality, pcs.gender, pcs.role
           FROM mv_player_career_summary pcs
           JOIN persons p ON p.id = pcs.person_id
           WHERE p.full_name ILIKE $1 OR p.normalized_name % $2
           ORDER BY pcs.is_indexable DESC, (p.full_name ILIKE $3) DESC,
                    (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches + pcs.franchise_t20_matches) DESC
           LIMIT 6`,
          [like, qLower, `${q}%`],
        ),
        this.pool.query(
          `SELECT slug, name, COALESCE(short_name, name) AS short_name, country
           FROM competitions
           WHERE name ILIKE $1 OR short_name ILIKE $1
           ORDER BY tier_level ASC, name ASC
           LIMIT 3`,
          [like],
        ),
        this.pool.query(
          `SELECT slug, name, team_type, country
           FROM teams
           WHERE name ILIKE $1 OR short_name ILIKE $1
           ORDER BY (name ILIKE $2) DESC, name ASC
           LIMIT 4`,
          [like, `${q}%`],
        ),
        this.pool.query(
          `SELECT TRIM(birth_city) AS city, MODE() WITHIN GROUP (ORDER BY nationality) AS country, COUNT(*)::int AS cnt
           FROM persons
           WHERE birth_city IS NOT NULL AND birth_city ILIKE $1
           GROUP BY LOWER(TRIM(birth_city)), TRIM(birth_city)
           ORDER BY cnt DESC
           LIMIT 2`,
          [like],
        ),
        this.listNationDirectory(),
      ]);

      const items: TypeaheadItem[] = [];
      for (const p of playerRes.rows) {
        items.push({
          type: 'player',
          label: String(p.full_name),
          sublabel: `${p.nationality ?? 'Global'} · ${p.gender === 'women' ? 'Women’s' : 'Men’s'} · ${String(p.role ?? 'all_rounder').replace('_', ' ')}`,
          href: `/players/${p.slug}`,
        });
      }
      for (const c of compRes.rows) {
        items.push({
          type: 'competition',
          label: String(c.name),
          sublabel: `${c.short_name} · ${c.country}`,
          href: `/competitions/${c.slug}`,
        });
      }
      for (const t of teamRes.rows) {
        const isSchoolOrClub = ['school', 'university', 'grade_club', 'academy'].includes(String(t.team_type));
        items.push({
          type: isSchoolOrClub ? 'school' : 'team',
          label: String(t.name),
          sublabel: `${t.country} · ${String(t.team_type).replace('_', ' ')}`,
          href: isSchoolOrClub ? `/clubs/${t.slug}` : `/teams/${t.slug}`,
        });
      }
      for (const n of nationDir.filter((n) => n.name.toLowerCase().includes(qLower) || n.code.toLowerCase() === qLower).slice(0, 2)) {
        items.push({
          type: 'nation',
          label: `${n.name} (${n.code})`,
          sublabel: `${n.status === 'full_member' ? 'ICC Full Member' : 'ICC Associate'} · ${n.playerCount} players`,
          href: `/nations/${n.code.toLowerCase()}`,
        });
      }
      for (const ct of cityRes.rows) {
        const city = String(ct.city);
        const citySlug = slugifySegment(city);
        if (citySlug) {
          items.push({
            type: 'city',
            label: city,
            sublabel: `${ct.country ?? 'Global'} · ${ct.cnt} cricketers`,
            href: `/cities/${citySlug}`,
          });
        }
      }

      if (items.length === 0) return this.fallback.typeaheadSearch(query);
      return items.slice(0, 15);
    } catch {
      return this.fallback.typeaheadSearch(query);
    }
  }
}
