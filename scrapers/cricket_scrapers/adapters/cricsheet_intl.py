"""Wave A Adapter: Cricsheet Men's & Women's International & Associate bundles (Test, ODI, T20I, IT20) + Cap Honors."""

from __future__ import annotations

from dataclasses import dataclass

from ..cache import SnapshotCache
from ..models import CricketFormat, Gender, HonorRecord
from .base import AdapterResult
from .cricsheet_common import aggregate_cricsheet_matches, fetch_cricsheet_bytes, parse_cricsheet_zip_bytes


@dataclass(frozen=True, slots=True)
class IntlBundleSpec:
    key: str
    url: str
    competition_slug: str
    competition_name: str
    short_name: str
    cricket_format: CricketFormat
    gender: Gender
    tier_level: int
    honor_type: str | None


INTL_BUNDLES: tuple[IntlBundleSpec, ...] = (
    IntlBundleSpec("tests_male", "https://cricsheet.org/downloads/tests_male_json.zip", "icc-world-test-championship", "ICC Test Matches & World Test Championship", "Test", "test", "men", 1, "test_cap"),
    IntlBundleSpec("tests_female", "https://cricsheet.org/downloads/tests_female_json.zip", "womens-test-cricket", "Women’s International Test Cricket", "W-Test", "test", "women", 1, "test_cap"),
    IntlBundleSpec("odis_male", "https://cricsheet.org/downloads/odis_male_json.zip", "icc-odi-international", "ICC Men’s One-Day Internationals & World Cup", "ODI", "odi", "men", 1, "odi_cap"),
    IntlBundleSpec("odis_female", "https://cricsheet.org/downloads/odis_female_json.zip", "womens-odi-international", "ICC Women’s One-Day Internationals & World Cup", "W-ODI", "odi", "women", 1, "odi_cap"),
    IntlBundleSpec("t20s_male", "https://cricsheet.org/downloads/t20s_male_json.zip", "icc-t20-international", "ICC Men’s T20 Internationals & T20 World Cup", "T20I", "t20i", "men", 1, "t20i_cap"),
    IntlBundleSpec("t20s_female", "https://cricsheet.org/downloads/t20s_female_json.zip", "womens-t20-international", "ICC Women’s T20 Internationals & World Cup", "W-T20I", "t20i", "women", 1, "t20i_cap"),
    IntlBundleSpec("it20s_male", "https://cricsheet.org/downloads/it20s_male_json.zip", "icc-associate-t20i-and-cwc-league-2", "ICC Associate & Emerging T20 Internationals (Men’s)", "Assoc-T20", "t20i", "men", 2, None),
    IntlBundleSpec("it20s_female", "https://cricsheet.org/downloads/it20s_female_json.zip", "womens-associate-t20i", "ICC Associate & Emerging T20 Internationals (Women’s)", "W-Assoc-T20", "t20i", "women", 2, None),
)


def derive_cap_honors(aggregates, honor_type: str, label: str) -> list[HonorRecord]:
    earliest: dict[tuple[str, str], tuple[str, int]] = {}
    for agg in aggregates:
        if not agg.cricsheet_id:
            continue
        k = (agg.cricsheet_id, agg.team_name)
        prev = earliest.get(k)
        if prev is None or agg.season_start_year < prev[1]:
            earliest[k] = (agg.player_name, agg.season_start_year)

    return [
        HonorRecord(
            cricsheet_id=hex_id,
            player_name=pname,
            honor_type=honor_type,
            title=f"{team_name} {label} Cap",
            year=debut_year,
            team_or_nation=team_name,
            source_id="cricsheet",
        )
        for (hex_id, team_name), (pname, debut_year) in earliest.items()
    ]


def run(
    cache: SnapshotCache,
    bundles: list[str] | None = None,
    force: bool = False,
    refresh: bool = False,
) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_intl")
    selected = [b for b in INTL_BUNDLES if not bundles or b.key in bundles]
    for spec in selected:
        raw = fetch_cricsheet_bytes(spec.url, cache=cache, suffix=".zip", force=force, refresh=refresh)
        matches = parse_cricsheet_zip_bytes(raw)
        metas, aggs = aggregate_cricsheet_matches(
            matches,
            competition_slug=spec.competition_slug,
            competition_name=spec.competition_name,
            short_name=spec.short_name,
            cricket_format=spec.cricket_format,
            gender=spec.gender,
            tier_level=spec.tier_level,
            country="Global",
            governing_body="ICC",
            team_type="national_team",
            source_url=spec.url,
        )
        result.competition_seasons.extend(metas)
        result.player_seasons.extend(aggs)
        if spec.honor_type:
            result.honors.extend(derive_cap_honors(aggs, spec.honor_type, spec.short_name))
    return result
