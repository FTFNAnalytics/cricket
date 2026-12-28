"""
Wikisource Pre-1929 Public Domain Cricket Biographies Harvester (`wikisource_pd`).

Parses openly licensed pre-1929 Public Domain biographical dictionary entries from English
Wikisource across:
  - Dictionary of National Biography (1885-1900, 1901, 1912, 1927 supplements)
  - The Indian Biographical Dictionary (1915)
  - Thom's Irish Who's Who (1923)
  - Alumni Oxonienses (1888-1892)
  - The Dictionary of Australasian Biography (1892)
  - 1911 Encyclopædia Britannica

Strict zero-fabrication (`coverage_status = 'roster_only'`, `matches = 0`, all 14 stat columns
NULL, `advanced_stats = '{}'`), explicit cricketer-role verification (rejecting patrons,
presidents, secretaries, authors, fiction, insects, places), and middle-name + alias-aware
era homonym protection.

License: Public Domain (pre-1929 works hosted on en.wikisource.org).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import gzip
import hashlib
import html as html_lib
from html.parser import HTMLParser
import json
import re
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from ..cache import SnapshotCache
from ..http import USER_AGENT, _parse_retry_after, post_mediawiki_json_cached
from ..models import CompetitionSeasonMeta, PersonRecord, PlayerSeasonAggregate
from ..normalize import normalize_name, slugify
from .internet_archive_pd import (
    COMP_AUS_CLUB,
    COMP_ENG_CLUB,
    COMP_IN_CLUB,
    COMP_NZ_CLUB,
    COMP_SA_CLUB,
    VERIFIED_HISTORICAL_CLUBS,
)
from .wikipedia_lists import is_valid_historical_person_name

WIKISOURCE_API_URL = "https://en.wikisource.org/w/api.php"
WIKISOURCE_PACE_SECONDS = 1.0
WIKISOURCE_MAX_ATTEMPTS = 6
WIKISOURCE_CRICKET_CATEGORY = "Category:Biographies of cricketers"

# Separate single-term queries (MediaWiki ElasticSearch parses `intitle:"X" ("a" OR "b")` loosely).
WIKISOURCE_SEARCH_QUERIES: tuple[str, ...] = (
    'intitle:"Dictionary of National Biography" "cricketer"',
    'intitle:"Dictionary of National Biography, 1885-1900" "cricket"',
    'intitle:"Dictionary of National Biography, 1901 supplement" "cricket"',
    'intitle:"Dictionary of National Biography, 1912 supplement" "cricket"',
    'intitle:"Dictionary of National Biography, 1927 supplement" "cricket"',
    'intitle:"Dictionary of National Biography, 1927 supplement" "cricketer"',
    'intitle:"The Indian Biographical Dictionary (1915)" "cricket"',
    'intitle:"The Indian Biographical Dictionary (1915)" "cricketer"',
    'intitle:"Thom\'s Irish Who\'s Who" "cricket"',
    'intitle:"Alumni Oxonienses" "cricket"',
    'intitle:"The Dictionary of Australasian Biography" "cricketer"',
    'intitle:"The Dictionary of Australasian Biography" "cricket"',
    'intitle:"Men-at-the-Bar" "cricket"',
    'intitle:"1911 Encyclopædia Britannica" "cricketer"',
)
# Backwards-compatible alias
DNB_SEARCH_QUERIES = WIKISOURCE_SEARCH_QUERIES

_WORK_RULES: tuple[tuple[str, str, str, str, int], ...] = (
    # (title_prefix, ext_id_prefix, default_country, label, pub_year)
    ("Dictionary of National Biography, 1927 supplement/", "ws-dnb1927", "England", "dnb_1927", 1927),
    ("Dictionary of National Biography, 1912 supplement/", "ws-dnb1912", "England", "dnb_1912", 1912),
    ("Dictionary of National Biography, 1901 supplement/", "ws-dnb1901", "England", "dnb_1901", 1901),
    ("Dictionary of National Biography, 1885-1900/", "ws-dnb", "England", "dnb_1885", 1900),
    ("Dictionary of National Biography/", "ws-dnb", "England", "dnb", 1900),
    ("The Indian Biographical Dictionary (1915)/", "ws-ind1915", "India", "indian_bio_1915", 1915),
    ("Thom's Irish Who's Who/", "ws-thoms", "Ireland", "thoms_1923", 1923),
    ("Alumni Oxonienses: the Members of the University of Oxford, 1715-1886/", "ws-alumox", "England", "alumni_ox", 1888),
    ("Alumni Oxonienses: the Members of the University of Oxford, 1500-1714/", "ws-alumox", "England", "alumni_ox", 1891),
    ("The Dictionary of Australasian Biography/", "ws-ausbio", "Australia", "australasian_bio", 1892),
    ("Men-at-the-Bar/", "ws-matb", "England", "men_at_the_bar", 1885),
    ("1911 Encyclopædia Britannica/", "ws-eb1911", "England", "eb_1911", 1911),
)

_SKIP_ENTRY_RE = re.compile(
    r"(?:^|/)(?:Contents|Index|Errata|Preface|Introduction|Appendix|Abbreviations|Cricket|Denotation|Bat|Ball|Wicket|Nawanagar|List of|Volume \d+|Vol\s+\d+|Supplement|Cricket\s*\([^)]*\))$"
    r"|/Vol\s+\d+:"
    r"|\b(?:Earls? of|Dukes? of|Marquess(?:es)? of|Viscounts? of|Counts? of|Barons? of|Kings? of|Queens? of|History of|University of|College|School|Parish|Regiment|Battle of)\b",
    re.I,
)

_HONORIFIC_PREFIX_RE = re.compile(
    r"^(?:(?:The\s+)?(?:His\s+Honour|Her\s+Honour|Very\s+|Most\s+|Right\s+|Rt\.?\s+)?(?:Hon\.?|Rev\.?|Reverend|Sir|Lord|Lady|Dr\.?|Prof\.?|Professor|Capt\.?|Captain|Col\.?|Colonel|Lt\.?[\s\-]?Col\.?|Lieut\.?[\s\-]?Col\.?|Brig\.?[\s\-]?General|Brig\.?[\s\-]?Gen\.?|Major[\s\-]?General|Maj\.?[\s\-]?Gen\.?|Major|Maj\.?|Lieut\.?|Lt\.?|Gen\.?|General|Admiral|Rear[\s\-]?Admiral|Commander|Archdeacon|Bishop|Dean|Canon|Venerable|Father|His\s+Honour|Mr\.?)\s+)+",
    re.I,
)
_TRAILING_TITLE_RE = re.compile(
    r",\s*(?:\d+(?:st|nd|rd|th)\s+(?:Baron|Earl|Viscount|Marquess|Duke|Baronet)|Bt\.?|Bart\.?|K\.?C\.?B\.?|C\.?B\.?|C\.?M\.?G\.?|K\.?C\.?S\.?I\.?|C\.?S\.?I\.?|C\.?I\.?E\.?|D\.?S\.?O\.?|M\.?C\.?|O\.?B\.?E\.?|K\.?C\.?|M\.?P\.?|J\.?P\.?|F\.?R\.?S\.?|D\.?D\.?|M\.?A\.?|LL\.?D\.?|Jr\.?|Sr\.?|jun\.?|sen\.?)(?:\b.*)?$",
    re.I,
)
_DNB_TITLE_NAME_RE = re.compile(r"Dictionary of National Biography,\s*[^/]+/(.+)$")
_SURNAME_FIRST_RE = re.compile(r"^([^,]+),\s*(.+)$")
_YEAR_RE = re.compile(r"\b(17[4-9]\d|18[0-9]{2}|19[0-2]\d)\b")
_BIRTH_DEATH_RE = re.compile(r"\((?:[A-Za-z0-9., ]{0,25})?(17[0-9]{2}|18[0-9]{2}|19[0-2]\d)\s*[–\-—]\s*(17[0-9]{2}|18[0-9]{2}|19[0-2]\d)?")
_BORN_RE = re.compile(
    r"\b(?:b\.|born)\s+(?:[A-Za-z.' ]{1,25},\s*)?(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(?:[A-Za-z]{3,9}\.?\s+)?(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(17[0-9]{2}|18[0-9]{2}|19[0-2]\d)\b",
    re.I,
)
_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_BIRTH_DATE_FULL_RE = re.compile(
    r"\b(?:b\.|born)\s+(\d{1,2})(?:st|nd|rd|th)?\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+(17[0-9]{2}|18[0-9]{2}|19[0-2]\d)\b",
    re.I,
)

# Strict positive cricket-playing phrasing requiring representative/FC/county/national/prominent credentials
# (deliberately excludes casual school/college/recreation mentions like "played cricket", "fair cricketer", etc.)
_CRICKET_SIDES_RE = (
    r"england|australia|ireland|scotland|india|south africa|new zealand|west indies|"
    r"gentlemen\s+of\s+ireland|gentlemen|players|m\.?c\.?c\.?|marylebone|"
    r"dublin\s+university|oxford\s+university|cambridge\s+university|"
    r"kent|surrey|sussex|yorkshire|lancashire|middlesex|the\s+middlesex\s+county|"
    r"nottinghamshire|gloucestershire|somerset|hampshire|essex|derbyshire|"
    r"warwickshire|leicestershire|worcestershire|northamptonshire|"
    r"new\s+south\s+wales|victoria|south\s+australia|tasmania|queensland|parsee|parsees"
)

_CRICKETER_POSITIVE_RE = re.compile(
    r"(?:"
    r"\b(?:english|australian|irish|scottish|welsh|indian|parsee|parsi|south african|west indian|new zealand|famous|celebrated|well[\s\-]?known|notable|noted|distinguished|professional|first[\s\-]?class|county|test|all[\s\-]?england|eminent)\s+(?:cricketer|batsman|bowler|wicket[\s\-]?keeper)\b"
    r"|\(\s*[^)]{0,45}\)\s*,\s*(?:[a-z]+\s+){0,2}(?:cricketer|batsman|bowler|wicket[\s\-]?keeper)\b"
    r"|\bplayed\s+(?:first[\s\-]?class|county|test|international|representative)\s+cricket\b"
    rf"|\bplayed\s+cricket\s+for\s+(?:the\s+)?(?:{_CRICKET_SIDES_RE})\b"
    rf"|\bplayed\s+for\s+(?:the\s+)?(?:{_CRICKET_SIDES_RE})\b.{{0,40}}\b(?:cricket|batsman|bowler|wicket)\b"
    rf"|\bcaptain(?:ed|ing)?\s+(?:of\s+)?(?:the\s+)?(?:{_CRICKET_SIDES_RE})\s+(?:cricket\s+)?(?:eleven|xi|team|club)\b"
    r"|\b(?:fast|slow|left[\s\-]?arm|right[\s\-]?arm|underhand|round[\s\-]?arm|lob|medium[\s\-]?pace|leg[\s\-]?break|off[\s\-]?break)\s+bowler\b"
    r"|\bwicket[\s\-]?keeper\b"
    r"|\bin\s+the\s+(?:oxford|cambridge|all[\s\-]?england|australian|english|irish|indian|parsee|parsees|victorian|intercolonial)\s+(?:cricket\s+)?(?:eleven|xi)\b"
    r"|\bin\s+the\s+(?:oxford|cambridge|all[\s\-]?england|australian|english|irish|indian|parsee|parsees|victorian|intercolonial)\s+cricket\s+team\b"
    r"|\brepresented\s+(?:england|australia|ireland|scotland|new south wales|victoria|south australia|his county|india)\s+(?:at|in)\s+cricket\b"
    r"|\bblue\s+for\s+cricket\b"
    r"|\bcricket\s+blue\b"
    r"|\b(?:played|playing|batted|batting|bowled|bowling|captained|kept\s+wicket|figure[sd]?|appearing|appeared|starred|performed)\s+(?:(?:very\s+|most\s+)?(?:largely|prominently|frequently|regularly|often|occasionally)\s+)?in\s+indian\s+cricket\s+matches\b"
    r")",
    re.I,
)

# Negative-only / non-playing signals (rejected if matched)
_NON_PLAYER_CONTEXT_RE = re.compile(
    r"\b(?:species\s+of|genus\s+of|mole\s+cricket|field\s+cricket|house\s+cricket|entomolog|cricket\s+on\s+the\s+hearth)\b",
    re.I,
)
_CLAUSE_SPLIT_RE = re.compile(r"(?:[;!?]|\.(?=\s+[A-Z])|,\s*(?i:but|yet|however|although|though)\b)")

# Applied PER MATCH (never globally!) to reject relatives, counterfactuals, negations, and third-party relative clauses.
_CLAUSE_BEFORE_BAD_RE = re.compile(
    r"(?:"
    r"\b(?:father|mother|brother|sister|uncle|aunt|nephew|niece|cousin|grandfather|grandmother|grandson|granddaughter|son|daughter|wife|husband|friend|patron|biographer|teacher|master|tutor|pupil|colleague|rival|partner)\s+of\b"
    r"|\b(?:his|her)\s+(?:father|mother|brother|sister|uncle|aunt|nephew|niece|cousin|grandfather|grandmother|grandson|granddaughter|son|daughter|wife|husband|friend)\s+(?:was|is|were|became)\b"
    r"|\bhad\s+fate\s+made\b"
    r"|\b(?:might|could|would|should|may)\s+(?:\w+\s+){0,3}have\s+(?:been|become|made|played)\b"
    r"|\b(?:never|not)\s+(?:(?:really|actually|truly|strictly|ever|himself|even)\s+)?(?:a|an|any|played|been|become)\b"
    r"|\bno\s+oarsman\b"
    r"|(?:,\s*(?:and\s+)?|\band\s+)who\s+(?:was|is|were|became)\b"
    r")",
    re.I,
)
# Applied strictly to the comma-delimited phrase immediately preceding the match (preserves "formerly president, was a famous cricketer").
_PHRASE_ROLE_BAD_RE = re.compile(
    r"\b(?:umpire[ds]?|umpiring|referee[ds]?|scorer|spectator|commentator|historian|chronicler|patron|president|secretary|treasurer|writer|author|journalist|reporter)\b",
    re.I,
)
_COMPETING_SPORT_RE = re.compile(
    r"\b(?:shot|shooting|rifle|wimbledon|football|association|soccer|rugby|hockey|lacrosse|rowing|boat|crew|fencing|fenced|polo|tennis|croquet)\b",
    re.I,
)

_DISAMBIG_PARENS_RE = re.compile(r"\s*\([^)]*\)\s*$")
_WIKI_REF_RE = re.compile(r"<ref[^>]*>.*?</ref>|<ref[^/>]*/>", re.I | re.S)
_WIKI_TEMPLATE_SIMPLE_RE = re.compile(r"\{\{[^{}]*\}\}")
_WIKI_LINK_PIPE_RE = re.compile(r"\[\[[^|\]]*\|([^\]]+)\]\]")
_WIKI_LINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
_STYLE_SCRIPT_RE = re.compile(r"<(?:style|script)[^>]*>.*?</(?:style|script)>", re.I | re.S)
_HTML_TAG_RE = re.compile(r"<[^>]+>")

_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "param", "source", "track", "wbr",
})
_BLOCK_TAGS = frozenset({
    "p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6",
    "dd", "dt", "hr", "blockquote", "section", "article", "table", "ul", "ol",
    "dl", "caption", "figcaption", "header", "footer",
})
_SKIP_CLASSES = frozenset({
    "ws-noexport", "noprint", "navbox", "ws-header", "wst-header",
    "ws-footer", "wst-footer", "catlinks", "reference", "reflist",
    "mw-editsection", "ws-summary",
})
_SKIP_IDS = frozenset({"catlinks", "toc"})


class _BodyTextExtractor(HTMLParser):
    """Strip non-body Wikisource HTML subtrees (handles nested <div>s, void tags, mismatched closes)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, bool]] = []
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _VOID_TAGS:
            if not self._skip_depth and t in _BLOCK_TAGS:
                self._parts.append(" ")
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_set = set(attr_map.get("class", "").lower().split())
        is_skip = (
            t in ("style", "script")
            or bool(cls_set & _SKIP_CLASSES)
            or attr_map.get("id", "").lower() in _SKIP_IDS
            or attr_map.get("role", "").lower() == "navigation"
        )
        self._stack.append((t, is_skip))
        if is_skip:
            self._skip_depth += 1
        elif not self._skip_depth and t in _BLOCK_TAGS:
            self._parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._skip_depth and tag.lower() in _BLOCK_TAGS:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _VOID_TAGS:
            return
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == t:
                while len(self._stack) > idx:
                    _, was_skip = self._stack.pop()
                    if was_skip:
                        self._skip_depth -= 1
                break
        if not self._skip_depth and t in _BLOCK_TAGS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


