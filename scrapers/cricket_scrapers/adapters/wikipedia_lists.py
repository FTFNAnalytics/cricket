"""
English Wikipedia Team Cricketer Lists & Tournament Squads Harvester (CC-BY-SA 4.0).

Discovers and parses:
  - Track A: All team/county/state/MCC/university/national cricketer list pages under
    Category:Lists of cricketers, Category:Lists of English county cricketers, and
    Category:Lists of women cricketers (both bullet lists and wikitables).
  - Track B: Tournament & domestic squad pages (Ranji, County, Shield, World Cups, U19,
    franchise & associate squads).

Identity resolution is strictly deterministic:
  1. Blue-linked Wikipedia articles resolve via batched MediaWiki `pageprops` (`wikibase_item`)
     with disambiguation rejection, followed by Wikidata `wbgetentities` human-cricketer
     verification (`P31=Q5` + `P106=Q12299841` / `P2697` / `P2698` / `(cricketer)` title).
     Newly discovered QIDs are also merged into `.raw_cache/wikidata_enwiki_sitelinks.json`
     so `wikipedia-infobox` harvests their full career totals and roles.
  2. Redlinked and unlinked dated historical cricketers on official Track A team lists
     (`1801 <= year <= current year`) pass strict human-name validation and era-aware homonym checks
     (never silently merging homonyms), receive deterministic `wikipedia_lists` external IDs,
     and are stored with explicit `coverage_status='roster_only'` (`matches=0`) stints.

License: CC-BY-SA 4.0 (attributed in `sources.id = 'wikipedia_lists'`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
import json
import re
from typing import Any, Sequence
import urllib.parse

from ..cache import SnapshotCache
from ..http import MEDIAWIKI_API_URL, fetch_bytes, post_mediawiki_json_cached
from ..models import CompetitionSeasonMeta, CricketFormat, Gender, PersonRecord, PlayerRole, PlayerSeasonAggregate
from ..normalize import (
    CANONICAL_CRICKET_NATIONS,
    canonicalize_infobox_country,
    is_valid_wikidata_qid,
    normalize_name,
    slugify,
)
from .wikidata_bulk import (
    FEMALE_P21_QIDS,
    MALE_P21_QIDS,
    P54_COMPETITION_DEFS,
    P54_COMPETITION_FORMAT_GENDER,
    classify_p54_team,
    load_enwiki_sitelinks,
    write_enwiki_sitelinks,
)

WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"

ROOT_LIST_CATEGORIES: tuple[str, ...] = (
    "Category:Lists of cricketers",
    "Category:Lists of cricketers by nationality",
    "Category:Lists of English cricketers",
    "Category:Lists of Marylebone Cricket Club cricketers",
    "Category:Lists of Indian cricketers by state or union territory",
    "Category:Lists of Australian cricketers",
    "Category:Lists of Twenty20 cricketers",
    "Category:Lists of women cricketers",
)

SQUAD_SEARCH_QUERIES: tuple[str, ...] = (
    'intitle:"squads" cricket',
    'intitle:"Ranji Trophy" squads',
    'intitle:"Premier League" cricket squads',
    'intitle:"World Cup squads" cricket',
    'intitle:"T20" squads cricket',
    'intitle:"Super League squads"',
    'intitle:"Big Bash League" squads',
    'intitle:"Pakistan Super League" squads',
    'intitle:"Caribbean Premier League" squads',
    'intitle:"Bangladesh Premier League" squads',
    'intitle:"Lanka Premier League" squads',
    'intitle:"SA20" squads',
    'intitle:"ILT20" squads',
    'intitle:"Major League Cricket" squads',
    'intitle:"Nepal Premier League" squads',
    'intitle:"Women\'s Premier League" squads',
    'intitle:"The Hundred" squads',
    'intitle:"Syed Mushtaq Ali Trophy" squads',
    'intitle:"players draft" cricket',
    'intitle:"List of" "Cricket Club" players',
    'intitle:"List of" "Cricket Board" "List A players"',
    'intitle:"List of" "List A players"',
    'intitle:"List of" "MCCU" players',
    'intitle:"List of" "Leeds/Bradford MCCU"',
    'intitle:"List of" "Sialkot" cricketers',
)

EXCLUDED_LIST_TITLE_TOKENS: tuple[str, ...] = (
    "centur",
    "wicket",
    "record",
    "umpire",
    "commentator",
    "family",
    "families",
    "twin",
    "brother",
    "murder",
    "killed",
    "died",
    "tallest",
    "oldest",
    "youngest",
    "award",
    "hat-trick",
    "partnership",
    "score",
    "dismissal",
    "duck",
    "sixes",
    "captains' walk",
    "grounds",
    "stadium",
    "venue",
    "series",
    "tour",
    "seasons",
    "trophies",
    "cups",
    "matches",
    "test match",
    "one day",
    "world cup",
    "hall of fame",
    "wisden",
    "dual international",
    "who played for two",
    "f.c.",
    "a.f.c.",
    "r.f.c.",
    "footballer",
    "australian rules",
    "rugby",
    "museum",
    "people from",
    "british pakistanis",
    "british muslims",
    "personnel changes",
    "auctions and personnel",
    "alumni",
    "university people",
    "college people",
    "kent people",
    "cambridge people",
    "oxford people",
    "president of",
    "presidents of",
)

_TRACK_A_CRICKET_KEYWORDS: tuple[str, ...] = (
    "cricketer",
    "cricket club player",
    "cricket club captains",
    "cricket team captains",
    "cricket team players",
    "cricket squad",
    "cricket captains",
    "indian premier league captains",
    "bangladesh premier league captains",
    "test captains",
    "odi captains",
    "t20i captains",
    "first-class",
    "list a",
    "twenty20",
    "ucce",
    "mccu",
)

_EXCLUDED_LIST_TITLE_RE = re.compile(
    r"(?:\b(?:a\.?\s*f\.?\s*c\.?|r\.?\s*f\.?\s*c\.?|f\.?\s*c\.?)(?=\b|\s|$|[.)])|\bsoccer\b|\bhockey\b|\bfootball\b|\bnetball\b|\bbaseball\b|\band\s+football\b|\bmuseums?\b|\bpeople from\b|\bpersonnel changes\b|\bauctions and personnel\b|\baustralian rules\b|\bbritish pakistanis\b|\bbritish muslims\b|\balumni\b|\buniversity of .+ people\b|\bpresidents? of\b|\bcoach(?:es)?\b|\b(?:selector|manager|physiotherapist|doctor|owner|referee|director|treasurer|administrator|journalist|broadcaster|writer|patron|analyst|trainer)s?\b|\bsecretar(?:y|ies)\b|\bpresidents?\b(?!['’]s?\s+xi\b)|\b(?:chairm[ae]n|committee|auctions?|personnel|collectors|olympic athletes)\b|\b(?:athletes|players)\s+and\s+cricketers\b|(?<!international\s)\bcricketers\s+from\b|\bcricketers\s+(?:born\s+in|who\s+played)\b)",
    re.IGNORECASE,
)

_CRICKET_WC_SQUAD_ALLOW_RE = re.compile(
    r"\b(?:cricket\s+world\s+cup|t20\s+world\s+cup|world\s+twenty20|under-19\s+(?:men'?s?\s+|women'?s?\s+)?(?:cricket\s+|t20\s+)?world\s+cup|u19\s+(?:cricket\s+|t20\s+)?world\s+cup)\s+squads\b",
    re.IGNORECASE,
)
_CRICKET_WC_SQUAD_REJECT_RE = re.compile(
    r"\b(?:football|rugby|hockey|blind|history\s+of|at\s+the|qualifier|qualifiers|warm-?up)\b",
    re.IGNORECASE,
)

_NON_PERSON_CLUB_ABBR_RE = re.compile(
    r"(?:"
    r"(?:^|[\s(])(?:a\.?f\.?c\.?|r\.?f\.?c\.?)(?=$|[\s),.\-])"
    r"|(?:^|[\s(])(?:a\.?\s*f\.?\s*c\.?|r\.?\s*f\.?\s*c\.?|f\.?\s*c\.?)\s*$"
    r"|(?:^|[\s(])(?:a\.?f\.?c\.?|r\.?f\.?c\.?|f\.?c\.?)-"
    r"|(?:^|[\s(])(?:a\.f\.c\.|r\.f\.c\.|f\.c\.)[a-zÀ-ÿ]"
    r")",
    re.IGNORECASE,
)


def _is_cricket_world_cup_squad_title(title: str) -> bool:
    t = title or ""
    return bool(_CRICKET_WC_SQUAD_ALLOW_RE.search(t)) and not bool(_CRICKET_WC_SQUAD_REJECT_RE.search(t))


def _is_excluded_list_title(title: str) -> bool:
    raw = title or ""
    low = raw.lower()
    allow_wc_squad = _is_cricket_world_cup_squad_title(raw)
    if any(bad in low for bad in EXCLUDED_LIST_TITLE_TOKENS if not (bad == "world cup" and allow_wc_squad)):
        return True
    return bool(_EXCLUDED_LIST_TITLE_RE.search(raw))


def _is_cricket_list_title(title: str) -> bool:
    low = (title or "").lower()
    return any(k in low for k in _TRACK_A_CRICKET_KEYWORDS) and not _is_excluded_list_title(title)


NON_PERSON_LINK_TOKENS: tuple[str, ...] = (
    "stadium",
    "ground",
    "oval",
    "park",
    "field",
    "arena",
    "garden",
    "times",
    "herald",
    "chronicle",
    "gazette",
    "post",
    "newspaper",
    "magazine",
    "cup",
    "trophy",
    "shield",
    "championship",
    "league",
    "tournament",
    "series",
    "cricket club",
    "cricket team",
    "cricket board",
    "cricket council",
    "cricket association",
    "county cricket",
    "university",
    "college",
    "school",
    "academy",
    "institute",
    "run rate",
    "net run rate",
    "batting average",
    "bowling average",
    "first-class",
    "list a",
    "twenty20",
    "test cricket",
    "one day international",
    "season",
    "innings",
    "wicket",
    "century",
    "captain",
    "coach",
    "umpire",
    "referee",
    "sculptor",
    "politician",
    "painter",
    "actor",
    "actress",
    "musician",
    "singer",
    "band",
    "album",
    "film",
    "book",
    "ship",
    "railway",
    "bridge",
    "river",
    "mountain",
    "island",
    "province",
    "district",
    "borough",
    "municipality",
    "city",
    "town",
    "village",
    "museum",
    "classic car",
    "radio toy",
    "personnel",
    "auction",
    "not out",
)

BAD_NAME_WORDS: frozenset[str] = frozenset(
    {
        "museum",
        "museums",
        "car",
        "cars",
        "radio",
        "toy",
        "toys",
        "classic",
        "personnel",
        "auction",
        "auctions",
        "cup",
        "trophy",
        "shield",
        "stadium",
        "ground",
        "oval",
        "park",
        "club",
        "team",
        "xi",
        "tour",
        "match",
        "matches",
        "season",
        "seasons",
        "association",
        "board",
        "council",
        "university",
        "college",
        "school",
        "county",
        "counties",
        "district",
        "districts",
        "province",
        "list",
        "series",
        "championship",
        "league",
        "division",
        "final",
        "finals",
        "round",
        "section",
        "north",
        "south",
        "east",
        "west",
        "total",
        "extras",
        "byes",
        "unknown",
        "anonymous",
        "tbc",
        "tba",
        "none",
        "various",
        "other",
        "others",
        "see",
        "also",
        "notes",
        "references",
        "cricket",
        "cricketer",
        "cricketers",
        "women",
        "men",
        "captain",
        "captains",
        "players",
        "player",
        "squad",
        "squads",
        "innings",
        "runs",
        "wickets",
        "overs",
        "average",
        "times",
        "herald",
        "new",
        "old",
        "england",
        "australia",
        "india",
        "pakistan",
        "africa",
        "zealand",
        "indies",
        "lanka",
        "bangladesh",
        "zimbabwe",
        "ireland",
        "scotland",
        "netherlands",
        "canada",
        "america",
        "united",
        "states",
        "kingdom",
        "britain",
        "world",
        "international",
        "national",
        "royal",
        "marylebone",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    }
)

_YEAR_SPAN_RE = re.compile(
    r"\b(1[789]\d\d|20[012]\d)(?:\s*[–—\-]\s*(1[789]\d\d|20[012]\d|present|\d{2}))?\b",
    re.IGNORECASE,
)
_SORTNAME_RE = re.compile(
    r"\{\{sortname\s*\|([^|}]*)\|([^|}]*)(?:\|([^}]*))?\}\}",
    re.IGNORECASE,
)


def _split_sortname_parts_top_level(s: str) -> list[str]:
    """Split sortname remainder on '|' outside nested [[...]] and {{...}}."""
    parts: list[str] = []
    buf: list[str] = []
    bd = kd = 0
    i = 0
    n = len(s)
    while i < n:
        two = s[i : i + 2]
        if two == "{{":
            bd += 1
            buf.append(two)
            i += 2
            continue
        if two == "}}":
            bd = max(0, bd - 1)
            buf.append(two)
            i += 2
            continue
        if two == "[[":
            kd += 1
            buf.append(two)
            i += 2
            continue
        if two == "]]":
            kd = max(0, kd - 1)
            buf.append(two)
            i += 2
            continue
        if s[i] == "|" and bd == 0 and kd == 0:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(s[i])
        i += 1
    parts.append("".join(buf))
    return parts


def _parse_sortname_match(sm: re.Match[str]) -> tuple[str | None, str] | None:
    """Parse {{sortname|First|Last|...}} matching MediaWiki Module:Sort precedence."""
    raw_args = [sm.group(1), sm.group(2)]
    if sm.group(3) is not None:
        raw_args.extend(_split_sortname_parts_top_level(sm.group(3)))

    pos: list[str] = []
    named: dict[str, str] = {}
    for raw_part in raw_args:
        eq_idx = -1
        bd = kd = 0
        for idx_c, ch in enumerate(raw_part):
            two = raw_part[idx_c : idx_c + 2]
            if two == "{{":
                bd += 1
            elif two == "}}":
                bd = max(0, bd - 1)
            elif two == "[[":
                kd += 1
            elif two == "]]":
                kd = max(0, kd - 1)
            elif ch == "=" and bd == 0 and kd == 0:
                eq_idx = idx_c
                break
        if eq_idx != -1:
            k = raw_part[:eq_idx].strip().lower()
            v = raw_part[eq_idx + 1 :].strip()
            named[k] = v
        else:
            pos.append(raw_part.strip())

    # Module:Sort precedence: positional args[1]/args[2] > named 1/2 > named first/last
    first = (pos[0] if len(pos) >= 1 and pos[0] else "") or named.get("1", "") or named.get("first", "")
    last = (pos[1] if len(pos) >= 2 and pos[1] else "") or named.get("2", "") or named.get("last", "")
    disp = f"{first} {last}".strip() if first else last
    if not disp:
        return None

    nolink_val = named.get("nolink", "").strip().lower()
    nolink = nolink_val not in ("", "0", "no", "false")
    dab = named.get("dab", "").strip()
    if nolink or (first + last + dab) == "-":
        return (None, disp)

    # Module:Sort precedence: args[3] > named 3 > named link > dab > display name
    explicit_target = (pos[2] if len(pos) >= 3 and pos[2] else "") or named.get("3", "") or named.get("link", "")
    if explicit_target:
        return (explicit_target, disp)
    if dab:
        return (f"{disp} ({dab})", disp)
    return (disp, disp)
_WIKILINK_RE = re.compile(r"\[\[([^|\]]+)(?:\|([^\]]+))?\]\]")
_PLAIN_BULLET_NAME_RE = re.compile(
    r"^([A-Z][A-Za-zÀ-ÿ'’.\-]+(?:\s+[A-Za-zÀ-ÿ'’.\-]+){1,4})\s*(?:\(|,|–|-|\b1[789]\d\d\b|\b20[012]\d\b)"
)
_DISAMBIG_PARENS_RE = re.compile(r"\s*\([^)]*\)\s*$")
_VALID_NAME_CHARS_RE = re.compile(r"^[A-Za-zÀ-ÿ'’.\- ]+$")

# Fallback country inference for domestic/club lists not explicitly in P54_COMPETITION_DEFS
_LIST_COUNTRY_HINTS: tuple[tuple[str, str, str], ...] = (
    ("bangladesh", "Bangladesh", "bangladesh-national-cricket-league"),
    ("abahani", "Bangladesh", "bangladesh-national-cricket-league"),
    ("mohammedan sporting", "Bangladesh", "bangladesh-national-cricket-league"),
    ("dhaka", "Bangladesh", "bangladesh-national-cricket-league"),
    ("chittagong", "Bangladesh", "bangladesh-national-cricket-league"),
    ("khulna", "Bangladesh", "bangladesh-national-cricket-league"),
    ("rajshahi", "Bangladesh", "bangladesh-national-cricket-league"),
    ("sylhet", "Bangladesh", "bangladesh-national-cricket-league"),
    ("barisal", "Bangladesh", "bangladesh-national-cricket-league"),
    ("rangpur", "Bangladesh", "bangladesh-national-cricket-league"),
    ("sri lanka", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("colombo", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("sinhalese", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("nondescripts", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("tamil union", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("bloomfield", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("moors sports", "Sri Lanka", "sri-lanka-major-league-tournament"),
    ("pakistan", "Pakistan", "pakistan-first-class-domestic"),
    ("karachi", "Pakistan", "pakistan-first-class-domestic"),
    ("lahore", "Pakistan", "pakistan-first-class-domestic"),
    ("rawalpindi", "Pakistan", "pakistan-first-class-domestic"),
    ("peshawar", "Pakistan", "pakistan-first-class-domestic"),
    ("multan", "Pakistan", "pakistan-first-class-domestic"),
    ("faisalabad", "Pakistan", "pakistan-first-class-domestic"),
    ("sialkot", "Pakistan", "pakistan-first-class-domestic"),
    ("habib bank", "Pakistan", "pakistan-first-class-domestic"),
    ("national bank", "Pakistan", "pakistan-first-class-domestic"),
    ("united bank", "Pakistan", "pakistan-first-class-domestic"),
    ("water and power", "Pakistan", "pakistan-first-class-domestic"),
    ("sui northern", "Pakistan", "pakistan-first-class-domestic"),
    ("khan research", "Pakistan", "pakistan-first-class-domestic"),
    ("india", "India", "ranji-trophy"),
    ("bombay", "India", "ranji-trophy"),
    ("mumbai", "India", "ranji-trophy"),
    ("madras", "India", "ranji-trophy"),
    ("mysore", "India", "ranji-trophy"),
    ("bengal", "India", "ranji-trophy"),
    ("delhi", "India", "ranji-trophy"),
    ("karnataka", "India", "ranji-trophy"),
    ("baroda", "India", "ranji-trophy"),
    ("saurashtra", "India", "ranji-trophy"),
    ("vidarbha", "India", "ranji-trophy"),
    ("gujarat", "India", "ranji-trophy"),
    ("maharashtra", "India", "ranji-trophy"),
    ("tamil nadu", "India", "ranji-trophy"),
    ("uttar pradesh", "India", "ranji-trophy"),
    ("madhya pradesh", "India", "ranji-trophy"),
    ("rajasthan", "India", "ranji-trophy"),
    ("haryana", "India", "ranji-trophy"),
    ("kerala", "India", "ranji-trophy"),
    ("andhra", "India", "ranji-trophy"),
    ("assam", "India", "ranji-trophy"),
    ("odisha", "India", "ranji-trophy"),
    ("orissa", "India", "ranji-trophy"),
    ("bihar", "India", "ranji-trophy"),
    ("jharkhand", "India", "ranji-trophy"),
    ("goa", "India", "ranji-trophy"),
    ("himachal", "India", "ranji-trophy"),
    ("jammu", "India", "ranji-trophy"),
    ("tripura", "India", "ranji-trophy"),
    ("chhattisgarh", "India", "ranji-trophy"),
    ("uttarakhand", "India", "ranji-trophy"),
    ("services", "India", "ranji-trophy"),
    ("holkar", "India", "ranji-trophy"),
    ("nawanagar", "India", "ranji-trophy"),
    ("parsis", "India", "ranji-trophy"),
    ("hindus", "India", "ranji-trophy"),
    ("muslims", "India", "ranji-trophy"),
    ("europeans", "India", "ranji-trophy"),
    ("zimbabwe", "Zimbabwe", "zimbabwe-logan-cup"),
    ("rhodesia", "Zimbabwe", "zimbabwe-logan-cup"),
    ("rhodesian", "Zimbabwe", "zimbabwe-logan-cup"),
    ("mashonaland", "Zimbabwe", "zimbabwe-logan-cup"),
    ("matabeleland", "Zimbabwe", "zimbabwe-logan-cup"),
    ("manicaland", "Zimbabwe", "zimbabwe-logan-cup"),
    ("midlands", "Zimbabwe", "zimbabwe-logan-cup"),
    ("south africa", "South Africa", "csa-4-day-series"),
    ("griqua", "South Africa", "csa-4-day-series"),
    ("transvaal", "South Africa", "csa-4-day-series"),
    ("natal", "South Africa", "csa-4-day-series"),
    ("western province", "South Africa", "csa-4-day-series"),
    ("eastern province", "South Africa", "csa-4-day-series"),
    ("orange free state", "South Africa", "csa-4-day-series"),
    ("new zealand", "New Zealand", "plunket-shield"),
    ("auckland", "New Zealand", "plunket-shield"),
    ("canterbury", "New Zealand", "plunket-shield"),
    ("wellington", "New Zealand", "plunket-shield"),
    ("otago", "New Zealand", "plunket-shield"),
    ("hawke's bay", "New Zealand", "plunket-shield"),
    ("australia", "Australia", "sheffield-shield"),
    ("south australian", "Australia", "sheffield-shield"),
    ("australian", "Australia", "sheffield-shield"),
    ("victoria", "Australia", "sheffield-shield"),
    ("new south wales", "Australia", "sheffield-shield"),
    ("queensland", "Australia", "sheffield-shield"),
    ("tasmania", "Australia", "sheffield-shield"),
    ("tasmanian", "Australia", "sheffield-shield"),
    ("west indies", "West Indies", "west-indies-first-class-championship"),
    ("barbados", "West Indies", "west-indies-first-class-championship"),
    ("jamaica", "West Indies", "west-indies-first-class-championship"),
    ("jamaican", "West Indies", "west-indies-first-class-championship"),
    ("guyana", "West Indies", "west-indies-first-class-championship"),
    ("trinidad", "West Indies", "west-indies-first-class-championship"),
    ("leeward", "West Indies", "west-indies-first-class-championship"),
    ("windward", "West Indies", "west-indies-first-class-championship"),
    ("berbice", "West Indies", "west-indies-first-class-championship"),
    ("demerara", "West Indies", "west-indies-first-class-championship"),
    ("ireland", "Ireland", "ireland-inter-provincial-cup"),
    ("leinster", "Ireland", "ireland-inter-provincial-cup"),
    ("ulster", "Ireland", "ireland-inter-provincial-cup"),
    ("munster", "Ireland", "ireland-inter-provincial-cup"),
    ("scotland", "Scotland", "english-university-and-mcc-cricket"),
    ("marylebone", "England", "english-university-and-mcc-cricket"),
    ("oxford", "England", "english-university-and-mcc-cricket"),
    ("cambridge", "England", "english-university-and-mcc-cricket"),
    ("mccu", "England", "english-university-and-mcc-cricket"),
    ("ucce", "England", "english-university-and-mcc-cricket"),
    ("i zingari", "England", "english-university-and-mcc-cricket"),
    ("free foresters", "England", "english-university-and-mcc-cricket"),
    ("gentlemen", "England", "english-university-and-mcc-cricket"),
    ("players", "England", "english-university-and-mcc-cricket"),
    ("england", "England", "english-university-and-mcc-cricket"),
    ("london", "England", "english-university-and-mcc-cricket"),
    ("sussex", "England", "county-championship"),
    ("surrey", "England", "county-championship"),
    ("yorkshire", "England", "county-championship"),
    ("lancashire", "England", "county-championship"),
    ("kent", "England", "county-championship"),
    ("middlesex", "England", "county-championship"),
    ("essex", "England", "county-championship"),
    ("somerset", "England", "county-championship"),
    ("hampshire", "England", "county-championship"),
    ("warwickshire", "England", "county-championship"),
    ("nottinghamshire", "England", "county-championship"),
    ("gloucestershire", "England", "county-championship"),
    ("worcestershire", "England", "county-championship"),
    ("derbyshire", "England", "county-championship"),
    ("leicestershire", "England", "county-championship"),
    ("northamptonshire", "England", "county-championship"),
    ("glamorgan", "England", "county-championship"),
    ("durham", "England", "county-championship"),
)

# Dedicated women's domestic roster competition so gender parity is 100% enforced
WOMENS_DOMESTIC_COMP_META = (
    "womens-domestic-cricket-archive",
    "Women's Domestic Cricket Archive",
    "W-DOM",
    "list_a",
    "women",
    3,
    "Global",
    "National Cricket Boards",
)

# Dedicated roster-only T20I cap-list archives (zero overlap with Cricsheet full_stats seasons)
T20I_CAPS_ARCHIVE_COMP_META = (
    "icc-t20i-caps-archive",
    "ICC Men's T20I Caps Archive",
    "T20I-CAPS",
    "t20i",
    "men",
    2,
    "Global",
    "ICC",
)
WOMENS_T20I_CAPS_ARCHIVE_COMP_META = (
    "icc-womens-t20i-caps-archive",
    "ICC Women's T20I Caps Archive",
    "WT20I-CAPS",
    "t20i",
    "women",
    2,
    "Global",
    "ICC",
)

# Permanent guard against mislinked cross-nation Wikipedia T20I cap-list homonyms
# (Wikipedia editors occasionally link a famous/different nation's homonym article).
KNOWN_MISLINKED_T20I_CAP_LINKS: frozenset[tuple[str, str]] = frozenset(
    {
        ("Q21621685", "Nepal"),                 # Rashid Khan (AFG) != Nepal's Rashid Khan (Q79423699)
        ("Q2508461", "Afghanistan"),            # Zaheer Khan (IND) != Afghanistan's Zahir Khan (Q22278587)
        ("Q3348188", "United Arab Emirates"),   # Junaid Siddique (BAN) != UAE's Junaid Siddique (Q70912138)
        ("Q3535071", "United Arab Emirates"),   # Mohammad Shahzad (AFG) != UAE's Mohammad Shahzad (Q19538991)
        ("Q27050125", "Bangladesh"),            # Rakibul Hasan (ITA) != Bangladesh's Rakibul Hasan (Q62274543)
    }
)


@dataclass(slots=True)
class ListTeamSpec:
    team_slug: str
    team_name: str
    team_type: str
    country: str
    competition_slug: str
    format: CricketFormat
    gender: Gender


@dataclass(slots=True)
class ParsedListRow:
    wiki_target: str | None
    display_name: str
    list_title: str
    start_year: int | None
    end_year: int | None
    team_spec: ListTeamSpec | None
    is_track_a: bool
    role_hint: PlayerRole | None = None


@dataclass(slots=True)
class WikipediaListsResult:
    people: list[PersonRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    new_enwiki_sitelinks: dict[str, str] = field(default_factory=dict)
    track_a_lists_parsed: int = 0
    track_b_squads_parsed: int = 0
    blue_links_resolved: int = 0
    new_wikidata_cricketers: int = 0
    new_redlink_or_unlinked_cricketers: int = 0
    roster_stints_emitted: int = 0


def is_valid_historical_person_name(raw_name: str) -> bool:
    """Strict human-name validator for redlinked/unlinked historical cricketer entries."""
    cleaned = _DISAMBIG_PARENS_RE.sub("", (raw_name or "").strip()).strip()
    if not cleaned or len(cleaned) < 4 or len(cleaned) > 60:
        return False
    if any(ch.isdigit() for ch in cleaned):
        return False
    if not _VALID_NAME_CHARS_RE.match(cleaned):
        return False
    if not cleaned[0].isupper():
        return False
    tokens = [t.strip(".") for t in cleaned.split() if t.strip(".")]
    if len(tokens) < 2 or len(tokens) > 5:
        return False
    # Must contain at least one surname token of length >= 2 (not all single-letter initials)
    if not any(len(t) >= 2 and t[-1].isalpha() for t in tokens):
        return False
    # Last token (surname) must start uppercase (allow van/de/al/ul in middle)
    if not tokens[-1][0].isupper() or len(tokens[-1]) < 2:
        return False
    low_tokens = {t.lower().strip("'’") for t in tokens}
    if low_tokens & BAD_NAME_WORDS:
        return False
    low_full = cleaned.lower()
    if any(tok in low_full for tok in NON_PERSON_LINK_TOKENS):
        return False
    if _NON_PERSON_CLUB_ABBR_RE.search(cleaned):
        return False
    return True


_UNLINKED_CLUB_WORDS_RE = re.compile(
    r"(?:"
    r"\b(?:FC|AFC|RFC|CCC|XI)\b"
    r"|(?:^|[\s(])(?:[AFR]\.?\s*F\.?\s*C\.?|F\.?\s*C\.?)(?=$|[\s),.\-])"
    r"|\b(?:United|Rovers|Wanderers|Hotspur|Athletic|Albion|Rangers|Celtic|Museum|Gallery|Library|Hospital|Theatre|Cathedral|Abbey|College|School|Academy|Institute)\b"
    r")",
    re.IGNORECASE,
)
_UNLINKED_CLUB_ABBR_CAPS_RE = re.compile(r"\b(?:FC|AFC|RFC|CCC|XI)\b")
_UNLINKED_DOTTED_CLUB_RE = re.compile(r"(?:F\.C\.|A\.F\.C\.|R\.F\.C\.)|\b[ARF]\.\s*F?\.\s*C\.|\bF\.\s*C\.", re.IGNORECASE)
_PLAYER_COL_HEADER_RE = re.compile(r"\b(?:player|name|cricketer)\b", re.IGNORECASE)
_PLAYER_COL_HEADER_SKIP_RE = re.compile(r"\b(?:team|club|captain|opponent|ground|venue|match|notes?|status|refs?|source|career|debut|last|season|year|span)\b", re.IGNORECASE)


def is_valid_unlinked_table_person_name(raw_name: str) -> bool:
    """
    Stricter validator for unlinked wikitable cells (which bypass Wikidata P31=Q5 verification).
    Rejects club abbreviations/keywords and institution words without modifying blue-link filtering.
    """
    cleaned = _DISAMBIG_PARENS_RE.sub("", (raw_name or "").strip()).strip()
    if not is_valid_historical_person_name(cleaned):
        return False
    if _UNLINKED_CLUB_ABBR_CAPS_RE.search(cleaned):
        return False
    if _UNLINKED_DOTTED_CLUB_RE.search(cleaned):
        return False
    if _UNLINKED_CLUB_WORDS_RE.search(cleaned):
        return False
    return True


_NON_PERSON_XI_CLUB_RE = re.compile(r"(?:^|\s|['’])xi(?=$|\s)|\bclub\b", re.IGNORECASE)


def is_candidate_player_link(target: str) -> bool:
    """Quick pre-filter rejecting namespaces, files, categories, and obvious non-person Wikipedia links."""
    t = (target or "").strip()
    if not t or "#" in t:
        return False
    if any(t.startswith(pfx) for pfx in ("File:", "Image:", "Category:", "Template:", "Wikipedia:", "Help:", "Portal:", "List of ", "Special:")):
        return False
    low = t.lower()
    if "(cricketer" in low:
        return True
    if any(tok in low for tok in NON_PERSON_LINK_TOKENS):
        return False
    base = _DISAMBIG_PARENS_RE.sub("", t).strip()
    if _NON_PERSON_CLUB_ABBR_RE.search(base):
        return False
    if _NON_PERSON_XI_CLUB_RE.search(base):
        return False
    tokens = base.split()
    if len(tokens) < 2 or len(tokens) > 5:
        return False
    if any(ch.isdigit() for ch in base):
        return False
    return True


def classify_list_page_team(list_title: str) -> ListTeamSpec | None:
    """Map an English Wikipedia team/nation cricketer list title to a canonical (team, competition, format, gender)."""
    t = (list_title or "").strip()
    low = t.lower()
    if not low.startswith("list of "):
        return None
    if _is_excluded_list_title(t) or not _is_cricket_list_title(t):
        return None
    # Skip Test & ODI international cap/captain lists (handled by wikipedia_caps.py; never route to domestic comps)
    if re.search(r"\b(?:test|odi|one[- ]day international)\s+(?:cricket\s+(?:team\s+)?)?(?:cricketers|captains)\b", low):
        return None
    # Franchise league captain lists must never route into domestic first-class competitions
    if re.search(r"\b(?:bangladesh|indian)\s+premier\s+league\s+captains\b", low):
        return None

    gender: Gender = "women" if re.search(r"\bwomen'?s?\b|\bfemale\b|\bladies\b", low) else "men"

    # 0. Official ICC Men's & Women's T20I International Cap Lists & T20I Captain Lists
    t20i_m = re.match(
        r"^List of\s+(.+?)\s+(?:(?:men'?s?|(women'?s?))\s+)?(?:Twenty20 International|T20I)\s+(?:cricket\s+(?:team\s+)?)?(?:cricketers|captains)(?:\s*\((?:\d{4}\s*[–\-]\s*(?:\d{4}|present)?|since\s+\d{4}|\d+\s*[–\-]\s*\d+\s+appearances?)\))?$",
        t,
        flags=re.IGNORECASE,
    )
    if t20i_m:
        raw_nation = t20i_m.group(1).strip()
        canon_nation = canonicalize_infobox_country(raw_nation)
        if canon_nation:
            is_w = bool(t20i_m.group(2)) or gender == "women"
            c_meta = WOMENS_T20I_CAPS_ARCHIVE_COMP_META if is_w else T20I_CAPS_ARCHIVE_COMP_META
            tslug = slugify(canon_nation)
            tname = canon_nation
            return ListTeamSpec(
                team_slug=tslug,
                team_name=tname,
                team_type="national_team",
                country=canon_nation,
                competition_slug=c_meta[0],
                format="t20i",
                gender="women" if is_w else "men",
            )
        return None

    # Extract core team name from title
    core = re.sub(r"^List of\s+", "", t, flags=re.IGNORECASE)
    core = re.sub(
        r"\s*\((?:\d{4}[–\-](?:\d{4}|present)|\d+[–\-]\d+\s+appearances?)\)\s*$",
        "",
        core,
        flags=re.IGNORECASE,
    )
    core = re.sub(
        r"\s+(?:women'?s?\s+)?(?:representative\s+|first[- ]class\s+|list\s+a\s+|twenty20\s+|international\s+)?(?:cricketers|players|captains)$",
        "",
        core,
        flags=re.IGNORECASE,
    ).strip()
    core_clean = re.sub(r"\s+cricket(?:\s+club|\s+team)?$", "", core, flags=re.IGNORECASE).strip() or core
    if not core or len(core) < 3 or core.lower().endswith((" and", " of", " from", " in")):
        return None

    # Special case: British Armed Forces "Combined Services" (avoid India's Ranji Services match)
    if re.fullmatch(r"combined\s+services(?:\s*\((?:united\s+kingdom|uk|england)\))?", core_clean, flags=re.IGNORECASE):
        return ListTeamSpec(
            team_slug="combined-services-cricket-team",
            team_name="Combined Services",
            team_type="grade_club",
            country="England",
            competition_slug="english-university-and-mcc-cricket",
            format="first_class",
            gender=gender,
        )

    # Special case: Defunct IPL franchise Pune Warriors India (avoid "India" -> ranji-trophy fallback)
    if re.fullmatch(r"pune\s+warriors(?:\s+india)?", core_clean, flags=re.IGNORECASE):
        return ListTeamSpec(
            team_slug="pune-warriors",
            team_name="Pune Warriors",
            team_type="franchise",
            country="India",
            competition_slug="indian-premier-league",
            format="franchise_t20",
            gender="men",
        )

    # Special case: Historical English cricketer era lists (e.g. 1701–1786, 1787–1825) -> existing english-xi-historical team
    if re.fullmatch(r"english", core_clean, flags=re.IGNORECASE):
        comp_slug = WOMENS_DOMESTIC_COMP_META[0] if gender == "women" else "english-university-and-mcc-cricket"
        fmt: CricketFormat = "list_a" if gender == "women" else "first_class"
        return ListTeamSpec(
            team_slug="english-xi-historical",
            team_name="English Historical Cricket Clubs",
            team_type="grade_club",
            country="England",
            competition_slug=comp_slug,
            format=fmt,
            gender=gender,
        )

    # 1. Try canonical Wikidata P54 classifier first (guarantees 100% slug parity with existing DB!)
    p54 = classify_p54_team(None, core)
    if p54 is None and core_clean != core:
        p54 = classify_p54_team(None, core_clean)
    if p54 is None:
        p54 = classify_p54_team(None, f"{core_clean} cricket team")
    if p54 is None:
        p54 = classify_p54_team(None, f"{core_clean} County Cricket Club")
    if p54 is not None:
        tslug, tname, ttype, country, comp_slug = p54
        if comp_slug in P54_COMPETITION_DEFS:
            fmt, comp_gender = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
            if gender == "women" and comp_gender == "men":
                comp_slug = WOMENS_DOMESTIC_COMP_META[0]
                fmt = "list_a"
            return ListTeamSpec(
                team_slug=tslug,
                team_name=tname,
                team_type=ttype,
                country=country,
                competition_slug=comp_slug,
                format=fmt,  # type: ignore[arg-type]
                gender=gender,
            )

    # 2. Country/circuit heuristic fallback for historical domestic/club lists (word-boundary matched)
    core_low = core.lower()
    for pat, country, comp_slug in _LIST_COUNTRY_HINTS:
        if (pat == "players" and core_low == "players") or (
            pat != "players" and re.search(rf"\b{re.escape(pat)}\b", core_low)
        ):
            fmt, _ = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
            if gender == "women":
                comp_slug = WOMENS_DOMESTIC_COMP_META[0]
                fmt = "list_a"
            ttype = "county" if "county" in core_low else ("university" if "university" in core_low else "domestic_state")
            return ListTeamSpec(
                team_slug=slugify(core_clean),
                team_name=core,
                team_type=ttype,
                country=country,
                competition_slug=comp_slug,
                format=fmt,  # type: ignore[arg-type]
                gender=gender,
            )

    return None


_CITATION_TEMPLATE_PREFIXES: tuple[str, ...] = (
    "sfn",
    "sfnp",
    "sfnm",
    "harv",
    "harvnb",
    "harvp",
    "harvtxt",
    "harvcol",
    "efn",
    "efn-ua",
    "efn-lr",
    "notetag",
    "note",
    "refn",
    "cref",
    "cn",
    "citation needed",
    "cite",
    "citation",
)
_FLAG_VARIANT_TEMPLATE_PREFIXES: tuple[str, ...] = (
    "cr",
    "cr19",
    "cr-rt",
    "crw",
    "flagicon",
    "flagathlete",
    "flag",
    "flagu",
    "flagdeco",
)
_WRAPPER_TEMPLATE_NAMES: frozenset[str] = frozenset({"nowrap", "nobr", "small", "big", "lang", "strong", "em", "span"})
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_UNCLOSED_HTML_COMMENT_RE = re.compile(r"<!--.*$", re.DOTALL)
_UNPAIRED_REF_RE = re.compile(r"<ref\b[^>]*>.*$", re.IGNORECASE | re.DOTALL)
_PAIRED_OR_SELF_REF_RE = re.compile(r"<ref\b[^>]*/>|<ref\b[^>]*>.*?</ref>", re.IGNORECASE | re.DOTALL)
_PRE_YEAR_DISAMBIG_RE = re.compile(r"\(\s*pre-\d{4}\s*\)", re.IGNORECASE)
_WIKILINK_PIPE_DISPLAY_RE = re.compile(r"\[\[[^|\]]+\|([^\]]+)\]\]")
_DIED_PAREN_RE = re.compile(r"\([^)]*\b(?:born|died|b\.|d\.)\s+[^)]*\d{4}[^)]*\)", re.IGNORECASE)
_DIED_INLINE_RE = re.compile(
    r"\b(?:died|born)\s+(?:in\s+)?(?:(?:c\.?|ca\.?|circa)\s*)?(?:\d{1,2}\s+\w+\s+|\w+\s+\d{1,2},?\s+)?\d{4}(?:\s*[–—\-]\s*(?:(?:c\.?|ca\.?|circa)\s*)?\d{4})?\b"
    r"|\b[bd]\.\s*(?:(?:c\.?|ca\.?|circa)\s*)?(?:\d{1,2}\s+\w+\s+|\w+\s+\d{1,2},?\s+)?\d{4}(?:\s*[–—\-]\s*(?:(?:c\.?|ca\.?|circa)\s*)?\d{4})?\b",
    re.IGNORECASE,
)
_SORTNAME_DAB_YEAR_RE = re.compile(r"\|\s*dab\s*=[^|}\n]*\d{4}[^|}\n]*", re.IGNORECASE)


def _strip_html_comments(text: str) -> str:
    """Remove closed HTML comments and any unclosed trailing <!-- comment."""
    if "<!--" not in text:
        return text
    return _UNCLOSED_HTML_COMMENT_RE.sub(" ", _HTML_COMMENT_RE.sub(" ", text))


def _strip_media_links(text: str) -> str:
    """Remove [[File:...]] and [[Image:...]] embeds including balanced nested [[...]] captions."""
    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] == "[" and i + 1 < n and text[i + 1] == "[":
            if re.match(r"^(?:file|image)\s*:", text[i + 2 : i + 20].lstrip(), re.IGNORECASE):
                depth = 1
                j = i + 2
                while j < n - 1 and depth > 0:
                    if text[j] == "[" and text[j + 1] == "[":
                        depth += 1
                        j += 2
                    elif text[j] == "]" and text[j + 1] == "]":
                        depth -= 1
                        j += 2
                    else:
                        j += 1
                out.append(" ")
                i = j if depth == 0 else n
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _iter_top_level_templates(text: str) -> list[tuple[int, int, str, str]]:
    """Find balanced top-level {{name|...}} spans returning (start, end, lower_name, inner_body)."""
    spans: list[tuple[int, int, str, str]] = []
    n = len(text)
    i = 0
    while i < n - 1:
        if text[i] == "{" and text[i + 1] == "{":
            start = i
            depth = 1
            j = i + 2
            while j < n - 1 and depth > 0:
                if text[j] == "{" and text[j + 1] == "{":
                    depth += 1
                    j += 2
                elif text[j] == "}" and text[j + 1] == "}":
                    depth -= 1
                    j += 2
                else:
                    j += 1
            if depth == 0:
                inner = text[start + 2 : j - 2]
                head = re.split(r"[|\n]", inner, maxsplit=1)[0].strip().lower()
                spans.append((start, j, head, inner))
                i = j
                continue
        i += 1
    return spans


def _strip_balanced_templates(
    text: str,
    prefixes: tuple[str, ...] | None = None,
) -> str:
    """Remove balanced MediaWiki templates matching optional name prefixes (or all templates if None)."""
    spans = _iter_top_level_templates(text)
    if not spans:
        return text
    out: list[str] = []
    pos = 0
    for start, end, head, _inner in spans:
        remove = prefixes is None
        if not remove and prefixes is not None:
            for pfx in prefixes:
                if head == pfx or head.startswith(f"{pfx} ") or head.startswith(f"{pfx}-") or head.startswith(f"{pfx}_"):
                    remove = True
                    break
        if remove:
            out.append(text[pos:start])
            out.append(" ")
            pos = end
    if pos == 0:
        return text
    out.append(text[pos:])
    return "".join(out)


def _strip_unclosed_template_tails(text: str, prefixes: tuple[str, ...]) -> str:
    """Drop genuinely unclosed trailing {{cite...}}/{{sfn...}}/{{refn...}}/{{flag...}} without touching balanced nested templates."""
    n = len(text)
    i = 0
    while i < n - 1:
        if text[i] == "{" and text[i + 1] == "{":
            start = i
            depth = 1
            j = i + 2
            while j < n - 1 and depth > 0:
                if text[j] == "{" and text[j + 1] == "{":
                    depth += 1
                    j += 2
                elif text[j] == "}" and text[j + 1] == "}":
                    depth -= 1
                    j += 2
                else:
                    j += 1
            if depth > 0:
                inner = text[start + 2 :]
                head = re.split(r"[|\n]", inner, maxsplit=1)[0].strip().lower()
                if any(
                    head == pfx or head.startswith(f"{pfx} ") or head.startswith(f"{pfx}-") or head.startswith(f"{pfx}_")
                    for pfx in prefixes
                ):
                    return text[:start] + " "
                break
            i = j
            continue
        i += 1
    return text


def _unwrap_wrapper_templates(text: str, max_passes: int = 8) -> str:
    """Iteratively unwrap formatting templates like {{nowrap|{{flagicon|ENG}} Bob Nested}} -> Bob Nested."""
    cur = text
    for _ in range(max_passes):
        spans = _iter_top_level_templates(cur)
        if not spans:
            break
        changed = False
        out: list[str] = []
        pos = 0
        for start, end, head, inner in spans:
            out.append(cur[pos:start])
            if head == "sort" and "|" in inner:
                parts = inner.split("|")
                out.append(parts[2] if len(parts) >= 3 else parts[-1])
                changed = True
            elif head in _WRAPPER_TEMPLATE_NAMES and "|" in inner:
                body = inner.split("|", 1)[1]
                if head == "lang":
                    parts = body.split("|", 1)
                    if len(parts) == 2 and re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]+)*", parts[0].strip(), flags=re.IGNORECASE):
                        body = parts[1]
                while "|" in body:
                    first_seg, rest_seg = body.split("|", 1)
                    if re.match(
                        r"^\s*(?:italic|nocat|rtl|dir|class|style|id|title|lang)\s*=",
                        first_seg,
                        flags=re.IGNORECASE,
                    ):
                        body = rest_seg
                    else:
                        break
                body = re.sub(r"^\s*[12]\s*=\s*", "", body)
                out.append(body)
                changed = True
            else:
                out.append(" ")
                changed = True
            pos = end
        out.append(cur[pos:])
        cur = "".join(out)
        if not changed:
            break
    return cur


def _extract_list_year_bounds(list_title: str) -> tuple[int, int] | None:
    """Extract explicit historical year bounds from list titles like '(1701–1786)' or 'to 1842'."""
    t = (list_title or "").strip()
    if "appearances" in t.lower():
        return None
    current_year = date.today().year
    m_span = re.search(r"\((\d{4})\s*[–—\-]\s*(\d{4}|present)\)\s*$", t, flags=re.IGNORECASE)
    if m_span:
        lo = int(m_span.group(1))
        hi = current_year if m_span.group(2).lower() == "present" else int(m_span.group(2))
        if 1700 <= lo <= hi <= current_year:
            return (lo, hi)
    m_to = re.search(r"\bto\s+(\d{4})\s*$", t, flags=re.IGNORECASE)
    if m_to:
        hi = int(m_to.group(1))
        if 1701 <= hi <= current_year:
            return (1701, hi)
    return None


def _parse_year_span(text: str, *, min_year: int = 1701) -> tuple[int | None, int | None]:
    current_year = date.today().year
    # 0. Strip closed and unclosed HTML comments first (matching MediaWiki preprocessor)
    cleaned = _strip_html_comments(text)
    # 1. Strip paired/self-closing <ref> tags first, then any unpaired trailing <ref...>
    cleaned = _PAIRED_OR_SELF_REF_RE.sub(" ", cleaned)
    cleaned = _UNPAIRED_REF_RE.sub(" ", cleaned)
    # 2. Strip balanced-brace citation/footnote/flag-variant templates even outside <ref> (e.g. {{sfn}}, {{refn}}, {{cr|AFG|2013}})
    tpl_prefixes = _CITATION_TEMPLATE_PREFIXES + _FLAG_VARIANT_TEMPLATE_PREFIXES
    cleaned = _strip_balanced_templates(cleaned, tpl_prefixes)
    # 3. Strip [[File:...]] / [[Image:...]] embeds before unclosed template tails so captions never eat trailing years
    cleaned = _strip_media_links(cleaned)
    # 3b. Strictly after balanced template & media stripping, drop any genuinely unclosed trailing citation/flag template
    cleaned = _strip_unclosed_template_tails(cleaned, tpl_prefixes)
    # 4. Strip sortname dab=cricketer, born YYYY disambiguators before reading spans
    cleaned = _SORTNAME_DAB_YEAR_RE.sub("", cleaned)
    # 5. Strip wikilink targets inside [[target|display]] so county disambiguators like (pre-1839) never leak
    cleaned = _WIKILINK_PIPE_DISPLAY_RE.sub(r"\1", cleaned)
    # 6. Strip plain (pre-YYYY) disambiguators and born/died dates
    cleaned = _PRE_YEAR_DISAMBIG_RE.sub(" ", cleaned)
    cleaned = _DIED_PAREN_RE.sub("", cleaned)
    cleaned = _DIED_INLINE_RE.sub(" ", cleaned)
    for m in _YEAR_SPAN_RE.finditer(cleaned):
        start_yr = int(m.group(1))
        if start_yr == 1800:
            # Never fall through a real 1800/1800–1802 career span into unrelated trailing years
            return None, None
        if start_yr < min_year or start_yr > current_year:
            continue
        end_raw = m.group(2)
        end_yr: int | None = start_yr
        if end_raw:
            if end_raw.lower() == "present":
                end_yr = current_year
            elif len(end_raw) == 4 and end_raw.isdigit():
                end_yr = int(end_raw)
            elif len(end_raw) == 2 and end_raw.isdigit():
                century = (start_yr // 100) * 100
                cand = century + int(end_raw)
                if cand < start_yr:
                    cand += 100
                end_yr = cand
        return start_yr, end_yr
    return None, None


def _infer_t20i_table_role(chunk: str) -> PlayerRole | None:
    """Derive factual role from standard Wikipedia T20I cap-table stat cells (Runs, Wkts, St, †) with zero fabrication."""
    if "{{dagger}}" in chunk.lower() or "†" in chunk:
        return "wicketkeeper"
    cells = [c.strip() for c in re.split(r"\|\||\n\|", chunk)]
    yr_idxs = [i for i, c in enumerate(cells) if re.fullmatch(r"(?:1[89]\d\d|20[012]\d)", re.sub(r"[^0-9]", "", c))]
    if len(yr_idxs) < 2:
        return None
    stat_cells = cells[yr_idxs[1] + 1 :]
    if len(stat_cells) < 10:
        return None

    def _to_int(val: str) -> int | None:
        # Unwrap {{sort|0090|90}} and {{nts|20.50}} templates before stripping markup
        cleaned = re.sub(r"\{\{sort\|[^|}]*\|([^|}]+)\}\}", r"\1", val, flags=re.IGNORECASE)
        cleaned = re.sub(r"\{\{nts\|([^|}]+)\}\}", r"\1", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"<[^>]+>|\{\{[^}]+\}\}|\[[^\]]+\]", "", cleaned)
        cleaned = cleaned.replace(",", "").replace("*", "").strip()
        if cleaned in ("", "-", "–", "—", "N/A"):
            return 0
        m = re.match(r"^\d+", cleaned)
        return int(m.group(0)) if m else None

    # Standard Wikipedia T20I layout after Last year:
    # 10 cells: [Mat, Runs, HS, Avg, Balls, Wkt, BBI, Ave, Ca, St]
    # 11 cells: [Mat, Runs, HS, Avg, 50, Balls, Wkt, BBI, Ave, Ca, St]
    # 12 cells: [Mat, Runs, HS, Avg, 50, 100, Balls, Wkt, BBI, Ave, Ca, St]
    runs = _to_int(stat_cells[1])
    if len(stat_cells) == 10:
        wkts = _to_int(stat_cells[5])
        stumpings = _to_int(stat_cells[9])
    elif len(stat_cells) == 11:
        wkts = _to_int(stat_cells[6])
        stumpings = _to_int(stat_cells[10])
    elif len(stat_cells) == 12:
        wkts = _to_int(stat_cells[7])
        stumpings = _to_int(stat_cells[11])
    else:
        return None

    if stumpings is not None and stumpings >= 1:
        return "wicketkeeper"
    if runs is not None and wkts is not None:
        if wkts >= 2 and runs < wkts * 10:
            return "bowler"
        if runs >= 10 and wkts == 0:
            return "batter"
        if runs >= 30 and wkts <= 1:
            return "batter"
        if wkts >= 5 and runs < 25:
            return "bowler"
    return None


def _split_wikitable_row_cells(chunk: str) -> list[str]:
    """Split a wikitable row into logical cells on `||`, `!!`, `\\n|`, `\\n!`, respecting `{{...}}` and `[[...]]`."""
    s = chunk.lstrip("\r\n ")
    while re.match(r"^\|-[^\n]*(?:\n|$)", s):
        s = re.sub(r"^\|-[^\n]*\n?", "", s, count=1).lstrip("\r\n ")
    while re.match(r"^\|\+[^\n]*(?:\n|$)", s):
        s = re.sub(r"^\|\+[^\n]*(?:\n|$)", "", s, count=1).lstrip("\r\n ")
    if not s:
        return []
    if s[0] in ("|", "!"):
        s = s[2:] if len(s) >= 2 and s[1] == s[0] else s[1:]
    cells: list[str] = []
    cur: list[str] = []
    n = len(s)
    i = 0
    brace = 0
    bracket = 0
    while i < n:
        ch = s[i]
        nxt = s[i + 1] if i + 1 < n else ""
        if ch == "{" and nxt == "{":
            brace += 1
            cur.append("{{")
            i += 2
            continue
        if ch == "}" and nxt == "}" and brace > 0:
            brace -= 1
            cur.append("}}")
            i += 2
            continue
        if ch == "[" and nxt == "[":
            bracket += 1
            cur.append("[[")
            i += 2
            continue
        if ch == "]" and nxt == "]" and bracket > 0:
            bracket -= 1
            cur.append("]]")
            i += 2
            continue
        if brace == 0 and bracket == 0:
            if (ch == "|" and nxt == "|") or (ch == "!" and nxt == "!"):
                cells.append("".join(cur).strip())
                cur = []
                i += 2
                continue
            if ch == "\n" and nxt in ("|", "!"):
                nxt2 = s[i + 2] if i + 2 < n else ""
                if nxt == "|" and nxt2 in ("}", "-", "+"):
                    cur.append(ch)
                    i += 1
                    continue
                cells.append("".join(cur).strip())
                cur = []
                i += 3 if nxt2 == nxt else 2
                continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _parse_cell_span_and_body(cell: str) -> tuple[int, int, str]:
    """Return (colspan, rowspan, body) splitting a cell's attribute prefix at top-level single `|`."""
    colspan, rowspan = 1, 1
    body = cell
    brace = 0
    bracket = 0
    pipe_idx = -1
    n = len(cell)
    i = 0
    while i < n:
        ch = cell[i]
        nxt = cell[i + 1] if i + 1 < n else ""
        if ch == "{" and nxt == "{":
            brace += 1
            i += 2
            continue
        if ch == "}" and nxt == "}" and brace > 0:
            brace -= 1
            i += 2
            continue
        if ch == "[" and nxt == "[":
            bracket += 1
            i += 2
            continue
        if ch == "]" and nxt == "]" and bracket > 0:
            bracket -= 1
            i += 2
            continue
        if brace == 0 and bracket == 0 and ch == "|":
            pipe_idx = i
            break
        i += 1
    if pipe_idx != -1:
        attrs = cell[:pipe_idx]
        if "=" in attrs or attrs.strip() == "":
            cs_m = re.search(r'\bcolspan\s*=\s*"?(\d+)"?', attrs, flags=re.IGNORECASE)
            rs_m = re.search(r'\browspan\s*=\s*"?(\d+)"?', attrs, flags=re.IGNORECASE)
            if cs_m:
                colspan = max(1, int(cs_m.group(1)))
            if rs_m:
                rowspan = max(1, int(rs_m.group(1)))
            body = cell[pipe_idx + 1 :].strip()
    return colspan, rowspan, body


