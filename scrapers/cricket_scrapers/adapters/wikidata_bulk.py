"""Wave C Bulk Wikidata Capture: Schools (P69), Grade/Ranji/A-Team affiliations (P54), Wisden/HoF Honors (P166), and Full P2697 Bio Sweep."""

from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import CompetitionSeasonMeta, HonorRecord, PersonRecord, PlayerSeasonAggregate
from ..normalize import slugify
from .wikidata_origins import (
    WIKIDATA_SPARQL_ENDPOINT,
    _clean_label,
    _parse_iso_dob,
)

# Canonical Ranji Trophy & Indian domestic state team names on Wikidata (P54)
RANJI_STATE_PATTERNS: tuple[str, ...] = (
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
    "tripura cricket team",
    "chhattisgarh cricket team",
    "uttarakhand cricket team",
    "chandigarh cricket team",
    "puducherry cricket team",
)

A_TEAM_PATTERNS: tuple[str, ...] = (
    "india a cricket team",
    "australia a cricket team",
    "england lions cricket team",
    "england a cricket team",
    "new zealand a cricket team",
    "south africa a cricket team",
    "pakistan a cricket team",
    "pakistan shaheens",
    "west indies a cricket team",
    "sri lanka a cricket team",
    "bangladesh a cricket team",
    "afghanistan a cricket team",
    "zimbabwe a cricket team",
    "ireland wolves",
)

GRADE_CLUB_KEYWORDS: tuple[str, ...] = (
    "district cricket club",
    "grade cricket",
    "premier cricket",
    "penrith",
    "sutherland",
    "st george",
    "randwick petersham",
    "prahran",
    "fitzroy doncaster",
    "box hill",
    "western suburbs",
    "northern district",
    "sydney university",
    "university of queensland",
    "melbourne cricket club",
    "carlton cricket club",
    "northcote cricket club",
    "essendon cricket club",
    "subiaco floreat",
    "fremantle",
    "sheffield collegiate",
    "marylebone cricket club",
)


@dataclass(slots=True)
class SchoolLink:
    cricinfo_id: str
    school_slug: str
    school_name: str
    team_type: str  # 'school' or 'university'
    country: str


@dataclass(slots=True)
class ClubAffiliation:
    cricinfo_id: str
    team_slug: str
    team_name: str
    team_type: str
    country: str
    competition_slug: str | None = None


def _run_sparql(query: str, cache: SnapshotCache, force: bool = False) -> list[dict[str, Any]]:
    url = f"{WIKIDATA_SPARQL_ENDPOINT}?format=json&query={urllib.parse.quote(query.strip())}"
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            raw = fetch_bytes(url, cache=cache, suffix=".json", force=force, timeout=45)
            payload = json.loads(raw.decode("utf-8"))
            return (payload.get("results") or {}).get("bindings") or []
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(2.0 * (attempt + 1))
    if last_err:
        raise last_err
    return []


def fetch_bulk_schools(cache: SnapshotCache, force: bool = False) -> list[SchoolLink]:
    """Fetch all Wikidata P69 (educated at) school/university links for cricketers with P2697."""
    query = """
    SELECT ?cid ?schoolLabel ?countryLabel WHERE {
      ?item wdt:P2697 ?cid ;
            wdt:P69 ?school .
      OPTIONAL { ?school wdt:P17 ?country . }
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
    }
    """
    bindings = _run_sparql(query, cache=cache, force=force)
    seen: set[str] = set()
    links: list[SchoolLink] = []
    for row in bindings:
        cid = (row.get("cid") or {}).get("value", "").strip()
        school_name = _clean_label((row.get("schoolLabel") or {}).get("value"))
        if not cid or not school_name or cid in seen:
            continue
        seen.add(cid)
        country = _clean_label((row.get("countryLabel") or {}).get("value")) or "Global"
        low = school_name.lower()
        t_type = "university" if any(k in low for k in ("university", "institute of technology", "oxford", "cambridge", "loughborough")) else "school"
        links.append(
            SchoolLink(
                cricinfo_id=cid,
                school_slug=slugify(school_name),
                school_name=school_name,
                team_type=t_type,
                country=country,
            )
        )
    return links


