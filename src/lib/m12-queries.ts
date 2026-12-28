import pg from 'pg';
import type { CricketFormat, PaginatedResult } from './types';

const { Pool } = pg;

let poolInstance: pg.Pool | null = null;
let poolUrl: string | null = null;

function getPool(): pg.Pool | null {
  const url = (process.env.DATABASE_URL ?? '').trim();
  if (!url) return null;
  if (!poolInstance || poolUrl !== url) {
    poolInstance = new Pool({ connectionString: url, max: 6 });
    poolUrl = url;
  }
  return poolInstance;
}

export interface VenueSummary {
  slug: string;
  name: string;
  city: string | null;
  country: string | null;
  matchesCount: number;
  testMatches: number;
  odiMatches: number;
  t20iMatches: number;
  franchiseMatches: number;
  domesticMatches: number;
  womensMatches: number;
  firstMatchDate: string | null;
  lastMatchDate: string | null;
  avgT20FirstInningsRuns: number | null;
  avgOdFirstInningsRuns: number | null;
  formats: CricketFormat[];
}

export interface VenuePlayerRow {
  slug: string;
  fullName: string;
  nationality: string;
  matches: number;
  runs: number;
  highestScore: number | null;
  hundreds: number;
  fifties: number;
  wickets: number;
  fiveWickets: number;
}

export interface MatchListItem {
  cricsheetMatchId: string;
  matchDate: string;
  competitionSlug: string;
  competitionName: string;
  format: CricketFormat;
  gender: string;
  seasonLabel: string;
  teamASlug: string;
  teamAName: string;
  teamBSlug: string;
  teamBName: string;
  winnerSlug: string | null;
  winnerName: string | null;
  resultType: string;
  marginText: string | null;
  venueSlug: string | null;
  venueName: string | null;
  playerOfMatchSlug: string | null;
  playerOfMatchName: string | null;
  inningsScores: { team_slug: string; team_name: string; runs: number; wickets: number; overs: string }[];
}

export interface RivalrySummary {
  rivalrySlug: string;
  teamASlug: string;
  teamAName: string;
  teamBSlug: string;
  teamBName: string;
  teamAType: string;
  teamBType: string;
  gender: string;
  matchesCount: number;
  teamAWins: number;
  teamBWins: number;
  draws: number;
  ties: number;
  noResults: number;
  formats: CricketFormat[];
  firstMatchDate: string | null;
  lastMatchDate: string | null;
}

export interface RivalryFormatSplit {
  format: CricketFormat;
  matchesCount: number;
  teamAWins: number;
  teamBWins: number;
  draws: number;
  ties: number;
  noResults: number;
}

export interface RecordRow {
  slug: string;
  fullName: string;
  nationality: string;
  value: number;
  secondary: string;
  sourceLabel: string;
}

export interface SingleSeasonPeakRow {
  slug: string;
  fullName: string;
  teamName: string;
  competitionSlug: string;
  competitionName: string;
  seasonLabel: string;
  format: CricketFormat;
  matches: number;
  runs: number;
  wickets: number;
  hundreds: number;
  fiveWickets: number;
}

export interface GlobalRecordsPayload {
  backend: 'postgres' | 'seed';
  cricsheetCareerRuns: RecordRow[];
  cricsheetCareerWickets: RecordRow[];
  cricsheetMostMatches: RecordRow[];
  cricsheetMostHundreds: RecordRow[];
  cricsheetMostFiveWickets: RecordRow[];
  archiveTestRuns: RecordRow[];
  archiveTestWickets: RecordRow[];
  archiveOdiRuns: RecordRow[];
  archiveOdiWickets: RecordRow[];
  singleSeasonRuns: SingleSeasonPeakRow[];
  singleSeasonWickets: SingleSeasonPeakRow[];
}

function isoDate(val: unknown): string | null {
  if (!val) return null;
  if (val instanceof Date) return val.toISOString().slice(0, 10);
  return String(val).slice(0, 10);
}