def _is_header_only_chunk(chunk: str) -> bool:
    if re.search(r'\bscope\s*=\s*"?row"?\b', chunk, flags=re.IGNORECASE) or _SORTNAME_RE.search(chunk):
        return False
    lines = [
        ln.strip()
        for ln in chunk.splitlines()
        if ln.strip()
        and not ln.strip().startswith("|+")
        and not re.match(r"^\|-[^\n]*$", ln.strip())
        and not re.match(
            r"^(?:class|style|border|cellpadding|cellspacing|width|align)\s*=",
            ln.strip(),
            re.IGNORECASE,
        )
    ]
    if not lines or not lines[0].startswith("!"):
        return False
    return not any(ln.startswith("|") and not ln.startswith(("|+", "|-", "|}")) for ln in lines)


def _detect_player_column_index_with_rowspans(
    header_chunk: str,
    header_rowspans: dict[int, int] | None = None,
) -> tuple[int | None, dict[int, int]]:
    """Return (player_col_idx, next_header_rowspans) from a wikitable header row, preserving colspan and multi-row headers."""
    lines = header_chunk.splitlines()
    start_i = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("!")), None)
    if start_i is None:
        return None, dict(header_rowspans or {})
    hcells = _split_wikitable_row_cells("\n".join(lines[start_i:]))
    col = 0
    found: int | None = None
    active = header_rowspans or {}
    nxt = {k: v - 1 for k, v in active.items() if v > 1}
    for cell in hcells:
        while col in active:
            col += 1
        cs, rs, label = _parse_cell_span_and_body(cell)
        if rs > 1:
            for off in range(cs):
                nxt[col + off] = rs - 1
        clean = _PAIRED_OR_SELF_REF_RE.sub(" ", label)
        clean = _UNPAIRED_REF_RE.sub(" ", clean)
        clean = _strip_balanced_templates(clean)
        clean = re.sub(r"<[^>]+>", " ", clean)
        clean = re.sub(r"\[\[([^|\]]+)\|([^\]]+)\]\]", r"\2", clean)
        clean = re.sub(r"\[\[([^\]]+)\]\]", r"\1", clean)
        clean = re.sub(r"'''?", "", clean).strip()
        if found is None and clean and _PLAYER_COL_HEADER_RE.search(clean) and not _PLAYER_COL_HEADER_SKIP_RE.search(clean):
            found = col
        col += cs
    return found, nxt


