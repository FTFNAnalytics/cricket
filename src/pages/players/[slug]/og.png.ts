import type { APIRoute } from 'astro';
import { getRepository } from '../../../lib/db';
import { renderPlayerOgPng } from '../../../lib/og';
import { getSiteUrl } from '../../../lib/seo';

export const GET: APIRoute = async ({ params, site }) => {
  const slug = params.slug;
  if (!slug) {
    return new Response('Missing slug', { status: 400 });
  }
  const data = await getRepository().getPlayerBySlug(slug);
  if (!data) {
    return new Response('Player not found', { status: 404 });
  }

  const host = new URL(getSiteUrl(site)).host;
  const png = await renderPlayerOgPng(data.player, data.summary, host, data.careerArchive);

  return new Response(Buffer.from(png), {
    status: 200,
    headers: {
      'Content-Type': 'image/png',
      'Cache-Control': 'public, max-age=86400, s-maxage=86400',
    },
  });
};
