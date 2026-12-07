import type { APIRoute } from 'astro';
import { getRepository } from '../lib/db';

export const GET: APIRoute = async () => {
  try {
    const stats = await getRepository().getSiteStats({ fresh: true });
    const backend = stats.dataBackend === 'postgres' ? 'postgres' : 'seed';
    return new Response(
      JSON.stringify({
        ok: true,
        service: 'the-long-road-cricket',
        backend,
        counts: {
          indexablePlayers: stats.indexablePlayers,
          totalPlayers: stats.totalPlayers,
          competitions: stats.totalCompetitions,
          competitionSeasons: stats.totalCompetitionSeasons,
          teams: stats.totalTeams,
          nations: stats.totalNations,
          schools: stats.totalSchools,
          cities: stats.totalCities,
          playerSeasons: stats.totalStints,
          careerArchiveRows: stats.careerArchiveRows,
          careerArchivePlayers: stats.careerArchivePlayers,
          honors: stats.totalHonors,
        },
        // Backwards-compatible top-level mirrors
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
  } catch (err) {
    const detail = err instanceof Error ? err.message : 'Database health check failed';
    return new Response(
      JSON.stringify({
        ok: false,
        service: 'the-long-road-cricket',
        backend: (process.env.DATABASE_URL ?? '').trim().length > 0 ? 'postgres' : 'seed',
        error: 'health_check_failed',
        detail,
        timestamp: new Date().toISOString(),
      }),
      {
        status: 503,
        headers: {
          'Content-Type': 'application/json; charset=utf-8',
          'Cache-Control': 'no-store',
        },
      },
    );
  }
};
