"""Romanization, diacritic, and spacing normalizer for global cricket names."""

from __future__ import annotations

import re
import unicodedata

# Common South Asian, Arabic/Pashto, and transliteration variants normalized strictly for candidate indexing
_TOKEN_CANONICAL: dict[str, str] = {
    "mohammad": "muhammad",
    "mohammed": "muhammad",
    "mohamad": "muhammad",
    "mohamed": "muhammad",
    "muhammed": "muhammad",
    "md": "muhammad",
    "mohd": "muhammad",
    "sayed": "syed",
    "saiyed": "syed",
    "sayyid": "syed",
    "shaik": "shaikh",
    "sheikh": "shaikh",
    "shiekh": "shaikh",
    "abdul": "abdul",
    "abdal": "abdul",
    "usman": "usman",
    "osman": "usman",
    "yousuf": "yusuf",
    "yousaf": "yusuf",
    "siddiqui": "siddiqui",
    "siddiqi": "siddiqui",
    "chaudhary": "chaudhry",
    "choudhary": "chaudhry",
    "choudhury": "chaudhry",
}

_NOBILIARY_PARTICLES = {"de", "van", "der", "den", "du", "la", "le", "al", "ul", "ur", "bin"}
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_RE = re.compile(r"\s+")


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_name(raw_name: str) -> str:
    """
    Normalize personal names across South Asian, Arabic/Pashto, Caribbean, and Dutch/Afrikaans
    naming conventions while preserving particles like 'de Villiers' and 'van der Merwe'.
    """
    cleaned = strip_diacritics(raw_name).lower().replace("-", " ").replace("'", "").replace("’", "")
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    tokens = [tok for tok in _MULTISPACE_RE.split(cleaned.strip()) if tok]
    normalized_tokens: list[str] = []
    for tok in tokens:
        if tok in _NOBILIARY_PARTICLES:
            normalized_tokens.append(tok)
        else:
            normalized_tokens.append(_TOKEN_CANONICAL.get(tok, tok))
    return " ".join(normalized_tokens)


def slugify(text: str) -> str:
    cleaned = strip_diacritics(text).lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return cleaned or "unknown"


def is_valid_cricsheet_hex(identifier: str | None) -> bool:
    if not identifier:
        return False
    return bool(re.fullmatch(r"[0-9a-f]{8}", identifier.strip().lower()))


def is_valid_wikidata_qid(identifier: str | None) -> bool:
    if not identifier:
        return False
    return bool(re.fullmatch(r"Q[1-9][0-9]*", identifier.strip().upper()))


_ABBREV_INITIALS_RE = re.compile(r"^(?:(?:[A-Z]\.)+(?:\s+[A-Z]\.)*|[A-Z]{1,6}\.?)\s+(?=\S)")


def is_abbreviated_initials_name(name: str | None) -> bool:
    return bool(_ABBREV_INITIALS_RE.match((name or "").strip()))


def is_curated_slug(slug: str) -> bool:
    return not bool(re.search(r"-(?:[0-9a-f]{8}|q[1-9][0-9]*|ci[0-9]+|ca[0-9]+)$", slug))


def build_person_slug(
    full_name: str,
    cricsheet_id: str | None = None,
    wikidata_qid: str | None = None,
    cricinfo_id: str | None = None,
    cricketarchive_id: str | None = None,
) -> str:
    if is_valid_cricsheet_hex(cricsheet_id):
        assert cricsheet_id is not None
        return slugify(f"{full_name}-{cricsheet_id.strip().lower()}")
    if is_valid_wikidata_qid(wikidata_qid):
        assert wikidata_qid is not None
        return f"{slugify(full_name)}-{wikidata_qid.strip().lower()}"
    if cricinfo_id and cricinfo_id.strip():
        return f"{slugify(full_name)}-ci{slugify(cricinfo_id.strip())}"
    if cricketarchive_id and cricketarchive_id.strip():
        return f"{slugify(full_name)}-ca{slugify(cricketarchive_id.strip())}"
    return slugify(full_name)


def should_expand_full_name(
    existing_slug: str,
    existing_name: str,
    incoming_name: str,
    incoming_source_id: str,
    incoming_source_url: str | None = None,
) -> bool:
    """
    Determine whether a Wikidata canonical name should expand an abbreviated/placeholder DB name.
    Strictly preserves all curated non-hex/non-QID slugs (e.g. virat-kohli, unverified-stub-cricketer).
    """
    if is_curated_slug(existing_slug):
        return False
    is_wikidata = incoming_source_id == "wikidata" or "wikidata.org" in (incoming_source_url or "")
    if not is_wikidata:
        return False

    inc = (incoming_name or "").strip()
    cur = (existing_name or "").strip()
    if len(inc) < 3 or inc == cur:
        return False
    if re.fullmatch(r"[Qq][0-9]+", inc) or inc.startswith("Player ") or "(cricketer" in inc.lower():
        return False
    # Never expand into a non-alphabetic (e.g. "12345") or ALL-CAPS incoming label (e.g. "VIRENDER SEHWAG")
    if not any(ch.isalpha() for ch in inc) or inc == inc.upper():
        return False

    # Rule 1: Expand abbreviated initials (handles equal-length & shorter expansions like BCJ Cutting -> Ben Cutting, E.J.M. Cowan -> Ed Cowan)
    if is_abbreviated_initials_name(cur) and not is_abbreviated_initials_name(inc):
        return True
    # Rule 2: Replace placeholder or ALL-CAPS names (e.g. LUVNITH SISODIA -> Luvnith Sisodia)
    if (
        re.fullmatch(r"[Qq][0-9]+", cur)
        or cur.startswith("Player ")
        or (cur == cur.upper() and any(ch.isalpha() for ch in cur) and inc != inc.upper())
    ):
        return True
    # Rule 3: Longer clean non-initialed label
    if len(inc) > len(cur) and not is_abbreviated_initials_name(inc):
        return True
    return False


# ---------------------------------------------------------------------------
# Deterministic Cricket Nationality Normalization (Zero Fabrication)
# ---------------------------------------------------------------------------

DIRECT_COUNTRY_ALIASES: dict[str, str] = {
    "Kingdom of the Netherlands": "Netherlands",
    "Kingdom of Denmark": "Denmark",
    "People's Republic of China": "China",
    "United States of America": "United States",
    "The Gambia": "Gambia",
    "The Bahamas": "Bahamas",
    "Swaziland": "Eswatini",
    "Colony of New Zealand": "New Zealand",
    "Dominion of New Zealand": "New Zealand",
    "Colony of New South Wales": "Australia",
    "Colony of Victoria": "Australia",
    "Colony of Tasmania": "Australia",
    "Colony of South Australia": "Australia",
    "Colony of Queensland": "Australia",
    "Colony of Western Australia": "Australia",
    "Dominion of Fiji": "Fiji",
    "Kenya Colony": "Kenya",
    "Irish Free State": "Ireland",
    "Republic of Ireland": "Ireland",
    "Northern Ireland": "Ireland",
    "Rhodesia": "Zimbabwe",
    "Southern Rhodesia": "Zimbabwe",
    "Zimbabwe Rhodesia": "Zimbabwe",
    "Ceylon": "Sri Lanka",
    "Dominion of Ceylon": "Sri Lanka",
    "Union of South Africa": "South Africa",
    "Cape Colony": "South Africa",
    "Colony of Natal": "South Africa",
    "Dominion of Pakistan": "Pakistan",
    "Dominion of India": "India",
    "Czechia": "Czech Republic",
    "Republic of Korea": "South Korea",
    "Korea": "South Korea",
    "Hong Kong, China": "Hong Kong",
    "Chinese Taipei": "Taiwan",
    "Turks and Caicos Islands": "Turks and Caicos Islands",
    "Turks and Caicos Island": "Turks and Caicos Islands",
    "St Helena": "Saint Helena",
    "West Indies Federation": "West Indies",
}

