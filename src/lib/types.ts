export type CricketFormat =
  | 'test'
  | 'odi'
  | 't20i'
  | 'first_class'
  | 'list_a'
  | 'franchise_t20'
  | 'domestic_t20';

export type CoverageStatus =
  | 'planned'
  | 'roster_only'
  | 'matchday_sheets'
  | 'full_stats';

export type Gender = 'men' | 'women';

export type PlayerRole = 'batter' | 'bowler' | 'all_rounder' | 'wicketkeeper';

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
  | 'u19_world_cup'
  | 'icc_award'
  | 'wisden_five'
  | 'hall_of_fame';

export type NationStatus = 'full_member' | 'associate';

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
  sourceId: string;
  sourceUrl?: string;
}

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
  wikidataId?: string;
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
  franchiseT20Matches: number;
  franchiseT20Runs: number;
  franchiseT20Wickets: number;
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

export interface PathwayDefinition {
  slug: string;
  fromSlug: string;
  fromName: string;
  toSlug: string;
  toName: string;
  headline: string;
  description: string;
  avgYearsToStepUp: number;
  graduates: PlayerCareerSummary[];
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
  hostCountry: string;
  winner: string;
  players: PlayerRecord[];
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
  dataBackend: 'postgres' | 'pilot-seed';
  totalPlayers: number;
  indexablePlayers: number;
  totalCompetitions: number;
  totalTeams: number;
  totalNations: number;
  totalStints: number;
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

export interface PlayerFilterOptions {
  format?: 'all' | 'all_format' | 'test' | 'odi' | 't20i' | 'franchise_t20' | 'associate';
  gender?: 'all' | 'men' | 'women';
  page?: number;
  pageSize?: number;
}

export interface PaginatedPlayers {
  items: PlayerCareerSummary[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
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
  allFormatWomen: PlayerCareerSummary[];
  globetrotterWomen: PlayerCareerSummary[];
  womensCompetitions: CompetitionRecord[];
  womensU19Cohorts: U19CohortSummary[];
}
