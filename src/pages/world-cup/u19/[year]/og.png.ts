import type { APIRoute } from 'astro';
import { getRepository } from '../../../../lib/db';
import { renderEntityOgPng } from '../../../../lib/og';
import { getSiteUrl } from '../../../../lib/seo';

export const GET: APIRoute = async ({ params, site }) => {
  const year = Number(params.year);
  if (!Number.isFinite(year)) return new Response('Not found', { status: 404 });
  const repo = getRepository();
  const cohort = await repo.getU19Cohort(year);
  if (!cohort) return new Response('Not found', { status: 404 });

  const host = new URL(getSiteUrl(site)).host;

  const png = await renderEntityOgPng({
    eyebrow: 'U19 World Cup Conversion Cohort Tracker',
    badge: `CLASS OF ${cohort.year}`,
    subtitle: `Host: ${cohort.hostCountry} · Champions: ${cohort.winner}`,
    title: `${cohort.year} ICC U19 World Cup`,
    pills: cohort.players.slice(0, 4).map((p) => p.fullName),
    tiles: [
      { label: 'Squad Tracked', value: cohort.players.length.toLocaleString('en-US') },
      { label: 'Senior Internationals', value: cohort.internationalDebuts.toLocaleString('en-US') },
      { label: 'Test Debuts', value: cohort.testDebuts.toLocaleString('en-US') },
      { label: 'IPL / WPL Graduates', value: cohort.iplWplGraduates.toLocaleString('en-US') },
    ],
    siteHost: host,
  });

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' },
  });
};
