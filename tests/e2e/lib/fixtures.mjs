import { getJson } from './http.mjs';

function deepFreeze(obj) {
  if (obj === null || typeof obj !== 'object') return obj;
  Object.freeze(obj);
  for (const key of Object.keys(obj)) {
    deepFreeze(obj[key]);
  }
  return obj;
}

export const STUB_PLAYER = deepFreeze({
  slug: 'unverified-stub-cricketer',
  fullName: 'Unverified Stub Cricketer',
  evidenceTier: 'D',
});

export const ALL_SEVEN_FORMATS = deepFreeze([
  'test',
  'odi',
  't20i',
  'first_class',
  'list_a',
  'franchise_t20',
  'domestic_t20',
]);

export const FOUR_COVERAGE_STATUSES = deepFreeze([
  'full_stats',
  'matchday_sheets',
  'roster_only',
  'planned',
]);

export const ICC_FULL_MEMBERS = deepFreeze([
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
]);

export const CANONICAL_BATTING_HANDS = deepFreeze([
  'Right-hand bat',
  'Left-hand bat',
]);

export const CANONICAL_BOWLING_STYLES = deepFreeze([
  'Right-arm fast',
  'Right-arm fast-medium',
  'Right-arm medium-fast',
  'Right-arm medium',
  'Left-arm fast',
  'Left-arm fast-medium',
  'Left-arm medium',
  'Right-arm offbreak',
  'Legbreak',
  'Legbreak googly',
  'Slow left-arm orthodox',
  'Left-arm wrist-spin',
]);

