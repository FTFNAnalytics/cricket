"""Wave C Adapter: Dedicated enrichment & franchise crossover tagging for 90+ ICC Associate Nations."""

from __future__ import annotations

from typing import Any

from ..models import PersonRecord, PlayerSeasonAggregate
from .base import AdapterResult

# 95+ ICC Associate Nations (strictly excluding the 12 ICC Full Members)
ASSOCIATE_TEAM_CODES: dict[str, str] = {
    "Argentina": "ARG",
    "Austria": "AUT",
    "Bahamas": "BAH",
    "Bahrain": "BHR",
    "Belgium": "BEL",
    "Belize": "BLZ",
    "Bermuda": "BER",
    "Bhutan": "BHU",
    "Botswana": "BOT",
    "Brazil": "BRA",
    "Bulgaria": "BUL",
    "Cambodia": "CAM",
    "Cameroon": "CMR",
    "Canada": "CAN",
    "Cayman Islands": "CAY",
    "Chile": "CHI",
    "China": "CHN",
    "Cook Islands": "COK",
    "Costa Rica": "CRC",
    "Croatia": "CRO",
    "Cyprus": "CYP",
    "Czech Republic": "CZE",
    "Denmark": "DEN",
    "Estonia": "EST",
    "Eswatini": "ESW",
    "Falkland Islands": "FLK",
    "Fiji": "FIJ",
    "Finland": "FIN",
    "France": "FRA",
    "Gambia": "GAM",
    "Germany": "GER",
    "Ghana": "GHA",
    "Gibraltar": "GIB",
    "Greece": "GRE",
    "Guernsey": "GUE",
    "Hong Kong": "HKG",
    "Hungary": "HUN",
    "Indonesia": "IDN",
    "Iran": "IRN",
    "Isle of Man": "IOM",
    "Israel": "ISR",
    "Italy": "ITA",
    "Ivory Coast": "CIV",
    "Japan": "JPN",
    "Jersey": "JER",
    "Kenya": "KEN",
    "Kuwait": "KUW",
    "Lesotho": "LES",
    "Luxembourg": "LUX",
    "Malawi": "MAW",
    "Malaysia": "MAL",
    "Maldives": "MDV",
    "Mali": "MLI",
    "Malta": "MLT",
    "Mexico": "MEX",
    "Mongolia": "MGL",
    "Mozambique": "MOZ",
    "Myanmar": "MYA",
    "Namibia": "NAM",
    "Nepal": "NEP",
    "Netherlands": "NED",
    "Nigeria": "NGA",
    "Norway": "NOR",
    "Oman": "OMA",
    "Panama": "PAN",
    "Papua New Guinea": "PNG",
    "Peru": "PER",
    "Philippines": "PHI",
    "Portugal": "POR",
    "Qatar": "QAT",
    "Romania": "ROU",
    "Rwanda": "RWA",
    "Saint Helena": "SHN",
    "St Helena": "SHN",
    "Samoa": "SAM",
    "Saudi Arabia": "KSA",
    "Scotland": "SCO",
    "Serbia": "SRB",
    "Seychelles": "SEY",
    "Sierra Leone": "SLE",
    "Singapore": "SIN",
    "Slovenia": "SVN",
    "South Korea": "KOR",
    "Spain": "ESP",
    "Suriname": "SUR",
    "Swaziland": "ESW",
    "Sweden": "SWE",
    "Switzerland": "SUI",
    "Tajikistan": "TJK",
    "Tanzania": "TAN",
    "Thailand": "THA",
    "Timor-Leste": "TIM",
    "Turkey": "TUR",
    "Turks and Caicos Island": "TCA",
    "Turks and Caicos Islands": "TCA",
    "Uganda": "UGA",
    "United Arab Emirates": "UAE",
    "United States": "USA",
    "United States of America": "USA",
    "Uzbekistan": "UZB",
    "Vanuatu": "VAN",
    "Zambia": "ZAM",
}


def identify_associate_breakthroughs(
    aggregates: list[PlayerSeasonAggregate],
) -> list[dict[str, object]]:
    """
    Identify players with verified Associate international appearances who also earned
    Tier-1/Tier-2 franchise T20 stints (IPL, BBL, PSL, CPL, SA20, ILT20, MLC, The Hundred, BPL, LPL).
    """
    assoc_teams: dict[str, set[str]] = {}
    franchise_leagues: dict[str, set[str]] = {}
    names: dict[str, str] = {}

    for agg in aggregates:
        key = agg.cricsheet_id or agg.player_name
        names[key] = agg.player_name
        if agg.format in {"t20i", "odi"} and agg.team_name in ASSOCIATE_TEAM_CODES:
            assoc_teams.setdefault(key, set()).add(ASSOCIATE_TEAM_CODES[agg.team_name])
        if agg.format == "franchise_t20":
            franchise_leagues.setdefault(key, set()).add(agg.competition_slug)

    breakthroughs: list[dict[str, object]] = []
    for key, codes in sorted(assoc_teams.items()):
        leagues = sorted(franchise_leagues.get(key, set()))
        if leagues:
            breakthroughs.append(
                {
                    "cricsheet_id": key if len(key) == 8 else None,
                    "player_name": names[key],
                    "associate_codes": sorted(codes),
                    "franchise_leagues": leagues,
                }
            )
    return breakthroughs


def build_associate_records(aggregates: list[PlayerSeasonAggregate]) -> AdapterResult:
    found = identify_associate_breakthroughs(aggregates)
    people = [
        PersonRecord(
            full_name=str(item["player_name"]),
            source_id="cricsheet",
            cricsheet_id=item["cricsheet_id"] if isinstance(item["cricsheet_id"], str) else None,
            national_team_codes=list(item["associate_codes"]),  # type: ignore[arg-type]
        )
        for item in found
    ]
    return AdapterResult(adapter_name="associate_nations", people=people)


def sync_associate_nations(loader: Any) -> dict[str, int]:
    """
    Deterministically sync Associate Nation team codes for Wikidata/Cricsheet Associate players
    lacking national_team_codes (zero fabricated match rows) and return live coverage metrics.
    """
    return loader.sync_associate_national_team_codes(ASSOCIATE_TEAM_CODES)
