import type { APIRoute } from 'astro';
import { getRepository } from '../../lib/db';
import { escapeCsvCell } from '../../lib/format';

export const GET: APIRoute = async () => {
  const players = (await getRepository().listPlayers(10000, 0)).filter((p) => p.isIndexable);

  const attribution =
    '# Source: The Long Road: Cricket (https://thelongroadcricket.com) — Underlying match & people records via Cricsheet.org (CC-BY 4.0) & Wikidata (CC0)';
  const header = [
    'slug',
    'full_name',
    'nationality',
    'national_team_codes',
    'gender',
    'role',
    'evidence_tier',
    'test_matches',
    'test_runs',
    'test_wickets',
    'odi_matches',
    'odi_runs',
    'odi_wickets',
    't20i_matches',
    't20i_runs',
    't20i_wickets',
    'franchise_t20_matches',
    'distinct_t20_leagues',
    'is_all_format',
    'is_dual_national',
    'is_associate_breakthrough',
  ].join(',');

  const lines = players.map((p) =>
    [
      p.slug,
      p.fullName,
      p.nationality,
      p.nationalTeamCodes.join('|'),
      p.gender,
      p.role,
      p.evidenceTier,
      p.testMatches,
      p.testRuns,
      p.testWickets,
      p.odiMatches,
      p.odiRuns,
      p.odiWickets,
      p.t20iMatches,
      p.t20iRuns,
      p.t20iWickets,
      p.franchiseT20Matches,
      p.distinctT20Leagues,
      p.isAllFormat,
      p.isDualNational,
      p.isAssociateBreakthrough,
    ]
      .map(escapeCsvCell)
      .join(','),
  );

  const csv = [attribution, header, ...lines].join('\n') + '\n';
  return new Response(csv, {
    status: 200,
    headers: {
      'Content-Type': 'text/csv; charset=utf-8',
      'Content-Disposition': 'attachment; filename="the-long-road-cricket-players.csv"',
    },
  });
};