const SEED_VENUES: VenueSummary[] = [
  {
    slug: 'lord-s',
    name: "Lord's",
    city: 'London',
    country: 'United Kingdom',
    matchesCount: 312,
    testMatches: 60,
    odiMatches: 30,
    t20iMatches: 12,
    franchiseMatches: 40,
    domesticMatches: 170,
    womensMatches: 22,
    firstMatchDate: '2003-06-21',
    lastMatchDate: '2026-08-30',
    avgT20FirstInningsRuns: 149.7,
    avgOdFirstInningsRuns: 250.4,
    formats: ['test', 'odi', 't20i', 'franchise_t20', 'first_class'],
  },
];

const SEED_RIVALRIES: RivalrySummary[] = [
  {
    rivalrySlug: 'australia-vs-england',
    teamASlug: 'australia',
    teamAName: 'Australia',
    teamBSlug: 'england',
    teamBName: 'England',
    teamAType: 'national_team',
    teamBType: 'national_team',
    gender: 'men',
    matchesCount: 182,
    teamAWins: 99,
    teamBWins: 68,
    draws: 10,
    ties: 0,
    noResults: 5,
    formats: ['test', 'odi', 't20i'],
    firstMatchDate: '2003-01-01',
    lastMatchDate: '2026-09-20',
  },
];

export async function listVenues(opts: {
  q?: string;
  country?: string;
  format?: string;
  page?: number;
  pageSize?: number;
}): Promise<{ venues: PaginatedResult<VenueSummary>; countries: string[] }> {
  const page = Math.max(1, opts.page ?? 1);
  const pageSize = Math.min(100, Math.max(10, opts.pageSize ?? 50));
  const pool = getPool();
  if (!pool) {
    return {
      venues: { items: SEED_VENUES, total: SEED_VENUES.length, page: 1, pageSize, totalPages: 1 },
      countries: ['United Kingdom'],
    };
  }

  const conds: string[] = ['matches_count > 0'];
  const params: unknown[] = [];
  if (opts.q?.trim()) {
    params.push(`%${opts.q.trim()}%`);
    conds.push(`(name ILIKE $${params.length} OR COALESCE(city,'') ILIKE $${params.length} OR COALESCE(country,'') ILIKE $${params.length})`);
  }
  if (opts.country?.trim()) {
    params.push(opts.country.trim());
    conds.push(`LOWER(COALESCE(country,'')) = LOWER($${params.length})`);
  }
  if (opts.format?.trim() && ['test', 'odi', 't20i', 'franchise_t20', 'first_class', 'list_a', 'domestic_t20'].includes(opts.format.trim())) {
    params.push(opts.format.trim());
    conds.push(`$${params.length} = ANY(formats)`);
  }
  const whereSql = conds.join(' AND ');

  const [countRes, countriesRes] = await Promise.all([
    pool.query(`SELECT COUNT(*)::int AS cnt FROM mv_venue_summary WHERE ${whereSql}`, params),
    pool.query(`SELECT DISTINCT country FROM mv_venue_summary WHERE matches_count > 0 AND country IS NOT NULL AND country <> '' ORDER BY 1`),
  ]);
  const total = Number(countRes.rows[0]?.cnt ?? 0);
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages);
  const offset = (safePage - 1) * pageSize;

  const listParams = [...params, pageSize, offset];
  const rowsRes = await pool.query(
    `SELECT slug, name, city, country, matches_count, test_matches, odi_matches, t20i_matches,
            franchise_matches, domestic_matches, womens_matches, first_match_date, last_match_date,
            avg_t20_first_innings_runs, avg_od_first_innings_runs, formats
     FROM mv_venue_summary
     WHERE ${whereSql}
     ORDER BY matches_count DESC, name ASC
     LIMIT $${listParams.length - 1} OFFSET $${listParams.length}`,
    listParams,
  );

  return {
    venues: {
      items: rowsRes.rows.map((r) => ({
        slug: r.slug,
        name: r.name,
        city: r.city,
        country: r.country,
        matchesCount: Number(r.matches_count),
        testMatches: Number(r.test_matches),
        odiMatches: Number(r.odi_matches),
        t20iMatches: Number(r.t20i_matches),
        franchiseMatches: Number(r.franchise_matches),
        domesticMatches: Number(r.domestic_matches),
        womensMatches: Number(r.womens_matches),
        firstMatchDate: isoDate(r.first_match_date),
        lastMatchDate: isoDate(r.last_match_date),
        avgT20FirstInningsRuns: r.avg_t20_first_innings_runs !== null ? Number(r.avg_t20_first_innings_runs) : null,
        avgOdFirstInningsRuns: r.avg_od_first_innings_runs !== null ? Number(r.avg_od_first_innings_runs) : null,
        formats: Array.isArray(r.formats) ? r.formats : [],
      })),
      total,
      page: safePage,
      pageSize,
      totalPages,
    },
    countries: countriesRes.rows.map((r) => String(r.country)),
  };
}

