"""Wave A Adapter: Cricsheet Franchise T20 & Domestic T20 bundles (IPL, WPL, BBL, WBBL, PSL, CPL, SA20, Hundred, ILT20, MLC, Blast, Super Smash, BPL, LPL)."""

from __future__ import annotations

from dataclasses import dataclass

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import CricketFormat, Gender
from .base import AdapterResult
from .cricsheet_common import aggregate_cricsheet_matches, parse_cricsheet_zip_bytes


@dataclass(frozen=True, slots=True)
class FranchiseBundleSpec:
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


FRANCHISE_BUNDLES: tuple[FranchiseBundleSpec, ...] = (
    FranchiseBundleSpec("ipl", "https://cricsheet.org/downloads/ipl_json.zip", "indian-premier-league", "Indian Premier League (IPL)", "IPL", "franchise_t20", "men", 1, "India", "BCCI"),
    FranchiseBundleSpec("wpl", "https://cricsheet.org/downloads/wpl_json.zip", "womens-premier-league", "Women’s Premier League (WPL)", "WPL", "franchise_t20", "women", 1, "India", "BCCI"),
    FranchiseBundleSpec("bbl", "https://cricsheet.org/downloads/bbl_json.zip", "big-bash-league", "Big Bash League (BBL)", "BBL", "franchise_t20", "men", 1, "Australia", "Cricket Australia"),
    FranchiseBundleSpec("wbbl", "https://cricsheet.org/downloads/wbbl_json.zip", "womens-big-bash-league", "Women’s Big Bash League (WBBL)", "WBBL", "franchise_t20", "women", 1, "Australia", "Cricket Australia"),
    FranchiseBundleSpec("psl", "https://cricsheet.org/downloads/psl_json.zip", "pakistan-super-league", "Pakistan Super League (PSL)", "PSL", "franchise_t20", "men", 1, "Pakistan", "PCB"),
    FranchiseBundleSpec("cpl", "https://cricsheet.org/downloads/cpl_json.zip", "caribbean-premier-league", "Caribbean Premier League (CPL)", "CPL", "franchise_t20", "men", 1, "West Indies", "CWI"),
    FranchiseBundleSpec("sa20", "https://cricsheet.org/downloads/sat_json.zip", "sa20", "SA20", "SA20", "franchise_t20", "men", 1, "South Africa", "CSA"),
    FranchiseBundleSpec("hundred_men", "https://cricsheet.org/downloads/hnd_male_json.zip", "the-hundred", "The Hundred (Men’s & Women’s)", "Hundred", "franchise_t20", "men", 1, "England", "ECB"),
    FranchiseBundleSpec("hundred_women", "https://cricsheet.org/downloads/hnd_female_json.zip", "the-hundred", "The Hundred (Men’s & Women’s)", "Hundred", "franchise_t20", "women", 1, "England", "ECB"),
    FranchiseBundleSpec("ilt20", "https://cricsheet.org/downloads/ilt_json.zip", "ilt20", "International League T20 (ILT20)", "ILT20", "franchise_t20", "men", 1, "UAE", "Emirates Cricket Board"),
    FranchiseBundleSpec("mlc", "https://cricsheet.org/downloads/mlc_json.zip", "major-league-cricket", "Major League Cricket (MLC)", "MLC", "franchise_t20", "men", 1, "United States", "ACE / USA Cricket"),
    FranchiseBundleSpec("t20_blast", "https://cricsheet.org/downloads/ntb_json.zip", "vitality-t20-blast", "Vitality T20 Blast", "Blast", "domestic_t20", "men", 2, "England", "ECB"),
    FranchiseBundleSpec("super_smash", "https://cricsheet.org/downloads/ssm_json.zip", "super-smash", "Super Smash", "Super Smash", "domestic_t20", "men", 2, "New Zealand", "NZC"),
    FranchiseBundleSpec("bpl", "https://cricsheet.org/downloads/bpl_json.zip", "bangladesh-premier-league", "Bangladesh Premier League (BPL)", "BPL", "franchise_t20", "men", 2, "Bangladesh", "BCB"),
    FranchiseBundleSpec("lpl", "https://cricsheet.org/downloads/lpl_json.zip", "lanka-premier-league", "Lanka Premier League (LPL)", "LPL", "franchise_t20", "men", 2, "Sri Lanka", "SLC"),
)


def run(cache: SnapshotCache, leagues: list[str] | None = None, force: bool = False) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_franchises")
    selected = [b for b in FRANCHISE_BUNDLES if not leagues or b.key in leagues]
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
            team_type="franchise" if spec.cricket_format == "franchise_t20" else "county",
            source_url=spec.url,
        )
        result.competition_seasons.extend(metas)
        result.player_seasons.extend(aggs)
    return result
