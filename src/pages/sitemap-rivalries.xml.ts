import type { APIRoute } from 'astro';
import { getAllRivalrySlugs } from '../lib/m12-queries';
import { getSiteUrl } from '../lib/seo';
import { buildUrlSetXml } from '../lib/sitemap';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const slugs = await getAllRivalrySlugs();
  const locs = [`${baseUrl}/rivalries`, `${baseUrl}/records`, ...slugs.map((s) => `${baseUrl}/rivalries/${s}`)];
  return new Response(buildUrlSetXml(locs) + '\n', {
    status: 200,
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