UK_UMBRELLA_STATES: frozenset[str] = frozenset({
    "United Kingdom",
    "United Kingdom of Great Britain and Ireland",
    "Kingdom of Great Britain",
    "Great Britain",
})

PARTITION_AMBIGUOUS_STATES: frozenset[str] = frozenset({
    "British Raj",
    "British India",
})

# Cricket West Indies (CWI) constituent territories -> "West Indies"
# Explicitly excludes independent ICC Associates (Bermuda, Cayman Islands, Bahamas, Belize, Suriname, etc.)
CWI_CARIBBEAN_TERRITORIES: frozenset[str] = frozenset({
    "Jamaica",
    "Barbados",
    "Guyana",
    "British Guiana",
    "Trinidad and Tobago",
    "Antigua and Barbuda",
    "Dominica",
    "Saint Lucia",
    "Saint Kitts and Nevis",
    "Saint Vincent and the Grenadines",
    "Grenada",
    "Montserrat",
    "Anguilla",
    "British Virgin Islands",
    "United States Virgin Islands",
    "Sint Maarten",
    "Leeward Islands",
    "Windward Islands",
})

TEAM_CODE_TO_NATION: dict[str, str] = {
    "IND": "India",
    "AUS": "Australia",
    "ENG": "England",
    "PAK": "Pakistan",
    "NZ": "New Zealand",
    "SA": "South Africa",
    "WI": "West Indies",
    "SL": "Sri Lanka",
    "BAN": "Bangladesh",
    "AFG": "Afghanistan",
    "IRE": "Ireland",
    "ZIM": "Zimbabwe",
    "SCO": "Scotland",
    "NED": "Netherlands",
    "NEP": "Nepal",
    "USA": "United States",
    "CAN": "Canada",
    "NAM": "Namibia",
    "UAE": "United Arab Emirates",
    "OMA": "Oman",
    "PNG": "Papua New Guinea",
    "SIN": "Singapore",
    "UGA": "Uganda",
    "KEN": "Kenya",
    "HKG": "Hong Kong",
    "JER": "Jersey",
    "GUE": "Guernsey",
    "THA": "Thailand",
    "BER": "Bermuda",
    "GER": "Germany",
    "ITA": "Italy",
    "JPN": "Japan",
    "NGA": "Nigeria",
    "RWA": "Rwanda",
    "MAL": "Malaysia",
    "KUW": "Kuwait",
    "QAT": "Qatar",
    "BHR": "Bahrain",
    "KSA": "Saudi Arabia",
    "DEN": "Denmark",
    "ESP": "Spain",
    "AUT": "Austria",
    "NOR": "Norway",
    "FIN": "Finland",
    "SWE": "Sweden",
    "FRA": "France",
    "BEL": "Belgium",
    "POR": "Portugal",
    "SUI": "Switzerland",
    "TAN": "Tanzania",
    "BOT": "Botswana",
    "GHA": "Ghana",
    "MAW": "Malawi",
    "SLE": "Sierra Leone",
    "VAN": "Vanuatu",
    "FIJ": "Fiji",
    "SAM": "Samoa",
    "IDN": "Indonesia",
    "PHI": "Philippines",
    "KOR": "South Korea",
    "CHN": "China",
    "BHU": "Bhutan",
    "MDV": "Maldives",
    "ARG": "Argentina",
    "BRA": "Brazil",
    "CAY": "Cayman Islands",
    "IOM": "Isle of Man",
    "BAR": "Barbados",
    "BAH": "Bahamas",
    "BLZ": "Belize",
    "PAN": "Panama",
    "MEX": "Mexico",
    "PER": "Peru",
    "CHI": "Chile",
    "CRC": "Costa Rica",
    "SUR": "Suriname",
    "GIB": "Gibraltar",
    "MLT": "Malta",
    "CYP": "Cyprus",
    "GRE": "Greece",
    "CRO": "Croatia",
    "CZE": "Czech Republic",
    "HUN": "Hungary",
    "LUX": "Luxembourg",
    "ROU": "Romania",
    "SRB": "Serbia",
    "BUL": "Bulgaria",
    "EST": "Estonia",
    "TUR": "Turkey",
    "ISR": "Israel",
    "CMR": "Cameroon",
    "ESW": "Eswatini",
    "GAM": "Gambia",
    "LES": "Lesotho",
    "MLI": "Mali",
    "MOZ": "Mozambique",
    "SHN": "Saint Helena",
    "SEY": "Seychelles",
    "COK": "Cook Islands",
    "MYA": "Myanmar",
    "CAM": "Cambodia",
    "MGL": "Mongolia",
    "TJK": "Tajikistan",
    "IRN": "Iran",
    "CIV": "Ivory Coast",
    "FLK": "Falkland Islands",
    "SVN": "Slovenia",
    "TCA": "Turks and Caicos Islands",
    "TIM": "Timor-Leste",
    "UZB": "Uzbekistan",
    "ZAM": "Zambia",
}

# Canonical national team name (including Cricsheet singular/abbreviated spellings) -> 2/3-letter team code
TEAM_NAME_TO_CODE: dict[str, str] = {
    **{nation: code for code, nation in TEAM_CODE_TO_NATION.items()},
    "United States of America": "USA",
    "Swaziland": "ESW",
    "St Helena": "SHN",
    "Turks and Caicos Island": "TCA",
    "The Gambia": "GAM",
    "The Bahamas": "BAH",
}

_NON_CRICKET_TEAM_TOKENS: tuple[str, ...] = (
    "rugby",
    "football",
    "soccer",
    "hockey",
    "netball",
    "basketball",
    "handball",
    "baseball",
    "volleyball",
    "water polo",
    "f.c.",
    "a.f.c.",
    "r.f.c.",
    "rufc",
)

