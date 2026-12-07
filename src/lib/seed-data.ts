import type { Gender, HonorType } from './types';

export { SEED_NATIONS, SEED_COMPETITIONS, SEED_TEAMS } from './seed-catalog';
export { SEED_PLAYERS } from './seed-players';

export interface PathwayTemplate {
  slug: string;
  fromSlug: string;
  fromName: string;
  toSlug: string;
  toName: string;
  headline: string;
  description: string;
}

export const SEED_PATHWAY_TEMPLATES: PathwayTemplate[] = [
  {
    slug: 'u19-world-cup-to-test',
    fromSlug: 'icc-u19-world-cup',
    fromName: 'ICC U19 World Cup',
    toSlug: 'icc-world-test-championship',
    toName: 'Test Cricket',
    headline: 'ICC U19 World Cup → Test Cricket Conversion Pipeline',
    description:
      'Tracks teenage U19 World Cup cohorts (1998–2026) who converted into Test caps and national captains across all 12 ICC Full Members.',
  },
  {
    slug: 'ranji-to-ipl',
    fromSlug: 'ranji-trophy',
    fromName: 'Ranji Trophy',
    toSlug: 'indian-premier-league',
    toName: 'Indian Premier League (IPL)',
    headline: 'Ranji Trophy → IPL Pipeline',
    description:
      'Traces red-ball Indian state grinders from Mumbai, Delhi, Gujarat, Karnataka, and Punjab who translated First-Class volume into IPL franchise cores.',
  },
  {
    slug: 'smat-to-ipl',
    fromSlug: 'syed-mushtaq-ali-trophy',
    fromName: 'Syed Mushtaq Ali Trophy (SMAT)',
    toSlug: 'indian-premier-league',
    toName: 'Indian Premier League (IPL)',
    headline: 'Syed Mushtaq Ali Trophy → IPL Auction Pipeline',
    description:
      'Measures how India’s domestic state T20 competition directly feeds IPL scouting, auction breakthroughs, and rapid India debuts.',
  },
  {
    slug: 'sheffield-shield-to-test',
    fromSlug: 'sheffield-shield',
    fromName: 'Sheffield Shield',
    toSlug: 'icc-world-test-championship',
    toName: 'Test Cricket',
    headline: 'Sheffield Shield → Baggy Green Test Pipeline',
    description:
      'Follows Australian state red-ball graduates from Grade Cricket and the Sheffield Shield into Australia’s Test XI.',
  },
  {
    slug: 'county-championship-to-test',
    fromSlug: 'county-championship',
    fromName: 'County Championship',
    toSlug: 'icc-world-test-championship',
    toName: 'Test Cricket',
    headline: 'County Championship → England & Overseas Test Pipeline',
    description:
      'Tracks First-Class County Championship stalwarts advancing into England’s red-ball Test squad and overseas international caps.',
  },
  {
    slug: 'plunket-shield-to-test',
    fromSlug: 'plunket-shield',
    fromName: 'Plunket Shield',
    toSlug: 'icc-world-test-championship',
    toName: 'Test Cricket',
    headline: 'Plunket Shield → Black Caps Test Pipeline',
    description:
      'Traces New Zealand’s six Major Associations converting Plunket Shield red-ball performers into World Test Championship winners.',
  },
  {
    slug: 't20-blast-to-the-hundred',
    fromSlug: 'vitality-t20-blast',
    fromName: 'Vitality T20 Blast',
    toSlug: 'the-hundred',
    toName: 'The Hundred (Men’s)',
    headline: 'Vitality T20 Blast → The Hundred Franchise Pipeline',
    description:
      'Connects English county T20 Blast performers with franchise selection in ECB’s 100-ball city competition.',
  },
  {
    slug: 'wbbl-to-wpl',
    fromSlug: 'womens-big-bash-league',
    fromName: 'Women’s Big Bash League (WBBL)',
    toSlug: 'womens-premier-league',
    toName: 'Women’s Premier League (WPL)',
    headline: 'WBBL → WPL Global Women’s Franchise Corridor',
    description:
      'Tracks the world’s top women’s cricketers bridging Australia’s WBBL and India’s Women’s Premier League.',
  },
  {
    slug: 'national-a-tours-to-test',
    fromSlug: 'national-a-tours',
    fromName: "National 'A' Tours",
    toSlug: 'icc-world-test-championship',
    toName: 'Test Cricket',
    headline: 'National A-Team Tours → Test Cricket Finishing School',
    description:
      'Measures how India A, Australia A, England Lions, and New Zealand A red-ball tours bridge domestic performers into Test XIs.',
  },
  {
    slug: 'associate-t20i-to-franchise-t20',
    fromSlug: 'icc-associate-t20i-and-cwc-league-2',
    fromName: 'Associate T20I & League 2',
    toSlug: 'indian-premier-league',
    toName: 'Global Franchise T20',
    headline: 'Associate Nations → Global Franchise T20 Breakthroughs',
    description:
      'Documents how Associate internationals from Nepal, USA, Singapore, Netherlands, Namibia, Scotland, and UAE break into IPL, BBL, CPL, ILT20, NPL, and MLC rosters.',
  },
];

