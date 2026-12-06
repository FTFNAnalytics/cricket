import type { CoverageStatus, CricketFormat, EvidenceTier, PlayerRole, TeamType } from './types';

export function formatFormatLabel(format: CricketFormat): string {
  const labels: Record<CricketFormat, string> = {
    test: 'Test',
    odi: 'ODI',
    t20i: 'T20I',
    first_class: 'First-Class',
    list_a: 'List A',
    franchise_t20: 'Franchise T20',
    domestic_t20: 'Domestic T20',
  };
  return labels[format] ?? format;
}

export function formatRoleLabel(role: PlayerRole): string {
  const labels: Record<PlayerRole, string> = {
    batter: 'Batter',
    bowler: 'Bowler',
    all_rounder: 'All-Rounder',
    wicketkeeper: 'Wicketkeeper',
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

export function formatEvidenceTierLabel(tier: EvidenceTier): string {
  const labels: Record<EvidenceTier, string> = {
    A: 'Tier A · Multi-Season Verified Stats',
    B: 'Tier B · Verified Matchday / Stats',
    C: 'Tier C · Roster / Single Stint Verified',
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

export function escapeCsvCell(value: string | number | boolean | null | undefined): string {
  const str = value === null || value === undefined ? '' : String(value);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}