# Exact lowercase national cricket team name -> canonical nation
_NATIONAL_CRICKET_PREFIXES: tuple[tuple[str, str], ...] = (
    ("england cricket team", "England"),
    ("england women's cricket team", "England"),
    ("england women's national cricket team", "England"),
    ("england national cricket team", "England"),
    ("west indies cricket team", "West Indies"),
    ("west indies women's cricket team", "West Indies"),
    ("west indies national cricket team", "West Indies"),
    ("australia national cricket team", "Australia"),
    ("australia cricket team", "Australia"),
    ("australia women's national cricket team", "Australia"),
    ("australia women's cricket team", "Australia"),
    ("india national cricket team", "India"),
    ("india cricket team", "India"),
    ("india women's national cricket team", "India"),
    ("india women's cricket team", "India"),
    ("pakistan national cricket team", "Pakistan"),
    ("pakistan cricket team", "Pakistan"),
    ("pakistan women's national cricket team", "Pakistan"),
    ("pakistan women's cricket team", "Pakistan"),
    ("new zealand national cricket team", "New Zealand"),
    ("new zealand cricket team", "New Zealand"),
    ("new zealand women's national cricket team", "New Zealand"),
    ("new zealand women's cricket team", "New Zealand"),
    ("south africa national cricket team", "South Africa"),
    ("south africa cricket team", "South Africa"),
    ("south africa women's national cricket team", "South Africa"),
    ("south africa women's cricket team", "South Africa"),
    ("sri lanka national cricket team", "Sri Lanka"),
    ("sri lanka cricket team", "Sri Lanka"),
    ("sri lanka women's national cricket team", "Sri Lanka"),
    ("sri lanka women's cricket team", "Sri Lanka"),
    ("bangladesh national cricket team", "Bangladesh"),
    ("bangladesh cricket team", "Bangladesh"),
    ("bangladesh women's national cricket team", "Bangladesh"),
    ("bangladesh women's cricket team", "Bangladesh"),
    ("zimbabwe national cricket team", "Zimbabwe"),
    ("zimbabwe cricket team", "Zimbabwe"),
    ("zimbabwe women's national cricket team", "Zimbabwe"),
    ("zimbabwe women's cricket team", "Zimbabwe"),
    ("rhodesia cricket team", "Zimbabwe"),
    ("afghanistan national cricket team", "Afghanistan"),
    ("afghanistan cricket team", "Afghanistan"),
    ("afghanistan women's national cricket team", "Afghanistan"),
    ("ireland cricket team", "Ireland"),
    ("ireland national cricket team", "Ireland"),
    ("ireland women's cricket team", "Ireland"),
    ("ireland women's national cricket team", "Ireland"),
    ("scotland national cricket team", "Scotland"),
    ("scotland cricket team", "Scotland"),
    ("scotland women's national cricket team", "Scotland"),
    ("scotland women's cricket team", "Scotland"),
    ("wales national cricket team", "Wales"),
    ("wales women's cricket team", "Wales"),
    ("netherlands national cricket team", "Netherlands"),
    ("netherlands women's cricket team", "Netherlands"),
    ("united states national cricket team", "United States"),
    ("united states women's national cricket team", "United States"),
    ("canada national cricket team", "Canada"),
    ("canada women's national cricket team", "Canada"),
    ("kenya national cricket team", "Kenya"),
    ("kenya women's national cricket team", "Kenya"),
    ("namibia national cricket team", "Namibia"),
    ("namibia women's national cricket team", "Namibia"),
    ("nepal national cricket team", "Nepal"),
    ("nepal women's national cricket team", "Nepal"),
    ("bermuda national cricket team", "Bermuda"),
    ("hong kong national cricket team", "Hong Kong"),
    ("united arab emirates national cricket team", "United Arab Emirates"),
    ("oman national cricket team", "Oman"),
    ("papua new guinea national cricket team", "Papua New Guinea"),
    ("uganda national cricket team", "Uganda"),
    ("singapore national cricket team", "Singapore"),
    ("denmark national cricket team", "Denmark"),
    ("italy national cricket team", "Italy"),
    ("jersey national cricket team", "Jersey"),
    ("guernsey national cricket team", "Guernsey"),
    ("germany national cricket team", "Germany"),
    ("japan national cricket team", "Japan"),
    ("thailand women's national cricket team", "Thailand"),
    ("thailand national cricket team", "Thailand"),
    ("malaysia national cricket team", "Malaysia"),
    ("fiji national cricket team", "Fiji"),
)

_ENGLISH_DOMESTIC_PATTERNS: tuple[str, ...] = (
    "yorkshire county cricket",
    "lancashire county cricket",
    "surrey county cricket",
    "kent county cricket",
    "middlesex county cricket",
    "essex county cricket",
    "sussex county cricket",
    "hampshire county cricket",
    "somerset county cricket",
    "gloucestershire county cricket",
    "worcestershire county cricket",
    "warwickshire county cricket",
    "leicestershire county cricket",
    "derbyshire county cricket",
    "nottinghamshire county cricket",
    "northamptonshire county cricket",
    "durham county cricket",
    "england lions",
    "england a cricket",
    "england under-19 cricket",
    "buckinghamshire county cricket",
    "staffordshire county cricket",
    "devon county cricket",
    "bedfordshire county cricket",
    "norfolk county cricket",
    "hertfordshire county cricket",
    "cambridgeshire county cricket",
    "oxfordshire county cricket",
    "cheshire county cricket",
    "berkshire county cricket",
    "suffolk county cricket",
    "lincolnshire county cricket",
    "dorset county cricket",
    "northumberland county cricket",
    "shropshire county cricket",
    "cumberland county cricket",
    "cumbria county cricket",
    "wiltshire county cricket",
    "herefordshire county cricket",
    "cornwall county cricket",
    "huntingdonshire county cricket",
    "oxford university cricket",
    "cambridge university cricket",
    "oxford mccu",
    "cambridge mccu",
    "loughborough mcc",
    "durham mcc",
    "leeds/bradford mcc",
    "leeds bradford mcc",
    "hampshire cricket board",
    "middlesex cricket board",
    "nottinghamshire cricket board",
    "leicestershire cricket board",
    "kent cricket board",
    "lancashire cricket board",
    "northamptonshire cricket board",
    "warwickshire cricket board",
    "essex cricket board",
    "surrey cricket board",
    "sussex cricket board",
    "yorkshire cricket board",
    "somerset cricket board",
    "gloucestershire cricket board",
    "worcestershire cricket board",
    "derbyshire cricket board",
    "durham cricket board",
    "england and wales cricket board",
    "minor counties cricket",
    "national counties cricket",
    "free foresters cricket",
)

_WELSH_DOMESTIC_PATTERNS: tuple[str, ...] = (
    "wales minor counties",
    "wales national county",
    "wales cricket board",
    "cardiff mcc",
    "cardiff ucce",
)

_SCOTTISH_DOMESTIC_PATTERNS: tuple[str, ...] = (
    "scottish saltires",
    "scotland a cricket",
    "scotland under-19 cricket",
    "eastern knights",
    "western warriors",
    "caledonian highlanders",
)

_IRISH_DOMESTIC_PATTERNS: tuple[str, ...] = (
    "northern knights",
    "leinster lightning",
    "north west warriors",
    "munster reds",
    "ireland wolves",
    "ireland a cricket",
    "ireland under-19 cricket",
)

_INDIAN_DOMESTIC_PATTERNS: tuple[str, ...] = (
    "mumbai cricket team",
    "bombay cricket team",
    "delhi cricket team",
    "karnataka cricket team",
    "tamil nadu cricket team",
    "gujarat cricket team",
    "saurashtra cricket team",
    "vidarbha cricket team",
    "punjab cricket team",
    "bengal cricket team",
    "baroda cricket team",
    "maharashtra cricket team",
    "haryana cricket team",
    "hyderabad cricket team",
    "uttar pradesh cricket team",
    "rajasthan cricket team",
    "madhya pradesh cricket team",
    "railways cricket team",
    "services cricket team",
    "kerala cricket team",
    "andhra cricket team",
    "assam cricket team",
    "jharkhand cricket team",
    "odisha cricket team",
    "orissa cricket team",
    "himachal pradesh cricket team",
    "jammu and kashmir cricket team",
    "goa cricket team",
    "india a cricket team",
    "india under-19 cricket team",
)