def _detect_player_column_index(header_chunk: str) -> int | None:
    """Return column index of a Player/Name/Cricketer header cell in a wikitable header row, preserving blank cells and colspan."""
    return _detect_player_column_index_with_rowspans(header_chunk)[0]


def _cell_at_logical_col(cells: list[str], target_col: int) -> str | None:
    col = 0
    for cell in cells:
        cs, _rs, _body = _parse_cell_span_and_body(cell)
        if col <= target_col < col + cs:
            return cell
        col += cs
    return None


def _extract_player_from_cell(
    cell: str,
    *,
    allow_unlinked_name: bool,
    require_cap_num_check: bool = False,
    first_cell_body: str = "",
    num_cells: int = 0,
) -> tuple[str | None, str] | None:
    """Extract (wiki_target_or_None, display_name) strictly from the player cell — never Notes/Bio/Club/Opponent."""
    _cs, _rs, body = _parse_cell_span_and_body(cell)
    tpl_prefixes = _CITATION_TEMPLATE_PREFIXES + _FLAG_VARIANT_TEMPLATE_PREFIXES
    body_clean = _strip_html_comments(body)
    body_clean = _PAIRED_OR_SELF_REF_RE.sub(" ", body_clean)
    body_clean = _UNPAIRED_REF_RE.sub(" ", body_clean)
    body_clean = _strip_balanced_templates(body_clean, tpl_prefixes)
    body_clean = _strip_media_links(body_clean)
    body_clean = _strip_unclosed_template_tails(body_clean, tpl_prefixes)
    sm = _SORTNAME_RE.search(body_clean)
    if sm:
        parsed_sn = _parse_sortname_match(sm)
        if parsed_sn is not None:
            target, disp = parsed_sn
            if target is not None and is_candidate_player_link(target):
                return (target, disp)
            if target is None and allow_unlinked_name and is_valid_unlinked_table_person_name(disp):
                return (None, disp)
        return None
    saw_link = False
    for lm in _WIKILINK_RE.finditer(body_clean):
        saw_link = True
        target = lm.group(1).strip()
        disp = _DISAMBIG_PARENS_RE.sub("", (lm.group(2) or target).strip()).strip()
        if is_candidate_player_link(target):
            return (target, disp)
    if saw_link or not allow_unlinked_name:
        return None
    if require_cap_num_check:
        if not (num_cells >= 4 and re.fullmatch(r"\d{1,4}", re.sub(r"[^0-9]", "", first_cell_body))):
            return None
    raw_cell = _clean_unlinked_wikitable_cell(body_clean)
    if is_valid_unlinked_table_person_name(raw_cell):
        return (None, raw_cell)
    return None