export const FLAGSHIP_PLAYERS = deepFreeze({
  men: [
    { slug: 'virat-kohli', name: 'Virat Kohli', cricsheet: 'ba607b88', cricinfo: '253802', nation: 'India', gender: 'men' },
    { slug: 'rohit-sharma', name: 'Rohit Sharma', cricsheet: '740742ef', cricinfo: '34102', nation: 'India', gender: 'men' },
    { slug: 'jasprit-bumrah', name: 'Jasprit Bumrah', cricsheet: '462411b3', cricinfo: '625383', nation: 'India', gender: 'men' },
    { slug: 'pat-cummins', name: 'Pat Cummins', cricsheet: 'ded9240e', cricinfo: '489889', nation: 'Australia', gender: 'men' },
    { slug: 'steve-smith', name: 'Steve Smith', cricsheet: '30a45b23', cricinfo: '267192', nation: 'Australia', gender: 'men' },
    { slug: 'joe-root', name: 'Joe Root', cricsheet: 'a343262c', cricinfo: '303669', nation: 'England', gender: 'men' },
    { slug: 'ben-stokes', name: 'Ben Stokes', cricsheet: 'e087956b', cricinfo: '311158', nation: 'England', gender: 'men' },
    { slug: 'kane-williamson', name: 'Kane Williamson', cricsheet: 'd027ba9f', cricinfo: '277906', nation: 'New Zealand', gender: 'men' },
    { slug: 'babar-azam', name: 'Babar Azam', cricsheet: '8a75e999', cricinfo: '348144', nation: 'Pakistan', gender: 'men' },
    { slug: 'rashid-khan', name: 'Rashid Khan', cricsheet: '5f547c8b', cricinfo: '793463', nation: 'Afghanistan', gender: 'men' },
    { slug: 'shakib-al-hasan', name: 'Shakib Al Hasan', cricsheet: '7dc35884', cricinfo: '56143', nation: 'Bangladesh', gender: 'men' },
    { slug: 'kagiso-rabada', name: 'Kagiso Rabada', cricsheet: 'e62dd25d', cricinfo: '550215', nation: 'South Africa', gender: 'men' },
    { slug: 'shaheen-shah-afridi', name: 'Shaheen Shah Afridi', cricsheet: '45a7e761', cricinfo: '1072470', nation: 'Pakistan', gender: 'men' },
    { slug: 'shubman-gill', name: 'Shubman Gill', cricsheet: 'b4b99816', cricinfo: '1070173', nation: 'India', gender: 'men' },
    { slug: 'andre-russell', name: 'Andre Russell', cricsheet: 'bbd41817', cricinfo: '276298', nation: 'West Indies', gender: 'men' },
    { slug: 'nicholas-pooran', name: 'Nicholas Pooran', cricsheet: '3241e3fd', cricinfo: '604302', nation: 'West Indies', gender: 'men' },
    { slug: 'sunil-narine', name: 'Sunil Narine', cricsheet: '9d430b40', cricinfo: '230558', nation: 'West Indies', gender: 'men' },
    { slug: 'tim-david', name: 'Tim David', cricsheet: 'f1f99156', cricinfo: '892749', nation: 'Australia', gender: 'men' },
    { slug: 'eoin-morgan', name: 'Eoin Morgan', cricsheet: 'd2a6c0e6', cricinfo: '24598', nation: 'England', gender: 'men' },
    { slug: 'roelof-van-der-merwe', name: 'Roelof van der Merwe', cricsheet: '05c2ca46', cricinfo: '47850', nation: 'Netherlands', gender: 'men' },
  ],
  women: [
    { slug: 'ellyse-perry', name: 'Ellyse Perry', cricsheet: 'be150fc8', cricinfo: '275487', nation: 'Australia', gender: 'women' },
    { slug: 'smriti-mandhana', name: 'Smriti Mandhana', cricsheet: '5d2eda89', cricinfo: '597806', nation: 'India', gender: 'women' },
    { slug: 'meg-lanning', name: 'Meg Lanning', cricsheet: '27e003ce', cricinfo: '329336', nation: 'Australia', gender: 'women' },
    { slug: 'harmanpreet-kaur', name: 'Harmanpreet Kaur', cricsheet: '53cd8da6', cricinfo: '372317', nation: 'India', gender: 'women' },
    { slug: 'nat-sciver-brunt', name: 'Nat Sciver-Brunt', cricsheet: 'f3a18a0c', cricinfo: '515905', nation: 'England', gender: 'women' },
    { slug: 'sophie-ecclestone', name: 'Sophie Ecclestone', cricsheet: 'cdb82f1c', cricinfo: '878039', nation: 'England', gender: 'women' },
    { slug: 'marizanne-kapp', name: 'Marizanne Kapp', cricsheet: '63e3b6b3', cricinfo: '351836', nation: 'South Africa', gender: 'women' },
    { slug: 'sophie-devine', name: 'Sophie Devine', cricsheet: 'de69af96', cricinfo: '231740', nation: 'New Zealand', gender: 'women' },
    { slug: 'hayley-matthews', name: 'Hayley Matthews', cricsheet: 'd32cf49a', cricinfo: '474308', nation: 'West Indies', gender: 'women' },
  ],
});

export const COLLISION_TARGETS = deepFreeze([
  {
    slug: 'yashasvi-jaiswal',
    wrongHex: '30a45b23',
    realHex: '6c19c6e5',
    realCricinfo: '1151278',
    wrongCricinfo: '267192',
    baselineSplitSlug: 'ybk-jaiswal-6c19c6e5',
    expectedNation: 'India',
    expectedGender: 'men',
    forbiddenTeamCode: 'AUS',
    maxTestMatches: 80,
  },
  {
    slug: 'glenn-maxwell',
    wrongHex: 'a089f93f',
    realHex: 'b681e71e',
    realCricinfo: '325026',
    wrongCricinfo: '389666',
    baselineSplitSlug: 'gj-maxwell-b681e71e',
    expectedNation: 'Australia',
    expectedGender: 'men',
    forbiddenTeamCode: 'PAK',
    maxTestMatches: 20,
  },
  {
    slug: 'meg-lanning',
    wrongHex: '5b8c830e',
    realHex: '27e003ce',
    realCricinfo: '329336',
    wrongCricinfo: '471342',
    baselineSplitSlug: 'mm-lanning-27e003ce',
    expectedNation: 'Australia',
    expectedGender: 'women',
    forbiddenTeamCode: 'IND',
    maxTestMatches: 20,
  },
]);