_PAKISTANI_DOMESTIC_PATTERNS: tuple[str, ...] = (
    "sindh cricket team",
    "balochistan cricket team",
    "khyber pakhtunkhwa cricket team",
    "central punjab cricket team",
    "southern punjab cricket team",
    "karachi cricket team",
    "lahore cricket team",
    "rawalpindi cricket team",
    "peshawar cricket team",
    "faisalabad cricket team",
    "islamabad cricket team",
    "sargodha cricket team",
    "multan cricket team",
    "sialkot cricket team",
    "habib bank limited cricket",
    "pakistan international airlines cricket",
    "national bank of pakistan cricket",
    "pakistan railways cricket",
    "railways cricket team (pakistan)",
    "railways (pakistan) cricket team",
    "punjab cricket team (pakistan)",
    "hyderabad cricket team (pakistan)",
    "hyderabad (pakistan) cricket team",
    "pakistan a cricket team",
    "pakistan shaheens",
    "pakistan under-19 cricket team",
)


def _normalize_single_country(raw: str | None, map_cwi: bool = True) -> str | None:
    if not raw:
        return None
    val = raw.strip()
    if not val or val == "Unknown":
        return None
    val = DIRECT_COUNTRY_ALIASES.get(val, val)
    if map_cwi and val in CWI_CARIBBEAN_TERRITORIES:
        return "West Indies"
    return val


def _extract_p54_national_cricket_nation(p54_team_labels: tuple[str, ...] | list[str]) -> str | None:
    for raw in p54_team_labels:
        low = (raw or "").strip().lower()
        if not low or "cricket" not in low:
            continue
        if any(bad in low for bad in _NON_CRICKET_TEAM_TOKENS):
            continue
        if any(excl in low for excl in ("under-19", "under 19", "u19", " a ", " b ", "lions", "shaheens", "wolves", "xi", "emerging", "board", "county", "club")):
            continue
        for prefix, nation in _NATIONAL_CRICKET_PREFIXES:
            if low == prefix or low.startswith(prefix):
                return nation
        m = re.match(r"^(.+?)\s+(?:women's\s+)?national\s+cricket\s+team$", low)
        if m:
            raw_nation = m.group(1).strip()
            titled = " ".join(
                w.capitalize() if (i == 0 or w not in {"of", "and", "the"}) else w
                for i, w in enumerate(raw_nation.split())
            )
            if titled and titled not in UK_UMBRELLA_STATES:
                norm = _normalize_single_country(titled, map_cwi=True)
                if norm:
                    return norm
    return None


def _is_olympic_sport_label(val: str) -> bool:
    low = val.strip().lower()
    return "at the olympics" in low or "olympic" in low


def _extract_uk_domestic_nation(
    p54_team_labels: tuple[str, ...] | list[str],
    db_domestic_team_countries: tuple[str, ...] | list[str],
    birthplace_uk_nation: str | None,
    p1532_values: tuple[str, ...] | list[str],
    db_domestic_team_slugs: tuple[str, ...] | list[str] = (),
) -> str | None:
    slug_set = {(s or "").strip().lower() for s in db_domestic_team_slugs if s}
    bp_uk = _normalize_single_country(birthplace_uk_nation, map_cwi=False) if birthplace_uk_nation else None
    if bp_uk not in {"England", "Scotland", "Wales", "Ireland"}:
        bp_uk = None

    # 1. Inspect P54 domestic teams (cricket-only) + DB slugs first so Glamorgan + Wales
    #    and pan-UK MCC + Scotland/Wales birthplace are NEVER overridden by generic DB 'England'.
    has_glamorgan = "glamorgan" in slug_set
    has_mcc = "marylebone-cricket-club" in slug_set
    has_england = False
    has_wales = False
    has_scotland = False
    has_ireland = False
    for raw in p54_team_labels:
        low = (raw or "").strip().lower()
        if not low or any(bad in low for bad in _NON_CRICKET_TEAM_TOKENS):
            continue
        if "glamorgan county cricket" in low:
            has_glamorgan = True
            continue
        if "marylebone cricket club" in low:
            has_mcc = True
            continue
        if "england and wales cricket board" in low:
            has_england = True
        elif any(pat in low for pat in _WELSH_DOMESTIC_PATTERNS):
            has_wales = True
        elif any(pat in low for pat in _SCOTTISH_DOMESTIC_PATTERNS):
            has_scotland = True
        elif any(pat in low for pat in _IRISH_DOMESTIC_PATTERNS):
            has_ireland = True
        elif any(pat in low for pat in _ENGLISH_DOMESTIC_PATTERNS):
            has_england = True

    if has_wales and not has_england:
        return "Wales"
    if has_scotland and not has_england:
        return "Scotland"
    if has_ireland and not has_england:
        return "Ireland"
    if has_glamorgan and not has_england:
        if bp_uk == "Wales" or any((v or "").strip() == "Wales" for v in p1532_values):
            return "Wales"
        if bp_uk == "England":
            return "England"
        return "Wales"
    if has_england:
        return "England"

    # 2. Check DB domestic team countries (single unambiguous UK domestic country)
    #    If the player ONLY has MCC in P54/DB alongside an explicit non-England UK birthplace,
    #    prefer the UK birthplace (Scotland/Wales/Ireland) over MCC's England venue country.
    uk_db = {
        _normalize_single_country(c, map_cwi=False)
        for c in db_domestic_team_countries
        if _normalize_single_country(c, map_cwi=False) in {"England", "Scotland", "Ireland", "Wales"}
    }
    if len(uk_db) == 1:
        db_nat = next(iter(uk_db))
        non_mcc_glam_slugs = slug_set - {"marylebone-cricket-club", "glamorgan"}
        if has_mcc and db_nat == "England" and bp_uk in {"Scotland", "Wales", "Ireland"} and not non_mcc_glam_slugs:
            return bp_uk
        return db_nat

    # 3. Pan-UK MCC fallback: explicit UK birthplace wins over MCC; MCC without non-English UK birthplace -> England
    if has_mcc:
        if bp_uk:
            return bp_uk
        return "England"
    return None


def _extract_south_asian_domestic_nation(p54_team_labels: tuple[str, ...] | list[str]) -> str | None:
    has_ind = False
    has_pak = False
    for raw in p54_team_labels:
        low = (raw or "").strip().lower()
        if not low or any(bad in low for bad in _NON_CRICKET_TEAM_TOKENS):
            continue
        # Evaluate Pakistani patterns BEFORE Indian patterns so "Pakistan Railways", "Central Punjab",
        # "Southern Punjab", and "Hyderabad (Pakistan)" do not also trigger Indian substrings,
        # while explicit "(India)" disambiguators (e.g. "Southern Punjab cricket team (India)") stay Indian.
        if "(india)" not in low and any(pat in low for pat in _PAKISTANI_DOMESTIC_PATTERNS):
            has_pak = True
        elif any(pat in low for pat in _INDIAN_DOMESTIC_PATTERNS):
            has_ind = True
    if has_ind and not has_pak:
        return "India"
    if has_pak and not has_ind:
        return "Pakistan"
    return None


