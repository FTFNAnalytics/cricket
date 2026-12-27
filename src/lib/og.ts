import fs from 'node:fs';
import path from 'node:path';
import satori from 'satori';
import { Resvg } from '@resvg/resvg-js';
import type { PlayerCareerArchiveRow, PlayerCareerSummary, PlayerRecord } from './types';
import { CANONICAL_ARCHIVE_FORMAT_ORDER, formatFormatLabel, formatRoleLabel } from './format';

export const OG_WIDTH = 1200;
export const OG_HEIGHT = 630;

interface FontBundle {
  sansRegular: Buffer;
  sansBold: Buffer;
  serifBold: Buffer;
}

let cachedFonts: FontBundle | null = null;

function resolveFontFile(filename: string, fallbackSystemPath: string): Buffer {
  const candidates = [
    path.resolve(process.cwd(), 'src/assets/fonts', filename),
    path.resolve(process.cwd(), 'dist/assets/fonts', filename),
    fallbackSystemPath,
  ];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return fs.readFileSync(candidate);
    }
  }
  throw new Error(`Unable to locate OG font file ${filename}`);
}

function loadFonts(): FontBundle {
  if (!cachedFonts) {
    cachedFonts = {
      sansRegular: resolveFontFile('DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
      sansBold: resolveFontFile('DejaVuSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
      serifBold: resolveFontFile('DejaVuSerif-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'),
    };
  }
  return cachedFonts;
}

function buildStatTile(label: string, value: string, accent = '#C89B3C') {
  return {
    type: 'div',
    props: {
      style: {
        display: 'flex',
        flexDirection: 'column',
        backgroundColor: 'rgba(249, 246, 238, 0.08)',
        border: '1px solid rgba(200, 155, 60, 0.35)',
        borderRadius: '10px',
        padding: '16px 20px',
        minWidth: '175px',
      },
      children: [
        {
          type: 'div',
          props: {
            style: {
              fontSize: '15px',
              fontFamily: 'DejaVuSans',
              fontWeight: 700,
              color: accent,
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
            },
            children: label,
          },
        },
        {
          type: 'div',
          props: {
            style: {
              fontSize: '34px',
              fontFamily: 'DejaVuSans',
              fontWeight: 700,
              color: '#F9F6EE',
              marginTop: '6px',
            },
            children: value,
          },
        },
      ],
    },
  };
}

export async function renderPlayerOgPng(
  player: PlayerRecord,
  summary: PlayerCareerSummary,
  siteHost = 'thelongroadcricket.com',
  careerArchive: readonly PlayerCareerArchiveRow[] = [],
): Promise<Uint8Array> {
  const fonts = loadFonts();

  const totalRuns =
    summary.totalRuns ??
    summary.testRuns +
      summary.odiRuns +
      summary.t20iRuns +
      summary.firstClassRuns +
      summary.listARuns +
      summary.franchiseT20Runs +
      summary.domesticT20Runs;
  const totalWickets =
    summary.totalWickets ??
    summary.testWickets +
      summary.odiWickets +
      summary.t20iWickets +
      summary.firstClassWickets +
      summary.listAWickets +
      summary.franchiseT20Wickets +
      summary.domesticT20Wickets;

  const isArchiveOnly = summary.totalMatches === 0 && careerArchive.length > 0;
  const sortedArchive = [...careerArchive].sort(
    (a, b) =>
      CANONICAL_ARCHIVE_FORMAT_ORDER.indexOf(a.format) -
      CANONICAL_ARCHIVE_FORMAT_ORDER.indexOf(b.format),
  );

  const formatPills: string[] = [];
  if (isArchiveOnly) {
    for (const row of sortedArchive.slice(0, 4)) {
      formatPills.push(`${formatFormatLabel(row.format).toUpperCase()} · ${row.matches} (ARCHIVE)`);
    }
  } else {
    if (summary.testMatches > 0) formatPills.push(`TEST · ${summary.testMatches}`);
    if (summary.odiMatches > 0) formatPills.push(`ODI · ${summary.odiMatches}`);
    if (summary.t20iMatches > 0) formatPills.push(`T20I · ${summary.t20iMatches}`);
    if (summary.firstClassMatches > 0) formatPills.push(`FC · ${summary.firstClassMatches}`);
    if (summary.listAMatches > 0) formatPills.push(`LIST A · ${summary.listAMatches}`);
    if (summary.franchiseT20Matches > 0) {
      formatPills.push(
        summary.distinctT20Leagues > 1
          ? `T20 FRANCHISE · ${summary.distinctT20Leagues} LEAGUES`
          : `T20 FRANCHISE · ${summary.franchiseT20Matches}`,
      );
    }
    if (summary.domesticT20Matches > 0) formatPills.push(`DOM T20 · ${summary.domesticT20Matches}`);
  }
  if (formatPills.length === 0) formatPills.push('PATHWAY PROFILE');
  const visiblePills = formatPills.slice(0, 5);

  const topBadge = isArchiveOnly
    ? 'VERIFIED CAREER ARCHIVE'
    : summary.isAllFormat
      ? 'ALL-FORMAT INTERNATIONAL'
      : summary.distinctT20Leagues >= 5
        ? `${summary.distinctT20Leagues}-LEAGUE T20 GLOBETROTTER`
        : summary.isAssociateBreakthrough
          ? 'ASSOCIATE BREAKTHROUGH'
          : `${player.gender.toUpperCase()} · ${player.role === 'unknown' ? 'CRICKETER' : formatRoleLabel(player.role).toUpperCase()}`;

  const titleSize = player.fullName.length > 22 ? 54 : 68;

  // For archive-only legends, never sum overlapping Test + First-Class or ODI + List A rows; show per-format tiles!
  let statTiles;
  if (isArchiveOnly) {
    const tiles: ReturnType<typeof buildStatTile>[] = [];
    for (const row of sortedArchive.slice(0, 3)) {
      const label = `${formatFormatLabel(row.format)} Archive`;
      const statStr =
        row.runs !== undefined && row.runs > 0
          ? `${row.matches} M · ${row.runs.toLocaleString('en-US')} R`
          : row.wickets !== undefined && row.wickets > 0
            ? `${row.matches} M · ${row.wickets.toLocaleString('en-US')} W`
            : `${row.matches} Matches`;
      tiles.push(buildStatTile(label, statStr));
    }
    const primary = sortedArchive[0];
    if (primary?.battingAvg !== undefined && tiles.length < 4) {
      tiles.push(buildStatTile(`${formatFormatLabel(primary.format)} Avg`, primary.battingAvg.toFixed(2)));
    } else if (primary?.bowlingAvg !== undefined && tiles.length < 4) {
      tiles.push(buildStatTile(`${formatFormatLabel(primary.format)} B-Avg`, primary.bowlingAvg.toFixed(2)));
    }
    if (tiles.length < 4) {
      tiles.push(buildStatTile('Archive Source', 'Wikipedia CC-BY-SA'));
    }
    statTiles = tiles.slice(0, 4);
  } else {
    statTiles = [
      buildStatTile('Test / ODI / T20I', `${summary.testMatches} / ${summary.odiMatches} / ${summary.t20iMatches}`),
      buildStatTile('All-Format Matches', summary.totalMatches.toLocaleString('en-US')),
      buildStatTile('Verified Runs', totalRuns.toLocaleString('en-US')),
      buildStatTile('Verified Wickets', totalWickets.toLocaleString('en-US')),
    ];
  }

  const tree = {
    type: 'div',
    props: {
      style: {
        width: '1200px',
        height: '630px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        backgroundColor: '#0F3D2E',
        color: '#F9F6EE',
        padding: '44px 54px',
        borderTop: '12px solid #991B1B',
        borderBottom: '12px solid #C89B3C',
        fontFamily: 'DejaVuSans',
      },
      children: [
        // Header Bar
        {
          type: 'div',
          props: {
            style: {
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
            },
            children: [
              {
                type: 'div',
                props: {
                  style: { display: 'flex', alignItems: 'center', gap: '16px' },
                  children: [
                    {
                      type: 'div',
                      props: {
                        style: {
                          width: '50px',
                          height: '50px',
                          borderRadius: '8px',
                          backgroundColor: '#C89B3C',
                          color: '#0F3D2E',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          fontWeight: 700,
                          fontSize: '24px',
                        },
                        children: 'LR',
                      },
                    },
                    {
                      type: 'div',
                      props: {
                        style: { display: 'flex', flexDirection: 'column' },
                        children: [
                          {
                            type: 'div',
                            props: {
                              style: {
                                fontSize: '22px',
                                fontWeight: 700,
                                letterSpacing: '0.04em',
                                color: '#F9F6EE',
                              },
                              children: 'THE LONG ROAD: CRICKET',
                            },
                          },
                          {
                            type: 'div',
                            props: {
                              style: {
                                fontSize: '14px',
                                color: '#C89B3C',
                                letterSpacing: '0.08em',
                              },
                              children: 'GLOBAL TALENT PATHWAYS · EVIDENCE TIER ' + summary.evidenceTier,
                            },
                          },
                        ],
                      },
                    },
                  ],
                },
              },
              {
                type: 'div',
                props: {
                  style: {
                    backgroundColor: '#991B1B',
                    color: '#F9F6EE',
                    padding: '10px 18px',
                    borderRadius: '6px',
                    fontSize: '16px',
                    fontWeight: 700,
                    letterSpacing: '0.05em',
                  },
                  children: topBadge,
                },
              },
            ],
          },
        },

        // Center Player Identity
        {
          type: 'div',
          props: {
            style: {
              display: 'flex',
              flexDirection: 'column',
              gap: '14px',
            },
            children: [
              {
                type: 'div',
                props: {
                  style: {
                    fontSize: '20px',
                    fontWeight: 700,
                    color: '#C89B3C',
                    letterSpacing: '0.06em',
                  },
                  children: `${player.nationality.toUpperCase()}${player.role === 'unknown' ? '' : ' · ' + formatRoleLabel(player.role).toUpperCase()}${player.nationalTeamCodes.length ? ' · ' + player.nationalTeamCodes.join(' / ') : ''}`,
                },
              },
              {
                type: 'div',
                props: {
                  style: {
                    fontSize: `${titleSize}px`,
                    fontFamily: 'DejaVuSerif',
                    fontWeight: 700,
                    lineHeight: 1.05,
                    color: '#F9F6EE',
                  },
                  children: player.fullName,
                },
              },
              {
                type: 'div',
                props: {
                  style: {
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: '10px',
                    marginTop: '4px',
                  },
                  children: visiblePills.map((pill) => ({
                    type: 'div',
                    props: {
                      style: {
                        backgroundColor: '#F9F6EE',
                        color: '#0F3D2E',
                        padding: '7px 14px',
                        borderRadius: '999px',
                        fontSize: '15px',
                        fontWeight: 700,
                      },
                      children: pill,
                    },
                  })),
                },
              },
            ],
          },
        },

        // Stats Row
        {
          type: 'div',
          props: {
            style: {
              display: 'flex',
              justifyContent: 'space-between',
              gap: '18px',
            },
            children: statTiles,
          },
        },

        // Footer
        {
          type: 'div',
          props: {
            style: {
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              borderTop: '1px solid rgba(249, 246, 238, 0.2)',
              paddingTop: '14px',
              fontSize: '15px',
              color: '#D7E3DC',
            },
            children: [
              {
                type: 'div',
                props: {
                  children: 'Data: Cricsheet (CC-BY) · Wikidata (CC0) · Wikipedia (CC-BY-SA) · Official Boards',
                },
              },
              {
                type: 'div',
                props: {
                  style: { fontWeight: 700, color: '#C89B3C' },
                  children: siteHost,
                },
              },
            ],
          },
        },
      ],
    },
  };

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const svg = await satori(tree as any, {
    width: OG_WIDTH,
    height: OG_HEIGHT,
    fonts: [
      { name: 'DejaVuSans', data: fonts.sansRegular, weight: 400, style: 'normal' },
      { name: 'DejaVuSans', data: fonts.sansBold, weight: 700, style: 'normal' },
      { name: 'DejaVuSerif', data: fonts.serifBold, weight: 700, style: 'normal' },
    ],
  });

  const resvg = new Resvg(svg, {
    fitTo: { mode: 'width', value: OG_WIDTH },
  });
  return resvg.render().asPng();
}

export interface EntityOgCard {
  eyebrow: string;
  badge: string;
  subtitle: string;
  title: string;
  pills: string[];
  tiles: Array<{ label: string; value: string; accent?: string }>;
  siteHost?: string;
}

export async function renderEntityOgPng(card: EntityOgCard): Promise<Uint8Array> {
  const fonts = loadFonts();
  const titleSize = card.title.length > 34 ? 44 : card.title.length > 22 ? 54 : 64;
  const siteHost = card.siteHost ?? 'thelongroadcricket.com';

  const tree = {
    type: 'div',
    props: {
      style: {
        width: '1200px',
        height: '630px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        backgroundColor: '#0F3D2E',
        color: '#F9F6EE',
        padding: '44px 54px',
        borderTop: '12px solid #991B1B',
        borderBottom: '12px solid #C89B3C',
        fontFamily: 'DejaVuSans',
      },
      children: [
        {
          type: 'div',
          props: {
            style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' },
            children: [
              {
                type: 'div',
                props: {
                  style: { display: 'flex', alignItems: 'center', gap: '16px' },
                  children: [
                    {
                      type: 'div',
                      props: {
                        style: {
                          width: '50px',
                          height: '50px',
                          borderRadius: '8px',
                          backgroundColor: '#C89B3C',
                          color: '#0F3D2E',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          fontWeight: 700,
                          fontSize: '24px',
                        },
                        children: 'LR',
                      },
                    },
                    {
                      type: 'div',
                      props: {
                        style: { display: 'flex', flexDirection: 'column' },
                        children: [
                          {
                            type: 'div',
                            props: {
                              style: { fontSize: '22px', fontWeight: 700, letterSpacing: '0.04em', color: '#F9F6EE' },
                              children: 'THE LONG ROAD: CRICKET',
                            },
                          },
                          {
                            type: 'div',
                            props: {
                              style: { fontSize: '14px', color: '#C89B3C', letterSpacing: '0.08em' },
                              children: card.eyebrow.toUpperCase(),
                            },
                          },
                        ],
                      },
                    },
                  ],
                },
              },
              {
                type: 'div',
                props: {
                  style: {
                    backgroundColor: '#991B1B',
                    color: '#F9F6EE',
                    padding: '10px 18px',
                    borderRadius: '6px',
                    fontSize: '16px',
                    fontWeight: 700,
                    letterSpacing: '0.05em',
                  },
                  children: card.badge.toUpperCase(),
                },
              },
            ],
          },
        },
        {
          type: 'div',
          props: {
            style: { display: 'flex', flexDirection: 'column', gap: '14px' },
            children: [
              {
                type: 'div',
                props: {
                  style: { fontSize: '20px', fontWeight: 700, color: '#C89B3C', letterSpacing: '0.05em' },
                  children: card.subtitle.toUpperCase(),
                },
              },
              {
                type: 'div',
                props: {
                  style: {
                    fontSize: `${titleSize}px`,
                    fontFamily: 'DejaVuSerif',
                    fontWeight: 700,
                    lineHeight: 1.08,
                    color: '#F9F6EE',
                  },
                  children: card.title,
                },
              },
              {
                type: 'div',
                props: {
                  style: { display: 'flex', flexWrap: 'wrap', gap: '10px', marginTop: '4px' },
                  children: card.pills.slice(0, 5).map((pill) => ({
                    type: 'div',
                    props: {
                      style: {
                        backgroundColor: '#F9F6EE',
                        color: '#0F3D2E',
                        padding: '7px 14px',
                        borderRadius: '999px',
                        fontSize: '15px',
                        fontWeight: 700,
                      },
                      children: pill,
                    },
                  })),
                },
              },
            ],
          },
        },
        {
          type: 'div',
          props: {
            style: { display: 'flex', justifyContent: 'space-between', gap: '18px' },
            children: card.tiles.slice(0, 4).map((t) => buildStatTile(t.label, t.value, t.accent)),
          },
        },
        {
          type: 'div',
          props: {
            style: {
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              borderTop: '1px solid rgba(249, 246, 238, 0.2)',
              paddingTop: '14px',
              fontSize: '15px',
              color: '#D7E3DC',
            },
            children: [
              { type: 'div', props: { children: 'Data: Cricsheet (CC-BY) · Wikidata (CC0) · Wikipedia (CC-BY-SA) · Official Boards' } },
              { type: 'div', props: { style: { fontWeight: 700, color: '#C89B3C' }, children: siteHost } },
            ],
          },
        },
      ],
    },
  };

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const svg = await satori(tree as any, {
    width: OG_WIDTH,
    height: OG_HEIGHT,
    fonts: [
      { name: 'DejaVuSans', data: fonts.sansRegular, weight: 400, style: 'normal' },
      { name: 'DejaVuSans', data: fonts.sansBold, weight: 700, style: 'normal' },
      { name: 'DejaVuSerif', data: fonts.serifBold, weight: 700, style: 'normal' },
    ],
  });

  const resvg = new Resvg(svg, { fitTo: { mode: 'width', value: OG_WIDTH } });
  return resvg.render().asPng();
}

const COMPARE_PRIMARY_ARCHIVE_ORDER: readonly PlayerCareerArchiveRow['format'][] = [
  'test',
  'odi',
  'first_class',
  't20i',
  'list_a',
  'franchise_t20',
  'domestic_t20',
  't20_all',
];

function extractCompareSideStats(side: {
  player: PlayerRecord;
  summary: PlayerCareerSummary;
  careerArchive?: readonly PlayerCareerArchiveRow[];
}) {
  const archive = side.careerArchive ?? [];
  const isArchiveOnly = side.summary.totalMatches === 0 && archive.length > 0;
  const lastName = side.player.fullName.split(' ').slice(-1)[0];

  if (!isArchiveOnly) {
    return {
      isArchiveOnly: false,
      testMatches: side.summary.testMatches,
      whiteBallIntlMatches: side.summary.odiMatches + side.summary.t20iMatches,
      runs: side.summary.totalRuns,
      wickets: side.summary.totalWickets,
      pill: `${lastName}: ${side.summary.distinctT20Leagues} T20 Lgs`,
    };
  }

  const byFormat = new Map<PlayerCareerArchiveRow['format'], PlayerCareerArchiveRow>();
  for (const row of archive) {
    if (!byFormat.has(row.format)) {
      byFormat.set(row.format, row);
    }
  }
  const primary =
    COMPARE_PRIMARY_ARCHIVE_ORDER.map((fmt) => byFormat.get(fmt)).find(
      (r): r is PlayerCareerArchiveRow => r !== undefined,
    ) ?? archive[0];
  const testRow = byFormat.get('test');
  const odiRow = byFormat.get('odi');
  const t20iRow = byFormat.get('t20i');

  return {
    isArchiveOnly: true,
    testMatches: testRow?.matches ?? 0,
    whiteBallIntlMatches: (odiRow?.matches ?? 0) + (t20iRow?.matches ?? 0),
    runs: primary?.runs ?? 0,
    wickets: primary?.wickets ?? 0,
    pill: `${lastName}: ${formatFormatLabel(primary.format)} Archive ${primary.matches}M`,
  };
}

export async function renderCompareOgPng(
  left: {
    player: PlayerRecord;
    summary: PlayerCareerSummary;
    careerArchive?: readonly PlayerCareerArchiveRow[];
  },
  right: {
    player: PlayerRecord;
    summary: PlayerCareerSummary;
    careerArchive?: readonly PlayerCareerArchiveRow[];
  },
  siteHost = 'thelongroadcricket.com',
): Promise<Uint8Array> {
  const leftStats = extractCompareSideStats(left);
  const rightStats = extractCompareSideStats(right);
  const hasArchiveSide = leftStats.isArchiveOnly || rightStats.isArchiveOnly;

  return renderEntityOgPng({
    eyebrow: 'Multi-Format Head-to-Head Comparison',
    badge: hasArchiveSide ? 'PLAYER COMPARISON · ARCHIVE' : 'PLAYER COMPARISON',
    subtitle: `${left.player.nationality} vs ${right.player.nationality}`,
    title: `${left.player.fullName} vs ${right.player.fullName}`,
    pills: [
      leftStats.pill,
      rightStats.pill,
      `Tier ${left.summary.evidenceTier} vs Tier ${right.summary.evidenceTier}`,
    ],
    tiles: [
      { label: 'Test Matches', value: `${leftStats.testMatches} vs ${rightStats.testMatches}` },
      { label: 'ODI / T20I', value: `${leftStats.whiteBallIntlMatches} vs ${rightStats.whiteBallIntlMatches}` },
      {
        label: hasArchiveSide ? 'Runs (Primary / Ver.)' : 'Verified Runs',
        value: `${leftStats.runs.toLocaleString('en-US')} vs ${rightStats.runs.toLocaleString('en-US')}`,
      },
      {
        label: hasArchiveSide ? 'Wkts (Primary / Ver.)' : 'Verified Wickets',
        value: `${leftStats.wickets.toLocaleString('en-US')} vs ${rightStats.wickets.toLocaleString('en-US')}`,
      },
    ],
    siteHost,
  });
}

