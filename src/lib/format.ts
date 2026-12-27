import type {
  ArchiveFormat,
  CompetitionCoverageBreakdown,
  CompetitionRecord,
  CoverageLedgerSummary,
  CoverageStatus,
  CricketFormat,
  EvidenceTier,
  PlayerCareerArchiveRow,
  PlayerCareerSummary,
  PlayerRecord,
  PlayerRole,
  PlayerSeasonAdvancedStats,
  TeamType,
} from './types';

export const CANONICAL_FORMAT_ORDER: readonly CricketFormat[] = [
  'test',
  'odi',
  't20i',
  'first_class',
  'list_a',
  'franchise_t20',
  'domestic_t20',
] as const;

export const CANONICAL_ARCHIVE_FORMAT_ORDER: readonly ArchiveFormat[] = [
  'test',
  'odi',
  't20i',
  'first_class',
  'list_a',
  'franchise_t20',
  'domestic_t20',
  't20_all',
] as const;

export function formatFormatLabel(format: ArchiveFormat): string {
  const labels: Record<ArchiveFormat, string> = {
    test: 'Test',
    odi: 'ODI',
    t20i: 'T20I',
    first_class: 'First-Class',
    list_a: 'List A',
    franchise_t20: 'Franchise T20',
    domestic_t20: 'Domestic T20',
    t20_all: 'T20 (All)',
  };
  return labels[format] ?? format;
}

export function formatRoleLabel(role: PlayerRole): string {
  const labels: Record<PlayerRole, string> = {
    batter: 'Batter',
    bowler: 'Bowler',
    all_rounder: 'All-Rounder',
    wicketkeeper: 'Wicketkeeper',
    unknown: 'Unknown',
  };
  return labels[role] ?? role;
}

export function formatTeamTypeLabel(teamType: TeamType): string {
  const labels: Record<TeamType, string> = {
    national_team: 'National Team',
    a_team: 'National A-Team',
    u19_team: 'U19 National Side',
    franchise: 'T20 Franchise',
    domestic_state: 'Domestic State / Province',
    county: 'First-Class County',
    grade_club: 'Grade / Premier Club',
    school: 'Cricket School',
    university: 'University / MCCU',
    academy: 'High-Performance Academy',
  };
  return labels[teamType] ?? teamType;
}

export function formatCoverageLabel(status: CoverageStatus): string {
  const labels: Record<CoverageStatus, string> = {
    full_stats: 'Full Stats',
    matchday_sheets: 'Matchday Sheets',
    roster_only: 'Roster Only',
    planned: 'Planned',
  };
  return labels[status] ?? status;
}

export function getCoverageBadgeVariant(
  status: CoverageStatus,
): 'green' | 'gold' | 'info' | 'slate' {
  switch (status) {
    case 'full_stats':
      return 'green';
    case 'matchday_sheets':
      return 'gold';
    case 'roster_only':
      return 'info';
    case 'planned':
    default:
      return 'slate';
  }
}

export function formatArchiveCoverageLabel(
  status: 'career_summary' | 'full_stats' | 'partial',
): string {
  const labels: Record<'career_summary' | 'full_stats' | 'partial', string> = {
    career_summary: 'Career Summary',
    full_stats: 'Full Stats',
    partial: 'Partial Archive',
  };
  return labels[status] ?? status;
}

export function formatSourceLabel(sourceId: string): string {
  const labels: Record<string, string> = {
    cricsheet: 'Cricsheet (CC-BY 4.0)',
    wikipedia: 'Wikipedia (CC-BY-SA 4.0)',
    wikidata: 'Wikidata (CC0)',
    icc_official: 'ICC Official',
    bcci_domestic: 'BCCI Domestic',
    ca_domestic: 'Cricket Australia',
    ecb_domestic: 'ECB Official',
    csa_domestic: 'Cricket South Africa',
    nzc_domestic: 'New Zealand Cricket',
    cricinfo_key: 'ESPNcricinfo Key',
    cricbuzz_key: 'Cricbuzz Key',
    cricketarchive_key: 'CricketArchive Key',
  };
  return labels[sourceId] ?? sourceId;
}

