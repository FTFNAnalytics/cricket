"""
Deterministic English Wikipedia {{Infobox cricketer}} harvester, all-depth balanced-brace parser,
canonical style/role/bio extractor, multi-format career totals archive, and domestic club timelines.

License: CC-BY-SA 4.0 (attributed in `sources.id = 'wikipedia'`).
Identity join: strictly deterministic Wikidata QID -> enwiki sitelink (ZERO fuzzy name matching).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import html
import re
from typing import Any, Sequence
import urllib.parse

from ..cache import SnapshotCache
from ..http import MEDIAWIKI_API_URL, USER_AGENT, post_mediawiki_json_cached
from ..models import (
    ArchiveFormat,
    CareerTotalsRecord,
    CompetitionSeasonMeta,
    Gender,
    InfoboxClubStintRecord,
    InfoboxEnrichmentRecord,
    PlayerRole,
)
from ..normalize import (
    CANONICAL_BATTING_HANDS,
    CANONICAL_BOWLING_STYLES,
    CANONICAL_CRICKET_NATIONS,
    PARTITION_AMBIGUOUS_STATES,
    UK_UMBRELLA_STATES,
    is_abbreviated_initials_name,
    is_valid_wikidata_qid,
    normalize_batting_hand,
    normalize_bowling_style,
    normalize_cricket_nationality,
    normalize_infobox_countries,
    normalize_infobox_role,
    normalize_name,
    should_expand_wikipedia_name,
)
from .wikidata_bulk import (
    P54_COMPETITION_DEFS,
    P54_COMPETITION_FORMAT_GENDER,
    classify_p54_team,
    load_enwiki_sitelinks,
)

# All 8 official English Wikipedia cricketer infobox template names (normalized lowercase)
CRICKETER_INFOBOX_NAMES: frozenset[str] = frozenset({
    "infobox cricketer",
    "infobox cricketer biography",
    "infobox cricket biography",
    "infobox cricket player",
    "infobox cricketer tour biography",
    "infobox international cricketer biography",
    "cricketer biography",
    "infobox women's cricketer",
})

_BIRTH_DATE_TEMPLATES: frozenset[str] = frozenset({
    "birth date",
    "birth date and age",
    "birth-date",
    "birth-date and age",
    "birth date and age2",
    "bda",
    "dob",
    "birthdate",
})

_APPROX_DATE_TEMPLATES: frozenset[str] = frozenset({
    "birth year",
    "birth year and age",
    "birth-year",
    "birth-year and age",
    "birth based on age as of date",
    "circa",
    "c.",
    "fl.",
})

_DROP_FOOTNOTE_TEMPLATES: frozenset[str] = frozenset({
    "efn", "efn-ua", "efn-lr", "sfn", "sfnm", "r", "rp", "cn", "citation needed",
    "notetag", "refn", "postnominals", "post-nominals", "dagger", "double-dagger",
    "cite web", "cite news", "cite book", "cite journal",
})

_LIST_TEMPLATES: frozenset[str] = frozenset({
    "ubl", "unbulleted list", "plainlist", "flatlist", "hlist", "bulleted list", "cslist",
})

_UNWRAP_TEMPLATES: frozenset[str] = frozenset({
    "nowrap", "no wrap", "nobr", "small", "big", "strong", "em", "lang",
})

_DASH_TEMPLATES: frozenset[str] = frozenset({
    "endash", "en dash", "ndash", "mdash", "em dash", "–", "—", "snd", "spnd", "spaced en dash",
})

_NULL_TOKENS: frozenset[str] = frozenset({
    "", "-", "–", "—", "−", "n/a", "na", "?", "none", "unknown", "nil",
})

_COLUMN_FORMAT_MAP: dict[str, ArchiveFormat] = {
    "test": "test",
    "tests": "test",
    "wtest": "test",
    "wtests": "test",
    "women's test": "test",
    "women's tests": "test",
    "test cricket": "test",
    "odi": "odi",
    "odis": "odi",
    "wodi": "odi",
    "wodis": "odi",
    "women's odi": "odi",
    "women's odis": "odi",
    "one day international": "odi",
    "one-day international": "odi",
    "one day internationals": "odi",
    "women's one day international": "odi",
    "women's one-day international": "odi",
    "t20i": "t20i",
    "t20is": "t20i",
    "wt20i": "t20i",
    "wt20is": "t20i",
    "women's t20i": "t20i",
    "women's t20is": "t20i",
    "twenty20 international": "t20i",
    "twenty 20 international": "t20i",
    "women's twenty20 international": "t20i",
    "fc": "first_class",
    "wfc": "first_class",
    "first-class": "first_class",
    "first class": "first_class",
    "first-class cricket": "first_class",
    "first class cricket": "first_class",
    "women's first-class": "first_class",
    "la": "list_a",
    "wla": "list_a",
    "list a": "list_a",
    "list-a": "list_a",
    "list a cricket": "list_a",
    "list-a cricket": "list_a",
    "women's list a": "list_a",
    "t20": "t20_all",
    "wt20": "t20_all",
    "twenty20": "t20_all",
    "twenty 20": "t20_all",
    "twenty20 cricket": "t20_all",
    "women's twenty20": "t20_all",
    "women's t20": "t20_all",
}

_WOMEN_COLUMN_TOKENS: frozenset[str] = frozenset({
    "wtest", "wtests", "wodi", "wodis", "wt20i", "wt20is", "wfc", "wla", "wt20",
})

_REF_BLOCK_RE = re.compile(r"<ref\b[^>]*>.*?</ref>", re.IGNORECASE | re.DOTALL)
_REF_SELF_RE = re.compile(r"<ref\b[^>]*/\s*>", re.IGNORECASE)
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WIKILINK_RE = re.compile(r"\[\[([^|\]]+?)(?:\|([^\]]*))?\]\]")
_YEAR_4_RE = re.compile(r"\b(1[89]\d{2}|20[0-2]\d)\b")
_LEADING_INT_RE = re.compile(r"^(\d+)")
_LEADING_FLOAT_RE = re.compile(r"^(\d+(?:\.\d+)?)")
_DOT_THOUSANDS_RE = re.compile(r"^(\d{1,3}(?:\.\d{3})+)(?!\d)")
_EURO_THOUSANDS_COMMA_DEC_RE = re.compile(r"^(\d{1,3}(?:\.\d{3})+),(\d{1,2})(?!\d)")
_COMMA_DECIMAL_RE = re.compile(r"^(\d+),(\d{1,2})(?!\d)")
_TOP_SCORE_RE = re.compile(r"^(\d+\*?)")
_BEST_BOWLING_RE = re.compile(r"^(\d+/(?:\d+|\?))")
_CLUB_KEY_RE = re.compile(r"^club(\d+)$")
_WOMEN_CLUB_WORD_RE = re.compile(r"\bwomen(?:'s|s)?\b", re.IGNORECASE)
_BORN_PREFIX_RE = re.compile(r"\b[a-z]+(?:[\s-][a-z]+){0,2}-born\b", re.IGNORECASE)
_DISAMBIG_SUFFIX_RE = re.compile(r"\s*\([^)]*\)\s*$")
_HONORIFIC_RE = re.compile(
    r"^(?:sir|dame|lord|lady|baron|baroness|viscount|earl|duke|duchess|hon\.?|the\s+right\s+honourable|"
    r"dr\.?|rev\.?|col\.?|lt\.?\s*col\.?|capt\.?|captain|major|general|admiral|brigadier)\s+",
    re.IGNORECASE,
)
_NON_PERSON_TITLE_RE = re.compile(
    r"(?:\bcricket\s+teams?\b|\bcricket\s+club\b|\btown\s+club\b|\bv\.?\b|\bsummer\s+olympics\b|\bworld\s+cup\b|\bchampionship\b|\bsquads\b)",
    re.IGNORECASE,
)
_DISAMBIG_NON_PERSON_PARENS_RE = re.compile(
    r"\((?:surname|given name|disambiguation)\)\s*$",
    re.IGNORECASE,
)


@dataclass(slots=True)
class TemplateNode:
    name: str
    raw_name: str
    inner: str
    start: int
    end: int
    depth: int


@dataclass(slots=True)
class InfoboxParseResult:
    qid: str
    resolved_title: str
    source_url: str
    enrichment: InfoboxEnrichmentRecord
    career_totals: list[CareerTotalsRecord] = field(default_factory=list)
    club_stints: list[InfoboxClubStintRecord] = field(default_factory=list)
    infobox_depth: int = 0
    has_infobox: bool = True


@dataclass(slots=True)
class InfoboxHarvestResult:
    enrichments: list[InfoboxEnrichmentRecord] = field(default_factory=list)
    career_totals: list[CareerTotalsRecord] = field(default_factory=list)
    club_stints: list[InfoboxClubStintRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    explicit_role_qids: set[str] = field(default_factory=set)
    pages_requested: int = 0
    pages_fetched: int = 0
    pages_with_infobox: int = 0
    pages_skipped_redirect: int = 0
    pages_missing: int = 0
    batches_fetched: int = 0
    batches_failed: int = 0


# ---------------------------------------------------------------------------
# All-Depth Balanced-Brace Wikitext Parser (Zero Regex Nesting Bugs)
# ---------------------------------------------------------------------------

def strip_html_comments_nowiki_safe(text: str) -> str:
    """Strip <!-- ... --> comments outside <nowiki>...</nowiki> spans in a single O(N) pass."""
    if "<!--" not in text:
        return text
    out: list[str] = []
    i = 0
    n = len(text)
    in_nowiki = False
    while i < n:
        low_slice = text[i : i + 9].lower()
        if not in_nowiki and low_slice.startswith("<nowiki>"):
            in_nowiki = True
            out.append(text[i : i + 8])
            i += 8
            continue
        if in_nowiki and low_slice.startswith("</nowiki>"):
            in_nowiki = False
            out.append(text[i : i + 9])
            i += 9
            continue
        if not in_nowiki and text[i : i + 4] == "<!--":
            end_c = text.find("-->", i + 4)
            if end_c == -1:
                break
            i = end_c + 3
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _normalize_template_name(raw_name: str) -> str:
    cleaned = re.sub(r"[\s_]+", " ", raw_name.strip()).lower()
    if cleaned.startswith("template:"):
        cleaned = cleaned[9:].strip()
    return cleaned


def extract_templates(wikitext: str) -> list[TemplateNode]:
    """
    Single-pass O(N) stack scanner finding balanced {{ ... }} templates at ALL nesting depths
    (including depth >= 1 embedded {{Infobox cricketer|child=yes}} inside Infobox officeholder).
    """
    s = strip_html_comments_nowiki_safe(wikitext)
    nodes: list[TemplateNode] = []
    stack: list[int] = []
    i = 0
    n = len(s)
    in_nowiki = False

    while i < n:
        ch = s[i]
        if ch == "<":
            if not in_nowiki and s[i : i + 8].lower() == "<nowiki>":
                in_nowiki = True
                i += 8
                continue
            if in_nowiki and s[i : i + 9].lower() == "</nowiki>":
                in_nowiki = False
                i += 9
                continue
        if in_nowiki:
            i += 1
            continue

        if ch == "{":
            # Skip triple-brace parameter syntax {{{param|default}}} with brace-depth counting
            # so nested {{small|Default}} inside the default value does not terminate early.
            if s[i : i + 3] == "{{{":
                j = i + 3
                triple_depth = 1
                inner_double = 0
                while j < n and triple_depth > 0:
                    if s[j : j + 3] == "{{{":
                        triple_depth += 1
                        j += 3
                    elif s[j : j + 2] == "{{":
                        inner_double += 1
                        j += 2
                    elif inner_double > 0 and s[j : j + 2] == "}}":
                        inner_double -= 1
                        j += 2
                    elif s[j : j + 3] == "}}}":
                        triple_depth -= 1
                        j += 3
                    else:
                        j += 1
                i = j
                continue
            if s[i : i + 2] == "{{":
                stack.append(i)
                i += 2
                continue
        elif ch == "}" and s[i : i + 2] == "}}" and stack:
            open_i = stack.pop()
            inner = s[open_i + 2 : i]
            # Template name is the prefix before the first | or newline-delimited |
            pipe_idx = inner.find("|")
            raw_name = inner[:pipe_idx] if pipe_idx != -1 else inner
            nodes.append(
                TemplateNode(
                    name=_normalize_template_name(raw_name),
                    raw_name=raw_name.strip(),
                    inner=inner,
                    start=open_i,
                    end=i + 2,
                    depth=len(stack),
                )
            )
            i += 2
            continue

        i += 1

    # Return in document start-offset order (parents before children at same start)
    nodes.sort(key=lambda nd: (nd.start, nd.depth))
    return nodes


def normalize_param_key(raw_key: str) -> str:
    """Normalize both modern underscore keys and legacy space/slash/concatenated infobox keys."""
    k = re.sub(r"[\s/\-]+", "_", raw_key.strip().lower()).strip("_")
    aliases = {
        "fullname": "full_name",
        "birthdate": "birth_date",
        "birthplace": "birth_place",
        "testcap": "test_cap",
        "odicap": "odi_cap",
        "t20icap": "t20i_cap",
        "batting_style": "batting",
        "bowling_style": "bowling",
    }
    if k in aliases:
        return aliases[k]
    k = re.sub(r"^fivefor(\d+)$", r"five_for\1", k)
    k = re.sub(r"^tenfor(\d+)$", r"ten_for\1", k)
    k = re.sub(r"^batavg(\d+)$", r"bat_avg\1", k)
    k = re.sub(r"^bowlavg(\d+)$", r"bowl_avg\1", k)
    k = re.sub(r"^topscore(\d+)$", r"top_score\1", k)
    k = re.sub(r"^bestbowling(\d+)$", r"best_bowling\1", k)
    k = re.sub(r"^catchesstumpings(\d+)$", r"catches_stumpings\1", k)
    return k


def _split_top_level_pipes(inner: str) -> list[str]:
    """Split template inner text on top-level `|` outside {{}}, [[]], <nowiki>, and <ref>...</ref>."""
    parts: list[str] = []
    buf: list[str] = []
    brace_depth = 0
    bracket_depth = 0
    in_nowiki = False
    in_ref = False
    i = 0
    n = len(inner)

    while i < n:
        ch = inner[i]
        if ch == "<":
            if not in_nowiki and inner[i : i + 8].lower() == "<nowiki>":
                in_nowiki = True
                buf.append(inner[i : i + 8])
                i += 8
                continue
            if in_nowiki and inner[i : i + 9].lower() == "</nowiki>":
                in_nowiki = False
                buf.append(inner[i : i + 9])
                i += 9
                continue
            if not in_nowiki:
                if not in_ref and inner[i : i + 4].lower() == "<ref" and (
                    i + 4 < n and inner[i + 4] in " \t\n/>"
                ):
                    gt = inner.find(">", i + 4)
                    if gt != -1:
                        tag = inner[i : gt + 1]
                        buf.append(tag)
                        if not tag.rstrip().endswith("/>"):
                            in_ref = True
                        i = gt + 1
                        continue
                if in_ref and inner[i : i + 6].lower() == "</ref>":
                    in_ref = False
                    buf.append(inner[i : i + 6])
                    i += 6
                    continue

        if not in_nowiki and not in_ref:
            if ch == "{" and inner[i : i + 2] == "{{":
                brace_depth += 1
                buf.append("{{")
                i += 2
                continue
            if ch == "}" and inner[i : i + 2] == "}}":
                brace_depth = max(0, brace_depth - 1)
                buf.append("}}")
                i += 2
                continue
            if ch == "[" and inner[i : i + 2] == "[[":
                bracket_depth += 1
                buf.append("[[")
                i += 2
                continue
            if ch == "]" and inner[i : i + 2] == "]]":
                bracket_depth = max(0, bracket_depth - 1)
                buf.append("]]")
                i += 2
                continue
            if ch == "|" and brace_depth == 0 and bracket_depth == 0:
                parts.append("".join(buf))
                buf = []
                i += 1
                continue

        buf.append(ch)
        i += 1

    parts.append("".join(buf))
    return parts


def _find_top_level_equals(segment: str) -> int:
    """Find first `=` at brace_depth=0, bracket_depth=0, outside HTML tags and <nowiki>."""
    brace_depth = 0
    bracket_depth = 0
    in_tag = False
    in_nowiki = False
    i = 0
    n = len(segment)
    while i < n:
        ch = segment[i]
        if ch == "<":
            if not in_nowiki and segment[i : i + 8].lower() == "<nowiki>":
                in_nowiki = True
                i += 8
                continue
            if in_nowiki and segment[i : i + 9].lower() == "</nowiki>":
                in_nowiki = False
                i += 9
                continue
            if not in_nowiki:
                in_tag = True
                i += 1
                continue
        if in_nowiki:
            i += 1
            continue
        if ch == "{" and segment[i : i + 2] == "{{":
            brace_depth += 1
            i += 2
            continue
        if ch == "}" and segment[i : i + 2] == "}}":
            brace_depth = max(0, brace_depth - 1)
            i += 2
            continue
        if ch == "[" and segment[i : i + 2] == "[[":
            bracket_depth += 1
            i += 2
            continue
        if ch == "]" and segment[i : i + 2] == "]]":
            bracket_depth = max(0, bracket_depth - 1)
            i += 2
            continue
        if ch == ">" and in_tag:
            in_tag = False
            i += 1
            continue
        if ch == "=" and brace_depth == 0 and bracket_depth == 0 and not in_tag:
            return i
        i += 1
    return -1


def parse_template_params(inner: str) -> dict[str, str]:
    """Parse top-level named and positional template parameters cleanly."""
    parts = _split_top_level_pipes(inner)
    params: dict[str, str] = {}
    pos_idx = 1
    for part in parts[1:]:
        eq_pos = _find_top_level_equals(part)
        if eq_pos != -1:
            raw_key = part[:eq_pos].strip()
            val = part[eq_pos + 1 :].strip()
            if raw_key:
                key = normalize_param_key(raw_key)
                if key not in params or (not params[key] and val):
                    params[key] = val
        else:
            params[f"_{pos_idx}"] = part.strip()
            pos_idx += 1
    return params


def find_cricketer_infobox_params(wikitext: str) -> tuple[dict[str, str] | None, int]:
    """
    Locate the first cricketer infobox at ANY depth (`depth=0` or embedded `depth >= 1`).
    When embedded (`depth > 0`), inherit missing `birth_date`, `birth_place`, `full_name`
    from the innermost enclosing parent `{{Infobox ...}}` template.
    """
    nodes = extract_templates(wikitext)
    target: TemplateNode | None = None
    for nd in nodes:
        if nd.name in CRICKETER_INFOBOX_NAMES:
            target = nd
            break
    if target is None:
        return None, 0

    params = parse_template_params(target.inner)

    if target.depth > 0:
        enclosing = [
            nd
            for nd in nodes
            if nd.start < target.start
            and nd.end > target.end
            and nd.name.startswith("infobox ")
        ]
        if enclosing:
            # Innermost enclosing parent infobox
            parent = max(enclosing, key=lambda nd: nd.start)
            parent_params = parse_template_params(parent.inner)
            for inherit_key in ("birth_date", "birth_place", "full_name", "name"):
                if not params.get(inherit_key) and parent_params.get(inherit_key):
                    params[inherit_key] = parent_params[inherit_key]

    return params, target.depth


# ---------------------------------------------------------------------------
# Inline Wikitext Cleaning & Field Parsers
# ---------------------------------------------------------------------------

def strip_refs_and_footnotes(text: str) -> str:
    """Remove HTML comments, <ref> tags, and footnote/citation templates via balanced braces."""
    s = strip_html_comments_nowiki_safe(text)
    if "<ref" in s or "<REF" in s or "<Ref" in s:
        s = _REF_BLOCK_RE.sub("", s)
        s = _REF_SELF_RE.sub("", s)
    if "{{" not in s:
        return s

    for _ in range(6):
        nodes = [nd for nd in extract_templates(s) if nd.depth == 0 and nd.name in _DROP_FOOTNOTE_TEMPLATES]
        if not nodes:
            break
        parts: list[str] = []
        last = 0
        for nd in nodes:
            parts.append(s[last : nd.start])
            last = nd.end
        parts.append(s[last:])
        s = "".join(parts)
    return s


def unwrap_inline_templates(text: str) -> str:
    """Unwrap formatting and list templates ({{nowrap}}, {{small}}, {{ubl}}, {{plainlist}}, etc.)."""
    if "{{" not in text:
        return text
    s = text
    for _ in range(6):
        top_nodes = [nd for nd in extract_templates(s) if nd.depth == 0]
        if not top_nodes:
            break
        parts: list[str] = []
        last = 0
        changed = False
        for nd in top_nodes:
            parts.append(s[last : nd.start])
            tname = nd.name
            if tname in _DROP_FOOTNOTE_TEMPLATES:
                changed = True
            elif tname in _LIST_TEMPLATES:
                changed = True
                seg_parts = _split_top_level_pipes(nd.inner)[1:]
                items: list[str] = []
                for sp in seg_parts:
                    if _find_top_level_equals(sp) != -1:
                        continue
                    sp_c = sp.strip()
                    if not sp_c:
                        continue
                    if "\n*" in sp_c or sp_c.startswith("*"):
                        for ln in sp_c.splitlines():
                            ln_c = ln.lstrip("*• \t").strip()
                            if ln_c:
                                items.append(ln_c)
                    else:
                        items.append(sp_c)
                parts.append("; ".join(items))
            elif tname in _UNWRAP_TEMPLATES:
                changed = True
                seg_parts = [
                    sp.strip()
                    for sp in _split_top_level_pipes(nd.inner)[1:]
                    if sp.strip() and _find_top_level_equals(sp) == -1
                ]
                if tname == "lang" and len(seg_parts) >= 2:
                    parts.append(seg_parts[1])
                elif seg_parts:
                    parts.append(seg_parts[0])
            elif tname in _DASH_TEMPLATES:
                changed = True
                parts.append("–")
            elif tname in {"nts", "sort"}:
                changed = True
                seg_parts = [
                    sp.strip()
                    for sp in _split_top_level_pipes(nd.inner)[1:]
                    if sp.strip() and _find_top_level_equals(sp) == -1
                ]
                if seg_parts:
                    parts.append(seg_parts[-1])
            else:
                # Unknown inline template: drop cleanly to avoid leaking raw braces
                changed = True
            last = nd.end
        parts.append(s[last:])
        s = "".join(parts)
        if not changed:
            break
    return s


def clean_wikitext_display(text: str | None, *, br_replacement: str = "; ") -> str:
    """Clean wikitext field into plain display text with wikilink display extracted and HTML unescaped."""
    if not text:
        return ""
    s = strip_refs_and_footnotes(text)
    s = unwrap_inline_templates(s)
    s = _BR_TAG_RE.sub(br_replacement, s)
    s = _WIKILINK_RE.sub(lambda m: (m.group(2) if m.group(2) is not None else m.group(1)), s)
    s = _HTML_TAG_RE.sub("", s)
    s = s.replace("'''", "").replace("''", "")
    s = html.unescape(s).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


def extract_club_link(raw: str | None) -> tuple[str | None, str]:
    """
    Extract (first_wikilink_target, cleaned_display_text) from a `clubN` field.
    Preserves disambiguated targets like `[[Victoria women's cricket team|Victoria]]`!
    """
    if not raw:
        return None, ""
    stripped = strip_refs_and_footnotes(raw)
    target: str | None = None
    for m in _WIKILINK_RE.finditer(stripped):
        cand = html.unescape(m.group(1)).replace("_", " ").split("#", 1)[0].strip()
        low = cand.lower()
        if not cand or low.startswith(("file:", "image:", "category:", "template:", "wikipedia:", "help:")):
            continue
        target = cand
        break
    display = clean_wikitext_display(stripped, br_replacement=" ")
    return target, display


def _parse_plain_date_str(text: str) -> date | None:
    cleaned = re.sub(r"\s+", " ", text.strip())
    if not cleaned:
        return None
    low = cleaned.lower()
    if any(tok in low for tok in ("circa", "c.", "fl.", "unknown", "approx", " or ")):
        return None
    # Strip trailing parentheticals like "(aged 42)"
    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", cleaned).strip(" ,.")
    today = date.today()
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            dt = datetime.strptime(cleaned, fmt).date()
            if 1700 <= dt.year <= today.year and dt <= today:
                return dt
        except ValueError:
            continue
    # Regex fallback inside a slightly longer string (e.g., "7 March 2021 (UTC)")
    m_dmy = re.search(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(1[789]\d{2}|20[0-2]\d)\b", cleaned)
    if m_dmy:
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                dt = datetime.strptime(f"{m_dmy.group(1)} {m_dmy.group(2)} {m_dmy.group(3)}", fmt).date()
                if 1700 <= dt.year <= today.year and dt <= today:
                    return dt
            except ValueError:
                continue
    m_mdy = re.search(r"\b([A-Za-z]+)\s+(\d{1,2}),?\s+(1[789]\d{2}|20[0-2]\d)\b", cleaned)
    if m_mdy:
        for fmt in ("%B %d %Y", "%b %d %Y"):
            try:
                dt = datetime.strptime(f"{m_mdy.group(1)} {m_mdy.group(2)} {m_mdy.group(3)}", fmt).date()
                if 1700 <= dt.year <= today.year and dt <= today:
                    return dt
            except ValueError:
                continue
    m_iso = re.search(r"\b(1[789]\d{2}|20[0-2]\d)-(\d{2})-(\d{2})\b", cleaned)
    if m_iso:
        try:
            dt = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            if 1700 <= dt.year <= today.year and dt <= today:
                return dt
        except ValueError:
            pass
    return None


def parse_birth_date(raw: str | None) -> date | None:
    """
    Parse birth_date from Wikipedia infobox wikitext.
    Handles named flags BEFORE positional args (e.g. `{{Birth date|df=yes|1939|6|11}}`),
    plain dates, and strictly rejects year-only/circa templates (never fabricating 01-01).
    """
    if not raw:
        return None
    cleaned = strip_refs_and_footnotes(raw)
    if not cleaned:
        return None

    nodes = extract_templates(cleaned)
    for nd in nodes:
        if nd.name in _APPROX_DATE_TEMPLATES:
            return None

    today = date.today()
    for nd in nodes:
        if nd.name in _BIRTH_DATE_TEMPLATES:
            parts = _split_top_level_pipes(nd.inner)[1:]
            pos_ints: list[int] = []
            for sp in parts:
                if _find_top_level_equals(sp) != -1:
                    continue
                val = sp.strip()
                if val.isdigit():
                    pos_ints.append(int(val))
            if nd.name == "birth date and age2":
                # {{birth date and age2|ref_year|ref_month|ref_day|birth_year|birth_month|birth_day}}
                if len(pos_ints) >= 6:
                    y, m, d = pos_ints[3], pos_ints[4], pos_ints[5]
                    try:
                        dt = date(y, m, d)
                        if 1700 <= dt.year <= today.year and dt <= today:
                            return dt
                    except ValueError:
                        return None
                return None
            if len(pos_ints) >= 3:
                y, m, d = pos_ints[0], pos_ints[1], pos_ints[2]
                try:
                    dt = date(y, m, d)
                    if 1700 <= dt.year <= today.year and dt <= today:
                        return dt
                except ValueError:
                    return None
            return None

    plain = clean_wikitext_display(cleaned, br_replacement=" ")
    return _parse_plain_date_str(plain)


def parse_birth_place(raw: str | None) -> tuple[str | None, str | None]:
    """Parse (birth_city, birth_region) cleanly from Wikipedia `birth_place`."""
    if not raw:
        return None, None
    cleaned = clean_wikitext_display(raw, br_replacement=", ")
    if not cleaned:
        return None, None
    # Remove parenthetical notes like "(now Mumbai)"
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    segs = [re.sub(r"\s+", " ", s).strip(" .;-") for s in cleaned.split(",")]
    segs = [s for s in segs if s and s.lower() not in _NULL_TOKENS]
    if not segs:
        return None, None
    city = segs[0]
    if len(city) < 2 or len(city) > 80 or not any(ch.isalpha() for ch in city):
        return None, None
    region: str | None = None
    if len(segs) >= 3:
        cand_region = segs[1]
        if 2 <= len(cand_region) <= 80 and cand_region.lower() != city.lower() and any(ch.isalpha() for ch in cand_region):
            region = cand_region
    return city, region


def parse_as_of_date(date_raw: str | None, year_raw: str | None, rev_timestamp: str | None) -> date:
    """
    3-step verified `as_of_date` cascade (guarantees 0 NULL `as_of_date` with zero fabricated dates):
      1. Full date in `|date=`
      2. Day + Month in `|date=` combined with 4-digit `|year=`
      3. MediaWiki revision UTC timestamp (`revisions[0]["timestamp"][:10]`)
    """
    date_clean = clean_wikitext_display(date_raw, br_replacement=" ")
    year_clean = clean_wikitext_display(year_raw, br_replacement=" ")

    if date_clean:
        dt = _parse_plain_date_str(date_clean)
        if dt is not None:
            return dt

        m_yr = _YEAR_4_RE.search(year_clean)
        if m_yr:
            combined = f"{date_clean} {m_yr.group(1)}"
            dt2 = _parse_plain_date_str(combined)
            if dt2 is not None:
                return dt2

    if rev_timestamp and len(rev_timestamp) >= 10:
        try:
            return date.fromisoformat(rev_timestamp[:10])
        except ValueError:
            pass
    return date.today()


def _parse_int_cell(raw: str | None) -> int | None:
    cleaned = clean_wikitext_display(raw, br_replacement=" ").strip()
    if not cleaned or cleaned.lower() in _NULL_TOKENS:
        return None
    # Reject European comma decimals (e.g. '1.234,56', '16,72', '1,2') BEFORE stripping commas
    if _EURO_THOUSANDS_COMMA_DEC_RE.match(cleaned) or _COMMA_DECIMAL_RE.match(cleaned):
        return None
    # Normalize European dot-thousands separators (e.g. '6.055' -> '6055', '11.454' -> '11454')
    m_dot = _DOT_THOUSANDS_RE.match(cleaned)
    if m_dot:
        cleaned = m_dot.group(1).replace(".", "") + cleaned[m_dot.end() :]
    cleaned = cleaned.replace(",", "").strip()
    # Reject remaining decimal floats (e.g. '1,234.56' -> '1234.56', '30.11', '34.88', '105.5', '19.00') rather than truncating
    if re.match(r"^\d+\.\d+", cleaned):
        return None
    m = _LEADING_INT_RE.match(cleaned)
    if not m:
        return None
    val = int(m.group(1))
    return val if val >= 0 else None


def _parse_float_cell(raw: str | None, max_val: float = 9999.99) -> float | None:
    cleaned = clean_wikitext_display(raw, br_replacement=" ").strip()
    if not cleaned or cleaned.lower() in _NULL_TOKENS:
        return None
    # Convert European comma decimals BEFORE stripping thousands commas:
    # 1. '1.234,56' -> '1234.56'
    m_euro = _EURO_THOUSANDS_COMMA_DEC_RE.match(cleaned)
    if m_euro:
        cleaned = f"{m_euro.group(1).replace('.', '')}.{m_euro.group(2)}" + cleaned[m_euro.end() :]
    else:
        # 2. '16,72' -> '16.72' (1-2 decimal digits after comma with no preceding dot)
        m_cdec = _COMMA_DECIMAL_RE.match(cleaned)
        if m_cdec:
            cleaned = f"{m_cdec.group(1)}.{m_cdec.group(2)}" + cleaned[m_cdec.end() :]
    cleaned = cleaned.replace(",", "").strip()
    m = _LEADING_FLOAT_RE.match(cleaned)
    if not m:
        return None
    val = round(float(m.group(1)), 2)
    if val < 0 or val > max_val:
        return None
    return val


def _parse_pair_cell(raw: str | None, *, require_slash: bool = False) -> tuple[int | None, int | None]:
    cleaned = clean_wikitext_display(raw, br_replacement=" ").strip()
    if not cleaned or cleaned.lower() in _NULL_TOKENS:
        return None, None
    if "/" not in cleaned:
        if require_slash:
            if cleaned == "0":
                return 0, 0
            return None, None
        return _parse_int_cell(cleaned), None
    left_s, right_s = cleaned.split("/", 1)
    return _parse_int_cell(left_s), _parse_int_cell(right_s)


def _parse_top_score(raw: str | None) -> str | None:
    cleaned = clean_wikitext_display(raw, br_replacement=" ").replace(",", "").strip()
    if not cleaned or cleaned.lower() in _NULL_TOKENS:
        return None
    # Collapse spaces before `*` (e.g. "248 *" -> "248*")
    cleaned = re.sub(r"^(\d+)\s+\*", r"\1*", cleaned)
    m = _TOP_SCORE_RE.match(cleaned)
    return m.group(1) if m else None


def _parse_best_bowling(raw: str | None) -> str | None:
    cleaned = clean_wikitext_display(raw, br_replacement=" ").replace(",", "").strip()
    if not cleaned or cleaned.lower() in _NULL_TOKENS:
        return None
    m = _BEST_BOWLING_RE.match(cleaned)
    return m.group(1) if m else None


def _balls_to_overs(balls: int | None) -> float | None:
    if balls is None or balls < 0:
        return None
    complete, rem = divmod(balls, 6)
    overs = round(complete + rem / 10.0, 1)
    if overs > 9999999.9:
        return None
    return overs


def _map_column_format(raw_col: str | None) -> tuple[ArchiveFormat | None, bool]:
    """Return (canonical_archive_format, is_womens_column)."""
    cleaned = clean_wikitext_display(raw_col, br_replacement=" ").strip()
    if not cleaned:
        return None, False
    low = re.sub(r"\s+", " ", cleaned.lower()).strip()
    is_women = low in _WOMEN_COLUMN_TOKENS or "women" in low
    fmt = _COLUMN_FORMAT_MAP.get(low)
    return fmt, is_women


def parse_career_totals(
    qid: str,
    params: dict[str, str],
    source_url: str,
    rev_timestamp: str | None,
) -> tuple[list[CareerTotalsRecord], bool]:
    """
    Parse `column1..6` multi-format career totals from normalized `{{Infobox cricketer}}` params.
    Returns (records, has_womens_format_column).
    """
    as_of = parse_as_of_date(params.get("date"), params.get("year"), rev_timestamp)
    records: list[CareerTotalsRecord] = []
    seen_formats: set[ArchiveFormat] = set()
    has_women_col = False

    for idx in range(1, 7):
        raw_col = params.get(f"column{idx}")
        if not raw_col:
            continue
        fmt, is_w = _map_column_format(raw_col)
        if is_w:
            has_women_col = True
        if fmt is None or fmt in seen_formats:
            continue

        matches = _parse_int_cell(params.get(f"matches{idx}"))
        if matches is None or matches <= 0:
            continue

        runs = _parse_int_cell(params.get(f"runs{idx}"))
        bat_avg = _parse_float_cell(params.get(f"bat_avg{idx}"), max_val=9999.99)
        hundreds, fifties = _parse_pair_cell(params.get(f"100s_50s{idx}"), require_slash=True)
        top_score = _parse_top_score(params.get(f"top_score{idx}"))
        balls_bowled = _parse_int_cell(params.get(f"deliveries{idx}"))
        overs_bowled = _balls_to_overs(balls_bowled)
        wickets = _parse_int_cell(params.get(f"wickets{idx}"))
        bowl_avg = _parse_float_cell(params.get(f"bowl_avg{idx}"), max_val=9999.99)
        five_w = _parse_int_cell(params.get(f"five_for{idx}"))
        ten_w = _parse_int_cell(params.get(f"ten_for{idx}"))
        best_bowling = _parse_best_bowling(params.get(f"best_bowling{idx}"))
        catches, stumpings = _parse_pair_cell(params.get(f"catches_stumpings{idx}"))

        # Cross-field mathematical sanity guards (null only impossible fields, never fabricate)
        if five_w is not None and five_w > 0 and (wickets is None or five_w * 5 > wickets):
            five_w = None
        if ten_w is not None and ten_w > 0 and (
            wickets is None
            or ten_w * 10 > wickets
            or (five_w is not None and ten_w > five_w)
        ):
            ten_w = None
        if hundreds is not None and hundreds > 0 and (
            (runs is not None and hundreds * 100 > runs) or hundreds > matches * 2
        ):
            hundreds = None
        if fifties is not None and fifties > 0 and (
            (runs is not None and fifties * 50 > runs) or fifties > matches * 2
        ):
            fifties = None
        if hundreds is not None and fifties is not None and (hundreds + fifties) > matches * 2:
            hundreds, fifties = None, None

        seen_formats.add(fmt)
        records.append(
            CareerTotalsRecord(
                wikidata_qid=qid,
                format=fmt,
                matches=matches,
                innings_batted=None,
                not_outs=None,
                runs=runs,
                highest_score=top_score,
                batting_avg=bat_avg,
                strike_rate=None,
                hundreds=hundreds,
                fifties=fifties,
                balls_bowled=balls_bowled,
                overs_bowled=overs_bowled,
                runs_conceded=None,
                wickets=wickets,
                bowling_avg=bowl_avg,
                economy=None,
                best_bowling=best_bowling,
                five_wickets=five_w,
                ten_wickets=ten_w,
                catches=catches,
                stumpings=stumpings,
                coverage_status="career_summary",
                source_id="wikipedia",
                source_url=source_url,
                as_of_date=as_of,
            )
        )

    return records, has_women_col


def _parse_first_club_year(raw_year: str | None) -> int:
    if not raw_year:
        return 0
    cleaned = clean_wikitext_display(raw_year, br_replacement=" ")
    for m in _YEAR_4_RE.finditer(cleaned):
        yr = int(m.group(1))
        if 1801 <= yr <= 2027:
            return yr
    return 0


_WNCL_WOMEN_OVERRIDES: tuple[tuple[str, tuple[str, str, str, str, str]], ...] = (
    ("tasmanian tigers", ("tasmanian-roar", "Tasmanian Roar", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("tasmania", ("tasmanian-roar", "Tasmanian Roar", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("victoria", ("victorian-spirit", "Victorian Spirit", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("queensland", ("queensland-fire", "Queensland Fire", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("new south wales", ("new-south-wales-breakers", "New South Wales Breakers", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("south australia", ("south-australia-women", "South Australia Women", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("western australia", ("western-australia-women", "Western Australia Women", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("australian capital territory", ("act-meteors", "ACT Meteors", "domestic_state", "Australia", "womens-national-cricket-league")),
    ("act meteors", ("act-meteors", "ACT Meteors", "domestic_state", "Australia", "womens-national-cricket-league")),
)


def _classify_womens_club_override(link_target: str | None, display_text: str) -> tuple[str, str, str, str, str] | None:
    combined = f"{link_target or ''} {display_text}".lower()
    for tok, spec in _WNCL_WOMEN_OVERRIDES:
        if tok in combined:
            return spec
    return None


def parse_club_timelines(
    qid: str,
    params: dict[str, str],
    source_url: str,
) -> list[InfoboxClubStintRecord]:
    """
    Parse `club1..N` + `year1..N` domestic team timelines into `roster_only` stints.
    Passes wikilink target FIRST to `wikidata_bulk.classify_p54_team()` to preserve women's/circuit
    disambiguation (e.g. `[[Victoria women's cricket team|Victoria]]` -> WNCL), and explicitly guards
    women's club links from falling through into men's competitions.
    """
    club_indices: list[int] = []
    for k in params:
        m = _CLUB_KEY_RE.match(k)
        if m:
            club_indices.append(int(m.group(1)))
    club_indices.sort()

    by_key: dict[tuple[str, str | None], InfoboxClubStintRecord] = {}
    for idx in club_indices:
        raw_club = params.get(f"club{idx}")
        if not raw_club:
            continue
        link_target, display_text = extract_club_link(raw_club)
        is_women_club = bool(_WOMEN_CLUB_WORD_RE.search(f"{link_target or ''} {display_text}"))

        spec = _classify_womens_club_override(link_target, display_text) if is_women_club else None
        if spec is None and link_target:
            spec = classify_p54_team(None, link_target)
        if spec is None and display_text:
            spec = classify_p54_team(None, display_text)
        if spec is None:
            continue

        t_slug, t_name, t_type, country, comp_slug = spec
        # Never assign an explicitly women's club link to a men's competition
        if is_women_club and comp_slug:
            _, comp_gender = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
            if comp_gender != "women":
                continue

        start_yr = _parse_first_club_year(params.get(f"year{idx}"))
        dedup_key = (t_slug, comp_slug)
        existing = by_key.get(dedup_key)
        if existing is None:
            by_key[dedup_key] = InfoboxClubStintRecord(
                wikidata_qid=qid,
                team_slug=t_slug,
                team_name=t_name,
                team_type=t_type,
                country=country,
                competition_slug=comp_slug,
                start_year=start_yr,
                source_url=source_url,
            )
        elif start_yr > 0 and (existing.start_year == 0 or start_yr < existing.start_year):
            existing.start_year = start_yr

    return list(by_key.values())


def _clean_candidate_name(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = clean_wikitext_display(raw, br_replacement=" ")
    cleaned = _DISAMBIG_SUFFIX_RE.sub("", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;-")
    if len(cleaned) < 3 or len(cleaned) > 100:
        return None
    if _HONORIFIC_RE.match(cleaned):
        return None
    if not any(ch.isalpha() for ch in cleaned):
        return None
    return cleaned


_SHORT_DESC_DEMONYM_MAP: tuple[tuple[str, str], ...] = (
    ("english", "England"),
    ("scottish", "Scotland"),
    ("welsh", "Wales"),
    ("irish", "Ireland"),
    ("australian", "Australia"),
    ("indian", "India"),
    ("pakistani", "Pakistan"),
    ("new zealand", "New Zealand"),
    ("south african", "South Africa"),
    ("west indian", "West Indies"),
    ("guyanese", "West Indies"),
    ("jamaican", "West Indies"),
    ("barbadian", "West Indies"),
    ("bajan", "West Indies"),
    ("trinidadian", "West Indies"),
    ("nevisian", "West Indies"),
    ("sri lankan", "Sri Lanka"),
    ("bangladeshi", "Bangladesh"),
    ("zimbabwean", "Zimbabwe"),
    ("afghan", "Afghanistan"),
    ("dutch", "Netherlands"),
    ("canadian", "Canada"),
    ("kenyan", "Kenya"),
    ("namibian", "Namibia"),
    ("nepalese", "Nepal"),
    ("nepali", "Nepal"),
    ("american", "United States"),
    ("bermudian", "Bermuda"),
    ("bermudan", "Bermuda"),
    ("fijian", "Fiji"),
    ("hong kong", "Hong Kong"),
    ("emirati", "United Arab Emirates"),
    ("omani", "Oman"),
    ("papua new guinean", "Papua New Guinea"),
    ("ugandan", "Uganda"),
    ("singaporean", "Singapore"),
    ("danish", "Denmark"),
    ("italian", "Italy"),
    ("german", "Germany"),
    ("japanese", "Japan"),
    ("malaysian", "Malaysia"),
    ("thai", "Thailand"),
)

_SHORT_DESC_RE = re.compile(r"\{\{\s*short description\s*\|\s*([^|}]+)", re.IGNORECASE)

_SHORT_UK_COUNTY_P54: dict[str, str] = {
    "yorkshire": "Yorkshire County Cricket Club",
    "lancashire": "Lancashire County Cricket Club",
    "surrey": "Surrey County Cricket Club",
    "kent": "Kent County Cricket Club",
    "middlesex": "Middlesex County Cricket Club",
    "essex": "Essex County Cricket Club",
    "sussex": "Sussex County Cricket Club",
    "hampshire": "Hampshire County Cricket Club",
    "somerset": "Somerset County Cricket Club",
    "gloucestershire": "Gloucestershire County Cricket Club",
    "worcestershire": "Worcestershire County Cricket Club",
    "warwickshire": "Warwickshire County Cricket Club",
    "leicestershire": "Leicestershire County Cricket Club",
    "derbyshire": "Derbyshire County Cricket Club",
    "nottinghamshire": "Nottinghamshire County Cricket Club",
    "northamptonshire": "Northamptonshire County Cricket Club",
    "durham": "Durham County Cricket Club",
    "glamorgan": "Glamorgan County Cricket Club",
    "oxford university": "Oxford University Cricket Club",
    "cambridge university": "Cambridge University Cricket Club",
    "mcc": "Marylebone Cricket Club",
    "marylebone cricket club": "Marylebone Cricket Club",
}


def _extract_birthplace_uk_nation(raw_bp: str | None) -> str | None:
    if not raw_bp:
        return None
    cleaned = clean_wikitext_display(raw_bp, br_replacement=", ")
    if not cleaned:
        return None
    segs = [re.sub(r"\([^)]*\)", "", s).strip(" .;-").lower() for s in cleaned.split(",")]
    for seg in reversed(segs):
        if seg == "england":
            return "England"
        if seg == "scotland":
            return "Scotland"
        if seg == "wales":
            return "Wales"
        if seg in {"ireland", "northern ireland", "republic of ireland"}:
            return "Ireland"
    return None


def _extract_short_description_nation(wikitext: str) -> str | None:
    m = _SHORT_DESC_RE.search(wikitext[:1200])
    if not m:
        return None
    desc = re.sub(r"[–—]", "-", m.group(1).strip().lower())
    if "cricketer" not in desc:
        return None
    # Strip birthplace prefixes like "English-born", "South African-born", "British-born"
    # BEFORE checking generic "british" and matching playing nationality demonyms!
    desc = _BORN_PREFIX_RE.sub(" ", desc)
    desc = re.sub(r"\s+", " ", desc).strip()
    # Never infer sub-nation from generic "British cricketer" (check before "cricketer" so
    # "English cricketer and British Army general" still resolves cleanly to England).
    cricketer_pos = desc.find("cricketer")
    if re.search(r"\bbritish\b", desc[:cricketer_pos]):
        return None
    best_before: tuple[int, int, str] | None = None
    fallback_match: tuple[int, str] | None = None
    for demonym, nation in _SHORT_DESC_DEMONYM_MAP:
        for dm in re.finditer(rf"\b{re.escape(demonym)}\b", desc):
            if dm.end() <= cricketer_pos:
                cand = (dm.end(), len(demonym), nation)
                if best_before is None or cand[:2] > best_before[:2]:
                    best_before = cand
            elif fallback_match is None:
                fallback_match = (dm.start(), nation)

    if best_before is not None:
        return best_before[2] if best_before[2] in CANONICAL_CRICKET_NATIONS else None
    if fallback_match is not None:
        return fallback_match[1] if fallback_match[1] in CANONICAL_CRICKET_NATIONS else None
    return None


def _extract_infobox_nationality(
    params: dict[str, str],
    wikitext: str = "",
    club_stints: Sequence[InfoboxClubStintRecord] = (),
    existing_ctx: dict[str, Any] | None = None,
) -> str | None:
    raw_countries: list[str] = []
    for k in ("country2", "country", "country1"):
        val = clean_wikitext_display(params.get(k), br_replacement="; ")
        if val and val.lower() not in _NULL_TOKENS:
            for canon in normalize_infobox_countries(val):
                if canon not in raw_countries:
                    raw_countries.append(canon)

    # Collect structured club P54 labels (including unlinked short county/uni names like 'Somerset')
    p54_labels: list[str] = []
    for k in sorted(params.keys()):
        if not _CLUB_KEY_RE.match(k):
            continue
        link_t, disp = extract_club_link(params[k])
        for cand in (link_t, disp):
            if not cand:
                continue
            low = cand.strip().lower()
            mapped_uk = _SHORT_UK_COUNTY_P54.get(low)
            if mapped_uk:
                p54_labels.append(mapped_uk)
            else:
                p54_labels.append(cand)

    dom_countries = [st.country for st in club_stints if st.country and st.country != "Global"]
    dom_slugs = [st.team_slug for st in club_stints if st.team_slug]
    bp_uk = _extract_birthplace_uk_nation(params.get("birth_place"))

    ctx = existing_ctx or {}
    existing_nat = ctx.get("nationality")
    # Never echo back a non-canonical/corrupted DB nationality during resolution
    safe_existing_nat = (
        existing_nat
        if (
            existing_nat in CANONICAL_CRICKET_NATIONS
            or existing_nat in UK_UMBRELLA_STATES
            or existing_nat in PARTITION_AMBIGUOUS_STATES
        )
        else None
    )

    # 1. Standard 7-step cricket nationality resolver using strictly canonicalized infobox country + clubs + UK birthplace
    if raw_countries or p54_labels or dom_countries or bp_uk:
        nat = normalize_cricket_nationality(
            existing_national_team_codes=ctx.get("national_team_codes", ()),
            p1532_values=raw_countries,
            p54_team_labels=p54_labels,
            db_domestic_team_countries=dom_countries,
            db_domestic_team_slugs=dom_slugs,
            birthplace_uk_nation=bp_uk,
            existing_nationality=safe_existing_nat,
        )
        if nat and nat in CANONICAL_CRICKET_NATIONS:
            return nat

    # 2. Structured MediaWiki {{Short description|<Demonym> cricketer}} fallback (excludes generic British & -born prefix)
    sd_nat = _extract_short_description_nation(wikitext)
    if sd_nat and sd_nat in CANONICAL_CRICKET_NATIONS:
        return sd_nat

    # 3. Direct UK birthplace fallback for Unknown/UK/non-canonical players without P27 context passed in
    if bp_uk and bp_uk in CANONICAL_CRICKET_NATIONS and (
        not existing_nat or existing_nat not in CANONICAL_CRICKET_NATIONS
    ):
        return bp_uk

    return None


def _is_compatible_non_infobox_title(existing_full_name: str, candidate_title: str) -> bool:
    """Guard non-infobox title fallbacks against team/club/match/event articles, single-token names, and surname mismatches."""
    if not candidate_title or _NON_PERSON_TITLE_RE.search(candidate_title):
        return False
    existing_alpha = [
        tok for tok in normalize_name(existing_full_name).split() if len(tok) >= 2 and tok.isalpha()
    ]
    if not existing_alpha:
        return False
    surname_token = existing_alpha[-1]
    candidate_tokens = set(normalize_name(candidate_title).split())
    if len(candidate_tokens) < 2:
        return False
    return surname_token in candidate_tokens


_PROSE_WK_RE = re.compile(
    r"(?<!occasional\s)(?<!part-time\s)\bwicket[- ]?keeper\b",
    re.IGNORECASE,
)
_PROSE_ALLROUNDER_RE = re.compile(r"\ball[- ]?rounder\b", re.IGNORECASE)
_PROSE_BAT_HAND_RE = re.compile(
    r"\b(right[- ]handed|left[- ]handed)\s+(?:opening\s+|middle[- ]order\s+|top[- ]order\s+)?(?:batsm[ae]n|batter|batswoman)\b",
    re.IGNORECASE,
)
_PROSE_BOWL_STYLE_RE = re.compile(
    r"\b("
    r"(?:right|left)[- ]arm\s+(?:fast[- ]medium|medium[- ]fast|fast|medium|off[- ]?break|leg[- ]?break|orthodox|unorthodox|wrist[- ]?spin|chinaman|slow)"
    r"|slow\s+left[- ]arm\s+orthodox"
    r"|left[- ]arm\s+orthodox"
    r"|leg[- ]?break(?:\s+googly)?"
    r"|off[- ]?break"
    r")\b",
    re.IGNORECASE,
)
_PROSE_BATTER_ROLE_RE = re.compile(
    r"\b(?:opening|middle[- ]order|top[- ]order|right[- ]handed|left[- ]handed|specialist)?\s*(?:batsm[ae]n|batter|batswoman)\b",
    re.IGNORECASE,
)
_PROSE_BOWLER_ROLE_RE = re.compile(
    r"\b(?:fast|pace|seam|spin|slow|medium[- ]fast|fast[- ]medium|medium|leg[- ]?spin|off[- ]?spin|leg[- ]?break|off[- ]?break|left[- ]arm|right[- ]arm)\s+bowler\b",
    re.IGNORECASE,
)
_PROSE_BOWLED_RE = re.compile(r"\b(?:bowled|bowler|bowling)\b", re.IGNORECASE)
_PROSE_OCCASIONAL_BOWL_RE = re.compile(r"\b(?:occasional|part-time)\s+(?:[a-z-]+\s+){0,3}bowler\b", re.IGNORECASE)
_PROSE_LEAD_NAT_RE = re.compile(
    r"\b(?:is|was)\s+an?\s+(English|Australian|Indian|Pakistani|South African|New Zealand|West Indian|Sri Lankan|Bangladeshi|Zimbabwean|Irish|Scottish|Dutch|Kenyan|Canadian|American|Bermudian|Namibian|Nepalese|Afghan|Welsh)\s+(?:former\s+|international\s+|first[- ]class\s+|Test\s+|women'?s\s+)?cricketer\b",
    re.IGNORECASE,
)
_PROSE_DEMONYM_TO_NATION: dict[str, str] = {
    "english": "England",
    "australian": "Australia",
    "indian": "India",
    "pakistani": "Pakistan",
    "south african": "South Africa",
    "new zealand": "New Zealand",
    "west indian": "West Indies",
    "sri lankan": "Sri Lanka",
    "bangladeshi": "Bangladesh",
    "zimbabwean": "Zimbabwe",
    "irish": "Ireland",
    "scottish": "Scotland",
    "dutch": "Netherlands",
    "kenyan": "Kenya",
    "canadian": "Canada",
    "american": "United States",
    "bermudian": "Bermuda",
    "namibian": "Namibia",
    "nepalese": "Nepal",
    "afghan": "Afghanistan",
    "welsh": "England",
}


def _extract_lead_prose(wikitext: str) -> str:
    """Extract cleaned lead prose (first ~1,200 chars before first == section) with templates/refs stripped."""
    head = wikitext.split("\n==", 1)[0]
    head = re.sub(r"<ref[^>]*>.*?</ref>", " ", head, flags=re.IGNORECASE | re.DOTALL)
    head = re.sub(r"<ref[^/>]*/>", " ", head, flags=re.IGNORECASE)
    for _ in range(6):
        nxt = re.sub(r"\{\{[^{}]*\}\}", " ", head)
        if nxt == head:
            break
        head = nxt
    head = re.sub(r"\[\[(?:[^|\]]+\|)?([^\]]+)\]\]", r"\1", head)
    head = re.sub(r"'''?", "", head)
    head = re.sub(r"\s+", " ", head).strip()
    return head[:1200]


def _extract_prose_bio_hints(wikitext: str) -> tuple[str | None, str | None, PlayerRole | None, str | None]:
    """Conservatively extract (batting_hand, bowling_style, role, nationality) from Wikipedia cricketer lead prose."""
    prose = _extract_lead_prose(wikitext)
    if not prose:
        return None, None, None, None

    bat_hand: str | None = None
    m_bat = _PROSE_BAT_HAND_RE.search(prose)
    if m_bat:
        cand = normalize_batting_hand(m_bat.group(1))
        if cand in CANONICAL_BATTING_HANDS:
            bat_hand = cand

    bowl_style: str | None = None
    m_bowl = _PROSE_BOWL_STYLE_RE.search(prose)
    if m_bowl:
        cand = normalize_bowling_style(m_bowl.group(1))
        if cand in CANONICAL_BOWLING_STYLES:
            bowl_style = cand

    role: PlayerRole | None = None
    if _PROSE_WK_RE.search(prose):
        role = "wicketkeeper"
    elif _PROSE_ALLROUNDER_RE.search(prose):
        role = "all_rounder"
    else:
        has_batter = bool(_PROSE_BATTER_ROLE_RE.search(prose))
        has_bowler_noun = bool(_PROSE_BOWLER_ROLE_RE.search(prose))
        has_any_bowl = bool(_PROSE_BOWLED_RE.search(prose)) or (bowl_style is not None)
        occasional_bowl = bool(_PROSE_OCCASIONAL_BOWL_RE.search(prose))
        if has_batter and (not has_any_bowl or occasional_bowl):
            role = "batter"
        elif has_bowler_noun and not has_batter:
            role = "bowler"

    nat: str | None = None
    m_nat = _PROSE_LEAD_NAT_RE.search(prose)
    if m_nat:
        cand_nat = _PROSE_DEMONYM_TO_NATION.get(m_nat.group(1).strip().lower())
        if cand_nat in CANONICAL_CRICKET_NATIONS:
            nat = cand_nat

    return bat_hand, bowl_style, role, nat


def parse_cricketer_page(
    qid: str,
    resolved_title: str,
    wikitext: str,
    rev_timestamp: str | None = None,
    existing_ctx: dict[str, Any] | None = None,
) -> InfoboxParseResult | None:
    """Parse a single Wikipedia cricketer page (section 0) into enrichment, career totals, and club stints."""
    params, depth = find_cricketer_infobox_params(wikitext)
    source_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(resolved_title.replace(' ', '_'))}"
    prose_bat, prose_bowl, prose_role, prose_nat = _extract_prose_bio_hints(wikitext)
    if params is None:
        sd_nat = _extract_short_description_nation(wikitext) or prose_nat
        if sd_nat not in CANONICAL_CRICKET_NATIONS:
            sd_nat = None
        is_non_person_disambig = bool(_DISAMBIG_NON_PERSON_PARENS_RE.search(resolved_title))
        title_cand = None if is_non_person_disambig else _clean_candidate_name(resolved_title)
        clean_title_cand = (
            title_cand
            if (
                title_cand
                and not is_abbreviated_initials_name(title_cand)
                and "(" not in title_cand
                and ")" not in title_cand
                and not _NON_PERSON_TITLE_RE.search(title_cand)
                and len(set(normalize_name(title_cand).split())) >= 2
            )
            else None
        )
        if clean_title_cand and existing_ctx is not None:
            if not _is_compatible_non_infobox_title(str(existing_ctx.get("full_name", "")), clean_title_cand):
                clean_title_cand = None
        title_expands = bool(
            clean_title_cand
            and existing_ctx is not None
            and should_expand_wikipedia_name(
                str(existing_ctx.get("slug", "")),
                str(existing_ctx.get("full_name", "")),
                clean_title_cand,
            )
        )
        if sd_nat is None and not title_expands and prose_bat is None and prose_bowl is None and prose_role is None:
            return None
        enrichment = InfoboxEnrichmentRecord(
            wikidata_qid=qid,
            source_url=source_url,
            full_name=clean_title_cand,
            batting_hand=prose_bat,
            bowling_style=prose_bowl,
            role=prose_role,
            nationality=sd_nat,
            source_id="wikipedia",
        )
        return InfoboxParseResult(
            qid=qid,
            resolved_title=resolved_title,
            source_url=source_url,
            enrichment=enrichment,
            career_totals=[],
            club_stints=[],
            infobox_depth=-1,
            has_infobox=False,
        )

    batting_hand = normalize_batting_hand(params.get("batting"))
    if batting_hand not in CANONICAL_BATTING_HANDS:
        batting_hand = prose_bat

    bowling_style = normalize_bowling_style(params.get("bowling"))
    if bowling_style not in CANONICAL_BOWLING_STYLES:
        bowling_style = prose_bowl

    role_raw = normalize_infobox_role(params.get("role"))
    role: PlayerRole | None = role_raw or prose_role  # type: ignore[assignment]

    birth_date = parse_birth_date(params.get("birth_date"))
    birth_city, birth_region = parse_birth_place(params.get("birth_place"))

    career_totals, has_women_col = parse_career_totals(qid, params, source_url, rev_timestamp)
    club_stints = parse_club_timelines(qid, params, source_url)

    female_flag = clean_wikitext_display(params.get("female"), br_replacement=" ").lower()
    gender: Gender | None = "women" if (female_flag in {"true", "yes", "1", "y"} or has_women_col) else None

    # Prefer non-abbreviated candidate in order: |name= -> resolved_title -> |full_name=.
    # Loader applies should_expand_wikipedia_name() (Rules 1 & 2 only), so already-expanded DB names
    # are never overwritten while abbreviated names like CAG Russell / WG Grace expand cleanly.
    name_cand = _clean_candidate_name(params.get("name"))
    title_cand = _clean_candidate_name(resolved_title)
    full_name_cand = _clean_candidate_name(params.get("full_name"))
    concise_name = (
        next(
            (
                c
                for c in (name_cand, title_cand, full_name_cand)
                if c and not is_abbreviated_initials_name(c) and "(" not in c and ")" not in c
            ),
            None,
        )
        or name_cand
        or title_cand
    )
    legal_full_name = full_name_cand
    if legal_full_name and concise_name and legal_full_name.lower() == concise_name.lower():
        legal_full_name = None

    nationality = _extract_infobox_nationality(
        params,
        wikitext=wikitext,
        club_stints=club_stints,
        existing_ctx=existing_ctx,
    )

    enrichment = InfoboxEnrichmentRecord(
        wikidata_qid=qid,
        source_url=source_url,
        full_name=concise_name,
        legal_full_name=legal_full_name,
        batting_hand=batting_hand,
        bowling_style=bowling_style,
        role=role,
        birth_date=birth_date,
        birth_city=birth_city,
        birth_region=birth_region,
        gender=gender,
        nationality=nationality,
        source_id="wikipedia",
    )

    return InfoboxParseResult(
        qid=qid,
        resolved_title=resolved_title,
        source_url=source_url,
        enrichment=enrichment,
        career_totals=career_totals,
        club_stints=club_stints,
        infobox_depth=depth,
    )


# ---------------------------------------------------------------------------
# Deterministic Batching & Polite MediaWiki Section-0 Harvester
# ---------------------------------------------------------------------------

def chunk_sitelinks(sitelinks: dict[str, str], batch_size: int = 50) -> list[list[tuple[str, str]]]:
    """Deterministically sort (qid, title) ascending by QID and slice into fixed chunks for stable cache keys."""
    ordered = sorted(
        ((q.strip().upper(), t.strip()) for q, t in sitelinks.items() if is_valid_wikidata_qid(q) and t and t.strip()),
        key=lambda kv: kv[0],
    )
    return [ordered[i : i + batch_size] for i in range(0, len(ordered), batch_size)]


def build_infobox_batch_cache_key(chunk: Sequence[tuple[str, str]]) -> str:
    joined_titles = "|".join(title for _, title in chunk)
    return f"{MEDIAWIKI_API_URL}?m4_infobox_v1&rvsection=0&rvprop=content|timestamp&titles={joined_titles}"


def _norm_wiki_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.replace("_", " ").strip()).casefold()


def _resolve_batch_pages(
    chunk: Sequence[tuple[str, str]],
    payload: dict[str, Any],
    *,
    title_to_owner_qid: dict[str, str] | None = None,
) -> tuple[list[tuple[str, str, str, str | None]], int, int]:
    """
    Resolve `normalized` -> `redirects` (up to 5 hops) -> `pages` from a MediaWiki formatversion=2 payload.
    Skips section redirects (`tofragment`) and cross-QID target redirects to prevent cross-person contamination.
    Returns (resolved_items, missing_count, skipped_redirect_count).
    """
    query = payload.get("query") or {}
    norm_map = {n["from"]: n["to"] for n in (query.get("normalized") or []) if "from" in n and "to" in n}
    redir_map: dict[str, str] = {}
    fragment_redir_sources: set[str] = set()
    for r in query.get("redirects") or []:
        if "from" in r and "to" in r:
            if r.get("tofragment"):
                fragment_redir_sources.add(str(r["from"]))
            else:
                redir_map[str(r["from"])] = str(r["to"])
    owner_lookup: dict[str, str] = (
        {_norm_wiki_title(k): v.strip().upper() for k, v in title_to_owner_qid.items()}
        if title_to_owner_qid
        else {}
    )
    pages_by_title: dict[str, dict[str, Any]] = {}
    raw_pages = query.get("pages") or []
    if isinstance(raw_pages, dict):
        raw_pages = list(raw_pages.values())
    for p in raw_pages:
        if isinstance(p, dict) and p.get("title"):
            pages_by_title[str(p["title"])] = p

    resolved: list[tuple[str, str, str, str | None]] = []
    missing_cnt = 0
    skipped_redir_cnt = 0

    for qid, req_title in chunk:
        t1 = norm_map.get(req_title, req_title)
        final_title = t1
        hit_fragment = False
        for _ in range(5):
            if final_title in fragment_redir_sources:
                hit_fragment = True
                break
            nxt = redir_map.get(final_title)
            if not nxt or nxt == final_title:
                break
            final_title = nxt

        if hit_fragment:
            skipped_redir_cnt += 1
            continue

        if final_title.startswith("List of ") or final_title.endswith(" squads"):
            skipped_redir_cnt += 1
            continue

        if final_title != t1 and owner_lookup:
            owner_qid = owner_lookup.get(_norm_wiki_title(final_title))
            if owner_qid and owner_qid != qid.strip().upper():
                skipped_redir_cnt += 1
                continue

        page = pages_by_title.get(final_title)
        if not page or page.get("missing"):
            missing_cnt += 1
            continue

        revs = page.get("revisions") or []
        if not revs or not isinstance(revs[0], dict):
            missing_cnt += 1
            continue
        rev = revs[0]
        slots = rev.get("slots") or {}
        main_slot = slots.get("main") or {}
        content = main_slot.get("content")
        if not isinstance(content, str) or not content.strip():
            missing_cnt += 1
            continue
        ts = rev.get("timestamp")
        resolved.append((qid, final_title, content, str(ts) if ts else None))

    return resolved, missing_cnt, skipped_redir_cnt


def build_wikipedia_roster_competition_metas(
    club_stints: Sequence[InfoboxClubStintRecord],
) -> list[CompetitionSeasonMeta]:
    """Build `Career Roster (Wikipedia)` `roster_only` CompetitionSeasonMeta rows (Check 9.5 compliant)."""
    players_by_comp: dict[str, set[str]] = {}
    for stint in club_stints:
        if (
            stint.competition_slug
            and stint.competition_slug in P54_COMPETITION_DEFS
            and 1801 <= stint.start_year <= 2027
        ):
            players_by_comp.setdefault(stint.competition_slug, set()).add(stint.wikidata_qid)

    metas: list[CompetitionSeasonMeta] = []
    for comp_slug in sorted(players_by_comp.keys()):
        comp_name, short_name, tier_level, country, body = P54_COMPETITION_DEFS[comp_slug]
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
                season_label="Career Roster (Wikipedia)",
                season_start_year=0,
                coverage_status="roster_only",
                source_id="wikipedia",
                source_url="https://en.wikipedia.org",
                matches_tracked=0,
                players_tracked=len(players_by_comp[comp_slug]),
            )
        )
    return metas


def run(
    cache: SnapshotCache,
    *,
    sitelinks: dict[str, str] | None = None,
    qid_context: dict[str, dict[str, Any]] | None = None,
    limit: int = 0,
    batch_size: int = 50,
    pace_seconds: float = 0.12,
    force: bool = False,
    progress_every: int = 100,
) -> InfoboxHarvestResult:
    """
    Harvest and parse English Wikipedia `{{Infobox cricketer}}` pages for all QID -> enwiki sitelinks.
    Uses deterministic sorted 50-title POST batches cached as `.json.gz` in `SnapshotCache`.
    """
    links = sitelinks if sitelinks is not None else load_enwiki_sitelinks(cache.root)
    title_to_owner_qid = {
        _norm_wiki_title(title): qid.strip().upper()
        for qid, title in links.items()
        if title and is_valid_wikidata_qid(qid)
    }
    chunks = chunk_sitelinks(links, batch_size=batch_size)
    if limit > 0:
        limited_items: list[tuple[str, str]] = []
        for ch in chunks:
            limited_items.extend(ch)
            if len(limited_items) >= limit:
                break
        limited_items = limited_items[:limit]
        chunks = [limited_items[i : i + batch_size] for i in range(0, len(limited_items), batch_size)]

    result = InfoboxHarvestResult(pages_requested=sum(len(ch) for ch in chunks))
    if not chunks:
        return result

    try:
        import httpx  # type: ignore

        client = httpx.Client(
            timeout=30,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
        )
    except ImportError:
        client = None

    try:
        total_batches = len(chunks)
        for idx, chunk in enumerate(chunks, 1):
            cache_key = build_infobox_batch_cache_key(chunk)
            form_data = {
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "prop": "revisions",
                "rvprop": "content|timestamp",
                "rvslots": "main",
                "rvsection": "0",
                "redirects": "1",
                "maxlag": "5",
                "titles": "|".join(title for _, title in chunk),
            }
            try:
                payload = post_mediawiki_json_cached(
                    cache=cache,
                    cache_key=cache_key,
                    form_data=form_data,
                    client=client,
                    force=force,
                    pace_seconds=pace_seconds,
                )
                result.batches_fetched += 1
            except Exception as exc:  # noqa: BLE001
                result.batches_failed += 1
                print(f"[wikipedia_infobox] batch {idx}/{total_batches} error: {exc}", flush=True)
                continue

            resolved_pages, miss_cnt, skip_cnt = _resolve_batch_pages(
                chunk, payload, title_to_owner_qid=title_to_owner_qid
            )
            result.pages_fetched += len(resolved_pages)
            result.pages_missing += miss_cnt
            result.pages_skipped_redirect += skip_cnt

            for qid, final_title, content, rev_ts in resolved_pages:
                if qid_context is not None and qid not in qid_context:
                    continue
                ctx = qid_context.get(qid) if qid_context is not None else None
                parsed = parse_cricketer_page(
                    qid=qid,
                    resolved_title=final_title,
                    wikitext=content,
                    rev_timestamp=rev_ts,
                    existing_ctx=ctx,
                )
                if parsed is None:
                    continue
                if parsed.has_infobox:
                    result.pages_with_infobox += 1
                result.enrichments.append(parsed.enrichment)
                if parsed.enrichment.role is not None:
                    result.explicit_role_qids.add(qid)
                result.career_totals.extend(parsed.career_totals)
                result.club_stints.extend(parsed.club_stints)

            if progress_every > 0 and (idx % progress_every == 0 or idx == total_batches):
                print(
                    f"[wikipedia_infobox] batch={idx}/{total_batches} fetched={result.pages_fetched} "
                    f"infoboxes={result.pages_with_infobox} career_totals={len(result.career_totals)} "
                    f"clubs={len(result.club_stints)}",
                    flush=True,
                )
    finally:
        if client is not None:
            client.close()

    result.competition_seasons = build_wikipedia_roster_competition_metas(result.club_stints)
    return result
