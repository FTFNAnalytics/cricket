"""
Deterministic English Wikipedia Official International Cap List harvester & multi-era wikitable parser.

Discovers canonical national cap list pages across all 111 ICC nations (12 Full Members + 98 Associates +
Barbados) x 6 format/gender templates via batched MediaWiki API queries, parses official Test/ODI/T20I
cap numbers (Men's & Women's), resolves player links strictly via deterministic Wikidata QIDs
(local sitelinks + cached pageprops with disambiguation rejection; ZERO fuzzy name matching),
and enforces strict 1-to-1 `(honor_type, nation, gender, cap_number)` uniqueness.

License: CC-BY-SA 4.0 (attributed in `sources.id = 'wikipedia'`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import re
from typing import Any, Literal, Sequence
import urllib.parse

from ..cache import SnapshotCache
from ..http import MEDIAWIKI_API_URL, USER_AGENT, post_mediawiki_json_cached
from ..models import Gender, InternationalCapRecord
from ..normalize import (
    CANONICAL_CAP_NATION_ALIASES,
    TEAM_CODE_TO_NATION,
    is_valid_wikidata_qid,
)
from .wikidata_bulk import load_enwiki_sitelinks

CapHonorType = Literal["test_cap", "odi_cap", "t20i_cap"]

CAP_PAGE_TITLE_RE = re.compile(
    r"^List of (?P<nation>.+?)(?: (?P<women>women))? (?P<fmt>Test|ODI|Twenty20 International) cricketers$"
)

_FORMAT_SPECS: tuple[tuple[str, Gender, CapHonorType], ...] = (
    ("Test", "men", "test_cap"),
    ("ODI", "men", "odi_cap"),
    ("Twenty20 International", "men", "t20i_cap"),
    ("women Test", "women", "test_cap"),
    ("women ODI", "women", "odi_cap"),
    ("women Twenty20 International", "women", "t20i_cap"),
)

_FMT_STR_TO_HONOR_TYPE: dict[str, CapHonorType] = {
    "Test": "test_cap",
    "ODI": "odi_cap",
    "Twenty20 International": "t20i_cap",
}

_EXCLUDED_SECTION_TOKENS: tuple[str, ...] = (
    "key",
    "shirt",
    "captain",
    "wicket-keeper",
    "wicketkeeper",
    "see also",
    "reference",
    "note",
    "external",
    "summary",
    "record",
    "century",
    "centuries",
    "five-wicket",
    "umpire",
    "coach",
)

_EXCLUDED_SECTION_RE = re.compile(
    r"\b(?:"
    r"key|shirts?|captains?|wicket-?keepers?|see also|references?|notes?|"
    r"external|summary|records?|centur(?:y|ies)|five-wicket|umpires?|coach(?:es)?"
    r")\b",
    re.IGNORECASE,
)

_CAP_HEADER_NAMES: frozenset[str] = frozenset({
    "cap",
    "no",
    "no.",
    "cap no",
    "cap no.",
    "number",
    "#",
})

_NAME_HEADER_NAMES: frozenset[str] = frozenset({
    "name",
    "player",
    "cricketer",
})

_YEAR_HEADER_EXACT: frozenset[str] = frozenset({
    "first",
    "debut",
    "career",
    "first test",
    "first odi",
    "first t20i",
    "first wt20i",
    "first match",
    "year",
    "years",
    "span",
})

_CELL_ATTR_RE = re.compile(
    r"^\s*(?:$|.*\b(?:scope|align|style|class|width|height|rowspan|colspan|data-sort-value|bgcolor|valign|id|title)\s*=)",
    re.IGNORECASE,
)

_IGNORED_LINK_NS: tuple[str, ...] = (
    "file:",
    "image:",
    "category:",
    "wikipedia:",
    "template:",
    "help:",
    "portal:",
    "special:",
    "draft:",
    "user:",
    "module:",
    ":category:",
)

_WRAPPER_NAME_TEMPLATES: frozenset[str] = frozenset({
    "nowrap",
    "nobr",
    "small",
    "big",
    "strong",
    "em",
    "span",
})

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_REF_BLOCK_RE = re.compile(r"<ref\b[^>]*>.*?</ref>", re.IGNORECASE | re.DOTALL)
_REF_SELF_RE = re.compile(r"<ref\b[^>]*/\s*>", re.IGNORECASE)
_HIDDEN_SPAN_RE = re.compile(
    r"<span\b[^>]*display\s*:\s*none[^>]*>.*?</span>",
    re.IGNORECASE | re.DOTALL,
)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WIKILINK_RE = re.compile(r"\[\[([^|\]]+?)(?:\|([^\]]*))?\]\]")
_HEADING_RE = re.compile(r"^(={2,6})\s*(.*?)\s*\1\s*$")
_CAP_NUM_RE = re.compile(r"^(\d{1,4})(?:\s*[*†‡^(\[]|\s*$)")
_DEBUT_YEAR_RE = re.compile(r"\b(1[89]\d{2}|20[0-2]\d)\b")

_DROP_CAP_TEMPLATES: frozenset[str] = frozenset({
    "hs", "efn", "efn-ua", "efn-lr", "sfn", "sfnm", "note", "notetag", "refn",
    "dagger", "double-dagger", "0", "00", "000", "0000", "cn", "r", "rp",
})


@dataclass(slots=True, frozen=True)
class CapListPageSpec:
    page_title: str
    canonical_nation: str
    gender: Gender
    honor_type: CapHonorType

    @property
    def source_url(self) -> str:
        return f"https://en.wikipedia.org/wiki/{urllib.parse.quote(self.page_title.replace(' ', '_'))}"


@dataclass(slots=True)
class ParsedCapRow:
    cap_number: int
    wiki_title: str
    debut_year: int | None
    spec: CapListPageSpec


@dataclass(slots=True)
class CapsHarvestResult:
    records: list[InternationalCapRecord] = field(default_factory=list)
    pages_discovered: int = 0
    pages_fetched: int = 0
    rows_parsed: int = 0
    rows_matched_db: int = 0
    local_sitelink_hits: int = 0
    api_pageprops_hits: int = 0
    disambiguation_rejected: int = 0
    gender_mismatch_skipped: int = 0
    duplicate_cap_skipped: int = 0
    unmatched_or_missing_qid: int = 0


# ---------------------------------------------------------------------------
# Normalization & Wikitext Helpers
# ---------------------------------------------------------------------------

def normalize_wiki_title(title: str | None) -> str:
    if not title:
        return ""
    t = html.unescape(title).strip().replace("_", " ").split("#", 1)[0].strip()
    t = re.sub(r"\s+", " ", t)
    if not t:
        return ""
    return t[0].upper() + t[1:]


def _split_top_level(text: str, sep: str) -> list[str]:
    """Split text on `sep` (length 1 or 2) strictly outside [[...]] and {{...}}."""
    parts: list[str] = []
    buf: list[str] = []
    brace_d = 0
    bracket_d = 0
    i = 0
    n = len(text)
    slen = len(sep)
    while i < n:
        if text[i : i + 2] == "{{":
            brace_d += 1
            buf.append("{{")
            i += 2
            continue
        if text[i : i + 2] == "}}":
            brace_d = max(0, brace_d - 1)
            buf.append("}}")
            i += 2
            continue
        if text[i : i + 2] == "[[":
            bracket_d += 1
            buf.append("[[")
            i += 2
            continue
        if text[i : i + 2] == "]]":
            bracket_d = max(0, bracket_d - 1)
            buf.append("]]")
            i += 2
            continue
        if brace_d == 0 and bracket_d == 0 and text[i : i + slen] == sep:
            parts.append("".join(buf))
            buf = []
            i += slen
            continue
        buf.append(text[i])
        i += 1
    parts.append("".join(buf))
    return parts


def _strip_cell_attrs(raw_cell: str) -> str:
    """
    Strip leading wikitable cell attributes (`scope="row" align=left|VALUE`) outside [[...]] and {{...}}.
    """
    brace_d = 0
    bracket_d = 0
    i = 0
    n = len(raw_cell)
    while i < n:
        if raw_cell[i : i + 2] == "{{":
            brace_d += 1
            i += 2
            continue
        if raw_cell[i : i + 2] == "}}":
            brace_d = max(0, brace_d - 1)
            i += 2
            continue
        if raw_cell[i : i + 2] == "[[":
            bracket_d += 1
            i += 2
            continue
        if raw_cell[i : i + 2] == "]]":
            bracket_d = max(0, bracket_d - 1)
            i += 2
            continue
        if raw_cell[i] == "|" and brace_d == 0 and bracket_d == 0:
            left = raw_cell[:i]
            if _CELL_ATTR_RE.match(left):
                return raw_cell[i + 1 :].strip()
            break
        i += 1
    return raw_cell.strip()


def _clean_header_label(cell: str) -> str:
    s = _HTML_COMMENT_RE.sub("", cell)
    s = _REF_BLOCK_RE.sub("", s)
    s = _REF_SELF_RE.sub("", s)
    s = _BR_RE.sub(" ", s)
    s = _WIKILINK_RE.sub(lambda m: (m.group(2) if m.group(2) is not None else m.group(1)), s)
    # Remove simple inline templates in headers (e.g. {{abbr|Mat|Matches}})
    s = re.sub(r"\{\{\s*abbr\s*\|([^|}]+)(?:\|[^}]*)?\}\}", r"\1", s, flags=re.IGNORECASE)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = _HTML_TAG_RE.sub(" ", s)
    s = s.replace("'''", "").replace("''", "")
    s = html.unescape(s).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def _unwrap_cap_templates(text: str) -> str:
    """Unwrap {{nts|N}} and {{sort|K|N}} and strip hidden/footnote templates using balanced braces."""
    s = text
    for _ in range(5):
        if "{{" not in s:
            break
        out: list[str] = []
        pos = 0
        n = len(s)
        changed = False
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
            parts = _split_top_level(inner, "|")
            tname = re.sub(r"[\s_]+", " ", parts[0].strip()).lower()
            if tname.startswith("template:"):
                tname = tname[9:].strip()
            changed = True
            if tname == "nts" and len(parts) >= 2:
                out.append(parts[1].strip())
            elif tname == "sort" and len(parts) >= 3:
                out.append(parts[2].strip())
            elif tname in {"nowrap", "nobr", "small"} and len(parts) >= 2:
                out.append(parts[1].strip())
            elif tname in _DROP_CAP_TEMPLATES or re.fullmatch(r"0+", tname):
                pass
            else:
                pass
            pos = end
        s = "".join(out)
        if not changed:
            break
    return s


def parse_cap_number(cell: str | None) -> int | None:
    """
    Parse official integer cap number from a wikitable cell.
    Handles plain ints, bold `'''1'''`, `{{nts|1}}`, hidden `<span style="display: none">0</span>1`,
    `{{sort|key|1}}`, `{{0}}1`, `{{hs|...}}1`, and trailing refs/footnotes (`*`, `†`, `‡`).
    """
    if not cell:
        return None
    s = _HTML_COMMENT_RE.sub("", cell)
    s = _REF_BLOCK_RE.sub("", s)
    s = _REF_SELF_RE.sub("", s)
    s = _HIDDEN_SPAN_RE.sub("", s)
    s = _unwrap_cap_templates(s)
    s = _HTML_TAG_RE.sub("", s)
    s = s.replace("'''", "").replace("''", "")
    s = html.unescape(s).replace("\u00a0", " ").strip()
    m = _CAP_NUM_RE.match(s)
    if not m:
        return None
    val = int(m.group(1))
    return val if val > 0 else None


def _is_ignored_wiki_target(title: str | None) -> bool:
    if not title:
        return True
    low = title.strip().lstrip(":").lower()
    return any(low.startswith(ns.lstrip(":")) for ns in _IGNORED_LINK_NS)


def _extract_sortname_title(inner: str) -> str | None:
    """
    Parse MediaWiki `{{sortname|...}}` template into canonical enwiki target title.
    Handles:
      - `{{sortname|First|Last}}` -> `First Last`
      - `{{sortname|First|Last|Target}}` -> `Target`
      - `{{sortname|First|Last|dab=cricketer}}` -> `First Last (cricketer)`
      - `{{sortname||Afsar Zazai}}` -> `Afsar Zazai`
      - `{{sortname|First|Last|link=Target}}` -> `Target`
      - `{{sortname|Anushka|Sharma|nolink=1}}` -> None (unlinked; NEVER fabricate!)
      - Rejects non-article namespaces (`File:`, `Category:`, `Template:`, etc.).
    """
    parts = _split_top_level(inner, "|")[1:]
    pos_args: list[str] = []
    named: dict[str, str] = {}
    for p in parts:
        # Check for top-level `=` outside [[...]] and {{...}}
        eq_idx = -1
        bd = 0
        kd = 0
        for idx_c, ch in enumerate(p):
            if p[idx_c : idx_c + 2] == "{{":
                bd += 1
            elif p[idx_c : idx_c + 2] == "}}":
                bd = max(0, bd - 1)
            elif p[idx_c : idx_c + 2] == "[[":
                kd += 1
            elif p[idx_c : idx_c + 2] == "]]":
                kd = max(0, kd - 1)
            elif ch == "=" and bd == 0 and kd == 0:
                eq_idx = idx_c
                break
        if eq_idx != -1:
            k = p[:eq_idx].strip().lower()
            v = p[eq_idx + 1 :].strip()
            named[k] = v
        else:
            pos_args.append(p.strip())

    nolink_val = named.get("nolink", "").strip().lower()
    if nolink_val in {"1", "yes", "true", "y"}:
        return None

    explicit_link = named.get("link", "").strip()
    if explicit_link:
        if _is_ignored_wiki_target(explicit_link):
            return None
        norm = normalize_wiki_title(explicit_link)
        return None if _is_ignored_wiki_target(norm) else norm

    if len(pos_args) >= 3 and pos_args[2]:
        if _is_ignored_wiki_target(pos_args[2]):
            return None
        norm = normalize_wiki_title(pos_args[2])
        return None if _is_ignored_wiki_target(norm) else norm

    first = pos_args[0] if len(pos_args) >= 1 else ""
    last = pos_args[1] if len(pos_args) >= 2 else ""
    full = " ".join(tok for tok in (first, last) if tok).strip()
    if not full:
        return None

    dab = named.get("dab", "").strip()
    candidate = f"{full} ({dab})" if dab else full
    if _is_ignored_wiki_target(candidate):
        return None
    norm = normalize_wiki_title(candidate)
    return None if _is_ignored_wiki_target(norm) else norm


def _scan_sortname_in_text(s: str, depth: int = 0) -> tuple[bool, str | None]:
    """
    Scan `s` for `{{sortname|...}}`, recursively unwrapping formatting wrapper templates
    like `{{nowrap|{{sortname|...}}}}`, `{{small|...}}`, `{{span|...}}`.
    Returns `(found_sortname, extracted_title)` so `nolink=1` cleanly blocks wikilink fallback.
    """
    if depth > 5 or "{{" not in s:
        return False, None
    pos = 0
    n = len(s)
    while pos < n:
        start = s.find("{{", pos)
        if start == -1:
            break
        bd = 0
        i = start
        end = -1
        while i < n:
            if s[i : i + 2] == "{{":
                bd += 1
                i += 2
            elif s[i : i + 2] == "}}":
                bd -= 1
                i += 2
                if bd == 0:
                    end = i
                    break
            else:
                i += 1
        if end == -1:
            break
        inner = s[start + 2 : end - 2]
        parts = _split_top_level(inner, "|")
        tname = re.sub(r"[\s_]+", " ", parts[0].strip()).lower()
        if tname.startswith("template:"):
            tname = tname[9:].strip()
        if tname == "sortname":
            return True, _extract_sortname_title(inner)
        if tname in _WRAPPER_NAME_TEMPLATES:
            for part in parts[1:]:
                if "{{" in part:
                    found, title = _scan_sortname_in_text(part, depth + 1)
                    if found:
                        return True, title
        pos = end
    return False, None


def extract_player_wiki_title(cell: str | None) -> str | None:
    """
    Deterministically extract the target English Wikipedia article title from a cap-table Name cell.
    Returns None for unlinked players (`nolink=1` or plain text without wikilink).
    """
    if not cell:
        return None
    s = _HTML_COMMENT_RE.sub("", cell)
    s = _REF_BLOCK_RE.sub("", s)
    s = _REF_SELF_RE.sub("", s)

    # 1. Check for {{sortname|...}} first (including inside {{nowrap|...}} / {{small|...}} wrappers)
    found_sn, sn_title = _scan_sortname_in_text(s)
    if found_sn:
        return sn_title

    # 2. Check standard wikilinks [[Target|Display]] / [[Target]] (skipping File/Image/Category etc.)
    for m in _WIKILINK_RE.finditer(s):
        raw_target = m.group(1).strip()
        if _is_ignored_wiki_target(raw_target):
            continue
        norm = normalize_wiki_title(raw_target)
        if norm and not _is_ignored_wiki_target(norm):
            return norm

    return None


def extract_debut_year(cell: str | None) -> int | None:
    if not cell:
        return None
    s = _HTML_COMMENT_RE.sub("", cell)
    s = _REF_BLOCK_RE.sub("", s)
    s = _REF_SELF_RE.sub("", s)
    s = html.unescape(s)
    m = _DEBUT_YEAR_RE.search(s)
    if not m:
        return None
    yr = int(m.group(1))
    return yr if 1877 <= yr <= 2027 else None


# ---------------------------------------------------------------------------
# Multi-Era Wikitable Scanner & Parser (2-Layer Decoy Exclusion)
# ---------------------------------------------------------------------------

def _is_excluded_heading_or_caption(text: str) -> bool:
    low = _clean_header_label(text)
    if not low:
        return False
    return bool(_EXCLUDED_SECTION_RE.search(low))


def _extract_wikitables_with_headings(wikitext: str) -> list[tuple[str, str, str]]:
    """
    Scan wikitext linearly, maintaining a `(level, heading)` stack across nested headings
    (`== ... ==`, `=== ... ===`, etc.) so subheadings under an excluded parent section
    (e.g. `== Captains ==` -> `=== 1971–2000 ===`) inherit the parent exclusion.
    Returns list of `(active_heading_path, caption, table_body)`.
    """
    cleaned = _HTML_COMMENT_RE.sub("", wikitext)
    lines = cleaned.splitlines()
    heading_stack: list[tuple[int, str]] = []
    tables: list[tuple[str, str, str]] = []

    in_table = False
    table_depth = 0
    table_lines: list[str] = []
    caption = ""

    for line in lines:
        stripped = line.strip()
        if not in_table:
            hm = _HEADING_RE.match(stripped)
            if hm:
                level = len(hm.group(1))
                htext = hm.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, htext))
                continue
            if stripped.startswith("{|"):
                in_table = True
                table_depth = 1
                table_lines = []
                caption = ""
                continue
        else:
            if stripped.startswith("{|"):
                table_depth += 1
                table_lines.append(line)
                continue
            if stripped.startswith("|}"):
                table_depth -= 1
                if table_depth <= 0:
                    active_heading = " / ".join(h for _, h in heading_stack)
                    tables.append((active_heading, caption, "\n".join(table_lines)))
                    in_table = False
                    table_depth = 0
                    table_lines = []
                    caption = ""
                    continue
                table_lines.append(line)
                continue
            if table_depth == 1 and stripped.startswith("|+"):
                cap_txt = stripped[2:].strip()
                caption = _strip_cell_attrs(cap_txt)
                continue
            table_lines.append(line)

    return tables


def _tokenize_wikitable_rows(table_body: str) -> list[list[tuple[bool, str]]]:
    """
    Tokenize wikitable body into rows of `(is_header_cell, cell_content)` tuples.
    Handles:
      - Row separators `|-`
      - Double-pipe line starts `||1||...` (strips 2 chars, NOT 1!)
      - Mixed `|` and `! scope="row" |` cells in the same data row
      - Inline `||` and `!!` cell separators outside [[...]] and {{...}}
      - Multi-line cell continuations
    """
    rows: list[list[tuple[bool, str]]] = []
    current_row: list[tuple[bool, str]] = []

    def _flush_row() -> None:
        nonlocal current_row
        if current_row:
            rows.append(current_row)
            current_row = []

    for raw_line in table_body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("|-"):
            _flush_row()
            continue
        if line.startswith("|+"):
            continue

        if line.startswith("!"):
            rest = line[2:] if line.startswith("!!") else line[1:]
            # Header lines can use !! or || as inline cell separators
            chunks: list[str] = []
            for p1 in _split_top_level(rest, "!!"):
                chunks.extend(_split_top_level(p1, "||"))
            for ch in chunks:
                current_row.append((True, _strip_cell_attrs(ch)))
        elif line.startswith("|"):
            # CRITICAL: strip leading `||` (2 chars) so `||1||Name||...` has NO phantom empty col 0!
            rest = line[2:] if line.startswith("||") else line[1:]
            for ch in _split_top_level(rest, "||"):
                current_row.append((False, _strip_cell_attrs(ch)))
        else:
            # Multi-line cell continuation
            if current_row:
                is_hdr, prev = current_row[-1]
                current_row[-1] = (is_hdr, f"{prev} {line}".strip())

    _flush_row()
    return rows


def _detect_header_columns(
    rows: Sequence[list[tuple[bool, str]]],
) -> tuple[int, int, int | None, int] | None:
    """
    Inspect up to the first 4 consecutive header rows (>=50% `!` cells) to find
    `(cap_col, name_col, year_col, data_start_row_idx)`.
    Returns None if the table lacks BOTH a Cap column and a Name column.
    """
    header_rows: list[list[tuple[bool, str]]] = []
    for row in rows[:4]:
        hdr_cnt = sum(1 for is_h, _ in row if is_h)
        if row and hdr_cnt >= max(1, (len(row) + 1) // 2):
            header_rows.append(row)
        else:
            break

    if not header_rows:
        return None

    cap_col: int | None = None
    name_col: int | None = None
    year_col: int | None = None

    for hrow in header_rows:
        c_idx: int | None = None
        n_idx: int | None = None
        y_idx: int | None = None
        for idx, (_, raw_text) in enumerate(hrow):
            lbl = _clean_header_label(raw_text)
            if c_idx is None and lbl in _CAP_HEADER_NAMES:
                c_idx = idx
            elif n_idx is None and lbl in _NAME_HEADER_NAMES:
                n_idx = idx
            elif y_idx is None and (lbl in _YEAR_HEADER_EXACT or lbl.startswith("first ")):
                y_idx = idx
        if c_idx is not None and n_idx is not None:
            cap_col = c_idx
            name_col = n_idx
            year_col = y_idx
            break

    if cap_col is None or name_col is None:
        return None
    return cap_col, name_col, year_col, len(header_rows)


def parse_cap_list_wikitext(wikitext: str, spec: CapListPageSpec) -> list[ParsedCapRow]:
    """
    Parse all valid cap tables in a Wikipedia cap list page into `ParsedCapRow` objects.
    Applies 2-layer decoy exclusion (section heading/caption blocklist + Cap+Name header validation)
    and supports multi-era tables + dynamic header column indexing.
    """
    parsed: list[ParsedCapRow] = []
    tables = _extract_wikitables_with_headings(wikitext)

    for heading, caption, body in tables:
        if _is_excluded_heading_or_caption(heading) or _is_excluded_heading_or_caption(caption):
            continue
        rows = _tokenize_wikitable_rows(body)
        if not rows:
            continue
        detected = _detect_header_columns(rows)
        if detected is None:
            continue
        cap_col, name_col, year_col, data_start = detected

        for row in rows[data_start:]:
            if not row:
                continue
            # Skip repeated mid-table column headers where ALL cells are `!`
            if all(is_h for is_h, _ in row):
                continue
            if cap_col >= len(row) or name_col >= len(row):
                continue
            cap_num = parse_cap_number(row[cap_col][1])
            if cap_num is None:
                continue
            wiki_title = extract_player_wiki_title(row[name_col][1])
            if not wiki_title:
                continue
            debut_yr = extract_debut_year(row[year_col][1]) if (year_col is not None and year_col < len(row)) else None
            parsed.append(
                ParsedCapRow(
                    cap_number=cap_num,
                    wiki_title=wiki_title,
                    debut_year=debut_yr,
                    spec=spec,
                )
            )

    return parsed


# ---------------------------------------------------------------------------
# Deterministic Discovery, Wikitext Batch Fetch & QID Resolution
# ---------------------------------------------------------------------------

def build_candidate_cap_titles(nations: Sequence[str] | None = None) -> list[str]:
    """Build deterministic sorted candidate Wikipedia cap-list titles across all 111 ICC nations x 6 formats."""
    if nations:
        target_nations = sorted({CANONICAL_CAP_NATION_ALIASES.get(n.strip(), n.strip()) for n in nations if n and n.strip()})
    else:
        target_nations = sorted(set(TEAM_CODE_TO_NATION.values()))

    titles: list[str] = []
    for nation in target_nations:
        for fmt_label, _, _ in _FORMAT_SPECS:
            titles.append(f"List of {nation} {fmt_label} cricketers")
    return titles


def discover_cap_list_pages(
    cache: SnapshotCache,
    *,
    client: Any | None = None,
    nations: Sequence[str] | None = None,
    force: bool = False,
    pace_seconds: float = 0.12,
) -> list[CapListPageSpec]:
    """
    Deterministically discover all existing canonical national cap list pages via batched
    MediaWiki `action=query&redirects=1` calls (50 titles/req, `.json.gz` cached).
    """
    candidates = build_candidate_cap_titles(nations)
    valid_nations = set(TEAM_CODE_TO_NATION.values())
    discovered: dict[str, CapListPageSpec] = {}

    for i in range(0, len(candidates), 50):
        batch = candidates[i : i + 50]
        joined = "|".join(batch)
        cache_key = f"{MEDIAWIKI_API_URL}?m4_caps_discover_v1&redirects=1&titles={joined}"
        payload = post_mediawiki_json_cached(
            cache=cache,
            cache_key=cache_key,
            form_data={
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "redirects": "1",
                "maxlag": "5",
                "titles": joined,
            },
            client=client,
            force=force,
            pace_seconds=pace_seconds,
        )
        pages = (payload.get("query") or {}).get("pages") or []
        if isinstance(pages, dict):
            pages = list(pages.values())
        for page in pages:
            if not isinstance(page, dict) or page.get("missing"):
                continue
            title = str(page.get("title") or "").strip()
            m = CAP_PAGE_TITLE_RE.match(title)
            if not m:
                continue
            raw_nation = m.group("nation").strip()
            canon_nation = CANONICAL_CAP_NATION_ALIASES.get(raw_nation, raw_nation)
            if canon_nation not in valid_nations:
                continue
            gender: Gender = "women" if m.group("women") else "men"
            honor_type = _FMT_STR_TO_HONOR_TYPE[m.group("fmt")]
            discovered[title] = CapListPageSpec(
                page_title=title,
                canonical_nation=canon_nation,
                gender=gender,
                honor_type=honor_type,
            )

    return [discovered[k] for k in sorted(discovered.keys())]


def fetch_cap_list_wikitexts(
    specs: Sequence[CapListPageSpec],
    cache: SnapshotCache,
    *,
    client: Any | None = None,
    batch_size: int = 10,
    force: bool = False,
    pace_seconds: float = 0.12,
) -> dict[str, str]:
    """Batch-fetch full wikitext for discovered cap list pages (10 titles/req, `.json.gz` cached, handles `continue`)."""
    ordered_titles = sorted({s.page_title for s in specs})
    wikitexts: dict[str, str] = {}

    for i in range(0, len(ordered_titles), batch_size):
        batch = ordered_titles[i : i + batch_size]
        joined = "|".join(batch)
        cont_params: dict[str, str] = {}
        page_idx = 0
        while True:
            cont_suffix = (
                "&" + urllib.parse.urlencode(sorted(cont_params.items()))
                if cont_params
                else ""
            )
            cache_key = f"{MEDIAWIKI_API_URL}?m4_caps_wikitext_v1&titles={joined}{cont_suffix}"
            form_data = {
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "redirects": "1",
                "maxlag": "5",
                "titles": joined,
                **cont_params,
            }
            payload = post_mediawiki_json_cached(
                cache=cache,
                cache_key=cache_key,
                form_data=form_data,
                client=client,
                force=force,
                pace_seconds=pace_seconds,
            )
            pages = (payload.get("query") or {}).get("pages") or []
            if isinstance(pages, dict):
                pages = list(pages.values())
            for p in pages:
                if not isinstance(p, dict) or p.get("missing"):
                    continue
                ptitle = str(p.get("title") or "").strip()
                revs = p.get("revisions") or []
                if not ptitle or not revs:
                    continue
                content = ((revs[0].get("slots") or {}).get("main") or {}).get("content")
                if isinstance(content, str) and content.strip():
                    wikitexts[ptitle] = content

            cont = payload.get("continue")
            if isinstance(cont, dict) and cont and page_idx < 10:
                cont_params = {str(k): str(v) for k, v in cont.items()}
                page_idx += 1
            else:
                break

    return wikitexts


def resolve_titles_to_qids(
    titles: Sequence[str],
    cache: SnapshotCache,
    *,
    local_sitelinks: dict[str, str] | None = None,
    client: Any | None = None,
    force: bool = False,
    pace_seconds: float = 0.12,
) -> tuple[dict[str, str], set[str], int, int]:
    """
    Deterministically resolve normalized enwiki titles -> Wikidata QIDs.
      1. Local `.raw_cache/wikidata_enwiki_sitelinks.json` (zero network).
      2. Batched MediaWiki `redirects=1&prop=pageprops&ppprop=wikibase_item|disambiguation` (50/req, cached).
         Explicitly rejects ANY page where `"disambiguation" in pageprops`!
    Returns `(title_to_qid, disambig_titles, local_hits, api_hits)`.
    """
    sl = local_sitelinks if local_sitelinks is not None else load_enwiki_sitelinks(cache.root)
    local_title_to_qid: dict[str, str] = {}
    for qid, t in sl.items():
        norm_t = normalize_wiki_title(t)
        if norm_t and is_valid_wikidata_qid(qid):
            local_title_to_qid[norm_t] = qid.strip().upper()

    unique_titles = sorted({normalize_wiki_title(t) for t in titles if normalize_wiki_title(t)})
    resolved: dict[str, str] = {}
    disambig_titles: set[str] = set()
    remaining: list[str] = []
    local_hits = 0
    api_hits = 0

    for t in unique_titles:
        qid = local_title_to_qid.get(t)
        if qid:
            resolved[t] = qid
            local_hits += 1
        else:
            remaining.append(t)

    for i in range(0, len(remaining), 50):
        batch = remaining[i : i + 50]
        joined = "|".join(batch)
        cache_key = (
            f"{MEDIAWIKI_API_URL}?m4_caps_pageprops_v1&redirects=1"
            f"&ppprop=wikibase_item|disambiguation&titles={joined}"
        )
        payload = post_mediawiki_json_cached(
            cache=cache,
            cache_key=cache_key,
            form_data={
                "action": "query",
                "format": "json",
                "formatversion": "2",
                "redirects": "1",
                "prop": "pageprops",
                "ppprop": "wikibase_item|disambiguation",
                "maxlag": "5",
                "titles": joined,
            },
            client=client,
            force=force,
            pace_seconds=pace_seconds,
        )
        q = payload.get("query") or {}
        norm_map = {n["from"]: n["to"] for n in (q.get("normalized") or []) if "from" in n and "to" in n}
        redir_map: dict[str, str] = {}
        fragment_redirs: set[str] = set()
        for r in q.get("redirects") or []:
            if "from" in r and "to" in r:
                if r.get("tofragment"):
                    fragment_redirs.add(str(r["from"]))
                else:
                    redir_map[str(r["from"])] = str(r["to"])
        pages_raw = q.get("pages") or []
        if isinstance(pages_raw, dict):
            pages_raw = list(pages_raw.values())
        pages_by_title = {str(p["title"]): p for p in pages_raw if isinstance(p, dict) and p.get("title")}

        for req_t in batch:
            t1 = norm_map.get(req_t, req_t)
            final_t = t1
            hit_fragment = False
            for _ in range(5):
                if final_t in fragment_redirs:
                    hit_fragment = True
                    break
                nxt = redir_map.get(final_t)
                if not nxt or nxt == final_t:
                    break
                final_t = nxt
            if hit_fragment:
                continue
            page = pages_by_title.get(final_t)
            if not page or page.get("missing"):
                continue
            pprops = page.get("pageprops") or {}
            if not isinstance(pprops, dict):
                continue
            if "disambiguation" in pprops:
                disambig_titles.add(req_t)
                continue
            qid = str(pprops.get("wikibase_item") or "").strip().upper()
            if is_valid_wikidata_qid(qid):
                resolved[req_t] = qid
                api_hits += 1

    return resolved, disambig_titles, local_hits, api_hits


def build_validated_cap_records(
    parsed_rows: Sequence[ParsedCapRow],
    title_to_qid: dict[str, str],
    disambig_titles: set[str],
    qid_to_gender: dict[str, str] | None,
) -> tuple[list[InternationalCapRecord], dict[str, int]]:
    """
    Apply strict deterministic QID join, disambiguation rejection, gender consistency guard,
    and 1-to-1 `(honor_type, canonical_nation, gender, cap_number)` collision guard
    (dropping live Wikipedia duplicate-cap typos such as Bermuda ODI #37).
    """
    telemetry = {
        "rows_matched_db": 0,
        "disambiguation_rejected": 0,
        "gender_mismatch_skipped": 0,
        "duplicate_cap_skipped": 0,
        "unmatched_or_missing_qid": 0,
    }

    # Pass 1: Detect raw cap-number collisions within each list (e.g. two distinct titles claiming #37)
    titles_by_cap: dict[tuple[str, str, str, int], set[str]] = {}
    for row in parsed_rows:
        cap_key = (row.spec.honor_type, row.spec.canonical_nation, row.spec.gender, row.cap_number)
        titles_by_cap.setdefault(cap_key, set()).add(row.wiki_title)

    colliding_raw_caps = {k for k, tset in titles_by_cap.items() if len(tset) > 1}

    # Pass 2: Resolve QIDs + check disambiguation, DB existence, and gender consistency
    candidates: list[InternationalCapRecord] = []
    for row in parsed_rows:
        cap_key = (row.spec.honor_type, row.spec.canonical_nation, row.spec.gender, row.cap_number)
        if cap_key in colliding_raw_caps:
            telemetry["duplicate_cap_skipped"] += 1
            continue
        if row.wiki_title in disambig_titles:
            telemetry["disambiguation_rejected"] += 1
            continue
        qid = title_to_qid.get(row.wiki_title)
        if not qid:
            telemetry["unmatched_or_missing_qid"] += 1
            continue
        if qid_to_gender is not None:
            db_gender = qid_to_gender.get(qid)
            if db_gender is None:
                telemetry["unmatched_or_missing_qid"] += 1
                continue
            if db_gender != row.spec.gender:
                telemetry["gender_mismatch_skipped"] += 1
                continue

        candidates.append(
            InternationalCapRecord(
                wikidata_qid=qid,
                honor_type=row.spec.honor_type,
                team_or_nation=row.spec.canonical_nation,
                gender=row.spec.gender,
                cap_number=row.cap_number,
                debut_year=row.debut_year,
                source_id="wikipedia",
                source_url=row.spec.source_url,
            )
        )

    # Pass 3: Enforce 1-to-1 uniqueness on (honor_type, team_or_nation, gender, cap_number) across distinct QIDs
    qids_by_cap: dict[tuple[str, str, str, int], set[str]] = {}
    for rec in candidates:
        ck = (rec.honor_type, rec.team_or_nation, rec.gender, rec.cap_number)
        qids_by_cap.setdefault(ck, set()).add(rec.wikidata_qid)
    colliding_qid_caps = {k for k, qset in qids_by_cap.items() if len(qset) > 1}

    # Pass 4: Deduplicate per (wikidata_qid, honor_type, team_or_nation, gender) keeping smallest cap_number
    by_person_cap: dict[tuple[str, str, str, str], InternationalCapRecord] = {}
    for rec in candidates:
        ck = (rec.honor_type, rec.team_or_nation, rec.gender, rec.cap_number)
        if ck in colliding_qid_caps:
            telemetry["duplicate_cap_skipped"] += 1
            continue
        pk = (rec.wikidata_qid, rec.honor_type, rec.team_or_nation, rec.gender)
        existing = by_person_cap.get(pk)
        if existing is None or rec.cap_number < existing.cap_number:
            by_person_cap[pk] = rec

    final_records = sorted(
        by_person_cap.values(),
        key=lambda r: (r.team_or_nation, r.gender, r.honor_type, r.cap_number, r.wikidata_qid),
    )
    telemetry["rows_matched_db"] = len(final_records)
    return final_records, telemetry


def run(
    cache: SnapshotCache,
    *,
    qid_to_gender: dict[str, str] | None = None,
    nations: Sequence[str] | None = None,
    limit: int = 0,
    batch_size: int = 10,
    pace_seconds: float = 0.12,
    force: bool = False,
) -> CapsHarvestResult:
    """
    End-to-end deterministic Wikipedia Official Cap Lists harvest:
      1. Discover canonical cap list pages over all 111 ICC nations x 6 formats.
      2. Batch-fetch wikitexts (10/req, `.json.gz` cached).
      3. Parse multi-era wikitables with 2-layer decoy exclusion.
      4. Resolve titles -> QIDs via local sitelinks + cached pageprops (blocking disambiguations).
      5. Validate QID membership, gender consistency, and 1-to-1 cap uniqueness.
    """
    res = CapsHarvestResult()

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
        specs = discover_cap_list_pages(
            cache=cache,
            client=client,
            nations=nations,
            force=force,
            pace_seconds=pace_seconds,
        )
        if limit > 0:
            specs = specs[:limit]
        res.pages_discovered = len(specs)
        if not specs:
            return res

        wikitexts = fetch_cap_list_wikitexts(
            specs=specs,
            cache=cache,
            client=client,
            batch_size=batch_size,
            force=force,
            pace_seconds=pace_seconds,
        )
        res.pages_fetched = len(wikitexts)

        all_parsed: list[ParsedCapRow] = []
        for spec in specs:
            wt = wikitexts.get(spec.page_title)
            if not wt:
                continue
            rows = parse_cap_list_wikitext(wt, spec)
            all_parsed.extend(rows)

        res.rows_parsed = len(all_parsed)
        if not all_parsed:
            return res

        title_to_qid, disambig_titles, local_hits, api_hits = resolve_titles_to_qids(
            titles=[r.wiki_title for r in all_parsed],
            cache=cache,
            client=client,
            force=force,
            pace_seconds=pace_seconds,
        )
        res.local_sitelink_hits = local_hits
        res.api_pageprops_hits = api_hits

        records, telemetry = build_validated_cap_records(
            parsed_rows=all_parsed,
            title_to_qid=title_to_qid,
            disambig_titles=disambig_titles,
            qid_to_gender=qid_to_gender,
        )
        res.records = records
        res.rows_matched_db = telemetry["rows_matched_db"]
        res.disambiguation_rejected = telemetry["disambiguation_rejected"]
        res.gender_mismatch_skipped = telemetry["gender_mismatch_skipped"]
        res.duplicate_cap_skipped = telemetry["duplicate_cap_skipped"]
        res.unmatched_or_missing_qid = telemetry["unmatched_or_missing_qid"]
        return res
    finally:
        if client is not None:
            client.close()