def _clean_unlinked_wikitable_cell(cell: str) -> str:
    """Strip MediaWiki templates (incl. nested), refs, <br> aka suffixes, formatting, and pipe-attrs from a table cell."""
    s = _PAIRED_OR_SELF_REF_RE.sub(" ", cell)
    s = _UNPAIRED_REF_RE.sub(" ", s)
    s = re.split(r"<br\s*/?>", s, maxsplit=1, flags=re.IGNORECASE)[0]
    s = _unwrap_wrapper_templates(s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"'''?", "", s)
    s = re.sub(r"^\s*(?:align|style|scope|class|colspan|rowspan|data-[^|]*)=[^|]*\|", "", s.strip(), flags=re.IGNORECASE)
    if "|" in s and "[[" not in s.split("|", 1)[0]:
        s = s.split("|", 1)[1].strip()
    s = re.sub(r"[†*#‡§]+$", "", s).strip()
    s = re.sub(r"\s+", " ", s).strip()
    return s


_TAIL_SECTION_RE = re.compile(
    r"(?im)^={2,}\s*(?:references|bibliography|sources|further reading|external links|see also|notes|footnotes|(?:references|notes|sources)\s+(?:and|&)\s+(?:notes|references|sources|bibliography|citations))\s*={2,}(?:\s*<!--.*?-->)?\s*$"
)
_ANY_HEADING_RE = re.compile(r"^(={2,6})\s*([^=\n]+?)\s*\1(?:\s*<!--.*?-->)?\s*$")
_SKIP_CAPTAIN_YOUTH_RE = re.compile(r"\b(?:youth|under[- ]?19s?|u[- ]?19s?)\b", re.IGNORECASE)
_SKIP_CAPTAIN_WOMEN_RE = re.compile(r"\bwomen'?s?\b", re.IGNORECASE)
_SKIP_CAPTAIN_VICE_RE = re.compile(r"\bvice[- ]?captains?\b", re.IGNORECASE)