export function formatEvidenceTierLabel(tier: EvidenceTier): string {
  const labels: Record<EvidenceTier, string> = {
    A: 'Tier A · Multi-Season Verified Stats',
    B: 'Tier B · Verified Matchday / Stats',
    C: 'Tier C · Roster / Archive Verified',
    D: 'Tier D · Unverified Stub (No Stints)',
  };
  return labels[tier] ?? tier;
}

export function formatNumber(value: number | undefined | null): string {
  if (value === undefined || value === null || Number.isNaN(value)) return '—';
  return new Intl.NumberFormat('en-US').format(value);
}

export function formatDecimal(value: number | undefined | null, digits = 2): string {
  if (value === undefined || value === null || Number.isNaN(value)) return '—';
  return value.toFixed(digits);
}

export function formatTierBadge(tier: number): string {
  const labels: Record<number, string> = {
    1: 'Tier 1 · Apex',
    2: 'Tier 2 · Premier Domestic',
    3: 'Tier 3 · Pathway / U19 / A',
    4: 'Tier 4 · Club / Grade / School',
    5: 'Tier 5 · Development',
  };
  return labels[tier] ?? `Tier ${tier}`;
}

export function formatIsoDate(value: unknown): string | undefined {
  if (value === null || value === undefined) return undefined;
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return undefined;
    const match = trimmed.match(/^(\d{4}-\d{2}-\d{2})/);
    if (match) return match[1];
    const parsed = new Date(trimmed);
    if (!Number.isNaN(parsed.getTime())) {
      return parsed.toISOString().slice(0, 10);
    }
    return undefined;
  }
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return value.toISOString().slice(0, 10);
  }
  return undefined;
}

