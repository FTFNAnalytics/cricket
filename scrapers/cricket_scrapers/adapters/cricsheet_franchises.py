"""Wave A Adapter: Complete Cricsheet Franchise T20 & Domestic T20 open JSON bundles (28 leagues)."""

from __future__ import annotations

from dataclasses import dataclass

from ..cache import SnapshotCache
from ..models import CricketFormat, Gender
from .base import AdapterResult
from .cricsheet_common import aggregate_cricsheet_matches, fetch_cricsheet_bytes, parse_cricsheet_zip_bytes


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
    # Tier 1 Apex Franchises (Men's & Women's)
    FranchiseBundleSpec("ipl", "https://cricsheet.org/downloads/ipl_json.zip", "indian-premier-league", "Indian Premier League (IPL)", "IPL", "franchise_t20", "men", 1, "India", "BCCI"),
    FranchiseBundleSpec("wpl", "https://cricsheet.org/downloads/wpl_json.zip", "womens-premier-league", "Women’s Premier League (WPL)", "WPL", "franchise_t20", "women", 1, "India", "BCCI"),
    FranchiseBundleSpec("bbl", "https://cricsheet.org/downloads/bbl_json.zip", "big-bash-league", "Big Bash League (BBL)", "BBL", "franchise_t20", "men", 1, "Australia", "Cricket Australia"),
    FranchiseBundleSpec("wbbl", "https://cricsheet.org/downloads/wbb_json.zip", "womens-big-bash-league", "Women’s Big Bash League (WBBL)", "WBBL", "franchise_t20", "women", 1, "Australia", "Cricket Australia"),
    FranchiseBundleSpec("psl", "https://cricsheet.org/downloads/psl_json.zip", "pakistan-super-league", "Pakistan Super League (PSL)", "PSL", "franchise_t20", "men", 1, "Pakistan", "PCB"),
    FranchiseBundleSpec("cpl", "https://cricsheet.org/downloads/cpl_json.zip", "caribbean-premier-league", "Caribbean Premier League (CPL)", "CPL", "franchise_t20", "men", 1, "West Indies", "CWI"),
    FranchiseBundleSpec("wcpl", "https://cricsheet.org/downloads/wcl_json.zip", "womens-caribbean-premier-league", "Women’s Caribbean Premier League (WCPL)", "WCPL", "franchise_t20", "women", 1, "West Indies", "CWI"),
    FranchiseBundleSpec("sa20", "https://cricsheet.org/downloads/sat_json.zip", "sa20", "SA20", "SA20", "franchise_t20", "men", 1, "South Africa", "CSA"),
    FranchiseBundleSpec("hundred_men", "https://cricsheet.org/downloads/hnd_male_json.zip", "the-hundred", "The Hundred (Men’s)", "Hundred", "franchise_t20", "men", 1, "England", "ECB"),
    FranchiseBundleSpec("hundred_women", "https://cricsheet.org/downloads/hnd_female_json.zip", "the-hundred-women", "The Hundred (Women’s)", "W-Hundred", "franchise_t20", "women", 1, "England", "ECB"),
    FranchiseBundleSpec("ilt20", "https://cricsheet.org/downloads/ilt_json.zip", "ilt20", "International League T20 (ILT20)", "ILT20", "franchise_t20", "men", 1, "UAE", "Emirates Cricket Board"),
    FranchiseBundleSpec("mlc", "https://cricsheet.org/downloads/mlc_json.zip", "major-league-cricket", "Major League Cricket (MLC)", "MLC", "franchise_t20", "men", 1, "United States", "ACE / USA Cricket"),
    # Tier 2 Premier Domestic & Regional Franchises
    FranchiseBundleSpec("t20_blast", "https://cricsheet.org/downloads/ntb_json.zip", "vitality-t20-blast", "Vitality T20 Blast", "Blast", "domestic_t20", "men", 2, "England", "ECB"),
    FranchiseBundleSpec("womens_t20_blast", "https://cricsheet.org/downloads/wtb_json.zip", "womens-t20-blast", "Women’s T20 Blast", "W-Blast", "domestic_t20", "women", 2, "England", "ECB"),
    FranchiseBundleSpec("super_smash_men", "https://cricsheet.org/downloads/ssm_male_json.zip", "super-smash", "Super Smash (Men’s)", "Super Smash", "domestic_t20", "men", 2, "New Zealand", "NZC"),
    FranchiseBundleSpec("super_smash_women", "https://cricsheet.org/downloads/ssm_female_json.zip", "womens-super-smash", "Super Smash (Women’s)", "W-Smash", "domestic_t20", "women", 2, "New Zealand", "NZC"),
    FranchiseBundleSpec("bpl", "https://cricsheet.org/downloads/bpl_json.zip", "bangladesh-premier-league", "Bangladesh Premier League (BPL)", "BPL", "franchise_t20", "men", 2, "Bangladesh", "BCB"),
    FranchiseBundleSpec("lpl", "https://cricsheet.org/downloads/lpl_json.zip", "lanka-premier-league", "Lanka Premier League (LPL)", "LPL", "franchise_t20", "men", 2, "Sri Lanka", "SLC"),
    FranchiseBundleSpec("npl", "https://cricsheet.org/downloads/npl_json.zip", "nepal-premier-league", "Nepal Premier League (NPL)", "NPL", "franchise_t20", "men", 2, "Nepal", "CAN"),
    FranchiseBundleSpec("etpl", "https://cricsheet.org/downloads/etpl_json.zip", "european-t20-premier-league", "European T20 Premier League (ETPL)", "ETPL", "franchise_t20", "men", 2, "Europe", "Cricket Ireland / Scotland / KNCB"),
    FranchiseBundleSpec("fairbreak", "https://cricsheet.org/downloads/frb_json.zip", "fairbreak-invitational", "FairBreak Invitational T20", "FairBreak", "franchise_t20", "women", 2, "Global", "FairBreak / ICC"),
    FranchiseBundleSpec("msl", "https://cricsheet.org/downloads/msl_json.zip", "mzansi-super-league", "Mzansi Super League (MSL)", "MSL", "franchise_t20", "men", 2, "South Africa", "CSA"),
    FranchiseBundleSpec("csa_t20", "https://cricsheet.org/downloads/ctc_json.zip", "csa-t20-challenge", "CSA T20 Challenge", "CSA T20", "domestic_t20", "men", 2, "South Africa", "CSA"),
    FranchiseBundleSpec("pro20", "https://cricsheet.org/downloads/pro20_json.zip", "csa-pro20-series", "CSA Pro20 Series", "Pro20", "domestic_t20", "men", 2, "South Africa", "CSA"),
    FranchiseBundleSpec("blz", "https://cricsheet.org/downloads/blz_json.zip", "womens-t20-blaze", "West Indies Women’s T20 Blaze", "T20 Blaze", "domestic_t20", "women", 2, "West Indies", "CWI"),
    FranchiseBundleSpec("wsl", "https://cricsheet.org/downloads/wsl_json.zip", "womens-cricket-super-league", "Women’s Cricket Super League (KSL)", "KSL", "franchise_t20", "women", 2, "England", "ECB"),
    FranchiseBundleSpec("wtc", "https://cricsheet.org/downloads/wtc_json.zip", "womens-t20-challenge", "Women’s T20 Challenge", "W-T20C", "franchise_t20", "women", 2, "India", "BCCI"),
    FranchiseBundleSpec("sl_mct", "https://cricsheet.org/downloads/mct_json.zip", "sri-lanka-major-clubs-t20", "Sri Lanka Major Clubs T20 Tournament", "SL MCT", "domestic_t20", "men", 2, "Sri Lanka", "SLC"),
)


def run(
    cache: SnapshotCache,
    leagues: list[str] | None = None,
    force: bool = False,
    refresh: bool = False,
) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_franchises")
    selected = [b for b in FRANCHISE_BUNDLES if not leagues or b.key in leagues]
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
            country=spec.country,
            governing_body=spec.governing_body,
            team_type="franchise" if spec.cricket_format == "franchise_t20" else "county",
            source_url=spec.url,
        )
        result.competition_seasons.extend(metas)
        result.player_seasons.extend(aggs)
    return result
