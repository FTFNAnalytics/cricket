import { Pool } from 'pg';
import { ARCHETYPE_DEFINITIONS, slugifySegment } from './archetypes';
import {
  buildPlayerPathwaySummary,
  CANONICAL_FORMAT_ORDER,
  formatIsoDate,
} from './format';
import {
  hasAssociateTeamCode,
  ICC_FULL_MEMBER_CODES_LIST,
  NATION_CODE_META,
  resolveNationMeta,
} from './nations';
import {
  buildPaginatedResult,
  clampPage,
  clampPageSize,
  emptyPaginatedResult,
  getPrevPage,
  normalizePage,
  paginateArray,
} from './pagination';
import {
  getU19TournamentMeta,
  HONOR_CATEGORIES,
  SEED_COMPETITIONS,
  SEED_NATIONS,
  SEED_PATHWAY_TEMPLATES,
  SEED_PLAYERS,
  SEED_TEAMS,
  U19_COHORT_META_BY_KEY,
} from './seed-data';
import { computeSafeSitemapOffset, SITEMAP_SHARD_SIZE } from './sitemap';
import type {
  ArchetypeDetail,
  ArchetypeFilterOptions,
  ArchetypeSummary,
  ArchiveFormat,
  CityDetail,
  CityDirectoryEntry,
  CityFilterOptions,
  CompetitionRecord,
  CompetitionSeasonScorecard,
  CricketFormat,
  EvidenceTier,
  FeederRankingEntry,
  Gender,
  GlobetrotterFilterOptions,
  HonorCategorySummary,
  HonorFilterOptions,
  HonorRecipientEntry,
  LeaderboardEntry,
  LeaderboardFormat,
  LeaderboardOptions,
  MultiFormatFilterOptions,
  NationDetailOptions,
  NationDirectoryEntry,
  NationRecord,
  PaginatedPlayers,
  PaginatedResult,
  PaginationOptions,
  PathwayDefinition,
  PathwayDetail,
  PlayerCareerArchiveRow,
  PlayerCareerSummary,
  PlayerCsvCursor,
  PlayerCsvExportRow,
  PlayerFilterOptions,
  PlayerFormatCareerRow,
  PlayerProfileData,
  PlayerRecord,
  PlayerSeasonAdvancedStats,
  PlayerSeasonStint,
  RelatedPlayerLink,
  SchoolDirectoryEntry,
  SchoolFilterOptions,
  SearchEntityType,
  SearchResults,
  SeasonPlayerStat,
  SeasonTeamEntry,
  SitemapCounts,
  SiteStats,
  TeamAlumniStats,
  TeamFilterOptions,
  TeamHonorEntry,
  TeamRecord,
  TeamSeasonBreakdown,
  TeamSeasonSquad,
  TypeaheadItem,
  TypeaheadSearchOptions,
  U19CohortSummary,
  WomensCricketHubData,
} from './types';

export {
  buildPaginatedResult,
  clampPage,
  clampPageSize,
  emptyPaginatedResult,
  getPrevPage,
  normalizePage,
  paginateArray,
};

const LEADERBOARD_COMP_MAP: Partial<Record<LeaderboardFormat, string>> = {
  ipl: 'indian-premier-league',
  wpl: 'womens-premier-league',
  bbl: 'big-bash-league',
  county: 'county-championship',
  shield: 'sheffield-shield',
};

const EXACT_CRICKET_FORMATS = new Set<string>(CANONICAL_FORMAT_ORDER);
const CLUB_TEAM_TYPES = new Set<string>(['grade_club', 'school', 'university', 'academy']);
const NATION_META_DIRECTORY: ReadonlyArray<{ code: string; name: string }> = Object.entries(
  NATION_CODE_META,
).map(([code, meta]) => ({ code, name: meta.name }));

/**
 * Maps every canonical `CricketFormat` to its strict positive-match count column
 * in `mv_player_career_summary`. Filtering strictly by `*_matches > 0` (rather than
 * `ANY(formats_played)`) ensures `roster_only` domestic/U19 stints with `matches = 0`
 * never leak into format-filtered player directories or nation rosters.
 */
export const FORMAT_MATCH_COLUMN: Readonly<Record<CricketFormat, string>> = Object.freeze({
  test: 'test_matches',
  odi: 'odi_matches',
  t20i: 't20i_matches',
  first_class: 'first_class_matches',
  list_a: 'list_a_matches',
  franchise_t20: 'franchise_t20_matches',
  domestic_t20: 'domestic_t20_matches',
});

/**
 * Returns the `mv_player_career_summary` match-count column name for a canonical
 * `CricketFormat`, or `null` for unknown/non-canonical format strings.
 */
export function getFormatMatchColumn(format: string): string | null {
  return Object.prototype.hasOwnProperty.call(FORMAT_MATCH_COLUMN, format)
    ? FORMAT_MATCH_COLUMN[format as CricketFormat]
    : null;
}

/**
 * Returns true iff the player career summary has strictly > 0 tracked matches
 * in the requested canonical `CricketFormat` (returns false for unknown formats).
 */
export function hasFormatMatches(summary: PlayerCareerSummary, format: string): boolean {
  switch (format) {
    case 'test':
      return summary.testMatches > 0;
    case 'odi':
      return summary.odiMatches > 0;
    case 't20i':
      return summary.t20iMatches > 0;
    case 'first_class':
      return summary.firstClassMatches > 0;
    case 'list_a':
      return summary.listAMatches > 0;
    case 'franchise_t20':
      return summary.franchiseT20Matches > 0;
    case 'domestic_t20':
      return summary.domesticT20Matches > 0;
    default:
      return false;
  }
}

/**
 * Resolves a nation filter value (either an ICC team code like `ENG` or a country name like
 * `England`, in any casing) to a canonical `{ code, name }` pair using the supplied directory.
 * Unrecognized inputs fall back to `{ code: trimmed.toUpperCase(), name: trimmed }`.
 */
export function resolveNationFilter(
  nation: string,
  directory: ReadonlyArray<{ code: string; name: string }>,
): { code: string; name: string } {
  const trimmed = nation.trim();
  if (!trimmed) return { code: '', name: '' };
  const upper = trimmed.toUpperCase();
  const lower = trimmed.toLowerCase();
  const byCode = directory.find((entry) => entry.code.trim().toUpperCase() === upper);
  if (byCode) {
    return { code: byCode.code.trim().toUpperCase(), name: byCode.name };
  }
  const byName = directory.find((entry) => entry.name.trim().toLowerCase() === lower);
  if (byName) {
    return { code: byName.code.trim().toUpperCase(), name: byName.name };
  }
  return { code: upper, name: trimmed };
}

export const MIN_U19_YEAR = 1900;
export const MAX_U19_YEAR = 2100;

export function parseU19YearParam(raw: string | undefined): number | null {
  if (!raw || !/^\d{4}$/.test(raw)) return null;
  const year = Number.parseInt(raw, 10);
  if (!Number.isSafeInteger(year) || year < MIN_U19_YEAR || year > MAX_U19_YEAR) return null;
  return year;
}

export function containsNullByte(value: string | null | undefined): boolean {
  return typeof value === 'string' && value.includes('\0');
}

export function containsControlChars(value: string | null | undefined): boolean {
  return typeof value === 'string' && /[\x00-\x1f\x7f]/.test(value);
}

function anyContainsNullByte(...values: Array<string | null | undefined>): boolean {
  return values.some((v) => containsNullByte(v));
}

const SEARCH_SYNTAX_META_RE = /[\x00-\x1f\x7f<>"=;/\\(){}\[\]`$*?!@#%^&|+]|--/;

export function hasSearchSyntaxMetachars(query: string): boolean {
  return SEARCH_SYNTAX_META_RE.test(query);
}

/**
 * Gates fuzzy pg_trgm (`%`) and slug-stripped matching so HTML/XSS/SQLi syntax payloads
 * (whose punctuation pg_trgm and slugify silently strip) cannot spuriously match unrelated
 * players or cities (e.g., `"><script>alert(1)</script>` -> `Alex Scrini`, sim=0.35).
 * Parameterized literal `ILIKE` matching always remains active.
 */
export function shouldUseFuzzyNameMatch(query: string): boolean {
  const trimmed = query.trim();
  if (trimmed.length < 3) return false;
  if (SEARCH_SYNTAX_META_RE.test(trimmed)) return false;
  const letters = trimmed.match(/\p{L}/gu);
  return (letters?.length ?? 0) >= 2;
}

export function escapeLikePattern(raw: string): string {
  return raw.replace(/[\\%_]/g, (ch) => `\\${ch}`);
}

function matchesEraYear(year: number, era: LeaderboardOptions['era']): boolean {
  if (!era || era === 'all') return true;
  if (era === '2020s') return year >= 2020;
  if (era === '2010s') return year >= 2010 && year <= 2019;
  if (era === '2000s') return year >= 2000 && year <= 2009;
  if (era === 'pre2000') return year > 1800 && year < 2000;
  return true;
}

function parseHighestScoreParts(hs: string | undefined): { runs: number; notOut: boolean } | null {
  if (!hs) return null;
  const trimmed = hs.trim();
  const match = trimmed.match(/^(\d+)(\*?)$/);
  if (!match) return null;
  return { runs: Number.parseInt(match[1], 10), notOut: match[2] === '*' };
}

function pickHigherScore(a: string | undefined, b: string | undefined): string | undefined {
  if (!a) return b;
  if (!b) return a;
  const pa = parseHighestScoreParts(a);
  const pb = parseHighestScoreParts(b);
  if (!pa) return b;
  if (!pb) return a;
  if (pb.runs !== pa.runs) return pb.runs > pa.runs ? b : a;
  if (pb.notOut !== pa.notOut) return pb.notOut ? b : a;
  return a;
}

function oversToBalls(overs: number | undefined): number {
  if (!overs || !Number.isFinite(overs) || overs <= 0) return 0;
  const whole = Math.floor(overs);
  const rem = Math.round((overs - whole) * 10);
  return whole * 6 + Math.min(Math.max(rem, 0), 5);
}

function ballsToOvers(balls: number): number {
  if (balls <= 0) return 0;
  const whole = Math.floor(balls / 6);
  const rem = balls % 6;
  return Number((whole + rem / 10).toFixed(1));
}

export function computeFormatCareerFromStints(
  stints: readonly PlayerSeasonStint[],
): PlayerFormatCareerRow[] {
  const groups = new Map<CricketFormat, PlayerSeasonStint[]>();
  for (const s of stints) {
    const arr = groups.get(s.format) ?? [];
    arr.push(s);
    groups.set(s.format, arr);
  }

  const rows: PlayerFormatCareerRow[] = [];
  for (const format of CANONICAL_FORMAT_ORDER) {
    const list = groups.get(format);
    if (!list || list.length === 0) continue;

    let matches = 0;
    let inningsBatted = 0;
    let runs = 0;
    let highestScore: string | undefined;
    let fifties = 0;
    let hundreds = 0;
    let totalBallsBowled = 0;
    let wickets = 0;
    let fiveWickets = 0;
    let catches = 0;
    let stumpings = 0;
    let firstYear: number | undefined;
    let lastYear: number | undefined;
    let fullStatsSeasons = 0;

    let bavgRuns = 0;
    let bavgOuts = 0;
    let srRuns = 0;
    let srBalls = 0;
    let bowlRunsConceded = 0;
    let bowlAvgWickets = 0;
    let econRuns = 0;
    let econBalls = 0;

    for (const s of list) {
      matches += s.matches;
      inningsBatted += s.inningsBatted ?? 0;
      runs += s.runs ?? 0;
      highestScore = pickHigherScore(highestScore, s.highestScore);
      fifties += s.fifties ?? 0;
      hundreds += s.hundreds ?? 0;
      wickets += s.wickets ?? 0;
      fiveWickets += s.fiveWickets ?? 0;
      catches += s.catches ?? 0;
      stumpings += s.stumpings ?? 0;
      if (s.coverageStatus === 'full_stats') fullStatsSeasons += 1;
      if (s.seasonStartYear > 1800) {
        firstYear = firstYear === undefined ? s.seasonStartYear : Math.min(firstYear, s.seasonStartYear);
        lastYear = lastYear === undefined ? s.seasonStartYear : Math.max(lastYear, s.seasonStartYear);
      }

      const adv = s.advancedStats;
      const ballsBowled =
        adv?.balls_bowled && adv.balls_bowled > 0
          ? adv.balls_bowled
          : oversToBalls(s.oversBowled);
      totalBallsBowled += ballsBowled;

      // Batting avg matched numerator/denominator
      if (adv?.not_outs !== undefined && s.inningsBatted !== undefined) {
        bavgRuns += s.runs ?? 0;
        bavgOuts += Math.max(s.inningsBatted - adv.not_outs, 0);
      } else if (s.battingAvg !== undefined && s.battingAvg > 0 && s.runs !== undefined) {
        bavgRuns += s.runs;
        bavgOuts += s.runs / s.battingAvg;
      } else if (s.runs === 0 && s.battingAvg === 0 && s.inningsBatted && s.inningsBatted > 0) {
        bavgOuts += s.inningsBatted;
      }

      // Strike rate matched numerator/denominator
      if (adv?.balls_faced && adv.balls_faced > 0) {
        srRuns += s.runs ?? 0;
        srBalls += adv.balls_faced;
      } else if (s.strikeRate !== undefined && s.strikeRate > 0 && s.runs !== undefined) {
        srRuns += s.runs;
        srBalls += (s.runs * 100) / s.strikeRate;
      }

      // Bowling avg & economy matched numerator/denominator
      let rc: number | undefined;
      if (adv?.runs_conceded !== undefined) {
        rc = adv.runs_conceded;
      } else if (s.bowlingAvg !== undefined && s.wickets && s.wickets > 0) {
        rc = s.bowlingAvg * s.wickets;
      } else if (s.economy !== undefined && ballsBowled > 0) {
        rc = s.economy * (ballsBowled / 6);
      }
      if (rc !== undefined) {
        bowlRunsConceded += rc;
        bowlAvgWickets += s.wickets ?? 0;
        if (ballsBowled > 0) {
          econRuns += rc;
          econBalls += ballsBowled;
        }
      }
    }

    rows.push({
      format,
      matches,
      inningsBatted,
      runs,
      highestScore,
      battingAvg: bavgOuts > 0 ? Number((bavgRuns / bavgOuts).toFixed(2)) : undefined,
      strikeRate: srBalls > 0 ? Number(((srRuns * 100) / srBalls).toFixed(2)) : undefined,
      fifties,
      hundreds,
      oversBowled: ballsToOvers(totalBallsBowled),
      wickets,
      bowlingAvg:
        bowlAvgWickets > 0 ? Number((bowlRunsConceded / bowlAvgWickets).toFixed(2)) : undefined,
      economy: econBalls > 0 ? Number(((econRuns * 6) / econBalls).toFixed(2)) : undefined,
      fiveWickets,
      catches,
      stumpings,
      firstYear,
      lastYear,
      fullStatsSeasons,
      totalSeasons: list.length,
    });
  }

  return rows;
}

/**
 * Pure deterministic squad selector for `/teams/[slug]?comp=<competitionSlug>&season=<seasonLabel>`.
 * Backwards-compatible with legacy `?season=<seasonLabel>` links.
 */
export function selectTeamSquad(
  seasons: readonly TeamSeasonSquad[],
  compParam?: string | null,
  seasonParam?: string | null,
): TeamSeasonSquad | undefined {
  if (seasons.length === 0) return undefined;
  const comp = (compParam ?? '').trim().toLowerCase();
  const season = (seasonParam ?? '').trim();
  const seasonSlug = season && !containsNullByte(season) ? slugifySegment(season) : '';

  const matchesSeason = (sq: TeamSeasonSquad) =>
    sq.seasonLabel === season ||
    (seasonSlug.length > 0 && slugifySegment(sq.seasonLabel) === seasonSlug);

  const pickRichest = (candidates: readonly TeamSeasonSquad[]): TeamSeasonSquad | undefined => {
    if (candidates.length === 0) return undefined;
    let best = candidates[0];
    let bestHasStats = best.players.some((p) => p.matches > 0) ? 1 : 0;
    for (let i = 1; i < candidates.length; i += 1) {
      const cand = candidates[i];
      const candHasStats = cand.players.some((p) => p.matches > 0) ? 1 : 0;
      if (
        candHasStats > bestHasStats ||
        (candHasStats === bestHasStats && cand.players.length > best.players.length)
      ) {
        best = cand;
        bestHasStats = candHasStats;
      }
    }
    return best;
  };

  if (comp && season) {
    const exact = seasons.find(
      (s) => s.competitionSlug.toLowerCase() === comp && matchesSeason(s),
    );
    if (exact) return exact;
  }
  if (comp) {
    const byComp = seasons.find((s) => s.competitionSlug.toLowerCase() === comp);
    if (byComp) return byComp;
  }
  if (season) {
    const bySeason = pickRichest(seasons.filter(matchesSeason));
    if (bySeason) return bySeason;
  }
  return seasons[0];
}

export function summarizePlayer(
  player: PlayerRecord,
  careerArchive: readonly PlayerCareerArchiveRow[] = [],
): PlayerCareerSummary {
  const formatsSet = new Set<CricketFormat>();
  const t20Leagues = new Set<string>();
  const t20Countries = new Set<string>();
  const t20Codes = new Set<string>();

  const compCountryBySlug = new Map(SEED_COMPETITIONS.map((c) => [c.slug, c.country]));

  let highestTier = 5;
  let testMatches = 0, testRuns = 0, testWickets = 0;
  let odiMatches = 0, odiRuns = 0, odiWickets = 0;
  let t20iMatches = 0, t20iRuns = 0, t20iWickets = 0;
  let firstClassMatches = 0, firstClassRuns = 0, firstClassWickets = 0;
  let listAMatches = 0, listARuns = 0, listAWickets = 0;
  let franchiseT20Matches = 0, franchiseT20Runs = 0, franchiseT20Wickets = 0;
  let domesticT20Matches = 0, domesticT20Runs = 0, domesticT20Wickets = 0;
  let totalMatches = 0, totalRuns = 0, totalWickets = 0;
  let totalCatches = 0, totalStumpings = 0;
  let careerFirstYear: number | undefined;
  let careerLastYear: number | undefined;
  let fullStatsStints = 0;
  let matchdayStints = 0;

  for (const s of player.stints) {
    formatsSet.add(s.format);
    if (s.tierLevel < highestTier) highestTier = s.tierLevel;
    if (s.coverageStatus === 'full_stats') fullStatsStints += 1;
    if (s.coverageStatus === 'matchday_sheets') matchdayStints += 1;

    totalMatches += s.matches;
    totalRuns += s.runs ?? 0;
    totalWickets += s.wickets ?? 0;
    totalCatches += s.catches ?? 0;
    totalStumpings += s.stumpings ?? 0;
    if (s.seasonStartYear > 1800) {
      careerFirstYear =
        careerFirstYear === undefined ? s.seasonStartYear : Math.min(careerFirstYear, s.seasonStartYear);
      careerLastYear =
        careerLastYear === undefined ? s.seasonStartYear : Math.max(careerLastYear, s.seasonStartYear);
    }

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
    } else if (s.format === 'first_class') {
      firstClassMatches += s.matches;
      firstClassRuns += s.runs ?? 0;
      firstClassWickets += s.wickets ?? 0;
    } else if (s.format === 'list_a') {
      listAMatches += s.matches;
      listARuns += s.runs ?? 0;
      listAWickets += s.wickets ?? 0;
    } else if (s.format === 'franchise_t20') {
      franchiseT20Matches += s.matches;
      franchiseT20Runs += s.runs ?? 0;
      franchiseT20Wickets += s.wickets ?? 0;
      t20Leagues.add(s.competitionSlug);
      t20Codes.add(s.competitionShortName);
      const ctry = compCountryBySlug.get(s.competitionSlug);
      if (ctry) t20Countries.add(ctry);
    } else if (s.format === 'domestic_t20') {
      domesticT20Matches += s.matches;
      domesticT20Runs += s.runs ?? 0;
      domesticT20Wickets += s.wickets ?? 0;
    }
  }

  const hasCareerArchive = careerArchive.length > 0;

  let evidenceTier: EvidenceTier = 'D';
  if (fullStatsStints >= 2) evidenceTier = 'A';
  else if (fullStatsStints >= 1 || matchdayStints >= 2) evidenceTier = 'B';
  else if (player.stints.length >= 1 || hasCareerArchive) evidenceTier = 'C';

  const isDualNational = player.nationalTeamCodes.length >= 2;
  const isAllFormat =
    player.isAllFormat || (testMatches > 0 && odiMatches > 0 && t20iMatches > 0);
  // Strict Bug 6 invariant: Associate breakthroughs must carry at least one non-Full-Member team code.
  const isAssociateBreakthrough =
    hasAssociateTeamCode(player.nationalTeamCodes) && franchiseT20Matches > 0;

  const birthCitySlug = player.birthCity ? slugifySegment(player.birthCity) || undefined : undefined;

  return {
    slug: player.slug,
    fullName: player.fullName,
    nationality: player.nationality,
    nationalTeamCodes: player.nationalTeamCodes,
    gender: player.gender,
    role: player.role,
    totalStints: player.stints.length,
    fullStatsStints,
    matchdayStints,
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
    firstClassMatches,
    firstClassRuns,
    firstClassWickets,
    listAMatches,
    listARuns,
    listAWickets,
    franchiseT20Matches,
    franchiseT20Runs,
    franchiseT20Wickets,
    domesticT20Matches,
    domesticT20Runs,
    domesticT20Wickets,
    totalMatches,
    totalRuns,
    totalWickets,
    totalCatches,
    totalStumpings,
    careerFirstYear,
    careerLastYear,
    battingHand: player.battingHand,
    bowlingStyle: player.bowlingStyle,
    birthCity: player.birthCity,
    birthCitySlug,
    hasCareerArchive,
    distinctT20Leagues: t20Leagues.size,
    distinctT20Countries: t20Countries.size,
    t20LeagueCodes: Array.from(t20Codes).sort(),
    evidenceTier,
    isIndexable: player.stints.length > 0 || hasCareerArchive,
    isAllFormat,
    isDualNational,
    isAssociateBreakthrough,
    originClubSlug: player.originClubSlug,
    originSchoolSlug: player.originSchoolSlug,
  };
}

export interface CricketRepository {
  getSiteStats(options?: { fresh?: boolean }): Promise<SiteStats>;
  listPlayers(limit?: number, offset?: number): Promise<PlayerCareerSummary[]>;
  listPlayersFiltered(options?: PlayerFilterOptions): Promise<PaginatedPlayers>;
  listIndexablePlayerSlugs(page: number, pageSize?: number): Promise<string[]>;
  getPlayerBySlug(slug: string): Promise<PlayerProfileData | null>;
  listCompetitions(): Promise<CompetitionRecord[]>;
  getCompetitionBySlug(
    slug: string,
    options?: PaginationOptions,
  ): Promise<{ competition: CompetitionRecord; alumni: PaginatedResult<PlayerCareerSummary> } | null>;
  getCompetitionSeason(compSlug: string, seasonSlug: string): Promise<CompetitionSeasonScorecard | null>;
  listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]>;
  listTeamsPaginated(
    options?: TeamFilterOptions,
  ): Promise<{ teams: PaginatedResult<TeamRecord>; countries: string[] }>;
  getTeamBySlug(
    slug: string,
    options?: PaginationOptions,
  ): Promise<{
    team: TeamRecord;
    alumni: PaginatedResult<PlayerCareerSummary>;
    stats: TeamAlumniStats;
  } | null>;
  getTeamSeasonBreakdown(teamSlug: string): Promise<TeamSeasonBreakdown>;
  listNations(): Promise<NationRecord[]>;
  listNationDirectory(): Promise<NationDirectoryEntry[]>;
  getNationByCode(
    code: string,
    options?: NationDetailOptions,
  ): Promise<{
    nation: NationDirectoryEntry;
    players: PaginatedResult<PlayerCareerSummary>;
    competitions: CompetitionRecord[];
    teams: TeamRecord[];
  } | null>;
  listPathways(): Promise<PathwayDefinition[]>;
  getPathwayBySlug(slug: string, options?: PaginationOptions): Promise<PathwayDetail | null>;
  listU19Cohorts(): Promise<U19CohortSummary[]>;
  getU19Cohort(year: number, gender?: Gender): Promise<U19CohortSummary | null>;
  getGlobetrotters(options?: GlobetrotterFilterOptions): Promise<PaginatedResult<PlayerCareerSummary>>;
  getMultiFormatAndDualNationals(options?: MultiFormatFilterOptions): Promise<{
    allFormat: PaginatedResult<PlayerCareerSummary>;
    dualNationals: PaginatedResult<PlayerCareerSummary>;
  }>;
  getAssociateBreakthroughs(options?: PaginationOptions): Promise<{
    players: PaginatedResult<PlayerCareerSummary>;
    nations: NationDirectoryEntry[];
  }>;
  getFeederRankings(): Promise<FeederRankingEntry[]>;
  listHonorCategories(): Promise<HonorCategorySummary[]>;
  getHonorsBySlug(
    slug: string,
    options?: HonorFilterOptions,
  ): Promise<{
    category: HonorCategorySummary;
    recipients: PaginatedResult<HonorRecipientEntry>;
  } | null>;
  getWomensCricketHub(): Promise<WomensCricketHubData>;
  listSchoolsDirectory(options?: SchoolFilterOptions): Promise<{
    schools: PaginatedResult<SchoolDirectoryEntry>;
    countries: string[];
  }>;
  getRelatedPlayers(playerSlug: string, limit?: number): Promise<RelatedPlayerLink[]>;
  getLeaderboard(options?: LeaderboardOptions): Promise<LeaderboardEntry[]>;
  listCities(options?: CityFilterOptions): Promise<{
    cities: PaginatedResult<CityDirectoryEntry>;
    countries: string[];
  }>;
  getCityBySlug(slug: string, options?: PaginationOptions): Promise<CityDetail | null>;
  listArchetypes(): Promise<ArchetypeSummary[]>;
  getArchetypeBySlug(slug: string, options?: ArchetypeFilterOptions): Promise<ArchetypeDetail | null>;
  typeaheadSearch(query: string, options?: TypeaheadSearchOptions): Promise<TypeaheadItem[]>;
  search(query: string): Promise<SearchResults>;
  fetchPlayersCsvBatch(cursor: PlayerCsvCursor | null, batchSize?: number): Promise<PlayerCsvExportRow[]>;
  getSitemapCounts(): Promise<SitemapCounts>;
  listTeamAndClubSitemapEntries(
    page: number,
    pageSize?: number,
  ): Promise<Array<{ slug: string; isClub: boolean }>>;
  listCitySlugs(page: number, pageSize?: number): Promise<string[]>;
  close?(): Promise<void>;
}

