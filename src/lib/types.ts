export type CricketFormat =
  | 'test'
  | 'odi'
  | 't20i'
  | 'first_class'
  | 'list_a'
  | 'franchise_t20'
  | 'domestic_t20';

export type ArchiveFormat = CricketFormat | 't20_all';

export type CoverageStatus =
  | 'planned'
  | 'roster_only'
  | 'matchday_sheets'
  | 'full_stats';

export type Gender = 'men' | 'women';

export type PlayerRole = 'batter' | 'bowler' | 'all_rounder' | 'wicketkeeper' | 'unknown';

export type EvidenceTier = 'A' | 'B' | 'C' | 'D';

export type TeamType =
  | 'national_team'
  | 'a_team'
  | 'u19_team'
  | 'franchise'
  | 'domestic_state'
  | 'county'
  | 'grade_club'
  | 'school'
  | 'university'
  | 'academy';

export type HonorType =
  | 'test_cap'
  | 'odi_cap'
  | 't20i_cap'
  | 'world_cup_winner'
  | 'ipl_title'
  | 'wpl_title'
  | 'franchise_title'
  | 'domestic_title'
  | 'u19_world_cup'
  | 'icc_award'
  | 'wisden_five'
  | 'hall_of_fame';

export type NationStatus = 'full_member' | 'associate';

export interface PaginatedResult<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
}

export interface PaginationOptions {
  page?: number;
  pageSize?: number;
}

export interface NationRecord {
  code: string;
  name: string;
  status: NationStatus;
  region: string;
  boardName: string;
  testStatusYear?: number;
  summary: string;
}

export interface CompetitionSeasonRecord {
  seasonLabel: string;
  seasonStartYear: number;
  coverageStatus: CoverageStatus;
  matchesTracked: number;
  playersTracked: number;
  sourceId: string;
  sourceUrl?: string;
}

export interface CompetitionRecord {
  id: string;
  slug: string;
  name: string;
  shortName: string;
  format: CricketFormat;
  gender: Gender;
  tierLevel: 1 | 2 | 3 | 4 | 5;
  country: string;
  governingBody: string;
  officialUrl?: string;
  description: string;
  seasons: CompetitionSeasonRecord[];
}

export interface TeamRecord {
  id: string;
  slug: string;
  name: string;
  shortName: string;
  teamType: TeamType;
  country: string;
  region?: string;
  boardBody?: string;
  foundedYear?: number;
  officialUrl?: string;
  summary: string;
}

export interface TeamAlumniStats {
  internationalGraduates: number;
  testGraduates: number;
  franchiseGraduates: number;
}

export interface PlayerSeasonDismissals {
  caught?: number;
  bowled?: number;
  lbw?: number;
  run_out?: number;
  stumped?: number;
  caught_and_bowled?: number;
  other?: number;
  [key: string]: number | undefined;
}

export interface PlayerSeasonAdvancedStats {
  balls_faced?: number;
  not_outs?: number;
  fours?: number;
  sixes?: number;
  ducks?: number;
  dot_balls_faced?: number;
  innings_bowled?: number;
  balls_bowled?: number;
  runs_conceded?: number;
  maidens?: number;
  wides?: number;
  noballs?: number;
  four_wickets?: number;
  ten_wickets?: number;
  best_bowling?: string | null;
  bowling_strike_rate?: number | null;
  run_outs?: number;
  player_of_match?: number;
  balls_per_over?: number;
  dismissals?: PlayerSeasonDismissals;
}

export type PlayerAdvancedStats = PlayerSeasonAdvancedStats;

export interface PlayerSeasonStint {
  competitionSlug: string;
  competitionName: string;
  competitionShortName: string;
  teamSlug: string;
  teamName: string;
  seasonLabel: string;
  seasonStartYear: number;
  format: CricketFormat;
  tierLevel: 1 | 2 | 3 | 4 | 5;
  coverageStatus: CoverageStatus;
  matches: number;
  inningsBatted?: number;
  runs?: number;
  highestScore?: string;
  battingAvg?: number;
  strikeRate?: number;
  fifties?: number;
  hundreds?: number;
  oversBowled?: number;
  wickets?: number;
  bowlingAvg?: number;
  economy?: number;
  fiveWickets?: number;
  catches?: number;
  stumpings?: number;
  advancedStats?: PlayerSeasonAdvancedStats;
  sourceId: string;
  sourceUrl?: string;
}