def _strip_ignored_sections(wikitext: str, list_title: str, team_spec: ListTeamSpec | None) -> str:
    """Strip tail/bibliography sections (H2+) and Youth/U19, vice-captains (and Women's on men's) sections from captain lists."""
    is_captains = "captains" in (list_title or "").lower()
    skip_women = is_captains and bool(team_spec and team_spec.gender == "men")
    out_lines: list[str] = []
    skip_level: int | None = None
    for line in wikitext.splitlines():
        hm = _ANY_HEADING_RE.match(line.strip())
        if hm:
            lvl = len(hm.group(1))
            heading = hm.group(2).strip()
            if skip_level is not None and lvl <= skip_level:
                skip_level = None
            if skip_level is None:
                if _TAIL_SECTION_RE.match(line.strip()):
                    if lvl == 2:
                        break
                    skip_level = lvl
                elif is_captains and _SKIP_CAPTAIN_YOUTH_RE.search(heading):
                    skip_level = lvl
                elif skip_women and _SKIP_CAPTAIN_WOMEN_RE.search(heading):
                    skip_level = lvl
                elif is_captains and _SKIP_CAPTAIN_VICE_RE.search(heading):
                    skip_level = lvl
        if skip_level is None:
            out_lines.append(line)
    return "\n".join(out_lines)