@dataclass(slots=True)
class WikisourcePdResult:
    people: list[PersonRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    erq_candidates: list[dict[str, Any]] = field(default_factory=list)
    pages_scanned: int = 0
    new_players_emitted: int = 0
    by_work: dict[str, int] = field(default_factory=dict)


def _match_work(page_title: str) -> tuple[str, str, str, str, int] | None:
    for prefix, ext_prefix, default_country, label, pub_year in _WORK_RULES:
        if page_title.startswith(prefix):
            return (prefix, ext_prefix, default_country, label, pub_year)
    return None


def _strip_wikitext_for_bio(wt: str) -> str:
    txt = _STYLE_SCRIPT_RE.sub(" ", wt)
    txt = _WIKI_REF_RE.sub(" ", txt)
    used_html_parser = "<" in txt and ">" in txt
    if used_html_parser:
        parser = _BodyTextExtractor()
        parser.feed(txt)
        parser.close()
        txt = parser.get_text()
    for _ in range(3):
        nxt = _WIKI_TEMPLATE_SIMPLE_RE.sub(" ", txt)
        if nxt == txt:
            break
        txt = nxt
    txt = _WIKI_LINK_PIPE_RE.sub(r"\1", txt)
    txt = _WIKI_LINK_RE.sub(r"\1", txt)
    txt = _HTML_TAG_RE.sub(" ", txt)
    if not used_html_parser:
        txt = html_lib.unescape(txt)
    txt = txt.replace("\xa0", " ").replace("\u200b", "")
    txt = txt.replace("'''", "").replace("''", "")
    txt = txt.replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", txt).strip()


def _clean_person_entry_name(raw_entry: str) -> str | None:
    raw = _DISAMBIG_PARENS_RE.sub("", raw_entry.strip()).strip()
    raw = _TRAILING_TITLE_RE.sub("", raw).strip()
    raw = raw.replace("M'", "Mc")
    raw = re.sub(r"\s*\([^)]*\)\s*", " ", raw).strip()

    if "," in raw:
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if len(parts) >= 2:
            surname = parts[0]
            rest = " ".join(parts[1:])
            rest = _HONORIFIC_PREFIX_RE.sub("", rest).strip()
            raw = f"{rest} {surname}".strip()
    else:
        raw = _HONORIFIC_PREFIX_RE.sub("", raw).strip()

    raw = re.sub(r"\s+", " ", raw).strip(" .,;-")
    raw = _HONORIFIC_PREFIX_RE.sub("", raw).strip()
    if not raw:
        return None
    if not is_valid_historical_person_name(raw):
        return None
    return raw


def _clean_dnb_person_name(page_title: str) -> str | None:
    m = _DNB_TITLE_NAME_RE.search(page_title)
    if m:
        return _clean_person_entry_name(m.group(1))
    work = _match_work(page_title)
    if work is not None:
        return _clean_person_entry_name(page_title[len(work[0]) :])
    return _clean_person_entry_name(page_title)


def _extract_birth_date_iso(plain: str) -> str | None:
    m = _BIRTH_DATE_FULL_RE.search(plain[:1500])
    if not m:
        return None
    day = int(m.group(1))
    mon = _MONTH_MAP.get(m.group(2).lower().rstrip("."))
    yr = int(m.group(3))
    if not mon:
        return None
    try:
        return datetime.date(yr, mon, day).isoformat()
    except ValueError:
        return None


def _extract_birth_year(plain: str) -> int | None:
    head = plain[:1200]
    bd = _BIRTH_DEATH_RE.search(head)
    if bd:
        return int(bd.group(1))
    bm = _BORN_RE.search(head)
    if bm:
        return int(bm.group(1))
    return None


def is_verified_cricketer_bio(wikitext: str, page_title: str = "") -> bool:
    """Return True only when a PD biographical entry explicitly verifies representative/FC/prominent cricket play."""
    if not wikitext:
        return False
    if page_title and _SKIP_ENTRY_RE.search(page_title):
        return False
    plain = _strip_wikitext_for_bio(wikitext)
    if not plain or len(plain) < 40:
        return False
    window = plain[:8000]
    if _NON_PLAYER_CONTEXT_RE.search(window):
        return False
    if not re.search(r"\bcricket|\bbatsman|\bbowler|\bwicket[\s\-]?keeper\b", window, re.I):
        return False
    for m in _CRICKETER_POSITIVE_RE.finditer(window):
        matched_low = m.group(0).lower()
        raw_before = window[max(0, m.start() - 95) : m.start()]
        clause_before = _CLAUSE_SPLIT_RE.split(raw_before)[-1]
        if _CLAUSE_BEFORE_BAD_RE.search(clause_before):
            continue
        if re.match(r"^(?:played|represented|captained|kept\s+wicket|batted|bowled|appeared)\b", matched_low) and re.search(
            r"\b(?:never|not)\s+(?:(?:really|actually|truly|strictly|ever|himself|even)\s+)?$",
            clause_before,
            re.I,
        ):
            continue
        tail_before = re.split(r"[,;:.!?]", clause_before)[-1]
        if _PHRASE_ROLE_BAD_RE.search(tail_before):
            continue
        if re.search(r"\b(?:eleven|xi|team|club)\b", matched_low):
            raw_after = window[m.end() : min(len(window), m.end() + 35)]
            if _COMPETING_SPORT_RE.search(tail_before) or _COMPETING_SPORT_RE.search(raw_after):
                continue
        return True
    return False


def _infer_active_year(plain: str, fallback_pub_year: int | None = None) -> int | None:
    b_yr = _extract_birth_year(plain)
    if b_yr is not None and 1700 <= b_yr <= 1906:
        active = max(1730, min(1928, b_yr + 22))
        return 1799 if active == 1800 else active
    yrs = [int(y) for y in _YEAR_RE.findall(plain[:2500]) if 1740 <= int(y) <= 1928 and int(y) != 1800]
    if not yrs:
        if fallback_pub_year is not None and 1700 <= fallback_pub_year <= 1928 and fallback_pub_year != 1800:
            return fallback_pub_year
        return None
    min_yr = min(yrs)
    active = max(1740, min_yr + 22) if min_yr <= 1906 else min_yr
    if active > 1928:
        active = max(y for y in yrs if y <= 1928)
    return 1799 if active == 1800 else active


def _infer_country(plain: str, default_country: str) -> str:
    head = plain[:500].lower()
    if default_country == "Ireland":
        if re.search(r"\b(?:english cricketer|played for england)\b", head) and "irish" not in head:
            return "England"
        return "Ireland"
    if default_country == "Australia":
        if "new zealand" in head and "australian" not in head:
            return "New Zealand"
        return "Australia"
    if default_country == "India":
        if re.search(r"\b(?:english cricketer|born in england)\b", head) and "indian" not in head and "parsee" not in head:
            return "England"
        return "India"
    if re.search(r"\b(?:australian cricketer|born in (?:new south wales|victoria|south australia|queensland|tasmania|sydney|melbourne|adelaide))\b", head):
        return "Australia"
    if re.search(r"\b(?:irish cricketer|born in (?:ireland|dublin|belfast|cork))\b", head):
        return "Ireland"
    if re.search(r"\b(?:south african cricketer)\b", head):
        return "South Africa"
    if re.search(r"\b(?:new zealand cricketer)\b", head):
        return "New Zealand"
    return default_country


COMP_IRE_CLUB = (
    "irish-historical-club-cricket",
    "Irish Historical Club & Representative Cricket (1850-1928)",
    "IRE-HIST",
    "first_class",
    "men",
    4,
    "Ireland",
    "Historical Cricket Archives (Ireland)",
)


def _comp_for_country(country: str) -> tuple[str, str, str, str, str, int, str, str]:
    if country == "Australia":
        return COMP_AUS_CLUB
    if country == "India":
        return COMP_IN_CLUB
    if country == "Ireland":
        return COMP_IRE_CLUB
    if country == "New Zealand":
        return COMP_NZ_CLUB
    if country == "South Africa":
        return COMP_SA_CLUB
    return COMP_ENG_CLUB


def _edit_dist_lte_1(a: str, b: str) -> bool:
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(1 for ca, cb in zip(a, b) if ca != cb) == 1
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    i = j = diffs = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


_PEERAGE_HONORIFICS = frozenset({
    "sir", "lord", "lady", "hon", "right", "rt", "rev", "reverend", "dr",
    "capt", "captain", "col", "colonel", "maj", "major", "gen", "general",
    "lt", "lieut", "admiral", "his", "her", "honour",
})
_PEERAGE_TITLE_RE = re.compile(
    r"\b(?:"
    r"\d+(?:st|nd|rd|th|e)\s+(?:and\s+\d+(?:st|nd|rd|th)\s+)?(?:earl|baron|viscount|marquess|duke|baronet)"
    r"|\d+\s+(?:earl|baron|viscount|marquess|duke|baronet)"
    r"|(?:earl|baron|viscount|marquess|duke)\s+(?:of|av)\b"
    r"|(?:baron|viscount)\s+([a-z]+)"
    r")\b"
)


def _build_homonym_indexes(
    known_norms: dict[str, list[int | None]],
) -> tuple[dict[tuple[str, str], list[int | None]], dict[tuple[str, str], list[int]]]:
    """Build (first_token, surname) — incl. peerage family names — and initial-only (first_init, surname) indexes."""
    first_sur: dict[tuple[str, str], list[int | None]] = {}
    init_only_sur: dict[tuple[str, str], list[int]] = {}
    for knorm, kyrs in known_norms.items():
        toks = [t for t in knorm.split() if t]
        if len(toks) < 2:
            continue
        f_tok, sur = toks[0], toks[-1]
        if len(f_tok) >= 3:
            first_sur.setdefault((f_tok, sur), []).extend(kyrs)
        elif len(f_tok) == 1:
            dated = [y for y in kyrs if y is not None]
            if dated:
                init_only_sur.setdefault((f_tok, sur), []).extend(dated)
        pm = _PEERAGE_TITLE_RE.search(knorm)
        if pm:
            before = [t for t in knorm[: pm.start()].split() if t]
            while before and before[0] in _PEERAGE_HONORIFICS:
                before = before[1:]
            rep = pm.group(1)
            if len(before) >= 2 and (rep is None or rep == before[-1] or pm.group(0).startswith("viscount ")):
                pf, ps = before[0], before[-1]
                if len(pf) >= 3 and len(ps) >= 3:
                    first_sur.setdefault((pf, ps), []).extend(kyrs)
    return first_sur, init_only_sur


def find_ambiguous_ed1_matches(
    norm: str,
    *,
    birth_year: int | None,
    country: str | None,
    existing_country_init_surs: dict[tuple[str, str], list[tuple[str, int] | tuple[str, int, str]]] | None,
) -> list[tuple[str, int, str | None]]:
    """Return same-country, same-first-initial, edit-dist-1 surname matches within +/-2 birth years for ERQ review."""
    toks = [t for t in norm.split() if t]
    if len(toks) < 2 or not country or birth_year is None or len(toks[-1]) < 4 or not existing_country_init_surs:
        return []
    sur = toks[-1]
    hits: list[tuple[str, int, str | None]] = []
    for entry in existing_country_init_surs.get((country, toks[0][0]), ()):
        db_sur, db_by = entry[0], entry[1]
        db_pid = entry[2] if len(entry) >= 3 else None
        if len(db_sur) >= 4 and abs(db_by - birth_year) <= 2 and _edit_dist_lte_1(sur, db_sur):
            hits.append((db_sur, db_by, db_pid))
    return hits


def is_duplicate_person(
    norm: str,
    active_yr: int,
    known_norms: dict[str, list[int | None]],
    first_sur_idx: dict[tuple[str, str], list[int | None]],
    init_only_sur_idx: dict[tuple[str, str], list[int]],
    *,
    era_window: int = 60,
    birth_date_iso: str | None = None,
    birth_year: int | None = None,  # noqa: ARG001 - kept for API compatibility; ED1 routed to ERQ
    country: str | None = None,  # noqa: ARG001 - kept for API compatibility; ED1 routed to ERQ
    existing_dob_surnames: frozenset[tuple[str, str]] | None = None,
    existing_country_init_surs: dict[tuple[str, str], list[tuple[str, int] | tuple[str, int, str]]] | None = None,  # noqa: ARG001
) -> bool:
    """Exact + alias + middle-name-dropped + peerage + exact DOB homonym check (ED1 routed to ERQ in run())."""
    existing_yrs = known_norms.get(norm)
    if existing_yrs is not None:
        if any(ey is None or abs(ey - active_yr) < era_window for ey in existing_yrs):
            return True

    toks = [t for t in norm.split() if t]
    if len(toks) < 2:
        return True
    f_tok, sur = toks[0], toks[-1]

    # Exact (surname, DOB) catches nickname/full-name pairs like "Richard Averell Lloyd" == "Dickie Lloyd" (1891-08-04)
    if birth_date_iso and existing_dob_surnames and (sur, birth_date_iso) in existing_dob_surnames:
        return True

    # Middle-name-dropped match on full first name (also catches peerage family names like Ponsonby)
    if len(f_tok) >= 3:
        fs_yrs = first_sur_idx.get((f_tok, sur))
        if fs_yrs and any(ey is None or abs(ey - active_yr) < era_window for ey in fs_yrs):
            return True

    # Match against existing initial-only DB rows within 30y (does NOT collide distinct full names)
    io_yrs = init_only_sur_idx.get((f_tok[0], sur))
    if io_yrs and any(abs(ey - active_yr) <= 30 for ey in io_yrs):
        return True

    return False


def _fetch_category_titles(
    cache: SnapshotCache,
    category: str,
    force: bool = False,
    *,
    client: Any | None = None,
) -> set[str]:
    found: set[str] = set()
    cmcontinue: str | None = None
    for _page in range(5):
        key_raw = f"cat:{category}|cont={cmcontinue or ''}"
        ck = f"ws:cat:{hashlib.sha256(key_raw.encode('utf-8')).hexdigest()[:16]}"
        params: dict[str, str] = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": category,
            "cmnamespace": "0",
            "cmlimit": "500",
            "format": "json",
            "formatversion": "2",
        }
        if cmcontinue:
            params["cmcontinue"] = cmcontinue
        try:
            data = post_mediawiki_json_cached(
                cache,
                ck,
                params,
                api_url=WIKISOURCE_API_URL,
                client=client,
                force=force,
                pace_seconds=WIKISOURCE_PACE_SECONDS,
                max_attempts=WIKISOURCE_MAX_ATTEMPTS,
            )
        except Exception:  # noqa: BLE001
            break
        for cm in (data.get("query") or {}).get("categorymembers") or []:
            t = str(cm.get("title") or "").strip()
            if t and _match_work(t) is not None and not _SKIP_ENTRY_RE.search(t):
                found.add(t)
        cont = data.get("continue") or {}
        cmcontinue = cont.get("cmcontinue")
        if not cmcontinue:
            break
    return found


