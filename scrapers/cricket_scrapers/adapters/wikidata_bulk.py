"""Wave C Bulk Wikidata CC0 Capture: Global Cricketer Registry (P2697/P2698), Schools (P69), Domestic/Clubs (P54), Honors (P166) & enwiki Sitelinks."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from ..cache import SnapshotCache
from ..http import MEDIAWIKI_API_URL, fetch_bytes, post_mediawiki_json_cached
from ..models import CompetitionSeasonMeta, Gender, HonorRecord, PersonRecord, PlayerSeasonAggregate
from ..normalize import (
    DIRECT_COUNTRY_ALIASES,
    is_valid_wikidata_qid,
    normalize_cricket_nationality,
    normalize_name,
    slugify,
    strip_diacritics,
)
from .wikidata_origins import (
    WIKIDATA_SPARQL_ENDPOINT,
    _clean_label,
    _parse_iso_dob,
)

# ---------------------------------------------------------------------------
# Wikidata P21 Gender QIDs, UK Constituent Nation QIDs & Label/School Guards
# ---------------------------------------------------------------------------

FEMALE_P21_QIDS: frozenset[str] = frozenset({"Q6581072", "Q1052281"})
MALE_P21_QIDS: frozenset[str] = frozenset({"Q6581097", "Q2449503"})

# Known upstream Wikidata label vandalism overrides (never silently merge homonyms).
KNOWN_VANDALIZED_WIKIDATA_LABELS: dict[str, str] = {
    "Q6847225": "Mike Hesson",  # English label/alias vandalized to 'Luke Ronchi' (enwiki=Mike Hesson, P2697=37472)
}

# Reject museums/galleries mislinked via P69 (do NOT exclude Hospital/Cathedral schools!).
_NON_SCHOOL_NAME_RE = re.compile(r"\b(?:museums?|galleries|gallery)\b", re.IGNORECASE)

UK_NATION_QID_MAP: dict[str, str] = {
    "Q21": "England",
    "Q22": "Scotland",
    "Q25": "Wales",
    "Q26": "Northern Ireland",
}

# ---------------------------------------------------------------------------
# Explicit P166 Cricket / Sporting Honor Allowlist (Zero Civilian/Military Pollution)
# ---------------------------------------------------------------------------

WIKIDATA_HONOR_SPECS: dict[str, tuple[str, str]] = {
    # wisden_five
    "Q3569447": ("wisden_five", "Wisden Cricketer of the Year"),
    "Q8027398": ("wisden_five", "Wisden Leading Cricketer in the World"),
    # hall_of_fame
    "Q3146533": ("hall_of_fame", "ICC Cricket Hall of Fame"),
    "Q2872159": ("hall_of_fame", "Australian Cricket Hall of Fame"),
    "Q109109361": ("hall_of_fame", "South Australian Sport Hall of Fame"),
    "Q141982419": ("hall_of_fame", "Sport Australia Hall of Fame"),
    "Q142065623": ("hall_of_fame", "Sport Australia Hall of Fame"),
    "Q141988504": ("hall_of_fame", "Legend of Australian Sport"),
    "Q15271575": ("hall_of_fame", "Sport Australia Hall of Fame"),
    "Q141982420": ("hall_of_fame", "Sport Australia Hall of Fame"),
    "Q42899572": ("hall_of_fame", "Fiji Sports Hall of Fame"),
    # icc_award (cricket & official national sporting excellence honors)
    "Q7526820": ("icc_award", "Sir Garfield Sobers Trophy"),
    "Q5969451": ("icc_award", "ICC Women's Cricketer of the Year"),
    "Q5969457": ("icc_award", "ICC World ODI XI"),
    "Q85211853": ("icc_award", "ICC Award"),
    "Q5184991": ("icc_award", "Cricket Writers' Club Young Cricketer of the Year"),
    "Q3540465": ("icc_award", "Walter Lawrence Trophy"),
    "Q671622": ("icc_award", "Arjuna Award"),
    "Q1860840": ("icc_award", "Major Dhyan Chand Khel Ratna Award"),
    "Q30133065": ("icc_award", "Padma Shri in Sports"),
    "Q141968767": ("icc_award", "Padma Bhushan in Sports"),
    "Q1649458": ("icc_award", "Australian Sports Medal"),
}

# ---------------------------------------------------------------------------
# P54 Non-Cricket & Meta-Entity Exclusion Gates + Canonical Slug Tables
# ---------------------------------------------------------------------------

EXCLUDED_P54_QIDS: frozenset[str] = frozenset({
    "Q6869173",  # National Counties umbrella list item
    "Q6570917",  # List of FC Karachi cricket teams
    "Q6473425",  # Lahore cricket teams meta-entity
    "Q7649505",  # Sussex county cricket teams meta-entity
    "Q6391970",  # Kent county cricket teams meta-entity
})

EXCLUDED_P54_SUBSTRINGS: tuple[str, ...] = (
    "football",
    "rugby",
    "f.c.",
    "a.f.c.",
    "r.f.c.",
    "rufc",
    "swans",
    "soccer",
    "hockey",
    "basketball",
    "netball",
    "baseball",
    "list of ",
    "county cricket teams",
    "national cricket team",
    "women's national cricket",
)

EXCLUDED_P54_EXACT_NAMES: frozenset[str] = frozenset({
    "england cricket team",
    "england women's cricket team",
    "west indies cricket team",
    "west indies women's cricket team",
    "ireland cricket team",
    "ireland women's cricket team",
    "scotland cricket team",
    "scotland women's cricket team",
    "wales cricket team",
    "wales women's cricket team",
    "australia cricket team",
    "australia women's cricket team",
    "india cricket team",
    "india women's cricket team",
    "pakistan cricket team",
    "pakistan women's cricket team",
    "new zealand cricket team",
    "new zealand women's cricket team",
    "south africa cricket team",
    "south africa women's cricket team",
    "sri lanka cricket team",
    "sri lanka women's cricket team",
    "bangladesh cricket team",
    "bangladesh women's cricket team",
    "zimbabwe cricket team",
    "zimbabwe women's cricket team",
    "afghanistan cricket team",
    "afghanistan women's cricket team",
    "rhodesia cricket team",
    # Major T20 franchises (covered by Cricsheet full_stats, never P54 roster_only)
    "mumbai indians",
    "chennai super kings",
    "royal challengers bangalore",
    "royal challengers bengaluru",
    "kolkata knight riders",
    "sunrisers hyderabad",
    "delhi capitals",
    "delhi daredevils",
    "rajasthan royals",
    "punjab kings",
    "kings xi punjab",
    "gujarat titans",
    "lucknow super giants",
    "melbourne stars",
    "melbourne renegades",
    "sydney sixers",
    "sydney thunder",
    "brisbane heat",
    "perth scorchers",
    "adelaide strikers",
    "hobart hurricanes",
    "lahore qalandars",
    "karachi kings",
    "islamabad united",
    "peshawar zalmi",
    "quetta gladiators",
    "multan sultans",
    "trinbago knight riders",
    "guyana amazon warriors",
    "barbados royals",
    "jamaica tallawahs",
    "st kitts and nevis patriots",
    "saint lucia kings",
})

# Canonical P54 tuple: (team_slug, team_name, team_type, country, competition_slug)
P54Spec = tuple[str, str, str, str, str | None]

# Exact Wikidata QID -> canonical team/competition mapping (aligns 100% with existing live DB slugs)
CANONICAL_P54_BY_QID: dict[str, P54Spec] = {
    # 18 English First-Class Counties (County Championship)
    "Q3177444": ("yorkshire", "Yorkshire", "county", "England", "county-championship"),
    "Q2725657": ("lancashire", "Lancashire", "county", "England", "county-championship"),
    "Q2725632": ("surrey", "Surrey", "county", "England", "county-championship"),
    "Q2725694": ("middlesex", "Middlesex", "county", "England", "county-championship"),
    "Q3195284": ("kent", "Kent", "county", "England", "county-championship"),
    "Q3058749": ("essex", "Essex", "county", "England", "county-championship"),
    "Q3489807": ("somerset", "Somerset", "county", "England", "county-championship"),
    "Q2725705": ("warwickshire", "Warwickshire", "county", "England", "county-championship"),
    "Q3126578": ("hampshire", "Hampshire", "county", "England", "county-championship"),
    "Q3505744": ("sussex", "Sussex", "county", "England", "county-championship"),
    "Q3344790": ("nottinghamshire", "Nottinghamshire", "county", "England", "county-championship"),
    "Q1788018": ("derbyshire", "Derbyshire", "county", "England", "county-championship"),
    "Q3229147": ("leicestershire", "Leicestershire", "county", "England", "county-championship"),
    "Q3344193": ("northamptonshire", "Northamptonshire", "county", "England", "county-championship"),
    "Q2725667": ("worcestershire", "Worcestershire", "county", "England", "county-championship"),
    "Q2735265": ("gloucestershire", "Gloucestershire", "county", "England", "county-championship"),
    "Q3107254": ("glamorgan", "Glamorgan", "county", "England", "county-championship"),
    "Q3041569": ("durham", "Durham", "county", "England", "county-championship"),
    # 6 Australian States + ACT (Sheffield Shield)
    "Q1136066": ("victoria", "Victoria", "domestic_state", "Australia", "sheffield-shield"),
    "Q1133545": ("tasmania", "Tasmania", "domestic_state", "Australia", "sheffield-shield"),
    "Q3589750": ("western-australia", "Western Australia", "domestic_state", "Australia", "sheffield-shield"),
    "Q2726598": ("south-australia", "South Australia", "domestic_state", "Australia", "sheffield-shield"),
    "Q3177241": ("new-south-wales", "New South Wales", "domestic_state", "Australia", "sheffield-shield"),
    "Q3590768": ("queensland", "Queensland", "domestic_state", "Australia", "sheffield-shield"),
    "Q4650877": ("act-comets", "ACT Comets", "domestic_state", "Australia", "sheffield-shield"),
    # Australian Women's National Cricket League (WNCL — list_a, women)
    "Q7927322": ("victorian-spirit", "Victorian Spirit", "domestic_state", "Australia", "womens-national-cricket-league"),
    "Q7270941": ("queensland-fire", "Queensland Fire", "domestic_state", "Australia", "womens-national-cricket-league"),
    "Q7687477": ("tasmanian-roar", "Tasmanian Roar", "domestic_state", "Australia", "womens-national-cricket-league"),
    "Q7011672": ("new-south-wales-breakers", "New South Wales Breakers", "domestic_state", "Australia", "womens-national-cricket-league"),
    # 6 New Zealand Major Associations (Plunket Shield)
    "Q5033711": ("canterbury", "Canterbury", "domestic_state", "New Zealand", "plunket-shield"),
    "Q7981556": ("wellington", "Wellington", "domestic_state", "New Zealand", "plunket-shield"),
    "Q7108364": ("otago", "Otago", "domestic_state", "New Zealand", "plunket-shield"),
    "Q4819579": ("auckland", "Auckland", "domestic_state", "New Zealand", "plunket-shield"),
    "Q5061000": ("central-districts", "Central Districts", "domestic_state", "New Zealand", "plunket-shield"),
    "Q154873": ("northern-districts", "Northern Districts", "domestic_state", "New Zealand", "plunket-shield"),
    # South Africa Provinces (CSA 4-Day Series)
    "Q4938923": ("boland", "Boland", "county", "South Africa", "csa-4-day-series"),
    "Q4944638": ("border", "Border", "county", "South Africa", "csa-4-day-series"),
    "Q5034669": ("cape-cobras", "Cape Cobras", "county", "South Africa", "csa-4-day-series"),
    "Q5289672": ("dolphins", "Dolphins", "county", "South Africa", "csa-4-day-series"),
    "Q9667644": ("titans", "Titans", "county", "South Africa", "csa-4-day-series"),
    "Q7988197": ("western-province", "Western Province", "county", "South Africa", "csa-4-day-series"),
    "Q7057337": ("north-west", "North West", "county", "South Africa", "csa-4-day-series"),
    "Q5527911": ("gauteng", "Gauteng", "county", "South Africa", "csa-4-day-series"),
    "Q5609604": ("northern-cape", "Northern Cape", "county", "South Africa", "csa-4-day-series"),
    "Q6449898": ("kwazulu-natal", "KwaZulu-Natal", "county", "South Africa", "csa-4-day-series"),
    "Q5330388": ("eastern-province", "Eastern Province", "county", "South Africa", "csa-4-day-series"),
    "Q7059344": ("northerns", "Northerns", "county", "South Africa", "csa-4-day-series"),
    "Q5500100": ("free-state", "Free State", "county", "South Africa", "csa-4-day-series"),
    "Q5330641": ("easterns", "Easterns", "county", "South Africa", "csa-4-day-series"),
    # West Indies First-Class Championship
    "Q5622770": ("guyana", "Guyana", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q3590248": ("jamaica", "Jamaica", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q3590581": ("leeward-islands", "Leeward Islands", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q2738932": ("trinidad-and-tobago", "Trinidad and Tobago", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q3590586": ("windward-islands", "Windward Islands", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q3590497": ("barbados", "Barbados", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q5150845": ("combined-campuses-and-colleges", "Combined Campuses and Colleges", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q5150864": ("combined-islands", "Combined Islands", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q19355675": ("british-guiana", "British Guiana", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    "Q5255165": ("demerara", "Demerara", "domestic_state", "West Indies", "west-indies-first-class-championship"),
    # Sri Lanka Major League Tournament
    "Q7524325": ("sinhalese-sports-club", "Sinhalese Sports Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    "Q7049258": ("nondescripts-cricket-club", "Nondescripts Cricket Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    "Q5149488": ("colts-cricket-club", "Colts Cricket Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    "Q5148011": ("colombo-cricket-club", "Colombo Cricket Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    "Q4928238": ("bloomfield-cricket-and-athletic-club", "Bloomfield Cricket and Athletic Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    "Q5097614": ("chilaw-marians-cricket-club", "Chilaw Marians Cricket Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    "Q5518907": ("galle-cricket-club", "Galle Cricket Club", "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament"),
    # Ireland Inter-Provincial Cup
    "Q28233034": ("leinster-lightning", "Leinster Lightning", "domestic_state", "Ireland", "ireland-inter-provincial-cup"),
    "Q28233036": ("north-west-warriors", "North West Warriors", "domestic_state", "Ireland", "ireland-inter-provincial-cup"),
    "Q30634606": ("munster-reds", "Munster Reds", "domestic_state", "Ireland", "ireland-inter-provincial-cup"),
    # English University & MCC Cricket
    "Q585149": ("marylebone-cricket-club", "Marylebone Cricket Club", "grade_club", "England", "english-university-and-mcc-cricket"),
    "Q949035": ("cambridge-university-cricket-club", "Cambridge University Cricket Club", "university", "England", "english-university-and-mcc-cricket"),
    "Q821330": ("oxford-university-cricket-club", "Oxford University Cricket Club", "university", "England", "english-university-and-mcc-cricket"),
    "Q6686164": ("loughborough-mcc-university", "Loughborough MCC University", "university", "England", "english-university-and-mcc-cricket"),
    "Q5316531": ("durham-mcc-university", "Durham MCC University", "university", "England", "english-university-and-mcc-cricket"),
    "Q6515815": ("leeds-bradford-mcc-universities", "Leeds/Bradford MCC Universities", "university", "England", "english-university-and-mcc-cricket"),
    "Q4971183": ("british-universities-cricket-team", "British Universities Cricket Team", "university", "England", "english-university-and-mcc-cricket"),
    "Q5038440": ("cardiff-mcc-university", "Cardiff MCC University", "university", "England", "english-university-and-mcc-cricket"),
    "Q5499843": ("free-foresters-cricket-club", "Free Foresters Cricket Club", "grade_club", "England", "english-university-and-mcc-cricket"),
    "Q5150893": ("combined-services-cricket-team", "Combined Services Cricket Team", "grade_club", "England", "english-university-and-mcc-cricket"),
    "Q4969483": ("british-army-cricket-team", "British Army Cricket Team", "grade_club", "England", "english-university-and-mcc-cricket"),
    # National A-Teams
    "Q22079863": ("cricket-australia-xi", "Cricket Australia XI", "a_team", "Australia", "national-a-tours"),
    "Q28454389": ("west-indies-b-cricket-team", "West Indies B Cricket Team", "a_team", "West Indies", "national-a-tours"),
    # Disambiguated Pakistan FC vs Indian Ranji Trophy QIDs
    "Q7125684": ("pakistan-railways-cricket-team", "Pakistan Railways cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
    "Q72576560": ("central-punjab-cricket-team", "Central Punjab cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
    "Q72853879": ("southern-punjab-pakistan-cricket-team", "Southern Punjab cricket team (Pakistan)", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
    "Q5953828": ("hyderabad-pakistan-cricket-team", "Hyderabad (Pakistan) cricket team", "domestic_state", "Pakistan", "pakistan-first-class-domestic"),
    "Q1705918": ("railways", "Railways", "domestic_state", "India", "ranji-trophy"),
    "Q1381858": ("hyderabad", "Hyderabad", "domestic_state", "India", "ranji-trophy"),
    "Q19577941": ("punjab", "Punjab", "domestic_state", "India", "ranji-trophy"),
}

# Pattern-based canonical mappings (lowercase substring -> canonical spec)
ENGLISH_FC_COUNTIES: dict[str, tuple[str, str]] = {
    "yorkshire county cricket": ("yorkshire", "Yorkshire"),
    "lancashire county cricket": ("lancashire", "Lancashire"),
    "surrey county cricket": ("surrey", "Surrey"),
    "middlesex county cricket": ("middlesex", "Middlesex"),
    "kent county cricket": ("kent", "Kent"),
    "essex county cricket": ("essex", "Essex"),
    "somerset county cricket": ("somerset", "Somerset"),
    "warwickshire county cricket": ("warwickshire", "Warwickshire"),
    "hampshire county cricket": ("hampshire", "Hampshire"),
    "sussex county cricket": ("sussex", "Sussex"),
    "nottinghamshire county cricket": ("nottinghamshire", "Nottinghamshire"),
    "derbyshire county cricket": ("derbyshire", "Derbyshire"),
    "leicestershire county cricket": ("leicestershire", "Leicestershire"),
    "northamptonshire county cricket": ("northamptonshire", "Northamptonshire"),
    "worcestershire county cricket": ("worcestershire", "Worcestershire"),
    "gloucestershire county cricket": ("gloucestershire", "Gloucestershire"),
    "glamorgan county cricket": ("glamorgan", "Glamorgan"),
    "durham county cricket": ("durham", "Durham"),
}

MINOR_COUNTY_PATTERNS: tuple[str, ...] = (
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
    "wales minor counties",
    "wales national county",
    "shropshire county cricket",
    "cumberland county cricket",
    "cumbria county cricket",
    "wiltshire county cricket",
    "herefordshire county cricket",
    "cornwall county cricket",
    "huntingdonshire county cricket",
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
)

AU_STATE_PATTERNS: dict[str, tuple[str, str]] = {
    "victoria cricket team": ("victoria", "Victoria"),
    "victorian bushrangers": ("victoria", "Victoria"),
    "tasmania cricket team": ("tasmania", "Tasmania"),
    "tasmanian tigers": ("tasmania", "Tasmania"),
    "western australia cricket team": ("western-australia", "Western Australia"),
    "western warriors": ("western-australia", "Western Australia"),
    "south australia cricket team": ("south-australia", "South Australia"),
    "new south wales cricket team": ("new-south-wales", "New South Wales"),
    "queensland cricket team": ("queensland", "Queensland"),
    "queensland bulls": ("queensland", "Queensland"),
    "act comets": ("act-comets", "ACT Comets"),
    "australian capital territory cricket": ("act-comets", "ACT Comets"),
}

AU_WNCL_PATTERNS: dict[str, tuple[str, str]] = {
    "victorian spirit": ("victorian-spirit", "Victorian Spirit"),
    "queensland fire": ("queensland-fire", "Queensland Fire"),
    "tasmanian roar": ("tasmanian-roar", "Tasmanian Roar"),
    "western australia women": ("western-australia-women", "Western Australia Women"),
    "south australia women": ("south-australia-women", "South Australia Women"),
    "act meteors": ("act-meteors", "ACT Meteors"),
    "new south wales breakers": ("new-south-wales-breakers", "New South Wales Breakers"),
}

NZ_ASSOC_PATTERNS: dict[str, tuple[str, str]] = {
    "canterbury cricket team": ("canterbury", "Canterbury"),
    "wellington cricket team": ("wellington", "Wellington"),
    "wellington firebirds": ("wellington", "Wellington"),
    "otago cricket team": ("otago", "Otago"),
    "otago volts": ("otago", "Otago"),
    "auckland cricket team": ("auckland", "Auckland"),
    "auckland aces": ("auckland", "Auckland"),
    "central districts cricket team": ("central-districts", "Central Districts"),
    "central districts stags": ("central-districts", "Central Districts"),
    "northern districts cricket team": ("northern-districts", "Northern Districts"),
    "northern districts men's cricket": ("northern-districts", "Northern Districts"),
}

SA_PROVINCE_PATTERNS: dict[str, tuple[str, str]] = {
    "boland cricket team": ("boland", "Boland"),
    "border cricket team": ("border", "Border"),
    "cape cobras": ("cape-cobras", "Cape Cobras"),
    "dolphins cricket team": ("dolphins", "Dolphins"),
    "knights cricket team": ("knights", "Knights"),
    "highveld lions": ("lions", "Lions"),
    "titans cricket team": ("titans", "Titans"),
    "western province cricket team": ("western-province", "Western Province"),
    "north west cricket team": ("north-west", "North West"),
    "kwazulu-natal inland": ("kwazulu-natal-inland", "KwaZulu-Natal Inland"),
    "kwazulu-natal cricket team": ("kwazulu-natal", "KwaZulu-Natal"),
    "limpopo cricket team": ("limpopo", "Limpopo"),
    "mpumalanga cricket team": ("mpumalanga", "Mpumalanga"),
    "gauteng cricket team": ("gauteng", "Gauteng"),
    "northern cape cricket team": ("northern-cape", "Northern Cape"),
    "eastern province cricket team": ("eastern-province", "Eastern Province"),
    "northerns cricket team": ("northerns", "Northerns"),
    "free state cricket team": ("free-state", "Free State"),
    "easterns cricket team": ("easterns", "Easterns"),
    "south western districts cricket": ("south-western-districts", "South Western Districts"),
    "warriors cricket team": ("warriors", "Warriors"),
    "transvaal cricket team": ("transvaal", "Transvaal"),
    "natal cricket team": ("natal", "Natal"),
    "orange free state cricket team": ("orange-free-state", "Orange Free State"),
}

WI_FC_PATTERNS: dict[str, tuple[str, str]] = {
    "guyana cricket team": ("guyana", "Guyana"),
    "jamaica cricket team": ("jamaica", "Jamaica"),
    "leeward islands cricket team": ("leeward-islands", "Leeward Islands"),
    "trinidad and tobago cricket team": ("trinidad-and-tobago", "Trinidad and Tobago"),
    "windward islands cricket team": ("windward-islands", "Windward Islands"),
    "barbados cricket team": ("barbados", "Barbados"),
    "combined campuses and colleges": ("combined-campuses-and-colleges", "Combined Campuses and Colleges"),
    "combined islands cricket team": ("combined-islands", "Combined Islands"),
    "british guiana cricket team": ("british-guiana", "British Guiana"),
    "demerara cricket team": ("demerara", "Demerara"),
}

# Ranji Trophy states canonicalized to existing Cricsheet SMAT short slugs
RANJI_STATE_MAP: dict[str, tuple[str, str]] = {
    "mumbai cricket team": ("mumbai", "Mumbai"),
    "bombay cricket team": ("mumbai", "Mumbai"),
    "delhi cricket team": ("delhi", "Delhi"),
    "karnataka cricket team": ("karnataka", "Karnataka"),
    "mysore cricket team": ("karnataka", "Karnataka"),
    "tamil nadu cricket team": ("tamil-nadu", "Tamil Nadu"),
    "madras cricket team": ("tamil-nadu", "Tamil Nadu"),
    "gujarat cricket team": ("gujarat", "Gujarat"),
    "saurashtra cricket team": ("saurashtra", "Saurashtra"),
    "vidarbha cricket team": ("vidarbha", "Vidarbha"),
    "punjab cricket team": ("punjab", "Punjab"),
    "bengal cricket team": ("bengal", "Bengal"),
    "baroda cricket team": ("baroda", "Baroda"),
    "maharashtra cricket team": ("maharashtra", "Maharashtra"),
    "haryana cricket team": ("haryana", "Haryana"),
    "hyderabad cricket team": ("hyderabad", "Hyderabad"),
    "uttar pradesh cricket team": ("uttar-pradesh", "Uttar Pradesh"),
    "rajasthan cricket team": ("rajasthan", "Rajasthan"),
    "madhya pradesh cricket team": ("madhya-pradesh", "Madhya Pradesh"),
    "railways cricket team": ("railways", "Railways"),
    "services cricket team": ("services", "Services"),
    "kerala cricket team": ("kerala", "Kerala"),
    "andhra cricket team": ("andhra", "Andhra"),
    "andhra pradesh cricket team": ("andhra", "Andhra"),
    "assam cricket team": ("assam", "Assam"),
    "jharkhand cricket team": ("jharkhand", "Jharkhand"),
    "odisha cricket team": ("odisha", "Odisha"),
    "orissa cricket team": ("odisha", "Odisha"),
    "himachal pradesh cricket team": ("himachal-pradesh", "Himachal Pradesh"),
    "jammu and kashmir cricket team": ("jammu-and-kashmir", "Jammu and Kashmir"),
    "goa cricket team": ("goa", "Goa"),
    "tripura cricket team": ("tripura", "Tripura"),
    "chhattisgarh cricket team": ("chhattisgarh", "Chhattisgarh"),
    "uttarakhand cricket team": ("uttarakhand", "Uttarakhand"),
    "chandigarh cricket team": ("chandigarh", "Chandigarh"),
    "puducherry cricket team": ("puducherry", "Puducherry"),
    "bihar cricket team": ("bihar", "Bihar"),
    "sikkim cricket team": ("sikkim", "Sikkim"),
}

# Preserve exported tuple name for backwards compatibility
RANJI_STATE_PATTERNS: tuple[str, ...] = tuple(RANJI_STATE_MAP.keys())

PAKISTAN_FC_PATTERNS: tuple[str, ...] = (
    "sindh cricket team",
    "balochistan cricket team",
    "khyber pakhtunkhwa cricket team",
    "central punjab cricket team",
    "southern punjab cricket team",
    "northern cricket team",
    "karachi cricket team",
    "karachi blues",
    "karachi whites",
    "lahore cricket team",
    "lahore lions",
    "lahore eagles",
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
    "zarai taraqiati bank limited cricket",
    "pakistan customs cricket",
    "pakistan railways cricket",
    "railways cricket team (pakistan)",
    "railways (pakistan) cricket team",
    "punjab cricket team (pakistan)",
    "hyderabad cricket team (pakistan)",
    "hyderabad (pakistan) cricket team",
    "water and power development authority cricket",
    "wapda cricket",
    "sui northern gas pipelines limited cricket",
    "united bank limited cricket",
    "khan research laboratories cricket",
)

SL_MLT_PATTERNS: dict[str, tuple[str, str]] = {
    "sinhalese sports club": ("sinhalese-sports-club", "Sinhalese Sports Club"),
    "nondescripts cricket club": ("nondescripts-cricket-club", "Nondescripts Cricket Club"),
    "colts cricket club": ("colts-cricket-club", "Colts Cricket Club"),
    "colombo cricket club": ("colombo-cricket-club", "Colombo Cricket Club"),
    "bloomfield cricket and athletic club": ("bloomfield-cricket-and-athletic-club", "Bloomfield Cricket and Athletic Club"),
    "chilaw marians cricket club": ("chilaw-marians-cricket-club", "Chilaw Marians Cricket Club"),
    "galle cricket club": ("galle-cricket-club", "Galle Cricket Club"),
    "tamil union cricket and athletic club": ("tamil-union-cricket-and-athletic-club", "Tamil Union Cricket and Athletic Club"),
    "moors sports club": ("moors-sports-club", "Moors Sports Club"),
    "ragama cricket club": ("ragama-cricket-club", "Ragama Cricket Club"),
    "badureliya sports club": ("badureliya-sports-club", "Badureliya Sports Club"),
    "burgher recreation club": ("burgher-recreation-club", "Burgher Recreation Club"),
    "panadura sports club": ("panadura-sports-club", "Panadura Sports Club"),
}

BANGLADESH_NCL_PATTERNS: tuple[str, ...] = (
    "dhaka division cricket team",
    "dhaka metropolis cricket team",
    "sylhet division cricket team",
    "rajshahi division cricket team",
    "barisal division cricket team",
    "khulna division cricket team",
    "chittagong division cricket team",
    "rangpur division cricket team",
)

ZIMBABWE_LOGAN_PATTERNS: tuple[str, ...] = (
    "mashonaland cricket team",
    "mashonaland eagles",
    "matabeleland cricket team",
    "matabeleland tuskers",
    "manicaland cricket team",
    "midlands cricket team",
    "mid west rhinos",
    "mountaineers cricket team",
    "southern rocks",
)

IRELAND_IP_PATTERNS: dict[str, tuple[str, str]] = {
    "leinster lightning": ("leinster-lightning", "Leinster Lightning"),
    "north west warriors": ("north-west-warriors", "North West Warriors"),
    "munster reds": ("munster-reds", "Munster Reds"),
    "northern knights": ("northern-knights", "Northern Knights"),
}

AFGHANISTAN_FC_PATTERNS: tuple[str, ...] = (
    "band-e-amir region",
    "mis ainak region",
    "amo region",
    "boost region",
    "speen ghar region",
)

ENGLISH_UNI_MCC_PATTERNS: dict[str, tuple[str, str, str]] = {
    "marylebone cricket club": ("marylebone-cricket-club", "Marylebone Cricket Club", "grade_club"),
    "cambridge university cricket club": ("cambridge-university-cricket-club", "Cambridge University Cricket Club", "university"),
    "oxford university cricket club": ("oxford-university-cricket-club", "Oxford University Cricket Club", "university"),
    "loughborough mcc university": ("loughborough-mcc-university", "Loughborough MCC University", "university"),
    "loughborough ucce": ("loughborough-mcc-university", "Loughborough MCC University", "university"),
    "durham mcc university": ("durham-mcc-university", "Durham MCC University", "university"),
    "durham ucce": ("durham-mcc-university", "Durham MCC University", "university"),
    "leeds/bradford mcc universities": ("leeds-bradford-mcc-universities", "Leeds/Bradford MCC Universities", "university"),
    "leeds bradford mcc": ("leeds-bradford-mcc-universities", "Leeds/Bradford MCC Universities", "university"),
    "british universities cricket team": ("british-universities-cricket-team", "British Universities Cricket Team", "university"),
    "cardiff mcc university": ("cardiff-mcc-university", "Cardiff MCC University", "university"),
    "cardiff ucce": ("cardiff-mcc-university", "Cardiff MCC University", "university"),
    "oxford mcc university": ("oxford-mcc-university", "Oxford MCC University", "university"),
    "oxford ucce": ("oxford-mcc-university", "Oxford MCC University", "university"),
    "cambridge mcc university": ("cambridge-mcc-university", "Cambridge MCC University", "university"),
    "cambridge ucce": ("cambridge-mcc-university", "Cambridge MCC University", "university"),
    "combined universities cricket team": ("combined-universities", "Combined Universities", "university"),
    "free foresters cricket club": ("free-foresters-cricket-club", "Free Foresters Cricket Club", "grade_club"),
    "combined services cricket team": ("combined-services-cricket-team", "Combined Services Cricket Team", "grade_club"),
    "british army cricket team": ("british-army-cricket-team", "British Army Cricket Team", "grade_club"),
}

A_TEAM_PATTERNS: tuple[str, ...] = (
    "india a cricket team",
    "australia a cricket team",
    "england lions",
    "england a cricket team",
    "new zealand a cricket team",
    "south africa a cricket team",
    "pakistan a cricket team",
    "pakistan shaheens",
    "west indies a cricket team",
    "west indies b cricket team",
    "sri lanka a cricket team",
    "bangladesh a cricket team",
    "afghanistan a cricket team",
    "zimbabwe a cricket team",
    "ireland wolves",
    "cricket australia xi",
)

# Note: "northern district" intentionally REMOVED (it misclassified NZ's Northern Districts!)
GRADE_CLUB_CANONICAL_MAP: dict[str, tuple[str, str, str, str | None]] = {
    "penrith district cricket club": ("penrith-cricket-club", "Penrith District Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "penrith cricket club": ("penrith-cricket-club", "Penrith District Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "st george district cricket club": ("st-george-cricket-club", "St George District Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "st george cricket club": ("st-george-cricket-club", "St George District Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "sutherland district cricket club": ("sutherland-cricket-club", "Sutherland District Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "sutherland cricket club": ("sutherland-cricket-club", "Sutherland District Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "fitzroy doncaster cricket club": ("fitzroy-doncaster-cc", "Fitzroy Doncaster Cricket Club", "Australia", "australian-premier-grade-cricket"),
    "sheffield collegiate cricket club": ("sheffield-collegiate-cc", "Sheffield Collegiate Cricket Club", "England", None),
}

GRADE_CLUB_KEYWORDS: tuple[str, ...] = (
    "district cricket club",
    "grade cricket",
    "premier cricket",
    "randwick petersham",
    "prahran cricket club",
    "box hill cricket club",
    "western suburbs district cricket",
    "sydney university cricket club",
    "university of queensland cricket club",
    "melbourne cricket club",
    "carlton cricket club",
    "northcote cricket club",
    "essendon cricket club",
    "subiaco floreat cricket club",
    "fremantle district cricket",
    "st kilda cricket club",
    "north sydney district cricket",
    "mosman cricket club",
    "manly warringah district cricket",
    "gordon district cricket",
    "bankstown district cricket",
    "parramatta district cricket",
    "eastern suburbs cricket club",
)

# Competition metadata registry (all P54 roster_only; format/gender overridden per-comp below when needed)
P54_COMPETITION_DEFS: dict[str, tuple[str, str, int, str, str]] = {
    "county-championship": ("County Championship", "County", 2, "England", "ECB"),
    "national-counties-championship": ("National Counties Championship", "Nat Counties", 3, "England", "NCCA"),
    "sheffield-shield": ("Sheffield Shield", "Shield", 2, "Australia", "Cricket Australia"),
    "womens-national-cricket-league": ("Women's National Cricket League", "WNCL", 2, "Australia", "Cricket Australia"),
    "plunket-shield": ("Plunket Shield", "Plunket", 2, "New Zealand", "NZC"),
    "csa-4-day-series": ("CSA 4-Day Domestic Series", "CSA 4-Day", 2, "South Africa", "CSA"),
    "west-indies-first-class-championship": ("West Indies Championship", "WI FC", 2, "West Indies", "CWI"),
    "ranji-trophy": ("Ranji Trophy", "Ranji", 2, "India", "BCCI"),
    "pakistan-first-class-domestic": ("Pakistan First-Class Domestic (Quaid-e-Azam Trophy)", "Pak FC", 2, "Pakistan", "PCB"),
    "sri-lanka-major-league-tournament": ("Sri Lanka Major League Tournament", "SL MLT", 2, "Sri Lanka", "SLC"),
    "bangladesh-national-cricket-league": ("Bangladesh National Cricket League", "NCL", 2, "Bangladesh", "BCB"),
    "zimbabwe-logan-cup": ("Logan Cup", "Logan Cup", 2, "Zimbabwe", "Zimbabwe Cricket"),
    "ireland-inter-provincial-cup": ("Ireland Inter-Provincial Series", "Inter-Pro", 2, "Ireland", "Cricket Ireland"),
    "afghanistan-first-class-domestic": ("Ahmad Shah Abdali 4-Day Tournament", "AFG FC", 2, "Afghanistan", "ACB"),
    "english-university-and-mcc-cricket": ("English University & MCC Cricket", "Uni & MCC", 3, "England", "MCC / ECB"),
    "national-a-tours": ("National 'A' Tours (India A, Australia A, England Lions, NZ A)", "A-Tours", 3, "Global", "ICC / National Boards"),
    "international-u19-cricket": ("International Under-19 Cricket", "Intl U19", 3, "Global", "ICC / National Boards"),
    "womens-international-u19-cricket": ("Women's International Under-19 Cricket", "W-Intl U19", 3, "Global", "ICC / National Boards"),
    "australian-premier-grade-cricket": ("Australian Premier / Grade Cricket", "Grade", 4, "Australia", "State Associations (NSW/VIC/QLD)"),
}

P54_COMPETITION_FORMAT_GENDER: dict[str, tuple[str, str]] = {
    "womens-national-cricket-league": ("list_a", "women"),
    "womens-international-u19-cricket": ("list_a", "women"),
    "ireland-inter-provincial-cup": ("list_a", "men"),
}


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class SchoolLink:
    cricinfo_id: str | None
    school_slug: str
    school_name: str
    team_type: str  # 'school' or 'university'
    country: str
    wikidata_qid: str | None = None


@dataclass(slots=True)
class ClubAffiliation:
    cricinfo_id: str | None
    team_slug: str
    team_name: str
    team_type: str
    country: str
    competition_slug: str | None = None
    wikidata_qid: str | None = None


@dataclass(slots=True)
class ExternalIdCollision:
    source_id: str
    external_id: str
    qids: list[str]
    names: list[str] = field(default_factory=list)


@dataclass(slots=True)
class BulkRegistrySweepResult:
    people: list[PersonRecord]
    collisions: list[ExternalIdCollision]
    enwiki_sitelinks: dict[str, str]
    p2697_sitelink_count: int
    p2698_only_sitelink_count: int
    p54_by_qid: dict[str, list[tuple[str, str]]]
    qid_to_cricinfo: dict[str, str]
    p106_only_sitelink_count: int = 0


# ---------------------------------------------------------------------------
# Hardened SPARQL Helper & Entity QID Utilities
# ---------------------------------------------------------------------------

def _extract_qid(uri_or_val: str | None) -> str | None:
    if not uri_or_val:
        return None
    tail = uri_or_val.strip().rsplit("/", 1)[-1].upper()
    return tail if is_valid_wikidata_qid(tail) else None


def _strip_enwiki_disambiguator(title: str | None) -> str | None:
    if not title:
        return None
    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", title.strip()).strip()
    return cleaned or None


def _run_sparql(
    query: str,
    cache: SnapshotCache,
    force: bool = False,
    timeout: int = 60,
    attempts: int = 4,
    pace_seconds: float = 0.25,
) -> list[dict[str, Any]]:
    url = f"{WIKIDATA_SPARQL_ENDPOINT}?format=json&query={urllib.parse.quote(query.strip())}"
    was_cached = (not force) and (cache.get(url, suffix=".json") is not None)
    last_err: Exception | None = None
    for attempt in range(attempts):
        try:
            raw = fetch_bytes(url, cache=cache, suffix=".json", force=force or (attempt > 0), timeout=timeout)
            payload = json.loads(raw.decode("utf-8"))
            if not was_cached and pace_seconds > 0:
                time.sleep(pace_seconds)
            return (payload.get("results") or {}).get("bindings") or []
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt + 1 < attempts:
                time.sleep(min(12.0, 2.0 * (2**attempt)))
    if last_err:
        raise last_err
    return []


def _chunk_sorted_qids(qids: Sequence[str] | set[str], chunk_size: int = 300) -> list[list[str]]:
    ordered = sorted({q for q in qids if is_valid_wikidata_qid(q)})
    return [ordered[i : i + chunk_size] for i in range(0, len(ordered), chunk_size)]


def _fetch_entity_labels(qids: set[str], cache: SnapshotCache, force: bool = False) -> dict[str, str]:
    """Fetch canonical @en -> @mul labels for any set of Wikidata QIDs in sorted 300-QID VALUES batches."""
    labels: dict[str, str] = {}
    for batch in _chunk_sorted_qids(qids, chunk_size=300):
        vals = " ".join(f"wd:{q}" for q in batch)
        query = f"""
        SELECT ?e ?eLabel WHERE {{
          VALUES ?e {{ {vals} }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
        }}
        """
        for row in _run_sparql(query, cache=cache, force=force):
            q = _extract_qid((row.get("e") or {}).get("value"))
            lbl = _clean_label((row.get("eLabel") or {}).get("value"))
            if q and lbl:
                labels[q] = lbl
    return labels


# ---------------------------------------------------------------------------
# Atomic enwiki Sitelinks Handoff File (.raw_cache/wikidata_enwiki_sitelinks.json)
# ---------------------------------------------------------------------------

def write_enwiki_sitelinks(
    cache_dir: str | Path,
    sitelinks: dict[str, str],
    p2697_count: int,
    p2698_only_count: int,
    p106_only_count: int = 0,
) -> Path:
    root = Path(cache_dir)
    root.mkdir(parents=True, exist_ok=True)
    target = root / "wikidata_enwiki_sitelinks.json"
    sorted_links = {q: sitelinks[q] for q in sorted(sitelinks.keys()) if is_valid_wikidata_qid(q) and sitelinks[q]}
    payload = {
        "schema_version": 1,
        "source": "wikidata_sparql",
        "license": "CC0-1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(sorted_links),
        "p2697_count": int(p2697_count),
        "p2698_only_count": int(p2698_only_count),
        "p106_only_count": int(p106_only_count),
        "sitelinks": sorted_links,
    }
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_enwiki_sitelinks(cache_dir: str | Path) -> dict[str, str]:
    target = Path(cache_dir) / "wikidata_enwiki_sitelinks.json"
    if not target.is_file():
        return {}
    data = json.loads(target.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("sitelinks"), dict):
        return {str(k): str(v) for k, v in data["sitelinks"].items() if is_valid_wikidata_qid(str(k)) and v}
    if isinstance(data, dict):
        return {str(k): str(v) for k, v in data.items() if is_valid_wikidata_qid(str(k)) and isinstance(v, str)}
    return {}


# ---------------------------------------------------------------------------
# Lean Timeout-Proof Global Cricketer Registry Sweep (P2697 + P2698-only)
# ---------------------------------------------------------------------------

def _select_best_label(
    qid: str,
    en_labels: dict[str, str],
    mul_labels: dict[str, str],
    enwiki_titles: dict[str, str],
) -> str | None:
    if qid in en_labels:
        cleaned = _strip_enwiki_disambiguator(en_labels[qid])
        if cleaned:
            return cleaned
    if qid in mul_labels:
        cleaned = _strip_enwiki_disambiguator(mul_labels[qid])
        if cleaned:
            return cleaned
    return _strip_enwiki_disambiguator(enwiki_titles.get(qid))


def _fetch_p54_lean(cache: SnapshotCache, force: bool = False) -> tuple[dict[str, list[tuple[str, str]]], dict[str, str]]:
    """Fetch lean P54 (team QIDs) for P2697 + P2698-only + P106-only cricketers and resolve distinct team labels in 300-QID batches."""
    q7a = """
    SELECT ?item ?cid ?team WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P2697 ?cid ;
            wdt:P54 ?team .
    }
    """
    q7b = """
    SELECT ?item ?team WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 ;
            wdt:P2698 ?ca ;
            wdt:P54 ?team .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
    }
    """
    q7c = """
    SELECT ?item ?team WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 ;
            wdt:P54 ?team .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
      FILTER NOT EXISTS { ?item wdt:P2698 [] . }
    }
    """
    raw_pairs: dict[str, set[str]] = {}
    qid_to_cid: dict[str, str] = {}
    all_team_qids: set[str] = set()

    for row in _run_sparql(q7a, cache=cache, force=force):
        item_q = _extract_qid((row.get("item") or {}).get("value"))
        team_q = _extract_qid((row.get("team") or {}).get("value"))
        cid = (row.get("cid") or {}).get("value", "").strip()
        if item_q and team_q:
            raw_pairs.setdefault(item_q, set()).add(team_q)
            all_team_qids.add(team_q)
            if cid and item_q not in qid_to_cid:
                qid_to_cid[item_q] = cid

    for q_extra in (q7b, q7c):
        for row in _run_sparql(q_extra, cache=cache, force=force):
            item_q = _extract_qid((row.get("item") or {}).get("value"))
            team_q = _extract_qid((row.get("team") or {}).get("value"))
            if item_q and team_q:
                raw_pairs.setdefault(item_q, set()).add(team_q)
                all_team_qids.add(team_q)

    team_labels = _fetch_entity_labels(all_team_qids, cache=cache, force=force)
    p54_by_qid: dict[str, list[tuple[str, str]]] = {}
    for item_q, tqids in raw_pairs.items():
        entries: list[tuple[str, str]] = []
        for tq in sorted(tqids):
            lbl = team_labels.get(tq)
            if lbl:
                entries.append((tq, lbl))
        if entries:
            p54_by_qid[item_q] = entries
    return p54_by_qid, qid_to_cid


def fetch_bulk_cricketer_registry(
    cache: SnapshotCache,
    existing_cricinfo_ids: set[str] | None = None,
    existing_db_context: dict[str, dict[str, Any]] | None = None,
    force: bool = False,
) -> BulkRegistrySweepResult:
    """
    Execute the timeout-proof lean Wikidata CC0 global cricketer registry sweep across ALL P2697,
    P2698-only, and P106=Q12299841-only verified human cricketers (~41.5k+ total).
    """
    known_cids = existing_cricinfo_ids or set()
    db_ctx = existing_db_context or {}

    # Q1a: P2697 core IDs + P2698 + P21 + isCricketer flag (NO labels -> ~1.1s)
    q1a = """
    SELECT ?item ?cid ?ca ?gender ?isCricketer WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P2697 ?cid .
      OPTIONAL { ?item wdt:P2698 ?ca . }
      OPTIONAL { ?item wdt:P21 ?gender . }
      OPTIONAL { ?item wdt:P106 wd:Q12299841 . BIND("1" AS ?isCricketer) }
    }
    """
    p2697_cids: dict[str, list[str]] = {}
    ca_by_qid: dict[str, list[str]] = {}
    gender_by_qid: dict[str, str] = {}
    is_cricketer_qids: set[str] = set()

    for row in _run_sparql(q1a, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        cid = (row.get("cid") or {}).get("value", "").strip()
        if not qid or not cid:
            continue
        cids_list = p2697_cids.setdefault(qid, [])
        if cid not in cids_list:
            cids_list.append(cid)
        ca = (row.get("ca") or {}).get("value", "").strip()
        if ca:
            ca_list = ca_by_qid.setdefault(qid, [])
            if ca not in ca_list:
                ca_list.append(ca)
        g_qid = _extract_qid((row.get("gender") or {}).get("value"))
        if g_qid and qid not in gender_by_qid:
            gender_by_qid[qid] = g_qid
        if (row.get("isCricketer") or {}).get("value") == "1":
            is_cricketer_qids.add(qid)

    # Filter P2697: require P106=Q12299841 OR already in live DB (keeps 19 young Cricsheet players, rejects umpires/admins)
    kept_p2697_qids: set[str] = {
        qid
        for qid, cids in p2697_cids.items()
        if qid in is_cricketer_qids or any(c in known_cids for c in cids)
    }

    # Q1b: P2697 labels with @en and @mul fallback
    q1b = """
    SELECT ?item ?label (LANG(?label) AS ?lang) WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P2697 [] ;
            rdfs:label ?label .
      FILTER(LANG(?label) IN ("en", "mul"))
    }
    """
    en_labels: dict[str, str] = {}
    mul_labels: dict[str, str] = {}
    for row in _run_sparql(q1b, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        lbl = _clean_label((row.get("label") or {}).get("value"))
        lang = (row.get("lang") or {}).get("value", "").strip().lower()
        if not qid or not lbl:
            continue
        if lang == "en":
            en_labels[qid] = lbl
        elif lang == "mul":
            mul_labels[qid] = lbl

    # Q2: P2698-only verified human cricketers (P31=Q5, P106=Q12299841, no P2697)
    q2 = """
    SELECT ?item ?ca ?gender ?label (LANG(?label) AS ?lang) WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 ;
            wdt:P2698 ?ca .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
      OPTIONAL { ?item wdt:P21 ?gender . }
      OPTIONAL {
        ?item rdfs:label ?label .
        FILTER(LANG(?label) IN ("en", "mul"))
      }
    }
    """
    kept_p2698_only_qids: set[str] = set()
    for row in _run_sparql(q2, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        ca = (row.get("ca") or {}).get("value", "").strip()
        if not qid or not ca or qid in kept_p2697_qids:
            continue
        kept_p2698_only_qids.add(qid)
        ca_list = ca_by_qid.setdefault(qid, [])
        if ca not in ca_list:
            ca_list.append(ca)
        g_qid = _extract_qid((row.get("gender") or {}).get("value"))
        if g_qid and qid not in gender_by_qid:
            gender_by_qid[qid] = g_qid
        lbl = _clean_label((row.get("label") or {}).get("value"))
        lang = (row.get("lang") or {}).get("value", "").strip().lower()
        if lbl:
            if lang == "en":
                en_labels[qid] = lbl
            elif lang == "mul":
                mul_labels[qid] = lbl

    # Q2c: P106=Q12299841-only verified human cricketers (no P2697 and no P2698)
    q2c = """
    SELECT ?item ?gender ?label (LANG(?label) AS ?lang) WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
      FILTER NOT EXISTS { ?item wdt:P2698 [] . }
      OPTIONAL { ?item wdt:P21 ?gender . }
      OPTIONAL {
        ?item rdfs:label ?label .
        FILTER(LANG(?label) IN ("en", "mul"))
      }
    }
    """
    kept_p106_only_qids: set[str] = set()
    for row in _run_sparql(q2c, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        if not qid or qid in kept_p2697_qids or qid in kept_p2698_only_qids:
            continue
        kept_p106_only_qids.add(qid)
        g_qid = _extract_qid((row.get("gender") or {}).get("value"))
        if g_qid and qid not in gender_by_qid:
            gender_by_qid[qid] = g_qid
        lbl = _clean_label((row.get("label") or {}).get("value"))
        lang = (row.get("lang") or {}).get("value", "").strip().lower()
        if lbl:
            if lang == "en":
                en_labels[qid] = lbl
            elif lang == "mul":
                mul_labels[qid] = lbl

    all_kept_qids = kept_p2697_qids | kept_p2698_only_qids | kept_p106_only_qids

    # Q3a, Q3b & Q3c: P569 DOB
    dob_by_qid: dict[str, Any] = {}
    for q_dob in (
        "SELECT ?item ?dob WHERE { ?item wdt:P2697 [] ; wdt:P569 ?dob . }",
        "SELECT ?item ?dob WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P2698 [] ; wdt:P569 ?dob . FILTER NOT EXISTS { ?item wdt:P2697 [] . } }",
        "SELECT ?item ?dob WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P569 ?dob . FILTER NOT EXISTS { ?item wdt:P2697 [] . } FILTER NOT EXISTS { ?item wdt:P2698 [] . } }",
    ):
        for row in _run_sparql(q_dob, cache=cache, force=force):
            qid = _extract_qid((row.get("item") or {}).get("value"))
            if not qid or qid not in all_kept_qids or qid in dob_by_qid:
                continue
            parsed = _parse_iso_dob((row.get("dob") or {}).get("value"))
            if parsed:
                dob_by_qid[qid] = parsed

    # Q4a, Q4b & Q4c_items: P19 birthplace QIDs
    place_by_qid: dict[str, str] = {}
    for q_p19 in (
        "SELECT ?item ?place WHERE { ?item wdt:P2697 [] ; wdt:P19 ?place . }",
        "SELECT ?item ?place WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P2698 [] ; wdt:P19 ?place . FILTER NOT EXISTS { ?item wdt:P2697 [] . } }",
        "SELECT ?item ?place WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P19 ?place . FILTER NOT EXISTS { ?item wdt:P2697 [] . } FILTER NOT EXISTS { ?item wdt:P2698 [] . } }",
    ):
        for row in _run_sparql(q_p19, cache=cache, force=force):
            qid = _extract_qid((row.get("item") or {}).get("value"))
            pq = _extract_qid((row.get("place") or {}).get("value"))
            if qid and pq and qid in all_kept_qids and qid not in place_by_qid:
                place_by_qid[qid] = pq

    # Q4c: Distinct P19 place metadata in sorted 300-QID VALUES batches
    distinct_places = set(place_by_qid.values())
    place_meta: dict[str, dict[str, str | None]] = {}
    uk_place_qids: set[str] = set()
    for batch in _chunk_sorted_qids(distinct_places, chunk_size=300):
        vals = " ".join(f"wd:{q}" for q in batch)
        q4c = f"""
        SELECT ?place ?placeLabel ?regionLabel ?country ?countryLabel WHERE {{
          VALUES ?place {{ {vals} }}
          OPTIONAL {{ ?place wdt:P131 ?region . }}
          OPTIONAL {{ ?place wdt:P17 ?country . }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
        }}
        """
        for row in _run_sparql(q4c, cache=cache, force=force):
            pq = _extract_qid((row.get("place") or {}).get("value"))
            if not pq:
                continue
            meta = place_meta.setdefault(pq, {"city": None, "region": None, "country_qid": None, "country": None})
            if not meta["city"]:
                meta["city"] = _clean_label((row.get("placeLabel") or {}).get("value"))
            if not meta["region"]:
                meta["region"] = _clean_label((row.get("regionLabel") or {}).get("value"))
            cq = _extract_qid((row.get("country") or {}).get("value"))
            clbl = _clean_label((row.get("countryLabel") or {}).get("value"))
            if cq == "Q145":
                uk_place_qids.add(pq)
            if cq and not meta["country_qid"]:
                meta["country_qid"] = cq
            if clbl and not meta["country"]:
                meta["country"] = clbl

    # Q4d: UK birthplace constituent country (P131* -> England/Scotland/Wales/Northern Ireland)
    uk_place_to_nation: dict[str, str] = {}
    for batch in _chunk_sorted_qids(uk_place_qids, chunk_size=300):
        vals = " ".join(f"wd:{q}" for q in batch)
        q4d = f"""
        SELECT ?place ?ukNation WHERE {{
          VALUES ?place {{ {vals} }}
          VALUES ?ukNation {{ wd:Q21 wd:Q22 wd:Q25 wd:Q26 }}
          ?place wdt:P131* ?ukNation .
        }}
        """
        for row in _run_sparql(q4d, cache=cache, force=force):
            pq = _extract_qid((row.get("place") or {}).get("value"))
            nq = _extract_qid((row.get("ukNation") or {}).get("value"))
            if pq and nq and nq in UK_NATION_QID_MAP and pq not in uk_place_to_nation:
                uk_place_to_nation[pq] = UK_NATION_QID_MAP[nq]

    # Q5a, Q5b & Q5c: P1532 (country for sport) & P27 (citizenship) QIDs
    p1532_by_qid: dict[str, list[str]] = {}
    p27_by_qid: dict[str, list[str]] = {}
    country_qids: set[str] = set()

    for q_p1532 in (
        "SELECT ?item ?c WHERE { ?item wdt:P2697 [] ; wdt:P1532 ?c . }",
        "SELECT ?item ?c WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P2698 [] ; wdt:P1532 ?c . FILTER NOT EXISTS { ?item wdt:P2697 [] . } }",
        "SELECT ?item ?c WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P1532 ?c . FILTER NOT EXISTS { ?item wdt:P2697 [] . } FILTER NOT EXISTS { ?item wdt:P2698 [] . } }",
    ):
        for row in _run_sparql(q_p1532, cache=cache, force=force):
            qid = _extract_qid((row.get("item") or {}).get("value"))
            cq = _extract_qid((row.get("c") or {}).get("value"))
            if qid and cq and qid in all_kept_qids:
                lst = p1532_by_qid.setdefault(qid, [])
                if cq not in lst:
                    lst.append(cq)
                country_qids.add(cq)

    for q_p27 in (
        "SELECT ?item ?c WHERE { ?item wdt:P2697 [] ; wdt:P27 ?c . }",
        "SELECT ?item ?c WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P2698 [] ; wdt:P27 ?c . FILTER NOT EXISTS { ?item wdt:P2697 [] . } }",
        "SELECT ?item ?c WHERE { ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 ; wdt:P27 ?c . FILTER NOT EXISTS { ?item wdt:P2697 [] . } FILTER NOT EXISTS { ?item wdt:P2698 [] . } }",
    ):
        for row in _run_sparql(q_p27, cache=cache, force=force):
            qid = _extract_qid((row.get("item") or {}).get("value"))
            cq = _extract_qid((row.get("c") or {}).get("value"))
            if qid and cq and qid in all_kept_qids:
                lst = p27_by_qid.setdefault(qid, [])
                if cq not in lst:
                    lst.append(cq)
                country_qids.add(cq)

    # Q5d: Distinct country labels (all ~135 countries in 1 batch)
    country_labels = _fetch_entity_labels(country_qids, cache=cache, force=force)

    # Q6a, Q6b & Q6c: enwiki sitelinks
    enwiki_sitelinks: dict[str, str] = {}
    p2697_sitelink_count = 0
    p2698_only_sitelink_count = 0
    p106_only_sitelink_count = 0

    q6a = """
    SELECT ?item ?title WHERE {
      ?item wdt:P2697 [] .
      ?article schema:about ?item ;
               schema:isPartOf <https://en.wikipedia.org/> ;
               schema:name ?title .
    }
    """
    for row in _run_sparql(q6a, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        title = (row.get("title") or {}).get("value", "").strip()
        if qid and title and qid in kept_p2697_qids and qid not in enwiki_sitelinks:
            enwiki_sitelinks[qid] = title
            p2697_sitelink_count += 1

    q6b = """
    SELECT ?item ?title WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 ;
            wdt:P2698 [] .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
      ?article schema:about ?item ;
               schema:isPartOf <https://en.wikipedia.org/> ;
               schema:name ?title .
    }
    """
    for row in _run_sparql(q6b, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        title = (row.get("title") or {}).get("value", "").strip()
        if qid and title and qid in kept_p2698_only_qids and qid not in enwiki_sitelinks:
            enwiki_sitelinks[qid] = title
            p2698_only_sitelink_count += 1

    q6c = """
    SELECT ?item ?title WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
      FILTER NOT EXISTS { ?item wdt:P2698 [] . }
      ?article schema:about ?item ;
               schema:isPartOf <https://en.wikipedia.org/> ;
               schema:name ?title .
    }
    """
    for row in _run_sparql(q6c, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        title = (row.get("title") or {}).get("value", "").strip()
        if qid and title and qid in kept_p106_only_qids and qid not in enwiki_sitelinks:
            enwiki_sitelinks[qid] = title
            p106_only_sitelink_count += 1

    # Q7: Lean P54 sports teams + distinct team labels (reused for BOTH nationality AND clubs!)
    p54_by_qid, qid_to_cid_p54 = _fetch_p54_lean(cache=cache, force=force)
    qid_to_cricinfo: dict[str, str] = {qid: cids[0] for qid, cids in p2697_cids.items() if cids}
    for qid, cid in qid_to_cid_p54.items():
        qid_to_cricinfo.setdefault(qid, cid)

    # Detect multi-QID external-ID collisions (P2697 & P2698) for explicit reporting + ERQ
    cid_to_qids: dict[str, list[str]] = {}
    ca_to_qids: dict[str, list[str]] = {}
    for qid in sorted(all_kept_qids):
        for cid in p2697_cids.get(qid, []):
            cid_to_qids.setdefault(cid, []).append(qid)
        for ca in ca_by_qid.get(qid, []):
            ca_to_qids.setdefault(ca, []).append(qid)

    collisions: list[ExternalIdCollision] = []
    for cid, qids_list in sorted(cid_to_qids.items()):
        if len(qids_list) > 1:
            collisions.append(
                ExternalIdCollision(
                    source_id="cricinfo_key",
                    external_id=cid,
                    qids=qids_list,
                    names=[_select_best_label(q, en_labels, mul_labels, enwiki_sitelinks) or q for q in qids_list],
                )
            )
    for ca, qids_list in sorted(ca_to_qids.items()):
        if len(qids_list) > 1:
            collisions.append(
                ExternalIdCollision(
                    source_id="cricketarchive_key",
                    external_id=ca,
                    qids=qids_list,
                    names=[_select_best_label(q, en_labels, mul_labels, enwiki_sitelinks) or q for q in qids_list],
                )
            )

    # Build PersonRecords deterministically
    people: list[PersonRecord] = []
    for qid in sorted(all_kept_qids):
        full_name = KNOWN_VANDALIZED_WIKIDATA_LABELS.get(qid) or _select_best_label(qid, en_labels, mul_labels, enwiki_sitelinks)
        if not full_name:
            continue

        cids = p2697_cids.get(qid, [])
        cas = ca_by_qid.get(qid, [])

        # Gather existing DB context (if any cricinfo/cricketarchive/wikidata matches)
        ctx: dict[str, Any] = db_ctx.get(qid, {})
        if not ctx:
            for c in cids:
                if f"ci:{c}" in db_ctx:
                    ctx = db_ctx[f"ci:{c}"]
                    break
        if not ctx:
            for ca in cas:
                if f"ca:{ca}" in db_ctx:
                    ctx = db_ctx[f"ca:{ca}"]
                    break

        g_qid = gender_by_qid.get(qid)
        gender: Gender = "men"
        gender_verified = False
        if g_qid in FEMALE_P21_QIDS:
            gender = "women"
            gender_verified = True
        elif g_qid in MALE_P21_QIDS:
            gender = "men"
            gender_verified = True

        pq = place_by_qid.get(qid)
        pmeta = place_meta.get(pq, {}) if pq else {}
        birth_city = pmeta.get("city")
        birth_region = pmeta.get("region")
        if birth_region and birth_city and birth_region.lower() == birth_city.lower():
            birth_region = None
        bp_uk_nation = uk_place_to_nation.get(pq) if pq else None
        bp_country = pmeta.get("country")

        p1532_lbls = [country_labels[c] for c in p1532_by_qid.get(qid, []) if c in country_labels]
        p27_lbls = [country_labels[c] for c in p27_by_qid.get(qid, []) if c in country_labels]
        p54_lbls = [lbl for _, lbl in p54_by_qid.get(qid, [])]

        nationality = normalize_cricket_nationality(
            existing_national_team_codes=ctx.get("national_team_codes", ()),
            p1532_values=p1532_lbls,
            p54_team_labels=p54_lbls,
            db_domestic_team_countries=ctx.get("db_domestic_countries", ()),
            db_domestic_team_slugs=ctx.get("db_domestic_slugs", ()),
            p27_values=p27_lbls,
            birthplace_uk_nation=bp_uk_nation,
            birthplace_country=bp_country,
            existing_nationality=ctx.get("existing_nationality"),
        )

        ext_ids: dict[str, str] = {"wikidata": qid}
        extra_ext: list[tuple[str, str]] = []
        if cids:
            ext_ids["cricinfo_key"] = cids[0]
            for extra_cid in cids[1:]:
                extra_ext.append(("cricinfo_key", extra_cid))
        if cas:
            ext_ids["cricketarchive_key"] = cas[0]
            for extra_ca in cas[1:]:
                extra_ext.append(("cricketarchive_key", extra_ca))

        dob = dob_by_qid.get(qid)
        people.append(
            PersonRecord(
                full_name=full_name,
                source_id="wikidata",
                nationality=nationality,
                gender=gender,
                birth_date=dob,
                birth_year=dob.year if dob else None,
                birth_city=birth_city,
                birth_region=birth_region,
                external_ids=ext_ids,
                source_url=f"https://www.wikidata.org/wiki/{qid}",
                extra_external_ids=extra_ext,
                gender_verified=gender_verified,
            )
        )

    return BulkRegistrySweepResult(
        people=people,
        collisions=collisions,
        enwiki_sitelinks=enwiki_sitelinks,
        p2697_sitelink_count=p2697_sitelink_count,
        p2698_only_sitelink_count=p2698_only_sitelink_count,
        p54_by_qid=p54_by_qid,
        qid_to_cricinfo=qid_to_cricinfo,
        p106_only_sitelink_count=p106_only_sitelink_count,
    )


# ---------------------------------------------------------------------------
# Expanded P69 Schools (Lean QID-only + 300-QID VALUES batches, P2697 + P2698 + P106-only)
# ---------------------------------------------------------------------------

def _classify_school_type(school_name: str) -> str:
    low = school_name.lower()
    if any(k in low for k in ("university", "institute of technology", "oxford", "cambridge", "loughborough")):
        return "university"
    return "school"


def fetch_bulk_schools(cache: SnapshotCache, force: bool = False) -> list[SchoolLink]:
    """
    Fetch Wikidata P69 (educated at) school/university links across P2697, P2698-only, and P106-only cricketers.
    Uses lean QID pairs + sorted 300-QID VALUES metadata batches (timeout-proof) and deterministically
    prefers secondary cricket schools over universities when a player lists both.
    """
    q_p2697 = """
    SELECT ?item ?cid ?school WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P2697 ?cid ;
            wdt:P69 ?school .
    }
    """
    q_p2698 = """
    SELECT ?item ?school WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 ;
            wdt:P2698 [] ;
            wdt:P69 ?school .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
    }
    """
    q_p106_only = """
    SELECT ?item ?school WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 ;
            wdt:P69 ?school .
      FILTER NOT EXISTS { ?item wdt:P2697 [] . }
      FILTER NOT EXISTS { ?item wdt:P2698 [] . }
    }
    """
    schools_by_item: dict[str, set[str]] = {}
    cid_by_item: dict[str, str] = {}
    all_school_qids: set[str] = set()

    for row in _run_sparql(q_p2697, cache=cache, force=force):
        iq = _extract_qid((row.get("item") or {}).get("value"))
        sq = _extract_qid((row.get("school") or {}).get("value"))
        cid = (row.get("cid") or {}).get("value", "").strip()
        if iq and sq:
            schools_by_item.setdefault(iq, set()).add(sq)
            all_school_qids.add(sq)
            if cid and iq not in cid_by_item:
                cid_by_item[iq] = cid

    for q_extra in (q_p2698, q_p106_only):
        for row in _run_sparql(q_extra, cache=cache, force=force):
            iq = _extract_qid((row.get("item") or {}).get("value"))
            sq = _extract_qid((row.get("school") or {}).get("value"))
            if iq and sq:
                schools_by_item.setdefault(iq, set()).add(sq)
                all_school_qids.add(sq)

    school_meta: dict[str, tuple[str, str]] = {}
    for batch in _chunk_sorted_qids(all_school_qids, chunk_size=300):
        vals = " ".join(f"wd:{q}" for q in batch)
        q_meta = f"""
        SELECT ?school ?schoolLabel ?countryLabel WHERE {{
          VALUES ?school {{ {vals} }}
          FILTER NOT EXISTS {{ ?school wdt:P31/wdt:P279* wd:Q33506 . }}
          OPTIONAL {{ ?school wdt:P17 ?country . }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
        }}
        """
        for row in _run_sparql(q_meta, cache=cache, force=force):
            sq = _extract_qid((row.get("school") or {}).get("value"))
            sname = _clean_label((row.get("schoolLabel") or {}).get("value"))
            if not sq or not sname:
                continue
            country = _clean_label((row.get("countryLabel") or {}).get("value")) or "Global"
            if sq not in school_meta:
                school_meta[sq] = (sname, country)

    links: list[SchoolLink] = []
    for iq in sorted(schools_by_item.keys()):
        candidates: list[tuple[bool, str, str, str, str]] = []
        for sq in schools_by_item[iq]:
            if sq not in school_meta:
                continue
            sname, country = school_meta[sq]
            if _NON_SCHOOL_NAME_RE.search(sname):
                continue
            t_type = _classify_school_type(sname)
            s_slug = slugify(sname)
            candidates.append((t_type == "university", s_slug, sname, t_type, country))
        if not candidates:
            continue
        candidates.sort(key=lambda c: (c[0], c[1]))
        _, s_slug, sname, t_type, country = candidates[0]
        links.append(
            SchoolLink(
                cricinfo_id=cid_by_item.get(iq),
                school_slug=s_slug,
                school_name=sname,
                team_type=t_type,
                country=country,
                wikidata_qid=iq,
            )
        )
    return links


# ---------------------------------------------------------------------------
# Expanded P166 Cricket & Sporting Honors (P2697 UNION P2698 UNION P106-only, Explicit Allowlist)
# ---------------------------------------------------------------------------

def fetch_bulk_honors(
    cache: SnapshotCache,
    cricinfo_to_cricsheet: dict[str, str],
    force: bool = False,
    qid_to_cricsheet: dict[str, str] | None = None,
) -> list[HonorRecord]:
    """
    Fetch verified cricket/sporting honors from Wikidata P166 across P2697, P2698, and P106-only cricketers
    using the explicit WIKIDATA_HONOR_SPECS allowlist (zero civilian/military/other-sport pollution).
    Emits wikidata_qid on every record so pre-2003 non-Cricsheet legends receive honors too.
    """
    award_values = " ".join(f"wd:{q}" for q in sorted(WIKIDATA_HONOR_SPECS.keys()))
    query = f"""
    SELECT ?item ?cid ?itemLabel ?award ?awardLabel ?when WHERE {{
      VALUES ?award {{ {award_values} }}
      {{
        ?item wdt:P2697 ?cid ;
              p:P166 ?stmt .
      }} UNION {{
        ?item wdt:P31 wd:Q5 ;
              wdt:P106 wd:Q12299841 ;
              wdt:P2698 ?ca ;
              p:P166 ?stmt .
        FILTER NOT EXISTS {{ ?item wdt:P2697 [] . }}
      }} UNION {{
        ?item wdt:P31 wd:Q5 ;
              wdt:P106 wd:Q12299841 ;
              p:P166 ?stmt .
        FILTER NOT EXISTS {{ ?item wdt:P2697 [] . }}
        FILTER NOT EXISTS {{ ?item wdt:P2698 [] . }}
      }}
      ?stmt ps:P166 ?award .
      OPTIONAL {{ ?stmt pq:P585 ?when . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
    }}
    """
    bindings = _run_sparql(query, cache=cache, force=force)
    qid_cs = qid_to_cricsheet or {}
    honors: list[HonorRecord] = []
    seen: set[tuple[str, str, str]] = set()

    for row in bindings:
        qid = _extract_qid((row.get("item") or {}).get("value"))
        cid = (row.get("cid") or {}).get("value", "").strip()
        award_qid = _extract_qid((row.get("award") or {}).get("value"))
        if not qid or not award_qid or award_qid not in WIKIDATA_HONOR_SPECS:
            continue
        honor_type, fallback_title = WIKIDATA_HONOR_SPECS[award_qid]
        hex_id = (cricinfo_to_cricsheet.get(cid) if cid else None) or qid_cs.get(qid)

        # Preserve exact Wikidata label format so existing 571 wisden_five rows deduplicate identically
        raw_title = _clean_label((row.get("awardLabel") or {}).get("value")) or fallback_title
        when_raw = (row.get("when") or {}).get("value", "")
        year = int(when_raw[:4]) if len(when_raw) >= 4 and when_raw[:4].isdigit() else None
        full_title = f"{raw_title}{f' ({year})' if year else ''}"

        dedup_key = (hex_id or qid, honor_type, full_title)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        pname = _clean_label((row.get("itemLabel") or {}).get("value")) or hex_id or qid
        honors.append(
            HonorRecord(
                cricsheet_id=hex_id,
                player_name=pname,
                honor_type=honor_type,
                title=full_title,
                year=year,
                team_or_nation="Global",
                source_id="wikidata",
                wikidata_qid=qid,
            )
        )
    return honors


# ---------------------------------------------------------------------------
# Expanded P54 Domestic/County/State/University/MCC/A-Team/U19/Grade Classifier
# ---------------------------------------------------------------------------

def classify_p54_team(team_qid: str | None, team_name: str) -> P54Spec | None:
    """
    Deterministically classify a Wikidata P54 team into canonical (slug, name, team_type, country, comp_slug).
    Returns None for non-cricket sports, meta-list items, national teams, and T20 franchises.
    """
    if team_qid and team_qid in EXCLUDED_P54_QIDS:
        return None
    cleaned = (team_name or "").strip()
    if not cleaned:
        return None
    low = cleaned.lower()

    if low in EXCLUDED_P54_EXACT_NAMES:
        return None
    if any(bad in low for bad in EXCLUDED_P54_SUBSTRINGS):
        return None

    # 1. Exact QID canonical table (aligns 100% with live DB slugs)
    if team_qid and team_qid in CANONICAL_P54_BY_QID:
        return CANONICAL_P54_BY_QID[team_qid]

    # 2. International U19 cricket teams (distinct from icc-u19-world-cup cohorts; women routed strictly to women's comp)
    if "under-19 cricket team" in low or "u19 cricket team" in low or "under 19 cricket team" in low:
        if "women" in low or "female" in low or "girls" in low:
            return (slugify(cleaned), cleaned, "u19_team", "Global", "womens-international-u19-cricket")
        return (slugify(cleaned), cleaned, "u19_team", "Global", "international-u19-cricket")

    # 3. 18 English First-Class Counties (short slugs matching Cricsheet)
    for pat, (cslug, cname) in ENGLISH_FC_COUNTIES.items():
        if pat in low:
            return (cslug, cname, "county", "England", "county-championship")

    # 4. English/Welsh National (Minor) Counties & County Boards
    if any(pat in low for pat in MINOR_COUNTY_PATTERNS):
        return (slugify(cleaned), cleaned, "county", "England", "national-counties-championship")

    # 5a. Australian Women's National Cricket League (WNCL — list_a, women)
    for pat, (cslug, cname) in AU_WNCL_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "Australia", "womens-national-cricket-league")

    # 5b. Australian Men's States (Sheffield Shield)
    for pat, (cslug, cname) in AU_STATE_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "Australia", "sheffield-shield")

    # 6. New Zealand Major Associations (Plunket Shield — fixes Northern Districts!)
    for pat, (cslug, cname) in NZ_ASSOC_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "New Zealand", "plunket-shield")

    # 7. South African Provinces (CSA 4-Day Series)
    for pat, (cslug, cname) in SA_PROVINCE_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "county", "South Africa", "csa-4-day-series")

    # 8. West Indies First-Class Championship
    for pat, (cslug, cname) in WI_FC_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "West Indies", "west-indies-first-class-championship")

    # 9. Pakistan First-Class Domestic (MUST precede RANJI_STATE_MAP so "Pakistan Railways",
    #    "Central Punjab", "Southern Punjab", and "Hyderabad (Pakistan)" never match Indian Ranji,
    #    while explicit "(India)" disambiguators like "Southern Punjab cricket team (India)" stay Indian!)
    if "(india)" not in low and any(pat in low for pat in PAKISTAN_FC_PATTERNS):
        return (slugify(cleaned), cleaned, "domestic_state", "Pakistan", "pakistan-first-class-domestic")

    # 10. Indian Ranji Trophy States (short slugs matching Cricsheet SMAT)
    for pat, (cslug, cname) in RANJI_STATE_MAP.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "India", "ranji-trophy")

    # 11. Sri Lanka Major League Tournament
    for pat, (cslug, cname) in SL_MLT_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "Sri Lanka", "sri-lanka-major-league-tournament")

    # 12. Bangladesh National Cricket League
    if any(pat in low for pat in BANGLADESH_NCL_PATTERNS):
        return (slugify(cleaned), cleaned, "domestic_state", "Bangladesh", "bangladesh-national-cricket-league")

    # 13. Zimbabwe Logan Cup
    if any(pat in low for pat in ZIMBABWE_LOGAN_PATTERNS):
        return (slugify(cleaned), cleaned, "domestic_state", "Zimbabwe", "zimbabwe-logan-cup")

    # 14. Ireland Inter-Provincial Cup
    for pat, (cslug, cname) in IRELAND_IP_PATTERNS.items():
        if pat in low:
            return (cslug, cname, "domestic_state", "Ireland", "ireland-inter-provincial-cup")

    # 15. Afghanistan First-Class Domestic
    if any(pat in low for pat in AFGHANISTAN_FC_PATTERNS):
        return (slugify(cleaned), cleaned, "domestic_state", "Afghanistan", "afghanistan-first-class-domestic")

    # 16. English University & MCC Cricket
    for pat, (cslug, cname, ttype) in ENGLISH_UNI_MCC_PATTERNS.items():
        if pat in low:
            return (cslug, cname, ttype, "England", "english-university-and-mcc-cricket")

    # 17. National A-Teams
    if any(pat in low for pat in A_TEAM_PATTERNS):
        return (slugify(cleaned), cleaned, "a_team", "Global", "national-a-tours")

    # 18. Canonical Grade Clubs (Penrith, St George, Sutherland, Fitzroy Doncaster, Sheffield Collegiate)
    for pat, (cslug, cname, country, comp_slug) in GRADE_CLUB_CANONICAL_MAP.items():
        if pat in low:
            return (cslug, cname, "grade_club", country, comp_slug)

    if "cricket" in low and any(kw in low for kw in GRADE_CLUB_KEYWORDS):
        return (slugify(cleaned), cleaned, "grade_club", "Australia", "australian-premier-grade-cricket")

    return None


def build_club_affiliations_from_p54(
    p54_by_qid: dict[str, list[tuple[str, str]]],
    qid_to_cricinfo: dict[str, str] | None = None,
) -> tuple[list[ClubAffiliation], list[CompetitionSeasonMeta], list[PlayerSeasonAggregate]]:
    """Classify pre-fetched P54 pairs into verified ClubAffiliations and roster_only CompetitionSeasonMeta."""
    q_to_ci = qid_to_cricinfo or {}
    affiliations: list[ClubAffiliation] = []
    seen_aff: set[tuple[str, str]] = set()
    players_by_comp: dict[str, set[str]] = {}

    for item_qid in sorted(p54_by_qid.keys()):
        cid = q_to_ci.get(item_qid)
        for team_qid, team_name in p54_by_qid[item_qid]:
            spec = classify_p54_team(team_qid, team_name)
            if spec is None:
                continue
            t_slug, t_name, t_type, country, comp_slug = spec
            key = (item_qid, t_slug)
            if key in seen_aff:
                continue
            seen_aff.add(key)
            if comp_slug:
                players_by_comp.setdefault(comp_slug, set()).add(item_qid)
            affiliations.append(
                ClubAffiliation(
                    cricinfo_id=cid,
                    team_slug=t_slug,
                    team_name=t_name,
                    team_type=t_type,
                    country=country,
                    competition_slug=comp_slug,
                    wikidata_qid=item_qid,
                )
            )

    metas: list[CompetitionSeasonMeta] = []
    for comp_slug, (comp_name, short_name, tier_level, country, body) in P54_COMPETITION_DEFS.items():
        if comp_slug not in players_by_comp and comp_slug not in {
            "ranji-trophy",
            "national-a-tours",
            "australian-premier-grade-cricket",
        }:
            continue
        comp_fmt, comp_gender = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
        metas.append(
            CompetitionSeasonMeta(
                competition_slug=comp_slug,
                competition_name=comp_name,
                short_name=short_name,
                format=comp_fmt,  # type: ignore[arg-type]
                gender=comp_gender,  # type: ignore[arg-type]
                tier_level=tier_level,
                country=country,
                governing_body=body,
                season_label="Career Roster (Wikidata)",
                season_start_year=2024,
                coverage_status="roster_only",
                source_id="wikidata",
                source_url="https://www.wikidata.org",
                players_tracked=len(players_by_comp.get(comp_slug, set())),
            )
        )

    return affiliations, metas, []


def fetch_bulk_domestic_and_clubs(
    cache: SnapshotCache,
    force: bool = False,
    p54_by_qid: dict[str, list[tuple[str, str]]] | None = None,
    qid_to_cricinfo: dict[str, str] | None = None,
) -> tuple[list[ClubAffiliation], list[CompetitionSeasonMeta], list[PlayerSeasonAggregate]]:
    """
    Fetch verified county, state, domestic, university, MCC, A-Team, U19, and grade-club affiliations
    via Wikidata P54 across P2697 and P2698-only cricketers. Recorded strictly with coverage_status='roster_only'
    and format='first_class' (zero fabricated statistics).
    """
    if p54_by_qid is None:
        p54_by_qid, qid_to_cricinfo = _fetch_p54_lean(cache=cache, force=force)
    return build_club_affiliations_from_p54(p54_by_qid, qid_to_cricinfo=qid_to_cricinfo)


# ---------------------------------------------------------------------------
# Backwards-Compatible Legacy Batch Fetcher (en,mul + normalized nationality)
# ---------------------------------------------------------------------------

def fetch_bio_batch_with_handedness(
    cricinfo_to_cricsheet: dict[str, str],
    cache: SnapshotCache,
    force: bool = False,
) -> list[PersonRecord]:
    """Batch-fetch QID, full name, DOB, birthplace, nationality, and handedness for up to 120 cricinfo IDs."""
    cleaned = [cid.strip() for cid in cricinfo_to_cricsheet.keys() if cid.strip().isdigit()]
    if not cleaned:
        return []
    values = " ".join(f'"{cid}"' for cid in cleaned)
    query = f"""
    SELECT ?item ?itemLabel ?cid ?dob ?birthPlaceLabel ?countryLabel ?handLabel WHERE {{
      VALUES ?cid {{ {values} }}
      ?item wdt:P2697 ?cid .
      OPTIONAL {{ ?item wdt:P569 ?dob . }}
      OPTIONAL {{ ?item wdt:P19 ?birthPlace . }}
      OPTIONAL {{ ?item wdt:P27 ?country . }}
      OPTIONAL {{ ?item wdt:P552 ?hand . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
    }}
    """
    bindings = _run_sparql(query, cache=cache, force=force)
    by_cid: dict[str, PersonRecord] = {}
    for row in bindings:
        cid = (row.get("cid") or {}).get("value", "").strip()
        hex_id = cricinfo_to_cricsheet.get(cid)
        qid = _extract_qid((row.get("item") or {}).get("value"))
        if not cid or not hex_id or not qid or cid in by_cid:
            continue
        hand_raw = (_clean_label((row.get("handLabel") or {}).get("value")) or "").lower()
        batting_hand: str | None = None
        if "left" in hand_raw:
            batting_hand = "Left-hand bat"
        elif "right" in hand_raw:
            batting_hand = "Right-hand bat"

        name = _clean_label((row.get("itemLabel") or {}).get("value")) or f"Player {cid}"
        raw_country = _clean_label((row.get("countryLabel") or {}).get("value"))
        nat = normalize_cricket_nationality(p27_values=[raw_country] if raw_country else ())
        by_cid[cid] = PersonRecord(
            full_name=name,
            source_id="wikidata",
            nationality=nat,
            birth_date=_parse_iso_dob((row.get("dob") or {}).get("value")),
            birth_city=_clean_label((row.get("birthPlaceLabel") or {}).get("value")),
            batting_hand=batting_hand,
            cricsheet_id=hex_id,
            external_ids={"wikidata": qid, "cricinfo": cid},
            source_url=f"https://www.wikidata.org/wiki/{qid}",
        )
    return list(by_cid.values())


# ---------------------------------------------------------------------------
# Wikidata CC0 Venue Country Enrichment (P3572 / Q1154710 / P641=Q5375)
# ---------------------------------------------------------------------------

# Generic venue names that must NEVER match on ground name alone without P3572 or (ground, city)
GENERIC_VENUE_NAMES: frozenset[str] = frozenset({
    "cricket ground",
    "sports ground",
    "county ground",
    "recreation ground",
    "the oval",
    "oval",
    "stadium",
    "park",
    "university oval",
    "university ground",
    "university cricket ground",
    "memorial park",
    "memorial ground",
    "station road",
    "victoria park",
    "albert park",
    "queens park",
    "rugby park",
    "windsor park",
    "central park",
    "jubilee park",
    "alexandra park",
    "coronation park",
    "king george park",
    "st george park",
    "college ground",
    "club ground",
    "national stadium",
    "national cricket stadium",
    "international cricket stadium",
    "central reserve",
    "sports complex",
    "cricket stadium",
    "sports stadium",
    "athletic ground",
    "municipal stadium",
    "municipal cricket ground",
    "cricket club ground",
    "gymkhana ground",
    "gymkhana club ground",
    "sports club",
    "cricket club",
    "police ground",
    "army ground",
    "high school ground",
    "secondary school ground",
    "city oval",
    "town oval",
    "main oval",
    "domain",
    "showground",
    "showgrounds",
    "no 1 oval",
    "no 2 oval",
    "ground 1",
    "ground 2",
    "field 1",
    "field 2",
})

_VENUE_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_venue_text(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = strip_diacritics(raw).lower().replace("'", "").replace("’", "")
    return _VENUE_NON_ALNUM_RE.sub(" ", cleaned).strip()


def _normalize_venue_country(raw: str | None) -> str | None:
    cleaned = _clean_label(raw)
    if not cleaned or cleaned.lower() == "unknown":
        return None
    return DIRECT_COUNTRY_ALIASES.get(cleaned, cleaned)


def fetch_bulk_venue_countries(
    cache: SnapshotCache,
    force: bool = False,
) -> list[dict[str, Any]]:
    """
    Fetch cricket venue -> country (P17) and locality (P131) mappings from Wikidata CC0
    via 3 separate cached SPARQL queries (avoiding combined UNION timeouts):
      1. P3572 (ESPNcricinfo playing ground ID)
      2. P31 = Q1154710 (cricket venue)
      3. P641 = Q5375 (cricket) & P31/P279* Q1076486 (sports venue)
    """
    queries = (
        """
        SELECT ?groundLabel ?countryLabel ?locLabel ?cid WHERE {
          ?ground wdt:P3572 ?cid ; wdt:P17 ?country .
          OPTIONAL { ?ground wdt:P131 ?loc . }
          SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
        }
        """,
        """
        SELECT ?groundLabel ?countryLabel ?locLabel WHERE {
          ?ground wdt:P31 wd:Q1154710 ; wdt:P17 ?country .
          OPTIONAL { ?ground wdt:P131 ?loc . }
          SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
        }
        """,
        """
        SELECT ?groundLabel ?countryLabel ?locLabel WHERE {
          ?ground wdt:P641 wd:Q5375 ; wdt:P31/wdt:P279* wd:Q1076486 ; wdt:P17 ?country .
          OPTIONAL { ?ground wdt:P131 ?loc . }
          SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
        }
        """,
    )
    bindings: list[dict[str, Any]] = []
    for query in queries:
        bindings.extend(_run_sparql(query, cache=cache, force=force))
    return bindings


def match_venues_to_wikidata_countries(
    db_venues: Sequence[dict[str, str | None]],
    bindings: Sequence[dict[str, Any]],
) -> dict[str, tuple[str, str | None]]:
    """
    Pure offline deterministic 4-tier matcher mapping DB venues to verified Wikidata countries
    (and optional city when venues.city IS NULL):
      Tier 1: Exact cricinfo_venue_id match via Wikidata P3572
      Tier 2: Normalized (ground_name_before_comma, city) match via (groundLabel, P131 locLabel)
      Tier 3: Normalized full venue.name match via groundLabel (>= 2 tokens, not generic)
      Tier 4: Normalized ground_name_before_comma match via groundLabel (>= 2 tokens, not generic)

    Enforces strict unanimity (len(countries) == 1) at every tier with zero fabrication and
    rejects any cross-country ambiguity.
    """
    by_cid: dict[str, set[str]] = {}
    cid_locs: dict[str, set[str]] = {}
    by_ground_loc: dict[tuple[str, str], set[str]] = {}
    by_ground: dict[str, set[str]] = {}
    ground_locs: dict[str, set[str]] = {}

    for row in bindings:
        country = _normalize_venue_country((row.get("countryLabel") or {}).get("value"))
        if not country:
            continue
        ground = _clean_label((row.get("groundLabel") or {}).get("value"))
        loc = _clean_label((row.get("locLabel") or {}).get("value"))
        if loc and _normalize_venue_text(loc) == _normalize_venue_text(country):
            loc = None
        cid = ((row.get("cid") or {}).get("value") or "").strip()

        if cid:
            by_cid.setdefault(cid, set()).add(country)
            if loc:
                cid_locs.setdefault(cid, set()).add(loc)

        norm_ground = _normalize_venue_text(ground)
        norm_loc = _normalize_venue_text(loc)
        if norm_ground:
            by_ground.setdefault(norm_ground, set()).add(country)
            if loc:
                ground_locs.setdefault(norm_ground, set()).add(loc)
            if norm_loc:
                by_ground_loc.setdefault((norm_ground, norm_loc), set()).add(country)

    updates: dict[str, tuple[str, str | None]] = {}
    for venue in db_venues:
        slug = (venue.get("slug") or "").strip()
        name = (venue.get("name") or "").strip()
        if not slug or not name:
            continue
        raw_city = (venue.get("city") or "").strip() or None
        raw_cid = (venue.get("cricinfo_venue_id") or "").strip()

        # Tier 1: Exact P3572 cricinfo_venue_id match
        if raw_cid and raw_cid in by_cid:
            countries = by_cid[raw_cid]
            if len(countries) == 1:
                matched_country = next(iter(countries))
                locs = cid_locs.get(raw_cid, set())
                opt_city = next(iter(locs)) if (not raw_city and len(locs) == 1) else None
                updates[slug] = (matched_country, opt_city)
            # If P3572 has >1 conflicting countries, reject cleanly without falling through
            continue

        ground_part = name.split(",", 1)[0].strip()
        ground_norm = _normalize_venue_text(ground_part)
        full_norm = _normalize_venue_text(name)
        city_for_match = raw_city
        if not city_for_match and "," in name:
            city_for_match = name.rsplit(",", 1)[-1].strip() or None
        city_norm = _normalize_venue_text(city_for_match)

        # Tier 2: Exact normalized (ground_name_before_comma, city)
        if ground_norm and city_norm and (ground_norm, city_norm) in by_ground_loc:
            countries = by_ground_loc[(ground_norm, city_norm)]
            if len(countries) == 1:
                updates[slug] = (next(iter(countries)), None)
            continue

        # Tier 3: Exact normalized full venue.name (>= 2 tokens, non-generic)
        if (
            full_norm
            and len(full_norm.split()) >= 2
            and full_norm not in GENERIC_VENUE_NAMES
            and full_norm in by_ground
        ):
            countries = by_ground[full_norm]
            if len(countries) == 1:
                matched_country = next(iter(countries))
                locs = ground_locs.get(full_norm, set())
                opt_city = next(iter(locs)) if (not raw_city and len(locs) == 1) else None
                updates[slug] = (matched_country, opt_city)
            continue

        # Tier 4: Exact normalized ground_name_before_comma (>= 2 tokens, non-generic)
        if (
            ground_norm
            and ground_norm != full_norm
            and len(ground_norm.split()) >= 2
            and ground_norm not in GENERIC_VENUE_NAMES
            and ground_norm in by_ground
        ):
            countries = by_ground[ground_norm]
            if len(countries) == 1:
                matched_country = next(iter(countries))
                locs = ground_locs.get(ground_norm, set())
                opt_city = next(iter(locs)) if (not raw_city and len(locs) == 1) else None
                updates[slug] = (matched_country, opt_city)

    return updates


# ---------------------------------------------------------------------------
# Targeted Milestone M8 Wikidata Delta Ingestion (Open CC0 + enwiki CC-BY-SA)
# ---------------------------------------------------------------------------

WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"

_NON_PLAYER_DELTA_DESC_RE = re.compile(
    r"\b(?:umpire|referee|commentator|journalist|coach|administrator|footballer|rugby|politician|actor|broadcaster|selector|manager|writer|author|surgeon|doctor|professor|historian|librarian|soldier|officer|priest|clergyman|lawyer|barrister|judge|architect|artist|musician|singer|heckler|barracker|spectator|mathematician|statistician|businessman|businessperson|entrepreneur|athletics|sprinter|runner|swimmer|boxer|cyclist)\b",
    re.IGNORECASE,
)
_NON_PLAYER_DELTA_P106_QIDS: frozenset[str] = frozenset({"Q2143894"})  # cricket umpire

ASSOCIATE_DELTA_TITLES: tuple[str, ...] = (
    "Iman Dozy",
    "Jan Hisgen",
    "Jawaid Iqbal (cricketer)",
    "Justin Donawa",
    "Crishan Kalugamage",
    "Scott van Breda",
    "Ronald Lutaaya",
    "Olipa Gerald",
    "Harinder Singh Sekhon",
    "Thomas William Kirkwood",
)

_LATIN_LABEL_LANGS: tuple[str, ...] = ("en", "mul", "fr", "de", "es", "nl", "pt", "it", "af", "da", "sv", "ca", "pl", "id", "ms", "vi")
_DELTA_DISAMBIG_RE = re.compile(r"\s*\([^)]*\)\s*$")
_QID_ONLY_RE = re.compile(r"^Q\d+$")


@dataclass(slots=True)
class WikidataDeltaResult:
    people: list[PersonRecord] = field(default_factory=list)
    new_enwiki_sitelinks: dict[str, str] = field(default_factory=dict)
    erq_candidates: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)


def _norm_enwiki_title(title: str) -> str:
    return re.sub(r"\s+", " ", (title or "").replace("_", " ").strip()).casefold()


def is_clean_p2697_delta_description(desc: str | None) -> bool:
    """Return True if an English Wikidata description does not mark a non-player role (umpire/coach/etc.)."""
    if not desc:
        return True
    return not bool(_NON_PLAYER_DELTA_DESC_RE.search(desc))


def _delta_claim_qids(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for stmt in claims.get(prop) or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, dict) and isinstance(dv.get("id"), str):
            q = dv["id"].strip().upper()
            if is_valid_wikidata_qid(q):
                out.append(q)
    return out


def _delta_claim_strings(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for stmt in claims.get(prop) or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, str) and dv.strip():
            out.append(dv.strip())
    return out


def _delta_pick_latin_name(qid: str, entity: dict[str, Any]) -> str | None:
    if qid in KNOWN_VANDALIZED_WIKIDATA_LABELS:
        return KNOWN_VANDALIZED_WIKIDATA_LABELS[qid]
    labels = entity.get("labels") or {}
    for lang in _LATIN_LABEL_LANGS:
        val = ((labels.get(lang) or {}).get("value") or "").strip()
        if val and not _QID_ONLY_RE.match(val):
            cleaned = _DELTA_DISAMBIG_RE.sub("", val).strip()
            if cleaned and any("a" <= ch.lower() <= "z" for ch in cleaned) and slugify(cleaned):
                return cleaned
    enwiki_title = ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("title")
    if isinstance(enwiki_title, str) and enwiki_title.strip():
        cleaned = _DELTA_DISAMBIG_RE.sub("", enwiki_title.strip()).strip()
        if cleaned and slugify(cleaned):
            return cleaned
    return None


def _resolve_enwiki_titles_to_qids(
    titles: Sequence[str],
    cache: SnapshotCache,
    *,
    force: bool = False,
) -> dict[str, str]:
    import hashlib
    out: dict[str, str] = {}
    ordered = sorted({t.strip() for t in titles if t and t.strip()})
    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        ck = f"wddelta:pp:{hashlib.sha256('|'.join(batch).encode('utf-8')).hexdigest()[:18]}"
        try:
            payload = post_mediawiki_json_cached(
                cache,
                ck,
                {
                    "action": "query",
                    "titles": "|".join(batch),
                    "prop": "pageprops",
                    "ppprop": "wikibase_item|disambiguation",
                    "redirects": "1",
                    "format": "json",
                    "formatversion": "2",
                },
                api_url=MEDIAWIKI_API_URL,
                force=force,
                pace_seconds=0.1,
            )
        except Exception:  # noqa: BLE001
            continue
        qobj = payload.get("query") or {}
        norm_map = {_norm_enwiki_title(n["from"]): str(n["to"]) for n in (qobj.get("normalized") or []) if "from" in n and "to" in n}
        redir_map: dict[str, str] = {}
        frag_sources: set[str] = set()
        for r in qobj.get("redirects") or []:
            if "from" in r and "to" in r:
                sn = _norm_enwiki_title(str(r["from"]))
                if r.get("tofragment"):
                    frag_sources.add(sn)
                else:
                    redir_map[sn] = str(r["to"])
        pages_by_title = {
            _norm_enwiki_title(str(p.get("title") or "")): p
            for p in (qobj.get("pages") or [])
            if p.get("title") and not p.get("missing")
        }
        for raw in batch:
            cur = raw
            hit_frag = False
            for _ in range(5):
                k = _norm_enwiki_title(cur)
                if k in frag_sources:
                    hit_frag = True
                    break
                if k in norm_map:
                    cur = norm_map[k]
                elif k in redir_map:
                    cur = redir_map[k]
                else:
                    break
            if hit_frag:
                continue
            p = pages_by_title.get(_norm_enwiki_title(cur))
            if not p:
                continue
            final_t = str(p.get("title") or "").strip()
            if final_t.lower().startswith("list of ") or final_t.lower().endswith(" squads"):
                continue
            pp = p.get("pageprops") or {}
            if "disambiguation" in pp:
                continue
            qid = str(pp.get("wikibase_item") or "").strip().upper()
            if is_valid_wikidata_qid(qid):
                out[final_t] = qid
    return out


def _fetch_infobox_cricketer_new_titles(
    cache: SnapshotCache,
    known_enwiki_sitelinks: dict[str, str],
    *,
    force: bool = False,
) -> list[str]:
    """Fetch enwiki Template:Infobox cricketer (+ redirects) transclusions not in cached sitelinks."""
    import hashlib
    known_norm = {_norm_enwiki_title(t) for t in known_enwiki_sitelinks.values()}
    templates = ["Template:Infobox cricketer"]
    try:
        redir_payload = post_mediawiki_json_cached(
            cache,
            "wddelta:infobox_redirs",
            {
                "action": "query",
                "titles": "Template:Infobox cricketer",
                "prop": "redirects",
                "rdnamespace": "10",
                "rdlimit": "500",
                "format": "json",
                "formatversion": "2",
            },
            api_url=MEDIAWIKI_API_URL,
            force=force,
            pace_seconds=0.1,
        )
        for p in (redir_payload.get("query") or {}).get("pages") or []:
            for r in p.get("redirects") or []:
                rt = str(r.get("title") or "").strip()
                if rt and rt not in templates:
                    templates.append(rt)
    except Exception:  # noqa: BLE001
        pass

    new_titles: set[str] = set()
    for tmpl in templates:
        eicontinue: str | None = None
        while True:
            params: dict[str, str] = {
                "action": "query",
                "list": "embeddedin",
                "eititle": tmpl,
                "einamespace": "0",
                "eilimit": "500",
                "format": "json",
                "formatversion": "2",
            }
            if eicontinue:
                params["eicontinue"] = eicontinue
            ei_token = f"{tmpl}|{eicontinue or ''}"
            ck = f"wddelta:ei:{hashlib.sha256(ei_token.encode('utf-8')).hexdigest()[:18]}"
            try:
                payload = post_mediawiki_json_cached(
                    cache, ck, params, api_url=MEDIAWIKI_API_URL, force=force, pace_seconds=0.12
                )
            except Exception:  # noqa: BLE001
                break
            for row in (payload.get("query") or {}).get("embeddedin") or []:
                title = str(row.get("title") or "").strip()
                if title and _norm_enwiki_title(title) not in known_norm:
                    new_titles.add(title)
            eicontinue = (payload.get("continue") or {}).get("eicontinue")
            if not eicontinue:
                break
    return sorted(new_titles)


def _fetch_delta_entities(
    qids: Sequence[str],
    cache: SnapshotCache,
    *,
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    ordered = sorted({q.upper() for q in qids if is_valid_wikidata_qid(q)})
    langs = "en|mul|hi|ur|mr|ta|bn|te|ml|kn|si|ne|pa|arz|fr|de|es|nl|pt|it|af|da|sv"
    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        url = (
            f"{WIKIDATA_API_URL}?action=wbgetentities&ids={'|'.join(batch)}"
            f"&props=claims|labels|descriptions|sitelinks&languages={langs}&format=json"
        )
        try:
            raw = fetch_bytes(url, cache=cache, suffix=".json", force=force, timeout=30)
            payload = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for qid, ent in (payload.get("entities") or {}).items():
            if isinstance(ent, dict) and "missing" not in ent:
                out[qid.upper()] = ent
    return out


def fetch_targeted_wikidata_delta(
    cache: SnapshotCache,
    *,
    existing_qids: set[str] | None = None,
    existing_cricinfo_ids: set[str] | None = None,
    existing_ca_ids: set[str] | None = None,
    existing_norm_dobs: dict[tuple[str, str], list[str]] | None = None,
    known_enwiki_sitelinks: dict[str, str] | None = None,
    associate_titles: Sequence[str] = ASSOCIATE_DELTA_TITLES,
    force: bool = False,
) -> WikidataDeltaResult:
    """
    Targeted Milestone M8 Wikidata/enwiki delta sweep covering 4 strictly filtered pools:
      1. Net-new enwiki Template:Infobox cricketer transclusions (P31=Q5 + player signal).
      2. P2697 humans lacking P106=Q12299841 (strictly excluding umpires/coaches/admins/etc.).
      3. P106=Q12299841 humans lacking en/mul labels (strict P2697/P2698/DOB+name dedup -> ERQ).
      4. Associate category titles verified via wbgetentities (P31=Q5 + player signal).
    """
    res = WikidataDeltaResult()
    known_q = {q.upper() for q in (existing_qids or set())}
    known_ci = set(existing_cricinfo_ids or set())
    known_ca = set(existing_ca_ids or set())
    known_nd = dict(existing_norm_dobs or {})
    known_sl = dict(known_enwiki_sitelinks or {})

    pool_by_qid: dict[str, str] = {}
    enwiki_by_qid: dict[str, str] = {}

    # Pool 1: net-new Template:Infobox cricketer transclusions
    ib_new_titles = _fetch_infobox_cricketer_new_titles(cache, known_sl, force=force)
    ib_title_to_qid = _resolve_enwiki_titles_to_qids(ib_new_titles, cache, force=force)
    for title, qid in ib_title_to_qid.items():
        if qid not in known_q:
            pool_by_qid.setdefault(qid, "infobox_new")
            enwiki_by_qid.setdefault(qid, title)
    res.stats["infobox_new_titles"] = len(ib_new_titles)
    res.stats["infobox_unseen_qids"] = sum(1 for v in pool_by_qid.values() if v == "infobox_new")

    # Pool 2: P2697 without P106=Q12299841
    q_p2697_no_p106 = """
    SELECT ?item ?cid WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P2697 ?cid .
      FILTER NOT EXISTS { ?item wdt:P106 wd:Q12299841 . }
    }
    """
    p2697_candidates = 0
    for row in _run_sparql(q_p2697_no_p106, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        if qid and qid not in known_q:
            if qid not in pool_by_qid:
                pool_by_qid[qid] = "p2697_no_p106"
                p2697_candidates += 1
    res.stats["p2697_no_p106_unseen"] = p2697_candidates

    # Pool 3: P106=Q12299841 lacking en/mul labels
    q_p106_non_en = """
    SELECT ?item WHERE {
      ?item wdt:P31 wd:Q5 ;
            wdt:P106 wd:Q12299841 .
      FILTER NOT EXISTS {
        ?item rdfs:label ?label .
        FILTER(LANG(?label) IN ("en", "mul"))
      }
    }
    """
    p106_candidates = 0
    for row in _run_sparql(q_p106_non_en, cache=cache, force=force):
        qid = _extract_qid((row.get("item") or {}).get("value"))
        if qid and qid not in known_q:
            if qid not in pool_by_qid:
                pool_by_qid[qid] = "p106_non_en"
                p106_candidates += 1
    res.stats["p106_non_en_unseen"] = p106_candidates

    # Pool 4: Associate category titles from exp_gap_modern §1.5A
    assoc_title_to_qid = _resolve_enwiki_titles_to_qids(associate_titles, cache, force=force)
    assoc_candidates = 0
    for title, qid in assoc_title_to_qid.items():
        if qid not in known_q:
            if qid not in pool_by_qid:
                pool_by_qid[qid] = "associate_cat"
                assoc_candidates += 1
            enwiki_by_qid.setdefault(qid, title)
    res.stats["associate_unseen"] = assoc_candidates

    if not pool_by_qid:
        return res

    entities = _fetch_delta_entities(sorted(pool_by_qid.keys()), cache=cache, force=force)
    country_qids: set[str] = set()
    for qid, ent in entities.items():
        claims = ent.get("claims") or {}
        country_qids.update(_delta_claim_qids(claims, "P1532"))
        country_qids.update(_delta_claim_qids(claims, "P27"))
    country_labels = _fetch_entity_labels(country_qids, cache=cache, force=force) if country_qids else {}

    seen_new_ci: set[str] = set()
    seen_new_ca: set[str] = set()
    seen_new_nd: set[tuple[str, str]] = set()

    for qid in sorted(pool_by_qid.keys()):
        pool = pool_by_qid[qid]
        ent = entities.get(qid)
        if not ent:
            res.stats[f"{pool}_missing_ent"] = res.stats.get(f"{pool}_missing_ent", 0) + 1
            continue
        claims = ent.get("claims") or {}
        if "Q5" not in set(_delta_claim_qids(claims, "P31")):
            res.stats[f"{pool}_rej_non_human"] = res.stats.get(f"{pool}_rej_non_human", 0) + 1
            continue
        p106 = set(_delta_claim_qids(claims, "P106"))
        p2697 = _delta_claim_strings(claims, "P2697")
        p2698 = _delta_claim_strings(claims, "P2698")
        en_desc = ((ent.get("descriptions") or {}).get("en") or {}).get("value")

        if pool == "p2697_no_p106":
            if not p2697 or (p106 & _NON_PLAYER_DELTA_P106_QIDS):
                res.stats["p2697_no_p106_rej_p106"] = res.stats.get("p2697_no_p106_rej_p106", 0) + 1
                continue
            if not is_clean_p2697_delta_description(en_desc):
                res.stats["p2697_no_p106_rej_desc"] = res.stats.get("p2697_no_p106_rej_desc", 0) + 1
                continue
        elif pool in ("infobox_new", "associate_cat"):
            if "Q12299841" not in p106 and not p2697 and not p2698:
                res.stats[f"{pool}_rej_no_player_signal"] = res.stats.get(f"{pool}_rej_no_player_signal", 0) + 1
                continue
            if "Q12299841" not in p106 and ((p106 & _NON_PLAYER_DELTA_P106_QIDS) or not is_clean_p2697_delta_description(en_desc)):
                res.stats[f"{pool}_rej_non_player_desc"] = res.stats.get(f"{pool}_rej_non_player_desc", 0) + 1
                continue
        elif pool == "p106_non_en":
            if "Q12299841" not in p106:
                continue

        full_name = _delta_pick_latin_name(qid, ent)
        if not full_name:
            res.stats[f"{pool}_skip_no_latin_name"] = res.stats.get(f"{pool}_skip_no_latin_name", 0) + 1
            continue

        dob = None
        for stmt in claims.get("P569") or []:
            dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if isinstance(dv, dict) and int(dv.get("precision") or 0) >= 11:
                parsed = _parse_iso_dob(str(dv.get("time") or ""))
                if parsed:
                    dob = parsed
                    break

        norm = normalize_name(full_name)
        dob_key = (norm, dob.isoformat()) if (norm and dob) else None

        # Strict dedup against existing DB external IDs & (normalized_name, DOB) -> queue in ERQ, never duplicate!
        ci_dup = any(c in known_ci or c in seen_new_ci for c in p2697)
        ca_dup = any(c in known_ca or c in seen_new_ca for c in p2698)
        nd_cands = known_nd.get(dob_key, []) if dob_key else []
        nd_dup = bool(dob_key and (nd_cands or dob_key in seen_new_nd))
        if ci_dup or ca_dup or nd_dup:
            reason_parts = []
            if ci_dup:
                reason_parts.append(f"cricinfo={p2697}")
            if ca_dup:
                reason_parts.append(f"ca={p2698}")
            if nd_dup:
                reason_parts.append(f"norm_dob={dob_key}")
            res.erq_candidates.append(
                {
                    "source_id": "wikidata",
                    "external_id": qid,
                    "raw_name": full_name,
                    "candidate_person_ids": nd_cands,
                    "match_score": 0.95 if (ci_dup or ca_dup) else 0.9,
                    "notes": f"m8_delta_dup_guard ({pool}): {', '.join(reason_parts)}",
                }
            )
            res.stats[f"{pool}_erq_dedup"] = res.stats.get(f"{pool}_erq_dedup", 0) + 1
            continue

        p21 = set(_delta_claim_qids(claims, "P21"))
        gender: Gender = "men"
        gender_verified = False
        if p21 & FEMALE_P21_QIDS:
            gender = "women"
            gender_verified = True
        elif p21 & MALE_P21_QIDS:
            gender = "men"
            gender_verified = True

        p1532_lbls = [country_labels[c] for c in _delta_claim_qids(claims, "P1532") if c in country_labels]
        p27_lbls = [country_labels[c] for c in _delta_claim_qids(claims, "P27") if c in country_labels]
        nationality = normalize_cricket_nationality(
            p1532_values=p1532_lbls,
            p27_values=p27_lbls,
        )

        ext_ids: dict[str, str] = {"wikidata": qid}
        extra_ext: list[tuple[str, str]] = []
        if p2697:
            ext_ids["cricinfo_key"] = p2697[0]
            seen_new_ci.update(p2697)
            for extra_cid in p2697[1:]:
                extra_ext.append(("cricinfo_key", extra_cid))
        if p2698:
            ext_ids["cricketarchive_key"] = p2698[0]
            seen_new_ca.update(p2698)
            for extra_ca in p2698[1:]:
                extra_ext.append(("cricketarchive_key", extra_ca))
        if dob_key:
            seen_new_nd.add(dob_key)

        enwiki_t = enwiki_by_qid.get(qid) or ((ent.get("sitelinks") or {}).get("enwiki") or {}).get("title")
        if isinstance(enwiki_t, str) and enwiki_t.strip():
            res.new_enwiki_sitelinks[qid] = enwiki_t.strip()

        res.people.append(
            PersonRecord(
                full_name=full_name,
                source_id="wikidata",
                nationality=nationality,
                gender=gender,
                birth_date=dob,
                birth_year=dob.year if dob else None,
                external_ids=ext_ids,
                source_url=f"https://www.wikidata.org/wiki/{qid}",
                extra_external_ids=extra_ext,
                gender_verified=gender_verified,
            )
        )
        res.stats[f"{pool}_emitted"] = res.stats.get(f"{pool}_emitted", 0) + 1

    return res