def normalize_cricket_nationality(
    *,
    existing_national_team_codes: tuple[str, ...] | list[str] = (),
    p1532_values: tuple[str, ...] | list[str] = (),
    p54_team_labels: tuple[str, ...] | list[str] = (),
    db_domestic_team_countries: tuple[str, ...] | list[str] = (),
    db_domestic_team_slugs: tuple[str, ...] | list[str] = (),
    p27_values: tuple[str, ...] | list[str] = (),
    birthplace_uk_nation: str | None = None,
    birthplace_country: str | None = None,
    existing_nationality: str | None = None,
) -> str:
    """
    7-step deterministic cricket nationality resolver (zero fabrication).
    Resolves UK umbrella states and pre-Partition British Raj using verified cricket/birthplace evidence
    and returns honest 'Unknown' when zero sub-nation evidence exists (never fabricating 'England').
    """
    # Priority 1: Existing DB national_team_codes (authoritative international cap; preserves {BAR} -> Barbados)
    for code in existing_national_team_codes:
        mapped = TEAM_CODE_TO_NATION.get((code or "").strip().upper())
        if mapped:
            return mapped

    # Priority 2: Wikidata P54 explicit national cricket team (fixes Viv Richards, Garfield Sobers, Rachael Heyhoe Flint)
    p54_nat = _extract_p54_national_cricket_nation(p54_team_labels)
    if p54_nat:
        return p54_nat

    # Priority 3: Wikidata P1532 (country for sport), preferring non-umbrella, non-Olympic-delegation values
    for raw in p1532_values:
        cleaned = (raw or "").strip()
        if (
            not cleaned
            or cleaned in UK_UMBRELLA_STATES
            or cleaned in PARTITION_AMBIGUOUS_STATES
            or _is_olympic_sport_label(cleaned)
        ):
            continue
        norm = _normalize_single_country(cleaned, map_cwi=True)
        if norm:
            return norm

    # Priority 4: Modern, non-umbrella P27 citizenship (skips UK umbrella & British Raj)
    for raw in p27_values:
        cleaned = (raw or "").strip()
        if not cleaned or cleaned in UK_UMBRELLA_STATES or cleaned in PARTITION_AMBIGUOUS_STATES:
            continue
        norm = _normalize_single_country(cleaned, map_cwi=True)
        if norm:
            return norm

    # Priority 5: Sub-nation resolution for UK umbrella states OR pre-Partition British Raj
    has_uk_umbrella = any((v or "").strip() in UK_UMBRELLA_STATES for v in (*p1532_values, *p27_values)) or (
        (existing_nationality or "").strip() in UK_UMBRELLA_STATES
    )
    has_partition_state = any((v or "").strip() in PARTITION_AMBIGUOUS_STATES for v in (*p1532_values, *p27_values)) or (
        (existing_nationality or "").strip() in PARTITION_AMBIGUOUS_STATES
    )

    if has_uk_umbrella:
        # 5a: UK domestic / county / university / DB player_seasons country
        uk_dom = _extract_uk_domestic_nation(
            p54_team_labels,
            db_domestic_team_countries,
            birthplace_uk_nation,
            p1532_values,
            db_domestic_team_slugs=db_domestic_team_slugs,
        )
        if uk_dom:
            return uk_dom
        # 5b: P19 -> P131* UK constituent country
        if birthplace_uk_nation:
            bp_uk = _normalize_single_country(birthplace_uk_nation, map_cwi=False)
            if bp_uk in {"England", "Scotland", "Wales", "Ireland"}:
                return bp_uk

    # Evaluate pre-Partition British Raj evidence BEFORE falling back to residual 'United Kingdom'
    if has_partition_state:
        sa_dom = _extract_south_asian_domestic_nation(p54_team_labels)
        if sa_dom:
            return sa_dom
        if birthplace_country and birthplace_country.strip() not in UK_UMBRELLA_STATES and birthplace_country.strip() not in PARTITION_AMBIGUOUS_STATES:
            bp_norm = _normalize_single_country(birthplace_country, map_cwi=True)
            if bp_norm:
                return bp_norm

    if has_uk_umbrella:
        # Honest unknown cricket nationality — zero sub-nation evidence -> NEVER fabricate 'England'
        return "Unknown"

    if has_partition_state:
        return "British India"

    # Priority 5b fallback if DB domestic or UK birthplace exists even without P27
    if db_domestic_team_countries:
        dom_norm = {
            _normalize_single_country(c, map_cwi=True)
            for c in db_domestic_team_countries
            if c and c.strip() not in UK_UMBRELLA_STATES and c.strip() not in PARTITION_AMBIGUOUS_STATES
        }
        dom_norm.discard(None)
        if len(dom_norm) == 1:
            return next(iter(dom_norm))  # type: ignore[return-value]

    # Priority 6: Existing DB non-Unknown, non-umbrella, non-Olympic nationality
    if existing_nationality:
        ex_clean = existing_nationality.strip()
        if (
            ex_clean
            and ex_clean != "Unknown"
            and ex_clean not in UK_UMBRELLA_STATES
            and ex_clean not in PARTITION_AMBIGUOUS_STATES
            and not _is_olympic_sport_label(ex_clean)
        ):
            norm = _normalize_single_country(ex_clean, map_cwi=not bool(existing_national_team_codes))
            if norm:
                return norm

    # Priority 7: Honest fallback
    return "Unknown"


# ---------------------------------------------------------------------------
# M4 Canonical Batting Hand, Bowling Style, Infobox Role & Cap Nation Aliases
# ---------------------------------------------------------------------------

CANONICAL_BATTING_HANDS: frozenset[str] = frozenset({
    "Right-hand bat",
    "Left-hand bat",
})

# Exact 12-value vocabulary matching PROJECT.md L163, src/lib/archetypes.ts, and tests/e2e/lib/fixtures.mjs
CANONICAL_BOWLING_STYLES: frozenset[str] = frozenset({
    "Right-arm fast",
    "Right-arm fast-medium",
    "Right-arm medium-fast",
    "Right-arm medium",
    "Left-arm fast",
    "Left-arm fast-medium",
    "Left-arm medium",
    "Right-arm offbreak",
    "Legbreak",
    "Legbreak googly",
    "Slow left-arm orthodox",
    "Left-arm wrist-spin",
})

CAP_NATION_ALIASES: dict[str, tuple[str, ...]] = {
    "United States": ("United States", "United States of America"),
    "Saint Helena": ("Saint Helena", "St Helena"),
    "Turks and Caicos Islands": ("Turks and Caicos Islands", "Turks and Caicos Island"),
    "Eswatini": ("Eswatini", "Swaziland"),
}

CANONICAL_CAP_NATION_ALIASES: dict[str, str] = {
    "United States of America": "United States",
    "St Helena": "Saint Helena",
    "Turks and Caicos Island": "Turks and Caicos Islands",
    "Swaziland": "Eswatini",
}

# Authoritative allowlist of canonical cricket nations (111 ICC nations in TEAM_CODE_TO_NATION + Wales)
CANONICAL_CRICKET_NATIONS: frozenset[str] = frozenset(TEAM_CODE_TO_NATION.values()) | frozenset({"Wales"})

_REJECTED_INFOBOX_COUNTRIES: frozenset[str] = frozenset({
    "international xi",
    "world xi",
    "icc world xi",
    "african xi",
    "africa xi",
    "asian xi",
    "asia xi",
    "young england",
    "east africa",
    "east and central africa",
    "west africa",
    "africa",
    "europe",
    "asia",
    "oceania",
    "americas",
    "british empire",
    "rest of the world",
    "commonwealth xi",
    "mcc",
    "marylebone cricket club",
    "wicketkeeper",
    "wicket-keeper",
    "unknown",
    "none",
    "n/a",
    "na",
})

