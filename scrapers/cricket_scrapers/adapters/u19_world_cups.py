"""Wave B Adapter: Men's & Women's ICC U19 World Cup squad & cohort parser (1998-present)."""

from __future__ import annotations

from typing import Any

from ..models import CompetitionSeasonMeta, Gender, HonorRecord, PlayerSeasonAggregate
from ..normalize import slugify
from .base import AdapterResult


def parse_u19_squad_payload(
    year: int,
    squads: list[dict[str, Any]],
    gender: Gender = "men",
    source_url: str = "https://www.icc-cricket.com",
) -> AdapterResult:
    """
    Parse structured ICC U19 World Cup squad records into verified roster_only / matchday_sheets
    stints and U19 World Cup honors without fabricating missing batting/bowling totals.
    """
    comp_slug = "icc-u19-world-cup" if gender == "men" else "icc-womens-u19-t20-world-cup"
    comp_name = (
        "ICC Under-19 Cricket World Cup" if gender == "men" else "ICC Women’s U19 T20 World Cup"
    )
    fmt = "list_a" if gender == "men" else "t20i"

    aggs: list[PlayerSeasonAggregate] = []
    honors: list[HonorRecord] = []
    player_count = 0

    for squad in squads:
        nation = str(squad["nation"])
        team_name = f"{nation} U19"
        team_slug = slugify(team_name)
        for member in squad.get("players") or []:
            pname = str(member["name"]).strip()
            hex_id = member.get("cricsheet_id")
            matches = int(member.get("matches", 0))
            runs = int(member.get("runs", 0))
            wickets = int(member.get("wickets", 0))
            player_count += 1

            aggs.append(
                PlayerSeasonAggregate(
                    cricsheet_id=hex_id,
                    player_name=pname,
                    team_slug=team_slug,
                    team_name=team_name,
                    team_type="u19_team",
                    team_country=nation,
                    competition_slug=comp_slug,
                    season_label=str(year),
                    season_start_year=year,
                    format=fmt,
                    matches=matches,
                    runs=runs,
                    wickets=wickets,
                    source_id="icc_official",
                    source_url=source_url,
                )
            )
            honors.append(
                HonorRecord(
                    cricsheet_id=hex_id,
                    player_name=pname,
                    honor_type="u19_world_cup",
                    title=f"{year} {comp_name} Squad",
                    year=year,
                    team_or_nation=team_name,
                    source_id="icc_official",
                )
            )

    coverage = "matchday_sheets" if any(a.matches > 0 for a in aggs) else "roster_only"
    meta = CompetitionSeasonMeta(
        competition_slug=comp_slug,
        competition_name=comp_name,
        short_name="U19 WC" if gender == "men" else "W-U19 WC",
        format=fmt,
        gender=gender,
        tier_level=3,
        country="Global",
        governing_body="ICC",
        season_label=str(year),
        season_start_year=year,
        coverage_status=coverage,
        source_id="icc_official",
        source_url=source_url,
        players_tracked=player_count,
    )

    return AdapterResult(
        adapter_name="u19_world_cups",
        competition_seasons=[meta],
        player_seasons=aggs,
        honors=honors,
    )
