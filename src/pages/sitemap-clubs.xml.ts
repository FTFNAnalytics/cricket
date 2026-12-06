import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';
import { getSiteUrl } from '../lib/seo';

export const GET: APIRoute = async ({ site }) => {
  const baseUrl = getSiteUrl(site);
  const teams = await getRepository().listTeams();

  const urls = teams.map((t) => {
    const isClub = ['grade_club', 'school', 'university', 'academy'].includes(t.teamType);
    return `${baseUrl}${isClub ? '/clubs/' : '/teams/'}${t.slug}`;
  });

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
