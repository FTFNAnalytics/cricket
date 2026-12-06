import type { APIRoute } from 'astro';

export const GET: APIRoute = async () => {
  return new Response('# The Long Road: Cricket ads.txt — Pending publisher verification\n', {
    status: 200,
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  });
};
