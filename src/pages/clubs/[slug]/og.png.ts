import type { APIRoute } from 'astro';
import { getRepository } from '../../../lib/db';
import { renderEntityOgPng } from '../../../lib/og';
import { getSiteUrl } from '../../../lib/seo';
import { formatTeamTypeLabel } from '../../../lib/format';

export const GET: APIRoute = async ({ params, site }) => {
  const slug = params.slug;
  if (!slug) return new Response('Not found', { status: 404 });
  const repo = getRepository();
  const data = await repo.getTeamBySlug(slug);
  if (!data) return new Response('Not found', { status: 404 });

  const { team, alumni } = data;
  const testCaps = alumni.filter((a) => a.testMatches > 0).length;
  const intlCaps = alumni.filter((a) => a.testMatches > 0 || a.odiMatches > 0 || a.t20iMatches > 0).length;
  const franchisePros = alumni.filter((a) => a.franchiseT20Matches > 0).length;
  const host = new URL(getSiteUrl(site)).host;

  const png = await renderEntityOgPng({
    eyebrow: 'Where Their Talent Goes · Grassroots & Feeder Factory',
    badge: formatTeamTypeLabel(team.teamType),
    subtitle: `${team.region ? `${team.region}, ` : ''}${team.country}`,
    title: team.name,
    pills: alumni.slice(0, 4).map((a) => a.fullName),
    tiles: [
      { label: 'Tracked Alumni', value: alumni.length.toLocaleString('en-US') },
      { label: 'Internationals', value: intlCaps.toLocaleString('en-US') },
      { label: 'Test Cricketers', value: testCaps.toLocaleString('en-US') },
      { label: 'Franchise Pros', value: franchisePros.toLocaleString('en-US') },
    ],
    siteHost: host,
  });

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' },
  });
};