export function escapeCsvCell(value: string | number | boolean | null | undefined): string {
  const str = value === null || value === undefined ? '' : String(value);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function buildPlayerPathwaySummary(
  player: PlayerRecord,
  summary: PlayerCareerSummary,
  careerArchive: readonly PlayerCareerArchiveRow[] = [],
): string {
  const roleLabel = player.role === 'unknown' ? 'cricketer' : formatRoleLabel(player.role).toLowerCase();
  const genderPrefix = player.gender === 'women' ? 'Women’s' : 'Men’s';
  const nat = player.nationality && player.nationality !== 'Unknown' ? player.nationality : 'International';

  if (!summary.isIndexable) {
    return `${player.fullName} (${nat}) — unverified stub identity with zero verified competition stints or career archive records currently attached.`;
  }

  if (summary.totalMatches > 0) {
    const span =
      summary.careerFirstYear && summary.careerLastYear
        ? summary.careerFirstYear === summary.careerLastYear
          ? ` (${summary.careerFirstYear})`
          : ` (${summary.careerFirstYear}–${summary.careerLastYear})`
        : '';
    const fmtCount = summary.formatsPlayed.length;
    const parts: string[] = [
      `${nat} ${genderPrefix.toLowerCase()} ${roleLabel}${span} with ${formatNumber(summary.totalMatches)} ball-by-ball tracked matches`,
    ];
    if (summary.totalRuns > 0 || summary.totalWickets > 0) {
      parts.push(
        `(${formatNumber(summary.totalRuns)} runs, ${formatNumber(summary.totalWickets)} wickets across ${fmtCount} ${fmtCount === 1 ? 'format' : 'formats'})`,
      );
    }
    let text = parts.join(' ');
    if (summary.distinctT20Leagues >= 2) {
      text += `, spanning ${summary.distinctT20Leagues} franchise T20 leagues`;
    }
    if (careerArchive.length > 0) {
      text += ', supplemented by verified career-level historical archive records';
    }
    return `${text}.`;
  }

  if (careerArchive.length > 0) {
    const ordered = [...careerArchive].sort(
      (a, b) =>
        CANONICAL_ARCHIVE_FORMAT_ORDER.indexOf(a.format) -
        CANONICAL_ARCHIVE_FORMAT_ORDER.indexOf(b.format),
    );
    const highlights = ordered.slice(0, 3).map((row) => {
      const pieces = [`${formatNumber(row.matches)} ${formatFormatLabel(row.format)} matches`];
      if (row.runs !== undefined && row.runs > 0) {
        pieces.push(`${formatNumber(row.runs)} runs`);
      }
      if (row.wickets !== undefined && row.wickets > 0) {
        pieces.push(`${formatNumber(row.wickets)} wickets`);
      }
      return pieces.join(', ');
    });
    return `${nat} ${genderPrefix.toLowerCase()} ${roleLabel} with verified historical career archive records (${highlights.join('; ')}).`;
  }

  return `${nat} ${genderPrefix.toLowerCase()} ${roleLabel} with ${formatNumber(summary.totalStints)} verified roster ${summary.totalStints === 1 ? 'appearance' : 'appearances'} in tracked competition records.`;
}

export function summarizeCoverage(competitions: readonly CompetitionRecord[]): CoverageLedgerSummary {
  const result: CoverageLedgerSummary = {
    full_stats: 0,
    matchday_sheets: 0,
    roster_only: 0,
    planned: 0,
    totalSeasons: 0,
    totalMatches: 0,
    fullStatsMatches: 0,
    perCompetition: new Map<string, CompetitionCoverageBreakdown>(),
  };

  for (const comp of competitions) {
    let fullStatsCount = 0;
    let matchdaySheetsCount = 0;
    let rosterOnlyCount = 0;
    let plannedCount = 0;
    let compMatches = 0;
    let firstYear: number | undefined;
    let lastYear: number | undefined;

    for (const s of comp.seasons) {
      result.totalSeasons += 1;
      const m = s.matchesTracked ?? 0;
      compMatches += m;
      result.totalMatches += m;
      if (s.seasonStartYear > 1800) {
        firstYear = firstYear === undefined ? s.seasonStartYear : Math.min(firstYear, s.seasonStartYear);
        lastYear = lastYear === undefined ? s.seasonStartYear : Math.max(lastYear, s.seasonStartYear);
      }
      if (s.coverageStatus === 'full_stats') {
        fullStatsCount += 1;
        result.full_stats += 1;
        result.fullStatsMatches += m;
      } else if (s.coverageStatus === 'matchday_sheets') {
        matchdaySheetsCount += 1;
        result.matchday_sheets += 1;
      } else if (s.coverageStatus === 'roster_only') {
        rosterOnlyCount += 1;
        result.roster_only += 1;
      } else {
        plannedCount += 1;
        result.planned += 1;
      }
    }

    result.perCompetition.set(comp.slug, {
      fullStatsCount,
      matchdaySheetsCount,
      rosterOnlyCount,
      plannedCount,
      totalMatches: compMatches,
      totalSeasons: comp.seasons.length,
      firstYear,
      lastYear,
    });
  }

  return result;
}

export function hasAdvancedDetails(adv: PlayerSeasonAdvancedStats | undefined): boolean {
  if (!adv) return false;
  return Boolean(
    (adv.balls_faced && adv.balls_faced > 0) ||
      (adv.not_outs && adv.not_outs > 0) ||
      (adv.ducks && adv.ducks > 0) ||
      (adv.fours && adv.fours > 0) ||
      (adv.sixes && adv.sixes > 0) ||
      (adv.balls_bowled && adv.balls_bowled > 0) ||
      (adv.wides && adv.wides > 0) ||
      (adv.noballs && adv.noballs > 0) ||
      adv.best_bowling ||
      (adv.player_of_match && adv.player_of_match > 0) ||
      (adv.run_outs && adv.run_outs > 0),
  );
}
