"""Wave B Adapter: Men's (1998-2026) & Women's (2023-2025) ICC U19 World Cup squads via Wikimedia API + deterministic Wikidata QID joins."""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import CompetitionSeasonMeta, Gender, HonorRecord, PlayerSeasonAggregate
from ..normalize import slugify
from .base import AdapterResult

WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"


@dataclass(frozen=True, slots=True)
class U19PageSpec:
    year: int
    gender: Gender
    page_title: str


U19_PAGES: tuple[U19PageSpec, ...] = (
    U19PageSpec(1988, "men", "1988 Youth Cricket World Cup"),
    U19PageSpec(1998, "men", "1998 Under-19 Cricket World Cup squads"),
    U19PageSpec(2000, "men", "2000 Under-19 Cricket World Cup squads"),
    U19PageSpec(2002, "men", "2002 Under-19 Cricket World Cup squads"),
    U19PageSpec(2004, "men", "2004 Under-19 Cricket World Cup squads"),
    U19PageSpec(2006, "men", "2006 Under-19 Cricket World Cup squads"),
    U19PageSpec(2008, "men", "2008 Under-19 Cricket World Cup squads"),
    U19PageSpec(2010, "men", "2010 Under-19 Cricket World Cup squads"),
    U19PageSpec(2012, "men", "2012 Under-19 Cricket World Cup squads"),
    U19PageSpec(2014, "men", "2014 Under-19 Cricket World Cup squads"),
    U19PageSpec(2016, "men", "2016 Under-19 Cricket World Cup squads"),
    U19PageSpec(2018, "men", "2018 Under-19 Cricket World Cup squads"),
    U19PageSpec(2020, "men", "2020 Under-19 Cricket World Cup squads"),
    U19PageSpec(2022, "men", "2022 ICC Under-19 Cricket World Cup squads"),
    U19PageSpec(2024, "men", "2024 Under-19 Cricket World Cup squads"),
    U19PageSpec(2026, "men", "2026 Under-19 Men's Cricket World Cup squads"),
    U19PageSpec(2023, "women", "2023 ICC Under-19 Women's T20 World Cup squads"),
    U19PageSpec(2025, "women", "2025 ICC Under-19 Women's T20 World Cup squads"),
)

_CR19_CODE_TO_NATION: dict[str, str] = {
    "AUS": "Australia",
    "BAN": "Bangladesh",
    "ENG": "England",
    "IND": "India",
    "IRE": "Ireland",
    "LKA": "Sri Lanka",
    "NZL": "New Zealand",
    "PAK": "Pakistan",
    "RSA": "South Africa",
    "SAF": "South Africa",
    "SCO": "Scotland",
    "SRI": "Sri Lanka",
    "WI": "West Indies",
    "WIN": "West Indies",
    "ZIM": "Zimbabwe",
}

_HEADING_RE = re.compile(r"^={2,4}\s*(.+?)\s*={2,4}\s*$")
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]")
_IGNORE_SECTIONS = {
    "references",
    "external links",
    "see also",
    "notes",
    "background",
    "group a",
    "group b",
    "group c",
    "group d",
    "squads",
    "contents",
    "final",
    "finals",
    "semi-finals",
    "semifinals",
    "quarter-finals",
    "quarterfinals",
    "round-robin",
    "points table",
    "knockout stage",
    "statistics",
    "statistical leaders",
    "leading run-scorers",
    "leading wicket-takers",
    "venues",
    "qualification",
    "format",
    "tournament",
    "third place play-off",
    "third-place play-off",
    "plate",
    "super league",
    "warmup",
    "warm-up matches",
}
_IGNORE_TITLE_PREFIXES = ("file:", "image:", "category:", "wikipedia:", "template:", "help:", "list of ")