/**
 * Pilot-seed repository used when DATABASE_URL is unset/empty (offline & CI verification).
 * Shares 100% of the exact TypeScript contracts and bug fixes with PostgresCricketRepository.
 */
export class SeedCricketRepository implements CricketRepository {
  private readonly summaries: PlayerCareerSummary[];
  private readonly playersBySlug: Map<string, PlayerRecord>;
  private readonly summaryBySlug: Map<string, PlayerCareerSummary>;

  constructor() {
    this.summaries = SEED_PLAYERS.map((p) => summarizePlayer(p, []));
    this.playersBySlug = new Map(SEED_PLAYERS.map((p) => [p.slug, p]));
    this.summaryBySlug = new Map(this.summaries.map((s) => [s.slug, s]));
  }

  async getSiteStats(): Promise<SiteStats> {
    const indexable = this.summaries.filter((s) => s.isIndexable);
    const totalCompetitionSeasons = SEED_COMPETITIONS.reduce((acc, c) => acc + c.seasons.length, 0);
    const schoolsCount = SEED_TEAMS.filter(
      (t) => t.teamType === 'school' || t.teamType === 'university',
    ).length;
    const citySlugs = new Set(
      indexable.map((s) => s.birthCitySlug).filter((x): x is string => Boolean(x)),
    );
    const totalHonors = SEED_PLAYERS.reduce((acc, p) => acc + p.honors.length, 0);
    const u19Cohorts = await this.listU19Cohorts();

    return {
      dataBackend: 'seed',
      totalPlayers: SEED_PLAYERS.length,
      indexablePlayers: indexable.length,
      totalCompetitions: SEED_COMPETITIONS.length,
      totalCompetitionSeasons,
      totalTeams: SEED_TEAMS.length,
      totalNations: SEED_NATIONS.length,
      totalSchools: schoolsCount,
      totalCities: citySlugs.size,
      totalU19Cohorts: u19Cohorts.length,
      totalStints: SEED_PLAYERS.reduce((acc, p) => acc + p.stints.length, 0),
      careerArchiveRows: 0,
      careerArchivePlayers: 0,
      totalHonors,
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
    const role = options.role ?? 'all';
    const nation = (options.nation ?? '').trim();
    const tier = options.tier ?? 'all';
    const q = (options.q ?? '').trim().toLowerCase();
    const sort = options.sort ?? 'matches';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const page = options.page ?? 1;
    if (
      anyContainsNullByte(
        options.format,
        options.gender,
        options.role,
        options.nation,
        options.tier,
        options.q,
        options.sort,
      )
    ) {
      return emptyPaginatedResult(pageSize);
    }

    let filtered = this.summaries.filter((s) => s.isIndexable);
    if (gender !== 'all') filtered = filtered.filter((s) => s.gender === gender);
    if (role !== 'all') filtered = filtered.filter((s) => s.role === role);
    if (tier !== 'all') filtered = filtered.filter((s) => s.evidenceTier === tier);
    if (nation) {
      const dir = await this.listNationDirectory();
      const resolved = resolveNationFilter(nation, [...dir, ...NATION_META_DIRECTORY]);
      const targetCode = resolved.code.toUpperCase();
      const targetNameLower = resolved.name.toLowerCase();
      filtered = filtered.filter(
        (s) =>
          s.nationalTeamCodes.some((c) => c.toUpperCase() === targetCode) ||
          s.nationality.toLowerCase() === targetNameLower,
      );
    }
    if (q) {
      filtered = filtered.filter(
        (s) =>
          s.fullName.toLowerCase().includes(q) ||
          s.slug.toLowerCase().includes(q) ||
          s.nationality.toLowerCase().includes(q),
      );
    }

    if (format === 'all_format') {
      filtered = filtered.filter((s) => s.isAllFormat);
    } else if (format === 'associate') {
      filtered = filtered.filter((s) => s.isAssociateBreakthrough);
    } else if (format !== 'all') {
      filtered = filtered.filter((s) => hasFormatMatches(s, format));
    }

    const sorted = [...filtered].sort((a, b) => {
      if (sort === 'runs') return b.totalRuns - a.totalRuns || b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug);
      if (sort === 'wickets') return b.totalWickets - a.totalWickets || b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug);
      if (sort === 'name') return a.fullName.localeCompare(b.fullName) || a.slug.localeCompare(b.slug);
      if (sort === 'recent') return (b.careerLastYear ?? 0) - (a.careerLastYear ?? 0) || b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug);
      return b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug);
    });

    return paginateArray(sorted, page, pageSize);
  }

  async listIndexablePlayerSlugs(page: number, pageSize = SITEMAP_SHARD_SIZE): Promise<string[]> {
    const safeSize = Math.max(1, Math.trunc(pageSize));
    const offset = computeSafeSitemapOffset(page, safeSize);
    if (offset === null) return [];
    const sorted = this.summaries
      .filter((s) => s.isIndexable)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug))
      .map((s) => s.slug);
    return sorted.slice(offset, offset + safeSize);
  }

  async getPlayerBySlug(slug: string): Promise<PlayerProfileData | null> {
    if (containsNullByte(slug)) return null;
    const player = this.playersBySlug.get(slug);
    if (!player) return null;
    const summary = this.summaryBySlug.get(slug) ?? summarizePlayer(player, []);
    const formatCareer = computeFormatCareerFromStints(player.stints);
    const careerArchive: PlayerCareerArchiveRow[] = [];
    const hydrated: PlayerRecord = {
      ...player,
      pathwaySummary:
        player.pathwaySummary && player.pathwaySummary.trim().length > 0
          ? player.pathwaySummary
          : buildPlayerPathwaySummary(player, summary, careerArchive),
    };
    return { player: hydrated, summary, formatCareer, careerArchive };
  }

  async listCompetitions(): Promise<CompetitionRecord[]> {
    return SEED_COMPETITIONS;
  }

  async getCompetitionBySlug(slug: string, options?: PaginationOptions) {
    if (containsNullByte(slug)) return null;
    const competition = SEED_COMPETITIONS.find((c) => c.slug === slug);
    if (!competition) return null;
    const alumniAll = SEED_PLAYERS.filter((p) => p.stints.some((s) => s.competitionSlug === slug))
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));
    const pageSize = clampPageSize(options?.pageSize, 50, 10, 200);
    return {
      competition,
      alumni: paginateArray(alumniAll, options?.page ?? 1, pageSize),
    };
  }

  async listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]> {
    if (!types || types.length === 0) return SEED_TEAMS;
    if (types.some((t) => containsNullByte(t))) return [];
    const set = new Set(types);
    return SEED_TEAMS.filter((t) => set.has(t.teamType));
  }

  async listTeamsPaginated(options: TeamFilterOptions = {}) {
    const allowed = options.allowedTypes?.length ? new Set(options.allowedTypes) : null;
    const typeFilter = options.type ?? 'all';
    const countryFilter = (options.country ?? '').trim().toLowerCase();
    const q = (options.q ?? '').trim().toLowerCase();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    if (
      anyContainsNullByte(options.type, options.country, options.q) ||
      options.allowedTypes?.some((t) => containsNullByte(t))
    ) {
      return { teams: emptyPaginatedResult<TeamRecord>(pageSize), countries: [] };
    }

    const base = SEED_TEAMS.filter((t) => (!allowed ? true : allowed.has(t.teamType)));
    const countries = Array.from(new Set(base.map((t) => t.country))).sort();

    const filtered = base
      .filter((t) => (typeFilter === 'all' ? true : t.teamType === typeFilter))
      .filter((t) => (!countryFilter ? true : t.country.toLowerCase() === countryFilter))
      .filter((t) =>
        !q
          ? true
          : t.name.toLowerCase().includes(q) ||
            t.shortName.toLowerCase().includes(q) ||
            t.country.toLowerCase().includes(q),
      )
      .sort((a, b) => a.name.localeCompare(b.name));

    return {
      teams: paginateArray(filtered, options.page ?? 1, pageSize),
      countries,
    };
  }

  async getTeamBySlug(slug: string, options?: PaginationOptions) {
    if (containsNullByte(slug)) return null;
    const team = SEED_TEAMS.find((t) => t.slug === slug);
    if (!team) return null;
    const alumniAll = SEED_PLAYERS.filter(
      (p) =>
        p.originClubSlug === slug ||
        p.originSchoolSlug === slug ||
        p.stints.some((s) => s.teamSlug === slug),
    )
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));
    const stats: TeamAlumniStats = {
      internationalGraduates: alumniAll.filter(
        (a) => a.testMatches > 0 || a.odiMatches > 0 || a.t20iMatches > 0,
      ).length,
      testGraduates: alumniAll.filter((a) => a.testMatches > 0).length,
      franchiseGraduates: alumniAll.filter((a) => a.franchiseT20Matches > 0).length,
    };
    const pageSize = clampPageSize(options?.pageSize, 50, 1, 200);
    return {
      team,
      alumni: paginateArray(alumniAll, options?.page ?? 1, pageSize),
      stats,
    };
  }

  async listNations(): Promise<NationRecord[]> {
    return SEED_NATIONS;
  }

  async listNationDirectory(): Promise<NationDirectoryEntry[]> {
    const indexable = this.summaries.filter((s) => s.isIndexable);
    return SEED_NATIONS.map((n) => {
      const meta = resolveNationMeta(n.code, n.name);
      const matched = indexable.filter(
        (p) =>
          p.nationalTeamCodes.includes(meta.code) ||
          p.nationality.toLowerCase() === meta.name.toLowerCase(),
      );
      return {
        ...meta,
        playerCount: matched.length,
        womenCount: matched.filter((p) => p.gender === 'women').length,
        allFormatCount: matched.filter((p) => p.isAllFormat).length,
      };
    });
  }

  async getNationByCode(code: string, options: NationDetailOptions = {}) {
    if (containsControlChars(code)) return null;
    const upper = code.trim().toUpperCase();
    const dir = await this.listNationDirectory();
    const nation = dir.find((n) => n.code.toUpperCase() === upper);
    if (!nation) return null;

    const gender = options.gender ?? 'all';
    const format = options.format ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const hasNullFilter = anyContainsNullByte(options.gender, options.format);

    let matched = hasNullFilter
      ? []
      : this.summaries.filter(
          (p) =>
            p.isIndexable &&
            (p.nationalTeamCodes.includes(upper) ||
              p.nationality.toLowerCase() === nation.name.toLowerCase()),
        );
    if (!hasNullFilter) {
      if (gender !== 'all') matched = matched.filter((p) => p.gender === gender);
      if (format !== 'all') matched = matched.filter((p) => hasFormatMatches(p, format));
    }
    matched.sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));

    const competitions = SEED_COMPETITIONS.filter(
      (c) => c.country.toLowerCase() === nation.name.toLowerCase(),
    );
    const teams = SEED_TEAMS.filter(
      (t) => t.country.toLowerCase() === nation.name.toLowerCase(),
    );
    return {
      nation,
      players: paginateArray(matched, options.page ?? 1, pageSize),
      competitions,
      teams,
    };
  }

  async listPathways(): Promise<PathwayDefinition[]> {
    return SEED_PATHWAY_TEMPLATES.map((tpl) => {
      const graduates: PlayerCareerSummary[] = [];
      let totalYears = 0;
      let yearSamples = 0;

      for (const player of SEED_PLAYERS) {
        const summary = this.summaryBySlug.get(player.slug)!;
        if (!summary.isIndexable) continue;
        if (tpl.slug === 'associate-t20i-to-franchise-t20') {
          if (summary.isAssociateBreakthrough) {
            graduates.push(summary);
          }
          continue;
        }
        const fromStints = player.stints.filter((s) => s.competitionSlug === tpl.fromSlug);
        const toStints = player.stints.filter((s) => s.competitionSlug === tpl.toSlug);

        if (fromStints.length > 0 && toStints.length > 0) {
          graduates.push(summary);
          const minFrom = Math.min(...fromStints.map((s) => s.seasonStartYear));
          const minTo = Math.min(...toStints.map((s) => s.seasonStartYear));
          if (minTo >= minFrom) {
            totalYears += minTo - minFrom;
            yearSamples += 1;
          }
        }
      }

      graduates.sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));

      return {
        ...tpl,
        avgYearsToStepUp: yearSamples > 0 ? Number((totalYears / yearSamples).toFixed(1)) : 2.5,
        totalGraduates: graduates.length,
        graduates,
      };
    });
  }

  async getPathwayBySlug(slug: string, options?: PaginationOptions): Promise<PathwayDetail | null> {
    if (containsNullByte(slug)) return null;
    const all = await this.listPathways();
    const pathway = all.find((p) => p.slug === slug);
    if (!pathway) return null;
    const pageSize = clampPageSize(options?.pageSize, 50, 10, 200);
    return {
      pathway,
      graduatesPage: paginateArray(pathway.graduates, options?.page ?? 1, pageSize),
    };
  }

  async listU19Cohorts(): Promise<U19CohortSummary[]> {
    const keys = Object.keys(U19_COHORT_META_BY_KEY);
    const cohorts: U19CohortSummary[] = [];
    for (const key of keys) {
      const [genderStr, yearStr] = key.split(':');
      const gender: Gender = genderStr === 'women' ? 'women' : 'men';
      const year = Number(yearStr);
      cohorts.push(this.buildU19Cohort(year, gender));
    }
    return cohorts.sort((a, b) => b.year - a.year || a.gender.localeCompare(b.gender));
  }

  async getU19Cohort(year: number, gender?: Gender): Promise<U19CohortSummary | null> {
    if (
      !Number.isSafeInteger(year) ||
      year < MIN_U19_YEAR ||
      year > MAX_U19_YEAR ||
      containsNullByte(gender)
    ) {
      return null;
    }
    if (gender) {
      if (!U19_COHORT_META_BY_KEY[`${gender}:${year}`]) return null;
      return this.buildU19Cohort(year, gender);
    }
    if (U19_COHORT_META_BY_KEY[`men:${year}`]) return this.buildU19Cohort(year, 'men');
    if (U19_COHORT_META_BY_KEY[`women:${year}`]) return this.buildU19Cohort(year, 'women');
    return null;
  }

  private buildU19Cohort(year: number, gender: Gender): U19CohortSummary {
    const meta = getU19TournamentMeta(year, gender);
    const matchingRecords = SEED_PLAYERS.filter(
      (p) => p.gender === gender && p.u19WorldCupYears?.includes(year),
    );
    const summaries = matchingRecords
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));

    let testDebuts = 0;
    let internationalDebuts = 0;
    let iplWplGraduates = 0;

    for (const p of matchingRecords) {
      const s = this.summaryBySlug.get(p.slug)!;
      if (s.testMatches > 0) testDebuts += 1;
      if (s.testMatches > 0 || s.odiMatches > 0 || s.t20iMatches > 0) internationalDebuts += 1;
      if (
        p.stints.some(
          (st) =>
            st.competitionSlug === 'indian-premier-league' ||
            st.competitionSlug === 'womens-premier-league',
        )
      ) {
        iplWplGraduates += 1;
      }
    }

    return {
      year,
      gender,
      competitionSlug: meta.competitionSlug,
      competitionName: meta.competitionName,
      hostCountry: meta.hostCountry,
      winner: meta.winner,
      totalPlayers: summaries.length,
      players: summaries,
      testDebuts,
      internationalDebuts,
      iplWplGraduates,
    };
  }

  async getGlobetrotters(
    options: GlobetrotterFilterOptions = {},
  ): Promise<PaginatedResult<PlayerCareerSummary>> {
    const minLeagues = Number.isFinite(options.minLeagues)
      ? Math.min(Math.max(Math.trunc(options.minLeagues!), 1), 100)
      : 3;
    const gender = options.gender ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    if (containsNullByte(options.gender)) return emptyPaginatedResult(pageSize);
    const filtered = this.summaries
      .filter(
        (s) =>
          s.isIndexable &&
          s.distinctT20Leagues >= minLeagues &&
          (gender === 'all' || s.gender === gender),
      )
      .sort(
        (a, b) =>
          b.distinctT20Leagues - a.distinctT20Leagues ||
          b.franchiseT20Matches - a.franchiseT20Matches ||
          a.slug.localeCompare(b.slug),
      );
    return paginateArray(filtered, options.page ?? 1, pageSize);
  }

  async getMultiFormatAndDualNationals(options: MultiFormatFilterOptions = {}) {
    const gender = options.gender ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    if (containsNullByte(options.gender)) {
      return {
        allFormat: emptyPaginatedResult<PlayerCareerSummary>(pageSize),
        dualNationals: emptyPaginatedResult<PlayerCareerSummary>(pageSize),
      };
    }
    const indexable = this.summaries.filter(
      (s) => s.isIndexable && (gender === 'all' || s.gender === gender),
    );
    const allFormatList = indexable
      .filter((s) => s.isAllFormat)
      .sort(
        (a, b) =>
          b.testMatches + b.odiMatches + b.t20iMatches - (a.testMatches + a.odiMatches + a.t20iMatches) ||
          a.slug.localeCompare(b.slug),
      );
    const dualList = indexable
      .filter((s) => s.isDualNational)
      .sort(
        (a, b) =>
          b.testMatches + b.odiMatches + b.t20iMatches - (a.testMatches + a.odiMatches + a.t20iMatches) ||
          a.slug.localeCompare(b.slug),
      );
    return {
      allFormat: paginateArray(allFormatList, options.page ?? 1, pageSize),
      dualNationals: paginateArray(dualList, options.dnPage ?? 1, pageSize),
    };
  }

  async getAssociateBreakthroughs(options: PaginationOptions = {}) {
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const playersAll = this.summaries
      .filter((s) => s.isIndexable && s.isAssociateBreakthrough)
      .sort(
        (a, b) =>
          b.distinctT20Leagues - a.distinctT20Leagues ||
          b.franchiseT20Matches - a.franchiseT20Matches ||
          a.slug.localeCompare(b.slug),
      );
    const nations = (await this.listNationDirectory()).filter((n) => n.status === 'associate');
    return {
      players: paginateArray(playersAll, options.page ?? 1, pageSize),
      nations,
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
      const alumni = SEED_PLAYERS.filter(
        (p) =>
          p.originClubSlug === team.slug ||
          p.originSchoolSlug === team.slug ||
          p.stints.some((s) => s.teamSlug === team.slug),
      )
        .map((p) => this.summaryBySlug.get(p.slug)!)
        .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));

      if (alumni.length === 0) continue;

      entries.push({
        team,
        totalAlumni: alumni.length,
        internationalGraduates: alumni.filter((a) => a.testMatches > 0 || a.odiMatches > 0 || a.t20iMatches > 0).length,
        testGraduates: alumni.filter((a) => a.testMatches > 0).length,
        franchiseGraduates: alumni.filter((a) => a.franchiseT20Matches > 0).length,
        notableAlumni: alumni.slice(0, 5),
      });
    }

    return entries.sort(
      (a, b) =>
        b.internationalGraduates - a.internationalGraduates ||
        b.testGraduates - a.testGraduates ||
        b.totalAlumni - a.totalAlumni,
    );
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

  async getHonorsBySlug(slug: string, options: HonorFilterOptions = {}) {
    if (containsNullByte(slug)) return null;
    const categories = await this.listHonorCategories();
    const category = categories.find((c) => c.slug === slug);
    if (!category) return null;
    const gender = options.gender ?? 'all';
    const q = (options.q ?? '').trim().toLowerCase();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    if (anyContainsNullByte(options.gender, options.q)) {
      return { category, recipients: emptyPaginatedResult<HonorRecipientEntry>(pageSize) };
    }

    const recipients: HonorRecipientEntry[] = [];
    for (const p of SEED_PLAYERS) {
      if (gender !== 'all' && p.gender !== gender) continue;
      for (const h of p.honors) {
        if (h.honorType !== category.honorType) continue;
        if (
          q &&
          !p.fullName.toLowerCase().includes(q) &&
          !p.nationality.toLowerCase().includes(q) &&
          !h.title.toLowerCase().includes(q) &&
          !h.teamOrNation.toLowerCase().includes(q)
        ) {
          continue;
        }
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
    recipients.sort(
      (a, b) =>
        (b.year ?? 0) - (a.year ?? 0) ||
        (a.capNumber ?? Number.MAX_SAFE_INTEGER) - (b.capNumber ?? Number.MAX_SAFE_INTEGER) ||
        a.playerName.localeCompare(b.playerName),
    );
    return {
      category,
      recipients: paginateArray(recipients, options.page ?? 1, pageSize),
    };
  }

  async getWomensCricketHub(): Promise<WomensCricketHubData> {
    const women = this.summaries.filter((s) => s.isIndexable && s.gender === 'women');
    const allFormatWomen = women
      .filter((w) => w.isAllFormat)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));
    const globetrotterWomen = women
      .filter((w) => w.distinctT20Leagues >= 2)
      .sort(
        (a, b) =>
          b.distinctT20Leagues - a.distinctT20Leagues ||
          b.franchiseT20Matches - a.franchiseT20Matches ||
          a.slug.localeCompare(b.slug),
      );
    const allCohorts = await this.listU19Cohorts();
    return {
      totalWomen: women.length,
      allFormatWomenTotal: allFormatWomen.length,
      globetrotterWomenTotal: globetrotterWomen.length,
      allFormatWomen: allFormatWomen.slice(0, 50),
      globetrotterWomen: globetrotterWomen.slice(0, 50),
      womensCompetitions: SEED_COMPETITIONS.filter((c) => c.gender === 'women'),
      womensU19Cohorts: allCohorts.filter((c) => c.gender === 'women'),
    };
  }

  async listSchoolsDirectory(options: SchoolFilterOptions = {}) {
    const typeFilter = options.type ?? 'all';
    const countryFilter = (options.country ?? '').trim().toLowerCase();
    const q = (options.q ?? '').trim().toLowerCase();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    if (anyContainsNullByte(options.type, options.country, options.q)) {
      return { schools: emptyPaginatedResult<SchoolDirectoryEntry>(pageSize), countries: [] };
    }

    const allSchoolTeams = SEED_TEAMS.filter(
      (t) => t.teamType === 'school' || t.teamType === 'university',
    );
    const countries = Array.from(new Set(allSchoolTeams.map((t) => t.country))).sort();

    const entries: SchoolDirectoryEntry[] = [];
    for (const t of allSchoolTeams) {
      if (typeFilter !== 'all' && t.teamType !== typeFilter) continue;
      if (countryFilter && t.country.toLowerCase() !== countryFilter) continue;
      if (q && !t.name.toLowerCase().includes(q) && !t.country.toLowerCase().includes(q)) continue;
      const alumni = SEED_PLAYERS.filter(
        (p) =>
          p.originSchoolSlug === t.slug ||
          p.originClubSlug === t.slug ||
          p.stints.some((s) => s.teamSlug === t.slug),
      )
        .map((p) => this.summaryBySlug.get(p.slug)!)
        .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));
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
    entries.sort((a, b) => b.totalAlumni - a.totalAlumni || b.testGraduates - a.testGraduates || a.name.localeCompare(b.name));
    return {
      schools: paginateArray(entries, options.page ?? 1, pageSize),
      countries,
    };
  }

  async getRelatedPlayers(playerSlug: string, limit = 6): Promise<RelatedPlayerLink[]> {
    if (containsNullByte(playerSlug)) return [];
    const target = this.playersBySlug.get(playerSlug);
    if (!target) return [];
    const targetFranchiseTeams = new Set(
      target.stints.filter((s) => s.format === 'franchise_t20').map((s) => s.teamSlug),
    );

    interface ScoredCandidate {
      prio: number;
      weight: number;
      link: RelatedPlayerLink;
    }

    const candidates: ScoredCandidate[] = [];
    for (const p of SEED_PLAYERS) {
      if (p.slug === playerSlug) continue;
      const summary = this.summaryBySlug.get(p.slug);
      if (!summary || !summary.isIndexable) continue;

      let prio = 0;
      let reason = '';
      if (target.originSchoolSlug && p.originSchoolSlug === target.originSchoolSlug) {
        prio = 1;
        reason = 'Same cricket school';
      } else if (target.originClubSlug && p.originClubSlug === target.originClubSlug) {
        prio = 2;
        reason = 'Same origin club / academy';
      } else if (
        target.u19WorldCupYears?.length &&
        p.u19WorldCupYears?.some((y) => target.u19WorldCupYears?.includes(y))
      ) {
        const yr = p.u19WorldCupYears.find((y) => target.u19WorldCupYears?.includes(y));
        prio = 3;
        reason = `${yr} U19 World Cup cohort`;
      } else {
        const sharedTeam = p.stints.find(
          (s) => s.format === 'franchise_t20' && targetFranchiseTeams.has(s.teamSlug),
        );
        if (sharedTeam) {
          prio = 4;
          reason = `${sharedTeam.teamName} teammate (${sharedTeam.seasonLabel})`;
        } else if (p.nationality === target.nationality && p.gender === target.gender) {
          prio = 5;
          reason = `${p.nationality} international peer`;
        }
      }

      if (prio > 0) {
        candidates.push({
          prio,
          weight: summary.totalMatches,
          link: {
            slug: p.slug,
            fullName: p.fullName,
            nationality: p.nationality,
            role: p.role,
            connectionReason: reason,
          },
        });
      }
    }

    candidates.sort(
      (a, b) => a.prio - b.prio || b.weight - a.weight || a.link.slug.localeCompare(b.link.slug),
    );
    return candidates.slice(0, limit).map((c) => c.link);
  }

  async search(query: string): Promise<SearchResults> {
    if (containsNullByte(query)) {
      return { query, players: [], competitions: [], teams: [], nations: [] };
    }
    const q = query.trim().toLowerCase();
    if (!q) {
      return { query, players: [], competitions: [], teams: [], nations: [] };
    }

    const players = this.summaries.filter(
      (p) =>
        p.isIndexable &&
        (p.fullName.toLowerCase().includes(q) ||
          p.nationality.toLowerCase().includes(q) ||
          p.nationalTeamCodes.some((c) => c.toLowerCase() === q) ||
          p.t20LeagueCodes.some((c) => c.toLowerCase().includes(q))),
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
    if (
      anyContainsNullByte(
        options.format,
        options.metric,
        options.gender,
        options.era,
        options.nation,
      )
    ) {
      return [];
    }
    const format = options.format ?? 'all';
    const metric = options.metric ?? 'runs';
    const gender = options.gender ?? 'all';
    const era = options.era ?? 'all';
    const nation = (options.nation ?? '').trim();
    const limit = Math.min(Math.max(options.limit ?? 50, 10), 200);
    const compSlugFilter = LEADERBOARD_COMP_MAP[format];
    const resolvedNation = nation
      ? resolveNationFilter(nation, [...(await this.listNationDirectory()), ...NATION_META_DIRECTORY])
      : null;
    const targetNationCode = resolvedNation ? resolvedNation.code.toUpperCase() : '';
    const targetNationNameLower = resolvedNation ? resolvedNation.name.toLowerCase() : '';

    const entries: LeaderboardEntry[] = [];
    for (const p of SEED_PLAYERS) {
      if (gender !== 'all' && p.gender !== gender) continue;
      if (
        resolvedNation &&
        !p.nationalTeamCodes.some((c) => c.toUpperCase() === targetNationCode) &&
        p.nationality.toLowerCase() !== targetNationNameLower
      ) {
        continue;
      }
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
      const inningsBatted = matchingStints.reduce((acc, s) => acc + (s.inningsBatted ?? 0), 0);
      const runs = matchingStints.reduce((acc, s) => acc + (s.runs ?? 0), 0);
      const hundreds = matchingStints.reduce((acc, s) => acc + (s.hundreds ?? 0), 0);
      const fifties = matchingStints.reduce((acc, s) => acc + (s.fifties ?? 0), 0);
      const wickets = matchingStints.reduce((acc, s) => acc + (s.wickets ?? 0), 0);
      const fiveWickets = matchingStints.reduce((acc, s) => acc + (s.fiveWickets ?? 0), 0);
      const dismissals = matchingStints.reduce((acc, s) => acc + (s.catches ?? 0) + (s.stumpings ?? 0), 0);
      const years = matchingStints.map((s) => s.seasonStartYear).filter((y) => y > 1800);

      let bavgRuns = 0;
      let bavgOuts = 0;
      let srRuns = 0;
      let srBalls = 0;
      let bowlRuns = 0;
      let bowlWkts = 0;
      let econRuns = 0;
      let econBalls = 0;

      for (const s of matchingStints) {
        const adv = s.advancedStats;
        const ballsBowled = adv?.balls_bowled && adv.balls_bowled > 0 ? adv.balls_bowled : oversToBalls(s.oversBowled);
        if (adv?.not_outs !== undefined && s.inningsBatted !== undefined) {
          bavgRuns += s.runs ?? 0;
          bavgOuts += Math.max(s.inningsBatted - adv.not_outs, 0);
        } else if (s.battingAvg && s.battingAvg > 0 && s.runs !== undefined) {
          bavgRuns += s.runs;
          bavgOuts += s.runs / s.battingAvg;
        }
        if (adv?.balls_faced && adv.balls_faced > 0) {
          srRuns += s.runs ?? 0;
          srBalls += adv.balls_faced;
        } else if (s.strikeRate && s.strikeRate > 0 && s.runs !== undefined) {
          srRuns += s.runs;
          srBalls += (s.runs * 100) / s.strikeRate;
        }
        let rc: number | undefined;
        if (adv?.runs_conceded !== undefined) rc = adv.runs_conceded;
        else if (s.bowlingAvg && s.wickets && s.wickets > 0) rc = s.bowlingAvg * s.wickets;
        else if (s.economy && ballsBowled > 0) rc = s.economy * (ballsBowled / 6);
        if (rc !== undefined) {
          bowlRuns += rc;
          bowlWkts += s.wickets ?? 0;
          if (ballsBowled > 0) {
            econRuns += rc;
            econBalls += ballsBowled;
          }
        }
      }

      const battingAvg = bavgOuts > 0 ? Number((bavgRuns / bavgOuts).toFixed(2)) : undefined;
      const strikeRate = srBalls > 0 ? Number(((srRuns * 100) / srBalls).toFixed(2)) : undefined;
      const bowlingAvg = bowlWkts > 0 ? Number((bowlRuns / bowlWkts).toFixed(2)) : undefined;
      const economy = econBalls > 0 ? Number(((econRuns * 6) / econBalls).toFixed(2)) : undefined;

      // Apply qualification gates for rate, milestone, and volume metrics
      if (metric === 'batting_avg') {
        const qualInns = inningsBatted > 0 ? inningsBatted : matches;
        if (qualInns < 5 || runs < 100 || battingAvg === undefined) continue;
      } else if (metric === 'bowling_avg') {
        if (wickets < 5 || bowlingAvg === undefined || bowlingAvg <= 0) continue;
      } else if (metric === 'hundreds' && hundreds <= 0) {
        continue;
      } else if (metric === 'fifties' && fifties <= 0) {
        continue;
      } else if (metric === 'five_wickets' && fiveWickets <= 0) {
        continue;
      } else if (metric === 'runs' && runs <= 0) {
        continue;
      } else if (metric === 'wickets' && wickets <= 0) {
        continue;
      } else if (metric === 'matches' && matches <= 0) {
        continue;
      } else if (metric === 'dismissals' && dismissals <= 0) {
        continue;
      }

      entries.push({
        rank: 0,
        slug: p.slug,
        fullName: p.fullName,
        nationality: p.nationality,
        nationalTeamCodes: p.nationalTeamCodes,
        gender: p.gender,
        role: p.role,
        matches,
        inningsBatted,
        runs,
        battingAvg,
        strikeRate,
        hundreds,
        fifties,
        wickets,
        bowlingAvg,
        economy,
        fiveWickets,
        dismissals,
        firstYear: years.length ? Math.min(...years) : undefined,
        lastYear: years.length ? Math.max(...years) : undefined,
        distinctLeagues: summary.distinctT20Leagues,
        evidenceTier: summary.evidenceTier,
      });
    }

    entries.sort((a, b) => {
      if (metric === 'batting_avg') {
        return (b.battingAvg ?? 0) - (a.battingAvg ?? 0) || b.runs - a.runs || a.fullName.localeCompare(b.fullName);
      }
      if (metric === 'bowling_avg') {
        return (a.bowlingAvg ?? 9999) - (b.bowlingAvg ?? 9999) || b.wickets - a.wickets || a.fullName.localeCompare(b.fullName);
      }
      if (metric === 'hundreds') {
        return b.hundreds - a.hundreds || b.runs - a.runs || a.fullName.localeCompare(b.fullName);
      }
      if (metric === 'fifties') {
        return b.fifties - a.fifties || b.runs - a.runs || a.fullName.localeCompare(b.fullName);
      }
      if (metric === 'five_wickets') {
        return b.fiveWickets - a.fiveWickets || b.wickets - a.wickets || a.fullName.localeCompare(b.fullName);
      }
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

  async listCities(options: CityFilterOptions = {}) {
    const countryFilter = (options.country ?? '').trim().toLowerCase();
    const q = (options.q ?? '').trim().toLowerCase();
    const slugQ = slugifySegment(q);
    const hasSlugQ = !hasSearchSyntaxMetachars(q) && slugQ.length >= 2;
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    if (anyContainsNullByte(options.country, options.q)) {
      return { cities: emptyPaginatedResult<CityDirectoryEntry>(pageSize), countries: [] };
    }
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
      if (
        q &&
        !group.city.toLowerCase().includes(q) &&
        !(hasSlugQ && slug.includes(slugQ)) &&
        !group.country.toLowerCase().includes(q)
      ) {
        continue;
      }
      const sorted = [...group.players].sort(
        (a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug),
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
    return {
      cities: paginateArray(cities, options.page ?? 1, pageSize),
      countries: allCountries,
    };
  }

  async getCityBySlug(slug: string, options?: PaginationOptions): Promise<CityDetail | null> {
    if (containsControlChars(slug)) return null;
    const normalizedSlug = slugifySegment(slug);
    if (!normalizedSlug) return null;

    const matchingPlayers = SEED_PLAYERS.filter(
      (p) => p.birthCity && slugifySegment(p.birthCity) === normalizedSlug,
    );
    const indexableSummaries = matchingPlayers
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .filter((s) => Boolean(s) && s.isIndexable)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));

    if (indexableSummaries.length === 0) return null;

    const firstWithCity = matchingPlayers.find((p) => this.summaryBySlug.get(p.slug)?.isIndexable)!;
    const city = firstWithCity.birthCity!;
    const region = matchingPlayers.find((p) => p.birthRegion)?.birthRegion;
    const country = firstWithCity.nationality;

    const entry: CityDirectoryEntry = {
      slug: normalizedSlug,
      city,
      country,
      region,
      totalPlayers: indexableSummaries.length,
      womenPlayers: indexableSummaries.filter((p) => p.gender === 'women').length,
      testPlayers: indexableSummaries.filter((p) => p.testMatches > 0).length,
      internationalPlayers: indexableSummaries.filter(
        (p) => p.testMatches > 0 || p.odiMatches > 0 || p.t20iMatches > 0,
      ).length,
      franchisePlayers: indexableSummaries.filter((p) => p.franchiseT20Matches > 0).length,
      notablePlayers: indexableSummaries.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
    };

    const localSchoolsAndClubs = SEED_TEAMS.filter(
      (t) =>
        CLUB_TEAM_TYPES.has(t.teamType) &&
        (t.country.toLowerCase() === entry.country.toLowerCase() ||
          (t.region && entry.region && t.region.toLowerCase() === entry.region.toLowerCase())),
    ).slice(0, 12);

    const pageSize = clampPageSize(options?.pageSize, 50, 10, 200);
    return {
      entry,
      players: paginateArray(indexableSummaries, options?.page ?? 1, pageSize),
      localSchoolsAndClubs,
    };
  }

  async getCompetitionSeason(compSlug: string, seasonSlug: string): Promise<CompetitionSeasonScorecard | null> {
    if (containsNullByte(compSlug) || containsNullByte(seasonSlug)) return null;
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
    if (containsNullByte(teamSlug)) return { seasons: [], honors: [] };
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
          format: s.format,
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
      }).sort(
        (a, b) =>
          (this.summaryBySlug.get(b.slug)?.totalMatches ?? 0) -
            (this.summaryBySlug.get(a.slug)?.totalMatches ?? 0) ||
          a.slug.localeCompare(b.slug),
      );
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

  async getArchetypeBySlug(slug: string, options: ArchetypeFilterOptions = {}): Promise<ArchetypeDetail | null> {
    if (containsNullByte(slug)) return null;
    const def = ARCHETYPE_DEFINITIONS.find((d) => d.slug === slug);
    if (!def) return null;
    const gender = options.gender ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);

    const allMatched = SEED_PLAYERS.filter((p) => {
      const s = this.summaryBySlug.get(p.slug);
      return Boolean(s?.isIndexable) && def.matchesSeed(p);
    })
      .map((p) => this.summaryBySlug.get(p.slug)!)
      .sort((a, b) => b.totalMatches - a.totalMatches || a.slug.localeCompare(b.slug));

    const filtered = gender === 'all' ? allMatched : allMatched.filter((p) => p.gender === gender);

    return {
      archetype: {
        slug: def.slug,
        name: def.name,
        category: def.category,
        description: def.description,
        filterRule: def.filterRule,
        playerCount: allMatched.length,
        womenCount: allMatched.filter((p) => p.gender === 'women').length,
        topExamples: allMatched.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName })),
      },
      players: paginateArray(filtered, options.page ?? 1, pageSize),
    };
  }

  async typeaheadSearch(
    query: string,
    options: TypeaheadSearchOptions = {},
  ): Promise<TypeaheadItem[]> {
    if (containsNullByte(query) || containsNullByte(options.type)) return [];
    const q = query.trim().toLowerCase();
    if (q.length < 2) return [];
    const slugQ = slugifySegment(q);
    const type: SearchEntityType = options.type ?? 'all';
    const limit = Math.min(Math.max(Math.trunc(options.limit ?? 15), 1), 50);

    const items: TypeaheadItem[] = [];

    if (type === 'all' || type === 'player') {
      const cap = type === 'player' ? limit : Math.min(6, limit);
      const matchTier = (p: PlayerCareerSummary): number => {
        const lower = p.fullName.toLowerCase();
        if (lower === q) return 0;
        if (lower.includes(q)) return 1;
        return 2;
      };
      const players = this.summaries
        .filter(
          (p) =>
            p.isIndexable &&
            (p.fullName.toLowerCase().includes(q) ||
              p.slug.toLowerCase().includes(q) ||
              p.nationality.toLowerCase().includes(q)),
        )
        .sort(
          (a, b) =>
            matchTier(a) - matchTier(b) ||
            b.totalMatches - a.totalMatches ||
            Number(b.fullName.toLowerCase().startsWith(q)) -
              Number(a.fullName.toLowerCase().startsWith(q)) ||
            a.slug.localeCompare(b.slug),
        )
        .slice(0, cap);

      for (const p of players) {
        items.push({
          type: 'player',
          slug: p.slug,
          label: p.fullName,
          sublabel: `${p.nationality} · ${p.gender === 'women' ? 'Women’s' : 'Men’s'} · ${p.role === 'unknown' ? 'cricketer' : p.role.replace('_', ' ')}`,
          href: `/players/${p.slug}`,
        });
      }
    }

    if (type === 'all' || type === 'competition') {
      const cap = type === 'competition' ? limit : 3;
      const comps = SEED_COMPETITIONS.filter(
        (c) =>
          c.name.toLowerCase().includes(q) ||
          c.shortName.toLowerCase().includes(q) ||
          c.country.toLowerCase().includes(q),
      ).slice(0, cap);
      for (const c of comps) {
        items.push({
          type: 'competition',
          slug: c.slug,
          label: c.name,
          sublabel: `${c.shortName} · ${c.country}`,
          href: `/competitions/${c.slug}`,
        });
      }
    }

    if (type === 'all' || type === 'team' || type === 'school') {
      const cap = type === 'all' ? 4 : limit;
      const teams = SEED_TEAMS.filter((t) => {
        const isClub = CLUB_TEAM_TYPES.has(t.teamType);
        if (type === 'team' && isClub) return false;
        if (type === 'school' && !isClub) return false;
        return (
          t.name.toLowerCase().includes(q) ||
          t.shortName.toLowerCase().includes(q) ||
          t.country.toLowerCase().includes(q)
        );
      }).slice(0, cap);
      for (const t of teams) {
        const isClub = CLUB_TEAM_TYPES.has(t.teamType);
        items.push({
          type: isClub ? 'school' : 'team',
          slug: t.slug,
          label: t.name,
          sublabel: `${t.country} · ${t.teamType.replace('_', ' ')}`,
          href: isClub ? `/clubs/${t.slug}` : `/teams/${t.slug}`,
        });
      }
    }

    if (type === 'all' || type === 'nation') {
      const cap = type === 'nation' ? limit : 2;
      const nations = SEED_NATIONS.filter(
        (n) => n.name.toLowerCase().includes(q) || n.code.toLowerCase() === q,
      ).slice(0, cap);
      for (const n of nations) {
        items.push({
          type: 'nation',
          slug: n.code.toLowerCase(),
          label: `${n.name} (${n.code})`,
          sublabel: n.status === 'full_member' ? 'ICC Full Member' : 'ICC Associate Nation',
          href: `/nations/${n.code.toLowerCase()}`,
        });
      }
    }

    if (type === 'all' || type === 'city') {
      const cap = type === 'city' ? limit : 2;
      const hasSlugQ = !hasSearchSyntaxMetachars(q) && slugQ.length >= 2;
      const cityDir = await this.listCities({ page: 1, pageSize: 200 });
      for (const ct of cityDir.cities.items
        .filter(
          (c) =>
            c.city.toLowerCase().includes(q) ||
            (hasSlugQ && c.slug.includes(slugQ)),
        )
        .sort(
          (a, b) =>
            Number(hasSlugQ && b.slug === slugQ) -
              Number(hasSlugQ && a.slug === slugQ) ||
            b.totalPlayers - a.totalPlayers ||
            a.slug.localeCompare(b.slug),
        )
        .slice(0, cap)) {
        items.push({
          type: 'city',
          slug: ct.slug,
          label: ct.city,
          sublabel: `${ct.country} · ${ct.totalPlayers} tracked cricketers`,
          href: `/cities/${ct.slug}`,
        });
      }
    }

    return items.slice(0, limit);
  }

  async fetchPlayersCsvBatch(
    cursor: PlayerCsvCursor | null,
    batchSize = 2000,
  ): Promise<PlayerCsvExportRow[]> {
    if (containsNullByte(cursor?.lastSlug)) return [];
    const sorted = this.summaries
      .filter((s) => s.isIndexable)
      .sort(
        (a, b) =>
          b.totalMatches - a.totalMatches ||
          (a.slug < b.slug ? -1 : a.slug > b.slug ? 1 : 0),
      );

    const filtered = cursor
      ? sorted.filter(
          (s) =>
            s.totalMatches < cursor.lastTotalMatches ||
            (s.totalMatches === cursor.lastTotalMatches && s.slug > cursor.lastSlug),
        )
      : sorted;

    return filtered.slice(0, batchSize).map((s) => {
      const rec = this.playersBySlug.get(s.slug);
      return {
        ...s,
        birthDate: formatIsoDate(rec?.birthDate),
        birthRegion: rec?.birthRegion,
        cricsheetId: rec?.externalIds.cricsheetId,
        wikidataId: rec?.externalIds.wikidataId,
        cricinfoId: rec?.externalIds.cricinfoId,
        cricbuzzId: rec?.externalIds.cricbuzzId,
        cricketArchiveId: rec?.externalIds.cricketArchiveId,
      };
    });
  }

  async getSitemapCounts(): Promise<SitemapCounts> {
    const indexablePlayers = this.summaries.filter((s) => s.isIndexable).length;
    const citySlugs = new Set(
      this.summaries
        .filter((s) => s.isIndexable && s.birthCitySlug)
        .map((s) => s.birthCitySlug!),
    );
    return {
      indexablePlayers,
      teamsAndClubs: SEED_TEAMS.length,
      cities: citySlugs.size,
    };
  }

  async listTeamAndClubSitemapEntries(
    page: number,
    pageSize = SITEMAP_SHARD_SIZE,
  ): Promise<Array<{ slug: string; isClub: boolean }>> {
    const safeSize = Math.max(1, Math.trunc(pageSize));
    const offset = computeSafeSitemapOffset(page, safeSize);
    if (offset === null) return [];
    const sorted = [...SEED_TEAMS]
      .sort((a, b) => a.slug.localeCompare(b.slug))
      .map((t) => ({ slug: t.slug, isClub: CLUB_TEAM_TYPES.has(t.teamType) }));
    return sorted.slice(offset, offset + safeSize);
  }

  async listCitySlugs(page: number, pageSize = SITEMAP_SHARD_SIZE): Promise<string[]> {
    const safeSize = Math.max(1, Math.trunc(pageSize));
    const offset = computeSafeSitemapOffset(page, safeSize);
    if (offset === null) return [];
    const counts = new Map<string, number>();
    for (const s of this.summaries) {
      if (!s.isIndexable || !s.birthCitySlug) continue;
      counts.set(s.birthCitySlug, (counts.get(s.birthCitySlug) ?? 0) + 1);
    }
    const sorted = Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([slug]) => slug);
    return sorted.slice(offset, offset + safeSize);
  }
}

