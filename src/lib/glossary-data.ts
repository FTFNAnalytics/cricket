import type { GlossaryTerm } from './types';

export const GLOSSARY_TERMS: GlossaryTerm[] = [
  {
    slug: 'first-class-vs-list-a',
    term: 'First-Class vs. List A Cricket',
    category: 'Formats',
    definition:
      'First-Class cricket comprises multi-day red-ball matches (3 to 5 days, two innings per side) such as the Ranji Trophy, Sheffield Shield, and County Championship. List A cricket is the domestic and international 50-over (or 40–60 over) white-ball equivalent, including the Vijay Hazare Trophy, One-Day Cup, and ODIs.',
    pathwayRelevance:
      'Red-ball First-Class volume remains the strongest predictor of Test batting durability and bowling workload tolerance, whereas List A performances bridge U19 players into ODI middle-order and death-bowling roles.',
  },
  {
    slug: 'ipl-auction-vs-retention',
    term: 'IPL / WPL Auction vs. Retention',
    category: 'Franchise Economics',
    definition:
      'In the Indian Premier League (IPL) and Women’s Premier League (WPL), franchises retain a capped core of players ahead of mega-auctions and bid in an open player auction for uncapped domestic talent and capped international stars.',
    pathwayRelevance:
      'Uncapped domestic players who post breakout strike rates or economy rates in the Syed Mushtaq Ali Trophy (SMAT) or state T20 leagues (TNPL, Maharaja Trophy) frequently jump directly into IPL starting XIs before earning an India cap.',
  },
  {
    slug: 'kolpak-and-overseas-quotas',
    term: 'Kolpak Legacy & Overseas Quotas',
    category: 'Governance',
    definition:
      'Historically, the Kolpak ruling allowed players from EU-associated nations (notably South Africa, Zimbabwe, and the West Indies) to play English County cricket as local players by forfeiting international eligibility. Post-Brexit, counties operate under strict overseas player quotas (typically 2 per XI in the County Championship and T20 Blast).',
    pathwayRelevance:
      'Overseas county stints serve as a finishing school for visiting Test batters and fast bowlers adapting to the Dukes ball, while franchise leagues enforce 4-overseas-per-XI limits (with special Associate/local slots in ILT20, CPL, and MLC).',
  },
  {
    slug: 'icc-full-member-vs-associate',
    term: 'ICC Full Member vs. Associate Nation',
    category: 'Governance',
    definition:
      'The 12 ICC Full Members hold Test match status and direct voting rights (India, Australia, England, Pakistan, New Zealand, South Africa, West Indies, Sri Lanka, Bangladesh, Afghanistan, Ireland, Zimbabwe). Over 90 Associate Nations compete in T20Is (universal T20I status since 2019), ICC CWC League 2 ODIs, and global World Cup qualifiers.',
    pathwayRelevance:
      'Universal T20I status and global franchise leagues (IPL, BBL, CPL, ILT20, MLC) have created a new mobility corridor allowing Associate stars from Nepal, USA, Scotland, Netherlands, Namibia, and Singapore to earn full-time professional contracts.',
  },
  {
    slug: 'u19-world-cup-cohort',
    term: 'ICC U19 World Cup Cohort',
    category: 'Pathways',
    definition:
      'Biennial global tournaments for Men’s and Women’s Under-19 national squads that serve as the premier global scouting showcase for teenage cricketers.',
    pathwayRelevance:
      'Tracking U19 cohorts (e.g., 2008 Kohli/Williamson, 2018 Gill/Afridi/Brook/Ravindra, 2020 Jaiswal) measures how quickly national boards convert elite teenage talent into Test, ODI, and franchise regulars.',
  },
  {
    slug: 'grade-and-premier-cricket',
    term: 'Australian Grade / Premier Cricket & UK Club Cricket',
    category: 'Pathways',
    definition:
      'Metropolitan club competitions such as Sydney Grade Cricket (NSW Premier), Melbourne Premier Cricket, Brisbane Premier Cricket, and ECB Premier Leagues where teenagers compete directly against state-contracted and Test cricketers.',
    pathwayRelevance:
      'Clubs like St George, Sutherland, Penrith, Randwick Petersham, Prahran, and Box Hill act as high-output talent factories into the Sheffield Shield, WBBL, and Australian national teams.',
  },
  {
    slug: 'all-format-international',
    term: 'All-Format International',
    category: 'Formats',
    definition:
      'A cricketer who has earned official international caps in all three formats — Test, One-Day International (ODI), and Twenty20 International (T20I).',
    pathwayRelevance:
      'With calendar congestion separating red-ball specialists from franchise white-ball specialists, all-format players represent the rarest adaptive tier of the modern game.',
  },
  {
    slug: 't20-franchise-globetrotter',
    term: 'T20 Franchise Globetrotter',
    category: 'Franchise Economics',
    definition:
      'A professional cricketer who plays across five or more Tier-1 franchise T20 leagues spanning multiple continents (IPL/WPL, BBL/WBBL, PSL, CPL/WCPL, SA20, The Hundred, ILT20, MLC).',
    pathwayRelevance:
      'Franchise globetrotters demonstrate how modern cricket careers can achieve elite global earning power even from smaller domestic markets or Associate boards.',
  },
  {
    slug: 'dual-national-cricketer',
    term: 'Dual-National International',
    category: 'Governance',
    definition:
      'Under ICC eligibility regulations (residency/birth/ancestry plus cooling-off periods when moving between Full Members), players may represent two different national teams during their international career.',
    pathwayRelevance:
      'Tracks talent migration between Associate and Full Member boards (e.g., Eoin Morgan IRE→ENG, Tim David SIN→AUS, Roelof van der Merwe SA→NED, Saurabh Netravalkar IND U19→USA).',
  },
  {
    slug: 'cricsheet-identifier-and-evidence-tiers',
    term: 'Cricsheet Identifier & Evidence Tiers (A–D)',
    category: 'Data & Evidence',
    definition:
      'Every player in The Long Road: Cricket is anchored to Cricsheet’s open 8-character hexadecimal identifier wherever available, eliminating false merges between homonymous names (e.g., multiple Rohit Sharma or Muhammad Ali identities). Every competition-season carries an explicit coverage_status (full_stats, matchday_sheets, roster_only, planned) and every profile an Evidence Tier (A–D).',
    pathwayRelevance:
      'Zero fabricated stats or silent extrapolations: profiles with zero verified stints (Tier D) are automatically flagged noindex,follow and excluded from XML sitemaps.',
  },
];