def _fetch_ws_parse_html(
    cache: SnapshotCache,
    title: str,
    force: bool = False,
    *,
    client: Any | None = None,
) -> str | None:
    """Fetch and gzip-cache rendered HTML for a Wikisource transcluded page via action=parse."""
    ck = f"ws:parse:{hashlib.sha256(title.encode('utf-8')).hexdigest()[:16]}"
    if not force:
        cached_gz = cache.get(ck, suffix=".json.gz")
        if cached_gz is not None:
            try:
                parsed = json.loads(gzip.decompress(cached_gz).decode("utf-8"))
                if isinstance(parsed, dict) and "parse" in parsed:
                    return str((parsed.get("parse") or {}).get("text") or "")
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass

    params = {
        "action": "parse",
        "page": title,
        "prop": "text",
        "format": "json",
        "formatversion": "2",
    }
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    http_client = client
    owns_client = False
    if http_client is None:
        try:
            import httpx  # type: ignore

            http_client = httpx.Client(timeout=30, follow_redirects=True, headers=headers)
            owns_client = True
        except ImportError:
            http_client = None

    try:
        for attempt in range(WIKISOURCE_MAX_ATTEMPTS):
            wait = min(30.0, 2.0 * (2**attempt))
            try:
                if http_client is not None:
                    resp = http_client.post(WIKISOURCE_API_URL, data=params, headers=headers)
                    if resp.status_code in {429, 500, 502, 503, 504} and attempt + 1 < WIKISOURCE_MAX_ATTEMPTS:
                        time.sleep(_parse_retry_after(resp.headers.get("Retry-After"), wait))
                        continue
                    resp.raise_for_status()
                    raw_bytes = resp.content
                else:
                    encoded = urllib.parse.urlencode(params).encode("utf-8")
                    req = urllib.request.Request(WIKISOURCE_API_URL, data=encoded, headers=headers, method="POST")
                    try:
                        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                            raw_bytes = resp.read()
                            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                                raw_bytes = gzip.decompress(raw_bytes)
                    except urllib.error.HTTPError as exc:
                        code = exc.code
                        retry_hdr = exc.headers.get("Retry-After") if exc.headers else None
                        exc.close()
                        if code in {429, 500, 502, 503, 504} and attempt + 1 < WIKISOURCE_MAX_ATTEMPTS:
                            time.sleep(_parse_retry_after(retry_hdr, wait))
                            continue
                        return None
                payload = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                    code = str(payload["error"].get("code") or "")
                    if code == "maxlag" and attempt + 1 < WIKISOURCE_MAX_ATTEMPTS:
                        time.sleep(max(5.0, wait))
                        continue
                    return None
                if not isinstance(payload, dict) or "parse" not in payload:
                    return None
                canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                cache.put(ck, gzip.compress(canonical, compresslevel=6), suffix=".json.gz")
                if WIKISOURCE_PACE_SECONDS > 0:
                    time.sleep(WIKISOURCE_PACE_SECONDS)
                return str((payload.get("parse") or {}).get("text") or "")
            except Exception:  # noqa: BLE001
                if attempt + 1 < WIKISOURCE_MAX_ATTEMPTS:
                    time.sleep(wait)
                else:
                    return None
        return None
    finally:
        if owns_client and http_client is not None:
            http_client.close()


