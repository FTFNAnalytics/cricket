import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { getSiteUrl } from '../lib/seo';

export const GET: APIRoute = async ({ params, site }) => {
  const pageNum = Number(params.page);
  if (!Number.isInteger(pageNum) || pageNum < 1) {
    return new Response('Invalid sitemap page', { status: 400 });
  }

  const baseUrl = getSiteUrl(site);
  const slugs = await getRepository().listIndexablePlayerSlugs(pageNum, 10000);
  if (slugs.length === 0 && pageNum > 1) {
    return new Response('Sitemap shard not found', { status: 404 });
  }

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${slugs.map((slug) => `  <url><loc>${baseUrl}/players/${slug}</loc></url>`).join('\n')}
</urlset>
`;
  return new Response(xml, {
    status: 200,
    headers: { 'Content-Type': 'application/xml; charset=utf-8' },
  });
};
