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
     (`1801 <= year <= 2026`) pass strict human-name validation and era-aware homonym checks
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
)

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
)

BAD_NAME_WORDS: frozenset[str] = frozenset(
    {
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
    r"\b(1[89]\d\d|20[012]\d)(?:\s*[–\-]\s*(1[89]\d\d|20[012]\d|present|\d{2}))?\b",
    re.IGNORECASE,
)
_SORTNAME_RE = re.compile(
    r"\{\{sortname\|([^|}]*)\|([^|}]+)(?:\|([^}]*))?\}\}",
    re.IGNORECASE,
)


def _parse_sortname_match(sm: re.Match[str]) -> tuple[str | None, str] | None:
    """Parse {{sortname|First|Last|...}} returning (wiki_target_or_None_if_nolink, display_name)."""
    first = sm.group(1).strip()
    last = sm.group(2).strip()
    disp = f"{first} {last}".strip() if first else last
    if not disp:
        return None
    rest = sm.group(3) or ""
    nolink = False
    explicit_target: str | None = None
    for part in rest.split("|"):
        p = part.strip()
        if not p:
            continue
        low_p = p.lower()
        if low_p.startswith("nolink="):
            if low_p.split("=", 1)[1].strip() not in ("", "0", "no", "false"):
                nolink = True
        elif "=" in p:
            continue
        elif explicit_target is None:
            explicit_target = p
    if nolink:
        return (None, disp)
    return (explicit_target or disp, disp)
_WIKILINK_RE = re.compile(r"\[\[([^|\]]+)(?:\|([^\]]+))?\]\]")
_PLAIN_BULLET_NAME_RE = re.compile(
    r"^([A-Z][A-Za-zÀ-ÿ'’.\-]+(?:\s+[A-Za-zÀ-ÿ'’.\-]+){1,4})\s*(?:\(|,|–|-|\b1[89]\d\d\b|\b20[012]\d\b)"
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
    ("burmese", "Myanmar", "sri-lanka-major-league-tournament"),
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
    ("victoria", "Australia", "sheffield-shield"),
    ("new south wales", "Australia", "sheffield-shield"),
    ("queensland", "Australia", "sheffield-shield"),
    ("tasmania", "Australia", "sheffield-shield"),
    ("west indies", "West Indies", "west-indies-first-class-championship"),
    ("barbados", "West Indies", "west-indies-first-class-championship"),
    ("jamaica", "West Indies", "west-indies-first-class-championship"),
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
    return True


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
    if any(bad in low for bad in EXCLUDED_LIST_TITLE_TOKENS):
        return None
    if not low.startswith("list of "):
        return None
    # Skip Test & ODI international cap lists (handled by wikipedia_caps.py)
    if re.search(r"\b(?:test|odi)\s+cricketers\b", low):
        return None

    gender: Gender = "women" if re.search(r"\bwomen'?s?\b|\bfemale\b|\bladies\b", low) else "men"

    # 0. Official ICC Men's & Women's T20I International Cap Lists (captures thousands of Associate & Women T20I players!)
    t20i_m = re.match(
        r"^List of\s+(.+?)\s+(?:(women'?s?)\s+)?Twenty20 International cricketers$",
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
    core = re.sub(r"\s*\(\d{4}[–\-](?:\d{4}|present)\)\s*$", "", core, flags=re.IGNORECASE)
    core = re.sub(
        r"\s+(?:women'?s?\s+)?(?:representative\s+|first[- ]class\s+|list\s+a\s+|twenty20\s+|international\s+)?(?:cricketers|players|captains)$",
        "",
        core,
        flags=re.IGNORECASE,
    ).strip()
    core_clean = re.sub(r"\s+cricket(?:\s+club|\s+team)?$", "", core, flags=re.IGNORECASE).strip() or core
    if not core or len(core) < 3:
        return None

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

    # 2. Country/circuit heuristic fallback for historical domestic/club lists
    core_low = core.lower()
    for pat, country, comp_slug in _LIST_COUNTRY_HINTS:
        if pat in core_low:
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


def _parse_year_span(text: str, *, min_year: int = 1801) -> tuple[int | None, int | None]:
    # Strip disambiguator parentheticals like "(cricketer, born 1998)" before matching career years
    cleaned = re.sub(r"\([^)]*\bborn\s+\d{4}[^)]*\)", "", text, flags=re.IGNORECASE)
    for m in _YEAR_SPAN_RE.finditer(cleaned):
        start_yr = int(m.group(1))
        if start_yr < min_year or start_yr > 2026:
            continue
        end_raw = m.group(2)
        end_yr: int | None = start_yr
        if end_raw:
            if end_raw.lower() == "present":
                end_yr = 2026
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
    is_t20i_cap_list = bool(
        team_spec
        and team_spec.competition_slug in (T20I_CAPS_ARCHIVE_COMP_META[0], WOMENS_T20I_CAPS_ARCHIVE_COMP_META[0])
    )

    min_yr = 2004 if is_t20i_cap_list else 1801

    # A. Bullet lines
    for line in re.findall(r"^\*\s*(.+)$", wikitext, re.M):
        start_yr, end_yr = _parse_year_span(line, min_year=min_yr)
        if is_track_a and start_yr is None:
            # On Track A lists, require a year span for unlinked/redlink precision; still collect explicit (cricketer) blue links
            if "(cricketer" not in line.lower():
                continue

        sm = _SORTNAME_RE.search(line)
        if sm:
            parsed_sn = _parse_sortname_match(sm)
            if parsed_sn is not None:
                target, disp = parsed_sn
                if target is not None and is_candidate_player_link(target):
                    rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a))
                elif target is None and is_track_a and start_yr is not None and team_spec is not None and is_valid_historical_person_name(disp):
                    rows.append(ParsedListRow(None, disp, list_title, start_yr, end_yr, team_spec, is_track_a))
            continue

        lm = _WIKILINK_RE.search(line)
        if lm:
            target = lm.group(1).strip()
            disp = _DISAMBIG_PARENS_RE.sub("", (lm.group(2) or target).strip()).strip()
            if is_candidate_player_link(target):
                rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a))
            continue

        # Unlinked historical player row (Track A only, must have valid year + strict name)
        if is_track_a and start_yr is not None and team_spec is not None:
            stripped = re.sub(r"'''?", "", line).strip()
            pm = _PLAIN_BULLET_NAME_RE.match(stripped)
            if pm:
                raw_nm = pm.group(1).strip(" ,.-")
                if is_valid_historical_person_name(raw_nm):
                    rows.append(ParsedListRow(None, raw_nm, list_title, start_yr, end_yr, team_spec, is_track_a))

    # B. Wikitable rows
    for chunk in re.split(r"\n\|-[^\n]*\n", wikitext)[1:]:
        start_yr, end_yr = _parse_year_span(chunk, min_year=min_yr)
        role_hint = _infer_t20i_table_role(chunk) if is_t20i_cap_list else None
        sm = _SORTNAME_RE.search(chunk)
        if sm:
            parsed_sn = _parse_sortname_match(sm)
            if parsed_sn is not None:
                target, disp = parsed_sn
                if target is not None and is_candidate_player_link(target):
                    rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))
                elif target is None and is_track_a and start_yr is not None and team_spec is not None and is_valid_historical_person_name(disp):
                    rows.append(ParsedListRow(None, disp, list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))
            continue
        matched_link = False
        for lm in _WIKILINK_RE.finditer(chunk):
            target = lm.group(1).strip()
            disp = _DISAMBIG_PARENS_RE.sub("", (lm.group(2) or target).strip()).strip()
            if is_candidate_player_link(target):
                rows.append(ParsedListRow(target, disp, list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))
                matched_link = True
                break
        # Unlinked player cell in official T20I cap tables (cell 1 after cap number)
        if not matched_link and is_t20i_cap_list and start_yr is not None and team_spec is not None:
            cells = [c.strip() for c in re.split(r"\|\||\n\|", chunk)]
            if len(cells) >= 4 and re.fullmatch(r"\d{1,4}", re.sub(r"[^0-9]", "", cells[0])):
                raw_cell = re.sub(r"'''?|<[^>]+>|\{\{[^}]+\}\}", "", cells[1]).strip()
                raw_cell = re.sub(r"^[^|]+\|", "", raw_cell).strip()
                raw_cell = re.sub(r"[†*#]+$", "", raw_cell).strip()
                if is_valid_historical_person_name(raw_cell):
                    rows.append(ParsedListRow(None, raw_cell, list_title, start_yr, end_yr, team_spec, is_track_a, role_hint))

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

    clean_lists = sorted(
        t
        for t in pages
        if any(k in t.lower() for k in ("cricketer", "cricket club player", "cricket team", "captains", "first-class", "list a", "twenty20"))
        and not any(b in t.lower() for b in EXCLUDED_LIST_TITLE_TOKENS)
    )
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
            if title and "football" not in title.lower() and "rugby" not in title.lower():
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

        page_by_title: dict[str, dict[str, Any]] = {}
        for p in (q.get("pages") or {}).values():
            pt = str(p.get("title") or "").strip()
            if pt:
                page_by_title[pt] = p

        for raw in batch:
            cur = norm_map.get(raw, raw)
            for _ in range(4):
                if cur in redir_map:
                    cur = redir_map[cur]
                else:
                    break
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
    list_limit: int = 0,
    squad_limit: int = 0,
    force: bool = False,
) -> WikipediaListsResult:
    """
    Execute English Wikipedia cricketer list & squad harvesting (CC-BY-SA 4.0).

    - existing_qids: Wikidata QIDs already in PostgreSQL.
    - existing_norm_names: normalized_name -> list of known career/birth years (for zero-homonym-collision guard).
    - existing_qid_gender: qid -> 'men'|'women' for gender-aligned roster stint attachment.
    """
    res = WikipediaListsResult()
    known_qids = {q.upper() for q in (existing_qids or set())}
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
        spec = classify_list_page_team(title) if title.lower().startswith("list of ") else None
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
        write_enwiki_sitelinks(
            cache.root,
            merged_sl,
            p2697_count=prior_p2697,
            p2698_only_count=prior_p2698,
            p106_only_count=prior_p106 + len(res.new_enwiki_sitelinks),
        )

    # Emit roster_only stints for Track A rows (both known/new Wikidata QIDs AND genuine redlinks/unlinked historical players)
    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}
    seen_redlink_ext: set[str] = set()
    seen_stint_keys: set[tuple[str, str, str, str]] = set()
    created_redlink_norms: dict[str, list[int]] = {}

    for row in parsed_rows:
        if not row.is_track_a or row.team_spec is None or row.start_year is None:
            continue
        spec = row.team_spec
        if row.start_year <= 1800 or row.start_year > 2026:
            continue
        list_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(row.list_title.replace(' ', '_'))}"

        # Case 1: Blue-linked row with verified Wikidata QID (existing or newly added)
        if row.wiki_target and row.wiki_target in resolved_links:
            qid, _ = resolved_links[row.wiki_target]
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
                role=row.role_hint or "all_rounder",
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
