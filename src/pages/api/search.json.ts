import type { APIRoute } from 'astro';
import { getRepository } from '../../lib/db';
import type { SearchEntityType } from '../../lib/types';

const VALID_TYPES = new Set<string>([
  'all',
  'player',
  'competition',
  'team',
  'school',
  'nation',
  'city',
]);

export const GET: APIRoute = async ({ url }) => {
  const q = (url.searchParams.get('q') ?? '').trim().slice(0, 100);
  const rawType = (url.searchParams.get('type') ?? 'all').trim().toLowerCase();
  const type: SearchEntityType = VALID_TYPES.has(rawType)
    ? (rawType as SearchEntityType)
    : 'all';

  const rawLimit = url.searchParams.get('limit');
  const defaultLimit = type === 'all' ? 15 : 10;
  const parsedLimit = rawLimit ? Number.parseInt(rawLimit, 10) : defaultLimit;
  const limit = Number.isFinite(parsedLimit)
    ? Math.min(Math.max(parsedLimit, 1), 50)
    : defaultLimit;

  if (q.length < 2) {
    return new Response(JSON.stringify({ query: q, type, limit, items: [] }), {
      status: 200,
      headers: {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': 'public, max-age=60',
      },
    });
  }

  const repo = getRepository();
  const items = await repo.typeaheadSearch(q, { type, limit });

  return new Response(JSON.stringify({ query: q, type, limit, items }), {
    status: 200,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'public, max-age=60',
    },
  });
};