def fetch_bulk_honors(cache: SnapshotCache, cricinfo_to_cricsheet: dict[str, str], force: bool = False) -> list[HonorRecord]:
    """Fetch Wisden Cricketer of the Year (Q3569447), ICC Hall of Fame (Q3146533), Australian Cricket Hall of Fame (Q2872159), and Sir Garfield Sobers Trophy (Q7526820) honors via P2697."""
    query = """
    SELECT ?cid ?itemLabel ?award ?awardLabel ?when WHERE {
      VALUES ?award { wd:Q3569447 wd:Q3146533 wd:Q2872159 wd:Q7526820 }
      ?item wdt:P2697 ?cid ;
            p:P166 ?stmt .
      ?stmt ps:P166 ?award .
      OPTIONAL { ?stmt pq:P585 ?when . }
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
    }
    """
    bindings = _run_sparql(query, cache=cache, force=force)
    honors: list[HonorRecord] = []
    seen: set[tuple[str, str]] = set()
    for row in bindings:
        cid = (row.get("cid") or {}).get("value", "").strip()
        hex_id = cricinfo_to_cricsheet.get(cid)
        if not hex_id:
            continue
        award_uri = (row.get("award") or {}).get("value", "")
        award_qid = award_uri.rsplit("/", 1)[-1]
        if award_qid == "Q3569447":
            honor_type = "wisden_five"
        elif award_qid == "Q7526820":
            honor_type = "icc_award"
        else:
            honor_type = "hall_of_fame"
        title = _clean_label((row.get("awardLabel") or {}).get("value")) or "Cricket Honor"
        when_raw = (row.get("when") or {}).get("value", "")
        year = int(when_raw[:4]) if len(when_raw) >= 4 and when_raw[:4].isdigit() else None
        key = (hex_id, f"{honor_type}:{award_qid}:{year or ''}")
        if key in seen:
            continue
        seen.add(key)
        pname = _clean_label((row.get("itemLabel") or {}).get("value")) or hex_id
        honors.append(
            HonorRecord(
                cricsheet_id=hex_id,
                player_name=pname,
                honor_type=honor_type,
                title=f"{title}{f' ({year})' if year else ''}",
                year=year,
                team_or_nation="Global",
                source_id="wikidata",
            )
        )
    return honors


