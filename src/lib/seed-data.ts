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
      'Tracks teenage U19 World Cup squads (2008 Kohli/Williamson, 2010 Babar, 2018 Gill/Afridi/Brook/Ravindra, 2020 Jaiswal) who converted into Test caps and national captains.',
  },
  {
    slug: 'ranji-to-ipl',
    fromSlug: 'ranji-trophy',
    fromName: 'Ranji Trophy',
    toSlug: 'indian-premier-league',
    toName: 'Indian Premier League (IPL)',
    headline: 'Ranji Trophy → IPL Pipeline',
    description:
      'Traces red-ball Indian state grinders from Mumbai, Delhi, Gujarat, and Punjab who translated First-Class volume into IPL franchise cores.',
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
      'Follows New South Wales and Victoria red-ball graduates from Australian Grade Cricket and the Sheffield Shield into Australia’s Test XI.',
  },
  {
    slug: 'county-championship-to-test',
    fromSlug: 'county-championship',
    fromName: 'County Championship',
    toSlug: 'icc-world-test-championship',
    toName: 'Test Cricket',
    headline: 'County Championship → England Test Pipeline',
    description:
      'Tracks Yorkshire, Durham, and Sussex County Championship stalwarts advancing into England’s red-ball Test squad.',
  },
  {
    slug: 'associate-t20i-to-franchise-t20',
    fromSlug: 'icc-associate-t20i-and-cwc-league-2',
    fromName: 'Associate T20I & League 2',
    toSlug: 'indian-premier-league',
    toName: 'Global Franchise T20',
    headline: 'Associate Nations → Global Franchise T20 Breakthroughs',
    description:
      'Documents how Associate internationals from Nepal, USA, Singapore, Netherlands, and Namibia break into IPL, BBL, CPL, ILT20, and MLC rosters.',
  },
];

export const U19_TOURNAMENT_META: Record<number, { hostCountry: string; winner: string }> = {
  2008: { hostCountry: 'Malaysia', winner: 'India U19' },
  2010: { hostCountry: 'New Zealand', winner: 'Australia U19' },
  2018: { hostCountry: 'New Zealand', winner: 'India U19' },
  2020: { hostCountry: 'South Africa', winner: 'Bangladesh U19' },
};
