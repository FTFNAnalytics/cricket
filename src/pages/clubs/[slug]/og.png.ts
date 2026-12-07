import type { APIRoute } from 'astro';
import { getRepository } from '../../../lib/db';
import { renderEntityOgPng } from '../../../lib/og';
import { getSiteUrl } from '../../../lib/seo';
import { formatTeamTypeLabel } from '../../../lib/format';

export const GET: APIRoute = async ({ params, site }) => {
  const slug = params.slug;
  if (!slug) return new Response('Not found', { status: 404 });
  const repo = getRepository();
  const data = await repo.getTeamBySlug(slug, { page: 1, pageSize: 4 });
  if (!data) return new Response('Not found', { status: 404 });

  const { team, alumni, stats } = data;
  const host = new URL(getSiteUrl(site)).host;

  const png = await renderEntityOgPng({
    eyebrow: 'Where Their Talent Goes · Grassroots & Feeder Factory',
    badge: formatTeamTypeLabel(team.teamType),
    subtitle: `${team.region ? `${team.region}, ` : ''}${team.country}`,
    title: team.name,
    pills: alumni.items.slice(0, 4).map((a) => a.fullName),
    tiles: [
      { label: 'Tracked Alumni', value: alumni.total.toLocaleString('en-US') },
      { label: 'Internationals', value: stats.internationalGraduates.toLocaleString('en-US') },
      { label: 'Test Cricketers', value: stats.testGraduates.toLocaleString('en-US') },
      { label: 'Franchise Pros', value: stats.franchiseGraduates.toLocaleString('en-US') },
    ],
    siteHost: host,
  });

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' },
  });
};