def _parse_table_header_nation(line: str) -> str | None:
    """Parse a wikitable header cell like `! width=25% | {{cr19|AUS}}<ref>...</ref>` or `! width=25% | ICC Associates`."""
    body = line.lstrip("!").strip()
    body = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^/>]*/>", "", body, flags=re.IGNORECASE | re.DOTALL)
    if "|" in body and "{{" not in body.split("|", 1)[0]:
        body = body.split("|", 1)[1].strip()
    cr_match = re.search(r"\{\{\s*cr(?:19|u19|-rt)?\s*\|\s*([^|}\n]+)", body, re.IGNORECASE)
    if cr_match:
        tok = cr_match.group(1).strip()
        return _CR19_CODE_TO_NATION.get(tok.upper(), tok)
    cleaned = re.sub(r"<[^>]+>|\{\{[^}]+\}\}", "", body).strip()
    cleaned = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", cleaned)
    cleaned = re.sub(r"\[\[([^\]]+)\]\]", r"\1", cleaned).strip()
    if cleaned.lower() == "icc associates":
        return "ICC Associates"
    return None


def _extract_player_link_from_line(line: str) -> tuple[str, str] | None:
    for lm in _LINK_RE.finditer(line):
        title = lm.group(1).strip()
        display = (lm.group(2) or title).strip()
        low_t = title.lower()
        if any(low_t.startswith(p) for p in _IGNORE_TITLE_PREFIXES):
            continue
        if any(k in low_t for k in ("cricket", "world cup", "captain", "wicket-keeper", "batsman", "bowler", "all-rounder", "batting", "bowling", "handed")):
            if "(cricketer" not in low_t:
                continue
        return (title, display)
    return None


def extract_u19_squad_links_from_wikitext(wikitext: str) -> dict[str, list[tuple[str, str]]]:
    """
    Parse Wikipedia U19 squad wikitext into {nation_name: [(wiki_article_title, display_name), ...]}.
    Supports both section-per-nation pages (1998-2026) and multi-column table-header squads (1988).
    """
    squads: dict[str, list[tuple[str, str]]] = {}
    current_nation: str | None = None
    in_squads_section = False
    header_nations: list[str] = []
    col_idx = -1
    collecting_headers = False

    for raw_line in wikitext.splitlines():
        line = raw_line.strip()
        hm = _HEADING_RE.match(line)
        if hm:
            raw_h = hm.group(1)
            cr_match = re.search(r"\{\{\s*cr(?:19|u19|-rt)?\s*\|\s*([^|}\n]+)", raw_h, re.IGNORECASE)
            if cr_match:
                tok = cr_match.group(1).strip()
                heading = _CR19_CODE_TO_NATION.get(tok.upper(), tok)
            else:
                heading = re.sub(r"<[^>]+>", "", raw_h)
                heading = re.sub(r"\{\{[^}]+\}\}", "", heading).strip()
                heading = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", heading)
                heading = re.sub(r"\[\[([^\]]+)\]\]", r"\1", heading).strip()
            low = heading.lower()
            in_squads_section = low == "squads"
            header_nations = []
            col_idx = -1
            collecting_headers = False
            if not heading or low in _IGNORE_SECTIONS or low.startswith("group "):
                current_nation = None
            else:
                current_nation = heading
                squads.setdefault(current_nation, [])
            continue

        # Multi-column wikitable squad layout (e.g., 1988 Youth Cricket World Cup)
        if in_squads_section:
            if line == "|}":
                in_squads_section = False
                header_nations = []
                col_idx = -1
                collecting_headers = False
                continue
            if line.startswith("|-"):
                col_idx = -1
                collecting_headers = False
                continue
            if line.startswith("!"):
                if not collecting_headers:
                    header_nations = []
                    collecting_headers = True
                parsed_nation = _parse_table_header_nation(line)
                if parsed_nation:
                    header_nations.append(parsed_nation)
                    squads.setdefault(parsed_nation, [])
                continue
            if header_nations and line.startswith("|"):
                col_idx += 1
                continue
            if header_nations and 0 <= col_idx < len(header_nations) and line.startswith("*"):
                if "coach" in line.lower():
                    continue
                lnk = _extract_player_link_from_line(line)
                if lnk is not None:
                    squads[header_nations[col_idx]].append(lnk)
                continue

        if not current_nation:
            continue
        # Player rows appear in bullet lists (* [[Player]]) or wikitable rows (| [[Player]])
        if not (line.startswith("*") or line.startswith("|") or line.startswith("!")):
            continue
        if "coach" in line.lower() and not line.startswith("|"):
            continue

        lnk = _extract_player_link_from_line(line)
        if lnk is not None:
            squads[current_nation].append(lnk)

    return {k: v for k, v in squads.items() if len(v) >= 5}


