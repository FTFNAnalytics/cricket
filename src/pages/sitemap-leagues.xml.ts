import type { APIRoute } from 'astro';
import { ARCHETYPE_DEFINITIONS, slugifySegment } from '../lib/archetypes';
import { getRepository } from '../lib/db';
import { HONOR_CATEGORIES } from '../lib/seed-data';
import { getSiteUrl } from '../lib/seo';
import { buildUrlSetXml } from '../lib/sitemap';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const repo = getRepository();
  const [competitions, nations, pathways, cohorts] = await Promise.all([
    repo.listCompetitions(),
    repo.listNationDirectory(),
    repo.listPathways(),
    repo.listU19Cohorts(),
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

  const u19Urls = Array.from(
    new Set(cohorts.map((u) => `${baseUrl}/world-cup/u19/${u.year}`)),
  );

  const urls = [
    ...staticPaths.map((p) => `${baseUrl}${p}`),
    ...HONOR_CATEGORIES.map((h) => `${baseUrl}/honors/${h.slug}`),
    ...ARCHETYPE_DEFINITIONS.map((a) => `${baseUrl}/roles/${a.slug}`),
    ...competitions.map((c) => `${baseUrl}/competitions/${c.slug}`),
    ...seasonUrls,
    ...nations.map((n) => `${baseUrl}/nations/${n.code.toLowerCase()}`),
    ...pathways.map((pw) => `${baseUrl}/pathways/${pw.slug}`),
    ...u19Urls,
  ];

  const xml = buildUrlSetXml(urls) + '\n';
  return new Response(xml, {
    status: 200,
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
