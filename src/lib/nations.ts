import { SEED_NATIONS } from './seed-catalog';
import type { NationRecord, NationStatus } from './types';

export const ICC_FULL_MEMBER_CODES_LIST = [
  'IND',
  'AUS',
  'ENG',
  'PAK',
  'NZ',
  'SA',
  'WI',
  'SL',
  'BAN',
  'AFG',
  'IRE',
  'ZIM',
] as const;

export const ICC_FULL_MEMBER_CODES: ReadonlySet<string> = new Set<string>(
  ICC_FULL_MEMBER_CODES_LIST,
);

export function isFullMemberCode(code: string): boolean {
  return ICC_FULL_MEMBER_CODES.has(code.trim().toUpperCase());
}

export function hasAssociateTeamCode(codes: readonly string[]): boolean {
  return codes.some((raw) => {
    const c = raw.trim().toUpperCase();
    return c.length >= 2 && c.length <= 4 && !ICC_FULL_MEMBER_CODES.has(c);
  });
}

export interface NationCodeMeta {
  name: string;
  region: string;
  status?: NationStatus;
  boardName?: string;
  testStatusYear?: number;
  summary?: string;
}

const SEED_BY_CODE = new Map<string, NationRecord>(
  SEED_NATIONS.map((n) => [n.code.toUpperCase(), n]),
);

/**
 * Canonical ICC member / territorial cricket team code metadata (12 Full Members + 100+ Associate / regional codes).
 * Prevents mislabeling codes such as SIN (Singapore), HKG (Hong Kong), BHR (Bahrain), MEX (Mexico), BAR (Barbados)
 * when a multi-national player has another primary nationality.
 */
