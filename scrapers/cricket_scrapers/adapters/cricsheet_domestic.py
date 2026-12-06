"""Wave B Adapter: Complete Domestic First-Class, List A, A-Team Tours & Women's Domestic circuits from Cricsheet."""

from __future__ import annotations

from dataclasses import dataclass

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import CricketFormat, Gender
from .base import AdapterResult
from .cricsheet_common import aggregate_cricsheet_matches, parse_cricsheet_zip_bytes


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


DOMESTIC_BUNDLES: tuple[DomesticBundleSpec, ...] = (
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
    DomesticBundleSpec("mdms_tours", "https://cricsheet.org/downloads/mdms_male_json.zip", "first-class-a-team-and-tour-matches", "First-Class A-Team & International Tour Matches", "FC Tours", "first_class", "men", 3, "Global", "ICC / National Boards", "a_team"),
    DomesticBundleSpec("odms_male", "https://cricsheet.org/downloads/odms_male_json.zip", "list-a-a-team-and-tour-matches", "List A A-Team, U19 & Tour Matches (Men’s)", "List A Tours", "list_a", "men", 3, "Global", "ICC / National Boards", "a_team"),
    DomesticBundleSpec("odms_female", "https://cricsheet.org/downloads/odms_female_json.zip", "womens-list-a-and-tour-matches", "Women’s List A & Tour Matches", "W-List A", "list_a", "women", 3, "Global", "ICC / National Boards", "a_team"),
)


def run(cache: SnapshotCache, circuits: list[str] | None = None, force: bool = False) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_domestic")
    selected = [b for b in DOMESTIC_BUNDLES if not circuits or b.key in circuits]
    for spec in selected:
        raw = fetch_bytes(spec.url, cache=cache, suffix=".zip", force=force)
        matches = parse_cricsheet_zip_bytes(raw)
        metas, aggs = aggregate_cricsheet_matches(
            matches,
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
    return result