export interface QueryablePool {
  query(text: string | { text: string; values?: unknown[] }, values?: unknown[]): Promise<{ rows: Record<string, any>[] }>;
  end(): Promise<void>;
}

const SITE_STATS_CACHE_TTL_MS = 15_000;

/**
 * PostgreSQL-backed repository querying 001..004 migrations & 6 concurrent materialized views.
 * ZERO silent pilot-seed fallback: unknown entities return null, empty queries return empty sets,
 * and database errors propagate honestly (caught cleanly by /healthz -> HTTP 503).
 */
export class PostgresCricketRepository implements CricketRepository {
  private readonly pool: QueryablePool;
  private siteStatsCache: { value: SiteStats; expiresAt: number } | null = null;
  private nationDirCache: { value: NationDirectoryEntry[]; expiresAt: number } | null = null;
  private nationDirInFlight: Promise<NationDirectoryEntry[]> | null = null;

  constructor(databaseUrl: string, poolOverride?: QueryablePool) {
    this.pool = poolOverride ?? new Pool({ connectionString: databaseUrl, max: 12 });
  }

  private async resolvePostgresNationFilter(nation: string): Promise<{ code: string; name: string }> {
    const dir = await this.listNationDirectory();
    return resolveNationFilter(nation, [...dir, ...NATION_META_DIRECTORY]);
  }

  async close(): Promise<void> {
    await this.pool.end();
  }

  async getSiteStats(options?: { fresh?: boolean }): Promise<SiteStats> {
    const now = Date.now();
    if (!options?.fresh && this.siteStatsCache && this.siteStatsCache.expiresAt > now) {
      return this.siteStatsCache.value;
    }

    const { rows } = await this.pool.query(
      `WITH pcs_stats AS (
         SELECT
           COUNT(*) FILTER (WHERE is_indexable)::int AS indexable_players,
           COUNT(DISTINCT birth_city_slug) FILTER (WHERE is_indexable AND birth_city_slug IS NOT NULL AND birth_city_slug <> '')::int AS total_cities,
           COUNT(*) FILTER (
             WHERE is_indexable
               AND franchise_t20_matches > 0
               AND EXISTS (
                 SELECT 1 FROM UNNEST(national_team_codes) AS c
                 WHERE c <> ALL($1::TEXT[])
               )
           )::int AS associate_count
         FROM mv_player_career_summary
       ),
       nation_stats AS (
         SELECT COUNT(DISTINCT code)::int AS total_nations
         FROM mv_player_career_summary, UNNEST(national_team_codes) AS code
         WHERE is_indexable = TRUE AND LENGTH(code) BETWEEN 2 AND 4
       ),
       archive_stats AS (
         SELECT COUNT(*)::int AS archive_rows, COUNT(DISTINCT person_id)::int AS archive_players
         FROM player_career_totals
       ),
       u19_stats AS (
         SELECT COUNT(*)::int AS total_u19
         FROM (
           SELECT DISTINCT c.gender, ps.season_start_year
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
         ) sub
       )
       SELECT
         (SELECT COUNT(*)::int FROM persons) AS total_players,
         (SELECT indexable_players FROM pcs_stats) AS indexable_players,
         (SELECT COUNT(*)::int FROM competitions) AS total_competitions,
         (SELECT COUNT(*)::int FROM competition_seasons) AS total_competition_seasons,
         (SELECT COUNT(*)::int FROM teams) AS total_teams,
         (SELECT total_nations FROM nation_stats) AS total_nations,
         (SELECT COUNT(*)::int FROM mv_team_alumni WHERE team_type IN ('school', 'university') AND total_alumni > 0) AS total_schools,
         (SELECT total_cities FROM pcs_stats) AS total_cities,
         (SELECT total_u19 FROM u19_stats) AS total_u19_cohorts,
         (SELECT COUNT(*)::int FROM player_seasons) AS total_stints,
         (SELECT archive_rows FROM archive_stats) AS career_archive_rows,
         (SELECT archive_players FROM archive_stats) AS career_archive_players,
         (SELECT COUNT(*)::int FROM player_honors) AS total_honors,
         (SELECT COUNT(*)::int FROM mv_all_format_players WHERE has_all_three_intl) AS all_format_count,
         (SELECT COUNT(*)::int FROM mv_t20_globetrotters WHERE distinct_t20_leagues >= 4) AS globetrotter_count,
         (SELECT associate_count FROM pcs_stats) AS associate_count`,
      [ICC_FULL_MEMBER_CODES_LIST],
    );

    const r = rows[0] ?? {};
    const stats: SiteStats = {
      dataBackend: 'postgres',
      totalPlayers: Number(r.total_players ?? 0),
      indexablePlayers: Number(r.indexable_players ?? 0),
      totalCompetitions: Number(r.total_competitions ?? 0),
      totalCompetitionSeasons: Number(r.total_competition_seasons ?? 0),
      totalTeams: Number(r.total_teams ?? 0),
      totalNations: Number(r.total_nations ?? 0),
      totalSchools: Number(r.total_schools ?? 0),
      totalCities: Number(r.total_cities ?? 0),
      totalU19Cohorts: Number(r.total_u19_cohorts ?? 0),
      totalStints: Number(r.total_stints ?? 0),
      careerArchiveRows: Number(r.career_archive_rows ?? 0),
      careerArchivePlayers: Number(r.career_archive_players ?? 0),
      totalHonors: Number(r.total_honors ?? 0),
      allFormatCount: Number(r.all_format_count ?? 0),
      globetrotterCount: Number(r.globetrotter_count ?? 0),
      associateCount: Number(r.associate_count ?? 0),
    };

    this.siteStatsCache = { value: stats, expiresAt: now + SITE_STATS_CACHE_TTL_MS };
    return stats;
  }

  async listPlayers(limit = 100, offset = 0): Promise<PlayerCareerSummary[]> {
    const { rows } = await this.pool.query(
      `SELECT * FROM mv_player_career_summary
       ORDER BY is_indexable DESC, total_matches DESC, slug ASC
       LIMIT $1 OFFSET $2`,
      [limit, offset],
    );
    return rows.map((r) => this.mapSummaryRow(r));
  }