def _split_table_data_cells(chunk: str) -> list[str]:
    """Split a wikitable row into cells without creating a blank index-0 element for leading `|`/`||`."""
    stripped = chunk.lstrip()
    if stripped.startswith("||"):
        stripped = stripped[2:]
    elif stripped.startswith("|"):
        stripped = stripped[1:]
    return [c.strip() for c in re.split(r"\|\||\n\|", stripped)]


def parse_list_wikitext(
    list_title: str,
    wikitext: str,
    team_spec: ListTeamSpec | None,
    is_track_a: bool,
) -> list[ParsedListRow]:
    """Extract player rows from both bullet lists and wikitables on a Wikipedia cricketer list/squad page."""
    rows: list[ParsedListRow] = []
    if not wikitext:
        return rows
    wikitext = _strip_ignored_sections(wikitext, list_title, team_spec)
    wikitext = _strip_html_comments(wikitext)
    if not wikitext:
        return rows
    is_t20i_cap_list = bool(
        team_spec
        and team_spec.competition_slug in (T20I_CAPS_ARCHIVE_COMP_META[0], WOMENS_T20I_CAPS_ARCHIVE_COMP_META[0])
    )
    list_bounds = _extract_list_year_bounds(list_title) if is_track_a else None
    min_yr = 2004 if is_t20i_cap_list else 1701

    def _within_bounds(yr: int | None) -> bool:
        if yr is None or list_bounds is None:
            return True
        return list_bounds[0] <= yr <= list_bounds[1]

    tpl_prefixes = _CITATION_TEMPLATE_PREFIXES + _FLAG_VARIANT_TEMPLATE_PREFIXES

    # A. Bullet lines
    for line in re.findall(r"^\*\s*(.+)$", wikitext, re.M):
        if "{{cite " in line.lower() or "{{citation" in line.lower():
            continue
        start_yr, end_yr = _parse_year_span(line, min_year=min_yr)
        if not _within_bounds(start_yr):
            continue
        line_clean = _strip_html_comments(line)
        line_clean = _PAIRED_OR_SELF_REF_RE.sub(" ", line_clean)
        line_clean = _UNPAIRED_REF_RE.sub(" ", line_clean)
        line_clean = _strip_balanced_templates(line_clean, tpl_prefixes)
        line_clean = _strip_media_links(line_clean)
        line_clean = _strip_unclosed_template_tails(line_clean, tpl_prefixes)
        if is_track_a and start_yr is None:
            # On Track A lists, require a year span for unlinked/redlink precision; still collect explicit (cricketer) blue links
            if "(cricketer" not in line_clean.lower():
                continue

        sm = _SORTNAME_RE.search(line_clean)
        if sm:
            parsed_sn = _parse_sortname_match(sm)
            if parsed_sn is not None:
                target, disp = parsed_sn
                if target is not None and is_candidate_player_link(target):
                    rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a))
                elif target is None and is_track_a and start_yr is not None and team_spec is not None and is_valid_unlinked_table_person_name(disp):
                    rows.append(ParsedListRow(None, disp, list_title, start_yr, end_yr, team_spec, is_track_a))
            continue

        lm = _WIKILINK_RE.search(line_clean)
        if lm:
            target = lm.group(1).strip()
            disp = _DISAMBIG_PARENS_RE.sub("", (lm.group(2) or target).strip()).strip()
            if is_candidate_player_link(target):
                rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a))
            continue

        # Unlinked historical player row (Track A only, must have valid year + strict non-club name)
        if is_track_a and start_yr is not None and team_spec is not None:
            stripped = re.sub(r"'''?", "", line_clean).strip()
            pm = _PLAIN_BULLET_NAME_RE.match(stripped)
            if pm:
                raw_nm = pm.group(1).strip(" ,.-")
                if is_valid_unlinked_table_person_name(raw_nm):
                    rows.append(ParsedListRow(None, raw_nm, list_title, start_yr, end_yr, team_spec, is_track_a))

    # B. Wikitable rows (strictly scope Track A & T20I extraction to player_col_idx / cell 1 — never Notes/Bio/Club/Opponent)
    for table_block in re.split(r"(?m)^\{\|", wikitext)[1:]:
        table_body = table_block.split("\n|}", 1)[0]
        chunks = re.split(r"\n\|-[^\n]*\n", table_body)
        player_col_idx: int | None = None
        header_rowspans: dict[int, int] = {}
        seen_data_row = False
        for chunk in chunks:
            if _is_header_only_chunk(chunk):
                if seen_data_row:
                    header_rowspans = {}
                    seen_data_row = False
                detected_col, header_rowspans = _detect_player_column_index_with_rowspans(chunk, header_rowspans)
                if detected_col is not None:
                    player_col_idx = detected_col
                continue
            seen_data_row = True
            start_yr, end_yr = _parse_year_span(chunk, min_year=min_yr)
            if not _within_bounds(start_yr):
                continue
            role_hint = _infer_t20i_table_role(chunk) if is_t20i_cap_list else None
            cells: list[str] | None = None
            target_col: int | None
            if is_t20i_cap_list:
                cells = _split_wikitable_row_cells(chunk)
                first_body = _parse_cell_span_and_body(cells[0])[2] if cells else ""
                if player_col_idx is not None:
                    target_col = player_col_idx
                elif cells and _SORTNAME_RE.search(first_body):
                    target_col = 0
                elif cells and re.fullmatch(r"\d{1,4}", re.sub(r"[^0-9]", "", first_body)):
                    target_col = 1
                else:
                    target_col = 1
            else:
                target_col = player_col_idx
                if target_col is None and is_track_a:
                    cells = _split_wikitable_row_cells(chunk)
                    first_body = _parse_cell_span_and_body(cells[0])[2] if cells else ""
                    if cells and _SORTNAME_RE.search(first_body):
                        target_col = 0
            if target_col is not None:
                if cells is None:
                    cells = _split_wikitable_row_cells(chunk)
                pcell = _cell_at_logical_col(cells, target_col)
                if pcell is None:
                    continue
                first_body = _parse_cell_span_and_body(cells[0])[2] if cells else ""
                extracted = _extract_player_from_cell(
                    pcell,
                    allow_unlinked_name=bool(is_track_a and start_yr is not None and team_spec is not None),
                    require_cap_num_check=bool(is_t20i_cap_list and target_col == 1),
                    first_cell_body=first_body,
                    num_cells=len(cells),
                )
                if extracted is not None:
                    target, disp = extracted
                    rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))
                continue
            # Fallback for non-Track-A (Track B) squad tables with no detected Player/Name/Cricketer column header
            if is_track_a:
                continue
            row_clean = _strip_html_comments(chunk)
            row_clean = _PAIRED_OR_SELF_REF_RE.sub(" ", row_clean)
            row_clean = _UNPAIRED_REF_RE.sub(" ", row_clean)
            row_clean = _strip_balanced_templates(row_clean, tpl_prefixes)
            row_clean = _strip_media_links(row_clean)
            row_clean = _strip_unclosed_template_tails(row_clean, tpl_prefixes)
            sm = _SORTNAME_RE.search(row_clean)
            if sm:
                parsed_sn = _parse_sortname_match(sm)
                if parsed_sn is not None and parsed_sn[0] is not None and is_candidate_player_link(parsed_sn[0]):
                    rows.append(ParsedListRow(parsed_sn[0], parsed_sn[1], list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))
                continue
            for lm in _WIKILINK_RE.finditer(row_clean):
                target = lm.group(1).strip()
                disp = _DISAMBIG_PARENS_RE.sub("", (lm.group(2) or target).strip()).strip()
                if is_candidate_player_link(target):
                    rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))
                    break

    return rows