def _load_local_enwiki_title_to_qid(cache: SnapshotCache) -> dict[str, str]:
    """Load exact enwiki title -> QID mappings from local wikidata_enwiki_sitelinks.json and cached API snapshots."""
    title_to_qid: dict[str, str] = {}
    sl_path = cache.root / "wikidata_enwiki_sitelinks.json"
    if sl_path.is_file():
        try:
            payload = json.loads(sl_path.read_text(encoding="utf-8"))
            sitelinks = payload.get("sitelinks") if isinstance(payload, dict) else None
            if isinstance(sitelinks, dict):
                for qid, title in sitelinks.items():
                    if isinstance(qid, str) and isinstance(title, str) and title:
                        title_to_qid[title] = qid
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass

    for mpath in cache.root.glob("*.meta.json"):
        try:
            meta = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(meta, dict):
            continue
        url = str(meta.get("url") or "")
        if "en.wikipedia.org" not in url or "ppprop=wikibase_item" not in url:
            continue
        fname = meta.get("file")
        if not isinstance(fname, str):
            continue
        dpath = cache.root / fname
        if not dpath.is_file():
            continue
        try:
            data = json.loads(dpath.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        _ingest_pageprops_payload(data, title_to_qid)
    return title_to_qid


def _ingest_pageprops_payload(data: dict[str, Any], title_to_qid: dict[str, str]) -> None:
    q = data.get("query") or {}
    norm_map = {n["to"]: n["from"] for n in q.get("normalized") or []}
    redir_map: dict[str, list[str]] = {}
    for r in q.get("redirects") or []:
        if r.get("tofragment"):
            continue
        target = str(r.get("to") or "")
        if not target or target.startswith("List of ") or target.endswith(" squads"):
            continue
        if "from" in r:
            redir_map.setdefault(target, []).append(r["from"])

    for page in (q.get("pages") or {}).values():
        qid = (page.get("pageprops") or {}).get("wikibase_item")
        ptitle = page.get("title")
        if not qid or not ptitle:
            continue
        title_to_qid[ptitle] = qid
        if ptitle in norm_map:
            title_to_qid[norm_map[ptitle]] = qid
        for src in redir_map.get(ptitle, []):
            title_to_qid[src] = qid
            if src in norm_map:
                title_to_qid[norm_map[src]] = qid


def resolve_wiki_titles_to_qids(titles: list[str], cache: SnapshotCache, force: bool = False) -> dict[str, str]:
    """Batch-resolve Wikipedia article titles (50 per request) to canonical Wikidata QIDs."""
    import time

    title_to_qid: dict[str, str] = {} if force else _load_local_enwiki_title_to_qid(cache)
    remaining = sorted({t for t in titles if t and t not in title_to_qid})

    for i in range(0, len(remaining), 50):
        batch = remaining[i : i + 50]
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "format": "json",
                "redirects": "1",
                "prop": "pageprops",
                "ppprop": "wikibase_item",
                "titles": "|".join(batch),
            }
        )
        url = f"{WIKIPEDIA_API}?{params}"
        raw: bytes | None = None
        for attempt in range(3):
            try:
                raw = fetch_bytes(url, cache=cache, suffix=".json", force=force or (attempt > 0), timeout=30)
                break
            except Exception:  # noqa: BLE001
                if attempt + 1 < 3:
                    time.sleep(1.0 * (attempt + 1))
        if raw is None:
            continue
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        _ingest_pageprops_payload(data, title_to_qid)

    return title_to_qid