export type PlayerSeason = PlayerSeasonStint;

export interface PlayerHonorRecord {
  honorType: HonorType;
  title: string;
  year?: number;
  teamOrNation: string;
  capNumber?: number;
  sourceId: string;
}

export interface PlayerExternalIds {
  cricsheetId?: string;
  cricinfoId?: string;
  cricbuzzId?: string;
  cricketArchiveId?: string;
  wikidataId?: string;
  pulseId?: string;
  bcciId?: string;
  nvplayId?: string;
}

export interface PlayerRecord {
  id: string;
  slug: string;
  fullName: string;
  normalizedName: string;
  birthDate?: string;
  birthCity?: string;
  birthRegion?: string;
  nationality: string;
  nationalTeamCodes: string[];
  gender: Gender;
  role: PlayerRole;
  battingHand?: string;
  bowlingStyle?: string;
  isAllFormat: boolean;
  isAssociateBreakthrough?: boolean;
  u19WorldCupYears?: number[];
  originClubSlug?: string;
  originSchoolSlug?: string;
  externalIds: PlayerExternalIds;
  stints: PlayerSeasonStint[];
  honors: PlayerHonorRecord[];
  pathwaySummary: string;
}

export interface PlayerCareerSummary {
  slug: string;
  fullName: string;
  nationality: string;
  nationalTeamCodes: string[];
  gender: Gender;
  role: PlayerRole;
  totalStints: number;
  fullStatsStints: number;
  matchdayStints: number;
  formatsPlayed: CricketFormat[];
  highestTierReached: number;
  testMatches: number;
  testRuns: number;
  testWickets: number;
  odiMatches: number;
  odiRuns: number;
  odiWickets: number;
  t20iMatches: number;
  t20iRuns: number;
  t20iWickets: number;
  firstClassMatches: number;
  firstClassRuns: number;
  firstClassWickets: number;
  listAMatches: number;
  listARuns: number;
  listAWickets: number;
  franchiseT20Matches: number;
  franchiseT20Runs: number;
  franchiseT20Wickets: number;
  domesticT20Matches: number;
  domesticT20Runs: number;
  domesticT20Wickets: number;
  totalMatches: number;
  totalRuns: number;
  totalWickets: number;
  totalCatches: number;
  totalStumpings: number;
  careerFirstYear?: number;
  careerLastYear?: number;
  battingHand?: string;
  bowlingStyle?: string;
  birthCity?: string;
  birthCitySlug?: string;
  hasCareerArchive: boolean;
  distinctT20Leagues: number;
  distinctT20Countries: number;
  t20LeagueCodes: string[];
  evidenceTier: EvidenceTier;
  isIndexable: boolean;
  isAllFormat: boolean;
  isDualNational: boolean;
  isAssociateBreakthrough: boolean;
  originClubSlug?: string;
  originSchoolSlug?: string;
}

/** Per-format career row from mv_player_format_career (ball-by-ball player_seasons only). */
export interface PlayerFormatCareerRow {
  format: CricketFormat;
  matches: number;
  inningsBatted: number;
  runs: number;
  highestScore?: string;
  battingAvg?: number;
  strikeRate?: number;
  fifties: number;
  hundreds: number;
  oversBowled: number;
  wickets: number;
  bowlingAvg?: number;
  economy?: number;
  fiveWickets: number;
  catches: number;
  stumpings: number;
  firstYear?: number;
  lastYear?: number;
  fullStatsSeasons: number;
  totalSeasons: number;
}

