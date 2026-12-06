import fs from 'node:fs';
import path from 'node:path';
import satori from 'satori';
import { Resvg } from '@resvg/resvg-js';
import type { PlayerCareerSummary, PlayerRecord } from './types';
import { formatRoleLabel } from './format';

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
): Promise<Uint8Array> {
  const fonts = loadFonts();

  const totalRuns =
    summary.testRuns + summary.odiRuns + summary.t20iRuns + summary.franchiseT20Runs;
  const totalWickets =
    summary.testWickets + summary.odiWickets + summary.t20iWickets + summary.franchiseT20Wickets;

  const formatPills: string[] = [];
  if (summary.testMatches > 0) formatPills.push(`TEST · ${summary.testMatches}`);
  if (summary.odiMatches > 0) formatPills.push(`ODI · ${summary.odiMatches}`);
  if (summary.t20iMatches > 0) formatPills.push(`T20I · ${summary.t20iMatches}`);
  if (summary.franchiseT20Matches > 0) {
    formatPills.push(
      summary.distinctT20Leagues > 1
        ? `T20 FRANCHISE · ${summary.distinctT20Leagues} LEAGUES`
        : `T20 FRANCHISE · ${summary.franchiseT20Matches}`,
    );
  }
  if (formatPills.length === 0) formatPills.push('PATHWAY PROFILE');

  const topBadge = summary.isAllFormat
    ? 'ALL-FORMAT INTERNATIONAL'
    : summary.distinctT20Leagues >= 5
      ? `${summary.distinctT20Leagues}-LEAGUE T20 GLOBETROTTER`
      : summary.isAssociateBreakthrough
        ? 'ASSOCIATE BREAKTHROUGH'
        : `${player.gender.toUpperCase()} · ${formatRoleLabel(player.role).toUpperCase()}`;

  const titleSize = player.fullName.length > 22 ? 54 : 68;

  const statTiles = [
    buildStatTile('Test / ODI / T20I', `${summary.testMatches} / ${summary.odiMatches} / ${summary.t20iMatches}`),
    buildStatTile('Franchise T20', `${summary.franchiseT20Matches} M`),
    buildStatTile('Verified Runs', totalRuns.toLocaleString('en-US')),
    buildStatTile('Verified Wickets', totalWickets.toLocaleString('en-US')),
  ];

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
                  children: `${player.nationality.toUpperCase()} · ${formatRoleLabel(player.role).toUpperCase()}${player.nationalTeamCodes.length ? ' · ' + player.nationalTeamCodes.join(' / ') : ''}`,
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
                  children: formatPills.map((pill) => ({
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
                  children: 'Data: Cricsheet (CC-BY) · Wikidata · Official Board Archives',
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
              { type: 'div', props: { children: 'Data: Cricsheet (CC-BY) · Wikidata · Official Board Archives' } },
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

export async function renderCompareOgPng(
  left: { player: PlayerRecord; summary: PlayerCareerSummary },
  right: { player: PlayerRecord; summary: PlayerCareerSummary },
  siteHost = 'thelongroadcricket.com',
): Promise<Uint8Array> {
  const leftRuns =
    left.summary.testRuns + left.summary.odiRuns + left.summary.t20iRuns + left.summary.franchiseT20Runs;
  const rightRuns =
    right.summary.testRuns + right.summary.odiRuns + right.summary.t20iRuns + right.summary.franchiseT20Runs;
  const leftWkts =
    left.summary.testWickets + left.summary.odiWickets + left.summary.t20iWickets + left.summary.franchiseT20Wickets;
  const rightWkts =
    right.summary.testWickets + right.summary.odiWickets + right.summary.t20iWickets + right.summary.franchiseT20Wickets;

  return renderEntityOgPng({
    eyebrow: 'Multi-Format Head-to-Head Comparison',
    badge: 'PLAYER COMPARISON',
    subtitle: `${left.player.nationality} vs ${right.player.nationality}`,
    title: `${left.player.fullName} vs ${right.player.fullName}`,
    pills: [
      `${left.player.fullName.split(' ').slice(-1)[0]}: ${left.summary.distinctT20Leagues} T20 Lgs`,
      `${right.player.fullName.split(' ').slice(-1)[0]}: ${right.summary.distinctT20Leagues} T20 Lgs`,
      `Tier ${left.summary.evidenceTier} vs Tier ${right.summary.evidenceTier}`,
    ],
    tiles: [
      { label: 'Test Matches', value: `${left.summary.testMatches} vs ${right.summary.testMatches}` },
      { label: 'ODI / T20I', value: `${left.summary.odiMatches + left.summary.t20iMatches} vs ${right.summary.odiMatches + right.summary.t20iMatches}` },
      { label: 'Verified Runs', value: `${leftRuns.toLocaleString('en-US')} vs ${rightRuns.toLocaleString('en-US')}` },
      { label: 'Verified Wickets', value: `${leftWkts.toLocaleString('en-US')} vs ${rightWkts.toLocaleString('en-US')}` },
    ],
    siteHost,
  });
}