export async function getVenueBySlug(slug: string): Promise<{
  venue: VenueSummary;
  topRunScorers: VenuePlayerRow[];
  topWicketTakers: VenuePlayerRow[];
  recentMatches: MatchListItem[];
} | null> {
  const pool = getPool();
  if (!pool) {
    const found = SEED_VENUES.find((v) => v.slug === slug);
    return found ? { venue: found, topRunScorers: [], topWicketTakers: [], recentMatches: [] } : null;
  }

  const vRes = await pool.query(
    `SELECT venue_id, slug, name, city, country, matches_count, test_matches, odi_matches, t20i_matches,
            franchise_matches, domestic_matches, womens_matches, first_match_date, last_match_date,
            avg_t20_first_innings_runs, avg_od_first_innings_runs, formats
     FROM mv_venue_summary
     WHERE slug = $1`,
    [slug],
  );
  if (vRes.rows.length === 0) return null;
  const r = vRes.rows[0];
  const venueId = r.venue_id;

  const [runsRes, wktsRes, matchRes] = await Promise.all([
    pool.query(
      `SELECT p.slug, p.full_name, p.nationality, vps.matches, vps.runs, vps.highest_score,
              vps.hundreds, vps.fifties, vps.wickets, vps.five_wickets
       FROM venue_player_stats vps
       JOIN persons p ON p.id = vps.person_id
       WHERE vps.venue_id = $1 AND vps.runs > 0
       ORDER BY vps.runs DESC, vps.matches ASC
       LIMIT 15`,
      [venueId],
    ),
    pool.query(
      `SELECT p.slug, p.full_name, p.nationality, vps.matches, vps.runs, vps.highest_score,
              vps.hundreds, vps.fifties, vps.wickets, vps.five_wickets
       FROM venue_player_stats vps
       JOIN persons p ON p.id = vps.person_id
       WHERE vps.venue_id = $1 AND vps.wickets > 0
       ORDER BY vps.wickets DESC, vps.matches ASC
       LIMIT 15`,
      [venueId],
    ),
    pool.query(
      `SELECT m.cricsheet_match_id, m.match_date, c.slug AS comp_slug, c.name AS comp_name,
              m.format, m.gender, m.season_label,
              ta.slug AS ta_slug, ta.name AS ta_name,
              tb.slug AS tb_slug, tb.name AS tb_name,
              tw.slug AS win_slug, tw.name AS win_name,
              m.result_type, m.margin_text,
              pom.slug AS pom_slug, pom.full_name AS pom_name,
              m.innings_scores
       FROM matches m
       JOIN competitions c ON c.id = m.competition_id
       JOIN teams ta ON ta.id = m.team_a_id
       JOIN teams tb ON tb.id = m.team_b_id
       LEFT JOIN teams tw ON tw.id = m.winner_team_id
       LEFT JOIN persons pom ON pom.id = m.player_of_match_id
       WHERE m.venue_id = $1
       ORDER BY m.match_date DESC, m.cricsheet_match_id DESC
       LIMIT 20`,
      [venueId],
    ),
  ]);

  const mapPlayer = (x: any): VenuePlayerRow => ({
    slug: x.slug,
    fullName: x.full_name,
    nationality: x.nationality,
    matches: Number(x.matches),
    runs: Number(x.runs),
    highestScore: x.highest_score !== null ? Number(x.highest_score) : null,
    hundreds: Number(x.hundreds),
    fifties: Number(x.fifties),
    wickets: Number(x.wickets),
    fiveWickets: Number(x.five_wickets),
  });

  return {
    venue: {
      slug: r.slug,
      name: r.name,
      city: r.city,
      country: r.country,
      matchesCount: Number(r.matches_count),
      testMatches: Number(r.test_matches),
      odiMatches: Number(r.odi_matches),
      t20iMatches: Number(r.t20i_matches),
      franchiseMatches: Number(r.franchise_matches),
      domesticMatches: Number(r.domestic_matches),
      womensMatches: Number(r.womens_matches),
      firstMatchDate: isoDate(r.first_match_date),
      lastMatchDate: isoDate(r.last_match_date),
      avgT20FirstInningsRuns: r.avg_t20_first_innings_runs !== null ? Number(r.avg_t20_first_innings_runs) : null,
      avgOdFirstInningsRuns: r.avg_od_first_innings_runs !== null ? Number(r.avg_od_first_innings_runs) : null,
      formats: Array.isArray(r.formats) ? r.formats : [],
    },
    topRunScorers: runsRes.rows.map(mapPlayer),
    topWicketTakers: wktsRes.rows.map(mapPlayer),
    recentMatches: matchRes.rows.map((m) => ({
      cricsheetMatchId: m.cricsheet_match_id,
      matchDate: isoDate(m.match_date) ?? '',
      competitionSlug: m.comp_slug,
      competitionName: m.comp_name,
      format: m.format,
      gender: m.gender,
      seasonLabel: m.season_label,
      teamASlug: m.ta_slug,
      teamAName: m.ta_name,
      teamBSlug: m.tb_slug,
      teamBName: m.tb_name,
      winnerSlug: m.win_slug,
      winnerName: m.win_name,
      resultType: m.result_type,
      marginText: m.margin_text,
      venueSlug: r.slug,
      venueName: r.name,
      playerOfMatchSlug: m.pom_slug,
      playerOfMatchName: m.pom_name,
      inningsScores: Array.isArray(m.innings_scores) ? m.innings_scores : [],
    })),
  };
}