def run_wikimedia_u19(
    cache: SnapshotCache,
    qid_to_cricsheet: dict[str, str],
    years: list[int] | None = None,
    force: bool = False,
    known_qids: set[str] | None = None,
    qid_to_birth_year: dict[str, int] | None = None,
) -> tuple[AdapterResult, int]:
    """
    Fetch historical Men's (1988-2026) and Women's (2023-2025) U19 World Cup squads from Wikipedia,
    deterministically join every player via Wikidata QID -> Cricsheet hex ID or known DB Wikidata QID,
    and return verified roster_only stints + u19_world_cup honors (plus count of unmatched players for audit).
    """
    import logging

    log = logging.getLogger(__name__)
    selected = [p for p in U19_PAGES if not years or p.year in years]
    parsed_pages: list[tuple[U19PageSpec, dict[str, list[tuple[str, str]]]]] = []
    all_titles: list[str] = []

    for spec in selected:
        params = urllib.parse.urlencode(
            {
                "action": "parse",
                "format": "json",
                "prop": "wikitext",
                "redirects": "1",
                "page": spec.page_title,
            }
        )
        url = f"{WIKIPEDIA_API}?{params}"
        try:
            raw = fetch_bytes(url, cache=cache, suffix=".json", force=force, timeout=30)
            payload = json.loads(raw.decode("utf-8"))
            wikitext = ((payload.get("parse") or {}).get("wikitext") or {}).get("*") or ""
            if not wikitext:
                continue
            squads = extract_u19_squad_links_from_wikitext(wikitext)
            parsed_pages.append((spec, squads))
            for members in squads.values():
                all_titles.extend(t for t, _ in members)
        except Exception:  # noqa: BLE001
            continue

    title_to_qid = resolve_wiki_titles_to_qids(all_titles, cache=cache, force=force)
    birth_year_map = {k.upper(): v for k, v in (qid_to_birth_year or {}).items()}

    result = AdapterResult(adapter_name="u19_world_cups")
    unmatched = 0

    for spec, squads in parsed_pages:
        comp_slug = "icc-u19-world-cup" if spec.gender == "men" else "icc-womens-u19-t20-world-cup"
        comp_name = (
            "ICC Under-19 Cricket World Cup" if spec.gender == "men" else "ICC Women’s U19 T20 World Cup"
        )
        fmt = "list_a" if spec.gender == "men" else "t20i"
        matched_in_year: set[str] = set()
        seen_player_team: set[tuple[str, str]] = set()

        for nation, members in squads.items():
            team_name = f"{nation} U19" if "u19" not in nation.lower() and "under-19" not in nation.lower() else nation
            team_slug = slugify(team_name)
            for title, display in members:
                qid = title_to_qid.get(title)
                hex_id = qid_to_cricsheet.get(qid) if qid else None
                is_known_wd = bool(qid and known_qids is not None and qid in known_qids)
                if not hex_id and not is_known_wd:
                    unmatched += 1
                    continue
                if qid:
                    byr = birth_year_map.get(qid.upper())
                    if byr is not None and not (13 <= (spec.year - byr) <= 21):
                        log.warning(
                            "U19 age outlier (check Wikidata P569 or redirect link): %s (%s) cohort=%s team=%s birth_year=%s age=%s",
                            display,
                            qid,
                            spec.year,
                            team_name,
                            byr,
                            spec.year - byr,
                        )
                dedup_id = hex_id or qid
                assert dedup_id is not None
                if (dedup_id, team_slug) in seen_player_team:
                    continue
                seen_player_team.add((dedup_id, team_slug))
                matched_in_year.add(dedup_id)

                result.player_seasons.append(
                    PlayerSeasonAggregate(
                        cricsheet_id=hex_id,
                        player_name=display,
                        team_slug=team_slug,
                        team_name=team_name,
                        team_type="u19_team",
                        team_country=nation,
                        competition_slug=comp_slug,
                        season_label=str(spec.year),
                        season_start_year=spec.year,
                        format=fmt,
                        matches=0,
                        source_id="icc_official",
                        source_url=f"https://en.wikipedia.org/wiki/{urllib.parse.quote(spec.page_title.replace(' ', '_'))}",
                        wikidata_qid=qid,
                    )
                )
                result.honors.append(
                    HonorRecord(
                        cricsheet_id=hex_id,
                        player_name=display,
                        honor_type="u19_world_cup",
                        title=f"{spec.year} {comp_name} Squad",
                        year=spec.year,
                        team_or_nation=team_name,
                        source_id="icc_official",
                        wikidata_qid=qid,
                    )
                )

        if matched_in_year:
            result.competition_seasons.append(
                CompetitionSeasonMeta(
                    competition_slug=comp_slug,
                    competition_name=comp_name,
                    short_name="U19 WC" if spec.gender == "men" else "W-U19 WC",
                    format=fmt,
                    gender=spec.gender,
                    tier_level=3,
                    country="Global",
                    governing_body="ICC",
                    season_label=str(spec.year),
                    season_start_year=spec.year,
                    coverage_status="roster_only",
                    source_id="icc_official",
                    source_url=f"https://en.wikipedia.org/wiki/{urllib.parse.quote(spec.page_title.replace(' ', '_'))}",
                    players_tracked=len(matched_in_year),
                )
            )

    return result, unmatched


