import type { APIRoute } from 'astro';
import { getAllVenueSlugs } from '../lib/m12-queries';
import { getSiteUrl } from '../lib/seo';
import { buildUrlSetXml } from '../lib/sitemap';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const slugs = await getAllVenueSlugs();
  const locs = [`${baseUrl}/venues`, ...slugs.map((s) => `${baseUrl}/venues/${s}`)];
  return new Response(buildUrlSetXml(locs) + '\n', {
    status: 200,
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