export async function listRivalries(opts: {
  q?: string;
  gender?: string;
  category?: string;
  page?: number;
  pageSize?: number;
}): Promise<PaginatedResult<RivalrySummary>> {
  const page = Math.max(1, opts.page ?? 1);
  const pageSize = Math.min(100, Math.max(10, opts.pageSize ?? 50));
  const pool = getPool();
  if (!pool) {
    return { items: SEED_RIVALRIES, total: SEED_RIVALRIES.length, page: 1, pageSize, totalPages: 1 };
  }

  const conds: string[] = ['matches_count >= 2'];
  const params: unknown[] = [];
  if (opts.q?.trim()) {
    params.push(`%${opts.q.trim()}%`);
    conds.push(`(team_a_name ILIKE $${params.length} OR team_b_name ILIKE $${params.length})`);
  }
  if (opts.gender === 'men' || opts.gender === 'women') {
    params.push(opts.gender);
    conds.push(`gender = $${params.length}`);
  }
  if (opts.category === 'international') {
    conds.push(`team_a_type = 'national_team' AND team_b_type = 'national_team'`);
  } else if (opts.category === 'franchise') {
    conds.push(`team_a_type = 'franchise' AND team_b_type = 'franchise'`);
  } else if (opts.category === 'domestic') {
    conds.push(`team_a_type IN ('county','domestic_state') AND team_b_type IN ('county','domestic_state')`);
  }
  const whereSql = conds.join(' AND ');

  const countRes = await pool.query(`SELECT COUNT(*)::int AS cnt FROM mv_team_rivalries WHERE ${whereSql}`, params);
  const total = Number(countRes.rows[0]?.cnt ?? 0);
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages);
  const offset = (safePage - 1) * pageSize;

  const rowsRes = await pool.query(
    `SELECT rivalry_slug, team_a_slug, team_a_name, team_b_slug, team_b_name,
            team_a_type, team_b_type, gender, matches_count, team_a_wins, team_b_wins,
            draws, ties, no_results, formats, first_match_date, last_match_date
     FROM mv_team_rivalries
     WHERE ${whereSql}
     ORDER BY matches_count DESC, rivalry_slug ASC
     LIMIT $${params.length + 1} OFFSET $${params.length + 2}`,
    [...params, pageSize, offset],
  );

  return {
    items: rowsRes.rows.map((r) => ({
      rivalrySlug: r.rivalry_slug,
      teamASlug: r.team_a_slug,
      teamAName: r.team_a_name,
      teamBSlug: r.team_b_slug,
      teamBName: r.team_b_name,
      teamAType: r.team_a_type,
      teamBType: r.team_b_type,
      gender: r.gender,
      matchesCount: Number(r.matches_count),
      teamAWins: Number(r.team_a_wins),
      teamBWins: Number(r.team_b_wins),
      draws: Number(r.draws),
      ties: Number(r.ties),
      noResults: Number(r.no_results),
      formats: Array.isArray(r.formats) ? r.formats : [],
      firstMatchDate: isoDate(r.first_match_date),
      lastMatchDate: isoDate(r.last_match_date),
    })),
    total,
    page: safePage,
    pageSize,
    totalPages,
  };
}

