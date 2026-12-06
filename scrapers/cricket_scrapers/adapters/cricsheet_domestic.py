"""Wave B Adapter: Domestic First-Class, List A & State T20 circuits from Cricsheet open bundles."""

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
    DomesticBundleSpec("county_championship", "https://cricsheet.org/downloads/cch_json.zip", "county-championship", "County Championship", "County", "first_class", "men", "England", "ECB", "county"),
    DomesticBundleSpec("bob_willis", "https://cricsheet.org/downloads/bwt_json.zip", "bob-willis-trophy", "Bob Willis Trophy", "BWT", "first_class", "men", "England", "ECB", "county"),
    DomesticBundleSpec("one_day_cup_eng", "https://cricsheet.org/downloads/rlc_json.zip", "metro-bank-one-day-cup", "Metro Bank One-Day Cup", "One-Day Cup", "list_a", "men", "England", "ECB", "county"),
    DomesticBundleSpec("plunket_shield", "https://cricsheet.org/downloads/pks_json.zip", "plunket-shield", "Plunket Shield", "Plunket", "first_class", "men", "New Zealand", "NZC", "domestic_state"),
    DomesticBundleSpec("csa_4day", "https://cricsheet.org/downloads/csa_json.zip", "csa-4-day-series", "CSA 4-Day Domestic Series", "CSA 4-Day", "first_class", "men", "South Africa", "CSA", "domestic_state"),
    DomesticBundleSpec("smat", "https://cricsheet.org/downloads/sma_json.zip", "syed-mushtaq-ali-trophy", "Syed Mushtaq Ali Trophy (SMAT)", "SMAT", "domestic_t20", "men", "India", "BCCI", "domestic_state"),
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
