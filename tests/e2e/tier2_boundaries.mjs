import assert from 'node:assert/strict';
import { defineTest } from './lib/registry.mjs';

function stripScriptsAndStyles(html) {
  return String(html || '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, ' ');
}

function assertNoBadStatTokens(page, label) {
  const visible = stripScriptsAndStyles(page.text);
  assert.doesNotMatch(
    visible,
    /\bNaN\b|\bInfinity\b|\bundefined\b/,
    `${label}: rendered HTML leaked NaN, Infinity, or undefined`,
  );
  assert.equal(
    page.jsonLdErrors.length,
    0,
    `${label}: malformed JSON-LD: ${JSON.stringify(page.jsonLdErrors)}`,
  );
  const ldStr = JSON.stringify(page.jsonLd);
  assert.doesNotMatch(ldStr, /\bNaN\b|\bInfinity\b/, `${label}: JSON-LD leaked NaN or Infinity`);
}

function extractTbodyHtml(html) {
  const match = /<tbody\b[^>]*>([\s\S]*?)<\/tbody>/i.exec(html);
  return match ? match[1] : '';
}

function extractEntityLinks(html, prefix) {
  const re = new RegExp(
    `href=["'](${prefix.replace(/\//g, '\\/')}[a-z0-9-]+)(?:[?#][^"']*)?["']`,
    'gi',
  );
  const found = new Set();
  let m;
  while ((m = re.exec(html)) !== null) {
    found.add(m[1]);
  }
  return found;
}

/**
 * O(N) HTML tag-attribute stripper respecting single- and double-quoted attribute values.
 * Skips `<!-- ... -->` HTML comments before tag-attribute scanning so quotes inside comments
 * cannot confuse quote tracking, and removes attribute contents inside `<tag ...>` so safe
 * attribute-escaped strings like `<input value="&#34;><script>alert(1)</script>">` do not
 * trigger false positives, while any real attribute breakout (`value=""><script>alert(1)</script>`)
 * or raw body injection leaves `<script>alert(1)</script>` intact outside tag attributes.
 */
function stripHtmlTagAttributes(html) {
  const s = String(html || '');
  let out = '';
  let i = 0;
  const n = s.length;

  while (i < n) {
    const ch = s[i];
    if (ch === '<' && s.startsWith('<!--', i)) {
      const end = s.indexOf('-->', i + 2);
      i = end === -1 ? n : end + 3;
      continue;
    }
    if (ch === '<' && i + 1 < n && /[a-zA-Z/!]/.test(s[i + 1])) {
      let j = i + 1;
      while (j < n && !/[\s>]/.test(s[j])) j += 1;
      const tagHead = s.slice(i, j);
      let quote = null;
      while (j < n) {
        const c = s[j];
        if (quote) {
          if (c === quote) quote = null;
        } else if (c === '"' || c === "'") {
          quote = c;
        } else if (c === '>') {
          j += 1;
          break;
        }
        j += 1;
      }
      out += `${tagHead}>`;
      i = j;
    } else {
      out += ch;
      i += 1;
    }
  }
  return out;
}

function assertNoXssInjection(page, label) {
  assert.equal(
    page.jsonLdErrors.length,
    0,
    `${label}: XSS payload corrupted JSON-LD: ${JSON.stringify(page.jsonLdErrors)}`,
  );
  const ldBlocks = [...page.text.matchAll(/<script\b[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi)];
  for (const b of ldBlocks) {
    assert.ok(
      !/<\/script>/i.test(b[1]),
      `${label}: raw </script> breakout detected inside JSON-LD block`,
    );
  }

  assert.ok(
    !page.text.includes('"><script>alert(1)</script>'),
    `${label}: raw unescaped quote+script breakout ("><script>alert(1)</script>) reflected in HTML`,
  );

  const outsideAttrs = stripHtmlTagAttributes(page.text);
  assert.doesNotMatch(
    outsideAttrs,
    /<script\b[^>]*>[\s\S]*?alert\s*\(\s*1\s*\)[\s\S]*?<\/script>/i,
    `${label}: executable <script>alert(1)</script> element injected outside HTML attributes`,
  );
}

export const tests = [
  // =========================================================================
  // FEATURE F1 — Data Integrity Remediation Boundaries (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F1-01',
    tier: 2,
    feature: 'F1',
    title: '3 wrong-person hex collisions remediated (yashasvi-jaiswal, glenn-maxwell, meg-lanning)',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const slugs = fixtures.COLLISION_TARGETS.map((c) => c.slug);
      const rows = await db.rows(
        `SELECT p.slug, p.nationality, p.national_team_codes, p.gender,
                pcs.test_matches,
                cs.external_id AS cricsheet_id,
                ci.external_id AS cricinfo_id
         FROM persons p
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         LEFT JOIN person_external_ids cs ON cs.person_id = p.id AND cs.source_id = 'cricsheet'
         LEFT JOIN person_external_ids ci ON ci.person_id = p.id AND ci.source_id = 'cricinfo_key'
         WHERE p.slug = ANY($1::text[])`,
        [slugs],
      );
      const bySlug = new Map(rows.map((r) => [r.slug, r]));

      for (const target of fixtures.COLLISION_TARGETS) {
        const rec = bySlug.get(target.slug);
        assert.ok(rec, `Collision target "${target.slug}" missing from persons/MV`);
        assert.equal(
          rec.cricsheet_id,
          target.realHex,
          `${target.slug}: cricsheet=${rec.cricsheet_id} expected ${target.realHex} (hijacked=${target.wrongHex})`,
        );
        assert.equal(
          rec.cricinfo_id,
          target.realCricinfo,
          `${target.slug}: cricinfo_key=${rec.cricinfo_id} expected ${target.realCricinfo} (hijacked=${target.wrongCricinfo})`,
        );
        assert.equal(rec.nationality, target.expectedNation, `${target.slug}: nationality=${rec.nationality}`);
        assert.equal(rec.gender, target.expectedGender, `${target.slug}: gender=${rec.gender}`);
        assert.ok(
          !(rec.national_team_codes || []).includes(target.forbiddenTeamCode),
          `${target.slug}: forbidden hijacked team code ${target.forbiddenTeamCode} still present in ${JSON.stringify(rec.national_team_codes)}`,
        );
        assert.ok(
          Number(rec.test_matches) < target.maxTestMatches,
          `${target.slug}: test_matches=${rec.test_matches} exceeds plausible bound < ${target.maxTestMatches}`,
        );
      }

      // Specific cross-contamination checks for Maxwell (Abbas 2021+ county/Pakistan stints) & Lanning
      const maxwellAbbasStints = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN persons p ON p.id = ps.person_id
        JOIN teams t ON t.id = ps.team_id
        WHERE p.slug = 'glenn-maxwell'
          AND (
            t.slug IN ('derbyshire', 'nottinghamshire', 'pakistan')
            OR (t.slug = 'hampshire' AND ps.season_start_year >= 2021)
          )
      `);
      assert.equal(maxwellAbbasStints, 0, `glenn-maxwell still has ${maxwellAbbasStints} Mohammad Abbas stints`);

      const lanningMensIpl = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN persons p ON p.id = ps.person_id
        JOIN competitions c ON c.id = ps.competition_id
        WHERE p.slug = 'meg-lanning' AND c.slug = 'indian-premier-league'
      `);
      assert.equal(lanningMensIpl, 0, `meg-lanning still has ${lanningMensIpl} men's IPL (Krunal Pandya) stints`);

      // Old split twin slugs must be gone
      const oldTwins = await db.rows(
        `SELECT slug FROM persons WHERE slug = ANY($1::text[])`,
        [fixtures.COLLISION_TARGETS.map((c) => c.baselineSplitSlug)],
      );
      assert.deepEqual(oldTwins.map((r) => r.slug), [], 'Old split twin slugs for collision targets still exist');

      // HTTP verification
      for (const target of fixtures.COLLISION_TARGETS) {
        const page = await http.getHtml(baseUrl, `/players/${target.slug}`);
        assert.equal(page.status, 200, `/players/${target.slug}: expected 200, got ${page.status}`);
        assert.ok(page.text.includes(target.realHex), `/players/${target.slug}: missing real hex ${target.realHex}`);
        assert.ok(!page.text.includes(target.wrongHex), `/players/${target.slug}: still renders hijacked hex ${target.wrongHex}`);
        const visible = stripScriptsAndStyles(page.text);
        assert.doesNotMatch(visible, /AUS\s*\/\s*IND|AUS\s*\/\s*PAK/i, `/players/${target.slug}: still shows false dual-national badge`);
      }
    },
  }),

  defineTest({
    id: 'T2-F1-02',
    tier: 2,
    feature: 'F1',
    title: '8 double-counted legends stay within plausible single-career bounds with zero multi-year range seasons',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const slugs = fixtures.DOUBLE_COUNT_TARGETS.map((t) => t.slug);
      const rows = await db.rows(
        `SELECT slug, test_matches, odi_matches, t20i_matches, franchise_t20_matches
         FROM mv_player_career_summary
         WHERE slug = ANY($1::text[])`,
        [slugs],
      );
      const bySlug = new Map(rows.map((r) => [r.slug, r]));

      for (const t of fixtures.DOUBLE_COUNT_TARGETS) {
        const rec = bySlug.get(t.slug);
        assert.ok(rec, `Legend "${t.slug}" missing from mv_player_career_summary`);
        const tm = Number(rec.test_matches);
        const om = Number(rec.odi_matches);
        const t20m = Number(rec.t20i_matches);
        assert.ok(tm >= t.test[0] && tm <= t.test[1], `${t.slug}: test_matches=${tm} outside [${t.test[0]}, ${t.test[1]}]`);
        assert.ok(om >= t.odi[0] && om <= t.odi[1], `${t.slug}: odi_matches=${om} outside [${t.odi[0]}, ${t.odi[1]}]`);
        assert.ok(t20m >= t.t20i[0] && t20m <= t.t20i[1], `${t.slug}: t20i_matches=${t20m} outside [${t.t20i[0]}, ${t.t20i[1]}]`);
        if (t.franchiseT20) {
          const fm = Number(rec.franchise_t20_matches);
          assert.ok(
            fm >= t.franchiseT20[0] && fm <= t.franchiseT20[1],
            `${t.slug}: franchise_t20_matches=${fm} outside [${t.franchiseT20[0]}, ${t.franchiseT20[1]}]`,
          );
        }
      }

      const rangeCount = await db.scalarNumber(
        `SELECT COUNT(*)::int
         FROM player_seasons ps
         JOIN persons p ON p.id = ps.person_id
         WHERE p.slug = ANY($1::text[])
           AND ps.season_label ~ '^[0-9]{4}-[0-9]{2,4}$'`,
        [slugs],
      );
      assert.equal(rangeCount, 0, `Expected 0 hyphenated range season rows on the 8 legends, found ${rangeCount}`);

      for (const slug of ['virat-kohli', 'rohit-sharma']) {
        const page = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(page.status, 200);
        const vis = stripScriptsAndStyles(page.text);
        assert.doesNotMatch(vis, /\b(2007-24|2008-24|2011-24)\b/, `/players/${slug}: range season string leaked in HTML`);
      }
    },
  }),

  defineTest({
    id: 'T2-F1-03',
    tier: 2,
    feature: 'F1',
    title: 'All 30 split flagship rows unified onto real Cricsheet hexes & corrected Cricinfo IDs with zero orphan twins/fake hexes',
    modes: ['live'],
    async run({ db, fixtures }) {
      const cleanSlugs = fixtures.SPLIT_FLAGSHIP_PLAYERS.map((p) => p.cleanSlug);
      const fakeHexes = fixtures.SPLIT_FLAGSHIP_PLAYERS.map((p) => p.fakeSeedHex);
      const splitSlugs = fixtures.SPLIT_FLAGSHIP_PLAYERS.map((p) => p.baselineSplitSlug).filter(Boolean);

      const rows = await db.rows(
        `SELECT p.slug,
                cs.external_id AS cricsheet_id,
                ci.external_id AS cricinfo_id
         FROM persons p
         LEFT JOIN person_external_ids cs ON cs.person_id = p.id AND cs.source_id = 'cricsheet'
         LEFT JOIN person_external_ids ci ON ci.person_id = p.id AND ci.source_id = 'cricinfo_key'
         WHERE p.slug = ANY($1::text[])`,
        [cleanSlugs],
      );
      const bySlug = new Map(rows.map((r) => [r.slug, r]));

      const mismatches = [];
      for (const item of fixtures.SPLIT_FLAGSHIP_PLAYERS) {
        const rec = bySlug.get(item.cleanSlug);
        if (!rec) {
          mismatches.push(`${item.cleanSlug}: missing`);
        } else {
          if (rec.cricsheet_id !== item.realHex) {
            mismatches.push(`${item.cleanSlug}: cricsheet=${rec.cricsheet_id} expected ${item.realHex}`);
          }
          if (rec.cricinfo_id !== item.realCricinfo) {
            mismatches.push(`${item.cleanSlug}: cricinfo=${rec.cricinfo_id} expected ${item.realCricinfo}`);
          }
        }
      }
      assert.deepEqual(mismatches, [], `Split flagship unification failures (${mismatches.length}): ${mismatches.slice(0, 8).join('; ')}`);

      const remainingFakes = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM person_external_ids WHERE source_id = 'cricsheet' AND external_id = ANY($1::text[])`,
        [fakeHexes],
      );
      assert.equal(remainingFakes, 0, `Found ${remainingFakes} fake placeholder seed Cricsheet hexes still in DB`);

      const remainingTwins = await db.rows(
        `SELECT slug FROM persons WHERE slug = ANY($1::text[])`,
        [splitSlugs],
      );
      assert.deepEqual(
        remainingTwins.map((r) => r.slug),
        [],
        `Found ${remainingTwins.length} orphaned split twin slugs still in persons`,
      );
    },
  }),

  defineTest({
    id: 'T2-F1-04',
    tier: 2,
    feature: 'F1',
    title: 'Zero negative or mathematically impossible stats across player_seasons and player_career_totals',
    modes: ['live'],
    async run({ db }) {
      const psNeg = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM player_seasons
        WHERE matches < 0
           OR COALESCE(innings_batted, 0) < 0
           OR COALESCE(runs, 0) < 0
           OR COALESCE(fifties, 0) < 0
           OR COALESCE(hundreds, 0) < 0
           OR COALESCE(overs_bowled, 0) < 0
           OR COALESCE(wickets, 0) < 0
           OR COALESCE(five_wickets, 0) < 0
           OR COALESCE(catches, 0) < 0
           OR COALESCE(stumpings, 0) < 0
      `);
      assert.equal(psNeg, 0, `Found ${psNeg} negative stat rows in player_seasons`);

      const innsOverflow = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM player_seasons
        WHERE innings_batted IS NOT NULL
          AND matches > 0
          AND innings_batted > (matches * 2)
      `);
      assert.equal(innsOverflow, 0, `Found ${innsOverflow} player_seasons rows with impossible innings_batted > matches * 2`);

      const milestoneOverflow = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM player_seasons
        WHERE innings_batted IS NOT NULL
          AND (COALESCE(hundreds, 0) + COALESCE(fifties, 0)) > innings_batted
      `);
      assert.equal(milestoneOverflow, 0, `Found ${milestoneOverflow} rows where hundreds + fifties > innings_batted`);

      const pctNeg = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM player_career_totals
        WHERE matches < 0
           OR COALESCE(innings_batted, 0) < 0
           OR COALESCE(not_outs, 0) < 0
           OR COALESCE(runs, 0) < 0
           OR COALESCE(hundreds, 0) < 0
           OR COALESCE(fifties, 0) < 0
           OR COALESCE(balls_bowled, 0) < 0
           OR COALESCE(overs_bowled, 0) < 0
           OR COALESCE(runs_conceded, 0) < 0
           OR COALESCE(wickets, 0) < 0
           OR COALESCE(five_wickets, 0) < 0
           OR COALESCE(ten_wickets, 0) < 0
           OR COALESCE(catches, 0) < 0
           OR COALESCE(stumpings, 0) < 0
      `);
      assert.equal(pctNeg, 0, `Found ${pctNeg} negative stat rows in player_career_totals`);

      const pctNotOutOverflow = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM player_career_totals
        WHERE innings_batted IS NOT NULL
          AND not_outs IS NOT NULL
          AND not_outs > innings_batted
      `);
      assert.equal(pctNotOutOverflow, 0, `Found ${pctNotOutOverflow} player_career_totals rows with not_outs > innings_batted`);
    },
  }),

  defineTest({
    id: 'T2-F1-05',
    tier: 2,
    feature: 'F1',
    title: 'unverified-stub-cricketer DB and MV non-indexable guardrail preserved',
    modes: ['live'],
    async run({ db, fixtures }) {
      const stubSlug = fixtures.STUB_PLAYER.slug;
      const mv = await db.one(
        `SELECT is_indexable, total_stints, has_career_archive, evidence_tier,
                total_matches, total_runs, total_wickets
         FROM mv_player_career_summary
         WHERE slug = $1`,
        [stubSlug],
      );
      assert.ok(mv, `${stubSlug} missing from mv_player_career_summary`);
      assert.equal(mv.is_indexable, false, `${stubSlug}: is_indexable must be false`);
      assert.equal(Number(mv.total_stints), 0, `${stubSlug}: total_stints must be 0`);
      assert.equal(mv.has_career_archive, false, `${stubSlug}: has_career_archive must be false`);
      assert.equal(mv.evidence_tier, 'D', `${stubSlug}: evidence_tier must be D`);
      assert.equal(Number(mv.total_matches), 0);
      assert.equal(Number(mv.total_runs), 0);
      assert.equal(Number(mv.total_wickets), 0);

      const psCnt = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM player_seasons ps JOIN persons p ON p.id = ps.person_id WHERE p.slug = $1`,
        [stubSlug],
      );
      const pctCnt = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM player_career_totals pct JOIN persons p ON p.id = pct.person_id WHERE p.slug = $1`,
        [stubSlug],
      );
      const csCnt = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM person_external_ids pe JOIN persons p ON p.id = pe.person_id WHERE p.slug = $1 AND pe.source_id = 'cricsheet'`,
        [stubSlug],
      );
      assert.equal(psCnt, 0);
      assert.equal(pctCnt, 0);
      assert.equal(csCnt, 0);
    },
  }),

  defineTest({
    id: 'T2-F1-06',
    tier: 2,
    feature: 'F1',
    title: 'Pilot-seed mode remediates 3 hex collisions, fake placeholder hexes, and wrong Cricinfo IDs',
    modes: ['seed'],
    async run({ baseUrl, http }) {
      const checks = [
        { slug: 'yashasvi-jaiswal', goodHex: '6c19c6e5', badHex: '30a45b23' },
        { slug: 'glenn-maxwell', goodHex: 'b681e71e', badHex: 'a089f93f' },
        { slug: 'meg-lanning', goodHex: '27e003ce', badHex: '5b8c830e' },
        { slug: 'steve-smith', goodHex: '30a45b23', badHex: '30a45b24' },
        { slug: 'ellyse-perry', goodHex: 'be150fc8', badHex: 'a0c1e991' },
        { slug: 'ben-stokes', goodHex: 'e087956b', badHex: 'a0c1e6d2' },
        { slug: 'sophie-devine', goodHex: 'de69af96', badHex: 'a030f821', badCricinfo: '228349' },
        { slug: 'dipendra-singh-airee', goodHex: '1747ea18', badHex: 'a030f991', badCricinfo: '1014215' },
      ];

      for (const c of checks) {
        const page = await http.getHtml(baseUrl, `/players/${c.slug}`);
        assert.equal(page.status, 200, `seed /players/${c.slug}: expected 200, got ${page.status}`);
        assert.ok(page.text.includes(c.goodHex), `seed /players/${c.slug}: missing verified hex ${c.goodHex}`);
        assert.ok(!page.text.includes(c.badHex), `seed /players/${c.slug}: still renders wrong/placeholder hex ${c.badHex}`);
        if (c.badCricinfo) {
          assert.ok(
            !page.text.includes(c.badCricinfo),
            `seed /players/${c.slug}: still exposes wrong cricinfo ID ${c.badCricinfo}`,
          );
        }
      }
    },
  }),

  // =========================================================================
  // FEATURE F2 — Cricsheet Domestic Overlap Deduplication Boundaries (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F2-01',
    tier: 2,
    feature: 'F2',
    title: 'Zero duplicate (person, team, season_label, matches, runs, wickets) between named domestic leagues and mdms/odms',
    modes: ['live'],
    async run({ db }) {
      const dupCount = await db.scalarNumber(`
        SELECT COUNT(*)::int AS dup_count
        FROM player_seasons a
        JOIN player_seasons b
          ON a.person_id = b.person_id
         AND a.team_id = b.team_id
         AND a.season_label = b.season_label
         AND a.matches = b.matches
         AND COALESCE(a.runs, 0) = COALESCE(b.runs, 0)
         AND COALESCE(a.wickets, 0) = COALESCE(b.wickets, 0)
         AND a.matches > 0
        JOIN competitions ca ON ca.id = a.competition_id
        JOIN competitions cb ON cb.id = b.competition_id
        WHERE ca.slug IN (
          'county-championship',
          'metro-bank-one-day-cup',
          'sheffield-shield',
          'plunket-shield',
          'australian-one-day-cup'
        )
          AND cb.slug IN (
            'first-class-a-team-and-tour-matches',
            'list-a-a-team-and-tour-matches'
          )
      `);
      assert.equal(
        dupCount,
        0,
        `Expected 0 duplicate player_seasons between named men's domestic leagues and mdms/odms, found ${dupCount}`,
      );
    },
  }),

  defineTest({
    id: 'T2-F2-02',
    tier: 2,
    feature: 'F2',
    title: 'Mohammad Abbas (a089f93f) and Sam Northeast (7e4c8ba3) have zero duplicated 2024 county/List-A rows',
    modes: ['live'],
    async run({ db }) {
      const overlap = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps1
        JOIN person_external_ids pe ON pe.person_id = ps1.person_id
        JOIN competitions c1 ON c1.id = ps1.competition_id
        JOIN player_seasons ps2
          ON ps2.person_id = ps1.person_id
         AND ps2.team_id = ps1.team_id
         AND ps2.season_label = ps1.season_label
         AND ps2.format = ps1.format
        JOIN competitions c2 ON c2.id = ps2.competition_id
        WHERE pe.source_id = 'cricsheet'
          AND pe.external_id IN ('a089f93f', '7e4c8ba3')
          AND c1.slug IN ('county-championship', 'metro-bank-one-day-cup')
          AND c2.slug IN ('first-class-a-team-and-tour-matches', 'list-a-a-team-and-tour-matches')
      `);
      assert.equal(overlap, 0, `Abbas/Northeast still have ${overlap} duplicated county/List-A rows in mdms/odms`);

      const northeast = await db.one(`
        SELECT pcs.first_class_matches
        FROM mv_player_career_summary pcs
        JOIN person_external_ids pe ON pe.person_id = pcs.person_id
        WHERE pe.source_id = 'cricsheet' AND pe.external_id = '7e4c8ba3'
      `);
      assert.ok(northeast, 'Sam Northeast (7e4c8ba3) missing from mv_player_career_summary');
      const fcM = Number(northeast.first_class_matches);
      assert.ok(
        fcM >= 100 && fcM <= 230,
        `Sam Northeast first_class_matches=${fcM} outside deduplicated range [100, 230] (baseline double-count was 312)`,
      );
    },
  }),

  defineTest({
    id: 'T2-F2-03',
    tier: 2,
    feature: 'F2',
    title: 'Women\'s odms_female deduplicated against named women\'s List A competitions (< 250 matches)',
    modes: ['live'],
    async run({ db }) {
      const dupCount = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons a
        JOIN player_seasons b
          ON a.person_id = b.person_id
         AND a.team_id = b.team_id
         AND a.season_label = b.season_label
         AND a.matches = b.matches
         AND COALESCE(a.runs, 0) = COALESCE(b.runs, 0)
         AND COALESCE(a.wickets, 0) = COALESCE(b.wickets, 0)
         AND a.matches > 0
        JOIN competitions ca ON ca.id = a.competition_id
        JOIN competitions cb ON cb.id = b.competition_id
        WHERE ca.gender = 'women'
          AND ca.format = 'list_a'
          AND ca.slug <> 'womens-list-a-and-tour-matches'
          AND cb.slug = 'womens-list-a-and-tour-matches'
      `);
      assert.equal(dupCount, 0, `Expected 0 duplicate women's List A stints against odms_female, found ${dupCount}`);

      const odmsFemaleMatches = await db.scalarNumber(`
        SELECT COALESCE(SUM(cs.matches_tracked), 0)::int
        FROM competitions c
        JOIN competition_seasons cs ON cs.competition_id = c.id
        WHERE c.slug = 'womens-list-a-and-tour-matches'
      `);
      assert.ok(
        odmsFemaleMatches < 250,
        `Expected womens-list-a-and-tour-matches tracked matches < 250 (down from 357), got ${odmsFemaleMatches}`,
      );
    },
  }),

  defineTest({
    id: 'T2-F2-04',
    tier: 2,
    feature: 'F2',
    title: 'competition_seasons integrity: zero full_stats tracked seasons with 0 player_seasons and valid tier_level 1..5',
    modes: ['live'],
    async run({ db }) {
      const emptyTracked = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM competition_seasons cs
        WHERE cs.coverage_status = 'full_stats'
          AND cs.matches_tracked > 0
          AND NOT EXISTS (
            SELECT 1 FROM player_seasons ps WHERE ps.competition_season_id = cs.id
          )
      `);
      assert.equal(
        emptyTracked,
        0,
        `Found ${emptyTracked} full_stats competition_seasons with matches_tracked > 0 but 0 player_seasons`,
      );

      const badTier = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM competitions WHERE tier_level < 1 OR tier_level > 5 OR tier_level IS NULL
      `);
      assert.equal(badTier, 0, `Found ${badTier} competitions with invalid tier_level outside 1..5`);
    },
  }),

  defineTest({
    id: 'T2-F2-05',
    tier: 2,
    feature: 'F2',
    title: 'Strict single-season label formatting (^[0-9]{4}(/[0-9]{2})?$) with 0 hyphenated labels in live DB',
    modes: ['live'],
    async run({ db }) {
      const badCsHyphen = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM competition_seasons WHERE season_label ~ '^[0-9]{4}-[0-9]{2,4}$'`,
      );
      const badPsHyphen = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM player_seasons WHERE season_label ~ '^[0-9]{4}-[0-9]{2,4}$'`,
      );
      const nonCanonicalCs = await db.scalarNumber(
        `SELECT COUNT(*)::int
         FROM competition_seasons
         WHERE coverage_status IN ('full_stats', 'matchday_sheets')
           AND season_label !~ '^[0-9]{4}(/[0-9]{2})?$'`,
      );
      assert.equal(badCsHyphen, 0, `Found ${badCsHyphen} hyphenated competition_seasons labels`);
      assert.equal(badPsHyphen, 0, `Found ${badPsHyphen} hyphenated player_seasons labels`);
      assert.equal(
        nonCanonicalCs,
        0,
        `Found ${nonCanonicalCs} full_stats/matchday_sheets competition_seasons labels failing ^[0-9]{4}(/[0-9]{2})?$`,
      );
    },
  }),

  // =========================================================================
  // FEATURE F3 — Core Schema & Materialized View Boundaries (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F3-01',
    tier: 2,
    feature: 'F3',
    title: 'Full-table zero double-counting reconciliation: mv_player_career_summary vs SUM(player_seasons) excluding archive',
    modes: ['live'],
    async run({ db }) {
      const mismatches = await db.scalarNumber(`
        SELECT COUNT(*)::int AS mismatches
        FROM mv_player_career_summary pcs
        LEFT JOIN (
          SELECT person_id,
                 COALESCE(SUM(matches), 0)::bigint AS m,
                 COALESCE(SUM(runs), 0)::bigint AS r,
                 COALESCE(SUM(wickets), 0)::bigint AS w,
                 COALESCE(SUM(catches), 0)::bigint AS ct,
                 COALESCE(SUM(stumpings), 0)::bigint AS st
          FROM player_seasons
          GROUP BY person_id
        ) ps ON ps.person_id = pcs.person_id
        WHERE pcs.total_matches <> COALESCE(ps.m, 0)
           OR pcs.total_runs <> COALESCE(ps.r, 0)
           OR pcs.total_wickets <> COALESCE(ps.w, 0)
           OR pcs.total_catches <> COALESCE(ps.ct, 0)
           OR pcs.total_stumpings <> COALESCE(ps.st, 0)
      `);
      assert.equal(mismatches, 0, `Found ${mismatches} mv_player_career_summary rows disagreeing with SUM(player_seasons)`);

      const hybridCount = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM mv_player_career_summary
        WHERE total_stints > 0 AND has_career_archive = TRUE
      `);
      assert.ok(
        hybridCount >= 100,
        `Expected >= 100 hybrid players (both Cricsheet seasons and Career Archive) to verify separation, got ${hybridCount}`,
      );
    },
  }),

  defineTest({
    id: 'T2-F3-02',
    tier: 2,
    feature: 'F3',
    title: 'Full-table mv_player_format_career 100% mathematical reconciliation across all 7 formats',
    modes: ['live'],
    async run({ db }) {
      const mismatches = await db.scalarNumber(`
        WITH agg AS (
          SELECT person_id, format,
                 COALESCE(SUM(matches), 0)::bigint AS matches,
                 COALESCE(SUM(innings_batted), 0)::bigint AS innings_batted,
                 COALESCE(SUM(runs), 0)::bigint AS runs,
                 COALESCE(SUM(wickets), 0)::bigint AS wickets,
                 COALESCE(SUM(fifties), 0)::bigint AS fifties,
                 COALESCE(SUM(hundreds), 0)::bigint AS hundreds,
                 COALESCE(SUM(five_wickets), 0)::bigint AS five_wickets,
                 COALESCE(SUM(catches), 0)::bigint AS catches,
                 COALESCE(SUM(stumpings), 0)::bigint AS stumpings,
                 MIN(season_start_year) AS first_year,
                 MAX(season_start_year) AS last_year,
                 COUNT(*)::bigint AS total_seasons
          FROM player_seasons
          GROUP BY person_id, format
        )
        SELECT COUNT(*)::int AS mismatches
        FROM mv_player_format_career mv
        FULL OUTER JOIN agg
          ON agg.person_id = mv.person_id AND agg.format = mv.format
        WHERE mv.person_id IS NULL OR agg.person_id IS NULL
           OR mv.matches <> agg.matches
           OR COALESCE(mv.runs, 0) <> agg.runs
           OR COALESCE(mv.wickets, 0) <> agg.wickets
           OR COALESCE(mv.fifties, 0) <> agg.fifties
           OR COALESCE(mv.hundreds, 0) <> agg.hundreds
           OR COALESCE(mv.five_wickets, 0) <> agg.five_wickets
           OR COALESCE(mv.catches, 0) <> agg.catches
           OR COALESCE(mv.stumpings, 0) <> agg.stumpings
           OR mv.first_year IS DISTINCT FROM agg.first_year
           OR mv.last_year IS DISTINCT FROM agg.last_year
           OR mv.total_seasons <> agg.total_seasons
      `);
      assert.equal(mismatches, 0, `Found ${mismatches} reconciliation mismatches in mv_player_format_career`);

      const distinctFormats = await db.scalarNumber(`SELECT COUNT(DISTINCT format)::int FROM mv_player_format_career`);
      assert.equal(distinctFormats, 7, `Expected 7 formats in mv_player_format_career, got ${distinctFormats}`);
    },
  }),

  defineTest({
    id: 'T2-F3-03',
    tier: 2,
    feature: 'F3',
    title: 'birth_city_slug enforces strict ASCII slug regex and normalizes 5 diacritic cities consistently',
    modes: ['live'],
    async run({ db }) {
      const badSlugs = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM mv_player_career_summary
        WHERE birth_city_slug IS NOT NULL
          AND birth_city_slug !~ '^[a-z0-9]+(-[a-z0-9]+)*$'
      `);
      assert.equal(badSlugs, 0, `Found ${badSlugs} non-ASCII/malformed birth_city_slug rows`);

      const nullMissing = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM mv_player_career_summary
        WHERE birth_city IS NOT NULL AND BTRIM(birth_city) <> ''
          AND birth_city_slug IS NULL
      `);
      assert.equal(nullMissing, 0, `Found ${nullMissing} rows with birth_city set but birth_city_slug IS NULL`);

      const diacriticExpectations = [
        ['Whangārei', 'whangarei'],
        ['Yaoundé', 'yaounde'],
        ['Baḷangoḍa', 'balangoda'],
        ['Adrogué', 'adrogue'],
        ['Te Kūiti', 'te-kuiti'],
      ];
      for (const [city, expectedSlug] of diacriticExpectations) {
        const found = await db.one(
          `SELECT birth_city, birth_city_slug
           FROM mv_player_career_summary
           WHERE birth_city = $1
           LIMIT 1`,
          [city],
        );
        assert.ok(found, `Expected diacritic birth_city "${city}" to exist in mv_player_career_summary`);
        assert.equal(
          found.birth_city_slug,
          expectedSlug,
          `birth_city "${city}": expected birth_city_slug="${expectedSlug}", got "${found.birth_city_slug}"`,
        );
      }
    },
  }),

  defineTest({
    id: 'T2-F3-04',
    tier: 2,
    feature: 'F3',
    title: 'is_indexable 4-quadrant boundary invariant across (total_stints, has_career_archive)',
    modes: ['live'],
    async run({ db }) {
      const formulaViolations = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM mv_player_career_summary
        WHERE is_indexable IS DISTINCT FROM (total_stints > 0 OR has_career_archive = TRUE)
      `);
      assert.equal(formulaViolations, 0, `Found ${formulaViolations} rows violating is_indexable = (total_stints > 0 OR has_career_archive)`);

      const archiveFlagViolations = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM mv_player_career_summary pcs
        WHERE pcs.has_career_archive IS DISTINCT FROM EXISTS (
          SELECT 1 FROM player_career_totals pct WHERE pct.person_id = pcs.person_id
        )
      `);
      assert.equal(archiveFlagViolations, 0, `Found ${archiveFlagViolations} rows where has_career_archive disagrees with player_career_totals`);

      const q00 = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE total_stints = 0 AND has_career_archive = FALSE`,
      );
      const q01 = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM mv_player_career_summary WHERE total_stints = 0 AND has_career_archive = TRUE`,
      );
      assert.ok(q00 >= 1, `Expected >= 1 row in (0 stints, no archive) quadrant, got ${q00}`);
      assert.ok(q01 >= 100, `Expected >= 100 archive-only legends in (0 stints, archive=true) quadrant, got ${q01}`);
    },
  }),

  defineTest({
    id: 'T2-F3-05',
    tier: 2,
    feature: 'F3',
    title: 'player_career_totals, venues, and person_aliases uniqueness & FK/constraint data boundary',
    modes: ['live'],
    async run({ db }) {
      // 1. Verify DDL UNIQUE constraints exist on all 3 new tables
      const uniqueDefs = await db.rows(`
        SELECT conrelid::regclass::text AS tbl, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE contype = 'u'
          AND conrelid::regclass::text IN ('player_career_totals', 'venues', 'person_aliases')
      `);
      const hasUnique = (tbl, needle) =>
        uniqueDefs.some((r) => r.tbl === tbl && r.def.toLowerCase().includes(needle));
      assert.ok(
        hasUnique('player_career_totals', 'unique (person_id, format, source_id)'),
        'player_career_totals missing UNIQUE (person_id, format, source_id) constraint',
      );
      assert.ok(
        hasUnique('venues', 'unique (slug)'),
        'venues missing UNIQUE (slug) constraint',
      );
      assert.ok(
        hasUnique('person_aliases', 'unique (person_id, normalized_alias)'),
        'person_aliases missing UNIQUE (person_id, normalized_alias) constraint',
      );

      // 2. Non-empty population guards (prevents vacuous pass over 0-row tables)
      const pop = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM player_career_totals) AS pct_total,
          (SELECT COUNT(*)::int FROM venues) AS venues_total,
          (SELECT COUNT(*)::int FROM person_aliases) AS aliases_total
      `);
      assert.ok(
        Number(pop.pct_total) >= 1,
        `player_career_totals has 0 rows — cannot verify data boundaries vacuously`,
      );
      assert.ok(
        Number(pop.venues_total) >= 1,
        `venues has 0 rows — cannot verify data boundaries vacuously`,
      );
      assert.ok(
        Number(pop.aliases_total) >= 1,
        `person_aliases has 0 rows — cannot verify data boundaries vacuously`,
      );

      // 3. Populated data-boundary & FK/constraint invariants
      const checks = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM (SELECT person_id, format, source_id FROM player_career_totals GROUP BY 1,2,3 HAVING COUNT(*) > 1) a) AS dup_pct,
          (SELECT COUNT(*)::int FROM player_career_totals WHERE format NOT IN ('test','odi','t20i','first_class','list_a','franchise_t20','domestic_t20','t20_all')) AS bad_fmt,
          (SELECT COUNT(*)::int FROM player_career_totals WHERE coverage_status NOT IN ('career_summary','full_stats','partial')) AS bad_cov,
          (SELECT COUNT(*)::int FROM player_career_totals pct LEFT JOIN sources s ON s.id = pct.source_id WHERE s.id IS NULL) AS orphan_src,
          (SELECT COUNT(*)::int FROM player_career_totals WHERE source_id = 'wikipedia' AND as_of_date IS NULL) AS wiki_null_date,
          (SELECT COUNT(*)::int FROM (SELECT slug FROM venues GROUP BY 1 HAVING COUNT(*) > 1) b) AS dup_venues,
          (SELECT COUNT(*)::int FROM (SELECT person_id, normalized_alias FROM person_aliases GROUP BY 1,2 HAVING COUNT(*) > 1) c) AS dup_aliases
      `);
      for (const [k, v] of Object.entries(checks)) {
        assert.equal(Number(v), 0, `Constraint/data boundary check "${k}" failed with count=${v}`);
      }
    },
  }),

  // =========================================================================
  // FEATURE F4 — Deep Ball-by-Ball Stats & Extreme Math Boundaries (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F4-01',
    tier: 2,
    feature: 'F4',
    title: 'The Hundred 5-ball sets persist balls_per_over="5", balls_bowled > 0, and fractional overs < 0.5',
    modes: ['live'],
    async run({ db }) {
      const counts = await db.rows(`
        SELECT c.slug,
               COUNT(*) FILTER (WHERE ps.advanced_stats->>'balls_per_over' = '5')::int AS bpo5,
               COUNT(*) FILTER (WHERE ps.advanced_stats <> '{}'::jsonb AND COALESCE(ps.advanced_stats->>'balls_per_over', '') <> '5')::int AS bad_bpo
        FROM player_seasons ps
        JOIN competitions c ON c.id = ps.competition_id
        WHERE c.slug IN ('the-hundred', 'the-hundred-women')
        GROUP BY c.slug
      `);
      const bySlug = new Map(counts.map((r) => [r.slug, r]));
      for (const slug of ['the-hundred', 'the-hundred-women']) {
        const rec = bySlug.get(slug);
        assert.ok(rec && Number(rec.bpo5) >= 50, `${slug}: expected >= 50 rows with balls_per_over='5', got ${rec?.bpo5 || 0}`);
        assert.equal(Number(rec.bad_bpo), 0, `${slug}: found ${rec.bad_bpo} rows with wrong balls_per_over`);
      }

      const bowlerRows = await db.rows(`
        SELECT pe.external_id, ps.season_label, ps.overs_bowled,
               (ps.advanced_stats->>'balls_bowled')::int AS balls_bowled
        FROM player_seasons ps
        JOIN person_external_ids pe ON pe.person_id = ps.person_id AND pe.source_id = 'cricsheet'
        JOIN competitions c ON c.id = ps.competition_id
        WHERE (pe.external_id = '245c97cb' AND c.slug = 'the-hundred' AND ps.season_label = '2024')
           OR (pe.external_id = '38b4583c' AND c.slug = 'the-hundred-women' AND ps.season_label = '2025')
      `);
      assert.equal(bowlerRows.length, 2, `Expected both Hundred bowler anchors (Mills 2024 & Bell 2025), got ${bowlerRows.length}`);
      for (const r of bowlerRows) {
        assert.ok(Number(r.balls_bowled) > 0, `${r.external_id}: balls_bowled must be > 0, got ${r.balls_bowled}`);
        const frac = Number(r.overs_bowled) - Math.floor(Number(r.overs_bowled));
        assert.ok(
          frac < 0.45,
          `${r.external_id}: overs_bowled=${r.overs_bowled} has invalid >=0.5 fraction for 5-ball sets`,
        );
      }
    },
  }),

  defineTest({
    id: 'T2-F4-02',
    tier: 2,
    feature: 'F4',
    title: 'caught and bowled dismissal tracking, bowler-catch consistency, and Sarah Bryce (2ca65aee) HTTP render',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const cbDismissals = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons
        WHERE COALESCE(
          (advanced_stats->'dismissals'->>'caught and bowled')::int,
          (advanced_stats->'dismissals'->>'caught_and_bowled')::int,
          0
        ) > 0
      `);
      assert.ok(cbDismissals >= 100, `Expected >= 100 rows with caught and bowled dismissal counts, got ${cbDismissals}`);

      // Conservation law across full_stats Test & IPL seasons:
      // Because caught_and_bowled (~2x substitute catches) lacks a fielders[] array in Cricsheet JSON,
      // SUM(catches) stays BELOW SUM(dismissals->'caught') until the bowler c&b catch bug is fixed,
      // and rises STRICTLY ABOVE SUM(dismissals->'caught') (while staying <= caught + c&b) once fixed.
      const compCatchRows = await db.rows(`
        SELECT c.slug,
               COALESCE(SUM(COALESCE(ps.catches, 0)), 0)::bigint AS sum_catches,
               COALESCE(SUM(COALESCE((ps.advanced_stats->'dismissals'->>'caught')::int, 0)), 0)::bigint AS sum_caught,
               COALESCE(SUM(
                 COALESCE(
                   (ps.advanced_stats->'dismissals'->>'caught and bowled')::int,
                   (ps.advanced_stats->'dismissals'->>'caught_and_bowled')::int,
                   0
                 )
               ), 0)::bigint AS sum_cb
        FROM player_seasons ps
        JOIN competitions c ON c.id = ps.competition_id
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE cs.coverage_status = 'full_stats'
          AND c.slug IN ('icc-world-test-championship', 'indian-premier-league')
        GROUP BY c.slug
      `);
      const byComp = new Map(compCatchRows.map((r) => [r.slug, r]));
      for (const compSlug of ['icc-world-test-championship', 'indian-premier-league']) {
        const rec = byComp.get(compSlug);
        assert.ok(rec, `${compSlug}: missing full_stats player_seasons for caught-and-bowled catch conservation check`);
        const sumCatches = Number(rec.sum_catches);
        const sumCaught = Number(rec.sum_caught);
        const sumCb = Number(rec.sum_cb);
        assert.ok(sumCaught >= 5000, `${compSlug}: expected >= 5,000 caught dismissals in advanced_stats.dismissals, got ${sumCaught}`);
        assert.ok(sumCb >= 200, `${compSlug}: expected >= 200 caught and bowled dismissals in advanced_stats.dismissals, got ${sumCb}`);
        assert.ok(
          sumCatches > sumCaught,
          `${compSlug}: SUM(catches)=${sumCatches} <= SUM(caught dismissals)=${sumCaught} (caught_and_bowled=${sumCb} not credited to bowlers)`,
        );
        assert.ok(
          sumCatches <= sumCaught + sumCb + 50,
          `${compSlug}: SUM(catches)=${sumCatches} exceeds caught+c&b ceiling (${sumCaught + sumCb}) — possible catch double-counting`,
        );
      }

      const bryceSlug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', '2ca65aee');
      assert.ok(bryceSlug, 'Sarah Bryce (2ca65aee) not found by Cricsheet hex');
      const mv = await db.one(
        `SELECT total_catches, total_stumpings FROM mv_player_career_summary WHERE slug = $1`,
        [bryceSlug],
      );
      assert.ok(Number(mv.total_catches) >= 120, `Sarah Bryce expected >= 120 post-dedup catches, got ${mv.total_catches}`);
      assert.ok(Number(mv.total_stumpings) >= 100, `Sarah Bryce expected >= 100 stumpings, got ${mv.total_stumpings}`);

      const page = await http.getHtml(baseUrl, `/players/${bryceSlug}`);
      assert.equal(page.status, 200, `/players/${bryceSlug}: expected HTTP 200, got ${page.status}`);
      assertNoBadStatTokens(page, `/players/${bryceSlug}`);
      const vis = stripScriptsAndStyles(page.text);
      assert.ok(
        vis.includes(String(mv.total_catches)) || vis.includes(String(mv.total_stumpings)),
        `Sarah Bryce profile missing rendered catches (${mv.total_catches}) / stumpings (${mv.total_stumpings})`,
      );
    },
  }),

  defineTest({
    id: 'T2-F4-03',
    tier: 2,
    feature: 'F4',
    title: 'Career 0-wicket high-volume batters (Sangakkara, Beth Mooney) render zero NaN or Infinity',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      for (const hex of ['6b71e6cf', '52d1dbc8']) {
        const slug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', hex);
        assert.ok(slug, `0-wicket anchor ${hex} missing`);
        const mv = await db.one(
          `SELECT total_runs, total_wickets FROM mv_player_career_summary WHERE slug = $1`,
          [slug],
        );
        assert.ok(Number(mv.total_runs) > 10000, `${slug}: expected > 10,000 runs, got ${mv.total_runs}`);
        assert.equal(Number(mv.total_wickets), 0, `${slug}: expected 0 wickets, got ${mv.total_wickets}`);

        const badAvg = await db.scalarNumber(
          `SELECT COUNT(*)::int
           FROM mv_player_format_career m
           JOIN persons p ON p.id = m.person_id
           WHERE p.slug = $1 AND m.wickets = 0 AND m.bowling_avg IS NOT NULL`,
          [slug],
        );
        assert.equal(badAvg, 0, `${slug}: 0-wicket format row has non-null bowling_avg`);

        const page = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(page.status, 200);
        assertNoBadStatTokens(page, `/players/${slug}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F4-04',
    tier: 2,
    feature: 'F4',
    title: 'Career 0-run pure bowlers dynamically selected from MV render 0 runs with zero NaN or Infinity',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const bowlers = await db.rows(`
        SELECT slug, total_runs, total_wickets
        FROM mv_player_career_summary
        WHERE is_indexable = TRUE
          AND total_runs = 0
          AND total_wickets >= 15
        ORDER BY total_wickets DESC, slug ASC
        LIMIT 2
      `);
      assert.ok(
        bowlers.length >= 2,
        `Expected >= 2 indexable career 0-run bowlers with >= 15 wickets in mv_player_career_summary, got ${bowlers.length}`,
      );

      for (const mv of bowlers) {
        const slug = mv.slug;
        assert.equal(Number(mv.total_runs), 0, `${slug}: expected 0 total_runs, got ${mv.total_runs}`);
        assert.ok(Number(mv.total_wickets) >= 15, `${slug}: expected >= 15 total_wickets, got ${mv.total_wickets}`);

        const badBatAvg = await db.scalarNumber(
          `SELECT COUNT(*)::int
           FROM mv_player_format_career m
           JOIN persons p ON p.id = m.person_id
           WHERE p.slug = $1
             AND m.runs = 0
             AND m.batting_avg IS NOT NULL
             AND m.batting_avg <> 0`,
          [slug],
        );
        assert.equal(badBatAvg, 0, `${slug}: 0-run format row has non-zero/invalid batting_avg`);

        const page = await http.getHtml(baseUrl, `/players/${slug}`);
        assert.equal(page.status, 200, `/players/${slug}: expected HTTP 200, got ${page.status}`);
        assertNoBadStatTokens(page, `/players/${slug}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F4-05',
    tier: 2,
    feature: 'F4',
    title: 'Undefeated all-not-out seasons (Behardien, ten Doeschate, Tahlia McGrath) have NULL/dash avg (never NaN/Infinity/0.00)',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      for (const anchor of fixtures.EXTREME_STAT_PLAYERS.allNotOut) {
        const row = await db.one(
          `SELECT p.slug, c.slug AS competition_slug, ps.format, ps.innings_batted, ps.runs, ps.highest_score, ps.batting_avg,
                  (ps.advanced_stats->>'not_outs')::int AS not_outs
           FROM player_seasons ps
           JOIN persons p ON p.id = ps.person_id
           JOIN person_external_ids pe ON pe.person_id = p.id AND pe.source_id = 'cricsheet'
           JOIN competitions c ON c.id = ps.competition_id
           WHERE pe.external_id = $1
             AND ps.season_label = $2
             AND ps.format = $3
             AND c.slug = $4
             AND ps.innings_batted >= 2
             AND ps.runs >= 100
           LIMIT 1`,
          [anchor.cricsheet, anchor.seasonLabel, anchor.format, anchor.competitionSlug],
        );
        assert.ok(
          row,
          `Undefeated season anchor ${anchor.name} (${anchor.cricsheet} ${anchor.seasonLabel} ${anchor.competitionSlug}) not found`,
        );
        assert.equal(
          row.batting_avg,
          null,
          `${anchor.name} (${anchor.competitionSlug} ${anchor.seasonLabel}): undefeated season must have batting_avg IS NULL, got ${row.batting_avg}`,
        );
        assert.equal(
          Number(row.not_outs),
          Number(row.innings_batted),
          `${anchor.name} (${anchor.competitionSlug} ${anchor.seasonLabel}): expected not_outs (${row.not_outs}) === innings_batted (${row.innings_batted})`,
        );

        const page = await http.getHtml(baseUrl, `/players/${row.slug}`);
        assert.equal(page.status, 200, `/players/${row.slug}: expected HTTP 200, got ${page.status}`);
        assertNoBadStatTokens(page, `/players/${row.slug}`);
      }

      const globalViolations = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons
        WHERE innings_batted > 0
          AND runs > 0
          AND (advanced_stats->>'not_outs') IS NOT NULL
          AND (advanced_stats->>'not_outs')::int = innings_batted
          AND batting_avg IS NOT NULL
      `);
      assert.equal(globalViolations, 0, `Found ${globalViolations} all-not-out seasons with non-null batting_avg`);
    },
  }),

  defineTest({
    id: 'T2-F4-06',
    tier: 2,
    feature: 'F4',
    title: 'roster_only competition seasons never fabricate runs, wickets, or ball-by-ball advanced_stats',
    modes: ['live'],
    async run({ db }) {
      const rosterSeasons = await db.scalarNumber(
        `SELECT COUNT(*)::int FROM competition_seasons WHERE coverage_status = 'roster_only'`,
      );
      assert.ok(rosterSeasons >= 10, `Expected >= 10 roster_only seasons to avoid vacuous pass, got ${rosterSeasons}`);

      const fabricatedStats = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE cs.coverage_status = 'roster_only'
          AND (COALESCE(ps.runs, 0) > 0 OR COALESCE(ps.wickets, 0) > 0)
      `);
      assert.equal(fabricatedStats, 0, `Found ${fabricatedStats} roster_only player_seasons with fabricated runs/wickets`);

      const fabricatedAdv = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE cs.coverage_status = 'roster_only'
          AND ps.advanced_stats <> '{}'::jsonb
      `);
      assert.equal(fabricatedAdv, 0, `Found ${fabricatedAdv} roster_only player_seasons with non-empty advanced_stats`);
    },
  }),

  // =========================================================================
  // FEATURE F5 — Identity Resolution & Homonym Boundaries (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F5-01',
    tier: 2,
    feature: 'F5',
    title: 'All 6 canonical homonym clusters preserved in DB with distinct IDs and external keys',
    modes: ['live'],
    async run({ db, fixtures }) {
      const names = fixtures.HOMONYM_CLUSTERS.map((h) => h.normalizedName);
      const rows = await db.rows(
        `SELECT normalized_name, COUNT(DISTINCT id)::int AS cnt
         FROM persons
         WHERE normalized_name = ANY($1::text[])
         GROUP BY normalized_name`,
        [names],
      );
      const byName = new Map(rows.map((r) => [r.normalized_name, Number(r.cnt)]));
      for (const h of fixtures.HOMONYM_CLUSTERS) {
        const actual = byName.get(h.normalizedName) || 0;
        assert.ok(
          actual >= h.minCount,
          `Homonym cluster "${h.normalizedName}": expected >= ${h.minCount} distinct persons, got ${actual}`,
        );
      }

      const distinctWasim = await db.scalarNumber(`
        SELECT COUNT(DISTINCT person_id)::int
        FROM person_external_ids
        WHERE source_id = 'cricsheet' AND external_id IN ('126e56a1', '2ea2a138')
      `);
      assert.equal(distinctWasim, 2, 'Wasim Akram homonyms (126e56a1 vs 2ea2a138) were merged');

      const distinctRashid = await db.scalarNumber(`
        SELECT COUNT(DISTINCT person_id)::int
        FROM person_external_ids
        WHERE source_id = 'cricsheet' AND external_id IN ('5f547c8b', '69cccff3', '1eaac48d')
      `);
      assert.equal(distinctRashid, 3, 'Rashid Khan homonyms (AFG/NEP/BEL) were merged');
    },
  }),

  defineTest({
    id: 'T2-F5-02',
    tier: 2,
    feature: 'F5',
    title: 'HTTP /api/search.json separates homonyms cleanly (Imran Khan >= 5, Rashid Khan >= 3)',
    modes: ['live'],
    async run({ baseUrl, http }) {
      const imran = await http.getJson(baseUrl, '/api/search.json?q=Imran+Khan&type=player&limit=20');
      assert.equal(imran.status, 200);
      assert.equal(imran.parseError, null);
      assert.ok(Array.isArray(imran.data?.items));
      assert.ok(imran.data.items.length <= 20);
      assert.ok(
        imran.data.items.every((i) => i.type === 'player' && i.href?.startsWith('/players/')),
        'type=player filter leaked non-player items',
      );
      const imranSlugs = new Set(imran.data.items.map((i) => i.href));
      assert.ok(imranSlugs.size >= 5, `Expected >= 5 distinct Imran Khan profiles, got ${imranSlugs.size}`);

      const rashid = await http.getJson(baseUrl, '/api/search.json?q=Rashid+Khan&type=player&limit=10');
      assert.equal(rashid.status, 200);
      assert.ok(rashid.data.items.every((i) => i.type === 'player'));
      const rashidSlugs = new Set(rashid.data.items.map((i) => i.href));
      assert.ok(rashidSlugs.size >= 3, `Expected >= 3 distinct Rashid Khan profiles, got ${rashidSlugs.size}`);
      assert.ok(rashidSlugs.has('/players/rashid-khan'), 'Expected /players/rashid-khan in Rashid Khan search');
    },
  }),

  defineTest({
    id: 'T2-F5-03',
    tier: 2,
    feature: 'F5',
    title: 'Zero persons hold >1 Cricsheet hex or >1 Wikidata QID and zero duplicate (source_id, external_id)',
    modes: ['live'],
    async run({ db }) {
      const checks = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM (SELECT person_id FROM person_external_ids WHERE source_id = 'cricsheet' GROUP BY 1 HAVING COUNT(*) > 1) a) AS multi_cs,
          (SELECT COUNT(*)::int FROM (SELECT person_id FROM person_external_ids WHERE source_id = 'wikidata' GROUP BY 1 HAVING COUNT(*) > 1) b) AS multi_wd,
          (SELECT COUNT(*)::int FROM (SELECT source_id, external_id FROM person_external_ids GROUP BY 1, 2 HAVING COUNT(*) > 1) c) AS dup_pair
      `);
      assert.equal(Number(checks.multi_cs), 0, `Found ${checks.multi_cs} persons with >1 Cricsheet hex`);
      assert.equal(Number(checks.multi_wd), 0, `Found ${checks.multi_wd} persons with >1 Wikidata QID`);
      assert.equal(Number(checks.dup_pair), 0, `Found ${checks.dup_pair} duplicate (source_id, external_id) pairs`);
    },
  }),

  defineTest({
    id: 'T2-F5-04',
    tier: 2,
    feature: 'F5',
    title: 'Strict external ID regex boundaries across cricsheet, wikidata, cricinfo_key, cricketarchive_key & zero whitespace',
    modes: ['live'],
    async run({ db }) {
      const checks = await db.one(`
        SELECT
          (SELECT COUNT(*)::int FROM person_external_ids WHERE source_id = 'cricsheet' AND external_id !~ '^[0-9a-f]{8}$') AS bad_cs,
          (SELECT COUNT(*)::int FROM person_external_ids WHERE source_id = 'wikidata' AND external_id !~ '^Q[0-9]+$') AS bad_wd,
          (SELECT COUNT(*)::int FROM person_external_ids WHERE source_id = 'cricinfo_key' AND external_id !~ '^[0-9]+$') AS bad_ci,
          (SELECT COUNT(*)::int FROM person_external_ids WHERE source_id = 'cricketarchive_key' AND external_id !~ '^[A-Za-z0-9_-]+$') AS bad_ca,
          (SELECT COUNT(*)::int FROM person_external_ids WHERE external_id IS NULL OR BTRIM(external_id) = '' OR external_id <> BTRIM(external_id)) AS bad_ws
      `);
      for (const [k, v] of Object.entries(checks)) {
        assert.equal(Number(v), 0, `External ID regex check "${k}" failed with count=${v}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F5-05',
    tier: 2,
    feature: 'F5',
    title: 'entity_resolution_queue schema/status validity, active pending rows (>= 1), and P2697=1059030 collision guard',
    modes: ['live'],
    async run({ db, fixtures }) {
      const stats = await db.one(`
        SELECT
          COUNT(*)::int AS total_q,
          COUNT(*) FILTER (WHERE status = 'pending')::int AS pending_q,
          COUNT(*) FILTER (
            WHERE status NOT IN ('pending', 'approved', 'rejected', 'merged')
               OR BTRIM(COALESCE(raw_name, '')) = ''
               OR BTRIM(COALESCE(external_id, '')) = ''
          )::int AS invalid_q
        FROM entity_resolution_queue
      `);
      assert.equal(Number(stats.invalid_q), 0, `Found ${stats.invalid_q} malformed entity_resolution_queue rows`);
      assert.ok(Number(stats.total_q) >= 1, `Expected >= 1 row in entity_resolution_queue, got ${stats.total_q}`);
      assert.ok(Number(stats.pending_q) >= 1, `Expected >= 1 pending row in entity_resolution_queue, got ${stats.pending_q}`);

      const malikQids = await db.scalarNumber(
        `SELECT COUNT(*)::int
         FROM person_external_ids wd
         JOIN person_external_ids cs ON cs.person_id = wd.person_id
         WHERE cs.source_id = 'cricsheet' AND cs.external_id = $1
           AND wd.source_id = 'wikidata'`,
        [fixtures.MULTI_QID_COLLISION.cricsheet],
      );
      assert.ok(malikQids <= 1, `Abdul Malik (${fixtures.MULTI_QID_COLLISION.cricsheet}) corrupted with ${malikQids} Wikidata QIDs`);
    },
  }),

  defineTest({
    id: 'T2-F5-06',
    tier: 2,
    feature: 'F5',
    title: 'Abbreviated Wikidata-linked name expansion boundary (SR Tendulkar, K Rabada, LRPL Taylor, remaining < 30)',
    modes: ['live'],
    async run({ db }) {
      const rows = await db.rows(`
        SELECT pe.external_id AS hex, p.full_name
        FROM person_external_ids pe
        JOIN persons p ON p.id = pe.person_id
        WHERE pe.source_id = 'cricsheet'
          AND pe.external_id IN ('d2c2b2d5', 'e62dd25d', 'b61a3e1a')
      `);
      const byHex = new Map(rows.map((r) => [r.hex, r.full_name]));
      assert.match(byHex.get('d2c2b2d5') || '', /Sachin.*Tendulkar/i, `d2c2b2d5 still "${byHex.get('d2c2b2d5')}"`);
      assert.match(byHex.get('e62dd25d') || '', /Kagiso.*Rabada/i, `e62dd25d still "${byHex.get('e62dd25d')}"`);
      assert.match(byHex.get('b61a3e1a') || '', /Ross.*Taylor/i, `b61a3e1a still "${byHex.get('b61a3e1a')}"`);

      const remainingAbbrev = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM persons p
        JOIN person_external_ids pe ON pe.person_id = p.id AND pe.source_id = 'wikidata'
        JOIN person_external_ids cs ON cs.person_id = p.id AND cs.source_id = 'cricsheet'
        WHERE p.full_name ~ '^[A-Z]{2,4} '
      `);
      assert.ok(
        remainingAbbrev < 30,
        `Expected < 30 Wikidata-linked players with abbreviated 2-4 letter initials (down from 141), got ${remainingAbbrev}`,
      );
    },
  }),

  // =========================================================================
  // FEATURE F6 — Global Registry, Nationality & Cohort Boundaries (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F6-01',
    tier: 2,
    feature: 'F6',
    title: '"United Kingdom" nationality completely eliminated (= 0) and UK county fixtures normalized',
    modes: ['live'],
    async run({ db }) {
      const ukCount = await db.scalarNumber(`SELECT COUNT(*)::int FROM persons WHERE nationality = 'United Kingdom'`);
      assert.equal(ukCount, 0, `Expected 0 persons with nationality='United Kingdom' (down from 393), found ${ukCount}`);

      const rows = await db.rows(`
        SELECT pe.external_id AS hex, p.nationality
        FROM person_external_ids pe
        JOIN persons p ON p.id = pe.person_id
        WHERE pe.source_id = 'cricsheet'
          AND pe.external_id IN ('7e4c8ba3', '8af86756', '5b6d248a')
      `);
      assert.equal(rows.length, 3);
      for (const r of rows) {
        assert.ok(
          ['England', 'Scotland', 'Wales', 'Ireland'].includes(r.nationality),
          `UK county fixture ${r.hex} has un-normalized nationality="${r.nationality}"`,
        );
      }
    },
  }),

  defineTest({
    id: 'T2-F6-02',
    tier: 2,
    feature: 'F6',
    title: '"Unknown" nationality reduced (< 6,500 & < 20%) and Don Bradman / Kapil Dev resolved',
    modes: ['live'],
    async run({ db, fixtures }) {
      const counts = await db.one(`
        SELECT COUNT(*)::int AS total,
               COUNT(*) FILTER (WHERE nationality = 'Unknown')::int AS unk
        FROM persons
      `);
      const unk = Number(counts.unk);
      const share = unk / Number(counts.total);
      assert.ok(unk < 6500, `Expected 'Unknown' nationality < 6,500 (down from 7,769), got ${unk}`);
      assert.ok(share < 0.2, `Expected 'Unknown' nationality share < 20%, got ${(share * 100).toFixed(1)}%`);

      const legends = await db.rows(
        `SELECT pe.external_id AS hex, p.nationality
         FROM person_external_ids pe
         JOIN persons p ON p.id = pe.person_id
         WHERE pe.source_id = 'cricsheet' AND pe.external_id = ANY($1::text[])`,
        [[fixtures.HISTORICAL_LEGENDS.bradman.cricsheet, fixtures.HISTORICAL_LEGENDS.kapilDev.cricsheet]],
      );
      const byHex = new Map(legends.map((r) => [r.hex, r.nationality]));
      assert.equal(byHex.get(fixtures.HISTORICAL_LEGENDS.bradman.cricsheet), 'Australia');
      assert.equal(byHex.get(fixtures.HISTORICAL_LEGENDS.kapilDev.cricsheet), 'India');
    },
  }),

  defineTest({
    id: 'T2-F6-03',
    tier: 2,
    feature: 'F6',
    title: 'All 12 ICC Full Members (including AFG & IRE) strictly excluded from /associates cards and breakthroughs table',
    modes: ['live', 'seed'],
    async run({ baseUrl, fixtures, http, mode }) {
      const page = await http.getHtml(baseUrl, '/associates');
      assert.equal(page.status, 200, `/associates (${mode}): expected HTTP 200, got ${page.status}`);
      const nationLinks = extractEntityLinks(page.text, '/nations/');

      for (const fm of fixtures.ICC_FULL_MEMBERS) {
        const lowerPath = `/nations/${fm.toLowerCase()}`;
        assert.ok(
          !nationLinks.has(lowerPath),
          `/associates (${mode}) erroneously lists ICC Full Member ${fm} (${lowerPath}) as an Associate Nation`,
        );
      }

      for (const assoc of ['nep', 'usa', 'ned', 'sco', 'nam']) {
        assert.ok(
          nationLinks.has(`/nations/${assoc}`),
          `/associates (${mode}) missing genuine Associate /nations/${assoc}`,
        );
      }

      if (mode === 'live') {
        assert.ok(
          nationLinks.size >= 15,
          `/associates (live) expected >= 15 Associate nation links, found ${nationLinks.size}`,
        );
      }

      // Inspect the Associate breakthroughs <tbody> table in BOTH live and seed modes
      const tbody = extractTbodyHtml(page.text);
      const playerLinks = extractEntityLinks(tbody, '/players/');
      assert.ok(
        playerLinks.size >= 1,
        `/associates (${mode}): breakthroughs <tbody> expected >= 1 Associate player row, found ${playerLinks.size}`,
      );

      for (const fmSlug of ['/players/rashid-khan', '/players/paul-stirling', '/players/eoin-morgan']) {
        assert.ok(
          !playerLinks.has(fmSlug),
          `/associates (${mode}): Full Member player ${fmSlug} leaked into Associate breakthroughs table`,
        );
      }

      const rows = [...tbody.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) => m[1]);
      const leakedRows = [];
      for (const tr of rows) {
        const pathwayCell = /<td\b[^>]*data-label=["'][^"']*(?:National|Pathway|Nation)[^"']*["'][^>]*>([\s\S]*?)<\/td>/i.exec(tr);
        const scopeText = (pathwayCell ? pathwayCell[1] : tr).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
        if (/\b(?:Afghanistan|Ireland|AFG|IRE)\b/i.test(scopeText)) {
          leakedRows.push(scopeText);
        }
      }
      assert.deepEqual(
        leakedRows,
        [],
        `/associates (${mode}): breakthroughs <tbody> leaked ${leakedRows.length} Afghanistan/Ireland Full Member row(s): ${leakedRows.slice(0, 5).join('; ')}`,
      );
    },
  }),

  defineTest({
    id: 'T2-F6-04',
    tier: 2,
    feature: 'F6',
    title: 'Men\'s vs Women\'s U19 World Cup zero cross-gender contamination and distinct 2023/2025 labeling',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const menContam = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN competitions c ON c.id = ps.competition_id
        JOIN persons p ON p.id = ps.person_id
        WHERE c.slug = 'icc-u19-world-cup' AND p.gender <> 'men'
      `);
      const womenContam = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM player_seasons ps
        JOIN competitions c ON c.id = ps.competition_id
        JOIN persons p ON p.id = ps.person_id
        WHERE c.slug = 'icc-womens-u19-t20-world-cup' AND p.gender <> 'women'
      `);
      assert.equal(menContam, 0, `Found ${menContam} non-men rows in icc-u19-world-cup`);
      assert.equal(womenContam, 0, `Found ${womenContam} non-women rows in icc-womens-u19-t20-world-cup`);

      const womenEditions = await db.rows(`
        SELECT cs.season_start_year AS yr, COUNT(DISTINCT ps.person_id)::int AS players
        FROM competitions c
        JOIN competition_seasons cs ON cs.competition_id = c.id
        JOIN player_seasons ps ON ps.competition_season_id = cs.id
        WHERE c.slug = 'icc-womens-u19-t20-world-cup'
        GROUP BY cs.season_start_year
      `);
      const byYr = new Map(womenEditions.map((r) => [Number(r.yr), Number(r.players)]));
      assert.ok((byYr.get(2023) || 0) >= 50, `Women's U19 2023 expected >= 50 players, got ${byYr.get(2023) || 0}`);
      assert.ok((byYr.get(2025) || 0) >= 15, `Women's U19 2025 expected >= 15 players, got ${byYr.get(2025) || 0}`);

      const hub = await http.getHtml(baseUrl, '/world-cup/u19');
      assert.equal(hub.status, 200, `/world-cup/u19: expected HTTP 200, got ${hub.status}`);
      const vis = stripScriptsAndStyles(hub.text);

      // 1. Hub must explicitly distinguish BOTH Men's and Women's U19 cohorts (not just hardcoded Host badge)
      assert.match(
        vis,
        /Men['’]s/i,
        '/world-cup/u19 missing explicit Men\'s cohort labeling (cannot distinguish Men\'s vs Women\'s cohorts)',
      );
      assert.match(
        vis,
        /Women['’]s/i,
        '/world-cup/u19 missing explicit Women\'s cohort labeling',
      );

      // 2. Discover 2023 & 2025 Women's cohort links directly from /world-cup/u19 (supports /2023?gender=women, /women/2023, /women-2023, or /2023)
      const cohortAnchors = [
        ...hub.text.matchAll(/<a\b[^>]*href=["'](\/world-cup\/u19\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi),
      ].map((m) => ({
        href: m[1],
        text: m[2].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim(),
      }));

      const women2023Link =
        cohortAnchors.find((a) => /2023/.test(a.href) && /women/i.test(`${a.href} ${a.text}`)) ||
        cohortAnchors.find((a) => /2023/.test(a.href));
      const women2025Link =
        cohortAnchors.find((a) => /2025/.test(a.href) && /women/i.test(`${a.href} ${a.text}`)) ||
        cohortAnchors.find((a) => /2025/.test(a.href));
      const men2008Link =
        cohortAnchors.find((a) => /2008/.test(a.href) && !/women/i.test(`${a.href} ${a.text}`)) ||
        cohortAnchors.find((a) => /2008/.test(a.href));

      assert.ok(women2023Link, '/world-cup/u19 missing link to 2023 Women\'s U19 cohort');
      assert.ok(women2025Link, '/world-cup/u19 missing link to 2025 Women\'s U19 cohort');
      assert.ok(men2008Link, '/world-cup/u19 missing link to 2008 Men\'s U19 cohort');

      // Ensure 2023 & 2025 are explicitly identified as Women's via link/heading OR dedicated Women's section heading
      const headingAndLinkText = [
        ...[...hub.text.matchAll(/<h[1-3]\b[^>]*>([\s\S]*?)<\/h[1-3]>/gi)].map((m) => m[1]),
        ...cohortAnchors.map((a) => `${a.href} ${a.text}`),
      ]
        .join('\n')
        .replace(/<[^>]+>/g, ' ');
      assert.ok(
        /Women/i.test(`${women2023Link.href} ${women2023Link.text}`) ||
          /Women[\s\S]{0,600}2023|2023[\s\S]{0,120}Women/i.test(headingAndLinkText),
        '/world-cup/u19 does not distinguish 2023 as a Women\'s cohort in headings/links/sections',
      );
      assert.ok(
        /Women/i.test(`${women2025Link.href} ${women2025Link.text}`) ||
          /Women[\s\S]{0,600}2025|2025[\s\S]{0,120}Women/i.test(headingAndLinkText),
        '/world-cup/u19 does not distinguish 2025 as a Women\'s cohort in headings/links/sections',
      );

      // 3. Follow 2023 Women's cohort page: title/H1 must identify Women's U19 and tbody must contain ONLY women
      const w2023Page = await http.getHtml(baseUrl, women2023Link.href);
      assert.equal(w2023Page.status, 200, `${women2023Link.href}: expected HTTP 200, got ${w2023Page.status}`);
      const w2023H1 = (/<h1\b[^>]*>([\s\S]*?)<\/h1>/i.exec(w2023Page.text)?.[1] || '').replace(/<[^>]+>/g, ' ');
      assert.match(
        `${w2023Page.title || ''} ${w2023H1}`,
        /Women/i,
        `${women2023Link.href}: <title>/<h1> ("${w2023H1.trim()}") does not identify Women's U19 cohort`,
      );
      const w2023Slugs = [...extractEntityLinks(extractTbodyHtml(w2023Page.text), '/players/')].map((p) =>
        p.replace(/^\/players\//, ''),
      );
      assert.ok(w2023Slugs.length >= 10, `${women2023Link.href}: expected >= 10 graduate links, got ${w2023Slugs.length}`);
      const w2023Genders = await db.rows(
        `SELECT gender, COUNT(*)::int AS cnt FROM persons WHERE slug = ANY($1::text[]) GROUP BY gender`,
        [w2023Slugs],
      );
      const w2023ByG = new Map(w2023Genders.map((r) => [r.gender, Number(r.cnt)]));
      assert.equal(w2023ByG.get('men') || 0, 0, `${women2023Link.href}: Men's players leaked onto Women's 2023 U19 cohort page`);
      assert.ok((w2023ByG.get('women') || 0) >= 10, `${women2023Link.href}: expected >= 10 women players in DB, got ${w2023ByG.get('women') || 0}`);

      // 4. Follow 2008 Men's cohort page: tbody must contain ONLY men
      const m2008Page = await http.getHtml(baseUrl, men2008Link.href);
      assert.equal(m2008Page.status, 200, `${men2008Link.href}: expected HTTP 200, got ${m2008Page.status}`);
      const m2008Slugs = [...extractEntityLinks(extractTbodyHtml(m2008Page.text), '/players/')].map((p) =>
        p.replace(/^\/players\//, ''),
      );
      assert.ok(m2008Slugs.length >= 20, `${men2008Link.href}: expected >= 20 graduate links, got ${m2008Slugs.length}`);
      const m2008Genders = await db.rows(
        `SELECT gender, COUNT(*)::int AS cnt FROM persons WHERE slug = ANY($1::text[]) GROUP BY gender`,
        [m2008Slugs],
      );
      const m2008ByG = new Map(m2008Genders.map((r) => [r.gender, Number(r.cnt)]));
      assert.equal(m2008ByG.get('women') || 0, 0, `${men2008Link.href}: Women's players leaked onto Men's 2008 U19 cohort page`);
      assert.ok((m2008ByG.get('men') || 0) >= 20, `${men2008Link.href}: expected >= 20 men players in DB, got ${m2008ByG.get('men') || 0}`);
    },
  }),

  defineTest({
    id: 'T2-F6-05',
    tier: 2,
    feature: 'F6',
    title: 'Associate women & diacritic names (Suné Luus, Chanida Sutthiruang, Sarah Bryce) resolve cleanly without mojibake',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const anchors = [
        { hex: '6d76bc23', query: 'Luus', name: 'Suné Luus' },
        { hex: 'f6ddfe08', query: 'Sutthiruang', name: 'Chanida Sutthiruang' },
        { hex: '2ca65aee', query: 'Sarah Bryce', name: 'Sarah Bryce' },
      ];

      for (const a of anchors) {
        const rec = await db.one(
          `SELECT p.slug, p.full_name, p.gender
           FROM persons p
           JOIN person_external_ids pe ON pe.person_id = p.id
           WHERE pe.source_id = 'cricsheet' AND pe.external_id = $1`,
          [a.hex],
        );
        assert.ok(rec, `${a.name} (${a.hex}) missing in DB`);
        assert.equal(rec.gender, 'women', `${a.name}: expected gender=women`);

        const search = await fixtures.resolvePlayerBySearch(baseUrl, a.query, (c) => c.slug === rec.slug, { limit: 10 });
        assert.ok(
          search && search.item.type === 'player',
          `Search q="${a.query}"&type=player&limit=10 failed to return /players/${rec.slug}`,
        );

        const page = await http.getHtml(baseUrl, `/players/${rec.slug}`);
        assert.equal(page.status, 200);
        assert.match(page.headers['content-type'] || '', /text\/html/i);
        assert.ok(
          /charset=utf-8/i.test(page.headers['content-type'] || '') ||
            /<meta\s+charset=["']?utf-8["']?/i.test(page.text),
          `/players/${rec.slug} missing UTF-8 declaration in Content-Type or <meta charset>`,
        );
        assert.ok(!page.text.includes('\uFFFD'), `/players/${rec.slug} contains Unicode replacement char U+FFFD`);
        assert.doesNotMatch(page.text, /Ã©|Ã¡|Ã¶/, `/players/${rec.slug} contains Latin-1 mojibake`);
        assertNoBadStatTokens(page, `/players/${rec.slug}`);
      }
    },
  }),

  // =========================================================================
  // FEATURE F7 — Wikimedia Infobox Styles, Roles & Sanity Boundaries (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F7-01',
    tier: 2,
    feature: 'F7',
    title: 'all_rounder role skew boundary (< 50%, down from 67.5%) with balanced specialist shares',
    modes: ['live'],
    async run({ db }) {
      const rows = await db.rows(`SELECT role, COUNT(*)::int AS cnt FROM persons WHERE role <> 'unknown' GROUP BY role`);
      const byRole = new Map(rows.map((r) => [r.role, Number(r.cnt)]));
      const total = [...byRole.values()].reduce((a, b) => a + b, 0);
      assert.ok(total > 0);

      const arShare = (byRole.get('all_rounder') || 0) / total;
      const batShare = (byRole.get('batter') || 0) / total;
      const bowlShare = (byRole.get('bowler') || 0) / total;
      const wkShare = (byRole.get('wicketkeeper') || 0) / total;

      assert.ok(arShare < 0.5, `classified all_rounder share ${(arShare * 100).toFixed(1)}% still >= 50% (baseline 67.5%)`);
      assert.ok(batShare >= 0.15, `classified batter share ${(batShare * 100).toFixed(1)}% < 15%`);
      assert.ok(bowlShare >= 0.2, `classified bowler share ${(bowlShare * 100).toFixed(1)}% < 20%`);
      assert.ok(wkShare >= 0.03, `classified wicketkeeper share ${(wkShare * 100).toFixed(1)}% < 3%`);
    },
  }),

  defineTest({
    id: 'T2-F7-02',
    tier: 2,
    feature: 'F7',
    title: 'Zero raw wikitext markup in bio/style columns and hyphen/space-tolerant /roles/finger-spinners & wrist-and-leg-spinners',
    modes: ['live'],
    async run({ baseUrl, db, http }) {
      const dirtyMarkup = await db.scalarNumber(`
        SELECT COUNT(*)::int
        FROM persons
        WHERE COALESCE(bowling_style, '') ~ '(\\{\\{|\\}\\}|\\[\\[|\\]\\]|<|>|\\|)'
           OR COALESCE(batting_hand, '') ~ '(\\{\\{|\\}\\}|\\[\\[|\\]\\]|<|>|\\|)'
           OR COALESCE(birth_city, '') ~ '(\\{\\{|\\}\\}|\\[\\[|\\]\\]|<|>|\\|)'
      `);
      assert.equal(dirtyMarkup, 0, `Found ${dirtyMarkup} persons rows with raw wikitext/HTML markup in bio/style columns`);

      for (const route of ['/roles/finger-spinners', '/roles/wrist-and-leg-spinners']) {
        const page = await http.getHtml(baseUrl, route);
        assert.equal(page.status, 200, `${route} returned HTTP ${page.status}`);
        const vis = stripScriptsAndStyles(page.text);
        const countMatch = /(\d[\d,]*)\s*(?:verified\s+)?(?:cricketers?|players?|total)/i.exec(vis);
        const parsedCount = countMatch ? Number(countMatch[1].replace(/,/g, '')) : 0;
        const tbodyLinks = extractEntityLinks(extractTbodyHtml(page.text) || page.text, '/players/').size;
        assert.ok(
          parsedCount >= 100 || tbodyLinks >= 50,
          `${route}: expected >= 100 matching spinners (count=${parsedCount}, page links=${tbodyLinks})`,
        );
        assertNoBadStatTokens(page, route);
      }
    },
  }),

  defineTest({
    id: 'T2-F7-03',
    tier: 2,
    feature: 'F7',
    title: 'Strict canonical batting_hand enum (Right-hand bat / Left-hand bat only) and /roles/left-hand-batters >= 500',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const badHands = await db.scalarNumber(
        `SELECT COUNT(*)::int
         FROM persons
         WHERE batting_hand IS NOT NULL
           AND batting_hand <> ALL($1::text[])`,
        [fixtures.CANONICAL_BATTING_HANDS],
      );
      assert.equal(badHands, 0, `Found ${badHands} non-canonical batting_hand values outside Right-hand bat / Left-hand bat`);

      const dist = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE batting_hand = 'Right-hand bat')::int AS rhb,
          COUNT(*) FILTER (WHERE batting_hand = 'Left-hand bat')::int AS lhb
        FROM persons
      `);
      assert.ok(Number(dist.rhb) >= 3000, `Right-hand bat expected >= 3,000, got ${dist.rhb}`);
      assert.ok(Number(dist.lhb) >= 800, `Left-hand bat expected >= 800, got ${dist.lhb}`);

      const lhbPage = await http.getHtml(baseUrl, '/roles/left-hand-batters');
      assert.equal(lhbPage.status, 200);
      const vis = stripScriptsAndStyles(lhbPage.text);
      const countMatch = /(\d[\d,]*)\s*(?:verified\s+)?(?:cricketers?|players?|total)/i.exec(vis);
      const parsedCount = countMatch ? Number(countMatch[1].replace(/,/g, '')) : 0;
      assert.ok(parsedCount >= 500, `/roles/left-hand-batters expected >= 500 reported players, got ${parsedCount}`);
    },
  }),

  defineTest({
    id: 'T2-F7-04',
    tier: 2,
    feature: 'F7',
    title: 'Wikimedia source_id="wikipedia" player_seasons strictly obey roster_only zero-fabrication boundary',
    modes: ['live'],
    async run({ db }) {
      const wikiSource = await db.scalarNumber(`SELECT COUNT(*)::int FROM sources WHERE id = 'wikipedia'`);
      assert.equal(wikiSource, 1, 'sources table missing id="wikipedia"');

      const violations = await db.one(`
        SELECT
          COUNT(*)::int AS total_wiki,
          COUNT(*) FILTER (WHERE cs.coverage_status <> 'roster_only')::int AS non_roster,
          COUNT(*) FILTER (
            WHERE COALESCE(ps.runs, 0) > 0
               OR COALESCE(ps.wickets, 0) > 0
               OR ps.batting_avg IS NOT NULL
               OR ps.bowling_avg IS NOT NULL
               OR ps.advanced_stats <> '{}'::jsonb
          )::int AS fabricated
        FROM player_seasons ps
        JOIN competition_seasons cs ON cs.id = ps.competition_season_id
        WHERE ps.source_id = 'wikipedia'
      `);
      assert.ok(
        Number(violations.total_wiki) >= 50,
        `Expected >= 50 wikipedia player_seasons rows to verify roster_only zero-fabrication boundary (matching T1-F7-04), got ${violations.total_wiki}`,
      );
      assert.equal(Number(violations.non_roster), 0, `Found ${violations.non_roster} wikipedia player_seasons outside roster_only`);
      assert.equal(Number(violations.fabricated), 0, `Found ${violations.fabricated} wikipedia player_seasons with fabricated stats`);
    },
  }),

  defineTest({
    id: 'T2-F7-05',
    tier: 2,
    feature: 'F7',
    title: 'Biographical date and field sanity boundary (0 future/pre-1700 DOBs, 0 blank/whitespace bio strings)',
    modes: ['live'],
    async run({ db }) {
      const bad = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE birth_date > CURRENT_DATE)::int AS future_dob,
          COUNT(*) FILTER (WHERE birth_date < DATE '1700-01-01')::int AS ancient_dob,
          COUNT(*) FILTER (WHERE batting_hand IS NOT NULL AND BTRIM(batting_hand) = '')::int AS blank_bat,
          COUNT(*) FILTER (WHERE bowling_style IS NOT NULL AND BTRIM(bowling_style) = '')::int AS blank_bowl,
          COUNT(*) FILTER (WHERE birth_city IS NOT NULL AND BTRIM(birth_city) = '')::int AS blank_city
        FROM persons
      `);
      for (const [k, v] of Object.entries(bad)) {
        assert.equal(Number(v), 0, `Bio sanity boundary "${k}" violated (${v} rows)`);
      }
    },
  }),

  // =========================================================================
  // FEATURE F8 — Career Stats Archive & Official Caps Boundaries (5 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F8-01',
    tier: 2,
    feature: 'F8',
    title: 'Pre-2001 archive-only legend (Don Bradman): 0 Cricsheet stints, indexable via archive, 99.94 avg, HTTP 200 non-noindex',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const slug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', fixtures.HISTORICAL_LEGENDS.bradman.cricsheet);
      assert.ok(slug, 'Don Bradman (73d630e7) not found');

      const mv = await db.one(
        `SELECT person_id, full_stats_stints, matchday_stints, total_matches, total_runs, total_wickets,
                has_career_archive, is_indexable
         FROM mv_player_career_summary WHERE slug = $1`,
        [slug],
      );
      assert.equal(Number(mv.full_stats_stints), 0, `Bradman must have 0 full_stats_stints, got ${mv.full_stats_stints}`);
      assert.equal(Number(mv.matchday_stints), 0, `Bradman must have 0 matchday_stints, got ${mv.matchday_stints}`);
      assert.equal(Number(mv.total_matches), 0, `Bradman MV total_matches must be 0, got ${mv.total_matches}`);
      assert.equal(Number(mv.total_runs), 0, `Bradman MV total_runs must be 0, got ${mv.total_runs}`);
      assert.equal(Number(mv.total_wickets), 0, `Bradman MV total_wickets must be 0, got ${mv.total_wickets}`);
      assert.equal(mv.has_career_archive, true, 'Bradman must have has_career_archive = true');
      assert.equal(mv.is_indexable, true, 'Bradman must be indexable via Career Archive');

      const bradmanPs = await db.one(
        `SELECT
           COUNT(*) FILTER (
             WHERE ps.source_id = 'cricsheet'
                OR cs.coverage_status IN ('full_stats', 'matchday_sheets')
           )::int AS non_roster_rows,
           COUNT(*) FILTER (
             WHERE COALESCE(ps.matches, 0) > 0
                OR COALESCE(ps.runs, 0) > 0
                OR COALESCE(ps.wickets, 0) > 0
                OR ps.advanced_stats <> '{}'::jsonb
           )::int AS fabricated_stat_rows
         FROM player_seasons ps
         JOIN competition_seasons cs ON cs.id = ps.competition_season_id
         WHERE ps.person_id = $1`,
        [mv.person_id],
      );
      assert.equal(
        Number(bradmanPs.non_roster_rows),
        0,
        `Bradman must have 0 cricsheet/full_stats/matchday_sheets rows, got ${bradmanPs.non_roster_rows}`,
      );
      assert.equal(
        Number(bradmanPs.fabricated_stat_rows),
        0,
        `Bradman must have 0 player_seasons rows with fabricated stats, got ${bradmanPs.fabricated_stat_rows}`,
      );

      const pct = await db.one(
        `SELECT matches, runs, batting_avg, hundreds, source_id, as_of_date, coverage_status
         FROM player_career_totals pct
         JOIN persons p ON p.id = pct.person_id
         WHERE p.slug = $1 AND pct.format = 'test'`,
        [slug],
      );
      assert.ok(pct, 'Bradman missing Test row in player_career_totals');
      assert.equal(Number(pct.matches), 52);
      assert.equal(Number(pct.runs), 6996);
      assert.ok(Math.abs(Number(pct.batting_avg) - 99.94) < 0.02, `Bradman Test avg=${pct.batting_avg}`);
      assert.equal(Number(pct.hundreds), 29);
      assert.equal(pct.source_id, 'wikipedia');
      assert.ok(pct.as_of_date);
      assert.equal(pct.coverage_status, 'career_summary');

      const page = await http.getHtml(baseUrl, `/players/${slug}`);
      assert.equal(page.status, 200);
      assert.ok(!(page.robots || '').toLowerCase().includes('noindex'), `Bradman /players/${slug} must not be noindex`);
      const vis = stripScriptsAndStyles(page.text);
      assert.ok(vis.includes('99.94'), 'Bradman profile missing 99.94 average');
      assert.match(vis, /6,?996/, 'Bradman profile missing 6,996 Test runs');
      assert.match(vis, /Wikipedia/i, 'Bradman profile missing Wikipedia source attribution');
      assertNoBadStatTokens(page, `/players/${slug}`);
    },
  }),

  defineTest({
    id: 'T2-F8-02',
    tier: 2,
    feature: 'F8',
    title: 'Hybrid legend (Sachin Tendulkar): post-2002 Cricsheet seasons strictly separated from 200-Test/463-ODI archive',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const slug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', fixtures.HISTORICAL_LEGENDS.tendulkar.cricsheet);
      assert.ok(slug, 'Sachin Tendulkar (d2c2b2d5) not found');

      const mv = await db.one(
        `SELECT has_career_archive, is_indexable, test_matches, odi_matches
         FROM mv_player_career_summary WHERE slug = $1`,
        [slug],
      );
      assert.equal(mv.has_career_archive, true, 'Sachin Tendulkar must have has_career_archive = true');
      assert.equal(mv.is_indexable, true, 'Sachin Tendulkar must have is_indexable = true');
      const tm = Number(mv.test_matches);
      const om = Number(mv.odi_matches);
      assert.ok(tm >= 70 && tm <= 105, `Tendulkar MV test_matches=${tm} outside post-2002 Cricsheet range [70, 105]`);
      assert.ok(om >= 130 && om <= 170, `Tendulkar MV odi_matches=${om} outside post-2002 Cricsheet range [130, 170]`);

      const pctRows = await db.rows(
        `SELECT format, matches, runs, hundreds, source_id, as_of_date
         FROM player_career_totals pct
         JOIN persons p ON p.id = pct.person_id
         WHERE p.slug = $1 AND pct.format IN ('test', 'odi')`,
        [slug],
      );
      const byFmt = new Map(pctRows.map((r) => [r.format, r]));
      const testArch = byFmt.get('test');
      const odiArch = byFmt.get('odi');
      assert.ok(
        testArch && Number(testArch.matches) === 200 && Number(testArch.runs) === 15921 && Number(testArch.hundreds) === 51,
        `Tendulkar Test archive mismatch: ${JSON.stringify(testArch)}`,
      );
      assert.ok(
        odiArch && Number(odiArch.matches) === 463 && Number(odiArch.runs) === 18426 && Number(odiArch.hundreds) === 49,
        `Tendulkar ODI archive mismatch: ${JSON.stringify(odiArch)}`,
      );

      const page = await http.getHtml(baseUrl, `/players/${slug}`);
      assert.equal(page.status, 200, `/players/${slug}: expected HTTP 200, got ${page.status}`);
      const vis = stripScriptsAndStyles(page.text);
      assert.match(vis, /Sachin.*Tendulkar/i, `/players/${slug} missing expanded "Sachin Tendulkar" name`);
      assert.match(vis, /15,?921/, `/players/${slug} missing archived 15,921 Test runs`);
      assert.match(vis, /18,?426/, `/players/${slug} missing archived 18,426 ODI runs`);
      assert.match(vis, /Wikipedia/i, `/players/${slug} missing Wikipedia attribution`);
      assertNoBadStatTokens(page, `/players/${slug}`);
    },
  }),

  defineTest({
    id: 'T2-F8-03',
    tier: 2,
    feature: 'F8',
    title: 'Pre-Cricsheet Wikidata-only legends (Viv Richards / Garfield Sobers / Sunil Gavaskar) ingested and archive-indexable',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const qids = fixtures.HISTORICAL_LEGENDS.preCricsheet.map((l) => l.wikidata);
      const rows = await db.rows(
        `SELECT p.id AS person_id, p.slug, p.full_name, pe.external_id AS qid,
                pcs.full_stats_stints, pcs.matchday_stints,
                pcs.total_matches, pcs.total_runs, pcs.total_wickets,
                pcs.has_career_archive, pcs.is_indexable,
                pct.matches AS test_matches, pct.runs AS test_runs, pct.source_id, pct.as_of_date
         FROM persons p
         JOIN person_external_ids pe ON pe.person_id = p.id AND pe.source_id = 'wikidata'
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         LEFT JOIN player_career_totals pct ON pct.person_id = p.id AND pct.format = 'test'
         WHERE pe.external_id = ANY($1::text[])`,
        [qids],
      );

      const valid = rows.filter(
        (r) =>
          Number(r.full_stats_stints) === 0 &&
          Number(r.matchday_stints) === 0 &&
          Number(r.total_matches) === 0 &&
          Number(r.total_runs) === 0 &&
          Number(r.total_wickets) === 0 &&
          r.has_career_archive === true &&
          r.is_indexable === true &&
          Number(r.test_matches) >= 90 &&
          Number(r.test_runs) >= 8000 &&
          r.source_id === 'wikipedia' &&
          r.as_of_date !== null,
      );
      assert.ok(
        valid.length >= 2,
        `Expected >= 2 of (Viv Richards, Garfield Sobers, Sunil Gavaskar) as archive-indexable Wikidata-only legends, found ${valid.length}`,
      );

      for (const r of valid) {
        const legendPs = await db.one(
          `SELECT
             COUNT(*) FILTER (
               WHERE ps.source_id = 'cricsheet'
                  OR cs.coverage_status IN ('full_stats', 'matchday_sheets')
             )::int AS non_roster_rows,
             COUNT(*) FILTER (
               WHERE COALESCE(ps.matches, 0) > 0
                  OR COALESCE(ps.runs, 0) > 0
                  OR COALESCE(ps.wickets, 0) > 0
                  OR ps.advanced_stats <> '{}'::jsonb
             )::int AS fabricated_stat_rows
           FROM player_seasons ps
           JOIN competition_seasons cs ON cs.id = ps.competition_season_id
           WHERE ps.person_id = $1`,
          [r.person_id],
        );
        assert.equal(
          Number(legendPs.non_roster_rows),
          0,
          `${r.full_name} must have 0 cricsheet/full_stats/matchday_sheets rows, got ${legendPs.non_roster_rows}`,
        );
        assert.equal(
          Number(legendPs.fabricated_stat_rows),
          0,
          `${r.full_name} must have 0 player_seasons rows with fabricated stats, got ${legendPs.fabricated_stat_rows}`,
        );

        const page = await http.getHtml(baseUrl, `/players/${r.slug}`);
        assert.equal(page.status, 200);
        assert.ok(!(page.robots || '').toLowerCase().includes('noindex'));
        assertNoBadStatTokens(page, `/players/${r.slug}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F8-04',
    tier: 2,
    feature: 'F8',
    title: 'Women\'s historical legends (Belinda Clark, Mithali Raj) carry Career Archive without double-counting Cricsheet stints',
    modes: ['live'],
    async run({ db, fixtures }) {
      const w = fixtures.HISTORICAL_LEGENDS.women;
      const raj = await db.one(
        `SELECT p.gender, pcs.has_career_archive, pcs.is_indexable, pcs.odi_matches AS cs_odi,
                pct.matches AS arch_odi, pct.runs AS arch_runs
         FROM person_external_ids pe
         JOIN persons p ON p.id = pe.person_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         LEFT JOIN player_career_totals pct ON pct.person_id = p.id AND pct.format = 'odi'
         WHERE pe.source_id = 'cricsheet' AND pe.external_id = $1`,
        [w.mithaliRaj.cricsheet],
      );
      assert.ok(raj, 'Mithali Raj missing');
      assert.equal(raj.gender, 'women', `Mithali Raj expected gender='women', got ${raj.gender}`);
      assert.equal(raj.has_career_archive, true, 'Mithali Raj must have has_career_archive = true');
      assert.equal(raj.is_indexable, true, 'Mithali Raj must have is_indexable = true');
      assert.ok(Number(raj.arch_odi) >= 225 && Number(raj.arch_odi) <= 235, `Mithali Raj archive ODIs=${raj.arch_odi}`);
      assert.ok(Number(raj.arch_runs) >= 7500, `Mithali Raj archive ODI runs=${raj.arch_runs}`);
      assert.ok(
        Number(raj.cs_odi) >= 60 && Number(raj.cs_odi) < 150,
        `Mithali Raj MV Cricsheet odi_matches=${raj.cs_odi} appears double-counted`,
      );

      const clark = await db.one(
        `SELECT p.gender, pcs.has_career_archive, pcs.is_indexable, pcs.odi_matches AS cs_odi,
                pct.matches AS arch_odi, pct.runs AS arch_runs
         FROM person_external_ids pe
         JOIN persons p ON p.id = pe.person_id
         JOIN mv_player_career_summary pcs ON pcs.person_id = p.id
         LEFT JOIN player_career_totals pct ON pct.person_id = p.id AND pct.format = 'odi'
         WHERE pe.source_id = 'cricsheet' AND pe.external_id = $1`,
        [w.belindaClark.cricsheet],
      );
      assert.ok(clark, 'Belinda Clark missing');
      assert.equal(clark.gender, 'women', `Belinda Clark expected gender='women', got ${clark.gender}`);
      assert.equal(clark.has_career_archive, true, 'Belinda Clark must have has_career_archive = true');
      assert.equal(clark.is_indexable, true, 'Belinda Clark must have is_indexable = true');
      assert.ok(Number(clark.arch_odi) >= 110 && Number(clark.arch_odi) <= 125, `Belinda Clark archive ODIs=${clark.arch_odi}`);
      assert.ok(Number(clark.arch_runs) >= 4500, `Belinda Clark archive ODI runs=${clark.arch_runs}`);
      assert.equal(Number(clark.cs_odi), 0, `Belinda Clark MV odi_matches=${clark.cs_odi} must stay 0 (unpolluted by archive)`);
    },
  }),

  defineTest({
    id: 'T2-F8-05',
    tier: 2,
    feature: 'F8',
    title: 'player_honors.cap_number positive integer validity, cap-only type guard & uniqueness per (type, nation, gender)',
    modes: ['live'],
    async run({ db }) {
      const checks = await db.one(`
        SELECT
          COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND cap_number <= 0)::int AS non_positive,
          COUNT(*) FILTER (WHERE cap_number IS NOT NULL AND honor_type NOT IN ('test_cap', 'odi_cap', 't20i_cap'))::int AS non_cap_type,
          COUNT(*) FILTER (WHERE cap_number IS NOT NULL)::int AS populated_caps
        FROM player_honors
      `);
      assert.ok(Number(checks.populated_caps) >= 1000, `Expected >= 1,000 numbered caps, got ${checks.populated_caps}`);
      assert.equal(Number(checks.non_positive), 0, `Found ${checks.non_positive} non-positive cap_number rows`);
      assert.equal(Number(checks.non_cap_type), 0, `Found ${checks.non_cap_type} cap_number rows on non-cap honor_type`);

      const dupCaps = await db.scalarNumber(`
        SELECT COUNT(*)::int FROM (
          SELECT ph.honor_type, ph.team_or_nation, p.gender, ph.cap_number
          FROM player_honors ph
          JOIN persons p ON p.id = ph.person_id
          WHERE ph.cap_number IS NOT NULL AND ph.team_or_nation IS NOT NULL
          GROUP BY 1, 2, 3, 4
          HAVING COUNT(DISTINCT ph.person_id) > 1
        ) dup_caps
      `);
      assert.equal(dupCaps, 0, `Found ${dupCaps} duplicate cap numbers assigned to multiple distinct persons`);
    },
  }),

  // =========================================================================
  // FEATURE F9 — Repository Integrity, 404s, Diacritics & Disambiguation (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F9-01',
    tier: 2,
    feature: 'F9',
    title: 'Strict HTTP 404 across all 11 unknown entity routes and all 7 OG PNG routes',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const unknownHtmlRoutes = [
        '/players/nonexistent-cricketer-xyz-999',
        '/competitions/nonexistent-comp-xyz-999',
        '/teams/nonexistent-team-xyz-999',
        '/clubs/nonexistent-club-xyz-999',
        '/nations/zzz',
        '/cities/nonexistent-city-xyz-999',
        '/pathways/nonexistent-pathway-xyz-999',
        '/honors/nonexistent-honor-xyz-999',
        '/roles/nonexistent-role-xyz-999',
        '/world-cup/u19/1901',
        '/competitions/indian-premier-league/1901',
      ];
      for (const route of unknownHtmlRoutes) {
        const res = await http.getHtml(baseUrl, route);
        assert.equal(res.status, 404, `${route}: expected HTTP 404, got ${res.status}`);
      }

      const unknownOgRoutes = [
        '/players/nonexistent-cricketer-xyz-999/og.png',
        '/competitions/nonexistent-comp-xyz-999/og.png',
        '/clubs/nonexistent-club-xyz-999/og.png',
        '/nations/zzz/og.png',
        '/world-cup/u19/1901/og.png',
        '/cities/nonexistent-city-xyz-999/og.png',
        '/compare/og.png?a=nonexistent-cricketer-xyz-999&b=virat-kohli',
        '/compare/og.png?p1=nonexistent-cricketer-xyz-999&p2=virat-kohli',
      ];
      for (const route of unknownOgRoutes) {
        const res = await http.getPng(baseUrl, route);
        assert.equal(res.status, 404, `${route}: expected HTTP 404, got ${res.status}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F9-02',
    tier: 2,
    feature: 'F9',
    title: 'Zero silent pilot-seed fallback on empty search and impossible filter in live Postgres mode',
    modes: ['live'],
    async run({ baseUrl, http }) {
      const apiEmpty = await http.getJson(baseUrl, '/api/search.json?q=zzzzqxjw999');
      assert.equal(apiEmpty.status, 200);
      assert.deepEqual(apiEmpty.data?.items, [], 'Empty search query returned non-empty items');

      const apiShort = await http.getJson(baseUrl, '/api/search.json?q=a');
      assert.equal(apiShort.status, 200);
      assert.deepEqual(apiShort.data?.items, [], '1-char query expected empty items');

      const htmlEmpty = await http.getHtml(baseUrl, '/search?q=zzzzqxjw999');
      assert.equal(htmlEmpty.status, 200);
      assert.ok(!htmlEmpty.text.includes('/players/virat-kohli'), 'Empty /search leaked pilot-seed virat-kohli');

      const impossibleFilter = await http.getHtml(baseUrl, '/players?gender=women&nation=ZZZ');
      assert.equal(impossibleFilter.status, 200);
      const tbody = extractTbodyHtml(impossibleFilter.text);
      const leakedLinks = extractEntityLinks(tbody, '/players/');
      assert.equal(
        leakedLinks.size,
        0,
        `/players?gender=women&nation=ZZZ leaked ${leakedLinks.size} player link(s) via fallback/ignored filter`,
      );
    },
  }),

  defineTest({
    id: 'T2-F9-03',
    tier: 2,
    feature: 'F9',
    title: 'Out-of-range and invalid sitemap shard status codes (999 -> 404, 0/-1/abc/1.5 -> 400)',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const oob = await http.getXml(baseUrl, '/sitemap-players-999.xml');
      assert.equal(oob.status, 404, `/sitemap-players-999.xml expected 404, got ${oob.status}`);

      for (const bad of ['0', '-1', 'abc', '1.5']) {
        const res = await http.getXml(baseUrl, `/sitemap-players-${bad}.xml`);
        assert.equal(res.status, 400, `/sitemap-players-${bad}.xml expected 400, got ${res.status}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F9-04',
    tier: 2,
    feature: 'F9',
    title: 'Diacritic city slugs (whangarei, yaounde, balangoda) resolve HTTP 200 and /cities links round-trip cleanly',
    modes: ['live'],
    async run({ baseUrl, http }) {
      for (const [slug, label] of [
        ['whangarei', 'Whangārei'],
        ['yaounde', 'Yaoundé'],
        ['balangoda', 'Baḷangoḍa'],
      ]) {
        const page = await http.getHtml(baseUrl, `/cities/${slug}`);
        assert.equal(page.status, 200, `/cities/${slug}: expected HTTP 200, got ${page.status}`);
        assert.ok(page.text.includes(label), `/cities/${slug}: missing city label "${label}"`);
        assert.ok(extractEntityLinks(page.text, '/players/').size >= 1, `/cities/${slug}: expected >= 1 player link`);
      }

      const dir = await http.getHtml(baseUrl, '/cities');
      assert.equal(dir.status, 200);
      const cityLinks = [...extractEntityLinks(dir.text, '/cities/')].filter((l) => !l.endsWith('/og.png'));
      assert.ok(cityLinks.length >= 10, '/cities returned too few city links');
      const sample = cityLinks.slice(0, 15);
      for (const link of sample) {
        const res = await http.getHtml(baseUrl, link);
        assert.equal(res.status, 200, `/cities link "${link}" failed round-trip with HTTP ${res.status}`);
      }
    },
  }),

  defineTest({
    id: 'T2-F9-05',
    tier: 2,
    feature: 'F9',
    title: '/teams/[slug]?comp=&season= disambiguates multi-competition squads and keeps ?season= backwards-compat',
    modes: ['live'],
    async run({ baseUrl, http }) {
      const engTest = await http.getHtml(baseUrl, '/teams/england?comp=icc-world-test-championship&season=2023');
      const engWodi = await http.getHtml(baseUrl, '/teams/england?comp=womens-odi-international&season=2023');
      assert.equal(engTest.status, 200);
      assert.equal(engWodi.status, 200);
      assert.ok((engTest.robots || '').toLowerCase().includes('noindex'));
      assert.ok((engWodi.robots || '').toLowerCase().includes('noindex'));

      const squadTest = extractEntityLinks(extractTbodyHtml(engTest.text) || engTest.text, '/players/');
      const squadWodi = extractEntityLinks(extractTbodyHtml(engWodi.text) || engWodi.text, '/players/');
      assert.ok(squadTest.size >= 10, `England 2023 Test squad expected >= 10 players, got ${squadTest.size}`);
      assert.ok(squadWodi.size >= 10, `England 2023 W-ODI squad expected >= 10 players, got ${squadWodi.size}`);
      const overlap = [...squadTest].filter((p) => squadWodi.has(p));
      assert.equal(overlap.length, 0, `England 2023 Test and W-ODI squads overlapped (${overlap.length} players) — ?comp= ignored`);

      const yorksCc = await http.getHtml(baseUrl, '/teams/yorkshire?comp=county-championship&season=2025');
      const yorksBlast = await http.getHtml(baseUrl, '/teams/yorkshire?comp=vitality-t20-blast&season=2025');
      assert.equal(yorksCc.status, 200);
      assert.equal(yorksBlast.status, 200);
      assert.match(stripScriptsAndStyles(yorksCc.text), /County Championship/i);
      assert.match(stripScriptsAndStyles(yorksBlast.text), /Blast/i);

      // Backwards-compatible ?season= only
      const legacyEng = await http.getHtml(baseUrl, '/teams/england?season=2023');
      const legacyYorks = await http.getHtml(baseUrl, '/teams/yorkshire?season=2025');
      assert.equal(legacyEng.status, 200);
      assert.equal(legacyYorks.status, 200);
      assert.ok(extractEntityLinks(extractTbodyHtml(legacyEng.text) || legacyEng.text, '/players/').size >= 5);
    },
  }),

  defineTest({
    id: 'T2-F9-06',
    tier: 2,
    feature: 'F9',
    title: 'U19 World Cup cohort pages render real career summaries (distinctT20Leagues not fabricated as 1)',
    modes: ['live'],
    async run({ baseUrl, http }) {
      const y2008 = await http.getHtml(baseUrl, '/world-cup/u19/2008');
      const y2018 = await http.getHtml(baseUrl, '/world-cup/u19/2018');
      assert.equal(y2008.status, 200);
      assert.equal(y2018.status, 200);
      assertNoBadStatTokens(y2008, '/world-cup/u19/2008');
      assertNoBadStatTokens(y2018, '/world-cup/u19/2018');

      assert.ok(y2008.text.includes('/players/virat-kohli') && y2008.text.includes('/players/kane-williamson'));
      assert.ok(y2018.text.includes('/players/shubman-gill') && y2018.text.includes('/players/shaheen-shah-afridi'));

      // Check Franchise T20 / Leagues column across 2008 & 2018 cohort tables (strictly excluding T20I)
      const combinedTbody = `${extractTbodyHtml(y2008.text)}\n${extractTbodyHtml(y2018.text)}`;
      const rows = [...combinedTbody.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) => m[1]);
      let inspectedLeagueCells = 0;
      let multiLeagueCount = 0;

      for (const tr of rows) {
        const tdMatches = tr.matchAll(/<td\b[^>]*data-label=["']([^"']*)["'][^>]*>([\s\S]*?)<\/td>/gi);
        for (const m of tdMatches) {
          const label = m[1].trim();
          // Strictly exclude the T20I matches column
          if (/^t20i\b/i.test(label)) continue;
          if (!/(?:franchise|league)/i.test(label)) continue;

          const cellText = m[2].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
          inspectedLeagueCells += 1;

          // Extract explicit league count: "(3 Lgs)", "(4 Leagues)", "3 Lgs", never the leading match count
          let leagues = null;
          const explicitMatch =
            /\(\s*(\d+)\s*(?:Lgs?|Leagues?)\s*\)/i.exec(cellText) ||
            /(\d+)\s*(?:Lgs?|Leagues?)\b/i.exec(cellText);
          if (explicitMatch) {
            leagues = Number(explicitMatch[1]);
          } else if (/league/i.test(label) && !/franchise|match/i.test(label)) {
            // Dedicated leagues-only column whose entire text is an integer
            const bareInt = /^\s*(\d+)\s*$/.exec(cellText);
            if (bareInt) leagues = Number(bareInt[1]);
          }

          if (leagues !== null && leagues >= 2) {
            multiLeagueCount += 1;
          }
        }
      }

      assert.ok(
        inspectedLeagueCells >= 10,
        `Expected >= 10 Franchise T20 / Leagues cells on U19 2008/2018 cohort pages, inspected ${inspectedLeagueCells}`,
      );
      assert.ok(
        multiLeagueCount >= 2,
        `Expected >= 2 U19 2008/2018 graduates with >= 2 distinct T20 leagues (catching fabricated 1-Lgs bug), found ${multiLeagueCount} across ${inspectedLeagueCells} Franchise/League cells`,
      );
    },
  }),

  // =========================================================================
  // FEATURE F10 — UI/UX Edge Cases, Pagination, Security & Stub SEO (6 Tests)
  // =========================================================================

  defineTest({
    id: 'T2-F10-01',
    tier: 2,
    feature: 'F10',
    title: 'Boundary pagination (page=0, -1, abc, 999999) handled gracefully across /players and directories',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      for (const bad of ['0', '-1', 'abc']) {
        const res = await http.getHtml(baseUrl, `/players?page=${bad}`);
        assert.equal(res.status, 200, `/players?page=${bad} returned HTTP ${res.status}`);
        assertNoBadStatTokens(res, `/players?page=${bad}`);
        assert.ok(
          extractEntityLinks(extractTbodyHtml(res.text) || res.text, '/players/').size >= 1,
          `/players?page=${bad} failed to clamp to page 1`,
        );
      }

      const oobPlayers = await http.getHtml(baseUrl, '/players?page=999999');
      assert.equal(oobPlayers.status, 200);
      assert.ok((oobPlayers.robots || '').toLowerCase().includes('noindex'));
      assert.equal(
        extractEntityLinks(extractTbodyHtml(oobPlayers.text), '/players/').size,
        0,
        '/players?page=999999 returned player rows instead of empty page (possible seed fallback)',
      );

      for (const [dir, prefix] of [
        ['/teams', '/teams/'],
        ['/clubs', '/clubs/'],
        ['/schools', '/clubs/'],
        ['/cities', '/cities/'],
      ]) {
        const clamp = await http.getHtml(baseUrl, `${dir}?page=abc`);
        assert.equal(clamp.status, 200, `${dir}?page=abc returned HTTP ${clamp.status}`);
        assertNoBadStatTokens(clamp, `${dir}?page=abc`);

        const oob = await http.getHtml(baseUrl, `${dir}?page=999999`);
        assert.equal(oob.status, 200, `${dir}?page=999999 returned HTTP ${oob.status}`);
        assert.equal(
          extractEntityLinks(extractTbodyHtml(oob.text), prefix).size,
          0,
          `${dir}?page=999999 ignored page param and dumped unpaginated rows`,
        );
      }
    },
  }),

  defineTest({
    id: 'T2-F10-02',
    tier: 2,
    feature: 'F10',
    title: 'Invalid filter query params on /players and /leaderboards sanitize gracefully without 500 or NaN',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const players = await http.getHtml(
        baseUrl,
        '/players?format=invalid&gender=invalid&role=invalid&tier=invalid&sort=invalid',
      );
      assert.equal(players.status, 200);
      assert.ok(players.title && players.title.length > 0);
      assert.doesNotMatch(players.text, /SyntaxError|TypeError|PostgreSQL|ECONNREFUSED/i);
      assertNoBadStatTokens(players, '/players invalid filters');
      assert.ok(extractEntityLinks(extractTbodyHtml(players.text) || players.text, '/players/').size >= 1);

      const lb = await http.getHtml(
        baseUrl,
        '/leaderboards?format=invalid&gender=invalid&metric=invalid&era=invalid&nation=invalid',
      );
      assert.equal(lb.status, 200);
      assert.ok((lb.robots || '').toLowerCase().includes('noindex'));
      assert.doesNotMatch(lb.text, /SyntaxError|TypeError|PostgreSQL|ECONNREFUSED/i);
      assertNoBadStatTokens(lb, '/leaderboards invalid filters');
    },
  }),

  defineTest({
    id: 'T2-F10-03',
    tier: 2,
    feature: 'F10',
    title: 'XSS and SQLi query payloads safely escaped/parameterized on /search, /api/search.json, and /players',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const xss = '"><script>alert(1)</script>';
      const xssEnc = encodeURIComponent(xss);
      const sqli = "' OR 1=1--";
      const sqliEnc = encodeURIComponent(sqli);

      const sXss = await http.getHtml(baseUrl, `/search?q=${xssEnc}`);
      assert.equal(sXss.status, 200, `/search?q=<xss>: expected HTTP 200, got ${sXss.status}`);
      assertNoXssInjection(sXss, '/search?q=<xss>');

      const pXss = await http.getHtml(baseUrl, `/players?q=${xssEnc}`);
      assert.equal(pXss.status, 200, `/players?q=<xss>: expected HTTP 200, got ${pXss.status}`);
      assertNoXssInjection(pXss, '/players?q=<xss>');
      assert.equal(
        extractEntityLinks(extractTbodyHtml(pXss.text), '/players/').size,
        0,
        '/players?q=<xss> ignored ?q= filter and returned players',
      );

      const apiXss = await http.getJson(baseUrl, `/api/search.json?q=${xssEnc}`);
      assert.equal(apiXss.status, 200, `/api/search.json?q=<xss>: expected HTTP 200, got ${apiXss.status}`);
      assert.match(apiXss.headers['content-type'] || '', /application\/json/i, '/api/search.json missing JSON content-type');
      assert.equal(apiXss.parseError, null, `/api/search.json returned malformed JSON: ${apiXss.parseError}`);
      assert.deepEqual(apiXss.data?.items, [], '/api/search.json?q=<xss> expected empty items');

      const sSqli = await http.getHtml(baseUrl, `/search?q=${sqliEnc}`);
      assert.equal(sSqli.status, 200, `/search?q=<sqli>: expected HTTP 200, got ${sSqli.status}`);
      assert.ok(!sSqli.text.includes('/players/virat-kohli'), '/search SQLi payload returned players');

      const apiSqli = await http.getJson(baseUrl, `/api/search.json?q=${sqliEnc}`);
      assert.equal(apiSqli.status, 200, `/api/search.json?q=<sqli>: expected HTTP 200, got ${apiSqli.status}`);
      assert.deepEqual(apiSqli.data?.items, [], '/api/search.json?q=<sqli> expected empty items');

      const pSqli = await http.getHtml(baseUrl, `/players?q=${sqliEnc}`);
      assert.equal(pSqli.status, 200, `/players?q=<sqli>: expected HTTP 200, got ${pSqli.status}`);
      assert.equal(
        extractEntityLinks(extractTbodyHtml(pSqli.text), '/players/').size,
        0,
        '/players?q=<sqli> ignored ?q= filter or suffered injection',
      );
    },
  }),

  defineTest({
    id: 'T2-F10-04',
    tier: 2,
    feature: 'F10',
    title: 'Domestic-only player (Sam Northeast) displays non-zero all-7-format totals on profile header and OG PNG',
    modes: ['live'],
    async run({ baseUrl, db, fixtures, http }) {
      const slug = await fixtures.resolvePlayerSlugByExternalId(db, 'cricsheet', '7e4c8ba3');
      assert.ok(slug, 'Sam Northeast (7e4c8ba3) missing in DB');

      const mv = await db.one(
        `SELECT total_matches, total_runs
         FROM mv_player_career_summary
         WHERE slug = $1`,
        [slug],
      );
      assert.ok(mv, `Sam Northeast (${slug}) missing from mv_player_career_summary`);
      const dbRuns = Number(mv.total_runs);
      const dbMatches = Number(mv.total_matches);
      assert.ok(dbRuns >= 10000, `Sam Northeast DB total_runs expected >= 10,000, got ${dbRuns}`);
      assert.ok(dbMatches >= 200, `Sam Northeast DB total_matches expected >= 200, got ${dbMatches}`);

      const page = await http.getHtml(baseUrl, `/players/${slug}`);
      assert.equal(page.status, 200, `/players/${slug}: expected HTTP 200, got ${page.status}`);
      assertNoBadStatTokens(page, `/players/${slug}`);
      const vis = stripScriptsAndStyles(page.text);
      assert.doesNotMatch(vis, /\b0\s+total\s+runs\b/i, `/players/${slug} still renders 0 total runs (old 4-format bug)`);

      // Verify actual DB total_runs & total_matches appear in the rendered profile header/summary (above season matrix)
      const seasonIdx = vis.search(/Season-by-Season/i);
      const headerAndSummary = seasonIdx > 0 ? vis.slice(0, seasonIdx) : vis;
      const fmtRuns = dbRuns.toLocaleString('en-US');
      const fmtMatches = dbMatches.toLocaleString('en-US');
      assert.ok(
        headerAndSummary.includes(fmtRuns) || headerAndSummary.includes(String(dbRuns)),
        `/players/${slug} profile header/summary missing actual DB total_runs (${fmtRuns})`,
      );
      assert.ok(
        new RegExp(`\\b(?:${fmtMatches.replace(/,/g, ',?')})\\b`).test(headerAndSummary),
        `/players/${slug} profile header/summary missing actual DB total_matches (${fmtMatches})`,
      );

      assert.match(vis, /First-Class/i, `/players/${slug} missing First-Class format label`);
      assert.match(vis, /List A/i, `/players/${slug} missing List A format label`);
      assert.match(vis, /Domestic T20/i, `/players/${slug} missing Domestic T20 format label`);
      assert.ok(
        (page.ogImage || '').includes(`/players/${slug}/og.png`),
        `/players/${slug} missing og:image pointing to /players/${slug}/og.png`,
      );

      const png = await http.getPng(baseUrl, `/players/${slug}/og.png`);
      assert.equal(png.status, 200, `/players/${slug}/og.png: expected HTTP 200, got ${png.status}`);
      assert.equal(png.validOgDimensions, true, `/players/${slug}/og.png: invalid OG PNG dimensions (${png.width}x${png.height})`);
      assert.ok(png.byteLength > 5000, `/players/${slug}/og.png: PNG byteLength too small (${png.byteLength})`);
    },
  }),

  defineTest({
    id: 'T2-F10-05',
    tier: 2,
    feature: 'F10',
    title: '/compare supports ?a=&b= and legacy ?p1=&p2= backwards-compat, rejects unknown slugs without silent fallback, and returns 404 on OG PNG',
    modes: ['live', 'seed'],
    async run({ baseUrl, http }) {
      const canonical = await http.getHtml(baseUrl, '/compare?a=virat-kohli&b=rashid-khan');
      assert.equal(canonical.status, 200, `/compare?a=virat-kohli&b=rashid-khan: expected HTTP 200, got ${canonical.status}`);
      assert.ok(
        (canonical.robots || '').toLowerCase().includes('noindex'),
        `/compare?a=virat-kohli&b=rashid-khan: expected noindex robots meta, got "${canonical.robots}"`,
      );
      assert.match(stripScriptsAndStyles(canonical.text), /Virat Kohli/i, '/compare?a=&b= missing Virat Kohli');
      assert.match(stripScriptsAndStyles(canonical.text), /Rashid Khan/i, '/compare?a=&b= missing Rashid Khan');

      const legacy = await http.getHtml(baseUrl, '/compare?p1=virat-kohli&p2=rashid-khan');
      assert.equal(legacy.status, 200, `/compare?p1=virat-kohli&p2=rashid-khan: expected HTTP 200, got ${legacy.status}`);
      assert.ok(
        (legacy.robots || '').toLowerCase().includes('noindex'),
        `/compare?p1=virat-kohli&p2=rashid-khan: expected noindex robots meta, got "${legacy.robots}"`,
      );
      assert.match(stripScriptsAndStyles(legacy.text), /Virat Kohli/i, '/compare?p1=&p2= missing Virat Kohli');
      assert.match(stripScriptsAndStyles(legacy.text), /Rashid Khan/i, '/compare?p1=&p2= missing Rashid Khan');

      const womenPair = await http.getHtml(baseUrl, '/compare?a=ellyse-perry&b=smriti-mandhana');
      assert.equal(womenPair.status, 200, `/compare women pair: expected HTTP 200, got ${womenPair.status}`);
      const wVis = stripScriptsAndStyles(womenPair.text);
      assert.match(wVis, /Ellyse Perry/i, '/compare?a=ellyse-perry&b=smriti-mandhana ignored ?a=');
      assert.match(wVis, /Smriti Mandhana/i, '/compare?a=ellyse-perry&b=smriti-mandhana ignored ?b=');

      // Unknown HTML compare slugs: accept strict 404 OR 200 with honest not-found message and ZERO silent fallback comparison bars
      for (const route of [
        '/compare?a=nonexistent-cricketer-xyz-999&b=virat-kohli',
        '/compare?p1=nonexistent-cricketer-xyz-999&p2=virat-kohli',
      ]) {
        const res = await http.getHtml(baseUrl, route);
        assert.ok(
          res.status === 404 || res.status === 200,
          `${route}: expected HTTP 404 or 200 with honest not-found state, got ${res.status}`,
        );
        if (res.status === 200) {
          const vis = stripScriptsAndStyles(res.text);
          assert.match(
            vis,
            /not\s+found|unknown\s+player|could\s+not\s+(?:find|locate)|no\s+player\s+found|invalid\s+player/i,
            `${route}: returned HTTP 200 without an honest not-found message`,
          );
          assert.ok(
            !vis.includes('Head-to-Head Multi-Format Visual Split') &&
              !vis.includes('Detailed Format Matrix') &&
              !res.text.includes('compare-bars-grid') &&
              !res.text.includes('/compare/og.png?'),
            `${route}: silently fell back to rendering comparison bars / default matchup`,
          );
        }
      }

      // Strict 404 on /compare/og.png for unknown slugs
      const unknownOgA = await http.getPng(baseUrl, '/compare/og.png?a=nonexistent-cricketer-xyz-999&b=virat-kohli');
      assert.equal(unknownOgA.status, 404, `Unknown /compare/og.png?a= expected 404, got ${unknownOgA.status}`);
      const unknownOgP1 = await http.getPng(baseUrl, '/compare/og.png?p1=nonexistent-cricketer-xyz-999&p2=virat-kohli');
      assert.equal(unknownOgP1.status, 404, `Unknown /compare/og.png?p1= expected 404, got ${unknownOgP1.status}`);
    },
  }),

  defineTest({
    id: 'T2-F10-06',
    tier: 2,
    feature: 'F10',
    title: 'unverified-stub-cricketer returns HTTP 200 noindex and is strictly excluded from /players, CSV, and all player sitemaps',
    modes: ['live', 'seed'],
    async run({ baseUrl, fixtures, http }) {
      const stubSlug = fixtures.STUB_PLAYER.slug;

      const stubPage = await http.getHtml(baseUrl, `/players/${stubSlug}`);
      assert.equal(stubPage.status, 200);
      assert.ok(
        (stubPage.robots || '').toLowerCase().includes('noindex'),
        `/players/${stubSlug} must include noindex meta`,
      );
      assert.match(stripScriptsAndStyles(stubPage.text), /Tier D|0 verified|unverified/i);

      const dir = await http.getHtml(baseUrl, '/players');
      assert.equal(dir.status, 200);
      assert.ok(!dir.text.includes(`/players/${stubSlug}`), `${stubSlug} leaked into /players directory`);

      const csv = await http.getCsv(baseUrl, '/exports/players.csv');
      assert.equal(csv.status, 200);
      assert.equal(csv.parseErrors.length, 0);
      assert.ok(!csv.text.includes(stubSlug), `${stubSlug} leaked into /exports/players.csv`);

      const idx = await http.getXml(baseUrl, '/sitemap-index.xml');
      assert.equal(idx.status, 200);
      assert.equal(idx.wellFormed, true);
      const playerShards = idx.locs
        .map((l) => http.toLocalPath(l))
        .filter((p) => /^\/sitemap-players-\d+\.xml$/.test(p));
      assert.ok(playerShards.length >= 1, 'Expected at least 1 player sitemap shard');

      for (const shard of playerShards) {
        const sm = await http.getXml(baseUrl, shard);
        assert.equal(sm.status, 200);
        assert.equal(sm.wellFormed, true);
        assert.ok(
          !sm.locs.some((u) => u.includes(stubSlug)),
          `${stubSlug} leaked into player sitemap shard ${shard}`,
        );
      }
    },
  }),
];

export default tests;
