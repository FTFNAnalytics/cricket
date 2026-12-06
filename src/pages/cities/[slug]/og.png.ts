import type { APIRoute } from 'astro';
import { getRepository } from '../../../lib/db';
import { renderEntityOgPng } from '../../../lib/og';
import { getSiteUrl } from '../../../lib/seo';

export const GET: APIRoute = async ({ params, site }) => {
  const slug = params.slug;
  if (!slug) return new Response('Not found', { status: 404 });
  const repo = getRepository();
  const detail = await repo.getCityBySlug(slug);
  if (!detail) return new Response('Not found', { status: 404 });

  const { entry } = detail;
  const host = new URL(getSiteUrl(site)).host;

  const png = await renderEntityOgPng({
    eyebrow: 'Birthplace Talent Factory · Cricket Geography',
    badge: entry.country,
    subtitle: entry.region ? `${entry.region}, ${entry.country}` : `${entry.country} Cricket Hub`,
    title: `${entry.city} Cricketers`,
    pills: entry.notablePlayers.map((p) => p.fullName),
    tiles: [
      { label: 'Verified Players', value: entry.totalPlayers.toLocaleString('en-US') },
      { label: 'Internationals', value: entry.internationalPlayers.toLocaleString('en-US') },
      { label: 'Test Caps', value: entry.testPlayers.toLocaleString('en-US') },
      { label: 'Franchise T20 Pros', value: entry.franchisePlayers.toLocaleString('en-US') },
    ],
    siteHost: host,
  });

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' },
  });
};
