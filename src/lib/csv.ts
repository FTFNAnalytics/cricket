import { escapeCsvCell } from './format';
import type { PlayerCsvCursor, PlayerCsvExportRow } from './types';

export const PLAYERS_CSV_ATTRIBUTION =
  '# Source: The Long Road: Cricket (https://thelongroadcricket.com) — Underlying match, bio & career archive records via Cricsheet.org (CC-BY 4.0), Wikidata (CC0), Wikimedia/Wikipedia (CC-BY-SA 4.0) & Official Board Archives';

export const PLAYERS_CSV_COLUMNS = [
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
  'first_class_matches',
  'first_class_runs',
  'first_class_wickets',
  'list_a_matches',
  'list_a_runs',
  'list_a_wickets',
  'franchise_t20_matches',
  'franchise_t20_runs',
  'franchise_t20_wickets',
  'domestic_t20_matches',
  'domestic_t20_runs',
  'domestic_t20_wickets',
  'distinct_t20_leagues',
  'total_matches',
  'total_runs',
  'total_wickets',
  'total_catches',
  'total_stumpings',
  'birth_date',
  'birth_city',
  'birth_region',
  'batting_hand',
  'bowling_style',
  'career_first_year',
  'career_last_year',
  'is_all_format',
  'is_dual_national',
  'is_associate_breakthrough',
  'has_career_archive',
  'cricsheet_id',
  'wikidata_id',
  'cricinfo_key',
  'cricbuzz_key',
  'cricketarchive_key',
] as const;

export function serializePlayerCsvRow(row: PlayerCsvExportRow): string {
  return [
    row.slug,
    row.fullName,
    row.nationality,
    row.nationalTeamCodes.join('|'),
    row.gender,
    row.role,
    row.evidenceTier,
    row.testMatches,
    row.testRuns,
    row.testWickets,
    row.odiMatches,
    row.odiRuns,
    row.odiWickets,
    row.t20iMatches,
    row.t20iRuns,
    row.t20iWickets,
    row.firstClassMatches,
    row.firstClassRuns,
    row.firstClassWickets,
    row.listAMatches,
    row.listARuns,
    row.listAWickets,
    row.franchiseT20Matches,
    row.franchiseT20Runs,
    row.franchiseT20Wickets,
    row.domesticT20Matches,
    row.domesticT20Runs,
    row.domesticT20Wickets,
    row.distinctT20Leagues,
    row.totalMatches,
    row.totalRuns,
    row.totalWickets,
    row.totalCatches,
    row.totalStumpings,
    row.birthDate ?? '',
    row.birthCity ?? '',
    row.birthRegion ?? '',
    row.battingHand ?? '',
    row.bowlingStyle ?? '',
    row.careerFirstYear ?? '',
    row.careerLastYear ?? '',
    row.isAllFormat,
    row.isDualNational,
    row.isAssociateBreakthrough,
    row.hasCareerArchive,
    row.cricsheetId ?? '',
    row.wikidataId ?? '',
    row.cricinfoId ?? '',
    row.cricbuzzId ?? '',
    row.cricketArchiveId ?? '',
  ]
    .map(escapeCsvCell)
    .join(',');
}

export function createPlayersCsvStream(
  fetchBatch: (cursor: PlayerCsvCursor | null, batchSize: number) => Promise<PlayerCsvExportRow[]>,
  batchSize = 2000,
): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const safeBatchSize = Math.max(1, Math.min(Math.trunc(batchSize), 5000));
  let headerSent = false;
  let cursor: PlayerCsvCursor | null = null;
  let finished = false;

  return new ReadableStream<Uint8Array>({
    async pull(controller) {
      try {
        if (!headerSent) {
          headerSent = true;
          const headerBlock = `${PLAYERS_CSV_ATTRIBUTION}\n${PLAYERS_CSV_COLUMNS.join(',')}\n`;
          controller.enqueue(encoder.encode(headerBlock));
          return;
        }
        if (finished) {
          controller.close();
          return;
        }
        const batch = await fetchBatch(cursor, safeBatchSize);
        if (batch.length === 0) {
          finished = true;
          controller.close();
          return;
        }
        const lines = batch.map(serializePlayerCsvRow).join('\n') + '\n';
        controller.enqueue(encoder.encode(lines));

        const last = batch[batch.length - 1];
        cursor = {
          lastTotalMatches: last.totalMatches,
          lastSlug: last.slug,
        };

        if (batch.length < safeBatchSize) {
          finished = true;
          controller.close();
        }
      } catch (err) {
        controller.error(err);
      }
    },
  });
}