_INFOBOX_COUNTRY_LOOKUP: dict[str, str] = {}
for _cn in CANONICAL_CRICKET_NATIONS:
    _INFOBOX_COUNTRY_LOOKUP[_cn.lower()] = _cn
for _k, _v in DIRECT_COUNTRY_ALIASES.items():
    _mapped_v = _normalize_single_country(_v, map_cwi=True)
    if _mapped_v and _mapped_v in CANONICAL_CRICKET_NATIONS:
        _INFOBOX_COUNTRY_LOOKUP[_k.lower()] = _mapped_v
for _cwi in CWI_CARIBBEAN_TERRITORIES:
    _INFOBOX_COUNTRY_LOOKUP[_cwi.lower()] = "West Indies"

_INFOBOX_COUNTRY_LOOKUP.update({
    # Common abbreviations, spellings & historical cricket names
    "uae": "United Arab Emirates",
    "u.a.e.": "United Arab Emirates",
    "u.a.e": "United Arab Emirates",
    "usa": "United States",
    "u.s.a.": "United States",
    "u.s.a": "United States",
    "u.s.": "United States",
    "us": "United States",
    "png": "Papua New Guinea",
    "nz": "New Zealand",
    "sa": "South Africa",
    "rsa": "South Africa",
    "wi": "West Indies",
    "windies": "West Indies",
    "indies": "West Indies",
    "srilanka": "Sri Lanka",
    "bharat": "India",
    "burma": "Myanmar",
    "holland": "Netherlands",
    "the netherlands": "Netherlands",
    "england and wales": "England",
    "england & wales": "England",
    # CWI constituent island / ampersand / short aliases
    "st kitts & nevis": "West Indies",
    "st. kitts & nevis": "West Indies",
    "st kitts and nevis": "West Indies",
    "st. kitts and nevis": "West Indies",
    "saint kitts & nevis": "West Indies",
    "st kitts": "West Indies",
    "st. kitts": "West Indies",
    "saint kitts": "West Indies",
    "nevis": "West Indies",
    "st lucia": "West Indies",
    "st. lucia": "West Indies",
    "st vincent": "West Indies",
    "st. vincent": "West Indies",
    "st vincent & the grenadines": "West Indies",
    "st vincent and the grenadines": "West Indies",
    "saint vincent & the grenadines": "West Indies",
    "trinidad": "West Indies",
    "tobago": "West Indies",
    "trinidad & tobago": "West Indies",
    "antigua": "West Indies",
    "barbuda": "West Indies",
    "antigua & barbuda": "West Indies",
    "caribbean": "West Indies",
    # Demonyms -> canonical cricket nations
    "english": "England",
    "scottish": "Scotland",
    "welsh": "Wales",
    "irish": "Ireland",
    "australian": "Australia",
    "indian": "India",
    "pakistani": "Pakistan",
    "new zealander": "New Zealand",
    "south african": "South Africa",
    "west indian": "West Indies",
    "sri lankan": "Sri Lanka",
    "bangladeshi": "Bangladesh",
    "zimbabwean": "Zimbabwe",
    "afghan": "Afghanistan",
    "afghani": "Afghanistan",
    "dutch": "Netherlands",
    "canadian": "Canada",
    "kenyan": "Kenya",
    "namibian": "Namibia",
    "nepalese": "Nepal",
    "nepali": "Nepal",
    "american": "United States",
    "bermudian": "Bermuda",
    "emirati": "United Arab Emirates",
    "omani": "Oman",
    "papua new guinean": "Papua New Guinea",
    "ugandan": "Uganda",
    "singaporean": "Singapore",
    "danish": "Denmark",
    "italian": "Italy",
    "german": "Germany",
    "japanese": "Japan",
    "malaysian": "Malaysia",
    "thai": "Thailand",
    "bahraini": "Bahrain",
    "kuwaiti": "Kuwait",
    "qatari": "Qatar",
    "saudi": "Saudi Arabia",
    "nigerian": "Nigeria",
    "rwandan": "Rwanda",
    "tanzanian": "Tanzania",
    "ghanaian": "Ghana",
    "fijian": "Fiji",
    "samoan": "Samoa",
    "argentine": "Argentina",
    "brazilian": "Brazil",
    "mexican": "Mexico",
    "turkish": "Turkey",
    "french": "France",
    "spanish": "Spain",
    "portuguese": "Portugal",
    "belgian": "Belgium",
    "austrian": "Austria",
    "swiss": "Switzerland",
    "swedish": "Sweden",
    "norwegian": "Norway",
    "finnish": "Finland",
    "greek": "Greece",
    "croatian": "Croatia",
    "serbian": "Serbia",
    "romanian": "Romania",
    "bulgarian": "Bulgaria",
    "hungarian": "Hungary",
    "czech": "Czech Republic",
    "estonian": "Estonia",
    "maltese": "Malta",
    "cypriot": "Cyprus",
    "israeli": "Israel",
    "chinese": "China",
    "south korean": "South Korea",
    "indonesian": "Indonesia",
    "filipino": "Philippines",
    "cambodian": "Cambodia",
    "iranian": "Iran",
    "nevisian": "West Indies",
    "jamaican": "West Indies",
    "barbadian": "West Indies",
    "bajan": "West Indies",
    "guyanese": "West Indies",
    "trinidadian": "West Indies",
})


def canonicalize_infobox_country(raw: str | None) -> str | None:
    """
    Strictly canonicalize a single cleaned infobox country token into CANONICAL_CRICKET_NATIONS.
    Strips parentheticals/years, maps case/demonyms/abbreviations/CWI aliases, and rejects
    composite/developmental teams ('International XI', 'Young England', 'World XI', 'East Africa')
    and any arbitrary unrecognized string.
    """
    if not raw:
        return None
    s = re.sub(r"\s*\([^)]*\)", "", raw).strip()
    s = re.sub(r"\s+", " ", s).strip(" .,:;-–—")
    if not s:
        return None
    low = s.lower()
    if low in _REJECTED_INFOBOX_COUNTRIES:
        return None
    if low in {u.lower() for u in UK_UMBRELLA_STATES} or low in {p.lower() for p in PARTITION_AMBIGUOUS_STATES}:
        return None
    if _is_olympic_sport_label(low):
        return None
    canon = _INFOBOX_COUNTRY_LOOKUP.get(low)
    if canon and canon in CANONICAL_CRICKET_NATIONS:
        return canon
    return None


def normalize_infobox_countries(raw: str | None) -> list[str]:
    """
    Split and canonicalize an infobox |country= / |country1= / |country2= field into a deduplicated
    list of verified CANONICAL_CRICKET_NATIONS values (handling <br>, ;, /, commas, and year suffixes).
    """
    if not raw:
        return []
    # Protect 'Hong Kong, China' before comma splitting
    s = re.sub(r"\bhong\s+kong\s*,\s*china\b", "Hong Kong", raw, flags=re.IGNORECASE)
    s = re.sub(r"<br\s*/?>", "; ", s, flags=re.IGNORECASE)
    out: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[;\n/,]+", s):
        canon = canonicalize_infobox_country(part)
        if canon and canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out

_WIKI_HONORIFIC_PREFIX_RE = re.compile(
    r"^(?:sir|dame|lord|lady|baron|baroness|viscount|earl|duke|duchess|hon\.?|the\s+right\s+honourable|"
    r"dr\.?|rev\.?|col\.?|lt\.?\s*col\.?|capt\.?|captain|major|general|admiral|brigadier)\s+",
    re.IGNORECASE,
)

