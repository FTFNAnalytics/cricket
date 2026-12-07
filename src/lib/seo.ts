import type { CompetitionRecord, GlossaryTerm, NationRecord, PlayerCareerSummary, PlayerRecord, TeamRecord } from './types';

export function getSiteUrl(astroSite?: URL): string {
  const raw =
    process.env.SITE_URL ||
    process.env.PUBLIC_SITE_URL ||
    import.meta.env.PUBLIC_SITE_URL ||
    astroSite?.toString() ||
    'https://thelongroadcricket.com';
  return raw.replace(/\/$/, '');
}

export function getSiteName(): string {
  return process.env.PUBLIC_SITE_NAME || import.meta.env.PUBLIC_SITE_NAME || 'The Long Road: Cricket';
}

export function serializeJsonLd(data: unknown): string {
  return JSON.stringify(data)
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e')
    .replace(/&/g, '\\u0026')
    .replace(/\u2028/g, '\\u2028')
    .replace(/\u2029/g, '\\u2029');
}

export function buildBreadcrumbJsonLd(
  siteUrl: string,
  items: Array<{ name: string; path: string }>,
): Record<string, unknown> {
  return {
    '@context': 'https://schema.org',
    '@type': 'BreadcrumbList',
    itemListElement: items.map((item, idx) => ({
      '@type': 'ListItem',
      position: idx + 1,
      name: item.name,
      item: `${siteUrl}${item.path}`,
    })),
  };
}

export function buildHomeJsonLd(siteUrl: string, siteName: string): Record<string, unknown>[] {
  return [
    {
      '@context': 'https://schema.org',
      '@type': 'WebSite',
      name: siteName,
      url: `${siteUrl}/`,
      potentialAction: {
        '@type': 'SearchAction',
        target: `${siteUrl}/search?q={search_term_string}`,
        'query-input': 'required name=search_term_string',
      },
    },
    {
      '@context': 'https://schema.org',
      '@type': 'WebPage',
      name: `${siteName} — Global Cricket Talent Pathways`,
      url: `${siteUrl}/`,
      description:
        'Evidence-backed cricket career pathways tracing men’s and women’s cricketers from grade clubs, schools, U19 World Cups, and domestic First-Class/List A circuits to Test, ODI, T20I, and global Franchise T20 leagues.',
    },
    {
      '@context': 'https://schema.org',
      '@type': 'Dataset',
      name: `${siteName} Multi-Format Career Pathway Dataset`,
      description:
        'Verified cross-format cricket pathway dataset grounded in Cricsheet CC-BY open match & people registries, Wikidata, and official national board archives.',
      url: `${siteUrl}/`,
      license: 'https://creativecommons.org/licenses/by/4.0/',
      creator: {
        '@type': 'Organization',
        name: siteName,
        url: siteUrl,
      },
    },
  ];
}

export function buildPersonJsonLd(
  siteUrl: string,
  player: PlayerRecord,
  summary: PlayerCareerSummary,
): Record<string, unknown>[] {
  const sameAs: string[] = [];
  if (player.externalIds.wikidataId) {
    sameAs.push(`https://www.wikidata.org/wiki/${player.externalIds.wikidataId}`);
  }
  return [
    {
      '@context': 'https://schema.org',
      '@type': 'Person',
      name: player.fullName,
      url: `${siteUrl}/players/${player.slug}`,
      nationality: player.nationality,
      birthDate: player.birthDate,
      birthPlace: player.birthCity ? `${player.birthCity}${player.birthRegion ? `, ${player.birthRegion}` : ''}` : undefined,
      description: player.pathwaySummary,
      knowsAbout: summary.formatsPlayed,
      sameAs: sameAs.length > 0 ? sameAs : undefined,
    },
    buildBreadcrumbJsonLd(siteUrl, [
      { name: 'Home', path: '/' },
      { name: 'Players', path: '/players' },
      { name: player.fullName, path: `/players/${player.slug}` },
    ]),
  ];
}

export function buildCompetitionJsonLd(
  siteUrl: string,
  competition: CompetitionRecord,
): Record<string, unknown>[] {
  return [
    {
      '@context': 'https://schema.org',
      '@type': 'SportsOrganization',
      name: competition.name,
      alternateName: competition.shortName,
      sport: 'Cricket',
      url: `${siteUrl}/competitions/${competition.slug}`,
      description: competition.description,
      location: {
        '@type': 'Place',
        name: competition.country,
      },
    },
    buildBreadcrumbJsonLd(siteUrl, [
      { name: 'Home', path: '/' },
      { name: 'Competitions', path: '/competitions' },
      { name: competition.name, path: `/competitions/${competition.slug}` },
    ]),
  ];
}

export function buildTeamJsonLd(
  siteUrl: string,
  team: TeamRecord,
  basePath: '/teams' | '/clubs',
): Record<string, unknown>[] {
  return [
    {
      '@context': 'https://schema.org',
      '@type': 'SportsTeam',
      name: team.name,
      sport: 'Cricket',
      url: `${siteUrl}${basePath}/${team.slug}`,
      description: team.summary,
      location: {
        '@type': 'Place',
        name: team.region ? `${team.region}, ${team.country}` : team.country,
      },
    },
    buildBreadcrumbJsonLd(siteUrl, [
      { name: 'Home', path: '/' },
      { name: basePath === '/clubs' ? 'Clubs & Schools' : 'Teams', path: basePath },
      { name: team.name, path: `${basePath}/${team.slug}` },
    ]),
  ];
}

export function buildNationJsonLd(siteUrl: string, nation: NationRecord): Record<string, unknown>[] {
  return [
    {
      '@context': 'https://schema.org',
      '@type': 'CollectionPage',
      name: `${nation.name} Cricket Pathways (${nation.code})`,
      url: `${siteUrl}/nations/${nation.code.toLowerCase()}`,
      description: nation.summary,
      about: {
        '@type': 'Country',
        name: nation.name,
        identifier: nation.code,
      },
    },
    buildBreadcrumbJsonLd(siteUrl, [
      { name: 'Home', path: '/' },
      { name: 'Nations', path: '/nations' },
      { name: nation.name, path: `/nations/${nation.code.toLowerCase()}` },
    ]),
  ];
}

export function buildDatasetJsonLd(
  siteUrl: string,
  name: string,
  description: string,
  path: string,
): Record<string, unknown> {
  return {
    '@context': 'https://schema.org',
    '@type': 'Dataset',
    name,
    description,
    url: `${siteUrl}${path}`,
    license: 'https://creativecommons.org/licenses/by/4.0/',
  };
}

export function buildItemListJsonLd(
  siteUrl: string,
  name: string,
  path: string,
  items: Array<{ name: string; path: string }>,
): Record<string, unknown> {
  return {
    '@context': 'https://schema.org',
    '@type': 'ItemList',
    name,
    url: `${siteUrl}${path}`,
    numberOfItems: items.length,
    itemListElement: items.slice(0, 50).map((item, idx) => ({
      '@type': 'ListItem',
      position: idx + 1,
      name: item.name,
      url: `${siteUrl}${item.path}`,
    })),
  };
}

export function buildGlossaryJsonLd(siteUrl: string, terms: GlossaryTerm[]): Record<string, unknown> {
  return {
    '@context': 'https://schema.org',
    '@type': 'DefinedTermSet',
    name: 'The Long Road: Cricket Pathway & Format Glossary',
    url: `${siteUrl}/glossary`,
    hasDefinedTerm: terms.map((t) => ({
      '@type': 'DefinedTerm',
      name: t.term,
      description: t.definition,
      url: `${siteUrl}/glossary#${t.slug}`,
    })),
  };
}