/** Verified career-level archive row from player_career_totals — STRICTLY SEPARATE from player_seasons. */
export interface PlayerCareerArchiveRow {
  format: ArchiveFormat;
  matches: number;
  inningsBatted?: number;
  notOuts?: number;
  runs?: number;
  highestScore?: string;
  battingAvg?: number;
  strikeRate?: number;
  hundreds?: number;
  fifties?: number;
  ballsBowled?: number;
  oversBowled?: number;
  runsConceded?: number;
  wickets?: number;
  bowlingAvg?: number;
  economy?: number;
  bestBowling?: string;
  fiveWickets?: number;
  tenWickets?: number;
  catches?: number;
  stumpings?: number;
  sourceId: string;
  sourceUrl?: string;
  asOfDate?: string;
  coverageStatus: 'career_summary' | 'full_stats' | 'partial';
}

export interface PlayerProfileData {
  player: PlayerRecord;
  summary: PlayerCareerSummary;
  formatCareer: PlayerFormatCareerRow[];
  careerArchive: PlayerCareerArchiveRow[];
}

export interface PathwayDefinition {
  slug: string;
  fromSlug: string;
  fromName: string;
  toSlug: string;
  toName: string;
  headline: string;
  description: string;
  avgYearsToStepUp: number;
  totalGraduates: number;
  graduates: PlayerCareerSummary[];
}

export interface PathwayDetail {
  pathway: PathwayDefinition;
  graduatesPage: PaginatedResult<PlayerCareerSummary>;
}

export interface FeederRankingEntry {
  team: TeamRecord;
  totalAlumni: number;
  internationalGraduates: number;
  testGraduates: number;
  franchiseGraduates: number;
  notableAlumni: PlayerCareerSummary[];
}

export interface U19CohortSummary {
  year: number;
  gender: Gender;
  competitionSlug: string;
  competitionName: string;
  hostCountry: string;
  winner: string;
  totalPlayers: number;
  players: PlayerCareerSummary[];
  testDebuts: number;
  internationalDebuts: number;
  iplWplGraduates: number;
}

export interface SearchResults {
  query: string;
  players: PlayerCareerSummary[];
  competitions: CompetitionRecord[];
  teams: TeamRecord[];
  nations: NationRecord[];
}

export interface SiteStats {
  dataBackend: 'postgres' | 'seed';
  totalPlayers: number;
  indexablePlayers: number;
  totalCompetitions: number;
  totalCompetitionSeasons: number;
  totalTeams: number;
  totalNations: number;
  totalSchools: number;
  totalCities: number;
  totalU19Cohorts: number;
  totalStints: number;
  careerArchiveRows: number;
  careerArchivePlayers: number;
  totalHonors: number;
  allFormatCount: number;
  globetrotterCount: number;
  associateCount: number;
}

export interface GlossaryTerm {
  slug: string;
  term: string;
  category: 'Formats' | 'Pathways' | 'Franchise Economics' | 'Governance' | 'Data & Evidence';
  definition: string;
  pathwayRelevance: string;
}

export type PlayerSortOption = 'matches' | 'runs' | 'wickets' | 'name' | 'recent';

export interface PlayerFilterOptions extends PaginationOptions {
  format?:
    | 'all'
    | 'all_format'
    | 'test'
    | 'odi'
    | 't20i'
    | 'first_class'
    | 'list_a'
    | 'franchise_t20'
    | 'domestic_t20'
    | 'associate';
  gender?: 'all' | 'men' | 'women';
  role?: 'all' | PlayerRole;
  nation?: string;
  tier?: 'all' | 'A' | 'B' | 'C';
  q?: string;
  sort?: PlayerSortOption;
}

export type PaginatedPlayers = PaginatedResult<PlayerCareerSummary>;

export interface TeamFilterOptions extends PaginationOptions {
  allowedTypes?: TeamType[];
  type?: 'all' | TeamType;
  country?: string;
  q?: string;
}

export interface SchoolFilterOptions extends PaginationOptions {
  country?: string;
  type?: 'all' | 'school' | 'university';
  q?: string;
}

export interface CityFilterOptions extends PaginationOptions {
  country?: string;
  q?: string;
}

