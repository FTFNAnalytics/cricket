import type { APIRoute } from 'astro';
import { getRepository } from '../../../lib/db';
import { renderEntityOgPng } from '../../../lib/og';
import { getSiteUrl } from '../../../lib/seo';
import { formatFormatLabel, formatTierBadge } from '../../../lib/format';

export const GET: APIRoute = async ({ params, site }) => {
  const slug = params.slug;
  if (!slug) return new Response('Not found', { status: 404 });
  const repo = getRepository();
  const data = await repo.getCompetitionBySlug(slug);
  if (!data) return new Response('Not found', { status: 404 });

  const { competition, alumni } = data;
  const totalMatches = competition.seasons.reduce((acc, s) => acc + s.matchesTracked, 0);
  const fullStatsSeasons = competition.seasons.filter((s) => s.coverageStatus === 'full_stats').length;
  const host = new URL(getSiteUrl(site)).host;

  const png = await renderEntityOgPng({
    eyebrow: `${formatTierBadge(competition.tierLevel)} · Competition Archive`,
    badge: formatFormatLabel(competition.format),
    subtitle: `${competition.country} · ${competition.governingBody} · ${competition.gender === 'women' ? 'Women’s' : 'Men’s'}`,
    title: competition.name,
    pills: [
      competition.shortName,
      `${competition.seasons.length} Seasons`,
      `${fullStatsSeasons} Full-Stats Seasons`,
    ],
    tiles: [
      { label: 'Seasons Tracked', value: String(competition.seasons.length) },
      { label: 'Matches Indexed', value: totalMatches.toLocaleString('en-US') },
      { label: 'Tracked Alumni', value: alumni.length.toLocaleString('en-US') },
      { label: 'Pyramid Tier', value: `Tier ${competition.tierLevel}` },
    ],
    siteHost: host,
  });

  return new Response(new Uint8Array(png), {
    status: 200,
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' },
  });
};
