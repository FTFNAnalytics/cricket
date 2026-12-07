import type { APIRoute } from 'astro';
import { getSiteUrl } from '../lib/seo';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const body = `User-agent: *
Allow: /
Disallow: /api/
Disallow: /search?
Disallow: /compare?
Disallow: /players?
Disallow: /teams?
Disallow: /clubs?
Disallow: /schools?
Disallow: /competitions?
Disallow: /leaderboards?
Disallow: /cities?
Disallow: /globetrotters?
Disallow: /multi-format?

Sitemap: ${baseUrl}/sitemap-index.xml
`;
  return new Response(body, {
    status: 200,
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  });
};