export interface HonorFilterOptions extends PaginationOptions {
  gender?: 'all' | 'men' | 'women';
  q?: string;
}

export interface NationDetailOptions extends PaginationOptions {
  gender?: 'all' | 'men' | 'women';
  format?: 'all' | CricketFormat;
}

export interface GlobetrotterFilterOptions extends PaginationOptions {
  minLeagues?: number;
  gender?: 'all' | 'men' | 'women';
}

export interface MultiFormatFilterOptions {
  gender?: 'all' | 'men' | 'women';
  page?: number;
  dnPage?: number;
  pageSize?: number;
}

export interface ArchetypeFilterOptions extends PaginationOptions {
  gender?: 'all' | 'men' | 'women';
}

export interface NationDirectoryEntry extends NationRecord {
  playerCount: number;
  womenCount: number;
  allFormatCount: number;
}

export interface HonorCategorySummary {
  honorType: HonorType;
  slug: string;
  label: string;
  description: string;
  count: number;
  uniquePlayers: number;
}

export interface HonorRecipientEntry {
  playerSlug: string;
  playerName: string;
  nationality: string;
  gender: Gender;
  title: string;
  year?: number;
  teamOrNation: string;
  capNumber?: number;
}

export interface SchoolDirectoryEntry {
  slug: string;
  name: string;
  teamType: 'school' | 'university';
  country: string;
  totalAlumni: number;
  internationalGraduates: number;
  testGraduates: number;
  franchiseGraduates: number;
  notableAlumni: Array<{ slug: string; fullName: string }>;
}

export interface RelatedPlayerLink {
  slug: string;
  fullName: string;
  nationality: string;
  role: PlayerRole;
  connectionReason: string;
}

export interface WomensCricketHubData {
  totalWomen: number;
  allFormatWomenTotal: number;
  globetrotterWomenTotal: number;
  allFormatWomen: PlayerCareerSummary[];
  globetrotterWomen: PlayerCareerSummary[];
  womensCompetitions: CompetitionRecord[];
  womensU19Cohorts: U19CohortSummary[];
}

export type LeaderboardFormat =
  | 'all'
  | 'test'
  | 'odi'
  | 't20i'
  | 'franchise_t20'
  | 'first_class'
  | 'list_a'
  | 'domestic_t20'
  | 'ipl'
  | 'wpl'
  | 'bbl'
  | 'county'
  | 'shield';

export type LeaderboardMetric =
  | 'runs'
  | 'wickets'
  | 'matches'
  | 'dismissals'
  | 'batting_avg'
  | 'bowling_avg'
  | 'hundreds'
  | 'fifties'
  | 'five_wickets';

export type LeaderboardEra = 'all' | '2020s' | '2010s' | '2000s' | 'pre2000';

export interface LeaderboardOptions {
  format?: LeaderboardFormat;
  metric?: LeaderboardMetric;
  gender?: 'all' | 'men' | 'women';
  era?: LeaderboardEra;
  nation?: string;
  limit?: number;
}

export interface LeaderboardEntry {
  rank: number;
  slug: string;
  fullName: string;
  nationality: string;
  nationalTeamCodes: string[];
  gender: Gender;
  role: PlayerRole;
  matches: number;
  inningsBatted: number;
  runs: number;
  battingAvg?: number;
  strikeRate?: number;
  hundreds: number;
  fifties: number;
  wickets: number;
  bowlingAvg?: number;
  economy?: number;
  fiveWickets: number;
  dismissals: number;
  firstYear?: number;
  lastYear?: number;
  distinctLeagues: number;
  evidenceTier: EvidenceTier;
}

export interface CityDirectoryEntry {
  slug: string;
  city: string;
  country: string;
  region?: string;
  totalPlayers: number;
  womenPlayers: number;
  testPlayers: number;
  internationalPlayers: number;
  franchisePlayers: number;
  notablePlayers: Array<{ slug: string; fullName: string }>;
}

export interface CityDetail {
  entry: CityDirectoryEntry;
  players: PaginatedResult<PlayerCareerSummary>;
  localSchoolsAndClubs: TeamRecord[];
}