export interface U19TournamentMeta {
  hostCountry: string;
  winner: string;
  competitionSlug: string;
  competitionName: string;
}

export const U19_COHORT_META_BY_KEY: Record<string, U19TournamentMeta> = {
  'men:1998': { hostCountry: 'South Africa', winner: 'England U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2000': { hostCountry: 'Sri Lanka', winner: 'India U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2002': { hostCountry: 'New Zealand', winner: 'Australia U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2004': { hostCountry: 'Bangladesh', winner: 'Pakistan U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2006': { hostCountry: 'Sri Lanka', winner: 'Pakistan U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2008': { hostCountry: 'Malaysia', winner: 'India U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2010': { hostCountry: 'New Zealand', winner: 'Australia U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2012': { hostCountry: 'Australia', winner: 'India U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2014': { hostCountry: 'United Arab Emirates', winner: 'South Africa U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2016': { hostCountry: 'Bangladesh', winner: 'West Indies U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2018': { hostCountry: 'New Zealand', winner: 'India U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2020': { hostCountry: 'South Africa', winner: 'Bangladesh U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'men:2022': { hostCountry: 'West Indies', winner: 'India U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'women:2023': { hostCountry: 'South Africa', winner: 'India Women U19', competitionSlug: 'icc-womens-u19-t20-world-cup', competitionName: 'ICC Women’s U19 T20 World Cup' },
  'men:2024': { hostCountry: 'South Africa', winner: 'Australia U19', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
  'women:2025': { hostCountry: 'Malaysia', winner: 'India Women U19', competitionSlug: 'icc-womens-u19-t20-world-cup', competitionName: 'ICC Women’s U19 T20 World Cup' },
  'men:2026': { hostCountry: 'Zimbabwe & Namibia', winner: '2026 Cohort', competitionSlug: 'icc-u19-world-cup', competitionName: 'ICC U19 Cricket World Cup' },
};

export function getU19TournamentMeta(year: number, gender: Gender): U19TournamentMeta {
  const hit = U19_COHORT_META_BY_KEY[`${gender}:${year}`];
  if (hit) return hit;
  return {
    hostCountry: 'Global',
    winner: gender === 'women' ? `${year} Women’s U19 Cohort` : `${year} U19 Cohort`,
    competitionSlug: gender === 'women' ? 'icc-womens-u19-t20-world-cup' : 'icc-u19-world-cup',
    competitionName: gender === 'women' ? 'ICC Women’s U19 T20 World Cup' : 'ICC U19 Cricket World Cup',
  };
}

/** Backwards-compatible year-indexed map. */
export const U19_TOURNAMENT_META: Record<number, { hostCountry: string; winner: string }> = {
  1998: { hostCountry: 'South Africa', winner: 'England U19' },
  2000: { hostCountry: 'Sri Lanka', winner: 'India U19' },
  2002: { hostCountry: 'New Zealand', winner: 'Australia U19' },
  2004: { hostCountry: 'Bangladesh', winner: 'Pakistan U19' },
  2006: { hostCountry: 'Sri Lanka', winner: 'Pakistan U19' },
  2008: { hostCountry: 'Malaysia', winner: 'India U19' },
  2010: { hostCountry: 'New Zealand', winner: 'Australia U19' },
  2012: { hostCountry: 'Australia', winner: 'India U19' },
  2014: { hostCountry: 'United Arab Emirates', winner: 'South Africa U19' },
  2016: { hostCountry: 'Bangladesh', winner: 'West Indies U19' },
  2018: { hostCountry: 'New Zealand', winner: 'India U19' },
  2020: { hostCountry: 'South Africa', winner: 'Bangladesh U19' },
  2022: { hostCountry: 'West Indies', winner: 'India U19' },
  2023: { hostCountry: 'South Africa (Women’s T20)', winner: 'India Women U19' },
  2024: { hostCountry: 'South Africa', winner: 'Australia U19' },
  2025: { hostCountry: 'Malaysia (Women’s T20)', winner: 'India Women U19' },
  2026: { hostCountry: 'Zimbabwe & Namibia', winner: '2026 Cohort' },
};

export interface HonorCategoryMeta {
  honorType: HonorType;
  slug: string;
  label: string;
  description: string;
}

export const HONOR_CATEGORIES: HonorCategoryMeta[] = [
  {
    honorType: 'world_cup_winner',
    slug: 'world-cup-winners',
    label: 'ICC World Cup Champions',
    description: 'Men’s & Women’s ODI World Cup, T20 World Cup, and World Test Championship winners verified from Cricsheet Finals & ICC archives.',
  },
  {
    honorType: 'ipl_title',
    slug: 'ipl-champions',
    label: 'IPL Title Winners',
    description: 'Players who featured in winning Indian Premier League Finals XIs.',
  },
  {
    honorType: 'wpl_title',
    slug: 'wpl-champions',
    label: 'WPL Title Winners',
    description: 'Players who featured in winning Women’s Premier League Finals XIs.',
  },
  {
    honorType: 'franchise_title',
    slug: 'franchise-titles',
    label: 'Global Franchise T20 Champions',
    description: 'Winners of BBL, WBBL, PSL, CPL, WCPL, SA20, ILT20, MLC, The Hundred, LPL, and BPL Finals XIs verified from Cricsheet.',
  },
  {
    honorType: 'domestic_title',
    slug: 'domestic-titles',
    label: 'Domestic Championship Winners',
    description: 'Verified finals winners across Ranji Trophy, Sheffield Shield, Plunket Shield, Vitality T20 Blast, Super Smash, and major domestic cups.',
  },
  {
    honorType: 'wisden_five',
    slug: 'wisden-cricketers-of-the-year',
    label: 'Wisden Cricketers of the Year',
    description: 'Historic English summer excellence honors linked deterministically via Wikidata P166/P2697.',
  },
  {
    honorType: 'u19_world_cup',
    slug: 'u19-world-cup-graduates',
    label: 'ICC U19 World Cup Graduates',
    description: 'Men’s (1998–2026) and Women’s (2023–2025) Under-19 World Cup squad alumni tracked into senior cricket.',
  },
  {
    honorType: 'test_cap',
    slug: 'test-caps',
    label: 'International Test Caps',
    description: 'Men’s and Women’s international Test match debutants verified from Cricsheet & official national cap lists.',
  },
  {
    honorType: 'odi_cap',
    slug: 'odi-caps',
    label: 'International ODI Caps',
    description: 'Men’s and Women’s One-Day International debutants across Full Members and Associate Nations.',
  },
  {
    honorType: 't20i_cap',
    slug: 't20i-caps',
    label: 'International T20I Caps',
    description: 'Men’s and Women’s Twenty20 International debutants spanning 100+ ICC member nations.',
  },
  {
    honorType: 'icc_award',
    slug: 'icc-awards',
    label: 'ICC Annual Awards & Sobers Trophy',
    description: 'Sir Garfield Sobers Trophy, Rachael Heyhoe Flint Trophy, and ICC Player of the Year recipients.',
  },
  {
    honorType: 'hall_of_fame',
    slug: 'hall-of-fame',
    label: 'Cricket Hall of Fame Inductees',
    description: 'ICC Cricket Hall of Fame and Australian Cricket Hall of Fame honorees.',
  },
];