export const DOUBLE_COUNT_TARGETS = deepFreeze([
  { slug: 'virat-kohli', cricsheet: 'ba607b88', test: [100, 150], odi: [250, 340], t20i: [100, 160] },
  { slug: 'rohit-sharma', cricsheet: '740742ef', test: [50, 100], odi: [220, 320], t20i: [130, 190] },
  { slug: 'jasprit-bumrah', cricsheet: '462411b3', test: [30, 80], odi: [70, 140], t20i: [55, 120] },
  { slug: 'pat-cummins', cricsheet: 'ded9240e', test: [50, 100], odi: [70, 140], t20i: [30, 90] },
  { slug: 'joe-root', cricsheet: 'a343262c', test: [125, 200], odi: [150, 230], t20i: [20, 60] },
  { slug: 'kane-williamson', cricsheet: 'd027ba9f', test: [85, 140], odi: [145, 220], t20i: [70, 130] },
  { slug: 'babar-azam', cricsheet: '8a75e999', test: [45, 100], odi: [100, 180], t20i: [100, 170] },
  { slug: 'rashid-khan', cricsheet: '5f547c8b', test: [0, 30], odi: [0, 160], t20i: [0, 150], franchiseT20: [200, 550] },
]);

export const SPLIT_FLAGSHIP_PLAYERS = deepFreeze([
  { cleanSlug: 'steve-smith', realHex: '30a45b23', realCricinfo: '267192', fakeSeedHex: '30a45b24', baselineSplitSlug: null },
  { cleanSlug: 'shubman-gill', realHex: 'b4b99816', realCricinfo: '1070173', fakeSeedHex: 'a54e8a6b', baselineSplitSlug: 'shubman-gill-b4b99816' },
  { cleanSlug: 'ben-stokes', realHex: 'e087956b', realCricinfo: '311158', fakeSeedHex: 'a0c1e6d2', baselineSplitSlug: 'ba-stokes-e087956b' },
  { cleanSlug: 'harry-brook', realHex: '4ae1755b', realCricinfo: '911707', fakeSeedHex: '0b38472e', baselineSplitSlug: 'hc-brook-4ae1755b' },
  { cleanSlug: 'kagiso-rabada', realHex: 'e62dd25d', realCricinfo: '550215', fakeSeedHex: 'f90790b3', baselineSplitSlug: 'k-rabada-e62dd25d' },
  { cleanSlug: 'rachin-ravindra', realHex: 'ba5e1069', realCricinfo: '959767', fakeSeedHex: 'a030f82e', baselineSplitSlug: 'r-ravindra-ba5e1069' },
  { cleanSlug: 'shaheen-shah-afridi', realHex: '45a7e761', realCricinfo: '1072470', fakeSeedHex: '3112640c', baselineSplitSlug: 'shaheen-shah-afridi-45a7e761' },
  { cleanSlug: 'shakib-al-hasan', realHex: '7dc35884', realCricinfo: '56143', fakeSeedHex: 'a0a24b3f', baselineSplitSlug: 'shakib-al-hasan-7dc35884' },
  { cleanSlug: 'ellyse-perry', realHex: 'be150fc8', realCricinfo: '275487', fakeSeedHex: 'a0c1e991', baselineSplitSlug: 'ea-perry-be150fc8' },
  { cleanSlug: 'smriti-mandhana', realHex: '5d2eda89', realCricinfo: '597806', fakeSeedHex: 'a54e8a91', baselineSplitSlug: 's-mandhana-5d2eda89' },
  { cleanSlug: 'harmanpreet-kaur', realHex: '53cd8da6', realCricinfo: '372317', fakeSeedHex: '3f1c7e4a', baselineSplitSlug: 'h-kaur-53cd8da6' },
  { cleanSlug: 'nat-sciver-brunt', realHex: 'f3a18a0c', realCricinfo: '515905', fakeSeedHex: 'a89993c4', baselineSplitSlug: 'nr-sciver-f3a18a0c' },
  { cleanSlug: 'sophie-ecclestone', realHex: 'cdb82f1c', realCricinfo: '878039', fakeSeedHex: '7d5e03a1', baselineSplitSlug: 's-ecclestone-cdb82f1c' },
  { cleanSlug: 'marizanne-kapp', realHex: '63e3b6b3', realCricinfo: '351836', fakeSeedHex: 'a909c03b', baselineSplitSlug: 'm-kapp-63e3b6b3' },
  { cleanSlug: 'sophie-devine', realHex: 'de69af96', realCricinfo: '231740', fakeSeedHex: 'a030f821', baselineSplitSlug: 'sfm-devine-de69af96', wrongSeedCricinfo: '228349' },
  { cleanSlug: 'hayley-matthews', realHex: 'd32cf49a', realCricinfo: '474308', fakeSeedHex: 'a030f855', baselineSplitSlug: 'hk-matthews-d32cf49a', wrongSeedCricinfo: '568001' },
  { cleanSlug: 'nicholas-pooran', realHex: '3241e3fd', realCricinfo: '604302', fakeSeedHex: 'a0a24b99', baselineSplitSlug: 'n-pooran-3241e3fd' },
  { cleanSlug: 'andre-russell', realHex: 'bbd41817', realCricinfo: '276298', fakeSeedHex: 'd3868e4c', baselineSplitSlug: 'ad-russell-bbd41817' },
  { cleanSlug: 'sunil-narine', realHex: '9d430b40', realCricinfo: '230558', fakeSeedHex: 'a0a24b11', baselineSplitSlug: 'sp-narine-9d430b40' },
  { cleanSlug: 'sandeep-lamichhane', realHex: 'b410bd3d', realCricinfo: '960361', fakeSeedHex: 'a089f112', baselineSplitSlug: 's-lamichhane-b410bd3d' },
  { cleanSlug: 'saurabh-netravalkar', realHex: 'c8a3f688', realCricinfo: '398513', fakeSeedHex: 'c391a82e', baselineSplitSlug: 'sn-netravalkar-c8a3f688' },
  { cleanSlug: 'ali-khan', realHex: 'b0eaaac6', realCricinfo: '927119', fakeSeedHex: '8812d9e4', baselineSplitSlug: 'ali-khan-b0eaaac6', wrongSeedCricinfo: '1049495' },
  { cleanSlug: 'tim-david', realHex: 'f1f99156', realCricinfo: '892749', fakeSeedHex: 'a0a24c71', baselineSplitSlug: 'th-david-f1f99156' },
  { cleanSlug: 'devon-conway', realHex: 'df5a6881', realCricinfo: '379140', fakeSeedHex: 'a030f89a', baselineSplitSlug: 'dp-conway-df5a6881' },
  { cleanSlug: 'eoin-morgan', realHex: 'd2a6c0e6', realCricinfo: '24598', fakeSeedHex: 'a0a24d01', baselineSplitSlug: 'ejg-morgan-d2a6c0e6' },
  { cleanSlug: 'jofra-archer', realHex: '5574750c', realCricinfo: '669855', fakeSeedHex: '4c201e33', baselineSplitSlug: 'jc-archer-5574750c' },
  { cleanSlug: 'roelof-van-der-merwe', realHex: '05c2ca46', realCricinfo: '47850', fakeSeedHex: '5a33b721', baselineSplitSlug: 're-van-der-merwe-05c2ca46' },
  { cleanSlug: 'gerhard-erasmus', realHex: '95a5e066', realCricinfo: '519070', fakeSeedHex: '6b11e4a0', baselineSplitSlug: 'mg-erasmus-95a5e066' },
  { cleanSlug: 'dipendra-singh-airee', realHex: '1747ea18', realCricinfo: '794707', fakeSeedHex: 'a030f991', baselineSplitSlug: 'ds-airee-1747ea18', wrongSeedCricinfo: '1014215' },
  { cleanSlug: 'paul-stirling', realHex: 'cf494ffe', realCricinfo: '303427', fakeSeedHex: 'a0c1e777', baselineSplitSlug: 'pr-stirling-cf494ffe' },
]);