export const NATION_CODE_META: Record<string, NationCodeMeta> = {
  // 12 ICC Full Members
  IND: { name: 'India', region: 'Asia', status: 'full_member', boardName: 'Board of Control for Cricket in India (BCCI)', testStatusYear: 1932 },
  AUS: { name: 'Australia', region: 'East Asia-Pacific', status: 'full_member', boardName: 'Cricket Australia (CA)', testStatusYear: 1877 },
  ENG: { name: 'England', region: 'Europe', status: 'full_member', boardName: 'England and Wales Cricket Board (ECB)', testStatusYear: 1877 },
  PAK: { name: 'Pakistan', region: 'Asia', status: 'full_member', boardName: 'Pakistan Cricket Board (PCB)', testStatusYear: 1952 },
  NZ: { name: 'New Zealand', region: 'East Asia-Pacific', status: 'full_member', boardName: 'New Zealand Cricket (NZC)', testStatusYear: 1930 },
  SA: { name: 'South Africa', region: 'Africa', status: 'full_member', boardName: 'Cricket South Africa (CSA)', testStatusYear: 1889 },
  WI: { name: 'West Indies', region: 'Americas', status: 'full_member', boardName: 'Cricket West Indies (CWI)', testStatusYear: 1928 },
  SL: { name: 'Sri Lanka', region: 'Asia', status: 'full_member', boardName: 'Sri Lanka Cricket (SLC)', testStatusYear: 1982 },
  BAN: { name: 'Bangladesh', region: 'Asia', status: 'full_member', boardName: 'Bangladesh Cricket Board (BCB)', testStatusYear: 2000 },
  AFG: { name: 'Afghanistan', region: 'Asia', status: 'full_member', boardName: 'Afghanistan Cricket Board (ACB)', testStatusYear: 2017 },
  IRE: { name: 'Ireland', region: 'Europe', status: 'full_member', boardName: 'Cricket Ireland', testStatusYear: 2017 },
  ZIM: { name: 'Zimbabwe', region: 'Africa', status: 'full_member', boardName: 'Zimbabwe Cricket (ZC)', testStatusYear: 1992 },

  // Associate Nations & Regional Codes (100+)
  ARG: { name: 'Argentina', region: 'Americas', boardName: 'Asociación de Cricket Argentino' },
  AUT: { name: 'Austria', region: 'Europe', boardName: 'Austrian Cricket Association' },
  BAH: { name: 'Bahamas', region: 'Americas', boardName: 'Bahamas Cricket Association' },
  BAR: { name: 'Barbados', region: 'Americas', boardName: 'Barbados Cricket Association' },
  BEL: { name: 'Belgium', region: 'Europe', boardName: 'Belgian Cricket Federation' },
  BER: { name: 'Bermuda', region: 'Americas', boardName: 'Bermuda Cricket Board' },
  BHR: { name: 'Bahrain', region: 'Asia', boardName: 'Bahrain Cricket Federation' },
  BHU: { name: 'Bhutan', region: 'Asia', boardName: 'Bhutan Cricket Council Board' },
  BLZ: { name: 'Belize', region: 'Americas', boardName: 'Belize National Cricket Association' },
  BOT: { name: 'Botswana', region: 'Africa', boardName: 'Botswana Cricket Association' },
  BRA: { name: 'Brazil', region: 'Americas', boardName: 'Confederação Brasileira de Cricket' },
  BUL: { name: 'Bulgaria', region: 'Europe', boardName: 'Bulgarian Cricket Federation' },
  CAM: { name: 'Cambodia', region: 'Asia', boardName: 'Cricket Association of Cambodia' },
  CAN: { name: 'Canada', region: 'Americas', boardName: 'Cricket Canada' },
  CAY: { name: 'Cayman Islands', region: 'Americas', boardName: 'Cayman Islands Cricket Association' },
  CHI: { name: 'Chile', region: 'Americas', boardName: 'Asociación Chilena de Cricket' },
  CHN: { name: 'China', region: 'Asia', boardName: 'Chinese Cricket Association' },
  CIV: { name: 'Ivory Coast', region: 'Africa', boardName: 'Fédération Ivoirienne de Cricket' },
  CMR: { name: 'Cameroon', region: 'Africa', boardName: 'Cameroon Cricket Federation' },
  COK: { name: 'Cook Islands', region: 'East Asia-Pacific', boardName: 'Cook Islands Cricket Association' },
  CRC: { name: 'Costa Rica', region: 'Americas', boardName: 'Costa Rica Cricket Federation' },
  CRO: { name: 'Croatia', region: 'Europe', boardName: 'Croatian Cricket Federation' },
  CYP: { name: 'Cyprus', region: 'Europe', boardName: 'Cyprus Cricket Association' },
  CZE: { name: 'Czech Republic', region: 'Europe', boardName: 'Czech Cricket Union' },
  DEN: { name: 'Denmark', region: 'Europe', boardName: 'Dansk Cricket Forbund' },
  ESP: { name: 'Spain', region: 'Europe', boardName: 'Cricket España' },
  EST: { name: 'Estonia', region: 'Europe', boardName: 'Estonian Cricket Association' },
  ESW: { name: 'Eswatini', region: 'Africa', boardName: 'Eswatini Cricket Association' },
  FIJ: { name: 'Fiji', region: 'East Asia-Pacific', boardName: 'Cricket Fiji' },
  FIN: { name: 'Finland', region: 'Europe', boardName: 'Cricket Finland' },
  FLK: { name: 'Falkland Islands', region: 'Americas', boardName: 'Falkland Islands Cricket Association' },
  FRA: { name: 'France', region: 'Europe', boardName: 'France Cricket' },
  GAM: { name: 'Gambia', region: 'Africa', boardName: 'Gambia Cricket Association' },
  GER: { name: 'Germany', region: 'Europe', boardName: 'Deutscher Cricket Bund' },
  GHA: { name: 'Ghana', region: 'Africa', boardName: 'Ghana Cricket Association' },
  GIB: { name: 'Gibraltar', region: 'Europe', boardName: 'Gibraltar Cricket Board' },
  GRE: { name: 'Greece', region: 'Europe', boardName: 'Hellenic Cricket Federation' },
  GUE: { name: 'Guernsey', region: 'Europe', boardName: 'Guernsey Cricket Board' },
  HKG: { name: 'Hong Kong', region: 'Asia', boardName: 'Cricket Hong Kong, China' },
  HUN: { name: 'Hungary', region: 'Europe', boardName: 'Hungarian Cricket Association' },
  IDN: { name: 'Indonesia', region: 'East Asia-Pacific', boardName: 'Persatuan Cricket Indonesia' },
  IOM: { name: 'Isle of Man', region: 'Europe', boardName: 'Isle of Man Cricket Association' },
  IRN: { name: 'Iran', region: 'Asia', boardName: 'Iran Cricket Association' },
  ISR: { name: 'Israel', region: 'Europe', boardName: 'Israel Cricket Association' },
  ITA: { name: 'Italy', region: 'Europe', boardName: 'Federazione Cricket Italiana' },
  JER: { name: 'Jersey', region: 'Europe', boardName: 'Jersey Cricket Board' },
  JPN: { name: 'Japan', region: 'East Asia-Pacific', boardName: 'Japan Cricket Association' },
  KEN: { name: 'Kenya', region: 'Africa', boardName: 'Cricket Kenya' },
  KOR: { name: 'South Korea', region: 'East Asia-Pacific', boardName: 'Korea Cricket Association' },
  KSA: { name: 'Saudi Arabia', region: 'Asia', boardName: 'Saudi Arabian Cricket Federation' },
  KUW: { name: 'Kuwait', region: 'Asia', boardName: 'Kuwait Cricket' },
  LES: { name: 'Lesotho', region: 'Africa', boardName: 'Lesotho Cricket Association' },
  LUX: { name: 'Luxembourg', region: 'Europe', boardName: 'Luxembourg Cricket Federation' },
  MAL: { name: 'Malaysia', region: 'Asia', boardName: 'Malaysian Cricket Association' },
  MAW: { name: 'Malawi', region: 'Africa', boardName: 'Cricket Malawi' },
  MDV: { name: 'Maldives', region: 'Asia', boardName: 'Cricket Board of Maldives' },
  MEX: { name: 'Mexico', region: 'Americas', boardName: 'Mexico Cricket Association' },
  MGL: { name: 'Mongolia', region: 'Asia', boardName: 'Mongolia Cricket Association' },
  MLI: { name: 'Mali', region: 'Africa', boardName: 'Fédération Malienne de Cricket' },
  MLT: { name: 'Malta', region: 'Europe', boardName: 'Malta Cricket Association' },
  MOZ: { name: 'Mozambique', region: 'Africa', boardName: 'Mozambican Cricket Association' },
  MYA: { name: 'Myanmar', region: 'Asia', boardName: 'Myanmar Cricket Federation' },
  NAM: { name: 'Namibia', region: 'Africa', boardName: 'Cricket Namibia' },
  NED: { name: 'Netherlands', region: 'Europe', boardName: 'Koninklijke Nederlandse Cricket Bond (KNCB)' },
  NEP: { name: 'Nepal', region: 'Asia', boardName: 'Cricket Association of Nepal (CAN)' },
  NGA: { name: 'Nigeria', region: 'Africa', boardName: 'Nigeria Cricket Federation' },
  NOR: { name: 'Norway', region: 'Europe', boardName: 'Norges Cricketforbund' },
  OMA: { name: 'Oman', region: 'Asia', boardName: 'Oman Cricket' },
  PAN: { name: 'Panama', region: 'Americas', boardName: 'Panama Cricket Association' },
  PER: { name: 'Peru', region: 'Americas', boardName: 'Cricket Perú' },
  PHI: { name: 'Philippines', region: 'East Asia-Pacific', boardName: 'Philippine Cricket Association' },
  PNG: { name: 'Papua New Guinea', region: 'East Asia-Pacific', boardName: 'Cricket PNG' },
  POR: { name: 'Portugal', region: 'Europe', boardName: 'Federação Portuguesa de Cricket' },
  QAT: { name: 'Qatar', region: 'Asia', boardName: 'Qatar Cricket Association' },
  ROU: { name: 'Romania', region: 'Europe', boardName: 'Cricket Romania' },
  RWA: { name: 'Rwanda', region: 'Africa', boardName: 'Rwanda Cricket Association' },
  SAM: { name: 'Samoa', region: 'East Asia-Pacific', boardName: 'Samoa International Cricket Association' },
  SCO: { name: 'Scotland', region: 'Europe', boardName: 'Cricket Scotland' },
  SEY: { name: 'Seychelles', region: 'Africa', boardName: 'Seychelles Cricket Association' },
  SHN: { name: 'Saint Helena', region: 'Africa', boardName: 'St Helena Cricket Association' },
  SIN: { name: 'Singapore', region: 'Asia', boardName: 'Singapore Cricket Association' },
  SLE: { name: 'Sierra Leone', region: 'Africa', boardName: 'Sierra Leone Cricket Association' },
  SRB: { name: 'Serbia', region: 'Europe', boardName: 'Serbian Cricket Federation' },
  SUI: { name: 'Switzerland', region: 'Europe', boardName: 'Cricket Switzerland' },
  SUR: { name: 'Suriname', region: 'Americas', boardName: 'Surinaamse Cricket Bond' },
  SVN: { name: 'Slovenia', region: 'Europe', boardName: 'Slovenian Cricket Association' },
  SWE: { name: 'Sweden', region: 'Europe', boardName: 'Swedish Cricket Federation' },
  TAN: { name: 'Tanzania', region: 'Africa', boardName: 'Tanzania Cricket Association' },
  TCA: { name: 'Turks and Caicos Islands', region: 'Americas', boardName: 'Turks and Caicos Cricket Association' },
  THA: { name: 'Thailand', region: 'Asia', boardName: 'Cricket Association of Thailand' },
  TIM: { name: 'Timor-Leste', region: 'East Asia-Pacific', boardName: 'Cricket Timor-Leste' },
  TJK: { name: 'Tajikistan', region: 'Asia', boardName: 'Tajikistan Cricket Federation' },
  TUR: { name: 'Turkey', region: 'Europe', boardName: 'Turkish Cricket Board' },
  UAE: { name: 'United Arab Emirates', region: 'Asia', boardName: 'Emirates Cricket Board (ECB)' },
  UGA: { name: 'Uganda', region: 'Africa', boardName: 'Uganda Cricket Association' },
  USA: { name: 'United States', region: 'Americas', boardName: 'USA Cricket' },
  UZB: { name: 'Uzbekistan', region: 'Asia', boardName: 'Cricket Federation of Uzbekistan' },
  VAN: { name: 'Vanuatu', region: 'East Asia-Pacific', boardName: 'Vanuatu Cricket Association' },
  ZAM: { name: 'Zambia', region: 'Africa', boardName: 'Zambia Cricket Union' },
};

export function resolveNationMeta(code: string, fallbackName?: string): NationRecord {
  const upper = code.trim().toUpperCase();
  const seed = SEED_BY_CODE.get(upper);
  const meta = NATION_CODE_META[upper];
  const status: NationStatus = isFullMemberCode(upper) ? 'full_member' : 'associate';
  const name =
    meta?.name ??
    seed?.name ??
    (fallbackName && fallbackName.trim() && fallbackName !== 'Unknown' ? fallbackName.trim() : upper);
  const region = meta?.region ?? seed?.region ?? 'Global ICC';
  const boardName = seed?.boardName ?? meta?.boardName ?? `${name} Cricket Board`;
  const testStatusYear = seed?.testStatusYear ?? meta?.testStatusYear;
  const summary =
    seed?.summary ??
    meta?.summary ??
    (status === 'full_member'
      ? `${name} (${upper}) — ICC Full Member tracked across Men’s and Women’s Test, ODI, T20I, and domestic pathways.`
      : `${name} (${upper}) — ICC Associate Nation tracked across international T20I/ODI and global franchise pathways.`);

  return {
    code: upper,
    name,
    status,
    region,
    boardName,
    testStatusYear,
    summary,
  };
}