def _discover_category_pages(cache: SnapshotCache, root_cats: Sequence[str], max_depth: int = 3, force: bool = False) -> list[str]:
    visited: set[str] = set()
    queue = list(root_cats)
    pages: set[str] = set()
    depth = 0
    while queue and depth < max_depth:
        nxt: list[str] = []
        for cat in sorted(set(queue)):
            if cat in visited:
                continue
            visited.add(cat)
            cmcontinue: str | None = None
            while True:
                params: dict[str, str] = {
                    "action": "query",
                    "list": "categorymembers",
                    "cmtitle": cat,
                    "cmlimit": "500",
                    "format": "json",
                }
                if cmcontinue:
                    params["cmcontinue"] = cmcontinue
                cat_key = f"{cat}|{cmcontinue or ''}"
                ck = f"wlists:cat:{hashlib.sha256(cat_key.encode('utf-8')).hexdigest()[:16]}"
                data = post_mediawiki_json_cached(cache, ck, params, api_url=MEDIAWIKI_API_URL, force=force, pace_seconds=0.05)
                for m in (data.get("query") or {}).get("categorymembers") or []:
                    ns = m.get("ns")
                    title = str(m.get("title") or "").strip()
                    if not title:
                        continue
                    if ns == 0:
                        pages.add(title)
                    elif ns == 14 and title not in visited:
                        nxt.append(title)
                cmcontinue = (data.get("continue") or {}).get("cmcontinue")
                if not cmcontinue:
                    break
        queue = nxt
        depth += 1

    clean_lists = sorted(t for t in pages if _is_cricket_list_title(t))
    return clean_lists


def _discover_squad_pages(cache: SnapshotCache, queries: Sequence[str], force: bool = False) -> list[str]:
    pages: set[str] = set()
    for q in queries:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": q,
            "srnamespace": "0",
            "srlimit": "500",
            "format": "json",
        }
        ck = f"wlists:sq:{hashlib.sha256(q.encode('utf-8')).hexdigest()[:16]}"
        data = post_mediawiki_json_cached(cache, ck, params, api_url=MEDIAWIKI_API_URL, force=force, pace_seconds=0.05)
        for hit in (data.get("query") or {}).get("search") or []:
            title = str(hit.get("title") or "").strip()
            if title and "football" not in title.lower() and "rugby" not in title.lower() and not _is_excluded_list_title(title):
                pages.add(title)
    return sorted(pages)


def _fetch_wikitext_batches(titles: Sequence[str], cache: SnapshotCache, force: bool = False) -> dict[str, str]:
    out: dict[str, str] = {}
    ordered = sorted(set(titles))
    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        params = {
            "action": "query",
            "titles": "|".join(batch),
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "redirects": "1",
            "format": "json",
        }
        ck = f"wlists:rev:{hashlib.sha256('|'.join(batch).encode('utf-8')).hexdigest()[:16]}"
        try:
            data = post_mediawiki_json_cached(cache, ck, params, api_url=MEDIAWIKI_API_URL, force=force, pace_seconds=0.05)
        except Exception:  # noqa: BLE001
            continue
        for page in ((data.get("query") or {}).get("pages") or {}).values():
            title = str(page.get("title") or "").strip()
            revs = page.get("revisions") or []
            if not title or not revs:
                continue
            text = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or ""
            if text:
                out[title] = text
    return out


def _resolve_pageprops_batches(
    titles: Sequence[str],
    cache: SnapshotCache,
    force: bool = False,
) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """
    Batch-resolve Wikipedia link titles via MediaWiki `pageprops`.
    Returns:
      - resolved_qids: raw_title -> (qid, resolved_title) for non-disambiguation pages with a wikibase_item
      - missing_titles: set of raw_titles confirmed to be redlinks (missing pages on enwiki)
    """
    resolved: dict[str, tuple[str, str]] = {}
    missing: set[str] = set()
    ordered = sorted(set(titles))

    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        params = {
            "action": "query",
            "titles": "|".join(batch),
            "prop": "pageprops",
            "ppprop": "wikibase_item|disambiguation",
            "redirects": "1",
            "format": "json",
        }
        ck = f"wlists:pp:{hashlib.sha256('|'.join(batch).encode('utf-8')).hexdigest()[:16]}"
        try:
            data = post_mediawiki_json_cached(cache, ck, params, api_url=MEDIAWIKI_API_URL, force=force, pace_seconds=0.04)
        except Exception:  # noqa: BLE001
            continue
        q = data.get("query") or {}
        norm_map = {n["from"]: n["to"] for n in (q.get("normalized") or []) if "from" in n and "to" in n}
        redir_map = {r["from"]: r["to"] for r in (q.get("redirects") or []) if "from" in r and "to" in r}
        redir_frag = {r["from"]: str(r.get("tofragment") or "") for r in (q.get("redirects") or []) if "from" in r and r.get("tofragment")}

        page_by_title: dict[str, dict[str, Any]] = {}
        for p in (q.get("pages") or {}).values():
            pt = str(p.get("title") or "").strip()
            if pt:
                page_by_title[pt] = p

        blocked_frag_re = re.compile(
            r"(?:family(?:[_\s]+and[_\s]+personal[_\s]+life)?|early[_\s]+and[_\s]+personal[_\s]+life|personal(?:[_\s]+life)?|relatives|children|sons?|daughters?|brothers?|sisters?|fathers?|mothers?|cousins?|early[_\s]+life|legacy|references|notes|see[_\s]+also|squads?|[a-z])",
            re.IGNORECASE,
        )
        for raw in batch:
            cur = norm_map.get(raw, raw)
            hit_bad_frag = False
            for _ in range(4):
                if cur in redir_map:
                    hop_frag = redir_frag.get(cur, "")
                    if hop_frag and blocked_frag_re.fullmatch(hop_frag.strip()):
                        hit_bad_frag = True
                        break
                    cur = redir_map[cur]
                else:
                    break
            if hit_bad_frag or cur.lower().startswith("list of "):
                continue
            p = page_by_title.get(cur)
            if p is None:
                continue
            if "missing" in p:
                missing.add(raw)
                continue
            pp = p.get("pageprops") or {}
            if "disambiguation" in pp:
                continue
            qid = str(pp.get("wikibase_item") or "").strip().upper()
            if is_valid_wikidata_qid(qid):
                resolved[raw] = (qid, cur)

    return resolved, missing


def _fetch_wikidata_entities_batch(
    qids: Sequence[str],
    cache: SnapshotCache,
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    """Fetch Wikidata entity claims + en/mul labels in 50-QID batches via wbgetentities (cached, zero SPARQL timeout)."""
    out: dict[str, dict[str, Any]] = {}
    ordered = sorted({q.upper() for q in qids if is_valid_wikidata_qid(q)})
    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        url = (
            f"{WIKIDATA_API_URL}?action=wbgetentities&ids={'|'.join(batch)}"
            "&props=claims|labels&languages=en|mul&format=json"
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


def _claim_item_qids(claims: dict[str, Any], prop: str) -> list[str]:
    vals: list[str] = []
    for stmt in claims.get(prop) or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, dict) and isinstance(dv.get("id"), str):
            q = dv["id"].upper()
            if is_valid_wikidata_qid(q):
                vals.append(q)
    return vals


def _claim_strings(claims: dict[str, Any], prop: str) -> list[str]:
    vals: list[str] = []
    for stmt in claims.get(prop) or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, str) and dv.strip():
            vals.append(dv.strip())
    return vals


def _claim_birth_date(claims: dict[str, Any]) -> date | None:
    for stmt in claims.get("P569") or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, dict):
            time_str = str(dv.get("time") or "")
            prec = int(dv.get("precision") or 0)
            if prec >= 11:
                m = re.match(r"^[+](\d{4})-(\d{2})-(\d{2})T", time_str)
                if m:
                    yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    if 1700 <= yr <= 2020 and 1 <= mo <= 12 and 1 <= dy <= 31:
                        try:
                            return date(yr, mo, dy)
                        except ValueError:
                            pass
    return None


def _ensure_comp_meta(
    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta],
    spec: ListTeamSpec,
    season_year: int,
) -> None:
    season_label = str(season_year)
    key = (spec.competition_slug, season_label)
    if key in comp_metas:
        return
    if spec.competition_slug == WOMENS_DOMESTIC_COMP_META[0]:
        c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = WOMENS_DOMESTIC_COMP_META
    elif spec.competition_slug == T20I_CAPS_ARCHIVE_COMP_META[0]:
        c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = T20I_CAPS_ARCHIVE_COMP_META
    elif spec.competition_slug == WOMENS_T20I_CAPS_ARCHIVE_COMP_META[0]:
        c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = WOMENS_T20I_CAPS_ARCHIVE_COMP_META
    else:
        cdef = P54_COMPETITION_DEFS.get(spec.competition_slug)
        if cdef is None:
            return
        c_name, c_short, c_tier, c_country, c_body = cdef
        c_fmt, c_gen = P54_COMPETITION_FORMAT_GENDER.get(spec.competition_slug, ("first_class", "men"))
        c_slug = spec.competition_slug
    comp_metas[key] = CompetitionSeasonMeta(
        competition_slug=c_slug,
        competition_name=c_name,
        short_name=c_short,
        format=c_fmt,  # type: ignore[arg-type]
        gender=c_gen,  # type: ignore[arg-type]
        tier_level=c_tier,
        country=c_country,
        governing_body=c_body,
        season_label=season_label,
        season_start_year=season_year,
        coverage_status="roster_only",
        source_id="wikipedia_lists",
        source_url="https://en.wikipedia.org/wiki/Category:Lists_of_cricketers",
    )