def parse_u19_squad_payload(
    year: int,
    squads: list[dict[str, Any]],
    gender: Gender = "men",
    source_url: str = "https://www.icc-cricket.com",
) -> AdapterResult:
    """Parse structured ICC U19 World Cup squad records into verified stints and U19 World Cup honors."""
    comp_slug = "icc-u19-world-cup" if gender == "men" else "icc-womens-u19-t20-world-cup"
    comp_name = (
        "ICC Under-19 Cricket World Cup" if gender == "men" else "ICC Women’s U19 T20 World Cup"
    )
    fmt = "list_a" if gender == "men" else "t20i"

    aggs: list[PlayerSeasonAggregate] = []
    honors: list[HonorRecord] = []
    player_count = 0

    for squad in squads:
        nation = str(squad["nation"])
        team_name = f"{nation} U19"
        team_slug = slugify(team_name)
        for member in squad.get("players") or []:
            pname = str(member["name"]).strip()
            hex_id = member.get("cricsheet_id")
            matches = int(member.get("matches", 0))
            runs = int(member.get("runs", 0))
            wickets = int(member.get("wickets", 0))
            player_count += 1

            aggs.append(
                PlayerSeasonAggregate(
                    cricsheet_id=hex_id,
                    player_name=pname,
                    team_slug=team_slug,
                    team_name=team_name,
                    team_type="u19_team",
                    team_country=nation,
                    competition_slug=comp_slug,
                    season_label=str(year),
                    season_start_year=year,
                    format=fmt,
                    matches=matches,
                    runs=runs,
                    wickets=wickets,
                    source_id="icc_official",
                    source_url=source_url,
                )
            )
            honors.append(
                HonorRecord(
                    cricsheet_id=hex_id,
                    player_name=pname,
                    honor_type="u19_world_cup",
                    title=f"{year} {comp_name} Squad",
                    year=year,
                    team_or_nation=team_name,
                    source_id="icc_official",
                )
            )

    coverage = "matchday_sheets" if any(a.matches > 0 for a in aggs) else "roster_only"
    meta = CompetitionSeasonMeta(
        competition_slug=comp_slug,
        competition_name=comp_name,
        short_name="U19 WC" if gender == "men" else "W-U19 WC",
        format=fmt,
        gender=gender,
        tier_level=3,
        country="Global",
        governing_body="ICC",
        season_label=str(year),
        season_start_year=year,
        coverage_status=coverage,
        source_id="icc_official",
        source_url=source_url,
        players_tracked=player_count,
    )

    return AdapterResult(
        adapter_name="u19_world_cups",
        competition_seasons=[meta],
        player_seasons=aggs,
        honors=honors,
    )