export const HOMONYM_CLUSTERS = deepFreeze([
  { normalizedName: 'imran khan', query: 'Imran Khan', minCount: 6 },
  { normalizedName: 'muhammad irfan', query: 'Muhammad Irfan', minCount: 6 },
  { normalizedName: 'rashid khan', query: 'Rashid Khan', minCount: 5 },
  { normalizedName: 'rohit sharma', query: 'Rohit Sharma', minCount: 4 },
  { normalizedName: 'amit mishra', query: 'Amit Mishra', minCount: 3 },
  { normalizedName: 'wasim akram', query: 'Wasim Akram', minCount: 2 },
]);

export const MULTI_QID_COLLISION = deepFreeze({
  name: 'Abdul Malik',
  slug: 'abdul-malik-b3218c80',
  cricinfoKey: '1059030',
  cricsheet: 'b3218c80',
});

export const ASSOCIATE_FIXTURES = deepFreeze({
  men: [
    { name: 'Sandeep Lamichhane', slug: 'sandeep-lamichhane', cricsheet: 'b410bd3d', nationCode: 'NEP' },
    { name: 'Dipendra Singh Airee', slug: 'dipendra-singh-airee', cricsheet: '1747ea18', nationCode: 'NEP' },
    { name: 'Saurabh Netravalkar', slug: 'saurabh-netravalkar', cricsheet: 'c8a3f688', nationCode: 'USA' },
    { name: 'Ali Khan', slug: 'ali-khan', cricsheet: 'b0eaaac6', nationCode: 'USA' },
    { name: 'Gerhard Erasmus', slug: 'gerhard-erasmus', cricsheet: '95a5e066', nationCode: 'NAM' },
    { name: 'Max O\'Dowd', baselineSlug: 'mp-o-dowd-b699df47', cricsheet: 'b699df47', nationCode: 'NED' },
    { name: 'Richie Berrington', baselineSlug: 'rd-berrington-e21bc7f3', cricsheet: 'e21bc7f3', nationCode: 'SCO' },
    { name: 'Waseem Muhammad', baselineSlug: 'waseem-muhammad-6f02fe2a', cricsheet: '6f02fe2a', nationCode: 'UAE' },
    { name: 'Jatinder Singh', baselineSlug: 'jatinder-singh-b80dd12c', cricsheet: 'b80dd12c', nationCode: 'OMA' },
    { name: 'Assad Vala', baselineSlug: 'a-vala-72e60730', cricsheet: '72e60730', nationCode: 'PNG' },
    { name: 'Riazat Ali Shah', baselineSlug: 'riazat-ali-shah-269cc4ff', cricsheet: '269cc4ff', nationCode: 'UGA' },
  ],
  women: [
    { name: 'Sarah Bryce', baselineSlug: 'sj-bryce-2ca65aee', cricsheet: '2ca65aee', nationCode: 'SCO' },
    { name: 'Chanida Sutthiruang', baselineSlug: 'c-sutthiruang-f6ddfe08', cricsheet: 'f6ddfe08', nationCode: 'THA' },
    { name: 'Rubina Chhetri', baselineSlug: 'rc-belbashi-dfdaca74', cricsheet: 'dfdaca74', nationCode: 'NEP' },
    { name: 'Babette de Leede', baselineSlug: 'b-de-leede-b3020075', cricsheet: 'b3020075', nationCode: 'NED' },
    { name: 'Tara Norris', baselineSlug: 'tg-norris-8ae7bb3e', cricsheet: '8ae7bb3e', nationCode: 'USA' },
    { name: 'Esha Oza', baselineSlug: 'er-oza-fdc6b34d', cricsheet: 'fdc6b34d', nationCode: 'UAE' },
    { name: 'Kayleen Green', baselineSlug: 'ka-green-fa9fdefa', cricsheet: 'fa9fdefa', nationCode: 'NAM' },
    { name: 'Rita Musamali', baselineSlug: 'r-musamali-017cadb2', cricsheet: '017cadb2', nationCode: 'UGA' },
  ],
});

