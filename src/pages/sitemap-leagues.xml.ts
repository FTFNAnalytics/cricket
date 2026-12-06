import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { HONOR_CATEGORIES } from '../lib/seed-data';
import { getSiteUrl } from '../lib/seo';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const repo = getRepository();
  const [competitions, nations, pathways, cohorts] = await Promise.all([
    repo.listCompetitions(),
    repo.listNations(),
    repo.listPathways(),
    repo.listU19Cohorts(),
  ]);

  const staticPaths = [
    '/',
    '/players',
    '/competitions',
    '/teams',
    '/clubs',
    '/schools',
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

  const urls = [
    ...staticPaths.map((p) => `${baseUrl}${p}`),
    ...HONOR_CATEGORIES.map((h) => `${baseUrl}/honors/${h.slug}`),
    ...competitions.map((c) => `${baseUrl}/competitions/${c.slug}`),
    ...nations.map((n) => `${baseUrl}/nations/${n.code.toLowerCase()}`),
    ...pathways.map((pw) => `${baseUrl}/pathways/${pw.slug}`),
    ...cohorts.map((u) => `${baseUrl}/world-cup/u19/${u.year}`),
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
