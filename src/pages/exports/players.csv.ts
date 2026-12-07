import type { APIRoute } from 'astro';
import { createPlayersCsvStream } from '../../lib/csv';
import { getRepository } from '../../lib/db';

export const GET: APIRoute = async () => {
  const repo = getRepository();
  const stream = createPlayersCsvStream(
    (cursor, batchSize) => repo.fetchPlayersCsvBatch(cursor, batchSize),
    2000,
  );

  return new Response(stream, {
    status: 200,
    headers: {
      'Content-Type': 'text/csv; charset=utf-8',
      'Content-Disposition': 'attachment; filename="the-long-road-cricket-players.csv"',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
