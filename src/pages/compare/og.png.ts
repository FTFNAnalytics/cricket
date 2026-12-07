import type { APIRoute } from 'astro';
import { getRepository } from '../../lib/db';
import { renderCompareOgPng } from '../../lib/og';
import { getSiteUrl } from '../../lib/seo';

export const GET: APIRoute = async ({ url, site }) => {
  const p1 =
    (url.searchParams.get('a') ?? '').trim() ||
    (url.searchParams.get('p1') ?? '').trim() ||
    'virat-kohli';
  const p2 =
    (url.searchParams.get('b') ?? '').trim() ||
    (url.searchParams.get('p2') ?? '').trim() ||
    'rashid-khan';
  const repo = getRepository();
  const [left, right] = await Promise.all([
    repo.getPlayerBySlug(p1),
    repo.getPlayerBySlug(p2),
  ]);
  if (!left || !right) return new Response('Not found', { status: 404 });

  const host = new URL(getSiteUrl(site)).host;
  const png = await renderCompareOgPng(left, right, host);

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=3600' },
  });
};
