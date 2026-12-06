import type { APIRoute } from 'astro';
import { ARCHETYPE_DEFINITIONS, slugifySegment } from '../lib/archetypes';
import { getRepository } from '../lib/db';
import { HONOR_CATEGORIES } from '../lib/seed-data';
import { getSiteUrl } from '../lib/seo';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const repo = getRepository();
  const [competitions, nations, pathways, cohorts, cityDir] = await Promise.all([
    repo.listCompetitions(),
    repo.listNationDirectory(),
    repo.listPathways(),
    repo.listU19Cohorts(),
    repo.listCities({ limit: 250 }),
  ]);

  const staticPaths = [
    '/',
    '/leaderboards',
    '/players',
    '/competitions',
    '/teams',
    '/clubs',
    '/schools',
    '/cities',
    '/roles',
    '/nations',
    '/pathways',
    '/world-cup/u19',
    '/womens-cricket',
    '/honors',
    '/globetrotters',
    '/multi-format',
    '/associates',
    '/feeder-rankings',
    '/compare',
    '/glossary',
    '/coverage',
    '/methodology',
    '/data-sources',
    '/citations',
    '/about',
    '/contact',
    '/privacy',
    '/terms',
  ];

  const seasonUrls: string[] = [];
  for (const c of competitions) {
    for (const s of c.seasons) {
      const sSlug = slugifySegment(s.seasonLabel);
      if (sSlug) seasonUrls.push(`${baseUrl}/competitions/${c.slug}/${sSlug}`);
    }
  }

  const urls = [
    ...staticPaths.map((p) => `${baseUrl}${p}`),
    ...HONOR_CATEGORIES.map((h) => `${baseUrl}/honors/${h.slug}`),
    ...ARCHETYPE_DEFINITIONS.map((a) => `${baseUrl}/roles/${a.slug}`),
    ...competitions.map((c) => `${baseUrl}/competitions/${c.slug}`),
    ...seasonUrls,
    ...nations.map((n) => `${baseUrl}/nations/${n.code.toLowerCase()}`),
    ...pathways.map((pw) => `${baseUrl}/pathways/${pw.slug}`),
    ...cohorts.map((u) => `${baseUrl}/world-cup/u19/${u.year}`),
    ...cityDir.cities.map((ct) => `${baseUrl}/cities/${ct.slug}`),
  ];

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${urls.map((loc) => `  <url><loc>${loc}</loc></url>`).join('\n')}
</urlset>
`;
  return new Response(xml, {
    status: 200,
    headers: { 'Content-Type': 'application/xml; charset=utf-8' },
  });
};