def run(
    cache: SnapshotCache,
    existing_qids: set[str] | None = None,
    existing_norm_names: dict[str, list[int | None]] | None = None,
    existing_qid_gender: dict[str, str] | None = None,
    blocked_collision_qids: set[str] | None = None,
    list_limit: int = 0,
    squad_limit: int = 0,
    force: bool = False,
) -> WikipediaListsResult:
    """
    Execute English Wikipedia cricketer list & squad harvesting (CC-BY-SA 4.0).

    - existing_qids: Wikidata QIDs already in PostgreSQL.
    - existing_norm_names: normalized_name -> list of known career/birth years (for zero-homonym-collision guard).
    - existing_qid_gender: qid -> 'men'|'women' for gender-aligned roster stint attachment.
    - blocked_collision_qids: Wikidata QIDs quarantined in ERQ (multi_qid_external_id_collision) — never silently link.
    """
    res = WikipediaListsResult()
    known_qids = {q.upper() for q in (existing_qids or set())}
    blocked_qids = {q.upper() for q in (blocked_collision_qids or set())}
    known_norms = existing_norm_names or {}
    qid_gender_map = dict(existing_qid_gender or {})

    track_a_titles = _discover_category_pages(cache, ROOT_LIST_CATEGORIES, max_depth=4, force=force)
    if list_limit > 0:
        track_a_titles = track_a_titles[:list_limit]
    track_b_titles = _discover_squad_pages(cache, SQUAD_SEARCH_QUERIES, force=force)
    track_b_titles = [t for t in track_b_titles if t not in set(track_a_titles)]
    if squad_limit > 0:
        track_b_titles = track_b_titles[:squad_limit]

    all_wikitext = _fetch_wikitext_batches([*track_a_titles, *track_b_titles], cache=cache, force=force)

    parsed_rows: list[ParsedListRow] = []
    for title in track_a_titles:
        txt = all_wikitext.get(title)
        if not txt:
            continue
        spec = classify_list_page_team(title)
        parsed_rows.extend(parse_list_wikitext(title, txt, spec, is_track_a=True))
        res.track_a_lists_parsed += 1

    for title in track_b_titles:
        txt = all_wikitext.get(title)
        if not txt:
            continue
        spec = (
            classify_list_page_team(title)
            if title.lower().startswith("list of ") and _is_cricket_list_title(title)
            else None
        )
        if spec is not None:
            parsed_rows.extend(parse_list_wikitext(title, txt, spec, is_track_a=True))
            res.track_a_lists_parsed += 1
        else:
            parsed_rows.extend(parse_list_wikitext(title, txt, None, is_track_a=False))
            res.track_b_squads_parsed += 1

    # Batch-resolve all unique blue-link targets via MediaWiki pageprops
    unique_targets = sorted({r.wiki_target for r in parsed_rows if r.wiki_target})
    resolved_links, missing_targets = _resolve_pageprops_batches(unique_targets, cache=cache, force=force)
    res.blue_links_resolved = len(resolved_links)

    # Identify unseen Wikidata QIDs from blue links and verify human cricketer status via wbgetentities
    unseen_qid_to_context: dict[str, tuple[str, ListTeamSpec | None]] = {}
    for row in parsed_rows:
        if row.wiki_target and row.wiki_target in resolved_links:
            qid, res_title = resolved_links[row.wiki_target]
            if (
                row.team_spec is not None
                and row.team_spec.competition_slug in (T20I_CAPS_ARCHIVE_COMP_META[0], WOMENS_T20I_CAPS_ARCHIVE_COMP_META[0])
                and (qid, row.team_spec.team_name) in KNOWN_MISLINKED_T20I_CAP_LINKS
            ):
                continue
            if qid in blocked_qids:
                continue
            if qid not in known_qids and qid not in unseen_qid_to_context:
                unseen_qid_to_context[qid] = (res_title, row.team_spec)

    wd_entities = _fetch_wikidata_entities_batch(list(unseen_qid_to_context.keys()), cache=cache, force=force)

    verified_new_qids: set[str] = set()
    for qid, (res_title, spec) in sorted(unseen_qid_to_context.items()):
        ent = wd_entities.get(qid)
        if not ent:
            continue
        claims = ent.get("claims") or {}
        p31 = set(_claim_item_qids(claims, "P31"))
        if "Q5" not in p31:
            continue
        p106 = set(_claim_item_qids(claims, "P106"))
        p2697 = _claim_strings(claims, "P2697")
        p2698 = _claim_strings(claims, "P2698")
        # Strict human cricketer gate: P106=cricketer OR P2697 OR P2698 OR explicit "(cricketer)" article title
        is_cricketer = (
            "Q12299841" in p106
            or bool(p2697)
            or bool(p2698)
            or "(cricketer" in res_title.lower()
        )
        if not is_cricketer:
            continue

        labels = ent.get("labels") or {}
        raw_lbl = (labels.get("en") or {}).get("value") or (labels.get("mul") or {}).get("value") or res_title
        full_name = _DISAMBIG_PARENS_RE.sub("", str(raw_lbl).strip()).strip()
        if not full_name or len(full_name) < 3:
            continue

        p21 = set(_claim_item_qids(claims, "P21"))
        gender: Gender = "men"
        gender_verified = False
        if p21 & FEMALE_P21_QIDS:
            gender = "women"
            gender_verified = True
        elif p21 & MALE_P21_QIDS:
            gender = "men"
            gender_verified = True
        elif spec is not None:
            gender = spec.gender

        dob = _claim_birth_date(claims)
        nat = spec.country if (spec and spec.country in CANONICAL_CRICKET_NATIONS) else "Unknown"
        ext_ids: dict[str, str] = {"wikidata": qid}
        if p2697:
            ext_ids["cricinfo_key"] = p2697[0]
        if p2698:
            ext_ids["cricketarchive_key"] = p2698[0]

        res.people.append(
            PersonRecord(
                full_name=full_name,
                source_id="wikidata",
                nationality=nat,
                gender=gender,
                birth_date=dob,
                birth_year=dob.year if dob else None,
                external_ids=ext_ids,
                source_url=f"https://www.wikidata.org/wiki/{qid}",
                gender_verified=gender_verified,
            )
        )
        verified_new_qids.add(qid)
        qid_gender_map[qid] = gender
        res.new_enwiki_sitelinks[qid] = res_title
        res.new_wikidata_cricketers += 1

    # Merge any newly discovered enwiki sitelinks into .raw_cache/wikidata_enwiki_sitelinks.json
    if res.new_enwiki_sitelinks:
        sl_file = cache.root / "wikidata_enwiki_sitelinks.json"
        prior_p2697, prior_p2698, prior_p106 = 0, 0, 0
        if sl_file.is_file():
            try:
                raw_sl = json.loads(sl_file.read_text(encoding="utf-8"))
                prior_p2697 = int(raw_sl.get("p2697_count") or 0)
                prior_p2698 = int(raw_sl.get("p2698_only_count") or 0)
                prior_p106 = int(raw_sl.get("p106_only_count") or 0)
            except Exception:  # noqa: BLE001
                pass
        existing_sl = load_enwiki_sitelinks(cache.root)
        merged_sl = dict(existing_sl)
        merged_sl.update(res.new_enwiki_sitelinks)
        truly_new_p106 = len(set(res.new_enwiki_sitelinks) - set(existing_sl))
        write_enwiki_sitelinks(
            cache.root,
            merged_sl,
            p2697_count=prior_p2697,
            p2698_only_count=prior_p2698,
            p106_only_count=prior_p106 + truly_new_p106,
        )

    # Emit roster_only stints for Track A rows (both known/new Wikidata QIDs AND genuine redlinks/unlinked historical players)
    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}
    seen_redlink_ext: set[str] = set()
    seen_stint_keys: set[tuple[str, str, str, str]] = set()
    created_redlink_norms: dict[str, list[int]] = {}

    current_year = date.today().year
    for row in parsed_rows:
        if not row.is_track_a or row.team_spec is None or row.start_year is None:
            continue
        spec = row.team_spec
        if row.start_year < 1701 or row.start_year == 1800 or row.start_year > current_year:
            continue
        list_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(row.list_title.replace(' ', '_'))}"

        # Case 1: Blue-linked row with verified Wikidata QID (existing or newly added)
        if row.wiki_target and row.wiki_target in resolved_links:
            qid, _ = resolved_links[row.wiki_target]
            if qid in blocked_qids:
                continue
            if qid not in known_qids and qid not in verified_new_qids:
                continue
            if (
                spec.competition_slug in (T20I_CAPS_ARCHIVE_COMP_META[0], WOMENS_T20I_CAPS_ARCHIVE_COMP_META[0])
                and (qid, spec.team_name) in KNOWN_MISLINKED_T20I_CAP_LINKS
            ):
                continue
            p_gender = qid_gender_map.get(qid)
            if p_gender and p_gender != spec.gender:
                continue
            s_key = (qid, spec.competition_slug, str(row.start_year), spec.team_slug)
            if s_key in seen_stint_keys:
                continue
            seen_stint_keys.add(s_key)
            _ensure_comp_meta(comp_metas, spec, row.start_year)
            res.player_seasons.append(
                PlayerSeasonAggregate(
                    cricsheet_id=None,
                    wikidata_qid=qid,
                    player_name=row.display_name,
                    team_slug=spec.team_slug,
                    team_name=spec.team_name,
                    team_type=spec.team_type,
                    team_country=spec.country,
                    competition_slug=spec.competition_slug,
                    season_label=str(row.start_year),
                    season_start_year=row.start_year,
                    format=spec.format,
                    matches=0,
                    source_id="wikipedia_lists",
                    source_url=list_url,
                )
            )
            res.roster_stints_emitted += 1
            continue

        # Case 2: Redlink (confirmed missing page) or unlinked dated historical player on official Track A list
        is_redlink = bool(row.wiki_target and row.wiki_target in missing_targets)
        is_unlinked = row.wiki_target is None
        if not is_redlink and not is_unlinked:
            continue
        clean_name = _DISAMBIG_PARENS_RE.sub("", row.display_name).strip()
        if not is_valid_historical_person_name(clean_name):
            continue
        norm = normalize_name(clean_name)
        if not norm:
            continue

        # Homonym safety check: do NOT create duplicate if same normalized_name already exists in DB within 55 years (or unknown era)
        existing_yrs = known_norms.get(norm)
        if existing_yrs is not None:
            if any(ey is None or abs(ey - row.start_year) < 55 for ey in existing_yrs):
                continue

        # Also avoid duplicating the same redlink player across two county lists within 30 years
        prior_yrs = created_redlink_norms.get(norm, [])
        if any(abs(py - row.start_year) <= 30 for py in prior_yrs):
            continue

        if spec.country in CANONICAL_CRICKET_NATIONS:
            nat = spec.country
        else:
            inferred_nat = None
            for pat, ctry, _ in _LIST_COUNTRY_HINTS:
                if pat in spec.team_name.lower() or pat in row.list_title.lower():
                    inferred_nat = ctry
                    break
            nat = inferred_nat or "Unknown"
        ext_id = f"{spec.team_slug}:{slugify(clean_name)}:{row.start_year}"
        if ext_id in seen_redlink_ext:
            continue
        seen_redlink_ext.add(ext_id)
        created_redlink_norms.setdefault(norm, []).append(row.start_year)

        res.people.append(
            PersonRecord(
                full_name=clean_name,
                source_id="wikipedia_lists",
                nationality=nat,
                gender=spec.gender,
                role=row.role_hint or "unknown",
                external_ids={"wikipedia_lists": ext_id},
                source_url=list_url,
                gender_verified=(spec.gender == "women"),
            )
        )
        res.new_redlink_or_unlinked_cricketers += 1

        _ensure_comp_meta(comp_metas, spec, row.start_year)
        res.player_seasons.append(
            PlayerSeasonAggregate(
                cricsheet_id=None,
                wikidata_qid=None,
                external_id=ext_id,
                player_name=clean_name,
                team_slug=spec.team_slug,
                team_name=spec.team_name,
                team_type=spec.team_type,
                team_country=spec.country,
                competition_slug=spec.competition_slug,
                season_label=str(row.start_year),
                season_start_year=row.start_year,
                format=spec.format,
                matches=0,
                source_id="wikipedia_lists",
                source_url=list_url,
            )
        )
        res.roster_stints_emitted += 1

    res.competition_seasons = list(comp_metas.values())
    return res
