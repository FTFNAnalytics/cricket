import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { getSiteUrl } from '../lib/seo';
import { buildUrlSetXml, parseSitemapPage, SITEMAP_SHARD_SIZE } from '../lib/sitemap';

export const GET: APIRoute = async ({ params, site }) => {
  const pageNum = parseSitemapPage(params.page);
  if (!pageNum) {
    return new Response('Invalid sitemap page', { status: 400 });
  }

  const baseUrl = getSiteUrl(site);
  const slugs = await getRepository().listIndexablePlayerSlugs(pageNum, SITEMAP_SHARD_SIZE);

  if (slugs.length === 0 && pageNum > 1) {
    return new Response('Sitemap shard not found', { status: 404 });
  }

  const xml =
    buildUrlSetXml(slugs.map((slug) => `${baseUrl}/players/${slug}`)) + '\n';
  return new Response(xml, {
    status: 200,
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
