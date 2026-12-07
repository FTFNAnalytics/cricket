"""Wave B Adapter: Complete Domestic First-Class, List A, Associate Qualifiers & Women's Domestic circuits from Cricsheet."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import io
import json
from pathlib import PurePosixPath
from typing import Any
import zipfile

from ..cache import SnapshotCache
from ..models import CricketFormat, Gender
from .base import AdapterResult
from .cricsheet_common import aggregate_cricsheet_matches, fetch_cricsheet_bytes
from .cricsheet_franchises import FRANCHISE_BUNDLES
from .cricsheet_intl import INTL_BUNDLES


@dataclass(frozen=True, slots=True)
class DomesticBundleSpec:
    key: str
    url: str
    competition_slug: str
    competition_name: str
    short_name: str
    cricket_format: CricketFormat
    gender: Gender
    tier_level: int
    country: str
    governing_body: str
    team_type: str


@dataclass(frozen=True, slots=True)
class CompositeCompetitionTarget:
    competition_slug: str
    competition_name: str
    short_name: str
    cricket_format: CricketFormat
    gender: Gender
    tier_level: int
    country: str
    governing_body: str
    team_type: str


SPECIFIC_DOMESTIC_BUNDLES: tuple[DomesticBundleSpec, ...] = (
    DomesticBundleSpec("sheffield_shield", "https://cricsheet.org/downloads/ssh_json.zip", "sheffield-shield", "Sheffield Shield", "Shield", "first_class", "men", 2, "Australia", "Cricket Australia", "domestic_state"),
    DomesticBundleSpec("one_day_cup_aus", "https://cricsheet.org/downloads/odc_json.zip", "australian-one-day-cup", "Australian One-Day Cup", "AUS ODC", "list_a", "men", 2, "Australia", "Cricket Australia", "domestic_state"),
    DomesticBundleSpec("county_championship", "https://cricsheet.org/downloads/cch_json.zip", "county-championship", "County Championship", "County", "first_class", "men", 2, "England", "ECB", "county"),
    DomesticBundleSpec("bob_willis", "https://cricsheet.org/downloads/bwt_json.zip", "bob-willis-trophy", "Bob Willis Trophy", "BWT", "first_class", "men", 2, "England", "ECB", "county"),
    DomesticBundleSpec("one_day_cup_eng", "https://cricsheet.org/downloads/rlc_json.zip", "metro-bank-one-day-cup", "Metro Bank One-Day Cup", "ENG ODC", "list_a", "men", 2, "England", "ECB", "county"),
    DomesticBundleSpec("rhf_trophy", "https://cricsheet.org/downloads/rhf_json.zip", "rachael-heyhoe-flint-trophy", "Rachael Heyhoe Flint Trophy", "RHF", "list_a", "women", 2, "England", "ECB", "county"),
    DomesticBundleSpec("ecb_womens_odc", "https://cricsheet.org/downloads/wod_json.zip", "ecb-womens-one-day-cup", "ECB Women’s One-Day Cup", "W-ODC", "list_a", "women", 2, "England", "ECB", "county"),
    DomesticBundleSpec("charlotte_edwards", "https://cricsheet.org/downloads/cec_json.zip", "charlotte-edwards-cup", "Charlotte Edwards Cup", "CEC", "domestic_t20", "women", 2, "England", "ECB", "county"),
    DomesticBundleSpec("plunket_shield", "https://cricsheet.org/downloads/pks_json.zip", "plunket-shield", "Plunket Shield", "Plunket", "first_class", "men", 2, "New Zealand", "NZC", "domestic_state"),
    DomesticBundleSpec("smat", "https://cricsheet.org/downloads/sma_json.zip", "syed-mushtaq-ali-trophy", "Syed Mushtaq Ali Trophy (SMAT)", "SMAT", "domestic_t20", "men", 2, "India", "BCCI", "domestic_state"),
    DomesticBundleSpec("wi_super50", "https://cricsheet.org/downloads/sft_json.zip", "west-indies-womens-super50", "West Indies Women’s Super50 Cup", "W-Super50", "list_a", "women", 2, "West Indies", "CWI", "domestic_state"),
    DomesticBundleSpec("ireland_interpro_50", "https://cricsheet.org/downloads/ipo_json.zip", "ireland-inter-provincial-cup", "Cricket Ireland Inter-Provincial Cup", "IRE Cup", "list_a", "men", 2, "Ireland", "Cricket Ireland", "domestic_state"),
    DomesticBundleSpec("ireland_interpro_t20", "https://cricsheet.org/downloads/ipt_json.zip", "ireland-inter-provincial-t20", "Cricket Ireland Inter-Provincial T20", "IRE T20", "domestic_t20", "men", 2, "Ireland", "Cricket Ireland", "domestic_state"),
    DomesticBundleSpec("sl_major_league", "https://cricsheet.org/downloads/mlt_json.zip", "sri-lanka-major-league-tournament", "Sri Lanka Major League Tournament", "SL MLT", "first_class", "men", 2, "Sri Lanka", "SLC", "domestic_state"),
    DomesticBundleSpec("sl_mcl", "https://cricsheet.org/downloads/mcl_json.zip", "sri-lanka-major-clubs-limited-over", "Sri Lanka Major Clubs Limited Over", "SL MCL", "list_a", "men", 2, "Sri Lanka", "SLC", "domestic_state"),
)

COMPOSITE_DOMESTIC_BUNDLES: tuple[DomesticBundleSpec, ...] = (
    DomesticBundleSpec("mdms_tours", "https://cricsheet.org/downloads/mdms_male_json.zip", "first-class-a-team-and-tour-matches", "First-Class A-Team & International Tour Matches", "FC Tours", "first_class", "men", 3, "Global", "ICC / National Boards", "a_team"),
    DomesticBundleSpec("odms_male", "https://cricsheet.org/downloads/odms_male_json.zip", "mens-international-list-a-and-tour-matches", "Men’s International List A & Tour Matches", "List A Tours", "list_a", "men", 3, "Global", "ICC / National Boards", "national_team"),
    DomesticBundleSpec("odms_female", "https://cricsheet.org/downloads/odms_female_json.zip", "womens-international-list-a-and-tour-matches", "Women’s International List A & Tour Matches", "W-List A Tours", "list_a", "women", 3, "Global", "ICC / National Boards", "national_team"),
)

DOMESTIC_BUNDLES: tuple[DomesticBundleSpec, ...] = SPECIFIC_DOMESTIC_BUNDLES + COMPOSITE_DOMESTIC_BUNDLES


TARGET_IC_CUP = CompositeCompetitionTarget(
    "icc-intercontinental-cup",
    "ICC Intercontinental Cup",
    "IC Cup",
    "first_class",
    "men",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_IC_SHIELD = CompositeCompetitionTarget(
    "icc-intercontinental-shield",
    "ICC Intercontinental Shield",
    "IC Shield",
    "first_class",
    "men",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_FC_TOURS_FALLBACK = CompositeCompetitionTarget(
    "first-class-a-team-and-tour-matches",
    "First-Class A-Team & International Tour Matches",
    "FC Tours",
    "first_class",
    "men",
    3,
    "Global",
    "ICC / National Boards",
    "a_team",
)
TARGET_CWC_CHALLENGE = CompositeCompetitionTarget(
    "icc-cwc-challenge-league",
    "ICC Men’s CWC Challenge League",
    "CWC Challenge",
    "list_a",
    "men",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_WCL = CompositeCompetitionTarget(
    "icc-world-cricket-league",
    "ICC World Cricket League",
    "ICC WCL",
    "list_a",
    "men",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_CWC_QUALIFIER_LIST_A = CompositeCompetitionTarget(
    "icc-cwc-qualifier-list-a",
    "ICC Men’s Cricket World Cup Qualifier (List A)",
    "CWC Qual",
    "list_a",
    "men",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_CWC_LEAGUE_2_LIST_A = CompositeCompetitionTarget(
    "icc-cwc-league-2-list-a",
    "ICC Men’s CWC League 2 (List A)",
    "CWC League 2",
    "list_a",
    "men",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_ACC_PREMIER_ELITE = CompositeCompetitionTarget(
    "acc-mens-premier-and-elite-cup",
    "ACC Men’s Premier & Elite League",
    "ACC League",
    "list_a",
    "men",
    3,
    "Asia",
    "ACC",
    "national_team",
)
TARGET_MENS_INTL_LIST_A_TOURS = CompositeCompetitionTarget(
    "mens-international-list-a-and-tour-matches",
    "Men’s International List A & Tour Matches",
    "List A Tours",
    "list_a",
    "men",
    3,
    "Global",
    "ICC / National Boards",
    "national_team",
)
TARGET_WOMENS_WC_QUALIFIER = CompositeCompetitionTarget(
    "icc-womens-world-cup-qualifier",
    "ICC Women’s Cricket World Cup Qualifier",
    "W-CWC Qual",
    "list_a",
    "women",
    2,
    "Global",
    "ICC",
    "national_team",
)
TARGET_WOMENS_INTL_LIST_A_TOURS = CompositeCompetitionTarget(
    "womens-international-list-a-and-tour-matches",
    "Women’s International List A & Tour Matches",
    "W-List A Tours",
    "list_a",
    "women",
    3,
    "Global",
    "ICC / National Boards",
    "national_team",
)


def extract_zip_match_ids(zip_bytes: bytes) -> set[str]:
    """Read Cricsheet match IDs (filename stems) from zip directory without JSON parsing."""
    ids: set[str] = set()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in zf.namelist():
            if name.endswith(".json"):
                ids.add(PurePosixPath(name).stem)
    return ids


def parse_zip_matches_with_ids(
    zip_bytes: bytes,
    exclude_ids: set[str] | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    """Parse Cricsheet zip in deterministic sorted filename order, skipping excluded match IDs before json.loads()."""
    items: list[tuple[str, dict[str, Any]]] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in sorted(zf.namelist()):
            if not name.endswith(".json"):
                continue
            match_id = PurePosixPath(name).stem
            if exclude_ids and match_id in exclude_ids:
                continue
            items.append((match_id, json.loads(zf.read(name).decode("utf-8"))))
    return items


def classify_composite_match(bundle_key: str, match: dict[str, Any]) -> CompositeCompetitionTarget:
    """Deterministically route a non-duplicate mdms/odms match into its clean Associate/Qualifier competition."""
    info = match.get("info") or {}
    event = info.get("event")
    if isinstance(event, dict):
        ev_name = str(event.get("name") or "")
    elif isinstance(event, str):
        ev_name = event
    else:
        ev_name = ""
    ev_low = ev_name.strip().lower()
    match_type = str(info.get("match_type") or "").strip().upper()
    info_gender = str(info.get("gender") or "").strip().lower()

    if bundle_key == "mdms_tours" or match_type == "MDM":
        if "intercontinental shield" in ev_low:
            return TARGET_IC_SHIELD
        if "intercontinental cup" in ev_low:
            return TARGET_IC_CUP
        return TARGET_FC_TOURS_FALLBACK

    if bundle_key == "odms_female" or info_gender == "female":
        if "world cup qualifier" in ev_low or "world cup qualifying" in ev_low:
            return TARGET_WOMENS_WC_QUALIFIER
        return TARGET_WOMENS_INTL_LIST_A_TOURS

    # odms_male (Men's List A)
    if "challenge league" in ev_low:
        return TARGET_CWC_CHALLENGE
    if "world cricket league" in ev_low:
        return TARGET_WCL
    if "world cup qualifier" in ev_low or "world cup qualifying" in ev_low:
        return TARGET_CWC_QUALIFIER_LIST_A
    if "world cup league 2" in ev_low:
        return TARGET_CWC_LEAGUE_2_LIST_A
    if any(tok in ev_low for tok in ("asian cricket council", "acc men", "acc premier", "acc elite")):
        return TARGET_ACC_PREMIER_ELITE
    return TARGET_MENS_INTL_LIST_A_TOURS


def _collect_cached_external_match_ids(cache: SnapshotCache) -> set[str]:
    """Read-only cache scan of intl & franchise zips (zero network calls if uncached)."""
    ids: set[str] = set()
    for spec in (*INTL_BUNDLES, *FRANCHISE_BUNDLES):
        raw = cache.get(spec.url, suffix=".zip")
        if raw is not None:
            ids.update(extract_zip_match_ids(raw))
    return ids


def run(
    cache: SnapshotCache,
    circuits: list[str] | None = None,
    force: bool = False,
    refresh: bool = False,
    external_seen_match_ids: set[str] | None = None,
) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_domestic")
    selected_keys = set(circuits) if circuits else {b.key for b in DOMESTIC_BUNDLES}
    has_composite_selected = any(b.key in selected_keys for b in COMPOSITE_DOMESTIC_BUNDLES)

    seen_match_ids: set[str] = set(external_seen_match_ids or ())
    if has_composite_selected:
        seen_match_ids.update(_collect_cached_external_match_ids(cache))

    # Pass 1: Specific domestic bundles (always scan IDs whenever any composite bundle is selected)
    for spec in SPECIFIC_DOMESTIC_BUNDLES:
        is_selected = spec.key in selected_keys
        if not is_selected and not has_composite_selected:
            continue
        raw = fetch_cricsheet_bytes(
            spec.url,
            cache=cache,
            suffix=".zip",
            force=force if is_selected else False,
            refresh=refresh if is_selected else False,
        )
        if not is_selected:
            seen_match_ids.update(extract_zip_match_ids(raw))
            continue
        parsed = parse_zip_matches_with_ids(raw, exclude_ids=seen_match_ids)
        unique_matches: list[dict[str, Any]] = []
        for mid, match in parsed:
            if mid in seen_match_ids:
                continue
            seen_match_ids.add(mid)
            unique_matches.append(match)
        if unique_matches:
            metas, aggs = aggregate_cricsheet_matches(
                unique_matches,
                competition_slug=spec.competition_slug,
                competition_name=spec.competition_name,
                short_name=spec.short_name,
                cricket_format=spec.cricket_format,
                gender=spec.gender,
                tier_level=spec.tier_level,
                country=spec.country,
                governing_body=spec.governing_body,
                team_type=spec.team_type,
                source_url=spec.url,
            )
            result.competition_seasons.extend(metas)
            result.player_seasons.extend(aggs)

    # Pass 2: Composite bundles (deduplicate against seen_match_ids & classify cleanly by event)
    grouped: dict[CompositeCompetitionTarget, list[dict[str, Any]]] = defaultdict(list)
    grouped_source_urls: dict[CompositeCompetitionTarget, str] = {}
    for spec in COMPOSITE_DOMESTIC_BUNDLES:
        if spec.key not in selected_keys:
            continue
        raw = fetch_cricsheet_bytes(spec.url, cache=cache, suffix=".zip", force=force, refresh=refresh)
        for mid, match in parse_zip_matches_with_ids(raw, exclude_ids=seen_match_ids):
            if mid in seen_match_ids:
                continue
            seen_match_ids.add(mid)
            target = classify_composite_match(spec.key, match)
            grouped[target].append(match)
            grouped_source_urls.setdefault(target, spec.url)

    for target, matches in sorted(grouped.items(), key=lambda kv: kv[0].competition_slug):
        metas, aggs = aggregate_cricsheet_matches(
            matches,
            competition_slug=target.competition_slug,
            competition_name=target.competition_name,
            short_name=target.short_name,
            cricket_format=target.cricket_format,
            gender=target.gender,
            tier_level=target.tier_level,
            country=target.country,
            governing_body=target.governing_body,
            team_type=target.team_type,
            source_url=grouped_source_urls[target],
        )
        result.competition_seasons.extend(metas)
        result.player_seasons.extend(aggs)

    return result