_REF_BLOCK_RE = re.compile(r"<ref\b[^>]*>.*?</ref>", re.IGNORECASE | re.DOTALL)
_REF_SELF_RE = re.compile(r"<ref\b[^>]*/\s*>", re.IGNORECASE)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WIKILINK_RE = re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]")
_PAREN_RE = re.compile(r"\([^)]*\)")

_DROP_INLINE_TEMPLATES: frozenset[str] = frozenset({
    "efn", "efn-ua", "efn-lr", "sfn", "sfnm", "r", "rp", "cn", "citation needed",
    "notetag", "refn", "postnominals", "post-nominals", "dagger", "double-dagger",
})
_LIST_INLINE_TEMPLATES: frozenset[str] = frozenset({
    "ubl", "unbulleted list", "plainlist", "flatlist", "hlist", "bulleted list", "cslist",
})
_UNWRAP_INLINE_TEMPLATES: frozenset[str] = frozenset({
    "nowrap", "nobr", "small", "big", "strong", "em", "lang",
})


def _strip_balanced_inline_templates(text: str) -> str:
    """Iteratively strip footnote templates and unwrap inline list/formatting templates."""
    import html as _html

    s = _HTML_COMMENT_RE.sub("", text)
    s = _REF_BLOCK_RE.sub("", s)
    s = _REF_SELF_RE.sub("", s)

    for _ in range(8):
        idx = s.find("{{")
        if idx == -1:
            break
        out: list[str] = []
        pos = 0
        changed = False
        n = len(s)
        while pos < n:
            start = s.find("{{", pos)
            if start == -1:
                out.append(s[pos:])
                break
            out.append(s[pos:start])
            depth = 0
            i = start
            end = -1
            while i < n:
                if s[i : i + 2] == "{{":
                    depth += 1
                    i += 2
                elif s[i : i + 2] == "}}":
                    depth -= 1
                    i += 2
                    if depth == 0:
                        end = i
                        break
                else:
                    i += 1
            if end == -1:
                out.append(s[start:])
                break
            inner = s[start + 2 : end - 2]
            # Split top-level | inside inner
            parts: list[str] = []
            buf: list[str] = []
            bd = 0
            kd = 0
            j = 0
            m = len(inner)
            while j < m:
                if inner[j : j + 2] == "{{":
                    bd += 1
                    buf.append("{{")
                    j += 2
                elif inner[j : j + 2] == "}}":
                    bd = max(0, bd - 1)
                    buf.append("}}")
                    j += 2
                elif inner[j : j + 2] == "[[":
                    kd += 1
                    buf.append("[[")
                    j += 2
                elif inner[j : j + 2] == "]]":
                    kd = max(0, kd - 1)
                    buf.append("]]")
                    j += 2
                elif inner[j] == "|" and bd == 0 and kd == 0:
                    parts.append("".join(buf))
                    buf = []
                    j += 1
                else:
                    buf.append(inner[j])
                    j += 1
            parts.append("".join(buf))
            tname = re.sub(r"[\s_]+", " ", parts[0].strip()).lower()
            if tname.startswith("template:"):
                tname = tname[9:].strip()
            changed = True
            if tname in _DROP_INLINE_TEMPLATES:
                pass
            elif tname in _LIST_INLINE_TEMPLATES:
                items = [
                    p.strip()
                    for p in parts[1:]
                    if p.strip() and "=" not in p.split("[[", 1)[0].split("{{", 1)[0]
                ]
                # Handle plainlist bullet items (* item)
                expanded: list[str] = []
                for it in items:
                    if "\n*" in it or it.startswith("*"):
                        for ln in it.splitlines():
                            ln_c = ln.lstrip("*• \t").strip()
                            if ln_c:
                                expanded.append(ln_c)
                    else:
                        expanded.append(it)
                out.append("; ".join(expanded))
            elif tname in _UNWRAP_INLINE_TEMPLATES:
                pos_args = [p.strip() for p in parts[1:] if p.strip() and "=" not in p.split("[[", 1)[0]]
                if tname == "lang" and len(pos_args) >= 2:
                    out.append(pos_args[1])
                elif pos_args:
                    out.append(pos_args[0])
            else:
                # Unknown inline template: keep first positional arg if safe, else drop
                pos_args = [p.strip() for p in parts[1:] if p.strip() and "=" not in p.split("[[", 1)[0]]
                if pos_args and tname in {"sort", "nts"}:
                    out.append(pos_args[-1])
            pos = end
        s = "".join(out)
        if not changed:
            break

    s = _BR_TAG_RE.sub("; ", s)
    s = _WIKILINK_RE.sub(r"\1", s)
    s = _HTML_TAG_RE.sub("", s)
    s = s.replace("'''", "").replace("''", "")
    s = _html.unescape(s).replace("\u00a0", " ")
    return re.sub(r"[ \t]+", " ", s).strip()


def normalize_batting_hand(raw: str | None) -> str | None:
    """Canonicalize Wikipedia/raw batting hand strictly into {'Right-hand bat', 'Left-hand bat'} or None."""
    if not raw:
        return None
    cleaned = _strip_balanced_inline_templates(raw)
    if not cleaned:
        return None
    # Evaluate segments in order so multi-part strings like "Right-handed (occasional left)" pick primary hand
    for raw_seg in re.split(r"[;,\n/]+", cleaned):
        seg = _PAREN_RE.sub(" ", raw_seg).strip().lower()
        seg = re.sub(r"[–—]", "-", seg)
        seg = re.sub(r"\s+", " ", seg).strip(" .-")
        if not seg or seg in {"unknown", "none", "n/a", "na", "?", "both", "ambidextrous"}:
            continue
        has_right = bool(re.search(r"\b(?:right(?:[\s-]+hand(?:ed)?)?|rhb)\b", seg))
        has_left = bool(re.search(r"\b(?:left(?:[\s-]+hand(?:ed)?)?|lhb)\b", seg))
        if has_right and not has_left:
            return "Right-hand bat"
        if has_left and not has_right:
            return "Left-hand bat"
    return None


_NON_BOWLING_EXACT: frozenset[str] = frozenset({
    "",
    "none",
    "n/a",
    "na",
    "unknown",
    "?",
    "-",
    "–",
    "—",
    "does not bowl",
    "did not bowl",
    "doesn't bowl",
    "never bowled",
    "underarm",
    "right-arm",
    "right arm",
    "left-arm",
    "left arm",
    "wicket-keeper",
    "wicketkeeper",
    "wicket keeper",
})


