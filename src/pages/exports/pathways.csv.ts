import type { APIRoute } from 'astro';
import { getRepository } from '../../lib/db';
import { escapeCsvCell } from '../../lib/format';

export const GET: APIRoute = async () => {
  const pathways = await getRepository().listPathways();

  const attribution =
    '# Source: The Long Road: Cricket (https://thelongroadcricket.com) — Underlying match & people records via Cricsheet.org (CC-BY 4.0), Wikidata (CC0), Wikimedia/Wikipedia (CC-BY-SA 4.0) & Official Board Archives';
  const header = [
    'pathway_slug',
    'from_competition',
    'to_competition',
    'graduates_count',
    'avg_years_to_step_up',
    'notable_graduates',
  ].join(',');

  const lines = pathways.map((pw) =>
    [
      pw.slug,
      pw.fromName,
      pw.toName,
      pw.totalGraduates,
      pw.avgYearsToStepUp,
      pw.graduates.slice(0, 25).map((g) => g.fullName).join(' | '),
    ]
      .map(escapeCsvCell)
      .join(','),
  );

  const csv = [attribution, header, ...lines].join('\n') + '\n';
  return new Response(csv, {
    status: 200,
    headers: {
      'Content-Type': 'text/csv; charset=utf-8',
      'Content-Disposition': 'attachment; filename="the-long-road-cricket-pathways.csv"',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
