"""Wave B Adapter: Verified Domestic First-Class, List A & State T20 circuits from Cricsheet open bundles."""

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
    country: str
    governing_body: str
    team_type: str


DOMESTIC_BUNDLES: tuple[DomesticBundleSpec, ...] = (
    DomesticBundleSpec("sheffield_shield", "https://cricsheet.org/downloads/ssh_json.zip", "sheffield-shield", "Sheffield Shield", "Shield", "first_class", "men", "Australia", "Cricket Australia", "domestic_state"),
    DomesticBundleSpec("one_day_cup_aus", "https://cricsheet.org/downloads/odc_json.zip", "australian-one-day-cup", "Australian One-Day Cup", "AUS ODC", "list_a", "men", "Australia", "Cricket Australia", "domestic_state"),
    DomesticBundleSpec("county_championship", "https://cricsheet.org/downloads/cch_json.zip", "county-championship", "County Championship", "County", "first_class", "men", "England", "ECB", "county"),
    DomesticBundleSpec("bob_willis", "https://cricsheet.org/downloads/bwt_json.zip", "bob-willis-trophy", "Bob Willis Trophy", "BWT", "first_class", "men", "England", "ECB", "county"),
    DomesticBundleSpec("one_day_cup_eng", "https://cricsheet.org/downloads/rlc_json.zip", "metro-bank-one-day-cup", "Metro Bank One-Day Cup", "ENG ODC", "list_a", "men", "England", "ECB", "county"),
    DomesticBundleSpec("rhf_trophy", "https://cricsheet.org/downloads/rhf_json.zip", "rachael-heyhoe-flint-trophy", "Rachael Heyhoe Flint Trophy", "RHF", "list_a", "women", "England", "ECB", "county"),
    DomesticBundleSpec("charlotte_edwards", "https://cricsheet.org/downloads/cec_json.zip", "charlotte-edwards-cup", "Charlotte Edwards Cup", "CEC", "domestic_t20", "women", "England", "ECB", "county"),
    DomesticBundleSpec("plunket_shield", "https://cricsheet.org/downloads/pks_json.zip", "plunket-shield", "Plunket Shield", "Plunket", "first_class", "men", "New Zealand", "NZC", "domestic_state"),
    DomesticBundleSpec("smat", "https://cricsheet.org/downloads/sma_json.zip", "syed-mushtaq-ali-trophy", "Syed Mushtaq Ali Trophy (SMAT)", "SMAT", "domestic_t20", "men", "India", "BCCI", "domestic_state"),
    DomesticBundleSpec("ireland_interpro_50", "https://cricsheet.org/downloads/ipo_json.zip", "ireland-inter-provincial-cup", "Cricket Ireland Inter-Provincial Cup", "IRE Cup", "list_a", "men", "Ireland", "Cricket Ireland", "domestic_state"),
    DomesticBundleSpec("ireland_interpro_t20", "https://cricsheet.org/downloads/ipt_json.zip", "ireland-inter-provincial-t20", "Cricket Ireland Inter-Provincial T20", "IRE T20", "domestic_t20", "men", "Ireland", "Cricket Ireland", "domestic_state"),
    DomesticBundleSpec("sl_major_league", "https://cricsheet.org/downloads/mlt_json.zip", "sri-lanka-major-league-tournament", "Sri Lanka Major League Tournament", "SL MLT", "first_class", "men", "Sri Lanka", "SLC", "domestic_state"),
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
            tier_level=2,
            country=spec.country,
            governing_body=spec.governing_body,
            team_type=spec.team_type,
            source_url=spec.url,
        )
        result.competition_seasons.extend(metas)
        result.player_seasons.extend(aggs)
    return result
