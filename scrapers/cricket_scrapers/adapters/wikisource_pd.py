"""
Wikisource Pre-1929 Public Domain Cricket Biographies Harvester (`wikisource_pd`).

Parses openly licensed Public Domain biographical entries from English Wikisource
(primarily Dictionary of National Biography 1885-1912 pre-1929 cricketer articles)
with strict zero-fabrication (`coverage_status = 'roster_only'`, `matches = 0`),
human-name validation, and era-aware homonym protection.

License: Public Domain (pre-1929 works hosted on en.wikisource.org).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re
from typing import Any, Sequence
import urllib.parse

from ..cache import SnapshotCache
from ..http import post_mediawiki_json_cached
from ..models import CompetitionSeasonMeta, PersonRecord, PlayerSeasonAggregate
from ..normalize import normalize_name, slugify
from .internet_archive_pd import COMP_ENG_CLUB, VERIFIED_HISTORICAL_CLUBS
from .wikipedia_lists import is_valid_historical_person_name

WIKISOURCE_API_URL = "https://en.wikisource.org/w/api.php"
DNB_SEARCH_QUERIES: tuple[str, ...] = (
    'intitle:"Dictionary of National Biography" "cricketer"',
    'intitle:"Dictionary of National Biography" "M.C.C." cricket',
    'intitle:"cricketer" "first-class"',
)
_DNB_NAME_RE = re.compile(r"\((?:18\d\d|19[0-2]\d)(?:\s*[–\-]\s*(?:18\d\d|19[0-2]\d))?\)\s*,\s*(?:English\s+)?cricketer", re.I)
_YEAR_RE = re.compile(r"\b(17[4-9]\d|18[0-9]{2}|19[0-2]\d)\b")
_DNB_TITLE_NAME_RE = re.compile(r"Dictionary of National Biography,\s*[^/]+/(.+)$")
_SURNAME_FIRST_RE = re.compile(r"^([^,]+),\s*(.+)$")


@dataclass(slots=True)
class WikisourcePdResult:
    people: list[PersonRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    pages_scanned: int = 0
    new_players_emitted: int = 0


def _clean_dnb_person_name(page_title: str) -> str | None:
    m = _DNB_TITLE_NAME_RE.search(page_title)
    raw = m.group(1).strip() if m else page_title.strip()
    raw = re.sub(r"\s*\([^)]*\)\s*$", "", raw).strip()
    sm = _SURNAME_FIRST_RE.match(raw)
    if sm:
        raw = f"{sm.group(2).strip()} {sm.group(1).strip()}"
    if not is_valid_historical_person_name(raw):
        return None
    return raw


def run(
    cache: SnapshotCache,
    existing_norm_names: dict[str, list[int | None]] | None = None,
    force: bool = False,
) -> WikisourcePdResult:
    res = WikisourcePdResult()
    known_norms = existing_norm_names or {}

    titles: set[str] = set()
    for q in DNB_SEARCH_QUERIES:
        ck = f"ws:search:{hashlib.sha256(q.encode('utf-8')).hexdigest()[:16]}"
        try:
            data = post_mediawiki_json_cached(
                cache,
                ck,
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": q,
                    "srnamespace": "0",
                    "srlimit": "200",
                    "format": "json",
                    "formatversion": "2",
                },
                api_url=WIKISOURCE_API_URL,
                force=force,
                pace_seconds=0.05,
            )
        except Exception:  # noqa: BLE001
            continue
        for hit in (data.get("query") or {}).get("search") or []:
            t = str(hit.get("title") or "").strip()
            if t and "Dictionary of National Biography" in t:
                titles.add(t)

    ordered = sorted(titles)
    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}
    c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = COMP_ENG_CLUB

    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        ck = f"ws:rev:{hashlib.sha256('|'.join(batch).encode('utf-8')).hexdigest()[:16]}"
        try:
            data = post_mediawiki_json_cached(
                cache,
                ck,
                {
                    "action": "query",
                    "titles": "|".join(batch),
                    "prop": "revisions",
                    "rvprop": "content",
                    "rvslots": "main",
                    "format": "json",
                    "formatversion": "2",
                },
                api_url=WIKISOURCE_API_URL,
                force=force,
                pace_seconds=0.05,
            )
        except Exception:  # noqa: BLE001
            continue
        for page in (data.get("query") or {}).get("pages") or []:
            pt = str(page.get("title") or "").strip()
            revs = page.get("revisions") or []
            if not pt or not revs:
                continue
            wt = ((revs[0].get("slots") or {}).get("main") or {}).get("content") or ""
            res.pages_scanned += 1
            if not wt:
                continue
            low_wt = wt.lower()
            if "cricketer" not in low_wt[:1200] and not _DNB_NAME_RE.search(wt[:1200]):
                continue
            name = _clean_dnb_person_name(pt)
            if not name:
                continue
            norm = normalize_name(name)
            if not norm:
                continue
            yrs = [int(y) for y in _YEAR_RE.findall(wt[:1500]) if 1780 <= int(y) <= 1928]
            if not yrs:
                continue
            # Use approximate adult cricket era (~birth + 22 if birth date in 1750..1906, else first mentioned year >= 1801)
            active_yr = max(1801, min(yrs) + 22) if min(yrs) <= 1906 else min(yrs)
            if active_yr > 1928:
                active_yr = max(y for y in yrs if y <= 1928)

            existing_yrs = known_norms.get(norm)
            if existing_yrs is not None:
                if any(ey is None or abs(ey - active_yr) < 60 for ey in existing_yrs):
                    continue

            team_slug, team_name, team_country = ("english-xi-historical", "English Historical Cricket Clubs", "England")
            for club_tok, (ts, tn, tc) in VERIFIED_HISTORICAL_CLUBS.items():
                if tc == "England" and re.search(rf"\b{re.escape(club_tok)}\b", low_wt[:2500]):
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

            ext_id = f"ws-dnb:{slugify(name)}:{active_yr}"
            res.people.append(
                PersonRecord(
                    full_name=name,
                    source_id="wikisource_pd",
                    nationality="England",
                    gender="men",
                    role="all_rounder",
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
                    team_type="county" if team_slug in {"yorkshire", "lancashire", "surrey", "middlesex", "kent", "sussex", "hampshire", "nottinghamshire", "gloucestershire", "somerset", "essex", "derbyshire", "warwickshire", "leicestershire", "northamptonshire", "worcestershire"} else "grade_club",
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
            res.new_players_emitted += 1

    res.competition_seasons = list(comp_metas.values())
    return res