export const DOMESTIC_ONLY_FIXTURES = deepFreeze([
  { name: 'Sam Northeast', baselineSlug: 'sa-northeast-7e4c8ba3', cricsheet: '7e4c8ba3' },
  { name: 'Ben Brown', baselineSlug: 'bc-brown-8af86756', cricsheet: '8af86756' },
  { name: 'Jamie Porter', baselineSlug: 'ja-porter-5b6d248a', cricsheet: '5b6d248a' },
  { name: 'Chris Rushworth', baselineSlug: 'c-rushworth-e737a5fe', cricsheet: 'e737a5fe' },
  { name: 'Gareth Roderick', baselineSlug: 'gh-roderick-7081848a', cricsheet: '7081848a' },
]);

export const HISTORICAL_LEGENDS = deepFreeze({
  bradman: {
    name: 'Don Bradman',
    cricsheet: '73d630e7',
    cricinfo: '4188',
    nation: 'Australia',
    testMatches: 52,
    testRuns: 6996,
    testAvg: 99.94,
    testHundreds: 29,
  },
  tendulkar: {
    name: 'Sachin Tendulkar',
    cricsheet: 'd2c2b2d5',
    cricinfo: '35320',
    wikidata: 'Q9488',
    nation: 'India',
    testMatches: 200,
    testRuns: 15921,
    testHundreds: 51,
    odiMatches: 463,
    odiRuns: 18426,
    odiHundreds: 49,
    testCapNumber: 187,
  },
  warne: {
    name: 'Shane Warne',
    cricsheet: 'bb18be76',
    cricinfo: '8166',
    wikidata: 'Q555240',
    nation: 'Australia',
    testMatches: 145,
    testWickets: 708,
  },
  akram: {
    name: 'Wasim Akram',
    cricsheet: '126e56a1',
    cricinfo: '43547',
    wikidata: 'Q982801',
    nation: 'Pakistan',
    testMatches: 104,
    testWickets: 414,
  },
  lara: {
    name: 'Brian Lara',
    cricsheet: 'd5403021',
    cricinfo: '52337',
    wikidata: 'Q202877',
    nation: 'West Indies',
    testMatches: 131,
    testRuns: 11953,
  },
  muralitharan: {
    name: 'Muttiah Muralitharan',
    cricsheet: '4ba44e19',
    cricinfo: '49636',
    wikidata: 'Q379709',
    nation: 'Sri Lanka',
    testMatches: 133,
    testWickets: 800,
  },
  kapilDev: {
    name: 'Kapil Dev',
    cricsheet: '43ba7dcf',
    cricinfo: '30028',
    nation: 'India',
  },
  preCricsheet: [
    { name: 'Viv Richards', wikidata: 'Q738016', cricinfo: '52812' },
    { name: 'Garfield Sobers', wikidata: 'Q981485', cricinfo: '52946' },
    { name: 'Sunil Gavaskar', wikidata: 'Q558182', cricinfo: '28794' },
  ],
  women: {
    belindaClark: { name: 'Belinda Clark', cricsheet: '124b57a7', odiMatchesRange: [110, 125], minOdiRuns: 4500 },
    mithaliRaj: { name: 'Mithali Raj', cricsheet: 'ec2269dc', odiMatchesRange: [225, 235], minOdiRuns: 7500 },
  },
});