def fetch_bulk_domestic_and_clubs(cache: SnapshotCache, force: bool = False) -> tuple[list[ClubAffiliation], list[CompetitionSeasonMeta], list[PlayerSeasonAggregate]]:
    """
    Fetch verified Ranji Trophy, National A-Team, and Grade/Club affiliations via Wikidata P54 + P2697.
    Recorded strictly with coverage_status='roster_only' (zero fabricated statistics).
    """
    query = """
    SELECT ?cid ?teamLabel ?countryLabel WHERE {
      ?item wdt:P2697 ?cid ;
            wdt:P54 ?team .
      OPTIONAL { ?team wdt:P17 ?country . }
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
    }
    """
    bindings = _run_sparql(query, cache=cache, force=force)
    affiliations: list[ClubAffiliation] = []
    seen_aff: set[tuple[str, str]] = set()

    for row in bindings:
        cid = (row.get("cid") or {}).get("value", "").strip()
        team_name = _clean_label((row.get("teamLabel") or {}).get("value"))
        if not cid or not team_name:
            continue
        low = team_name.lower()
        country = _clean_label((row.get("countryLabel") or {}).get("value")) or "Global"

        comp_slug: str | None = None
        team_type: str | None = None
        if any(pat in low for pat in RANJI_STATE_PATTERNS):
            comp_slug = "ranji-trophy"
            team_type = "domestic_state"
            country = "India"
        elif any(pat in low for pat in A_TEAM_PATTERNS):
            comp_slug = "national-a-tours"
            team_type = "a_team"
        elif any(kw in low for kw in GRADE_CLUB_KEYWORDS) and "football" not in low and "rugby" not in low:
            comp_slug = "australian-premier-grade-cricket" if country == "Australia" else None
            team_type = "grade_club"

        if not team_type:
            continue

        t_slug = slugify(team_name)
        key = (cid, t_slug)
        if key in seen_aff:
            continue
        seen_aff.add(key)
        affiliations.append(
            ClubAffiliation(
                cricinfo_id=cid,
                team_slug=t_slug,
                team_name=team_name,
                team_type=team_type,
                country=country,
                competition_slug=comp_slug,
            )
        )

    metas = [
        CompetitionSeasonMeta(
            competition_slug="ranji-trophy",
            competition_name="Ranji Trophy",
            short_name="Ranji",
            format="first_class",
            gender="men",
            tier_level=2,
            country="India",
            governing_body="BCCI",
            season_label="Career Roster (Wikidata)",
            season_start_year=2024,
            coverage_status="roster_only",
            source_id="wikidata",
            source_url="https://www.wikidata.org",
            players_tracked=len({a.cricinfo_id for a in affiliations if a.competition_slug == "ranji-trophy"}),
        ),
        CompetitionSeasonMeta(
            competition_slug="national-a-tours",
            competition_name="National 'A' Tours (India A, Australia A, England Lions, NZ A)",
            short_name="A-Tours",
            format="first_class",
            gender="men",
            tier_level=3,
            country="Global",
            governing_body="ICC / National Boards",
            season_label="Career Roster (Wikidata)",
            season_start_year=2024,
            coverage_status="roster_only",
            source_id="wikidata",
            source_url="https://www.wikidata.org",
            players_tracked=len({a.cricinfo_id for a in affiliations if a.competition_slug == "national-a-tours"}),
        ),
        CompetitionSeasonMeta(
            competition_slug="australian-premier-grade-cricket",
            competition_name="Australian Premier / Grade Cricket",
            short_name="Grade",
            format="first_class",
            gender="men",
            tier_level=4,
            country="Australia",
            governing_body="State Associations (NSW/VIC/QLD)",
            season_label="Career Roster (Wikidata)",
            season_start_year=2024,
            coverage_status="roster_only",
            source_id="wikidata",
            source_url="https://www.wikidata.org",
            players_tracked=len({a.cricinfo_id for a in affiliations if a.competition_slug == "australian-premier-grade-cricket"}),
        ),
    ]

    return affiliations, metas, []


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
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    """
    bindings = _run_sparql(query, cache=cache, force=force)
    by_cid: dict[str, PersonRecord] = {}
    for row in bindings:
        cid = (row.get("cid") or {}).get("value", "").strip()
        hex_id = cricinfo_to_cricsheet.get(cid)
        uri = (row.get("item") or {}).get("value", "")
        qid = uri.rsplit("/", 1)[-1]
        if not cid or not hex_id or not qid.startswith("Q") or cid in by_cid:
            continue
        hand_raw = (_clean_label((row.get("handLabel") or {}).get("value")) or "").lower()
        batting_hand: str | None = None
        if "left" in hand_raw:
            batting_hand = "Left-hand bat"
        elif "right" in hand_raw:
            batting_hand = "Right-hand bat"

        name = _clean_label((row.get("itemLabel") or {}).get("value")) or f"Player {cid}"
        by_cid[cid] = PersonRecord(
            full_name=name,
            source_id="wikidata",
            nationality=_clean_label((row.get("countryLabel") or {}).get("value")) or "Unknown",
            birth_date=_parse_iso_dob((row.get("dob") or {}).get("value")),
            birth_city=_clean_label((row.get("birthPlaceLabel") or {}).get("value")),
            batting_hand=batting_hand,
            cricsheet_id=hex_id,
            external_ids={"wikidata": qid, "cricinfo": cid},
            source_url=f"https://www.wikidata.org/wiki/{qid}",
        )
    return list(by_cid.values())
