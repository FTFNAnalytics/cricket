import type { APIRoute } from 'astro';
import { getRepository } from '../../../lib/db';
import { renderEntityOgPng } from '../../../lib/og';
import { getSiteUrl } from '../../../lib/seo';

export const GET: APIRoute = async ({ params, site }) => {
  const code = params.code;
  if (!code) return new Response('Not found', { status: 404 });
  const repo = getRepository();
  const data = await repo.getNationByCode(code);
  if (!data) return new Response('Not found', { status: 404 });

  const { nation, players, competitions, teams } = data;
  const testCaps = players.filter((p) => p.testMatches > 0).length;
  const womenCount = players.filter((p) => p.gender === 'women').length;
  const host = new URL(getSiteUrl(site)).host;

  const png = await renderEntityOgPng({
    eyebrow: 'Global Cricket Atlas · National Talent Pathway',
    badge: nation.status === 'full_member' ? 'ICC FULL MEMBER' : 'ICC ASSOCIATE',
    subtitle: `${nation.region} · ${nation.boardName}`,
    title: `${nation.name} (${nation.code})`,
    pills: [
      ...(nation.testStatusYear ? [`Test Status Since ${nation.testStatusYear}`] : ['International T20I / ODI Pathway']),
      ...players.slice(0, 3).map((p) => p.fullName),
    ],
    tiles: [
      { label: 'Tracked Players', value: players.length.toLocaleString('en-US') },
      { label: 'Test Caps', value: testCaps.toLocaleString('en-US') },
      { label: 'Women Tracked', value: womenCount.toLocaleString('en-US') },
      { label: 'Competitions / Teams', value: `${competitions.length} / ${teams.length}` },
    ],
    siteHost: host,
  });

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' },
  });
};
