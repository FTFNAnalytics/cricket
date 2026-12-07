import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { getSiteUrl } from '../lib/seo';
import { buildUrlSetXml, SITEMAP_SHARD_SIZE } from '../lib/sitemap';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const entries = await getRepository().listTeamAndClubSitemapEntries(1, SITEMAP_SHARD_SIZE);
  const urls = entries.map((e) =>
    e.isClub ? `${baseUrl}/clubs/${e.slug}` : `${baseUrl}/teams/${e.slug}`,
  );
  const xml = buildUrlSetXml(urls) + '\n';
  return new Response(xml, {
    status: 200,
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