export interface SeasonPlayerStat {
  slug: string;
  fullName: string;
  nationality: string;
  teamSlug: string;
  teamName: string;
  role: PlayerRole;
  matches: number;
  runs: number;
  wickets: number;
  dismissals: number;
}

export interface SeasonTeamEntry {
  teamSlug: string;
  teamName: string;
  playersCount: number;
  totalRuns: number;
  totalWickets: number;
}

export interface CompetitionSeasonScorecard {
  competition: CompetitionRecord;
  seasonLabel: string;
  seasonSlug: string;
  seasonStartYear: number;
  coverageStatus: CoverageStatus;
  matchesTracked: number;
  playersTracked: number;
  sourceId: string;
  prevSeasonSlug?: string;
  nextSeasonSlug?: string;
  allSeasonLinks: Array<{ seasonLabel: string; seasonSlug: string }>;
  teams: SeasonTeamEntry[];
  topBatters: SeasonPlayerStat[];
  topBowlers: SeasonPlayerStat[];
  allPlayers: SeasonPlayerStat[];
}

export interface TeamSeasonSquad {
  seasonLabel: string;
  seasonStartYear: number;
  competitionSlug: string;
  competitionName: string;
  competitionShortName: string;
  format?: CricketFormat;
  players: SeasonPlayerStat[];
}

export interface TeamHonorEntry {
  title: string;
  year?: number;
  honorType: HonorType;
  recipientsCount: number;
}

export interface TeamSeasonBreakdown {
  seasons: TeamSeasonSquad[];
  honors: TeamHonorEntry[];
}

export interface ArchetypeSummary {
  slug: string;
  name: string;
  category: 'Core Role' | 'Batting & Bowling Style' | 'Format DNA';
  description: string;
  filterRule: string;
  playerCount: number;
  womenCount: number;
  topExamples: Array<{ slug: string; fullName: string }>;
}

export interface ArchetypeDetail {
  archetype: ArchetypeSummary;
  players: PaginatedResult<PlayerCareerSummary>;
}

export interface SharedTeammateStint {
  teamSlug: string;
  teamName: string;
  competitionSlug: string;
  competitionShortName: string;
  seasonLabel: string;
}

export interface ComparisonInsights {
  sharedLeagues: Array<{ slug: string; name: string; shortName: string }>;
  sharedTeammateStints: SharedTeammateStint[];
  sameSchool?: { slug: string; name: string };
  sameOriginClub?: { slug: string; name: string };
  sharedU19Years: number[];
}

export type SearchEntityType =
  | 'all'
  | 'player'
  | 'competition'
  | 'team'
  | 'school'
  | 'nation'
  | 'city';

export interface TypeaheadSearchOptions {
  type?: SearchEntityType;
  limit?: number;
}

export interface TypeaheadItem {
  type: Exclude<SearchEntityType, 'all'>;
  slug: string;
  label: string;
  sublabel: string;
  href: string;
}

export interface PlayerCsvCursor {
  lastTotalMatches: number;
  lastSlug: string;
}

export interface PlayerCsvExportRow extends PlayerCareerSummary {
  birthDate?: string;
  birthRegion?: string;
  cricsheetId?: string;
  wikidataId?: string;
  cricinfoId?: string;
  cricbuzzId?: string;
  cricketArchiveId?: string;
}

export interface SitemapCounts {
  indexablePlayers: number;
  teamsAndClubs: number;
  cities: number;
}

export interface CompetitionCoverageBreakdown {
  fullStatsCount: number;
  matchdaySheetsCount: number;
  rosterOnlyCount: number;
  plannedCount: number;
  totalMatches: number;
  totalSeasons: number;
  firstYear?: number;
  lastYear?: number;
}

export interface CoverageLedgerSummary {
  full_stats: number;
  matchday_sheets: number;
  roster_only: number;
  planned: number;
  totalSeasons: number;
  totalMatches: number;
  fullStatsMatches: number;
  perCompetition: Map<string, CompetitionCoverageBreakdown>;
}