def _search_titles(
    cache: SnapshotCache,
    query: str,
    force: bool = False,
    *,
    client: Any | None = None,
) -> set[str]:
    found: set[str] = set()
    sroffset = 0
    for _page in range(5):
        key_raw = f"{query}|offset={sroffset}"
        ck = f"ws:search:{hashlib.sha256(key_raw.encode('utf-8')).hexdigest()[:16]}"
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srnamespace": "0",
            "srlimit": "50",
            "sroffset": str(sroffset),
            "format": "json",
            "formatversion": "2",
        }
        try:
            data = post_mediawiki_json_cached(
                cache,
                ck,
                params,
                api_url=WIKISOURCE_API_URL,
                client=client,
                force=force,
                pace_seconds=WIKISOURCE_PACE_SECONDS,
                max_attempts=WIKISOURCE_MAX_ATTEMPTS,
            )
        except Exception:  # noqa: BLE001
            break
        hits = (data.get("query") or {}).get("search") or []
        for hit in hits:
            t = str(hit.get("title") or "").strip()
            if t and _match_work(t) is not None and not _SKIP_ENTRY_RE.search(t):
                found.add(t)
        cont = data.get("continue") or {}
        if "sroffset" not in cont or not hits:
            break
        sroffset = int(cont["sroffset"])
    return found