export const DIACRITIC_CITIES = deepFreeze({
  nfkd: [
    { city: 'Whangārei', slug: 'whangarei' },
    { city: 'Yaoundé', slug: 'yaounde' },
    { city: 'Baḷangoḍa', slug: 'balangoda' },
    { city: 'Adrogué', slug: 'adrogue' },
    { city: 'Hāwera', slug: 'hawera' },
    { city: 'Te Kūiti', slug: 'te-kuiti' },
    { city: 'Jōtō-ku', slug: 'joto-ku' },
  ],
  edgeCases: [
    'Brøndby Municipality',
    'Rødovre',
    'City of Kalgoorlie–Boulder',
    'Tunapuna–Piarco',
  ],
});

export const MULTI_COMP_TEAMS = deepFreeze([
  {
    teamSlug: 'england',
    season: '2023',
    compA: 'icc-world-test-championship',
    compB: 'womens-odi-international',
  },
  {
    teamSlug: 'yorkshire',
    season: '2025',
    compA: 'county-championship',
    compB: 'vitality-t20-blast',
  },
  {
    teamSlug: 'somerset',
    season: '2025',
    compA: 'county-championship',
    compB: 'vitality-t20-blast',
  },
  {
    teamSlug: 'india',
    season: '2023/24',
    compA: 'icc-world-test-championship',
    compB: 'icc-odi-international',
  },
]);

