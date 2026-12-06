import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';

export const GET: APIRoute = async () => {
  const stats = await getRepository().getSiteStats();
  return new Response(
    JSON.stringify({
      ok: true,
      service: 'the-long-road-cricket',
      backend: stats.dataBackend,
      indexablePlayers: stats.indexablePlayers,
      totalCompetitions: stats.totalCompetitions,
      totalTeams: stats.totalTeams,
      totalNations: stats.totalNations,
      timestamp: new Date().toISOString(),
    }),
    {
      status: 200,
      headers: {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': 'no-store',
      },
    },
  );
};
