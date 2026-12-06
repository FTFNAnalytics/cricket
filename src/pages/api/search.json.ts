import type { APIRoute } from 'astro';
import { getRepository } from '../../lib/db';

export const GET: APIRoute = async ({ url }) => {
  const q = (url.searchParams.get('q') ?? '').trim();
  if (q.length < 2) {
    return new Response(JSON.stringify({ query: q, items: [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'public, max-age=60' },
    });
  }
  const repo = getRepository();
  const items = await repo.typeaheadSearch(q);
  return new Response(JSON.stringify({ query: q, items }), {
    status: 200,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'public, max-age=60' },
  });
};