export const EXTREME_STAT_PLAYERS = deepFreeze({
  zeroWickets: [
    { name: 'Kumar Sangakkara', baselineSlug: 'kc-sangakkara-6b71e6cf', cricsheet: '6b71e6cf' },
    { name: 'Beth Mooney', baselineSlug: 'bl-mooney-52d1dbc8', cricsheet: '52d1dbc8' },
    { name: 'Jos Buttler', baselineSlug: 'jc-buttler-99b75528', cricsheet: '99b75528' },
  ],
  zeroRuns: [
    { name: 'Ihsanullah', baselineSlug: 'ihsanullah-c290033d', cricsheet: 'c290033d' },
    { name: 'Z Abrahams', baselineSlug: 'z-abrahams-7eb7d5d4', cricsheet: '7eb7d5d4' },
  ],
  allNotOut: [
    {
      name: 'Farhaan Behardien',
      baselineSlug: 'f-behardien-dce2019b',
      cricsheet: 'dce2019b',
      seasonLabel: '2017/18',
      format: 'domestic_t20',
      competitionSlug: 'csa-t20-challenge',
    },
    {
      name: 'Ryan ten Doeschate',
      baselineSlug: 'rn-ten-doeschate-4ec07775',
      cricsheet: '4ec07775',
      seasonLabel: '2006/07',
      format: 'first_class',
      competitionSlug: 'icc-intercontinental-cup',
    },
    {
      name: 'Tahlia McGrath',
      baselineSlug: 'tm-mcgrath-ca5acfa4',
      cricsheet: 'ca5acfa4',
      seasonLabel: '2021/22',
      format: 't20i',
      competitionSlug: 'womens-t20-international',
    },
  ],
  hundredFiveBall: [
    { name: 'Tymal Mills', baselineSlug: 'ts-mills-245c97cb', cricsheet: '245c97cb', competition: 'the-hundred', seasonLabel: '2024' },
    { name: 'Lauren Bell', baselineSlug: 'lk-bell-38b4583c', cricsheet: '38b4583c', competition: 'the-hundred-women', seasonLabel: '2025' },
  ],
  fieldingLeaders: [
    { name: 'MS Dhoni', baselineSlug: 'ms-dhoni-4a8a2e3b', cricsheet: '4a8a2e3b' },
    { name: 'Sarah Bryce', baselineSlug: 'sj-bryce-2ca65aee', cricsheet: '2ca65aee' },
  ],
});