export async function getRivalryBySlug(slug: string): Promise<{
  rivalry: RivalrySummary;
  formatSplits: RivalryFormatSplit[];
  recentMatches: MatchListItem[];
} | null> {
  const pool = getPool();
  if (!pool) {
    const found = SEED_RIVALRIES.find((r) => r.rivalrySlug === slug);
    return found ? { rivalry: found, formatSplits: [], recentMatches: [] } : null;
  }

  const rRes = await pool.query(
    `SELECT rivalry_slug, team_a_id, team_b_id, team_a_slug, team_a_name, team_b_slug, team_b_name,
            team_a_type, team_b_type, gender, matches_count, team_a_wins, team_b_wins,
            draws, ties, no_results, formats, first_match_date, last_match_date
     FROM mv_team_rivalries
     WHERE rivalry_slug = $1`,
    [slug],
  );
  if (rRes.rows.length === 0) return null;
  const r = rRes.rows[0];

  const [splitRes, matchRes] = await Promise.all([
    pool.query(
      `SELECT format,
              COUNT(*)::int AS matches_count,
              COUNT(*) FILTER (WHERE winner_team_id = $1)::int AS a_wins,
              COUNT(*) FILTER (WHERE winner_team_id = $2)::int AS b_wins,
              COUNT(*) FILTER (WHERE result_type = 'draw')::int AS draws,
              COUNT(*) FILTER (WHERE result_type = 'tie')::int AS ties,
              COUNT(*) FILTER (WHERE result_type = 'no_result')::int AS no_results
       FROM matches
       WHERE gender = $3
         AND ((team_a_id = $1 AND team_b_id = $2) OR (team_a_id = $2 AND team_b_id = $1))
       GROUP BY format
       ORDER BY matches_count DESC`,
      [r.team_a_id, r.team_b_id, r.gender],
    ),
    pool.query(
      `SELECT m.cricsheet_match_id, m.match_date, c.slug AS comp_slug, c.name AS comp_name,
              m.format, m.gender, m.season_label,
              ta.slug AS ta_slug, ta.name AS ta_name,
              tb.slug AS tb_slug, tb.name AS tb_name,
              tw.slug AS win_slug, tw.name AS win_name,
              m.result_type, m.margin_text,
              v.slug AS venue_slug, v.name AS venue_name,
              pom.slug AS pom_slug, pom.full_name AS pom_name,
              m.innings_scores
       FROM matches m
       JOIN competitions c ON c.id = m.competition_id
       JOIN teams ta ON ta.id = m.team_a_id
       JOIN teams tb ON tb.id = m.team_b_id
       LEFT JOIN teams tw ON tw.id = m.winner_team_id
       LEFT JOIN venues v ON v.id = m.venue_id
       LEFT JOIN persons pom ON pom.id = m.player_of_match_id
       WHERE m.gender = $3
         AND ((m.team_a_id = $1 AND m.team_b_id = $2) OR (m.team_a_id = $2 AND m.team_b_id = $1))
       ORDER BY m.match_date DESC, m.cricsheet_match_id DESC
       LIMIT 25`,
      [r.team_a_id, r.team_b_id, r.gender],
    ),
  ]);

  return {
    rivalry: {
      rivalrySlug: r.rivalry_slug,
      teamASlug: r.team_a_slug,
      teamAName: r.team_a_name,
      teamBSlug: r.team_b_slug,
      teamBName: r.team_b_name,
      teamAType: r.team_a_type,
      teamBType: r.team_b_type,
      gender: r.gender,
      matchesCount: Number(r.matches_count),
      teamAWins: Number(r.team_a_wins),
      teamBWins: Number(r.team_b_wins),
      draws: Number(r.draws),
      ties: Number(r.ties),
      noResults: Number(r.no_results),
      formats: Array.isArray(r.formats) ? r.formats : [],
      firstMatchDate: isoDate(r.first_match_date),
      lastMatchDate: isoDate(r.last_match_date),
    },
    formatSplits: splitRes.rows.map((s) => ({
      format: s.format,
      matchesCount: Number(s.matches_count),
      teamAWins: Number(s.a_wins),
      teamBWins: Number(s.b_wins),
      draws: Number(s.draws),
      ties: Number(s.ties),
      noResults: Number(s.no_results),
    })),
    recentMatches: matchRes.rows.map((m) => ({
      cricsheetMatchId: m.cricsheet_match_id,
      matchDate: isoDate(m.match_date) ?? '',
      competitionSlug: m.comp_slug,
      competitionName: m.comp_name,
      format: m.format,
      gender: m.gender,
      seasonLabel: m.season_label,
      teamASlug: m.ta_slug,
      teamAName: m.ta_name,
      teamBSlug: m.tb_slug,
      teamBName: m.tb_name,
      winnerSlug: m.win_slug,
      winnerName: m.win_name,
      resultType: m.result_type,
      marginText: m.margin_text,
      venueSlug: m.venue_slug,
      venueName: m.venue_name,
      playerOfMatchSlug: m.pom_slug,
      playerOfMatchName: m.pom_name,
      inningsScores: Array.isArray(m.innings_scores) ? m.innings_scores : [],
    })),
  };
}

