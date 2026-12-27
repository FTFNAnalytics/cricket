import assert from 'node:assert/strict';
import test from 'node:test';
import { PostgresCricketRepository } from '../../src/lib/repository.ts';

test('PostgresCricketRepository.search renders cricketer when player role is null, undefined, or unknown', async () => {
  const fakePool = {
    query: async (sql: string) => {
      if (sql.includes('mv_player_career_summary')) {
        return {
          rows: [
            { slug: 'p-null', full_name: 'Null Role', nationality: 'India', gender: 'men', role: null },
            { slug: 'p-undef', full_name: 'Undef Role', nationality: 'England', gender: 'women', role: undefined },
            { slug: 'p-unk', full_name: 'Unknown Role', nationality: 'Nepal', gender: 'men', role: 'unknown' },
            { slug: 'p-ar', full_name: 'All Rounder', nationality: 'Australia', gender: 'women', role: 'all_rounder' },
          ],
        };
      }
      return { rows: [] };
    },
  };

  const repo = Object.create(PostgresCricketRepository.prototype) as PostgresCricketRepository;
  (repo as unknown as { pool: typeof fakePool }).pool = fakePool;

  const hits = await repo.typeaheadSearch('role', { type: 'player', limit: 10 });
  assert.equal(hits.length, 4);
  assert.equal(hits[0].sublabel, 'India · Men’s · cricketer');
  assert.equal(hits[1].sublabel, 'England · Women’s · cricketer');
  assert.equal(hits[2].sublabel, 'Nepal · Men’s · cricketer');
  assert.equal(hits[3].sublabel, 'Australia · Women’s · all rounder');
});