  async listPlayersFiltered(options: PlayerFilterOptions = {}): Promise<PaginatedPlayers> {
    const format = options.format ?? 'all';
    const gender = options.gender ?? 'all';
    const role = options.role ?? 'all';
    const nation = (options.nation ?? '').trim();
    const tier = options.tier ?? 'all';
    const q = (options.q ?? '').trim();
    const sort = options.sort ?? 'matches';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const page = options.page ?? 1;
    if (
      anyContainsNullByte(
        options.format,
        options.gender,
        options.role,
        options.nation,
        options.tier,
        options.q,
        options.sort,
      )
    ) {
      return emptyPaginatedResult(pageSize);
    }

    const where: string[] = ['is_indexable = TRUE'];
    const params: unknown[] = [];

    if (gender !== 'all') {
      params.push(gender);
      where.push(`gender = $${params.length}`);
    }
    if (role !== 'all') {
      params.push(role);
      where.push(`role = $${params.length}`);
    }
    if (tier !== 'all') {
      params.push(tier);
      where.push(`evidence_tier = $${params.length}`);
    }
    if (nation) {
      const resolved = await this.resolvePostgresNationFilter(nation);
      params.push(resolved.code);
      const upperIdx = params.length;
      params.push(resolved.name);
      const rawIdx = params.length;
      where.push(`($${upperIdx} = ANY(national_team_codes) OR LOWER(nationality) = LOWER($${rawIdx}))`);
    }
    if (q) {
      params.push(`%${escapeLikePattern(q)}%`);
      const qIdx = params.length;
      where.push(
        `mv_player_career_summary.person_id IN (
          SELECT id FROM persons WHERE full_name ILIKE $${qIdx} ESCAPE '\\'
          UNION
          SELECT id FROM persons WHERE slug ILIKE $${qIdx} ESCAPE '\\'
          UNION
          SELECT id FROM persons WHERE nationality ILIKE $${qIdx} ESCAPE '\\'
          UNION
          SELECT pa.person_id FROM person_aliases pa WHERE pa.alias_name ILIKE $${qIdx} ESCAPE '\\'
        )`,
      );
    }

    if (format === 'all_format') {
      where.push('test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0');
    } else if (format === 'associate') {
      params.push(ICC_FULL_MEMBER_CODES_LIST);
      where.push(
        `franchise_t20_matches > 0 AND EXISTS (SELECT 1 FROM UNNEST(national_team_codes) AS c WHERE c <> ALL($${params.length}::TEXT[]))`,
      );
    } else if (format !== 'all') {
      const formatCol = getFormatMatchColumn(format);
      if (formatCol) {
        where.push(`${formatCol} > 0`);
      } else {
        where.push('FALSE');
      }
    }

    const whereSql = where.join(' AND ');
    const countRes = await this.pool.query(
      `SELECT COUNT(*)::int AS cnt FROM mv_player_career_summary WHERE ${whereSql}`,
      params,
    );
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) return emptyPaginatedResult(pageSize);

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(page);
    if (normalizedPage > totalPages) {
      return buildPaginatedResult([], total, normalizedPage, pageSize);
    }
    const offset = (normalizedPage - 1) * pageSize;

    const orderBy =
      sort === 'runs'
        ? 'total_runs DESC, total_matches DESC, slug ASC'
        : sort === 'wickets'
          ? 'total_wickets DESC, total_matches DESC, slug ASC'
          : sort === 'name'
            ? 'full_name ASC, slug ASC'
            : sort === 'recent'
              ? 'career_last_year DESC NULLS LAST, total_matches DESC, slug ASC'
              : 'total_matches DESC, slug ASC';

    const listParams = [...params, pageSize, offset];
    const { rows } = await this.pool.query(
      `SELECT * FROM mv_player_career_summary
       WHERE ${whereSql}
       ORDER BY ${orderBy}
       LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
      listParams,
    );

    return buildPaginatedResult(
      rows.map((r) => this.mapSummaryRow(r)),
      total,
      normalizedPage,
      pageSize,
    );
  }

  async listIndexablePlayerSlugs(page: number, pageSize = SITEMAP_SHARD_SIZE): Promise<string[]> {
    const safeSize = Math.max(1, Math.trunc(pageSize));
    const offset = computeSafeSitemapOffset(page, safeSize);
    if (offset === null) return [];
    const { rows } = await this.pool.query(
      `SELECT slug FROM mv_player_career_summary
       WHERE is_indexable = TRUE
       ORDER BY total_matches DESC, slug ASC
       LIMIT $1 OFFSET $2`,
      [safeSize, offset],
    );
    return rows.map((r) => String(r.slug));
  }

  async getPlayerBySlug(slug: string): Promise<PlayerProfileData | null> {
    if (containsNullByte(slug)) return null;
    const { rows } = await this.pool.query(
      `SELECT p.*,
              TO_CHAR(p.birth_date, 'YYYY-MM-DD') AS birth_date_iso,
              oc.slug AS origin_club_slug,
              os.slug AS origin_school_slug
       FROM persons p
       LEFT JOIN teams oc ON oc.id = p.origin_club_id
       LEFT JOIN teams os ON os.id = p.origin_school_id
       WHERE p.slug = $1
       LIMIT 1`,
      [slug],
    );
    if (rows.length === 0) return null;
    const p = rows[0];

    const [stintsRes, honorsRes, extRes, formatCareerRes, archiveRes, mvRes] = await Promise.all([
      this.pool.query(
        `SELECT ps.*, c.slug AS comp_slug, c.name AS comp_name, c.short_name AS comp_short, c.tier_level,
                cs.coverage_status, t.slug AS team_slug, t.name AS team_name
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN competition_seasons cs ON cs.id = ps.competition_season_id
         JOIN teams t ON t.id = ps.team_id
         WHERE ps.person_id = $1
         ORDER BY ps.season_start_year DESC, c.tier_level ASC, ps.format ASC`,
        [p.id],
      ),
      this.pool.query(
        `SELECT honor_type, title, year, team_or_nation, cap_number, source_id
         FROM player_honors
         WHERE person_id = $1
         ORDER BY year DESC NULLS LAST, cap_number ASC NULLS LAST, title ASC`,
        [p.id],
      ),
      this.pool.query(
        `SELECT source_id, external_id
         FROM person_external_ids
         WHERE person_id = $1
         ORDER BY created_at ASC, external_id ASC`,
        [p.id],
      ),
      this.pool.query(
        `SELECT *
         FROM mv_player_format_career
         WHERE person_id = $1
         ORDER BY ARRAY_POSITION(ARRAY['test','odi','t20i','first_class','list_a','franchise_t20','domestic_t20'], format)`,
        [p.id],
      ),
      this.pool.query(
        `SELECT *, TO_CHAR(as_of_date, 'YYYY-MM-DD') AS as_of_date_iso
         FROM player_career_totals
         WHERE person_id = $1
         ORDER BY ARRAY_POSITION(ARRAY['test','odi','t20i','first_class','list_a','franchise_t20','domestic_t20','t20_all'], format), source_id ASC`,
        [p.id],
      ),
      this.pool.query(
        `SELECT * FROM mv_player_career_summary WHERE person_id = $1 LIMIT 1`,
        [p.id],
      ),
    ]);

    const externalIds: PlayerRecord['externalIds'] = {};
    for (const e of extRes.rows) {
      const sid = String(e.source_id);
      const val = String(e.external_id);
      if (sid === 'cricsheet' && !externalIds.cricsheetId) externalIds.cricsheetId = val;
      else if (sid === 'cricinfo_key' && !externalIds.cricinfoId) externalIds.cricinfoId = val;
      else if (sid === 'cricbuzz_key' && !externalIds.cricbuzzId) externalIds.cricbuzzId = val;
      else if (sid === 'cricketarchive_key' && !externalIds.cricketArchiveId) externalIds.cricketArchiveId = val;
      else if (sid === 'wikidata' && !externalIds.wikidataId) externalIds.wikidataId = val;
      else if (sid === 'pulse_key' && !externalIds.pulseId) externalIds.pulseId = val;
      else if (sid === 'bcci_key' && !externalIds.bcciId) externalIds.bcciId = val;
      else if (sid === 'nvplay_key' && !externalIds.nvplayId) externalIds.nvplayId = val;
    }

    const stints: PlayerSeasonStint[] = stintsRes.rows.map((s) => ({
      competitionSlug: String(s.comp_slug),
      competitionName: String(s.comp_name),
      competitionShortName: String(s.comp_short ?? s.comp_name),
      teamSlug: String(s.team_slug),
      teamName: String(s.team_name),
      seasonLabel: String(s.season_label),
      seasonStartYear: Number(s.season_start_year),
      format: s.format as CricketFormat,
      tierLevel: Number(s.tier_level) as 1 | 2 | 3 | 4 | 5,
      coverageStatus: s.coverage_status,
      matches: Number(s.matches),
      inningsBatted: s.innings_batted !== null && s.innings_batted !== undefined ? Number(s.innings_batted) : undefined,
      runs: s.runs !== null && s.runs !== undefined ? Number(s.runs) : undefined,
      highestScore: s.highest_score ?? undefined,
      battingAvg: s.batting_avg !== null && s.batting_avg !== undefined ? Number(s.batting_avg) : undefined,
      strikeRate: s.strike_rate !== null && s.strike_rate !== undefined ? Number(s.strike_rate) : undefined,
      fifties: s.fifties !== null && s.fifties !== undefined ? Number(s.fifties) : undefined,
      hundreds: s.hundreds !== null && s.hundreds !== undefined ? Number(s.hundreds) : undefined,
      oversBowled: s.overs_bowled !== null && s.overs_bowled !== undefined ? Number(s.overs_bowled) : undefined,
      wickets: s.wickets !== null && s.wickets !== undefined ? Number(s.wickets) : undefined,
      bowlingAvg: s.bowling_avg !== null && s.bowling_avg !== undefined ? Number(s.bowling_avg) : undefined,
      economy: s.economy !== null && s.economy !== undefined ? Number(s.economy) : undefined,
      fiveWickets: s.five_wickets !== null && s.five_wickets !== undefined ? Number(s.five_wickets) : undefined,
      catches: s.catches !== null && s.catches !== undefined ? Number(s.catches) : undefined,
      stumpings: s.stumpings !== null && s.stumpings !== undefined ? Number(s.stumpings) : undefined,
      advancedStats:
        s.advanced_stats && typeof s.advanced_stats === 'object'
          ? (s.advanced_stats as PlayerSeasonAdvancedStats)
          : undefined,
      sourceId: s.source_id ?? 'cricsheet',
      sourceUrl: s.source_url ?? undefined,
    }));

    const careerArchive: PlayerCareerArchiveRow[] = archiveRes.rows.map((a) => ({
      format: String(a.format) as ArchiveFormat,
      matches: Number(a.matches ?? 0),
      inningsBatted: a.innings_batted !== null && a.innings_batted !== undefined ? Number(a.innings_batted) : undefined,
      notOuts: a.not_outs !== null && a.not_outs !== undefined ? Number(a.not_outs) : undefined,
      runs: a.runs !== null && a.runs !== undefined ? Number(a.runs) : undefined,
      highestScore: a.highest_score ?? undefined,
      battingAvg: a.batting_avg !== null && a.batting_avg !== undefined ? Number(a.batting_avg) : undefined,
      strikeRate: a.strike_rate !== null && a.strike_rate !== undefined ? Number(a.strike_rate) : undefined,
      hundreds: a.hundreds !== null && a.hundreds !== undefined ? Number(a.hundreds) : undefined,
      fifties: a.fifties !== null && a.fifties !== undefined ? Number(a.fifties) : undefined,
      ballsBowled: a.balls_bowled !== null && a.balls_bowled !== undefined ? Number(a.balls_bowled) : undefined,
      oversBowled: a.overs_bowled !== null && a.overs_bowled !== undefined ? Number(a.overs_bowled) : undefined,
      runsConceded: a.runs_conceded !== null && a.runs_conceded !== undefined ? Number(a.runs_conceded) : undefined,
      wickets: a.wickets !== null && a.wickets !== undefined ? Number(a.wickets) : undefined,
      bowlingAvg: a.bowling_avg !== null && a.bowling_avg !== undefined ? Number(a.bowling_avg) : undefined,
      economy: a.economy !== null && a.economy !== undefined ? Number(a.economy) : undefined,
      bestBowling: a.best_bowling ?? undefined,
      fiveWickets: a.five_wickets !== null && a.five_wickets !== undefined ? Number(a.five_wickets) : undefined,
      tenWickets: a.ten_wickets !== null && a.ten_wickets !== undefined ? Number(a.ten_wickets) : undefined,
      catches: a.catches !== null && a.catches !== undefined ? Number(a.catches) : undefined,
      stumpings: a.stumpings !== null && a.stumpings !== undefined ? Number(a.stumpings) : undefined,
      sourceId: String(a.source_id ?? 'wikipedia'),
      sourceUrl: a.source_url ?? undefined,
      asOfDate: formatIsoDate(a.as_of_date_iso ?? a.as_of_date),
      coverageStatus: (a.coverage_status ?? 'career_summary') as PlayerCareerArchiveRow['coverageStatus'],
    }));

    const formatCareer: PlayerFormatCareerRow[] = formatCareerRes.rows.map((fc) => ({
      format: String(fc.format) as CricketFormat,
      matches: Number(fc.matches ?? 0),
      inningsBatted: Number(fc.innings_batted ?? 0),
      runs: Number(fc.runs ?? 0),
      highestScore: fc.highest_score ?? undefined,
      battingAvg: fc.batting_avg !== null && fc.batting_avg !== undefined ? Number(fc.batting_avg) : undefined,
      strikeRate: fc.strike_rate !== null && fc.strike_rate !== undefined ? Number(fc.strike_rate) : undefined,
      fifties: Number(fc.fifties ?? 0),
      hundreds: Number(fc.hundreds ?? 0),
      oversBowled: Number(fc.overs_bowled ?? 0),
      wickets: Number(fc.wickets ?? 0),
      bowlingAvg: fc.bowling_avg !== null && fc.bowling_avg !== undefined ? Number(fc.bowling_avg) : undefined,
      economy: fc.economy !== null && fc.economy !== undefined ? Number(fc.economy) : undefined,
      fiveWickets: Number(fc.five_wickets ?? 0),
      catches: Number(fc.catches ?? 0),
      stumpings: Number(fc.stumpings ?? 0),
      firstYear: fc.first_year !== null && fc.first_year !== undefined ? Number(fc.first_year) : undefined,
      lastYear: fc.last_year !== null && fc.last_year !== undefined ? Number(fc.last_year) : undefined,
      fullStatsSeasons: Number(fc.full_stats_seasons ?? 0),
      totalSeasons: Number(fc.total_seasons ?? 0),
    }));

    const u19Years = Array.from(
      new Set(
        stints
          .filter(
            (s) =>
              s.competitionSlug === 'icc-u19-world-cup' ||
              s.competitionSlug === 'icc-womens-u19-t20-world-cup',
          )
          .map((s) => s.seasonStartYear),
      ),
    ).sort((a, b) => a - b);

    const record: PlayerRecord = {
      id: String(p.id),
      slug: String(p.slug),
      fullName: String(p.full_name),
      normalizedName: String(p.normalized_name ?? ''),
      birthDate: formatIsoDate(p.birth_date_iso ?? p.birth_date),
      birthCity: p.birth_city ?? undefined,
      birthRegion: p.birth_region ?? undefined,
      nationality: String(p.nationality ?? 'Unknown'),
      nationalTeamCodes: Array.isArray(p.national_team_codes) ? (p.national_team_codes as string[]) : [],
      gender: (p.gender === 'women' ? 'women' : 'men') as Gender,
      role: (p.role ?? 'unknown') as PlayerRecord['role'],
      battingHand: p.batting_hand ?? undefined,
      bowlingStyle: p.bowling_style ?? undefined,
      isAllFormat: Boolean(p.is_all_format),
      u19WorldCupYears: u19Years.length > 0 ? u19Years : undefined,
      originClubSlug: p.origin_club_slug ?? undefined,
      originSchoolSlug: p.origin_school_slug ?? undefined,
      externalIds,
      pathwaySummary: '',
      honors: honorsRes.rows.map((h) => ({
        honorType: h.honor_type,
        title: String(h.title),
        year: h.year !== null && h.year !== undefined ? Number(h.year) : undefined,
        teamOrNation: String(h.team_or_nation ?? p.nationality ?? 'Global'),
        capNumber: h.cap_number !== null && h.cap_number !== undefined ? Number(h.cap_number) : undefined,
        sourceId: String(h.source_id ?? 'cricsheet'),
      })),
      stints,
    };

    const computedSummary = summarizePlayer(record, careerArchive);
    const mvRow = mvRes.rows[0];
    const summary: PlayerCareerSummary = mvRow
      ? {
          ...this.mapSummaryRow(mvRow, computedSummary.t20LeagueCodes),
          originClubSlug: record.originClubSlug,
          originSchoolSlug: record.originSchoolSlug,
        }
      : computedSummary;

    record.pathwaySummary = buildPlayerPathwaySummary(record, summary, careerArchive);

    return { player: record, summary, formatCareer, careerArchive };
  }

  private mapSummaryRow(r: Record<string, unknown>, leagueCodes: string[] = []): PlayerCareerSummary {
    const teamCodes = Array.isArray(r.national_team_codes) ? (r.national_team_codes as string[]) : [];
    const testM = Number(r.test_matches ?? 0);
    const odiM = Number(r.odi_matches ?? 0);
    const t20iM = Number(r.t20i_matches ?? 0);
    const fcM = Number(r.first_class_matches ?? 0);
    const laM = Number(r.list_a_matches ?? 0);
    const frM = Number(r.franchise_t20_matches ?? 0);
    const domM = Number(r.domestic_t20_matches ?? 0);

    const testR = Number(r.test_runs ?? 0);
    const odiR = Number(r.odi_runs ?? 0);
    const t20iR = Number(r.t20i_runs ?? 0);
    const fcR = Number(r.first_class_runs ?? 0);
    const laR = Number(r.list_a_runs ?? 0);
    const frR = Number(r.franchise_t20_runs ?? 0);
    const domR = Number(r.domestic_t20_runs ?? 0);

    const testW = Number(r.test_wickets ?? 0);
    const odiW = Number(r.odi_wickets ?? 0);
    const t20iW = Number(r.t20i_wickets ?? 0);
    const fcW = Number(r.first_class_wickets ?? 0);
    const laW = Number(r.list_a_wickets ?? 0);
    const frW = Number(r.franchise_t20_wickets ?? 0);
    const domW = Number(r.domestic_t20_wickets ?? 0);

    const totalMatches =
      r.total_matches !== undefined && r.total_matches !== null
        ? Number(r.total_matches)
        : testM + odiM + t20iM + fcM + laM + frM + domM;
    const totalRuns =
      r.total_runs !== undefined && r.total_runs !== null
        ? Number(r.total_runs)
        : testR + odiR + t20iR + fcR + laR + frR + domR;
    const totalWickets =
      r.total_wickets !== undefined && r.total_wickets !== null
        ? Number(r.total_wickets)
        : testW + odiW + t20iW + fcW + laW + frW + domW;

    return {
      slug: String(r.slug),
      fullName: String(r.full_name),
      nationality: String(r.nationality ?? 'Unknown'),
      nationalTeamCodes: teamCodes,
      gender: (r.gender === 'women' ? 'women' : 'men') as Gender,
      role: (r.role ?? 'unknown') as PlayerCareerSummary['role'],
      totalStints: Number(r.total_stints ?? 0),
      fullStatsStints: Number(r.full_stats_stints ?? 0),
      matchdayStints: Number(r.matchday_stints ?? 0),
      formatsPlayed: Array.isArray(r.formats_played) ? (r.formats_played as CricketFormat[]) : [],
      highestTierReached: Number(r.highest_tier_reached ?? 5),
      testMatches: testM,
      testRuns: testR,
      testWickets: testW,
      odiMatches: odiM,
      odiRuns: odiR,
      odiWickets: odiW,
      t20iMatches: t20iM,
      t20iRuns: t20iR,
      t20iWickets: t20iW,
      firstClassMatches: fcM,
      firstClassRuns: fcR,
      firstClassWickets: fcW,
      listAMatches: laM,
      listARuns: laR,
      listAWickets: laW,
      franchiseT20Matches: frM,
      franchiseT20Runs: frR,
      franchiseT20Wickets: frW,
      domesticT20Matches: domM,
      domesticT20Runs: domR,
      domesticT20Wickets: domW,
      totalMatches,
      totalRuns,
      totalWickets,
      totalCatches: Number(r.total_catches ?? 0),
      totalStumpings: Number(r.total_stumpings ?? 0),
      careerFirstYear:
        r.career_first_year !== null && r.career_first_year !== undefined
          ? Number(r.career_first_year)
          : undefined,
      careerLastYear:
        r.career_last_year !== null && r.career_last_year !== undefined
          ? Number(r.career_last_year)
          : undefined,
      battingHand: r.batting_hand ? String(r.batting_hand) : undefined,
      bowlingStyle: r.bowling_style ? String(r.bowling_style) : undefined,
      birthCity: r.birth_city ? String(r.birth_city) : undefined,
      birthCitySlug: r.birth_city_slug ? String(r.birth_city_slug) : undefined,
      hasCareerArchive: Boolean(r.has_career_archive),
      distinctT20Leagues: Number(r.distinct_t20_leagues ?? 0),
      distinctT20Countries: Number(r.distinct_t20_countries ?? 0),
      t20LeagueCodes: leagueCodes,
      evidenceTier: (r.evidence_tier ?? 'D') as EvidenceTier,
      isIndexable: Boolean(r.is_indexable),
      isAllFormat: Boolean(r.is_all_format) || (testM > 0 && odiM > 0 && t20iM > 0),
      isDualNational: teamCodes.length >= 2,
      isAssociateBreakthrough: hasAssociateTeamCode(teamCodes) && frM > 0,
    };
  }

  private mapTeamRow(t: Record<string, any>): TeamRecord {
    return {
      id: String(t.id),
      slug: String(t.slug),
      name: String(t.name),
      shortName: String(t.short_name ?? String(t.name).slice(0, 8)),
      teamType: t.team_type,
      country: String(t.country ?? 'Global'),
      region: t.region ?? undefined,
      boardBody: t.board_body ?? undefined,
      foundedYear: t.founded_year ? Number(t.founded_year) : undefined,
      officialUrl: t.official_url ?? undefined,
      summary: `${t.name} (${t.country ?? 'Global'}) — verified roster & pathway alumni.`,
    };
  }

  async listCompetitions(): Promise<CompetitionRecord[]> {
    const [compRes, seasonRes] = await Promise.all([
      this.pool.query(
        `SELECT id, slug, name, short_name, format, gender, tier_level, country, governing_body, official_url, description_md
         FROM competitions
         ORDER BY tier_level ASC, name ASC`,
      ),
      this.pool.query(
        `SELECT competition_id, season_label, season_start_year, coverage_status, matches_tracked, players_tracked, source_id, source_url
         FROM competition_seasons
         ORDER BY season_start_year DESC, season_label DESC`,
      ),
    ]);

    const seasonsByComp = new Map<string, CompetitionRecord['seasons']>();
    for (const s of seasonRes.rows) {
      const list = seasonsByComp.get(s.competition_id) ?? [];
      list.push({
        seasonLabel: String(s.season_label),
        seasonStartYear: Number(s.season_start_year),
        coverageStatus: s.coverage_status,
        matchesTracked: Number(s.matches_tracked ?? 0),
        playersTracked: Number(s.players_tracked ?? 0),
        sourceId: String(s.source_id ?? 'cricsheet'),
        sourceUrl: s.source_url ?? undefined,
      });
      seasonsByComp.set(s.competition_id, list);
    }

    return compRes.rows.map((c) => ({
      id: String(c.id),
      slug: String(c.slug),
      name: String(c.name),
      shortName: String(c.short_name ?? c.name),
      format: c.format,
      gender: c.gender,
      tierLevel: Number(c.tier_level) as 1 | 2 | 3 | 4 | 5,
      country: String(c.country ?? 'Global'),
      governingBody: String(c.governing_body ?? 'ICC'),
      officialUrl: c.official_url ?? undefined,
      description: String(c.description_md ?? `${c.name} (${c.country})`),
      seasons: seasonsByComp.get(c.id) ?? [],
    }));
  }

  async getCompetitionBySlug(slug: string, options?: PaginationOptions) {
    if (containsNullByte(slug)) return null;
    const { rows: compRows } = await this.pool.query(
      `SELECT id, slug, name, short_name, format, gender, tier_level, country, governing_body, official_url, description_md
       FROM competitions
       WHERE slug = $1
       LIMIT 1`,
      [slug],
    );
    if (compRows.length === 0) return null;
    const c = compRows[0];

    const pageSize = clampPageSize(options?.pageSize, 50, 10, 200);
    const reqPage = options?.page ?? 1;

    const [seasonRes, countRes] = await Promise.all([
      this.pool.query(
        `SELECT season_label, season_start_year, coverage_status, matches_tracked, players_tracked, source_id, source_url
         FROM competition_seasons
         WHERE competition_id = $1
         ORDER BY season_start_year DESC, season_label DESC`,
        [c.id],
      ),
      this.pool.query(
        `SELECT COUNT(DISTINCT ps.person_id)::int AS cnt
         FROM player_seasons ps
         JOIN mv_player_career_summary pcs ON pcs.person_id = ps.person_id
         WHERE ps.competition_id = $1`,
        [c.id],
      ),
    ]);

    const competition: CompetitionRecord = {
      id: String(c.id),
      slug: String(c.slug),
      name: String(c.name),
      shortName: String(c.short_name ?? c.name),
      format: c.format,
      gender: c.gender,
      tierLevel: Number(c.tier_level) as 1 | 2 | 3 | 4 | 5,
      country: String(c.country ?? 'Global'),
      governingBody: String(c.governing_body ?? 'ICC'),
      officialUrl: c.official_url ?? undefined,
      description: String(c.description_md ?? `${c.name} (${c.country})`),
      seasons: seasonRes.rows.map((s) => ({
        seasonLabel: String(s.season_label),
        seasonStartYear: Number(s.season_start_year),
        coverageStatus: s.coverage_status,
        matchesTracked: Number(s.matches_tracked ?? 0),
        playersTracked: Number(s.players_tracked ?? 0),
        sourceId: String(s.source_id ?? 'cricsheet'),
        sourceUrl: s.source_url ?? undefined,
      })),
    };

    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) {
      return { competition, alumni: emptyPaginatedResult<PlayerCareerSummary>(pageSize) };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        competition,
        alumni: buildPaginatedResult<PlayerCareerSummary>([], total, normalizedPage, pageSize),
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const { rows: alumniRows } = await this.pool.query(
      `SELECT pcs.*
       FROM (
         SELECT DISTINCT person_id FROM player_seasons WHERE competition_id = $1
       ) comp_p
       JOIN mv_player_career_summary pcs ON pcs.person_id = comp_p.person_id
       ORDER BY pcs.total_matches DESC, pcs.slug ASC
       LIMIT $2 OFFSET $3`,
      [c.id, pageSize, offset],
    );

    return {
      competition,
      alumni: buildPaginatedResult(
        alumniRows.map((r) => this.mapSummaryRow(r)),
        total,
        normalizedPage,
        pageSize,
      ),
    };
  }

  async listTeams(types?: TeamRecord['teamType'][]): Promise<TeamRecord[]> {
    if (types?.some((t) => containsNullByte(t))) return [];
    const query =
      types && types.length > 0
        ? { text: `SELECT * FROM teams WHERE team_type = ANY($1) ORDER BY name ASC`, values: [types] }
        : { text: `SELECT * FROM teams ORDER BY name ASC`, values: [] };
    const { rows } = await this.pool.query(query);
    return rows.map((t) => this.mapTeamRow(t));
  }

  async listTeamsPaginated(options: TeamFilterOptions = {}) {
    const allowed = options.allowedTypes && options.allowedTypes.length > 0 ? options.allowedTypes : null;
    const typeFilter = options.type ?? 'all';
    const countryFilter = (options.country ?? '').trim();
    const q = (options.q ?? '').trim();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    if (
      anyContainsNullByte(options.type, options.country, options.q) ||
      options.allowedTypes?.some((t) => containsNullByte(t))
    ) {
      return { teams: emptyPaginatedResult<TeamRecord>(pageSize), countries: [] };
    }

    const countryQuery = allowed
      ? {
          text: `SELECT DISTINCT country FROM teams WHERE team_type = ANY($1) AND country IS NOT NULL ORDER BY country ASC`,
          values: [allowed],
        }
      : {
          text: `SELECT DISTINCT country FROM teams WHERE country IS NOT NULL ORDER BY country ASC`,
          values: [],
        };

    const where: string[] = [];
    const params: unknown[] = [];
    if (allowed) {
      params.push(allowed);
      where.push(`team_type = ANY($${params.length})`);
    }
    if (typeFilter !== 'all') {
      params.push(typeFilter);
      where.push(`team_type = $${params.length}`);
    }
    if (countryFilter) {
      params.push(countryFilter);
      where.push(`LOWER(country) = LOWER($${params.length})`);
    }
    if (q) {
      params.push(`%${escapeLikePattern(q)}%`);
      const idx = params.length;
      where.push(
        `(name ILIKE $${idx} ESCAPE '\\' OR COALESCE(short_name, '') ILIKE $${idx} ESCAPE '\\' OR country ILIKE $${idx} ESCAPE '\\')`,
      );
    }

    const whereSql = where.length > 0 ? `WHERE ${where.join(' AND ')}` : '';

    const [countryRes, countRes] = await Promise.all([
      this.pool.query(countryQuery),
      this.pool.query(`SELECT COUNT(*)::int AS cnt FROM teams ${whereSql}`, params),
    ]);

    const countries = countryRes.rows.map((r) => String(r.country));
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) {
      return { teams: emptyPaginatedResult<TeamRecord>(pageSize), countries };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        teams: buildPaginatedResult<TeamRecord>([], total, normalizedPage, pageSize),
        countries,
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...params, pageSize, offset];
    const { rows } = await this.pool.query(
      `SELECT * FROM teams ${whereSql} ORDER BY name ASC, slug ASC LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
      listParams,
    );

