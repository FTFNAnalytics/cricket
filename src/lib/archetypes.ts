import type { ArchetypeSummary, ComparisonInsights, PlayerRecord, SharedTeammateStint } from './types';

export function slugifySegment(value: string): string {
  return value
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

export interface ArchetypeDefinition {
  slug: string;
  name: string;
  category: ArchetypeSummary['category'];
  description: string;
  filterRule: string;
  pgWhere: string;
  matchesSeed: (p: PlayerRecord) => boolean;
}

export const ARCHETYPE_DEFINITIONS: ArchetypeDefinition[] = [
  {
    slug: 'wicketkeeper-batters',
    name: 'Wicketkeeper-Batters',
    category: 'Core Role',
    description:
      'Glovework specialists who anchor both Test lineups and T20 franchise middle orders with keeping dismissals and batting impact.',
    filterRule: 'role = wicketkeeper',
    pgWhere: `p.role = 'wicketkeeper'`,
    matchesSeed: (p) => p.role === 'wicketkeeper',
  },
  {
    slug: 'specialist-batters',
    name: 'Specialist Batters',
    category: 'Core Role',
    description:
      'Top- and middle-order run-accumulators across red-ball First-Class cricket, ODI anchors, and T20 power-hitters.',
    filterRule: 'role = batter',
    pgWhere: `p.role = 'batter'`,
    matchesSeed: (p) => p.role === 'batter',
  },
  {
    slug: 'specialist-bowlers',
    name: 'Specialist Bowlers',
    category: 'Core Role',
    description:
      'Frontline strike bowlers across pace, swing, and spin who headline Test attacks and franchise bowling units.',
    filterRule: 'role = bowler',
    pgWhere: `p.role = 'bowler'`,
    matchesSeed: (p) => p.role === 'bowler',
  },
  {
    slug: 'all-rounders',
    name: 'Multi-Discipline All-Rounders',
    category: 'Core Role',
    description:
      'Cricketers contributing with both bat and ball across international and domestic pathways — the highest-value profile in global T20 auctions.',
    filterRule: 'role = all_rounder',
    pgWhere: `p.role = 'all_rounder'`,
    matchesSeed: (p) => p.role === 'all_rounder',
  },
  {
    slug: 'true-dual-threat-all-rounders',
    name: 'Verified Dual-Threat All-Rounders (500+ Runs & 50+ Wkts)',
    category: 'Format DNA',
    description:
      'Performance-verified all-rounders with at least 500 career runs and 50 career wickets across tracked Cricsheet matches.',
    filterRule: 'career runs >= 500 AND career wickets >= 50',
    pgWhere: `(pcs.test_runs + pcs.odi_runs + pcs.t20i_runs + pcs.franchise_t20_runs) >= 500 AND (pcs.test_wickets + pcs.odi_wickets + pcs.t20i_wickets + pcs.franchise_t20_wickets) >= 50`,
    matchesSeed: (p) => {
      const runs = p.stints.reduce((s, x) => s + (x.runs ?? 0), 0);
      const wkts = p.stints.reduce((s, x) => s + (x.wickets ?? 0), 0);
      return runs >= 500 && wkts >= 50;
    },
  },
  {
    slug: 'red-ball-purists',
    name: 'Red-Ball Purists (Test & First-Class Specialists)',
    category: 'Format DNA',
    description:
      'Cricketers whose careers are anchored in Test cricket, Ranji Trophy, Sheffield Shield, and County Championship with zero Franchise T20 appearances.',
    filterRule: 'test/first_class stints > 0 AND franchise_t20_matches = 0',
    pgWhere: `(pcs.test_matches > 0 OR 'first_class' = ANY(pcs.formats_played)) AND pcs.franchise_t20_matches = 0`,
    matchesSeed: (p) =>
      p.stints.some((s) => s.format === 'test' || s.format === 'first_class') &&
      !p.stints.some((s) => s.format === 'franchise_t20'),
  },
  {
    slug: 'franchise-t20-specialists',
    name: 'Franchise T20 Circuit Specialists (3+ Leagues)',
    category: 'Format DNA',
    description:
      'White-ball specialists and multi-league T20 professionals who have represented franchises across at least three distinct Tier-1 T20 competitions.',
    filterRule: 'distinct_t20_leagues >= 3',
    pgWhere: `pcs.distinct_t20_leagues >= 3`,
    matchesSeed: (p) =>
      new Set(p.stints.filter((s) => s.format === 'franchise_t20').map((s) => s.competitionSlug)).size >= 3,
  },
  {
    slug: 'left-hand-batters',
    name: 'Left-Handed Batters',
    category: 'Batting & Bowling Style',
    description:
      'Verified left-handed batters prized for disrupting bowling lines and creating right-left match-ups across all formats.',
    filterRule: "batting_hand ILIKE '%left%'",
    pgWhere: `p.batting_hand ILIKE '%left%'`,
    matchesSeed: (p) => (p.battingHand ?? '').toLowerCase().includes('left'),
  },
  {
    slug: 'wrist-and-leg-spinners',
    name: 'Wrist & Leg-Spin Specialists',
    category: 'Batting & Bowling Style',
    description:
      'Leg-break, googly, and left-arm wrist-spin bowlers who serve as middle-overs wicket-taking weapons in global T20 and Test cricket.',
    filterRule: "bowling_style ILIKE '%legbreak%' OR '%wrist%' OR '%chinaman%'",
    pgWhere: `(p.bowling_style ILIKE '%legbreak%' OR p.bowling_style ILIKE '%wrist%' OR p.bowling_style ILIKE '%chinaman%')`,
    matchesSeed: (p) => {
      const style = (p.bowlingStyle ?? '').toLowerCase();
      return style.includes('legbreak') || style.includes('wrist') || style.includes('chinaman');
    },
  },
  {
    slug: 'finger-spinners',
    name: 'Off-Spin & Slow Left-Arm Orthodox',
    category: 'Batting & Bowling Style',
    description:
      'Finger-spin controllers across right-arm offbreak and slow left-arm orthodox bowling styles.',
    filterRule: "bowling_style ILIKE '%offbreak%' OR '%orthodox%'",
    pgWhere: `(p.bowling_style ILIKE '%offbreak%' OR p.bowling_style ILIKE '%orthodox%')`,
    matchesSeed: (p) => {
      const style = (p.bowlingStyle ?? '').toLowerCase();
      return style.includes('offbreak') || style.includes('orthodox');
    },
  },
  {
    slug: 'express-pace-bowlers',
    name: 'Fast & Fast-Medium Pace Bowlers',
    category: 'Batting & Bowling Style',
    description:
      'Right-arm and left-arm fast and fast-medium seamers generating new-ball movement and death-overs pace.',
    filterRule: "bowling_style ILIKE '%fast%'",
    pgWhere: `p.bowling_style ILIKE '%fast%'`,
    matchesSeed: (p) => (p.bowlingStyle ?? '').toLowerCase().includes('fast'),
  },
];

export function computeComparisonInsights(left: PlayerRecord, right: PlayerRecord): ComparisonInsights {
  const leftLeagueMap = new Map<string, { slug: string; name: string; shortName: string }>();
  const leftTeamSeasonMap = new Map<string, SharedTeammateStint>();
  const leftU19 = new Set<number>();

  for (const s of left.stints) {
    leftLeagueMap.set(s.competitionSlug, {
      slug: s.competitionSlug,
      name: s.competitionName,
      shortName: s.competitionShortName,
    });
    const key = `${s.teamSlug}::${s.competitionSlug}::${s.seasonLabel}`;
    leftTeamSeasonMap.set(key, {
      teamSlug: s.teamSlug,
      teamName: s.teamName,
      competitionSlug: s.competitionSlug,
      competitionShortName: s.competitionShortName,
      seasonLabel: s.seasonLabel,
    });
    if (s.competitionSlug === 'icc-u19-world-cup' || s.competitionSlug === 'icc-womens-u19-t20-world-cup') {
      leftU19.add(s.seasonStartYear);
    }
  }

  const sharedLeaguesMap = new Map<string, { slug: string; name: string; shortName: string }>();
  const sharedTeammatesMap = new Map<string, SharedTeammateStint>();
  const sharedU19Set = new Set<number>();

  for (const s of right.stints) {
    if (leftLeagueMap.has(s.competitionSlug)) {
      sharedLeaguesMap.set(s.competitionSlug, leftLeagueMap.get(s.competitionSlug)!);
    }
    const key = `${s.teamSlug}::${s.competitionSlug}::${s.seasonLabel}`;
    if (leftTeamSeasonMap.has(key)) {
      sharedTeammatesMap.set(key, leftTeamSeasonMap.get(key)!);
    }
    if (
      (s.competitionSlug === 'icc-u19-world-cup' || s.competitionSlug === 'icc-womens-u19-t20-world-cup') &&
      leftU19.has(s.seasonStartYear)
    ) {
      sharedU19Set.add(s.seasonStartYear);
    }
  }

  const formatSlugTitle = (s: string) =>
    s
      .split('-')
      .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ''))
      .join(' ');

  return {
    sharedLeagues: Array.from(sharedLeaguesMap.values()).sort((a, b) => a.name.localeCompare(b.name)),
    sharedTeammateStints: Array.from(sharedTeammatesMap.values()).sort((a, b) =>
      b.seasonLabel.localeCompare(a.seasonLabel),
    ),
    sameSchool:
      left.originSchoolSlug && left.originSchoolSlug === right.originSchoolSlug
        ? { slug: left.originSchoolSlug, name: formatSlugTitle(left.originSchoolSlug) }
        : undefined,
    sameOriginClub:
      left.originClubSlug && left.originClubSlug === right.originClubSlug
        ? { slug: left.originClubSlug, name: formatSlugTitle(left.originClubSlug) }
        : undefined,
    sharedU19Years: Array.from(sharedU19Set).sort((a, b) => b - a),
  };
}
