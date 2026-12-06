"""Wave A/B Honors Extractor: Extracts verified World Cup, IPL, and WPL winning XIs directly from Cricsheet Finals."""

from __future__ import annotations

from dataclasses import dataclass

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import HonorRecord
from ..normalize import is_valid_cricsheet_hex
from .base import AdapterResult
from .cricsheet_common import parse_cricsheet_zip_bytes


@dataclass(frozen=True, slots=True)
class ChampionshipSpec:
    key: str
    url: str
    honor_type: str
    title_prefix: str


CHAMPIONSHIP_SPECS: tuple[ChampionshipSpec, ...] = (
    ChampionshipSpec("mens_odi_wc", "https://cricsheet.org/downloads/icc_mens_cricket_world_cup_json.zip", "world_cup_winner", "ICC Men’s Cricket World Cup Winner"),
    ChampionshipSpec("mens_t20_wc", "https://cricsheet.org/downloads/icc_mens_t20_world_cup_json.zip", "world_cup_winner", "ICC Men’s T20 World Cup Winner"),
    ChampionshipSpec("womens_odi_wc", "https://cricsheet.org/downloads/icc_womens_cricket_world_cup_json.zip", "world_cup_winner", "ICC Women’s Cricket World Cup Winner"),
    ChampionshipSpec("womens_t20_wc", "https://cricsheet.org/downloads/icc_womens_t20_world_cup_json.zip", "world_cup_winner", "ICC Women’s T20 World Cup Winner"),
    ChampionshipSpec("ipl_titles", "https://cricsheet.org/downloads/ipl_json.zip", "ipl_title", "IPL Champion"),
    ChampionshipSpec("wpl_titles", "https://cricsheet.org/downloads/wpl_json.zip", "wpl_title", "WPL Champion"),
)


def extract_final_winners(matches: list[dict], honor_type: str, title_prefix: str) -> list[HonorRecord]:
    # Group matches by season and identify the Final (explicit stage=='Final' or latest match date)
    by_season: dict[str, list[dict]] = {}
    for m in matches:
        info = m.get("info") or {}
        season = str(info.get("season") or (info.get("dates") or ["0000"])[0][:4])
        by_season.setdefault(season, []).append(m)

    honors: list[HonorRecord] = []
    for season, smatches in sorted(by_season.items()):
        finals = [
            m for m in smatches
            if str((m.get("info") or {}).get("event", {}).get("stage", "")).lower() == "final"
        ]
        if finals:
            final_match = finals[-1]
        else:
            smatches.sort(key=lambda m: ((m.get("info") or {}).get("dates") or [""])[0])
            final_match = smatches[-1]

        info = final_match.get("info") or {}
        outcome = info.get("outcome") or {}
        winner = outcome.get("winner") or outcome.get("eliminator")
        if not winner:
            continue

        dates = info.get("dates") or []
        year = int(str(dates[0])[:4]) if dates and str(dates[0])[:4].isdigit() else None
        registry = (info.get("registry") or {}).get("people") or {}
        roster = (info.get("players") or {}).get(winner) or []

        for pname in roster:
            hex_id = (registry.get(pname) or "").strip().lower()
            if not is_valid_cricsheet_hex(hex_id):
                continue
            honors.append(
                HonorRecord(
                    cricsheet_id=hex_id,
                    player_name=pname,
                    honor_type=honor_type,
                    title=f"{title_prefix} ({year or season})",
                    year=year,
                    team_or_nation=winner,
                    source_id="cricsheet",
                )
            )
    return honors


def run(cache: SnapshotCache, force: bool = False) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_honors")
    for spec in CHAMPIONSHIP_SPECS:
        raw = fetch_bytes(spec.url, cache=cache, suffix=".zip", force=force)
        matches = parse_cricsheet_zip_bytes(raw)
        result.honors.extend(extract_final_winners(matches, spec.honor_type, spec.title_prefix))
    return result
