import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { getSiteUrl } from '../lib/seo';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const now = new Date().toISOString();
  const stats = await getRepository().getSiteStats();
  const playerShards = Math.max(1, Math.ceil(stats.indexablePlayers / 10000));

  const sitemaps = [
    ...Array.from({ length: playerShards }, (_, i) => `${baseUrl}/sitemap-players-${i + 1}.xml`),
    `${baseUrl}/sitemap-leagues.xml`,
    `${baseUrl}/sitemap-clubs.xml`,
  ];

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${sitemaps.map((loc) => `  <sitemap><loc>${loc}</loc><lastmod>${now}</lastmod></sitemap>`).join('\n')}
</sitemapindex>
`;
  return new Response(xml, {
    status: 200,
    headers: { 'Content-Type': 'application/xml; charset=utf-8' },
  });
};