export async function getGlobalRecords(): Promise<GlobalRecordsPayload> {
  const pool = getPool();
  if (!pool) {
    return {
      backend: 'seed',
      cricsheetCareerRuns: [],
      cricsheetCareerWickets: [],
      cricsheetMostMatches: [],
      cricsheetMostHundreds: [],
      cricsheetMostFiveWickets: [],
      archiveTestRuns: [],
      archiveTestWickets: [],
      archiveOdiRuns: [],
      archiveOdiWickets: [],
      singleSeasonRuns: [],
      singleSeasonWickets: [],
    };
  }

  const [
    csRuns,
    csWkts,
    csMatches,
    cs100s,
    cs5w,
    archTestRuns,
    archTestWkts,
    archOdiRuns,
    archOdiWkts,
    ssRuns,
    ssWkts,
  ] = await Promise.all([
    pool.query(`SELECT slug, full_name, nationality, total_runs AS val, (total_matches || ' M') AS sec FROM mv_player_career_summary WHERE is_indexable AND total_runs > 0 ORDER BY total_runs DESC LIMIT 10`),
    pool.query(`SELECT slug, full_name, nationality, total_wickets AS val, (total_matches || ' M') AS sec FROM mv_player_career_summary WHERE is_indexable AND total_wickets > 0 ORDER BY total_wickets DESC LIMIT 10`),
    pool.query(`SELECT slug, full_name, nationality, total_matches AS val, (total_runs || ' R · ' || total_wickets || ' W') AS sec FROM mv_player_career_summary WHERE is_indexable AND total_matches > 0 ORDER BY total_matches DESC LIMIT 10`),
    pool.query(`SELECT mv.slug, mv.full_name, mv.nationality, SUM(ps.hundreds)::int AS val, (mv.total_runs || ' R') AS sec FROM player_seasons ps JOIN mv_player_career_summary mv ON mv.person_id = ps.person_id WHERE ps.source_id='cricsheet' AND ps.hundreds > 0 GROUP BY mv.person_id, mv.slug, mv.full_name, mv.nationality, mv.total_runs ORDER BY val DESC LIMIT 10`),
    pool.query(`SELECT mv.slug, mv.full_name, mv.nationality, SUM(ps.five_wickets)::int AS val, (mv.total_wickets || ' W') AS sec FROM player_seasons ps JOIN mv_player_career_summary mv ON mv.person_id = ps.person_id WHERE ps.source_id='cricsheet' AND ps.five_wickets > 0 GROUP BY mv.person_id, mv.slug, mv.full_name, mv.nationality, mv.total_wickets ORDER BY val DESC LIMIT 10`),
    pool.query(`SELECT p.slug, p.full_name, p.nationality, t.runs AS val, (t.matches || ' M · Avg ' || COALESCE(t.batting_avg::text, '—')) AS sec FROM player_career_totals t JOIN persons p ON p.id=t.person_id WHERE t.format='test' AND t.runs > 0 ORDER BY t.runs DESC LIMIT 10`),
    pool.query(`SELECT p.slug, p.full_name, p.nationality, t.wickets AS val, (t.matches || ' M · Avg ' || COALESCE(t.bowling_avg::text, '—')) AS sec FROM player_career_totals t JOIN persons p ON p.id=t.person_id WHERE t.format='test' AND t.wickets > 0 ORDER BY t.wickets DESC LIMIT 10`),
    pool.query(`SELECT p.slug, p.full_name, p.nationality, t.runs AS val, (t.matches || ' M · Avg ' || COALESCE(t.batting_avg::text, '—')) AS sec FROM player_career_totals t JOIN persons p ON p.id=t.person_id WHERE t.format='odi' AND t.runs > 0 ORDER BY t.runs DESC LIMIT 10`),
    pool.query(`SELECT p.slug, p.full_name, p.nationality, t.wickets AS val, (t.matches || ' M · Avg ' || COALESCE(t.bowling_avg::text, '—')) AS sec FROM player_career_totals t JOIN persons p ON p.id=t.person_id WHERE t.format='odi' AND t.wickets > 0 ORDER BY t.wickets DESC LIMIT 10`),
    pool.query(`SELECT p.slug, p.full_name, t.name AS team_name, c.slug AS comp_slug, c.name AS comp_name, ps.season_label, ps.format, ps.matches, ps.runs, COALESCE(ps.wickets,0) AS wickets, COALESCE(ps.hundreds,0) AS hundreds, COALESCE(ps.five_wickets,0) AS five_wickets FROM player_seasons ps JOIN persons p ON p.id=ps.person_id JOIN teams t ON t.id=ps.team_id JOIN competitions c ON c.id=ps.competition_id WHERE ps.source_id='cricsheet' AND ps.runs IS NOT NULL AND ps.runs > 0 ORDER BY ps.runs DESC LIMIT 10`),
    pool.query(`SELECT p.slug, p.full_name, t.name AS team_name, c.slug AS comp_slug, c.name AS comp_name, ps.season_label, ps.format, ps.matches, COALESCE(ps.runs,0) AS runs, ps.wickets, COALESCE(ps.hundreds,0) AS hundreds, COALESCE(ps.five_wickets,0) AS five_wickets FROM player_seasons ps JOIN persons p ON p.id=ps.person_id JOIN teams t ON t.id=ps.team_id JOIN competitions c ON c.id=ps.competition_id WHERE ps.source_id='cricsheet' AND ps.wickets IS NOT NULL AND ps.wickets > 0 ORDER BY ps.wickets DESC LIMIT 10`),
  ]);

  const mapRec = (label: string) => (r: any): RecordRow => ({
    slug: r.slug,
    fullName: r.full_name,
    nationality: r.nationality,
    value: Number(r.val),
    secondary: String(r.sec ?? ''),
    sourceLabel: label,
  });

  const mapPeak = (r: any): SingleSeasonPeakRow => ({
    slug: r.slug,
    fullName: r.full_name,
    teamName: r.team_name,
    competitionSlug: r.comp_slug,
    competitionName: r.comp_name,
    seasonLabel: r.season_label,
    format: r.format,
    matches: Number(r.matches),
    runs: Number(r.runs),
    wickets: Number(r.wickets),
    hundreds: Number(r.hundreds),
    fiveWickets: Number(r.five_wickets),
  });

  return {
    backend: 'postgres',
    cricsheetCareerRuns: csRuns.rows.map(mapRec('Cricsheet')),
    cricsheetCareerWickets: csWkts.rows.map(mapRec('Cricsheet')),
    cricsheetMostMatches: csMatches.rows.map(mapRec('Cricsheet')),
    cricsheetMostHundreds: cs100s.rows.map(mapRec('Cricsheet')),
    cricsheetMostFiveWickets: cs5w.rows.map(mapRec('Cricsheet')),
    archiveTestRuns: archTestRuns.rows.map(mapRec('Career Archive')),
    archiveTestWickets: archTestWkts.rows.map(mapRec('Career Archive')),
    archiveOdiRuns: archOdiRuns.rows.map(mapRec('Career Archive')),
    archiveOdiWickets: archOdiWkts.rows.map(mapRec('Career Archive')),
    singleSeasonRuns: ssRuns.rows.map(mapPeak),
    singleSeasonWickets: ssWkts.rows.map(mapPeak),
  };
}

export async function getAllVenueSlugs(): Promise<string[]> {
  const pool = getPool();
  if (!pool) return SEED_VENUES.map((v) => v.slug);
  const res = await pool.query(`SELECT slug FROM mv_venue_summary WHERE matches_count > 0 ORDER BY matches_count DESC, slug ASC`);
  return res.rows.map((r) => String(r.slug));
}

export async function getAllRivalrySlugs(): Promise<string[]> {
  const pool = getPool();
  if (!pool) return SEED_RIVALRIES.map((r) => r.rivalrySlug);
  const res = await pool.query(`SELECT rivalry_slug FROM mv_team_rivalries WHERE matches_count >= 2 ORDER BY matches_count DESC, rivalry_slug ASC`);
  return res.rows.map((r) => String(r.rivalry_slug));
}