export const U19_COMPETITIONS = deepFreeze({
  men: { slug: 'icc-u19-world-cup', seasons: ['2008', '2018'] },
  women: { slug: 'icc-womens-u19-t20-world-cup', seasons: ['2023', '2025'] },
});

export const KEY_COMPETITION_SLUGS = deepFreeze({
  countyChampionship: 'county-championship',
  vitalityT20Blast: 'vitality-t20-blast',
  ipl: 'indian-premier-league',
  associateMensT20i: 'icc-associate-t20i-and-cwc-league-2',
  associateWomensT20i: 'womens-associate-t20i',
  mensU19: 'icc-u19-world-cup',
  womensU19: 'icc-womens-u19-t20-world-cup',
});

export const ARCHETYPE_ROLE_SLUGS = deepFreeze([
  'wrist-and-leg-spinners',
  'express-pace-bowlers',
  'true-dual-threat-all-rounders',
]);

export const ORIGIN_CLUB_FIXTURES = deepFreeze([
  { slug: 'penrith-cricket-club', name: 'Penrith District Cricket Club', country: 'Australia' },
]);

/**
 * Dynamically resolve a player via `/api/search.json?q=...&type=player`.
 * Never returns a silent fabricated fallback slug; returns `null` (or throws when `required: true`).
 *
 * @param {string} baseUrl
 * @param {string} query
 * @param {Function | RegExp | string | null} [matcher]
 * @param {object} [opts]
 */
export async function resolvePlayerBySearch(baseUrl, query, matcher = null, opts = {}) {
  const limit = opts.limit ?? 20;
  const res = await getJson(
    baseUrl,
    `/api/search.json?q=${encodeURIComponent(query)}&type=player&limit=${limit}`,
  );
  if (res.status !== 200 || !res.data || !Array.isArray(res.data.items)) {
    if (opts.required) {
      throw new Error(
        `Search lookup for "${query}" failed: HTTP ${res.status} (parseError=${res.parseError})`,
      );
    }
    return null;
  }

  const candidates = res.data.items
    .filter(
      (item) =>
        item &&
        typeof item.href === 'string' &&
        (item.type === 'player' || item.href.startsWith('/players/')),
    )
    .map((item) => ({
      ...item,
      slug: item.href.replace(/^\/players\//, '').split(/[?#]/)[0],
    }));

  let match = null;
  if (typeof matcher === 'function') {
    match = candidates.find((c) => matcher(c)) ?? null;
  } else if (matcher instanceof RegExp) {
    match =
      candidates.find(
        (c) =>
          matcher.test(c.label || '') ||
          matcher.test(c.sublabel || '') ||
          matcher.test(c.slug || ''),
      ) ?? null;
  } else if (typeof matcher === 'string') {
    const needle = matcher.toLowerCase();
    match =
      candidates.find(
        (c) =>
          (c.label || '').toLowerCase().includes(needle) ||
          (c.sublabel || '').toLowerCase().includes(needle) ||
          (c.slug || '').toLowerCase().includes(needle),
      ) ?? null;
  } else {
    match = candidates[0] ?? null;
  }

  if (!match) {
    if (opts.required) {
      throw new Error(
        `No player matched search "${query}" (candidates=${candidates.length})`,
      );
    }
    return null;
  }

  return {
    slug: match.slug,
    href: match.href,
    label: match.label,
    sublabel: match.sublabel,
    item: match,
    candidates,
  };
}

/**
 * Read-only SQL helper to resolve a person's canonical slug by deterministic external ID.
 *
 * @param {object} db
 * @param {string} sourceId
 * @param {string} externalId
 * @returns {Promise<string | null>}
 */
export async function resolvePlayerSlugByExternalId(db, sourceId, externalId) {
  const row = await db.one(
    `SELECT p.slug
     FROM persons p
     JOIN person_external_ids pei ON pei.person_id = p.id
     WHERE pei.source_id = $1 AND pei.external_id = $2
     LIMIT 1`,
    [sourceId, externalId],
  );
  return row ? row.slug : null;
}
