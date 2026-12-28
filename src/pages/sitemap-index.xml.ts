import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { getSiteUrl } from '../lib/seo';
import { buildSitemapIndexXml, SITEMAP_SHARD_SIZE } from '../lib/sitemap';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const now = new Date().toISOString();
  const counts = await getRepository().getSitemapCounts();

  const playerShards = Math.max(1, Math.ceil(counts.indexablePlayers / SITEMAP_SHARD_SIZE));
  const clubShards = Math.max(1, Math.ceil(counts.teamsAndClubs / SITEMAP_SHARD_SIZE));
  const cityShards = Math.max(1, Math.ceil(counts.cities / SITEMAP_SHARD_SIZE));

  const sitemaps: string[] = [
    ...Array.from({ length: playerShards }, (_, i) => `${baseUrl}/sitemap-players-${i + 1}.xml`),
    `${baseUrl}/sitemap-leagues.xml`,
    `${baseUrl}/sitemap-venues.xml`,
    `${baseUrl}/sitemap-rivalries.xml`,
    ...Array.from({ length: clubShards }, (_, i) => `${baseUrl}/sitemap-clubs-${i + 1}.xml`),
    ...Array.from({ length: cityShards }, (_, i) => `${baseUrl}/sitemap-cities-${i + 1}.xml`),
  ];

  const xml = buildSitemapIndexXml(sitemaps, now) + '\n';
  return new Response(xml, {
    status: 200,
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
