"""Wave C Adapter: Dedicated enrichment & franchise crossover tagging for ICC Associate Nations."""

from __future__ import annotations

from ..models import PersonRecord, PlayerSeasonAggregate
from .base import AdapterResult

ASSOCIATE_TEAM_CODES: dict[str, str] = {
    "Nepal": "NEP",
    "United States of America": "USA",
    "United States": "USA",
    "Canada": "CAN",
    "Scotland": "SCO",
    "Netherlands": "NED",
    "Namibia": "NAM",
    "United Arab Emirates": "UAE",
    "Oman": "OMA",
    "Papua New Guinea": "PNG",
    "Singapore": "SIN",
    "Jersey": "JER",
    "Uganda": "UGA",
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