def run(
    cache: SnapshotCache,
    existing_norm_names: dict[str, list[int | None]] | None = None,
    force: bool = False,
    *,
    existing_dob_surnames: frozenset[tuple[str, str]] | None = None,
    existing_country_init_surs: dict[tuple[str, str], list[tuple[str, int] | tuple[str, int, str]]] | None = None,
) -> WikisourcePdResult:
    res = WikisourcePdResult()
    known_norms = existing_norm_names or {}
    first_sur_idx, init_only_sur_idx = _build_homonym_indexes(known_norms)

    http_client: Any | None = None
    try:
        import httpx  # type: ignore

        http_client = httpx.Client(
            timeout=30,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
        )
    except ImportError:
        http_client = None

    try:
        titles: set[str] = set()
        titles.update(_fetch_category_titles(cache, WIKISOURCE_CRICKET_CATEGORY, force=force, client=http_client))
        for q in WIKISOURCE_SEARCH_QUERIES:
            titles.update(_search_titles(cache, q, force=force, client=http_client))

        ordered = sorted(titles)
        comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}
        emitted_norms: set[str] = set()

        for pt in ordered:
            work = _match_work(pt)
            if work is None:
                continue
            _w_prefix, ext_prefix, default_country, work_label, pub_year = work
            name = _clean_dnb_person_name(pt)
            if not name:
                continue
            norm = normalize_name(name)
            if not norm or norm in emitted_norms:
                continue

            body_html = _fetch_ws_parse_html(cache, pt, force=force, client=http_client)
            res.pages_scanned += 1
            if not body_html:
                continue
            if not is_verified_cricketer_bio(body_html, pt):
                continue
            plain = _strip_wikitext_for_bio(body_html)
            active_yr = _infer_active_year(plain, fallback_pub_year=pub_year)
            if active_yr is None:
                continue

            birth_date_iso = _extract_birth_date_iso(plain)
            birth_year = _extract_birth_year(plain)
            country = _infer_country(plain, default_country)
            era_window = 130 if country == "England" else 60
            if is_duplicate_person(
                norm,
                active_yr,
                known_norms,
                first_sur_idx,
                init_only_sur_idx,
                era_window=era_window,
                birth_date_iso=birth_date_iso,
                birth_year=birth_year,
                country=country,
                existing_dob_surnames=existing_dob_surnames,
                existing_country_init_surs=existing_country_init_surs,
            ):
                continue

            ed1_hits = find_ambiguous_ed1_matches(
                norm,
                birth_year=birth_year,
                country=country,
                existing_country_init_surs=existing_country_init_surs,
            )
            if ed1_hits:
                ext_id = f"{ext_prefix}:{slugify(name)}:{active_yr}"
                res.erq_candidates.append(
                    {
                        "source_id": "wikisource_pd",
                        "external_id": ext_id,
                        "raw_name": name,
                        "candidate_person_ids": sorted({pid for _s, _y, pid in ed1_hits if pid}),
                        "match_score": 0.80,
                        "notes": (
                            f"ambiguous_ed1_birth_year_collision: country={country} "
                            f"birth_year={birth_year} candidates={[(s, y) for s, y, _p in ed1_hits[:5]]}"
                        ),
                    }
                )
                continue

            toks = norm.split()
            if len(toks) >= 2 and len(toks[0]) >= 3:
                fs_key = (toks[0], toks[-1])
                existing_fs = first_sur_idx.get(fs_key) or []
                if any(ey is None or abs(ey - active_yr) < 40 for ey in existing_fs):
                    continue
                first_sur_idx.setdefault(fs_key, []).append(active_yr)
            emitted_norms.add(norm)
            known_norms.setdefault(norm, []).append(active_yr)

            c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = _comp_for_country(country)
            team_slug, team_name, team_country = (
                "english-xi-historical" if country == "England" else f"{slugify(country)}-xi-historical",
                f"{country} Historical Cricket Clubs",
                country,
            )
            low_wt = plain[:3500].lower()
            for club_tok, (ts, tn, tc) in VERIFIED_HISTORICAL_CLUBS.items():
                if tc == country and re.search(
                    rf"\b(?:played\s+(?:cricket\s+)?for|playing\s+for|captained|captain\s+of|representing)\s+(?:the\s+)?(?:county\s+of\s+)?{re.escape(club_tok)}\b",
                    low_wt,
                ):
                    team_slug, team_name, team_country = ts, tn, tc
                    break

            season_label = str(active_yr)
            source_url = f"https://en.wikisource.org/wiki/{urllib.parse.quote(pt.replace(' ', '_'))}"
            if (c_slug, season_label) not in comp_metas:
                comp_metas[(c_slug, season_label)] = CompetitionSeasonMeta(
                    competition_slug=c_slug,
                    competition_name=c_name,
                    short_name=c_short,
                    format=c_fmt,  # type: ignore[arg-type]
                    gender=c_gen,  # type: ignore[arg-type]
                    tier_level=c_tier,
                    country=c_country,
                    governing_body=c_body,
                    season_label=season_label,
                    season_start_year=active_yr,
                    coverage_status="roster_only",
                    source_id="wikisource_pd",
                    source_url=source_url,
                )

            ext_id = f"{ext_prefix}:{slugify(name)}:{active_yr}"
            res.people.append(
                PersonRecord(
                    full_name=name,
                    source_id="wikisource_pd",
                    nationality=country,
                    gender="men",
                    role="unknown",
                    external_ids={"wikisource_pd": ext_id},
                    source_url=source_url,
                    gender_verified=True,
                )
            )
            res.player_seasons.append(
                PlayerSeasonAggregate(
                    cricsheet_id=None,
                    wikidata_qid=None,
                    external_id=ext_id,
                    player_name=name,
                    team_slug=team_slug,
                    team_name=team_name,
                    team_type=(
                        "county"
                        if team_slug
                        in {
                            "yorkshire",
                            "lancashire",
                            "surrey",
                            "middlesex",
                            "kent",
                            "sussex",
                            "hampshire",
                            "nottinghamshire",
                            "gloucestershire",
                            "somerset",
                            "essex",
                            "derbyshire",
                            "warwickshire",
                            "leicestershire",
                            "northamptonshire",
                            "worcestershire",
                        }
                        else "grade_club"
                    ),
                    team_country=team_country,
                    competition_slug=c_slug,
                    season_label=season_label,
                    season_start_year=active_yr,
                    format="first_class",
                    matches=0,
                    source_id="wikisource_pd",
                    source_url=source_url,
                )
            )
            res.by_work[work_label] = res.by_work.get(work_label, 0) + 1
            res.new_players_emitted += 1

        res.competition_seasons = list(comp_metas.values())
        return res
    finally:
        if http_client is not None:
            http_client.close()

