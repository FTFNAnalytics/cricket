import type { APIRoute } from 'astro';
import { getRepository } from '../../../../lib/db';
import { renderEntityOgPng } from '../../../../lib/og';
import { parseU19YearParam } from '../../../../lib/repository';
import { getSiteUrl } from '../../../../lib/seo';

export const GET: APIRoute = async ({ params, url, site }) => {
  const year = parseU19YearParam(params.year);
  if (year === null) return new Response('Not found', { status: 404 });
  const rawGender = (url.searchParams.get('gender') ?? '').trim().toLowerCase();
  const gender = rawGender === 'men' || rawGender === 'women' ? rawGender : undefined;
  const repo = getRepository();
  const cohort = await repo.getU19Cohort(year, gender);
  if (!cohort) return new Response('Not found', { status: 404 });

  const host = new URL(getSiteUrl(site)).host;
  const isWomens = cohort.gender === 'women';

  const png = await renderEntityOgPng({
    eyebrow: isWomens ? 'Women’s U19 T20 World Cup Cohort Tracker' : 'U19 World Cup Conversion Cohort Tracker',
    badge: `CLASS OF ${cohort.year}`,
    subtitle: `Host: ${cohort.hostCountry} · Champions: ${cohort.winner}`,
    title: isWomens ? `${cohort.year} ICC Women’s U19 T20 WC` : `${cohort.year} ICC U19 World Cup`,
    pills: cohort.players.slice(0, 4).map((p) => p.fullName),
    tiles: [
      { label: 'Squad Tracked', value: cohort.totalPlayers.toLocaleString('en-US') },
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