def _classify_single_bowling_segment(raw_seg: str) -> str | None:
    seg = _PAREN_RE.sub(" ", raw_seg).strip().lower()
    seg = re.sub(r"[–—]", "-", seg)
    seg = re.sub(r"\s+", " ", seg).strip(" .-,;:")
    if not seg or seg in _NON_BOWLING_EXACT:
        return None
    if "does not bowl" in seg or "did not bowl" in seg or "underarm" in seg or "unknown" in seg:
        return None

    is_left = bool(
        re.search(r"\b(?:left[\s-]*arm|left[\s-]*hand(?:ed)?|left|sla|slc|lfm|lmf|lf|lm)\b", seg)
    )
    is_right = bool(
        re.search(r"\b(?:right[\s-]*arm|right[\s-]*hand(?:ed)?|right|rfm|rmf|rf|rm)\b", seg)
    )

    # 1. Left-arm wrist-spin / unorthodox / chinaman
    if (
        (is_left and "wrist" in seg)
        or "unorthodox" in seg
        or "chinaman" in seg
        or bool(re.search(r"\bleft[\s-]+arm[\s-]+leg\b", seg))
        or bool(re.search(r"\bslc\b", seg))
    ):
        return "Left-arm wrist-spin"

    # 2. Slow left-arm orthodox (guard against contradictory "Right-arm orthodox")
    if (
        ("orthodox" in seg and not is_right)
        or (
            is_left
            and any(
                tok in seg
                for tok in ("off break", "off-break", "offbreak", "off spin", "off-spin", "offspin", "finger spin", "finger-spin")
            )
        )
        or bool(re.search(r"\bsla\b", seg))
    ):
        return "Slow left-arm orthodox"

    # 3. Legbreak googly
    if "googly" in seg:
        return "Left-arm wrist-spin" if (is_left and not is_right) else "Legbreak googly"

    # 4. Legbreak / right-arm wrist-spin (guard against contradictory "Left-arm legbreak")
    if (
        (any(tok in seg for tok in ("leg break", "leg-break", "legbreak", "leg spin", "leg-spin", "legspin")) and not is_left)
        or ("wrist" in seg and not is_left)
        or bool(re.fullmatch(r"(?:right[\s-]+arm[\s-]+)?lb", seg))
    ):
        return "Legbreak"

    # 5. Right-arm offbreak
    if (
        any(tok in seg for tok in ("off break", "off-break", "offbreak", "off spin", "off-spin", "offspin"))
        or (not is_left and any(tok in seg for tok in ("finger spin", "finger-spin")))
        or bool(re.fullmatch(r"(?:right[\s-]+arm[\s-]+)?ob", seg))
    ):
        return "Right-arm offbreak"

    # Reject honest generic slow / slow-medium / slow seam (zero fabrication into spin or medium!)
    if re.search(r"\bslow\b", seg):
        return None

    # 6. Pace & medium (strictly require explicit arm; never fabricate arm on bare "medium"/"fast")
    if is_left and not is_right:
        if re.search(r"\b(?:fast[\s-]+medium|medium[\s-]+fast|lfm|lmf)\b", seg):
            return "Left-arm fast-medium"
        if re.search(r"\b(?:fast|lf)\b", seg):
            return "Left-arm fast"
        if re.search(r"\b(?:medium|lm)\b", seg):
            return "Left-arm medium"
        return None

    if is_right and not is_left:
        if re.search(r"\b(?:fast[\s-]+medium|rfm)\b", seg):
            return "Right-arm fast-medium"
        if re.search(r"\b(?:medium[\s-]+fast|rmf)\b", seg):
            return "Right-arm medium-fast"
        if re.search(r"\b(?:fast|rf)\b", seg):
            return "Right-arm fast"
        if re.search(r"\b(?:medium|rm)\b", seg):
            return "Right-arm medium"
        return None

    return None


def normalize_bowling_style(raw: str | None) -> str | None:
    """
    Canonicalize Wikipedia/raw bowling style strictly into the 12-value CANONICAL_BOWLING_STYLES
    vocabulary (matching PROJECT.md L163 and src/lib/archetypes.ts), returning None for honest unknowns.
    """
    if not raw:
        return None
    cleaned = _strip_balanced_inline_templates(raw)
    if not cleaned:
        return None
    # Split multi-style strings on ; , / newline or " and " (keeping "leg-break and googly" together)
    segments = re.split(r"[;,\n/]+|\s+and\s+(?!googly\b)", cleaned, flags=re.IGNORECASE)
    for seg in segments:
        mapped = _classify_single_bowling_segment(seg)
        if mapped is not None and mapped in CANONICAL_BOWLING_STYLES:
            return mapped
    return None


_NON_PLAYER_ROLE_RE = re.compile(
    r"\b(?:umpire|referee|coach|administrator|commentator|selector|broadcaster|journalist)\b",
    re.IGNORECASE,
)
_OCCASIONAL_WK_RE = re.compile(
    r"\b(?:occasional(?:ly)?|part[\s-]*time|sometimes)\s+(?:wicket[-=\s]?keeper|wicketkeeper|wk)\b",
    re.IGNORECASE,
)


def normalize_infobox_role(raw: str | None) -> str | None:
    """
    Canonicalize Wikipedia {{Infobox cricketer}} |role= strictly into
    {'batter', 'bowler', 'all_rounder', 'wicketkeeper'} or None.
    """
    if not raw:
        return None
    cleaned = _strip_balanced_inline_templates(raw)
    if not cleaned:
        return None
    low = re.sub(r"[–—]", "-", cleaned.lower())
    low = re.sub(r"\s+", " ", low).strip()
    if not low:
        return None
    if _NON_PLAYER_ROLE_RE.search(low):
        return None
    # Strip occasional / occasionally / part-time / sometimes wicket-keeper qualifiers
    # while preserving any remaining primary role (e.g., '-batter / all-rounder' or 'batsman')
    low = _OCCASIONAL_WK_RE.sub("", low)
    low = re.sub(r"\s+", " ", low).strip(" ,;/-")
    if not low:
        return None

    if re.search(r"\bwicket[-=\s]?keeper\b|\bwicketkeeper\b|\bwk\b", low):
        return "wicketkeeper"
    if re.search(r"\ball[-=\s]?rounder\b|\ballrounder\b|\ball\s+rounder\b", low):
        return "all_rounder"
    is_bowler = bool(re.search(r"\b(?:bowler|spinner|seamer|pacer|pace)\b", low))
    if re.search(
        r"\b(?:batter|batsman|batswoman|opening\s+(?:bat(?:ter|sman|swoman)|order)|top[\s-]+order|middle[\s-]+order)\b",
        low,
    ):
        return "batter"
    if re.search(r"\bopener\b", low) and not is_bowler:
        return "batter"
    if is_bowler:
        return "bowler"
    return None


def should_expand_wikipedia_name(
    existing_slug: str,
    existing_name: str,
    incoming_name: str,
) -> bool:
    """
    Safe Wikipedia infobox name expansion (Rules 1 & 2 ONLY — NEVER Rule 3 len(inc) > len(cur)).
    Preserves all curated slugs and never clobbers already-expanded names like 'Sachin Tendulkar'.
    """
    if is_curated_slug(existing_slug):
        return False
    inc = (incoming_name or "").strip()
    cur = (existing_name or "").strip()
    if len(inc) < 3 or inc == cur:
        return False
    if re.fullmatch(r"[Qq][0-9]+", inc) or inc.startswith("Player ") or "(" in inc or ")" in inc:
        return False
    if _WIKI_HONORIFIC_PREFIX_RE.match(inc):
        return False
    if not any(ch.isalpha() for ch in inc) or inc == inc.upper():
        return False

    # Rule 1: Expand abbreviated initials (e.g. "A. B. Smith" -> "Alan Smith")
    if is_abbreviated_initials_name(cur) and not is_abbreviated_initials_name(inc):
        return True
    # Rule 2: Replace placeholder Q-ID, "Player ...", or ALL-CAPS name
    if (
        re.fullmatch(r"[Qq][0-9]+", cur)
        or cur.startswith("Player ")
        or (cur == cur.upper() and any(ch.isalpha() for ch in cur) and inc != inc.upper())
    ):
        return True
    return False