    return {
      teams: buildPaginatedResult(
        rows.map((t) => this.mapTeamRow(t)),
        total,
        normalizedPage,
        pageSize,
      ),
      countries,
    };
  }

  async getTeamBySlug(slug: string, options?: PaginationOptions) {
    if (containsNullByte(slug)) return null;
    const { rows } = await this.pool.query(`SELECT * FROM teams WHERE slug = $1 LIMIT 1`, [slug]);
    if (rows.length === 0) return null;
    const t = rows[0];
    const team = this.mapTeamRow(t);

    const pageSize = clampPageSize(options?.pageSize, 50, 1, 200);
    const reqPage = options?.page ?? 1;

    const countRes = await this.pool.query(
      `WITH linked AS (
         SELECT ps.person_id FROM player_seasons ps WHERE ps.team_id = $1
         UNION
         SELECT p.id AS person_id FROM persons p WHERE p.origin_club_id = $1
         UNION
         SELECT p.id AS person_id FROM persons p WHERE p.origin_school_id = $1
       )
       SELECT
         COUNT(*)::int AS cnt,
         COUNT(*) FILTER (WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0)::int AS international_graduates,
         COUNT(*) FILTER (WHERE pcs.test_matches > 0)::int AS test_graduates,
         COUNT(*) FILTER (WHERE pcs.franchise_t20_matches > 0)::int AS franchise_graduates
       FROM linked l
       JOIN mv_player_career_summary pcs ON pcs.person_id = l.person_id`,
      [t.id],
    );

    const agg = countRes.rows[0];
    const total = Number(agg?.cnt ?? 0);
    const stats: TeamAlumniStats = {
      internationalGraduates: Number(agg?.international_graduates ?? 0),
      testGraduates: Number(agg?.test_graduates ?? 0),
      franchiseGraduates: Number(agg?.franchise_graduates ?? 0),
    };

    if (total === 0) {
      return { team, alumni: emptyPaginatedResult<PlayerCareerSummary>(pageSize), stats };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        team,
        alumni: buildPaginatedResult<PlayerCareerSummary>([], total, normalizedPage, pageSize),
        stats,
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const { rows: alumniRows } = await this.pool.query(
      `WITH linked AS (
         SELECT ps.person_id FROM player_seasons ps WHERE ps.team_id = $1
         UNION
         SELECT p.id AS person_id FROM persons p WHERE p.origin_club_id = $1
         UNION
         SELECT p.id AS person_id FROM persons p WHERE p.origin_school_id = $1
       )
       SELECT pcs.*
       FROM linked l
       JOIN mv_player_career_summary pcs ON pcs.person_id = l.person_id
       ORDER BY pcs.total_matches DESC, pcs.slug ASC
       LIMIT $2 OFFSET $3`,
      [t.id, pageSize, offset],
    );

    return {
      team,
      alumni: buildPaginatedResult(
        alumniRows.map((r) => this.mapSummaryRow(r)),
        total,
        normalizedPage,
        pageSize,
      ),
      stats,
    };
  }

  async listNations(): Promise<NationRecord[]> {
    return this.listNationDirectory();
  }

  async listNationDirectory(): Promise<NationDirectoryEntry[]> {
    const now = Date.now();
    if (this.nationDirCache && this.nationDirCache.expiresAt > now) {
      return this.nationDirCache.value;
    }
    if (this.nationDirInFlight) {
      return this.nationDirInFlight;
    }

    const metaCodes = Object.keys(NATION_CODE_META);
    const metaNames = metaCodes.map((c) => NATION_CODE_META[c].name);

    const loadPromise = (async () => {
      const { rows } = await this.pool.query(
        `WITH meta_map(code, meta_name) AS (
           SELECT * FROM UNNEST($1::TEXT[], $2::TEXT[])
         ),
         active_nations AS MATERIALIZED (
           SELECT
             UPPER(TRIM(u.raw_code)) AS code,
             COALESCE(
               m.meta_name,
               MIN(pcs.nationality) FILTER (WHERE CARDINALITY(pcs.national_team_codes) = 1 AND pcs.nationality <> 'Unknown'),
               MIN(pcs.nationality) FILTER (WHERE pcs.nationality <> 'Unknown'),
               UPPER(TRIM(u.raw_code))
             ) AS canonical_name,
             COUNT(DISTINCT pcs.person_id)::int AS code_player_count,
             COUNT(DISTINCT pcs.person_id) FILTER (WHERE pcs.gender = 'women')::int AS code_women_count,
             COUNT(DISTINCT pcs.person_id) FILTER (
               WHERE pcs.is_all_format OR (pcs.test_matches > 0 AND pcs.odi_matches > 0 AND pcs.t20i_matches > 0)
             )::int AS code_af_count
           FROM mv_player_career_summary pcs
           CROSS JOIN LATERAL UNNEST(pcs.national_team_codes) AS u(raw_code)
           LEFT JOIN meta_map m ON m.code = UPPER(TRIM(u.raw_code))
           WHERE pcs.is_indexable = TRUE
             AND CARDINALITY(pcs.national_team_codes) > 0
             AND LENGTH(TRIM(u.raw_code)) BETWEEN 2 AND 4
           GROUP BY UPPER(TRIM(u.raw_code)), m.meta_name
         ),
         nat_only_counts AS (
           SELECT
             an.code,
             COUNT(*)::int AS player_count,
             COUNT(*) FILTER (WHERE pcs.gender = 'women')::int AS women_count,
             COUNT(*) FILTER (
               WHERE pcs.is_all_format OR (pcs.test_matches > 0 AND pcs.odi_matches > 0 AND pcs.t20i_matches > 0)
             )::int AS all_format_count
           FROM mv_player_career_summary pcs
           JOIN active_nations an ON LOWER(pcs.nationality) = LOWER(an.canonical_name)
           WHERE pcs.is_indexable = TRUE
             AND NOT (an.code = ANY(COALESCE(pcs.national_team_codes, '{}'::TEXT[])))
           GROUP BY an.code
         )
         SELECT
           an.code,
           an.canonical_name,
           (an.code_player_count + COALESCE(nc.player_count, 0))::int AS player_count,
           (an.code_women_count + COALESCE(nc.women_count, 0))::int AS women_count,
           (an.code_af_count + COALESCE(nc.all_format_count, 0))::int AS all_format_count
         FROM active_nations an
         LEFT JOIN nat_only_counts nc ON nc.code = an.code
         ORDER BY player_count DESC, an.code ASC`,
        [metaCodes, metaNames],
      );

      const entries: NationDirectoryEntry[] = [];
      for (const r of rows) {
        const code = String(r.code ?? '').trim().toUpperCase();
        if (code.length < 2 || code.length > 4) continue;
        const fallbackName = r.canonical_name ? String(r.canonical_name) : undefined;
        const meta = resolveNationMeta(code, fallbackName);
        entries.push({
          ...meta,
          playerCount: Number(r.player_count ?? 0),
          womenCount: Number(r.women_count ?? 0),
          allFormatCount: Number(r.all_format_count ?? 0),
        });
      }

      const sorted = entries.sort((a, b) => {
        if (a.status !== b.status) return a.status === 'full_member' ? -1 : 1;
        return b.playerCount - a.playerCount || a.name.localeCompare(b.name);
      });

      if (sorted.length > 0) {
        this.nationDirCache = { value: sorted, expiresAt: Date.now() + 15_000 };
      }
      return sorted;
    })();

    this.nationDirInFlight = loadPromise;
    try {
      return await loadPromise;
    } finally {
      if (this.nationDirInFlight === loadPromise) {
        this.nationDirInFlight = null;
      }
    }
  }

  async getNationByCode(code: string, options: NationDetailOptions = {}) {
    if (containsControlChars(code)) return null;
    const upper = code.trim().toUpperCase();
    const dir = await this.listNationDirectory();
    const nation = dir.find((n) => n.code.toUpperCase() === upper);
    if (!nation) return null;

    const gender = options.gender ?? 'all';
    const format = options.format ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    const hasNullFilter = anyContainsNullByte(options.gender, options.format);

    const baseWhereSql =
      'is_indexable = TRUE AND ($1 = ANY(national_team_codes) OR LOWER(nationality) = LOWER($2))';
    const filterClauses: string[] = [];
    const params: unknown[] = [upper, nation.name];

    if (!hasNullFilter) {
      if (gender !== 'all') {
        params.push(gender);
        filterClauses.push(`gender = $${params.length}`);
      }
      if (format !== 'all') {
        const formatCol = getFormatMatchColumn(format);
        if (formatCol) {
          filterClauses.push(`${formatCol} > 0`);
        } else {
          filterClauses.push('FALSE');
        }
      }
    }

    const filteredCountExpr = hasNullFilter
      ? '0::int'
      : filterClauses.length > 0
        ? `COUNT(*) FILTER (WHERE ${filterClauses.join(' AND ')})::int`
        : 'COUNT(*)::int';
    const whereSql =
      filterClauses.length > 0
        ? `${baseWhereSql} AND ${filterClauses.join(' AND ')}`
        : baseWhereSql;

    const [countRes, allComps, teamRes] = await Promise.all([
      this.pool.query(
        `SELECT
           COUNT(*)::int AS unfiltered_total,
           COUNT(*) FILTER (WHERE gender = 'women')::int AS unfiltered_women,
           COUNT(*) FILTER (
             WHERE is_all_format OR (test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0)
           )::int AS unfiltered_all_format,
           ${filteredCountExpr} AS cnt
         FROM mv_player_career_summary
         WHERE ${baseWhereSql}`,
        params,
      ),
      this.listCompetitions(),
      this.pool.query(
        `SELECT * FROM teams WHERE LOWER(country) = LOWER($1) ORDER BY name ASC LIMIT 80`,
        [nation.name],
      ),
    ]);

    const countRow = countRes.rows[0];
    const hydratedNation: NationDirectoryEntry = {
      ...nation,
      playerCount: Number(countRow?.unfiltered_total ?? nation.playerCount),
      womenCount: Number(countRow?.unfiltered_women ?? nation.womenCount),
      allFormatCount: Number(countRow?.unfiltered_all_format ?? nation.allFormatCount),
    };

    const total = Number(countRow?.cnt ?? 0);
    const competitions = allComps.filter(
      (c) => c.country.toLowerCase() === hydratedNation.name.toLowerCase(),
    );
    const teams = teamRes.rows.map((t) => this.mapTeamRow(t));

    if (total === 0) {
      return {
        nation: hydratedNation,
        players: emptyPaginatedResult<PlayerCareerSummary>(pageSize),
        competitions,
        teams,
      };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        nation: hydratedNation,
        players: buildPaginatedResult<PlayerCareerSummary>([], total, normalizedPage, pageSize),
        competitions,
        teams,
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...params, pageSize, offset];
    const { rows: playerRows } = await this.pool.query(
      `SELECT * FROM mv_player_career_summary
       WHERE ${whereSql}
       ORDER BY total_matches DESC, slug ASC
       LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
      listParams,
    );

    return {
      nation: hydratedNation,
      players: buildPaginatedResult(
        playerRows.map((r) => this.mapSummaryRow(r)),
        total,
        normalizedPage,
        pageSize,
      ),
      competitions,
      teams,
    };
  }

  async listPathways(): Promise<PathwayDefinition[]> {
    const compTemplates = SEED_PATHWAY_TEMPLATES.filter(
      (t) => t.slug !== 'associate-t20i-to-franchise-t20',
    );
    const compSlugs = Array.from(
      new Set(compTemplates.flatMap((t) => [t.fromSlug, t.toSlug])),
    );

    const pwSlugs = compTemplates.map((t) => t.slug);
    const fromSlugs = compTemplates.map((t) => t.fromSlug);
    const toSlugs = compTemplates.map((t) => t.toSlug);

    const [compRes, assocRes] = await Promise.all([
      this.pool.query(
        `WITH templates AS (
           SELECT * FROM UNNEST($1::text[], $2::text[], $3::text[]) AS t(pw_slug, from_slug, to_slug)
         ),
         comp_persons AS (
           SELECT DISTINCT c.slug AS comp_slug, ps.person_id
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           WHERE c.slug = ANY($4::text[])
         ),
         matched AS (
           SELECT
             t.pw_slug,
             t.from_slug,
             t.to_slug,
             pcs.*,
             ROW_NUMBER() OVER (PARTITION BY t.pw_slug ORDER BY pcs.total_matches DESC, pcs.slug ASC) AS rn
           FROM templates t
           JOIN comp_persons cp1 ON cp1.comp_slug = t.from_slug
           JOIN comp_persons cp2 ON cp2.comp_slug = t.to_slug AND cp2.person_id = cp1.person_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = cp1.person_id
         ),
         agg AS (
           SELECT
             pw_slug,
             COUNT(*)::int AS total_graduates,
             COALESCE(jsonb_agg(to_jsonb(matched.*) ORDER BY rn) FILTER (WHERE rn <= 25), '[]'::jsonb) AS graduates
           FROM matched
           GROUP BY pw_slug
         )
         SELECT
           t.pw_slug,
           COALESCE(a.total_graduates, 0)::int AS total_graduates,
           COALESCE(mp.avg_years_to_step_up, 2.5)::numeric AS avg_years,
           COALESCE(a.graduates, '[]'::jsonb) AS graduates
         FROM templates t
         LEFT JOIN agg a ON a.pw_slug = t.pw_slug
         LEFT JOIN mv_competition_pathways mp ON mp.from_slug = t.from_slug AND mp.to_slug = t.to_slug`,
        [pwSlugs, fromSlugs, toSlugs, compSlugs],
      ),
      this.pool.query(
        `WITH assoc_grads AS (
           SELECT pcs.*,
                  ROW_NUMBER() OVER (ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC, pcs.slug ASC) AS rn
           FROM mv_player_career_summary pcs
           WHERE pcs.is_indexable = TRUE
             AND pcs.franchise_t20_matches > 0
             AND EXISTS (
               SELECT 1 FROM UNNEST(pcs.national_team_codes) AS c
               WHERE c <> ALL($1::TEXT[])
             )
         )
         SELECT
           COUNT(*)::int AS total_graduates,
           COALESCE(jsonb_agg(to_jsonb(assoc_grads.*) ORDER BY rn) FILTER (WHERE rn <= 25), '[]'::jsonb) AS graduates
         FROM assoc_grads`,
        [ICC_FULL_MEMBER_CODES_LIST],
      ),
    ]);

    const bySlug = new Map<
      string,
      { totalGraduates: number; avgYears: number; graduates: PlayerCareerSummary[] }
    >();
    for (const r of compRes.rows) {
      const rawGrads = Array.isArray(r.graduates) ? (r.graduates as Record<string, unknown>[]) : [];
      bySlug.set(String(r.pw_slug), {
        totalGraduates: Number(r.total_graduates ?? 0),
        avgYears: Number(r.avg_years ?? 2.5),
        graduates: rawGrads.map((g) => this.mapSummaryRow(g)),
      });
    }

    const assocRow = assocRes.rows[0];
    const assocGrads = Array.isArray(assocRow?.graduates)
      ? (assocRow.graduates as Record<string, unknown>[]).map((g) => this.mapSummaryRow(g))
      : [];
    bySlug.set('associate-t20i-to-franchise-t20', {
      totalGraduates: Number(assocRow?.total_graduates ?? 0),
      avgYears: 2.5,
      graduates: assocGrads,
    });

    return SEED_PATHWAY_TEMPLATES.map((tpl) => {
      const hit = bySlug.get(tpl.slug);
      return {
        ...tpl,
        avgYearsToStepUp: hit?.avgYears ?? 2.5,
        totalGraduates: hit?.totalGraduates ?? 0,
        graduates: hit?.graduates ?? [],
      };
    });
  }

  async getPathwayBySlug(slug: string, options?: PaginationOptions): Promise<PathwayDetail | null> {
    if (containsNullByte(slug)) return null;
    const tpl = SEED_PATHWAY_TEMPLATES.find((t) => t.slug === slug);
    if (!tpl) return null;

    const pageSize = clampPageSize(options?.pageSize, 50, 10, 200);
    const reqPage = options?.page ?? 1;
    const isAssoc = slug === 'associate-t20i-to-franchise-t20';

    if (isAssoc) {
      const countRes = await this.pool.query(
        `SELECT COUNT(*)::int AS cnt
         FROM mv_player_career_summary pcs
         WHERE pcs.is_indexable = TRUE
           AND pcs.franchise_t20_matches > 0
           AND EXISTS (
             SELECT 1 FROM UNNEST(pcs.national_team_codes) AS c
             WHERE c <> ALL($1::TEXT[])
           )`,
        [ICC_FULL_MEMBER_CODES_LIST],
      );
      const total = Number(countRes.rows[0]?.cnt ?? 0);
      const totalPages = Math.max(1, Math.ceil(total / pageSize));
      const normalizedPage = normalizePage(reqPage);
      const isOutOfRange = normalizedPage > totalPages;
      const offset = (normalizedPage - 1) * pageSize;

      const { rows } =
        total > 0 && !isOutOfRange
          ? await this.pool.query(
              `SELECT pcs.*
               FROM mv_player_career_summary pcs
               WHERE pcs.is_indexable = TRUE
                 AND pcs.franchise_t20_matches > 0
                 AND EXISTS (
                   SELECT 1 FROM UNNEST(pcs.national_team_codes) AS c
                   WHERE c <> ALL($1::TEXT[])
                 )
               ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC, pcs.slug ASC
               LIMIT $2 OFFSET $3`,
              [ICC_FULL_MEMBER_CODES_LIST, pageSize, offset],
            )
          : { rows: [] };

      const items = rows.map((r) => this.mapSummaryRow(r));
      const graduatesPage = buildPaginatedResult(items, total, normalizedPage, pageSize);
      return {
        pathway: { ...tpl, avgYearsToStepUp: 2.5, totalGraduates: total, graduates: items },
        graduatesPage,
      };
    }

    const [countRes, mvRes] = await Promise.all([
      this.pool.query(
        `SELECT COUNT(*)::int AS cnt
         FROM (
           SELECT DISTINCT ps1.person_id
           FROM player_seasons ps1
           JOIN competitions c1 ON c1.id = ps1.competition_id AND c1.slug = $1
           JOIN player_seasons ps2 ON ps2.person_id = ps1.person_id
           JOIN competitions c2 ON c2.id = ps2.competition_id AND c2.slug = $2
         ) sub
         JOIN mv_player_career_summary pcs ON pcs.person_id = sub.person_id`,
        [tpl.fromSlug, tpl.toSlug],
      ),
      this.pool.query(
        `SELECT avg_years_to_step_up FROM mv_competition_pathways WHERE from_slug = $1 AND to_slug = $2 LIMIT 1`,
        [tpl.fromSlug, tpl.toSlug],
      ),
    ]);

    const total = Number(countRes.rows[0]?.cnt ?? 0);
    const avgYears =
      mvRes.rows[0]?.avg_years_to_step_up !== undefined &&
      mvRes.rows[0]?.avg_years_to_step_up !== null
        ? Number(mvRes.rows[0].avg_years_to_step_up)
        : 2.5;

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    const isOutOfRange = normalizedPage > totalPages;
    const offset = (normalizedPage - 1) * pageSize;

    const { rows } =
      total > 0 && !isOutOfRange
        ? await this.pool.query(
            `SELECT pcs.*
             FROM (
               SELECT DISTINCT ps1.person_id
               FROM player_seasons ps1
               JOIN competitions c1 ON c1.id = ps1.competition_id AND c1.slug = $1
               JOIN player_seasons ps2 ON ps2.person_id = ps1.person_id
               JOIN competitions c2 ON c2.id = ps2.competition_id AND c2.slug = $2
             ) sub
             JOIN mv_player_career_summary pcs ON pcs.person_id = sub.person_id
             ORDER BY pcs.total_matches DESC, pcs.slug ASC
             LIMIT $3 OFFSET $4`,
            [tpl.fromSlug, tpl.toSlug, pageSize, offset],
          )
        : { rows: [] };

    const items = rows.map((r) => this.mapSummaryRow(r));
    const graduatesPage = buildPaginatedResult(items, total, normalizedPage, pageSize);
    return {
      pathway: { ...tpl, avgYearsToStepUp: avgYears, totalGraduates: total, graduates: items },
      graduatesPage,
    };
  }

  async listU19Cohorts(): Promise<U19CohortSummary[]> {
    const { rows } = await this.pool.query(
      `WITH u19_members AS (
         SELECT DISTINCT c.gender AS cohort_gender, ps.season_start_year::int AS yr, ps.person_id
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
       ),
       ipl_wpl AS (
         SELECT DISTINCT ps.person_id
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         WHERE c.slug IN ('indian-premier-league', 'womens-premier-league')
       ),
       enriched AS (
         SELECT
           um.cohort_gender,
           um.yr,
           pcs.*,
           (iw.person_id IS NOT NULL) AS has_ipl_wpl,
           ROW_NUMBER() OVER (
             PARTITION BY um.cohort_gender, um.yr
             ORDER BY pcs.total_matches DESC, pcs.test_matches DESC, pcs.slug ASC
           ) AS rn
         FROM u19_members um
         JOIN mv_player_career_summary pcs ON pcs.person_id = um.person_id
         LEFT JOIN ipl_wpl iw ON iw.person_id = um.person_id
       )
       SELECT
         cohort_gender,
         yr,
         COUNT(*)::int AS total_players,
         COUNT(*) FILTER (WHERE test_matches > 0)::int AS test_debuts,
         COUNT(*) FILTER (WHERE test_matches > 0 OR odi_matches > 0 OR t20i_matches > 0)::int AS intl_debuts,
         COUNT(*) FILTER (WHERE has_ipl_wpl)::int AS ipl_wpl,
         COALESCE(jsonb_agg(to_jsonb(enriched.*) ORDER BY rn) FILTER (WHERE rn <= 8), '[]'::jsonb) AS top_players
       FROM enriched
       GROUP BY cohort_gender, yr
       ORDER BY yr DESC, cohort_gender ASC`,
    );

    return rows.map((r) => {
      const year = Number(r.yr);
      const gender: Gender = r.cohort_gender === 'women' ? 'women' : 'men';
      const meta = getU19TournamentMeta(year, gender);
      const topRaw = Array.isArray(r.top_players) ? (r.top_players as Record<string, unknown>[]) : [];
      return {
        year,
        gender,
        competitionSlug: meta.competitionSlug,
        competitionName: meta.competitionName,
        hostCountry: meta.hostCountry,
        winner: meta.winner,
        totalPlayers: Number(r.total_players ?? 0),
        players: topRaw.map((p) => this.mapSummaryRow(p)),
        testDebuts: Number(r.test_debuts ?? 0),
        internationalDebuts: Number(r.intl_debuts ?? 0),
        iplWplGraduates: Number(r.ipl_wpl ?? 0),
      };
    });
  }

  async getU19Cohort(year: number, gender?: Gender): Promise<U19CohortSummary | null> {
    if (
      !Number.isSafeInteger(year) ||
      year < MIN_U19_YEAR ||
      year > MAX_U19_YEAR ||
      containsNullByte(gender)
    ) {
      return null;
    }
    const params: unknown[] = [year];
    let genderClause = '';
    if (gender) {
      params.push(gender);
      genderClause = ` AND c.gender = $${params.length}`;
    }

    const { rows: availableGenders } = await this.pool.query(
      `SELECT DISTINCT c.gender
       FROM player_seasons ps
       JOIN competitions c ON c.id = ps.competition_id
       WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
         AND ps.season_start_year = $1${genderClause}
       ORDER BY c.gender ASC`,
      params,
    );

    if (availableGenders.length === 0) return null;
    const resolvedGender: Gender =
      gender ?? (availableGenders.some((r) => r.gender === 'men') ? 'men' : 'women');

    const { rows } = await this.pool.query(
      `WITH cohort_people AS (
         SELECT DISTINCT ps.person_id
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         WHERE c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
           AND ps.season_start_year = $1
           AND c.gender = $2
       ),
       ipl_wpl AS (
         SELECT DISTINCT ps.person_id
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         WHERE c.slug IN ('indian-premier-league', 'womens-premier-league')
       )
       SELECT
         pcs.*,
         (iw.person_id IS NOT NULL) AS has_ipl_wpl
       FROM cohort_people cp
       JOIN mv_player_career_summary pcs ON pcs.person_id = cp.person_id
       LEFT JOIN ipl_wpl iw ON iw.person_id = cp.person_id
       ORDER BY pcs.total_matches DESC, pcs.test_matches DESC, pcs.slug ASC`,
      [year, resolvedGender],
    );

    if (rows.length === 0) return null;
    const meta = getU19TournamentMeta(year, resolvedGender);
    const players = rows.map((r) => this.mapSummaryRow(r));

    return {
      year,
      gender: resolvedGender,
      competitionSlug: meta.competitionSlug,
      competitionName: meta.competitionName,
      hostCountry: meta.hostCountry,
      winner: meta.winner,
      totalPlayers: players.length,
      players,
      testDebuts: players.filter((p) => p.testMatches > 0).length,
      internationalDebuts: players.filter(
        (p) => p.testMatches > 0 || p.odiMatches > 0 || p.t20iMatches > 0,
      ).length,
      iplWplGraduates: rows.filter((r) => Boolean(r.has_ipl_wpl)).length,
    };
  }

  async getGlobetrotters(
    options: GlobetrotterFilterOptions = {},
  ): Promise<PaginatedResult<PlayerCareerSummary>> {
    const minLeagues = Number.isFinite(options.minLeagues)
      ? Math.min(Math.max(Math.trunc(options.minLeagues!), 1), 100)
      : 3;
    const gender = options.gender ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    if (containsNullByte(options.gender)) return emptyPaginatedResult(pageSize);

    if (minLeagues < 3) {
      const where: string[] = ['pcs.is_indexable = TRUE', 'pcs.distinct_t20_leagues >= $1'];
      const params: unknown[] = [minLeagues];
      if (gender !== 'all') {
        params.push(gender);
        where.push(`pcs.gender = $${params.length}`);
      }
      const whereSql = where.join(' AND ');

      const countRes = await this.pool.query(
        `SELECT COUNT(*)::int AS cnt
         FROM mv_player_career_summary pcs
         WHERE ${whereSql}`,
        params,
      );
      const total = Number(countRes.rows[0]?.cnt ?? 0);
      if (total === 0) return emptyPaginatedResult(pageSize);

      const totalPages = Math.max(1, Math.ceil(total / pageSize));
      const normalizedPage = normalizePage(reqPage);
      if (normalizedPage > totalPages) {
        return buildPaginatedResult([], total, normalizedPage, pageSize);
      }
      const offset = (normalizedPage - 1) * pageSize;

      const listParams = [...params, pageSize, offset];
      const { rows } = await this.pool.query(
        `WITH page_players AS (
           SELECT pcs.*
           FROM mv_player_career_summary pcs
           WHERE ${whereSql}
           ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC, pcs.slug ASC
           LIMIT $${listParams.length - 1} OFFSET $${listParams.length}
         )
         SELECT pp.*, COALESCE(lc.league_codes, '{}'::TEXT[]) AS league_codes
         FROM page_players pp
         LEFT JOIN LATERAL (
           SELECT ARRAY_AGG(DISTINCT COALESCE(c.short_name, c.name) ORDER BY COALESCE(c.short_name, c.name)) AS league_codes
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           WHERE ps.person_id = pp.person_id AND ps.format = 'franchise_t20'
         ) lc ON TRUE
         ORDER BY pp.distinct_t20_leagues DESC, pp.franchise_t20_matches DESC, pp.slug ASC`,
        listParams,
      );

      return buildPaginatedResult(
        rows.map((r) =>
          this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
        ),
        total,
        normalizedPage,
        pageSize,
      );
    }

    const where: string[] = ['g.distinct_t20_leagues >= $1'];
    const params: unknown[] = [minLeagues];
    if (gender !== 'all') {
      params.push(gender);
      where.push(`pcs.gender = $${params.length}`);
    }
    const whereSql = where.join(' AND ');

    const countRes = await this.pool.query(
      `SELECT COUNT(*)::int AS cnt
       FROM mv_t20_globetrotters g
       JOIN mv_player_career_summary pcs ON pcs.person_id = g.person_id
       WHERE ${whereSql}`,
      params,
    );
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) return emptyPaginatedResult(pageSize);

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return buildPaginatedResult([], total, normalizedPage, pageSize);
    }
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...params, pageSize, offset];
    const { rows } = await this.pool.query(
      `SELECT g.league_codes, pcs.*
       FROM mv_t20_globetrotters g
       JOIN mv_player_career_summary pcs ON pcs.person_id = g.person_id
       WHERE ${whereSql}
       ORDER BY g.distinct_t20_leagues DESC, g.franchise_t20_matches DESC, pcs.slug ASC
       LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
      listParams,
    );

    return buildPaginatedResult(
      rows.map((r) =>
        this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
      ),
      total,
      normalizedPage,
      pageSize,
    );
  }

  async getMultiFormatAndDualNationals(options: MultiFormatFilterOptions = {}) {
    const gender = options.gender ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const afReqPage = options.page ?? 1;
    const dnReqPage = options.dnPage ?? 1;
    if (containsNullByte(options.gender)) {
      return {
        allFormat: emptyPaginatedResult<PlayerCareerSummary>(pageSize),
        dualNationals: emptyPaginatedResult<PlayerCareerSummary>(pageSize),
      };
    }

    const genderParams: unknown[] = gender !== 'all' ? [gender] : [];
    const genderWhere = gender !== 'all' ? ' AND pcs.gender = $1' : '';

    const [afCountRes, dnCountRes] = await Promise.all([
      this.pool.query(
        `SELECT COUNT(*)::int AS cnt
         FROM mv_all_format_players af
         JOIN mv_player_career_summary pcs ON pcs.person_id = af.person_id
         WHERE af.has_all_three_intl = TRUE AND pcs.is_indexable = TRUE${genderWhere}`,
        genderParams,
      ),
      this.pool.query(
        `SELECT COUNT(*)::int AS cnt
         FROM mv_all_format_players af
         JOIN mv_player_career_summary pcs ON pcs.person_id = af.person_id
         WHERE af.is_dual_national = TRUE AND pcs.is_indexable = TRUE${genderWhere}`,
        genderParams,
      ),
    ]);

    const afTotal = Number(afCountRes.rows[0]?.cnt ?? 0);
    const dnTotal = Number(dnCountRes.rows[0]?.cnt ?? 0);

    const afTotalPages = Math.max(1, Math.ceil(afTotal / pageSize));
    const dnTotalPages = Math.max(1, Math.ceil(dnTotal / pageSize));
    const afNormalizedPage = normalizePage(afReqPage);
    const dnNormalizedPage = normalizePage(dnReqPage);

    const [afRowsRes, dnRowsRes] = await Promise.all([
      afTotal > 0 && afNormalizedPage <= afTotalPages
        ? this.pool.query(
            `SELECT pcs.*
             FROM mv_all_format_players af
             JOIN mv_player_career_summary pcs ON pcs.person_id = af.person_id
             WHERE af.has_all_three_intl = TRUE AND pcs.is_indexable = TRUE${genderWhere}
             ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches) DESC, pcs.slug ASC
             LIMIT $${genderParams.length + 1} OFFSET $${genderParams.length + 2}`,
            [...genderParams, pageSize, (afNormalizedPage - 1) * pageSize],
          )
        : Promise.resolve({ rows: [] }),
      dnTotal > 0 && dnNormalizedPage <= dnTotalPages
        ? this.pool.query(
            `SELECT pcs.*
             FROM mv_all_format_players af
             JOIN mv_player_career_summary pcs ON pcs.person_id = af.person_id
             WHERE af.is_dual_national = TRUE AND pcs.is_indexable = TRUE${genderWhere}
             ORDER BY (pcs.test_matches + pcs.odi_matches + pcs.t20i_matches) DESC, pcs.slug ASC
             LIMIT $${genderParams.length + 1} OFFSET $${genderParams.length + 2}`,
            [...genderParams, pageSize, (dnNormalizedPage - 1) * pageSize],
          )
        : Promise.resolve({ rows: [] }),
    ]);

    return {
      allFormat: buildPaginatedResult(
        afRowsRes.rows.map((r) => this.mapSummaryRow(r)),
        afTotal,
        afNormalizedPage,
        pageSize,
      ),
      dualNationals: buildPaginatedResult(
        dnRowsRes.rows.map((r) => this.mapSummaryRow(r)),
        dnTotal,
        dnNormalizedPage,
        pageSize,
      ),
    };
  }

  async getAssociateBreakthroughs(options: PaginationOptions = {}) {
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;

    const [nationDir, countRes] = await Promise.all([
      this.listNationDirectory(),
      this.pool.query(
        `SELECT COUNT(*)::int AS cnt
         FROM mv_player_career_summary pcs
         WHERE pcs.is_indexable = TRUE
           AND pcs.franchise_t20_matches > 0
           AND EXISTS (
             SELECT 1 FROM UNNEST(pcs.national_team_codes) AS c
             WHERE c <> ALL($1::TEXT[])
           )`,
        [ICC_FULL_MEMBER_CODES_LIST],
      ),
    ]);

    const associateNations = nationDir.filter((n) => n.status === 'associate');
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) {
      return {
        players: emptyPaginatedResult<PlayerCareerSummary>(pageSize),
        nations: associateNations,
      };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        players: buildPaginatedResult<PlayerCareerSummary>([], total, normalizedPage, pageSize),
        nations: associateNations,
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const { rows } = await this.pool.query(
      `WITH page_players AS (
         SELECT pcs.*
         FROM mv_player_career_summary pcs
         WHERE pcs.is_indexable = TRUE
           AND pcs.franchise_t20_matches > 0
           AND EXISTS (
             SELECT 1 FROM UNNEST(pcs.national_team_codes) AS c
             WHERE c <> ALL($1::TEXT[])
           )
         ORDER BY pcs.distinct_t20_leagues DESC, pcs.franchise_t20_matches DESC, pcs.slug ASC
         LIMIT $2 OFFSET $3
       )
       SELECT pp.*, COALESCE(lc.league_codes, '{}'::TEXT[]) AS league_codes
       FROM page_players pp
       LEFT JOIN LATERAL (
         SELECT ARRAY_AGG(DISTINCT COALESCE(c.short_name, c.name) ORDER BY COALESCE(c.short_name, c.name)) AS league_codes
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         WHERE ps.person_id = pp.person_id AND ps.format = 'franchise_t20'
       ) lc ON TRUE
       ORDER BY pp.distinct_t20_leagues DESC, pp.franchise_t20_matches DESC, pp.slug ASC`,
      [ICC_FULL_MEMBER_CODES_LIST, pageSize, offset],
    );

    return {
      players: buildPaginatedResult(
        rows.map((r) =>
          this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
        ),
        total,
        normalizedPage,
        pageSize,
      ),
      nations: associateNations,
    };
  }

  async getFeederRankings(): Promise<FeederRankingEntry[]> {
    const { rows } = await this.pool.query(
      `WITH top_feeders AS (
         SELECT ta.*, t.short_name, t.region, t.board_body, t.founded_year
         FROM mv_team_alumni ta
         JOIN teams t ON t.id = ta.team_id
         WHERE ta.team_type IN ('grade_club', 'school', 'academy', 'domestic_state', 'county', 'university')
           AND ta.total_alumni > 0
         ORDER BY ta.international_graduates DESC, ta.test_graduates DESC, ta.total_alumni DESC
         LIMIT 50
       )
       SELECT tf.*, COALESCE(na.notable_alumni, '[]'::jsonb) AS notable_alumni
       FROM top_feeders tf
       LEFT JOIN LATERAL (
         SELECT jsonb_agg(to_jsonb(sub.*)) AS notable_alumni
         FROM (
           SELECT pcs.*
           FROM (
             SELECT ps.person_id FROM player_seasons ps WHERE ps.team_id = tf.team_id
             UNION
             SELECT p.id AS person_id FROM persons p WHERE p.origin_club_id = tf.team_id
             UNION
             SELECT p.id AS person_id FROM persons p WHERE p.origin_school_id = tf.team_id
           ) linked
           JOIN mv_player_career_summary pcs ON pcs.person_id = linked.person_id
           ORDER BY pcs.total_matches DESC, pcs.slug ASC
           LIMIT 5
         ) sub
       ) na ON TRUE
       ORDER BY tf.international_graduates DESC, tf.test_graduates DESC, tf.total_alumni DESC`,
    );

    return rows.map((r) => {
      const notableRaw = Array.isArray(r.notable_alumni)
        ? (r.notable_alumni as Record<string, unknown>[])
        : [];
      return {
        team: {
          id: String(r.team_id),
          slug: String(r.team_slug),
          name: String(r.team_name),
          shortName: String(r.short_name ?? String(r.team_name).slice(0, 8)),
          teamType: r.team_type,
          country: String(r.country ?? 'Global'),
          region: r.region ?? undefined,
          boardBody: r.board_body ?? undefined,
          foundedYear: r.founded_year ? Number(r.founded_year) : undefined,
          summary: `${r.team_name} (${r.country ?? 'Global'})`,
        },
        totalAlumni: Number(r.total_alumni ?? 0),
        internationalGraduates: Number(r.international_graduates ?? 0),
        testGraduates: Number(r.test_graduates ?? 0),
        franchiseGraduates: Number(r.franchise_graduates ?? 0),
        notableAlumni: notableRaw.map((a) => this.mapSummaryRow(a)),
      };
    });
  }

  async search(query: string): Promise<SearchResults> {
    if (containsNullByte(query)) {
      return { query, players: [], competitions: [], teams: [], nations: [] };
    }
    const q = query.trim();
    if (!q) return { query, players: [], competitions: [], teams: [], nations: [] };
    const like = `%${escapeLikePattern(q)}%`;
    const qLower = q.toLowerCase();
    const useFuzzy = shouldUseFuzzyNameMatch(q);

    const [playerRes, compRes, teamRes, nationDir] = await Promise.all([
      this.pool.query(
        `WITH matched_ids AS (
           SELECT id, BOOL_OR(is_direct) AS is_direct_match
           FROM (
             SELECT p.id, (p.full_name ILIKE $1 ESCAPE '\\' OR p.nationality ILIKE $1 ESCAPE '\\') AS is_direct
             FROM persons p
             WHERE p.full_name ILIKE $1 ESCAPE '\\'${useFuzzy ? ' OR p.full_name % $2' : ''} OR p.nationality ILIKE $1 ESCAPE '\\'
             UNION ALL
             SELECT pa.person_id AS id, TRUE AS is_direct
             FROM person_aliases pa
             WHERE pa.alias_name ILIKE $1 ESCAPE '\\'
           ) raw_matches
           GROUP BY id
         )
         SELECT pcs.*
         FROM matched_ids m
         JOIN mv_player_career_summary pcs ON pcs.person_id = m.id
         WHERE pcs.is_indexable = TRUE
         ORDER BY
           CASE
             WHEN LOWER(pcs.full_name) = $2 THEN 0
             WHEN m.is_direct_match THEN 1
             ELSE 2
           END ASC,
           GREATEST(
             pcs.total_matches,
             COALESCE((SELECT MAX(pct.matches) FROM player_career_totals pct WHERE pct.person_id = pcs.person_id), 0)
           ) DESC,
           (pcs.full_name ILIKE $3 ESCAPE '\\') DESC,
           pcs.slug ASC
         LIMIT 25`,
        [like, qLower, `${escapeLikePattern(q)}%`],
      ),
      this.pool.query(
        `SELECT * FROM competitions
         WHERE name ILIKE $1 ESCAPE '\\' OR short_name ILIKE $1 ESCAPE '\\' OR country ILIKE $1 ESCAPE '\\'
         ORDER BY tier_level ASC, name ASC
         LIMIT 15`,
        [like],
      ),
      this.pool.query(
        `SELECT * FROM teams
         WHERE name ILIKE $1 ESCAPE '\\' OR COALESCE(short_name, '') ILIKE $1 ESCAPE '\\' OR country ILIKE $1 ESCAPE '\\'
         ORDER BY name ASC
         LIMIT 20`,
        [like],
      ),
      this.listNationDirectory(),
    ]);

    const nations = nationDir.filter(
      (n) => n.name.toLowerCase().includes(qLower) || n.code.toLowerCase() === qLower,
    );

    return {
      query,
      players: playerRes.rows.map((r) => this.mapSummaryRow(r)),
      competitions: compRes.rows.map((c) => ({
        id: String(c.id),
        slug: String(c.slug),
        name: String(c.name),
        shortName: String(c.short_name ?? c.name),
        format: c.format,
        gender: c.gender,
        tierLevel: Number(c.tier_level) as 1 | 2 | 3 | 4 | 5,
        country: String(c.country ?? 'Global'),
        governingBody: String(c.governing_body ?? 'ICC'),
        description: String(c.description_md ?? c.name),
        seasons: [],
      })),
      teams: teamRes.rows.map((t) => this.mapTeamRow(t)),
      nations,
    };
  }

  async listHonorCategories(): Promise<HonorCategorySummary[]> {
    const { rows } = await this.pool.query(
      `SELECT honor_type, COUNT(*)::int AS cnt, COUNT(DISTINCT person_id)::int AS uniq
       FROM player_honors
       GROUP BY honor_type`,
    );
    const map = new Map(
      rows.map((r) => [String(r.honor_type), { cnt: Number(r.cnt), uniq: Number(r.uniq) }]),
    );
    return HONOR_CATEGORIES.map((cat) => {
      const hit = map.get(cat.honorType);
      return {
        ...cat,
        count: hit?.cnt ?? 0,
        uniquePlayers: hit?.uniq ?? 0,
      };
    });
  }

  async getHonorsBySlug(slug: string, options: HonorFilterOptions = {}) {
    if (containsNullByte(slug)) return null;
    if (!HONOR_CATEGORIES.some((c) => c.slug === slug)) return null;
    const categories = await this.listHonorCategories();
    const category = categories.find((c) => c.slug === slug);
    if (!category) return null;

    const gender = options.gender ?? 'all';
    const q = (options.q ?? '').trim();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    if (anyContainsNullByte(options.gender, options.q)) {
      return { category, recipients: emptyPaginatedResult<HonorRecipientEntry>(pageSize) };
    }

    const where: string[] = ['h.honor_type = $1'];
    const params: unknown[] = [category.honorType];
    if (gender !== 'all') {
      params.push(gender);
      where.push(`p.gender = $${params.length}`);
    }
    if (q) {
      params.push(`%${escapeLikePattern(q)}%`);
      const idx = params.length;
      where.push(
        `(p.full_name ILIKE $${idx} ESCAPE '\\' OR COALESCE(p.nationality, '') ILIKE $${idx} ESCAPE '\\' OR h.title ILIKE $${idx} ESCAPE '\\' OR COALESCE(h.team_or_nation, '') ILIKE $${idx} ESCAPE '\\')`,
      );
    }

    const whereSql = where.join(' AND ');
    const countRes = await this.pool.query(
      `SELECT COUNT(*)::int AS cnt
       FROM player_honors h
       JOIN persons p ON p.id = h.person_id
       WHERE ${whereSql}`,
      params,
    );
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) {
      return { category, recipients: emptyPaginatedResult<HonorRecipientEntry>(pageSize) };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        category,
        recipients: buildPaginatedResult<HonorRecipientEntry>([], total, normalizedPage, pageSize),
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...params, pageSize, offset];
    const { rows } = await this.pool.query(
      `SELECT p.slug AS player_slug, p.full_name AS player_name, p.nationality, p.gender,
              h.title, h.year, h.team_or_nation, h.cap_number
       FROM player_honors h
       JOIN persons p ON p.id = h.person_id
       WHERE ${whereSql}
       ORDER BY h.year DESC NULLS LAST, h.cap_number ASC NULLS LAST, p.full_name ASC
       LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
      listParams,
    );

    return {
      category,
      recipients: buildPaginatedResult(
        rows.map((r) => ({
          playerSlug: String(r.player_slug),
          playerName: String(r.player_name),
          nationality: String(r.nationality ?? 'Unknown'),
          gender: (r.gender === 'women' ? 'women' : 'men') as Gender,
          title: String(r.title),
          year: r.year !== null && r.year !== undefined ? Number(r.year) : undefined,
          teamOrNation: String(r.team_or_nation ?? r.nationality ?? 'Global'),
          capNumber: r.cap_number !== null && r.cap_number !== undefined ? Number(r.cap_number) : undefined,
        })),
        total,
        normalizedPage,
        pageSize,
      ),
    };
  }

  async getWomensCricketHub(): Promise<WomensCricketHubData> {
    const [countsRes, allFmtRes, globeRes, allComps, allCohorts] = await Promise.all([
      this.pool.query(
        `SELECT
           COUNT(*)::int AS total_women,
           COUNT(*) FILTER (WHERE test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0)::int AS af_women,
           COUNT(*) FILTER (WHERE distinct_t20_leagues >= 2)::int AS globe_women
         FROM mv_player_career_summary
         WHERE is_indexable = TRUE AND gender = 'women'`,
      ),
      this.pool.query(
        `SELECT * FROM mv_player_career_summary
         WHERE is_indexable = TRUE AND gender = 'women'
           AND test_matches > 0 AND odi_matches > 0 AND t20i_matches > 0
         ORDER BY total_matches DESC, slug ASC
         LIMIT 50`,
      ),
      this.pool.query(
        `WITH top_w AS (
           SELECT * FROM mv_player_career_summary
           WHERE is_indexable = TRUE AND gender = 'women' AND distinct_t20_leagues >= 2
           ORDER BY distinct_t20_leagues DESC, franchise_t20_matches DESC, slug ASC
           LIMIT 50
         )
         SELECT tw.*, COALESCE(lc.league_codes, '{}'::TEXT[]) AS league_codes
         FROM top_w tw
         LEFT JOIN LATERAL (
           SELECT ARRAY_AGG(DISTINCT COALESCE(c.short_name, c.name) ORDER BY COALESCE(c.short_name, c.name)) AS league_codes
           FROM player_seasons ps
           JOIN competitions c ON c.id = ps.competition_id
           WHERE ps.person_id = tw.person_id AND ps.format = 'franchise_t20'
         ) lc ON TRUE
         ORDER BY tw.distinct_t20_leagues DESC, tw.franchise_t20_matches DESC, tw.slug ASC`,
      ),
      this.listCompetitions(),
      this.listU19Cohorts(),
    ]);

    const cr = countsRes.rows[0] ?? {};
    return {
      totalWomen: Number(cr.total_women ?? 0),
      allFormatWomenTotal: Number(cr.af_women ?? 0),
      globetrotterWomenTotal: Number(cr.globe_women ?? 0),
      allFormatWomen: allFmtRes.rows.map((r) => this.mapSummaryRow(r)),
      globetrotterWomen: globeRes.rows.map((r) =>
        this.mapSummaryRow(r, Array.isArray(r.league_codes) ? (r.league_codes as string[]) : []),
      ),
      womensCompetitions: allComps.filter((c) => c.gender === 'women'),
      womensU19Cohorts: allCohorts.filter((c) => c.gender === 'women'),
    };
  }

  async listSchoolsDirectory(options: SchoolFilterOptions = {}) {
    const typeFilter = options.type ?? 'all';
    const countryFilter = (options.country ?? '').trim();
    const q = (options.q ?? '').trim();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    if (anyContainsNullByte(options.type, options.country, options.q)) {
      return { schools: emptyPaginatedResult<SchoolDirectoryEntry>(pageSize), countries: [] };
    }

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
    if (q) {
      params.push(`%${escapeLikePattern(q)}%`);
      const idx = params.length;
      where.push(`(ta.team_name ILIKE $${idx} ESCAPE '\\' OR ta.country ILIKE $${idx} ESCAPE '\\')`);
    }

    const whereSql = where.join(' AND ');

    const [countryRes, countRes] = await Promise.all([
      this.pool.query(
        `SELECT DISTINCT country FROM mv_team_alumni
         WHERE team_type IN ('school', 'university') AND total_alumni > 0
         ORDER BY country ASC`,
      ),
      this.pool.query(`SELECT COUNT(*)::int AS cnt FROM mv_team_alumni ta WHERE ${whereSql}`, params),
    ]);

    const countries = countryRes.rows.map((r) => String(r.country));
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) {
      return { schools: emptyPaginatedResult<SchoolDirectoryEntry>(pageSize), countries };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        schools: buildPaginatedResult<SchoolDirectoryEntry>([], total, normalizedPage, pageSize),
        countries,
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...params, pageSize, offset];
    const { rows } = await this.pool.query(
      `WITH page_schools AS (
         SELECT ta.*
         FROM mv_team_alumni ta
         WHERE ${whereSql}
         ORDER BY ta.total_alumni DESC, ta.test_graduates DESC, ta.team_name ASC
         LIMIT $${listParams.length - 1} OFFSET $${listParams.length}
       )
       SELECT ps.*, COALESCE(na.notable_alumni, '[]'::jsonb) AS notable_alumni
       FROM page_schools ps
       LEFT JOIN LATERAL (
         SELECT jsonb_agg(jsonb_build_object('slug', sub.slug, 'fullName', sub.full_name)) AS notable_alumni
         FROM (
           SELECT pcs.slug, pcs.full_name
           FROM (
             SELECT ps_in.person_id FROM player_seasons ps_in WHERE ps_in.team_id = ps.team_id
             UNION
             SELECT p_in.id AS person_id FROM persons p_in WHERE p_in.origin_club_id = ps.team_id
             UNION
             SELECT p_in.id AS person_id FROM persons p_in WHERE p_in.origin_school_id = ps.team_id
           ) linked
           JOIN mv_player_career_summary pcs ON pcs.person_id = linked.person_id
           ORDER BY pcs.total_matches DESC, pcs.slug ASC
           LIMIT 4
         ) sub
       ) na ON TRUE
       ORDER BY ps.total_alumni DESC, ps.test_graduates DESC, ps.team_name ASC`,
      listParams,
    );

    const items: SchoolDirectoryEntry[] = rows.map((r) => {
      const notable = Array.isArray(r.notable_alumni)
        ? (r.notable_alumni as Array<{ slug: string; fullName: string }>)
        : [];
      return {
        slug: String(r.team_slug),
        name: String(r.team_name),
        teamType: r.team_type === 'university' ? 'university' : 'school',
        country: String(r.country ?? 'Global'),
        totalAlumni: Number(r.total_alumni ?? 0),
        internationalGraduates: Number(r.international_graduates ?? 0),
        testGraduates: Number(r.test_graduates ?? 0),
        franchiseGraduates: Number(r.franchise_graduates ?? 0),
        notableAlumni: notable,
      };
    });

    return {
      schools: buildPaginatedResult(items, total, normalizedPage, pageSize),
      countries,
    };
  }

  async getRelatedPlayers(playerSlug: string, limit = 6): Promise<RelatedPlayerLink[]> {
    if (containsNullByte(playerSlug)) return [];
    const { rows: pRows } = await this.pool.query(
      `SELECT id, nationality, gender, origin_school_id, origin_club_id FROM persons WHERE slug = $1 LIMIT 1`,
      [playerSlug],
    );
    if (pRows.length === 0) return [];
    const target = pRows[0];

    const { rows } = await this.pool.query(
      `WITH shared_school AS (
         SELECT p.id, p.slug, p.full_name, p.nationality, p.role,
                'Same school: ' || t.name AS reason, 1 AS prio, pcs.total_matches AS weight
         FROM persons p
         JOIN teams t ON t.id = p.origin_school_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
         WHERE $2::uuid IS NOT NULL AND p.origin_school_id = $2::uuid AND p.id <> $1::uuid
         ORDER BY pcs.total_matches DESC, p.slug ASC
         LIMIT 6
       ),
       shared_club AS (
         SELECT p.id, p.slug, p.full_name, p.nationality, p.role,
                'Same origin club: ' || t.name AS reason, 2 AS prio, pcs.total_matches AS weight
         FROM persons p
         JOIN teams t ON t.id = p.origin_club_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
         WHERE $3::uuid IS NOT NULL AND p.origin_club_id = $3::uuid AND p.id <> $1::uuid
         ORDER BY pcs.total_matches DESC, p.slug ASC
         LIMIT 6
       ),
       shared_u19 AS (
         SELECT * FROM (
           SELECT DISTINCT ON (p.id) p.id, p.slug, p.full_name, p.nationality, p.role,
                  ps.season_label || ' U19 WC cohort' AS reason, 3 AS prio, pcs.total_matches AS weight
           FROM player_seasons ps_self
           JOIN competitions c ON c.id = ps_self.competition_id AND c.slug IN ('icc-u19-world-cup', 'icc-womens-u19-t20-world-cup')
           JOIN player_seasons ps ON ps.competition_season_id = ps_self.competition_season_id AND ps.team_id = ps_self.team_id AND ps.person_id <> $1::uuid
           JOIN persons p ON p.id = ps.person_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
           WHERE ps_self.person_id = $1::uuid
           ORDER BY p.id, ps.season_start_year DESC
         ) u19_sub
         ORDER BY weight DESC, slug ASC
         LIMIT 6
       ),
       shared_franchise AS (
         SELECT * FROM (
           SELECT DISTINCT ON (p.id) p.id, p.slug, p.full_name, p.nationality, p.role,
                  t.name || ' teammate (' || ps.season_label || ')' AS reason, 4 AS prio, pcs.total_matches AS weight
           FROM player_seasons ps_self
           JOIN player_seasons ps ON ps.team_id = ps_self.team_id AND ps.season_start_year = ps_self.season_start_year AND ps.person_id <> $1::uuid
           JOIN teams t ON t.id = ps.team_id
           JOIN persons p ON p.id = ps.person_id
           JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
           WHERE ps_self.person_id = $1::uuid AND ps_self.format = 'franchise_t20'
           ORDER BY p.id, ps.season_start_year DESC
         ) fr_sub
         ORDER BY weight DESC, slug ASC
         LIMIT 6
       ),
       same_nation AS (
         SELECT p.id, p.slug, p.full_name, p.nationality, p.role,
                p.nationality || ' international peer' AS reason, 5 AS prio, pcs.total_matches AS weight
         FROM persons p
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id AND pcs.is_indexable
         WHERE $5::text IS NOT NULL AND $5::text <> 'Unknown'
           AND p.nationality = $5::text
           AND p.gender = $6::text
           AND p.id <> $1::uuid
         ORDER BY pcs.total_matches DESC, p.slug ASC
         LIMIT 6
       ),
       combined AS (
         SELECT * FROM shared_school
         UNION ALL SELECT * FROM shared_club
         UNION ALL SELECT * FROM shared_u19
         UNION ALL SELECT * FROM shared_franchise
         UNION ALL SELECT * FROM same_nation
       ),
       deduped AS (
         SELECT DISTINCT ON (id) id, slug, full_name, nationality, role, reason, prio, weight
         FROM combined
         ORDER BY id, prio ASC, weight DESC
       )
       SELECT slug, full_name, nationality, role, reason
       FROM deduped
       ORDER BY prio ASC, weight DESC, slug ASC
       LIMIT $4`,
      [target.id, target.origin_school_id, target.origin_club_id, limit, target.nationality, target.gender],
    );

    return rows.map((r) => ({
      slug: String(r.slug),
      fullName: String(r.full_name),
      nationality: String(r.nationality ?? 'Unknown'),
      role: (r.role ?? 'unknown') as RelatedPlayerLink['role'],
      connectionReason: String(r.reason),
    }));
  }

  async getLeaderboard(options: LeaderboardOptions = {}): Promise<LeaderboardEntry[]> {
    if (
      anyContainsNullByte(
        options.format,
        options.metric,
        options.gender,
        options.era,
        options.nation,
      )
    ) {
      return [];
    }
    const format = options.format ?? 'all';
    const metric = options.metric ?? 'runs';
    const gender = options.gender ?? 'all';
    const era = options.era ?? 'all';
    const nation = (options.nation ?? '').trim();
    const limit = Math.min(Math.max(options.limit ?? 50, 10), 200);
    const compSlugFilter = LEADERBOARD_COMP_MAP[format];
    const resolvedNation = nation ? await this.resolvePostgresNationFilter(nation) : null;

    const orderBy =
      metric === 'batting_avg'
        ? 'batting_avg DESC, total_runs DESC, total_matches DESC'
        : metric === 'bowling_avg'
          ? 'bowling_avg ASC, total_wickets DESC, total_matches DESC'
          : metric === 'hundreds'
            ? 'total_hundreds DESC, total_runs DESC, total_matches DESC'
            : metric === 'fifties'
              ? 'total_fifties DESC, total_runs DESC, total_matches DESC'
              : metric === 'five_wickets'
                ? 'total_five_wickets DESC, total_wickets DESC, total_matches DESC'
                : metric === 'wickets'
                  ? 'total_wickets DESC, total_matches DESC'
                  : metric === 'matches'
                    ? 'total_matches DESC, total_runs DESC'
                    : metric === 'dismissals'
                      ? 'total_dismissals DESC, total_matches DESC'
                      : 'total_runs DESC, total_matches DESC';

    // Fast path using precomputed mv_player_format_career when era='all' and format is one of the 7 exact CricketFormats
    if (era === 'all' && !compSlugFilter && EXACT_CRICKET_FORMATS.has(format)) {
      const where: string[] = ['pcs.is_indexable = TRUE', 'pfc.format = $1'];
      const params: unknown[] = [format];

      if (gender !== 'all') {
        params.push(gender);
        where.push(`pcs.gender = $${params.length}`);
      }
      if (resolvedNation) {
        params.push(resolvedNation.code);
        const upperIdx = params.length;
        params.push(resolvedNation.name);
        const rawIdx = params.length;
        where.push(
          `($${upperIdx} = ANY(pcs.national_team_codes) OR LOWER(pcs.nationality) = LOWER($${rawIdx}))`,
        );
      }

      if (metric === 'batting_avg') {
        where.push('pfc.innings_batted >= 10 AND pfc.runs >= 200 AND pfc.batting_avg IS NOT NULL');
      } else if (metric === 'bowling_avg') {
        where.push('pfc.wickets >= 10 AND pfc.bowling_avg IS NOT NULL AND pfc.bowling_avg > 0');
      } else if (metric === 'hundreds') {
        where.push('pfc.hundreds > 0');
      } else if (metric === 'fifties') {
        where.push('pfc.fifties > 0');
      } else if (metric === 'five_wickets') {
        where.push('pfc.five_wickets > 0');
      } else if (metric === 'runs') {
        where.push('pfc.runs > 0');
      } else if (metric === 'wickets') {
        where.push('pfc.wickets > 0');
      } else if (metric === 'matches') {
        where.push('pfc.matches > 0');
      } else if (metric === 'dismissals') {
        where.push('(pfc.catches + pfc.stumpings) > 0');
      }

      params.push(limit);
      const { rows } = await this.pool.query(
        `SELECT
           pcs.slug,
           pcs.full_name,
           pcs.nationality,
           pcs.national_team_codes,
           pcs.gender,
           pcs.role,
           pcs.distinct_t20_leagues,
           pcs.evidence_tier,
           pfc.matches AS total_matches,
           pfc.innings_batted AS total_innings,
           pfc.runs AS total_runs,
           pfc.batting_avg,
           pfc.strike_rate,
           pfc.hundreds AS total_hundreds,
           pfc.fifties AS total_fifties,
           pfc.wickets AS total_wickets,
           pfc.bowling_avg,
           pfc.economy,
           pfc.five_wickets AS total_five_wickets,
           (pfc.catches + pfc.stumpings) AS total_dismissals,
           pfc.first_year,
           pfc.last_year
         FROM mv_player_format_career pfc
         JOIN mv_player_career_summary pcs ON pcs.person_id = pfc.person_id
         WHERE ${where.join(' AND ')}
         ORDER BY ${orderBy}, pcs.full_name ASC
         LIMIT $${params.length}`,
        params,
      );

      return rows.map((r, idx) => this.mapLeaderboardRow(r, idx + 1));
    }

    // Dynamic aggregation path for format='all', league slugs (ipl/wpl/bbl/county/shield), or era filters
    const where: string[] = ['pcs.is_indexable = TRUE'];
    const params: unknown[] = [];

    if (gender !== 'all') {
      params.push(gender);
      where.push(`p.gender = $${params.length}`);
    }
    if (resolvedNation) {
      params.push(resolvedNation.code);
      const upperIdx = params.length;
      params.push(resolvedNation.name);
      const rawIdx = params.length;
      where.push(
        `($${upperIdx} = ANY(p.national_team_codes) OR LOWER(p.nationality) = LOWER($${rawIdx}))`,
      );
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
      where.push('ps.season_start_year BETWEEN 1801 AND 1999');
    }

    const postFilter =
      metric === 'batting_avg'
        ? 'WHERE total_innings >= 10 AND total_runs >= 200 AND batting_avg IS NOT NULL'
        : metric === 'bowling_avg'
          ? 'WHERE total_wickets >= 10 AND bowling_avg IS NOT NULL AND bowling_avg > 0'
          : metric === 'hundreds'
            ? 'WHERE total_hundreds > 0'
            : metric === 'fifties'
              ? 'WHERE total_fifties > 0'
              : metric === 'five_wickets'
                ? 'WHERE total_five_wickets > 0'
                : metric === 'runs'
                  ? 'WHERE total_runs > 0'
                  : metric === 'wickets'
                    ? 'WHERE total_wickets > 0'
                    : metric === 'matches'
                      ? 'WHERE total_matches > 0'
                      : metric === 'dismissals'
                        ? 'WHERE total_dismissals > 0'
                        : '';

    params.push(limit);
    const { rows } = await this.pool.query(
      `WITH base AS (
         SELECT
           p.slug,
           p.full_name,
           p.nationality,
           p.national_team_codes,
           p.gender,
           p.role,
           pcs.distinct_t20_leagues,
           pcs.evidence_tier,
           SUM(ps.matches)::int AS total_matches,
           SUM(COALESCE(ps.innings_batted, 0))::int AS total_innings,
           SUM(COALESCE(ps.runs, 0))::int AS total_runs,
           SUM(COALESCE(ps.hundreds, 0))::int AS total_hundreds,
           SUM(COALESCE(ps.fifties, 0))::int AS total_fifties,
           SUM(COALESCE(ps.wickets, 0))::int AS total_wickets,
           SUM(COALESCE(ps.five_wickets, 0))::int AS total_five_wickets,
           SUM(COALESCE(ps.catches, 0) + COALESCE(ps.stumpings, 0))::int AS total_dismissals,
           MIN(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::int AS first_year,
           MAX(ps.season_start_year) FILTER (WHERE ps.season_start_year > 1800)::int AS last_year,
           SUM(CASE
             WHEN (ps.advanced_stats ? 'not_outs' AND (ps.advanced_stats->>'not_outs') ~ '^[0-9]+$' AND ps.innings_batted IS NOT NULL)
               OR (ps.batting_avg IS NOT NULL AND ps.batting_avg > 0)
             THEN COALESCE(ps.runs, 0) ELSE 0 END)::numeric AS bavg_runs,
           SUM(CASE
             WHEN ps.advanced_stats ? 'not_outs' AND (ps.advanced_stats->>'not_outs') ~ '^[0-9]+$' AND ps.innings_batted IS NOT NULL
               THEN GREATEST(ps.innings_batted - (ps.advanced_stats->>'not_outs')::int, 0)::numeric
             WHEN ps.batting_avg IS NOT NULL AND ps.batting_avg > 0 AND ps.runs IS NOT NULL
               THEN ps.runs::numeric / ps.batting_avg
             ELSE 0 END) AS bavg_outs,
           SUM(CASE
             WHEN (ps.advanced_stats ? 'balls_faced' AND (ps.advanced_stats->>'balls_faced') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_faced')::int > 0)
               OR (ps.strike_rate IS NOT NULL AND ps.strike_rate > 0 AND ps.runs IS NOT NULL)
             THEN COALESCE(ps.runs, 0) ELSE 0 END)::numeric AS sr_runs,
           SUM(CASE
             WHEN ps.advanced_stats ? 'balls_faced' AND (ps.advanced_stats->>'balls_faced') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_faced')::int > 0
               THEN (ps.advanced_stats->>'balls_faced')::numeric
             WHEN ps.strike_rate IS NOT NULL AND ps.strike_rate > 0 AND ps.runs IS NOT NULL
               THEN ps.runs::numeric * 100.0 / ps.strike_rate
             ELSE 0 END) AS sr_balls,
           SUM(CASE
             WHEN ps.advanced_stats ? 'runs_conceded' AND (ps.advanced_stats->>'runs_conceded') ~ '^[0-9]+$'
               THEN (ps.advanced_stats->>'runs_conceded')::numeric
             WHEN ps.bowling_avg IS NOT NULL AND ps.wickets IS NOT NULL AND ps.wickets > 0
               THEN ps.bowling_avg * ps.wickets
             WHEN ps.economy IS NOT NULL AND ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0
               THEN ps.economy * ((FLOOR(ps.overs_bowled) * 6 + ROUND((ps.overs_bowled - FLOOR(ps.overs_bowled)) * 10)) / 6.0)
             ELSE 0 END) AS bowl_runs,
           SUM(CASE
             WHEN (ps.advanced_stats ? 'runs_conceded' AND (ps.advanced_stats->>'runs_conceded') ~ '^[0-9]+$')
               OR (ps.bowling_avg IS NOT NULL AND ps.wickets IS NOT NULL AND ps.wickets > 0)
               OR (ps.economy IS NOT NULL AND ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0)
             THEN COALESCE(ps.wickets, 0) ELSE 0 END)::numeric AS bowl_wkts,
           SUM(CASE
             WHEN ps.advanced_stats ? 'balls_bowled' AND (ps.advanced_stats->>'balls_bowled') ~ '^[0-9]+$' AND (ps.advanced_stats->>'balls_bowled')::bigint > 0
               THEN (ps.advanced_stats->>'balls_bowled')::numeric
             WHEN ps.overs_bowled IS NOT NULL AND ps.overs_bowled > 0
               THEN (FLOOR(ps.overs_bowled) * 6 + ROUND((ps.overs_bowled - FLOOR(ps.overs_bowled)) * 10))::numeric
             ELSE 0 END) AS econ_balls
         FROM player_seasons ps
         JOIN competitions c ON c.id = ps.competition_id
         JOIN persons p ON p.id = ps.person_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         WHERE ${where.join(' AND ')}
         GROUP BY p.id, p.slug, p.full_name, p.nationality, p.national_team_codes, p.gender, p.role,
                  pcs.distinct_t20_leagues, pcs.evidence_tier
       ),
       computed AS (
         SELECT
           *,
           CASE WHEN bavg_outs > 0 THEN ROUND(bavg_runs / bavg_outs, 2) ELSE NULL END AS batting_avg,
           CASE WHEN sr_balls > 0 THEN ROUND(sr_runs * 100.0 / sr_balls, 2) ELSE NULL END AS strike_rate,
           CASE WHEN bowl_wkts > 0 THEN ROUND(bowl_runs / bowl_wkts, 2) ELSE NULL END AS bowling_avg,
           CASE WHEN econ_balls > 0 THEN ROUND(bowl_runs * 6.0 / econ_balls, 2) ELSE NULL END AS economy
         FROM base
       )
       SELECT * FROM computed
       ${postFilter}
       ORDER BY ${orderBy}, full_name ASC
       LIMIT $${params.length}`,
      params,
    );

    return rows.map((r, idx) => this.mapLeaderboardRow(r, idx + 1));
  }

  private mapLeaderboardRow(r: Record<string, any>, rank: number): LeaderboardEntry {
    return {
      rank,
      slug: String(r.slug),
      fullName: String(r.full_name),
      nationality: String(r.nationality ?? 'Unknown'),
      nationalTeamCodes: Array.isArray(r.national_team_codes) ? (r.national_team_codes as string[]) : [],
      gender: (r.gender === 'women' ? 'women' : 'men') as Gender,
      role: (r.role ?? 'unknown') as LeaderboardEntry['role'],
      matches: Number(r.total_matches ?? 0),
      inningsBatted: Number(r.total_innings ?? 0),
      runs: Number(r.total_runs ?? 0),
      battingAvg: r.batting_avg !== null && r.batting_avg !== undefined ? Number(r.batting_avg) : undefined,
      strikeRate: r.strike_rate !== null && r.strike_rate !== undefined ? Number(r.strike_rate) : undefined,
      hundreds: Number(r.total_hundreds ?? 0),
      fifties: Number(r.total_fifties ?? 0),
      wickets: Number(r.total_wickets ?? 0),
      bowlingAvg: r.bowling_avg !== null && r.bowling_avg !== undefined ? Number(r.bowling_avg) : undefined,
      economy: r.economy !== null && r.economy !== undefined ? Number(r.economy) : undefined,
      fiveWickets: Number(r.total_five_wickets ?? 0),
      dismissals: Number(r.total_dismissals ?? 0),
      firstYear: r.first_year !== null && r.first_year !== undefined ? Number(r.first_year) : undefined,
      lastYear: r.last_year !== null && r.last_year !== undefined ? Number(r.last_year) : undefined,
      distinctLeagues: Number(r.distinct_t20_leagues ?? 0),
      evidenceTier: (r.evidence_tier ?? 'C') as EvidenceTier,
    };
  }

  async listCities(options: CityFilterOptions = {}) {
    const countryFilter = (options.country ?? '').trim();
    const q = (options.q ?? '').trim();
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    if (anyContainsNullByte(options.country, options.q)) {
      return { cities: emptyPaginatedResult<CityDirectoryEntry>(pageSize), countries: [] };
    }

    const where: string[] = [
      'pcs.is_indexable = TRUE',
      'pcs.birth_city_slug IS NOT NULL',
      `pcs.birth_city_slug <> ''`,
    ];
    const params: unknown[] = [];

    if (countryFilter) {
      params.push(countryFilter);
      where.push(`LOWER(pcs.nationality) = LOWER($${params.length})`);
    }
    if (q) {
      params.push(`%${escapeLikePattern(q)}%`);
      const idx = params.length;
      const slugQ = slugifySegment(q);
      if (!hasSearchSyntaxMetachars(q) && slugQ.length >= 2) {
        params.push(`%${escapeLikePattern(slugQ)}%`);
        const slugIdx = params.length;
        where.push(
          `(pcs.birth_city ILIKE $${idx} ESCAPE '\\' OR pcs.birth_city_slug ILIKE $${slugIdx} ESCAPE '\\' OR pcs.nationality ILIKE $${idx} ESCAPE '\\')`,
        );
      } else {
        where.push(`(pcs.birth_city ILIKE $${idx} ESCAPE '\\' OR pcs.nationality ILIKE $${idx} ESCAPE '\\')`);
      }
    }

    const whereSql = where.join(' AND ');

    const [countryRes, countRes] = await Promise.all([
      this.pool.query(
        `SELECT DISTINCT nationality AS country
         FROM mv_player_career_summary
         WHERE is_indexable = TRUE AND birth_city_slug IS NOT NULL AND birth_city_slug <> ''
           AND nationality IS NOT NULL AND nationality <> 'Unknown'
         ORDER BY nationality ASC`,
      ),
      this.pool.query(
        `SELECT COUNT(DISTINCT pcs.birth_city_slug)::int AS cnt
         FROM mv_player_career_summary pcs
         WHERE ${whereSql}`,
        params,
      ),
    ]);

    const countries = countryRes.rows.map((r) => String(r.country));
    const total = Number(countRes.rows[0]?.cnt ?? 0);
    if (total === 0) {
      return { cities: emptyPaginatedResult<CityDirectoryEntry>(pageSize), countries };
    }

    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    if (normalizedPage > totalPages) {
      return {
        cities: buildPaginatedResult<CityDirectoryEntry>([], total, normalizedPage, pageSize),
        countries,
      };
    }
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...params, pageSize, offset];
    const { rows } = await this.pool.query(
      `SELECT
         pcs.birth_city_slug AS slug,
         MODE() WITHIN GROUP (ORDER BY TRIM(pcs.birth_city)) AS city,
         MODE() WITHIN GROUP (ORDER BY pcs.nationality) AS country,
         MODE() WITHIN GROUP (ORDER BY p.birth_region) FILTER (WHERE p.birth_region IS NOT NULL) AS region,
         COUNT(*)::int AS total_players,
         COUNT(*) FILTER (WHERE pcs.gender = 'women')::int AS women_players,
         COUNT(*) FILTER (WHERE pcs.test_matches > 0)::int AS test_players,
         COUNT(*) FILTER (WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0)::int AS intl_players,
         COUNT(*) FILTER (WHERE pcs.franchise_t20_matches > 0)::int AS franchise_players,
         (ARRAY_AGG(pcs.slug ORDER BY pcs.total_matches DESC, pcs.slug ASC))[1:4] AS top_slugs,
         (ARRAY_AGG(pcs.full_name ORDER BY pcs.total_matches DESC, pcs.slug ASC))[1:4] AS top_names
       FROM mv_player_career_summary pcs
       JOIN persons p ON p.id = pcs.person_id
       WHERE ${whereSql}
       GROUP BY pcs.birth_city_slug
       ORDER BY total_players DESC, test_players DESC, slug ASC
       LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
      listParams,
    );

    const items: CityDirectoryEntry[] = rows.map((r) => {
      const slugs: string[] = Array.isArray(r.top_slugs) ? r.top_slugs : [];
      const names: string[] = Array.isArray(r.top_names) ? r.top_names : [];
      return {
        slug: String(r.slug),
        city: String(r.city),
        country: String(r.country ?? 'Global'),
        region: r.region ? String(r.region) : undefined,
        totalPlayers: Number(r.total_players ?? 0),
        womenPlayers: Number(r.women_players ?? 0),
        testPlayers: Number(r.test_players ?? 0),
        internationalPlayers: Number(r.intl_players ?? 0),
        franchisePlayers: Number(r.franchise_players ?? 0),
        notablePlayers: slugs.map((s, idx) => ({ slug: String(s), fullName: String(names[idx] ?? s) })),
      };
    });

    return {
      cities: buildPaginatedResult(items, total, normalizedPage, pageSize),
      countries,
    };
  }

  async getCityBySlug(slug: string, options?: PaginationOptions): Promise<CityDetail | null> {
    if (containsControlChars(slug)) return null;
    const normalizedSlug = slugifySegment(slug);
    if (!normalizedSlug) return null;

    const pageSize = clampPageSize(options?.pageSize, 50, 10, 200);
    const reqPage = options?.page ?? 1;

    const [aggRes, teamRes] = await Promise.all([
      this.pool.query(
        `SELECT
           pcs.birth_city_slug AS slug,
           MODE() WITHIN GROUP (ORDER BY TRIM(pcs.birth_city)) AS city,
           MODE() WITHIN GROUP (ORDER BY pcs.nationality) AS country,
           MODE() WITHIN GROUP (ORDER BY p.birth_region) FILTER (WHERE p.birth_region IS NOT NULL) AS region,
           COUNT(*)::int AS total_players,
           COUNT(*) FILTER (WHERE pcs.gender = 'women')::int AS women_players,
           COUNT(*) FILTER (WHERE pcs.test_matches > 0)::int AS test_players,
           COUNT(*) FILTER (WHERE pcs.test_matches > 0 OR pcs.odi_matches > 0 OR pcs.t20i_matches > 0)::int AS intl_players,
           COUNT(*) FILTER (WHERE pcs.franchise_t20_matches > 0)::int AS franchise_players,
           (ARRAY_AGG(pcs.slug ORDER BY pcs.total_matches DESC, pcs.slug ASC))[1:4] AS top_slugs,
           (ARRAY_AGG(pcs.full_name ORDER BY pcs.total_matches DESC, pcs.slug ASC))[1:4] AS top_names
         FROM mv_player_career_summary pcs
         JOIN persons p ON p.id = pcs.person_id
         WHERE pcs.is_indexable = TRUE AND pcs.birth_city_slug = $1
         GROUP BY pcs.birth_city_slug`,
        [normalizedSlug],
      ),
      this.pool.query(
        `SELECT DISTINCT t.*
         FROM teams t
         JOIN persons p ON (p.origin_school_id = t.id OR p.origin_club_id = t.id)
         WHERE p.birth_city IS NOT NULL AND cricket_slugify(p.birth_city) = $1
         ORDER BY t.name ASC
         LIMIT 20`,
        [normalizedSlug],
      ),
    ]);

    if (aggRes.rows.length === 0) return null;
    const agg = aggRes.rows[0];
    const total = Number(agg.total_players ?? 0);
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    const normalizedPage = normalizePage(reqPage);
    const isOutOfRange = normalizedPage > totalPages;
    const offset = (normalizedPage - 1) * pageSize;

    const { rows: playerRows } =
      total > 0 && !isOutOfRange
        ? await this.pool.query(
            `SELECT pcs.*
             FROM mv_player_career_summary pcs
             WHERE pcs.is_indexable = TRUE AND pcs.birth_city_slug = $1
             ORDER BY pcs.total_matches DESC, pcs.slug ASC
             LIMIT $2 OFFSET $3`,
            [normalizedSlug, pageSize, offset],
          )
        : { rows: [] };

    const slugs: string[] = Array.isArray(agg.top_slugs) ? agg.top_slugs : [];
    const names: string[] = Array.isArray(agg.top_names) ? agg.top_names : [];

    const entry: CityDirectoryEntry = {
      slug: normalizedSlug,
      city: String(agg.city),
      country: String(agg.country ?? 'Global'),
      region: agg.region ? String(agg.region) : undefined,
      totalPlayers: total,
      womenPlayers: Number(agg.women_players ?? 0),
      testPlayers: Number(agg.test_players ?? 0),
      internationalPlayers: Number(agg.intl_players ?? 0),
      franchisePlayers: Number(agg.franchise_players ?? 0),
      notablePlayers: slugs.map((s, idx) => ({ slug: String(s), fullName: String(names[idx] ?? s) })),
    };

    return {
      entry,
      players: buildPaginatedResult(
        playerRows.map((r) => this.mapSummaryRow(r)),
        total,
        normalizedPage,
        pageSize,
      ),
      localSchoolsAndClubs: teamRes.rows.map((t) => this.mapTeamRow(t)),
    };
  }

  async getCompetitionSeason(compSlug: string, seasonSlug: string): Promise<CompetitionSeasonScorecard | null> {
    if (containsNullByte(compSlug) || containsNullByte(seasonSlug)) return null;
    const compData = await this.getCompetitionBySlug(compSlug, { page: 1, pageSize: 10 });
    if (!compData) return null;

    const { competition } = compData;
    const sortedSeasons = [...competition.seasons].sort((a, b) => b.seasonStartYear - a.seasonStartYear);
    const allSeasonLinks = sortedSeasons.map((s) => ({
      seasonLabel: s.seasonLabel,
      seasonSlug: slugifySegment(s.seasonLabel),
    }));
    const idx = allSeasonLinks.findIndex((s) => s.seasonSlug === seasonSlug);
    if (idx === -1) return null;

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
       LIMIT 25000`,
      [compSlug, season.seasonLabel],
    );

    const allPlayers: SeasonPlayerStat[] = rows.map((r) => ({
      slug: String(r.slug),
      fullName: String(r.full_name),
      nationality: String(r.nationality ?? 'Unknown'),
      teamSlug: String(r.team_slug),
      teamName: String(r.team_name),
      role: (r.role ?? 'unknown') as SeasonPlayerStat['role'],
      matches: Number(r.matches ?? 0),
      runs: Number(r.runs ?? 0),
      wickets: Number(r.wickets ?? 0),
      dismissals: Number(r.dismissals ?? 0),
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
  }

  async getTeamSeasonBreakdown(teamSlug: string): Promise<TeamSeasonBreakdown> {
    if (containsNullByte(teamSlug)) return { seasons: [], honors: [] };
    const { rows: teamRows } = await this.pool.query(
      `SELECT id, name FROM teams WHERE slug = $1 LIMIT 1`,
      [teamSlug],
    );
    if (teamRows.length === 0) return { seasons: [], honors: [] };
    const team = teamRows[0];

    const [stintRes, honorRes] = await Promise.all([
      this.pool.query(
        `SELECT
           ps.season_label, ps.season_start_year, ps.format,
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
         GROUP BY ps.season_label, ps.season_start_year, ps.format, c.slug, c.name, c.short_name,
                  p.slug, p.full_name, p.nationality, p.role
         ORDER BY ps.season_start_year DESC, c.name ASC, matches DESC, runs DESC
         LIMIT 25000`,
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
        format: r.format as CricketFormat,
        players: [],
      };
      existing.players.push({
        slug: String(r.player_slug),
        fullName: String(r.full_name),
        nationality: String(r.nationality ?? 'Unknown'),
        teamSlug,
        teamName: String(team.name),
        role: (r.role ?? 'unknown') as SeasonPlayerStat['role'],
        matches: Number(r.matches ?? 0),
        runs: Number(r.runs ?? 0),
        wickets: Number(r.wickets ?? 0),
        dismissals: Number(r.dismissals ?? 0),
      });
      seasonMap.set(key, existing);
    }

    const honors: TeamHonorEntry[] = honorRes.rows.map((h) => ({
      title: String(h.title),
      year: h.year !== null && h.year !== undefined ? Number(h.year) : undefined,
      honorType: String(h.honor_type) as TeamHonorEntry['honorType'],
      recipientsCount: Number(h.recipients_count ?? 0),
    }));

    return {
      seasons: Array.from(seasonMap.values()),
      honors,
    };
  }

  async listArchetypes(): Promise<ArchetypeSummary[]> {
    const countSelects = ARCHETYPE_DEFINITIONS.map(
      (d, i) =>
        `COUNT(*) FILTER (WHERE ${d.pgWhere})::int AS c_${i}, COUNT(*) FILTER (WHERE (${d.pgWhere}) AND pcs.gender = 'women')::int AS w_${i}`,
    ).join(',\n         ');

    const topUnions = ARCHETYPE_DEFINITIONS.map(
      (d) => `(
         SELECT '${d.slug}'::text AS arch_slug, pcs.slug, pcs.full_name,
                ROW_NUMBER() OVER (ORDER BY pcs.total_matches DESC, pcs.slug ASC) AS rn
         FROM mv_player_career_summary pcs
         WHERE pcs.is_indexable = TRUE AND (${d.pgWhere})
         ORDER BY pcs.total_matches DESC, pcs.slug ASC
         LIMIT 4
       )`,
    ).join('\n       UNION ALL\n       ');

    const [cntRes, topRes] = await Promise.all([
      this.pool.query(
        `SELECT ${countSelects}
         FROM mv_player_career_summary pcs
         WHERE pcs.is_indexable = TRUE`,
      ),
      this.pool.query(
        `SELECT arch_slug, slug, full_name FROM (${topUnions}) sub ORDER BY arch_slug, rn`,
      ),
    ]);

    const cRow = cntRes.rows[0] ?? {};
    const topBySlug = new Map<string, Array<{ slug: string; fullName: string }>>();
    for (const r of topRes.rows) {
      const k = String(r.arch_slug);
      const list = topBySlug.get(k) ?? [];
      list.push({ slug: String(r.slug), fullName: String(r.full_name) });
      topBySlug.set(k, list);
    }

    return ARCHETYPE_DEFINITIONS.map((def, i) => ({
      slug: def.slug,
      name: def.name,
      category: def.category,
      description: def.description,
      filterRule: def.filterRule,
      playerCount: Number(cRow[`c_${i}`] ?? 0),
      womenCount: Number(cRow[`w_${i}`] ?? 0),
      topExamples: topBySlug.get(def.slug) ?? [],
    }));
  }

  async getArchetypeBySlug(slug: string, options: ArchetypeFilterOptions = {}): Promise<ArchetypeDetail | null> {
    if (containsNullByte(slug)) return null;
    const def = ARCHETYPE_DEFINITIONS.find((d) => d.slug === slug);
    if (!def) return null;

    const gender = options.gender ?? 'all';
    const pageSize = clampPageSize(options.pageSize, 50, 10, 200);
    const reqPage = options.page ?? 1;
    const hasNullFilter = containsNullByte(options.gender);

    const genderClause = !hasNullFilter && gender !== 'all' ? ' AND pcs.gender = $1' : '';
    const countParams = !hasNullFilter && gender !== 'all' ? [gender] : [];

    const [metaCntRes, filteredCntRes] = await Promise.all([
      this.pool.query(
        `SELECT COUNT(*)::int AS cnt, COUNT(*) FILTER (WHERE pcs.gender = 'women')::int AS women_cnt
         FROM mv_player_career_summary pcs
         WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})`,
      ),
      hasNullFilter
        ? Promise.resolve({ rows: [{ cnt: 0 }] })
        : gender === 'all'
          ? Promise.resolve(null)
          : this.pool.query(
              `SELECT COUNT(*)::int AS cnt
               FROM mv_player_career_summary pcs
               WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})${genderClause}`,
              countParams,
            ),
    ]);

    const allTotal = Number(metaCntRes.rows[0]?.cnt ?? 0);
    const womenCount = Number(metaCntRes.rows[0]?.women_cnt ?? 0);
    const filteredTotal = filteredCntRes ? Number(filteredCntRes.rows[0]?.cnt ?? 0) : allTotal;

    const totalPages = Math.max(1, Math.ceil(filteredTotal / pageSize));
    const normalizedPage = normalizePage(reqPage);
    const isOutOfRange = normalizedPage > totalPages;
    const offset = (normalizedPage - 1) * pageSize;

    const listParams = [...countParams, pageSize, offset];
    const canReuseItemsAsTop = gender === 'all' && normalizedPage === 1 && !hasNullFilter && !isOutOfRange;
    const [pageRes, topRes] = await Promise.all([
      filteredTotal > 0 && !isOutOfRange
        ? this.pool.query(
            `SELECT pcs.*
             FROM mv_player_career_summary pcs
             WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})${genderClause}
             ORDER BY pcs.total_matches DESC, pcs.slug ASC
             LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
            listParams,
          )
        : Promise.resolve({ rows: [] }),
      !canReuseItemsAsTop && allTotal > 0
        ? this.pool.query(
            `SELECT pcs.slug, pcs.full_name
             FROM mv_player_career_summary pcs
             WHERE pcs.is_indexable = TRUE AND (${def.pgWhere})
             ORDER BY pcs.total_matches DESC, pcs.slug ASC
             LIMIT 4`,
          )
        : Promise.resolve({ rows: [] }),
    ]);

    const items = pageRes.rows.map((r) => this.mapSummaryRow(r));
    const topExamples = canReuseItemsAsTop
      ? items.slice(0, 4).map((p) => ({ slug: p.slug, fullName: p.fullName }))
      : topRes.rows.map((r) => ({ slug: String(r.slug), fullName: String(r.full_name) }));
    return {
      archetype: {
        slug: def.slug,
        name: def.name,
        category: def.category,
        description: def.description,
        filterRule: def.filterRule,
        playerCount: allTotal,
        womenCount,
        topExamples,
      },
      players: buildPaginatedResult(items, filteredTotal, normalizedPage, pageSize),
    };
  }

  async typeaheadSearch(
    query: string,
    options: TypeaheadSearchOptions = {},
  ): Promise<TypeaheadItem[]> {
    if (containsNullByte(query) || containsNullByte(options.type)) return [];
    const q = query.trim();
    if (q.length < 2) return [];
    const type: SearchEntityType = options.type ?? 'all';
    const limit = Math.min(Math.max(Math.trunc(options.limit ?? 15), 1), 50);

    const escaped = escapeLikePattern(q);
    const like = `%${escaped}%`;
    const prefix = `${escaped}%`;
    const qLower = q.toLowerCase();
    const useFuzzy = shouldUseFuzzyNameMatch(q);
    const slugQ = slugifySegment(q);
    const hasSlugQ = !hasSearchSyntaxMetachars(q) && slugQ.length >= 2;
    const slugLike = hasSlugQ ? `%${escapeLikePattern(slugQ)}%` : '';

    const items: TypeaheadItem[] = [];

    const wantPlayer = type === 'all' || type === 'player';
    const wantComp = type === 'all' || type === 'competition';
    const wantTeam = type === 'all' || type === 'team';
    const wantSchool = type === 'all' || type === 'school';
    const wantCity = type === 'all' || type === 'city';
    const wantNation = type === 'all' || type === 'nation';

    const playerCap = type === 'player' ? limit : Math.min(6, limit);
    const compCap = type === 'competition' ? limit : 3;
    const teamCap = type === 'team' ? limit : type === 'school' ? limit : 4;
    const cityCap = type === 'city' ? limit : 2;
    const nationCap = type === 'nation' ? limit : 2;

    const [playerRes, compRes, teamRes, cityRes, nationDir] = await Promise.all([
      wantPlayer
        ? this.pool.query(
            `WITH matched_ids AS (
               SELECT id, BOOL_OR(is_direct) AS is_direct_match
               FROM (
                 SELECT p.id, (p.full_name ILIKE $1 ESCAPE '\\') AS is_direct
                 FROM persons p
                 WHERE p.full_name ILIKE $1 ESCAPE '\\'${useFuzzy ? ' OR p.full_name % $2' : ''}
                 UNION ALL
                 SELECT pa.person_id AS id, TRUE AS is_direct
                 FROM person_aliases pa
                 WHERE pa.alias_name ILIKE $1 ESCAPE '\\'
               ) raw_matches
               GROUP BY id
             )
             SELECT
               pcs.slug,
               pcs.full_name,
               pcs.nationality,
               pcs.gender,
               pcs.role,
               pcs.total_matches,
               GREATEST(
                 pcs.total_matches,
                 COALESCE((SELECT MAX(pct.matches) FROM player_career_totals pct WHERE pct.person_id = pcs.person_id), 0)
               ) AS effective_matches
             FROM matched_ids m
             JOIN mv_player_career_summary pcs ON pcs.person_id = m.id
             WHERE pcs.is_indexable = TRUE
             ORDER BY
               CASE
                 WHEN LOWER(pcs.full_name) = $2 THEN 0
                 WHEN m.is_direct_match THEN 1
                 ELSE 2
               END ASC,
               effective_matches DESC,
               (pcs.full_name ILIKE $3 ESCAPE '\\') DESC,
               pcs.slug ASC
             LIMIT $4`,
            [like, qLower, prefix, playerCap],
          )
        : Promise.resolve({ rows: [] }),
      wantComp
        ? this.pool.query(
            `SELECT slug, name, COALESCE(short_name, name) AS short_name, country
             FROM competitions
             WHERE name ILIKE $1 ESCAPE '\\' OR short_name ILIKE $1 ESCAPE '\\'
             ORDER BY tier_level ASC, name ASC
             LIMIT $2`,
            [like, compCap],
          )
        : Promise.resolve({ rows: [] }),
      wantTeam || wantSchool
        ? this.pool.query(
            `SELECT slug, name, team_type, country
             FROM teams
             WHERE (name ILIKE $1 ESCAPE '\\' OR COALESCE(short_name, '') ILIKE $1 ESCAPE '\\')
               ${
                 type === 'team'
                   ? `AND team_type NOT IN ('school','university','grade_club','academy')`
                   : type === 'school'
                     ? `AND team_type IN ('school','university','grade_club','academy')`
                     : ''
               }
             ORDER BY (name ILIKE $2 ESCAPE '\\') DESC, name ASC
             LIMIT $3`,
            [like, prefix, teamCap],
          )
        : Promise.resolve({ rows: [] }),
      wantCity
        ? hasSlugQ
          ? this.pool.query(
              `SELECT
                 birth_city_slug AS slug,
                 MODE() WITHIN GROUP (ORDER BY TRIM(birth_city)) AS city,
                 MODE() WITHIN GROUP (ORDER BY nationality) AS country,
                 COUNT(*)::int AS cnt
               FROM mv_player_career_summary
               WHERE is_indexable = TRUE
                 AND birth_city_slug IS NOT NULL
                 AND (birth_city ILIKE $1 ESCAPE '\\' OR birth_city_slug ILIKE $2 ESCAPE '\\')
               GROUP BY birth_city_slug
               ORDER BY (birth_city_slug = $3) DESC, cnt DESC, slug ASC
               LIMIT $4`,
              [like, slugLike, slugQ, cityCap],
            )
          : this.pool.query(
              `SELECT
                 birth_city_slug AS slug,
                 MODE() WITHIN GROUP (ORDER BY TRIM(birth_city)) AS city,
                 MODE() WITHIN GROUP (ORDER BY nationality) AS country,
                 COUNT(*)::int AS cnt
               FROM mv_player_career_summary
               WHERE is_indexable = TRUE
                 AND birth_city_slug IS NOT NULL
                 AND birth_city ILIKE $1 ESCAPE '\\'
               GROUP BY birth_city_slug
               ORDER BY cnt DESC, slug ASC
               LIMIT $2`,
              [like, cityCap],
            )
        : Promise.resolve({ rows: [] }),
      wantNation ? this.listNationDirectory() : Promise.resolve([]),
    ]);

    for (const p of playerRes.rows) {
      items.push({
        type: 'player',
        slug: String(p.slug),
        label: String(p.full_name),
        sublabel: `${p.nationality ?? 'Global'} · ${p.gender === 'women' ? 'Women’s' : 'Men’s'} · ${!p.role || p.role === 'unknown' ? 'cricketer' : String(p.role).replace('_', ' ')}`,
        href: `/players/${p.slug}`,
      });
    }
    for (const c of compRes.rows) {
      items.push({
        type: 'competition',
        slug: String(c.slug),
        label: String(c.name),
        sublabel: `${c.short_name} · ${c.country}`,
        href: `/competitions/${c.slug}`,
      });
    }
    for (const t of teamRes.rows) {
      const isClub = CLUB_TEAM_TYPES.has(String(t.team_type));
      items.push({
        type: isClub ? 'school' : 'team',
        slug: String(t.slug),
        label: String(t.name),
        sublabel: `${t.country} · ${String(t.team_type).replace('_', ' ')}`,
        href: isClub ? `/clubs/${t.slug}` : `/teams/${t.slug}`,
      });
    }
    for (const n of nationDir
      .filter((n) => n.name.toLowerCase().includes(qLower) || n.code.toLowerCase() === qLower)
      .slice(0, nationCap)) {
      items.push({
        type: 'nation',
        slug: n.code.toLowerCase(),
        label: `${n.name} (${n.code})`,
        sublabel: `${n.status === 'full_member' ? 'ICC Full Member' : 'ICC Associate'} · ${n.playerCount} players`,
        href: `/nations/${n.code.toLowerCase()}`,
      });
    }
    for (const ct of cityRes.rows) {
      const citySlug = String(ct.slug ?? '');
      if (citySlug) {
        items.push({
          type: 'city',
          slug: citySlug,
          label: String(ct.city),
          sublabel: `${ct.country ?? 'Global'} · ${ct.cnt} cricketers`,
          href: `/cities/${citySlug}`,
        });
      }
    }

    return items.slice(0, limit);
  }

  async fetchPlayersCsvBatch(
    cursor: PlayerCsvCursor | null,
    batchSize = 2000,
  ): Promise<PlayerCsvExportRow[]> {
    if (containsNullByte(cursor?.lastSlug)) return [];
    const extSelectSql = `
      SELECT
        person_id,
        (ARRAY_AGG(external_id ORDER BY created_at ASC, external_id ASC) FILTER (WHERE source_id = 'cricsheet'))[1] AS cricsheet_id,
        (ARRAY_AGG(external_id ORDER BY created_at ASC, external_id ASC) FILTER (WHERE source_id = 'wikidata'))[1] AS wikidata_id,
        (ARRAY_AGG(external_id ORDER BY created_at ASC, external_id ASC) FILTER (WHERE source_id = 'cricinfo_key'))[1] AS cricinfo_key,
        (ARRAY_AGG(external_id ORDER BY created_at ASC, external_id ASC) FILTER (WHERE source_id = 'cricbuzz_key'))[1] AS cricbuzz_key,
        (ARRAY_AGG(external_id ORDER BY created_at ASC, external_id ASC) FILTER (WHERE source_id = 'cricketarchive_key'))[1] AS cricketarchive_key
      FROM person_external_ids
      WHERE person_id = ANY(ARRAY(SELECT person_id FROM page))
      GROUP BY person_id`;
    const pageCteSql = cursor
      ? `WITH page AS MATERIALIZED (
           (SELECT * FROM mv_player_career_summary
            WHERE is_indexable = TRUE AND total_matches = $1::int AND slug > $2::text
            ORDER BY total_matches DESC, slug ASC
            LIMIT $3)
           UNION ALL
           (SELECT * FROM mv_player_career_summary
            WHERE is_indexable = TRUE AND total_matches < $1::int
            ORDER BY total_matches DESC, slug ASC
            LIMIT $3)
           ORDER BY total_matches DESC, slug ASC
           LIMIT $3
         )`
      : `WITH page AS MATERIALIZED (
           SELECT * FROM mv_player_career_summary
           WHERE is_indexable = TRUE
           ORDER BY total_matches DESC, slug ASC
           LIMIT $1
         )`;
    const { rows } = await this.pool.query(
      `${pageCteSql}
       SELECT
         pcs.*,
         TO_CHAR(p.birth_date, 'YYYY-MM-DD') AS birth_date_iso,
         p.birth_region,
         ext.cricsheet_id,
         ext.wikidata_id,
         ext.cricinfo_key,
         ext.cricbuzz_key,
         ext.cricketarchive_key
       FROM page pcs
       JOIN persons p ON p.id = pcs.person_id
       LEFT JOIN (${extSelectSql}) ext ON ext.person_id = pcs.person_id
       ORDER BY pcs.total_matches DESC, pcs.slug ASC`,
      cursor ? [cursor.lastTotalMatches, cursor.lastSlug, batchSize] : [batchSize],
    );

    return rows.map((r) => ({
      ...this.mapSummaryRow(r),
      birthDate: formatIsoDate(r.birth_date_iso),
      birthRegion: r.birth_region ? String(r.birth_region) : undefined,
      cricsheetId: r.cricsheet_id ? String(r.cricsheet_id) : undefined,
      wikidataId: r.wikidata_id ? String(r.wikidata_id) : undefined,
      cricinfoId: r.cricinfo_key ? String(r.cricinfo_key) : undefined,
      cricbuzzId: r.cricbuzz_key ? String(r.cricbuzz_key) : undefined,
      cricketArchiveId: r.cricketarchive_key ? String(r.cricketarchive_key) : undefined,
    }));
  }

  async getSitemapCounts(): Promise<SitemapCounts> {
    const { rows } = await this.pool.query(
      `SELECT
         (SELECT COUNT(*)::int FROM mv_player_career_summary WHERE is_indexable = TRUE) AS indexable_players,
         (SELECT COUNT(*)::int FROM teams) AS teams_and_clubs,
         (SELECT COUNT(DISTINCT birth_city_slug)::int FROM mv_player_career_summary
          WHERE is_indexable = TRUE AND birth_city_slug IS NOT NULL AND birth_city_slug <> '') AS cities`,
    );
    const r = rows[0] ?? {};
    return {
      indexablePlayers: Number(r.indexable_players ?? 0),
      teamsAndClubs: Number(r.teams_and_clubs ?? 0),
      cities: Number(r.cities ?? 0),
    };
  }

  async listTeamAndClubSitemapEntries(
    page: number,
    pageSize = SITEMAP_SHARD_SIZE,
  ): Promise<Array<{ slug: string; isClub: boolean }>> {
    const safeSize = Math.max(1, Math.trunc(pageSize));
    const offset = computeSafeSitemapOffset(page, safeSize);
    if (offset === null) return [];
    const { rows } = await this.pool.query(
      `SELECT slug, team_type FROM teams ORDER BY slug ASC LIMIT $1 OFFSET $2`,
      [safeSize, offset],
    );
    return rows.map((r) => ({
      slug: String(r.slug),
      isClub: CLUB_TEAM_TYPES.has(String(r.team_type)),
    }));
  }

  async listCitySlugs(page: number, pageSize = SITEMAP_SHARD_SIZE): Promise<string[]> {
    const safeSize = Math.max(1, Math.trunc(pageSize));
    const offset = computeSafeSitemapOffset(page, safeSize);
    if (offset === null) return [];
    const { rows } = await this.pool.query(
      `SELECT birth_city_slug
       FROM mv_player_career_summary
       WHERE is_indexable = TRUE AND birth_city_slug IS NOT NULL AND birth_city_slug <> ''
       GROUP BY birth_city_slug
       ORDER BY COUNT(*) DESC, birth_city_slug ASC
       LIMIT $1 OFFSET $2`,
      [safeSize, offset],
    );
    return rows.map((r) => String(r.birth_city_slug));
  }
}
