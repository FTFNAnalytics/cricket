"""Shared Cricsheet v1.1.0 JSON match aggregator into verified PlayerSeasonAggregate rows."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from ..models import CompetitionSeasonMeta, CricketFormat, Gender, PlayerSeasonAggregate
from ..normalize import is_valid_cricsheet_hex, slugify

NON_BOWLER_DISMISSALS = {"run out", "retired hurt", "retired out", "obstructing the field", "handled the ball", "timed out"}


def _extract_season_year(season_label: str, dates: list[str]) -> int:
    digits = "".join(ch for ch in str(season_label)[:4] if ch.isdigit())
    if len(digits) == 4:
        return int(digits)
    if dates:
        return int(str(dates[0])[:4])
    return 2024


def aggregate_cricsheet_matches(
    matches: list[dict[str, Any]],
    *,
    competition_slug: str,
    competition_name: str,
    short_name: str,
    cricket_format: CricketFormat,
    gender: Gender,
    tier_level: int,
    country: str,
    governing_body: str,
    team_type: str,
    source_url: str,
) -> tuple[list[CompetitionSeasonMeta], list[PlayerSeasonAggregate]]:
    """
    Aggregate Cricsheet v1.1.0 ball-by-ball JSON match objects into per-player, per-season, per-team
    batting, bowling, and fielding statistics anchored on info.registry.people hex IDs.
    """
    aggregates: dict[tuple[str, str, str], PlayerSeasonAggregate] = {}
    season_matches: dict[str, int] = {}
    season_players: dict[str, set[str]] = {}
    season_start_years: dict[str, int] = {}

    for match in matches:
        info = match.get("info") or {}
        season_label = str(info.get("season") or (info.get("dates") or ["2024"])[0][:4])
        start_year = _extract_season_year(season_label, info.get("dates") or [])
        season_matches[season_label] = season_matches.get(season_label, 0) + 1
        season_start_years[season_label] = start_year
        season_players.setdefault(season_label, set())

        registry: dict[str, str] = (info.get("registry") or {}).get("people") or {}
        players_by_team: dict[str, list[str]] = info.get("players") or {}

        # Map each player in this match to their team & register match appearance
        player_team_map: dict[str, str] = {}
        for team_name, roster in players_by_team.items():
            t_slug = slugify(team_name)
            for pname in roster:
                player_team_map[pname] = team_name
                hex_id = (registry.get(pname) or "").strip().lower()
                valid_hex = hex_id if is_valid_cricsheet_hex(hex_id) else None
                key_player = valid_hex or pname
                season_players[season_label].add(key_player)
                agg_key = (key_player, season_label, t_slug)
                if agg_key not in aggregates:
                    aggregates[agg_key] = PlayerSeasonAggregate(
                        cricsheet_id=valid_hex,
                        player_name=pname,
                        team_slug=t_slug,
                        team_name=team_name,
                        team_type=team_type,
                        team_country=country,
                        competition_slug=competition_slug,
                        season_label=season_label,
                        season_start_year=start_year,
                        format=cricket_format,
                        source_id="cricsheet",
                        source_url=source_url,
                    )
                aggregates[agg_key].matches += 1

        # Track per-innings batting and bowling tallies to derive 50s, 100s, highest score, and 5-fers
        for innings in match.get("innings") or []:
            bat_runs: dict[str, int] = {}
            bat_balls: dict[str, int] = {}
            bat_out: set[str] = set()
            bowl_wkts: dict[str, int] = {}

            for over in innings.get("overs") or []:
                for delivery in over.get("deliveries") or []:
                    batter = delivery.get("batter")
                    bowler = delivery.get("bowler")
                    runs = delivery.get("runs") or {}
                    extras = delivery.get("extras") or {}

                    if batter:
                        bat_runs[batter] = bat_runs.get(batter, 0) + int(runs.get("batter", 0))
                        if "wides" not in extras:
                            bat_balls[batter] = bat_balls.get(batter, 0) + 1

                    if bowler and bowler in player_team_map:
                        b_team = player_team_map[bowler]
                        b_hex = (registry.get(bowler) or "").strip().lower()
                        b_key = (b_hex if is_valid_cricsheet_hex(b_hex) else bowler, season_label, slugify(b_team))
                        if b_key in aggregates:
                            agg = aggregates[b_key]
                            if "wides" not in extras and "noballs" not in extras:
                                agg.balls_bowled += 1
                            conceded = int(runs.get("batter", 0)) + int(extras.get("wides", 0)) + int(extras.get("noballs", 0))
                            agg.runs_conceded += conceded

                    for wkt in delivery.get("wickets") or []:
                        kind = (wkt.get("kind") or "").lower()
                        out_player = wkt.get("player_out")
                        if out_player:
                            bat_out.add(out_player)
                        if bowler and kind not in NON_BOWLER_DISMISSALS:
                            bowl_wkts[bowler] = bowl_wkts.get(bowler, 0) + 1
                        for fielder in wkt.get("fielders") or []:
                            fname = fielder.get("name")
                            if fname and fname in player_team_map:
                                f_hex = (registry.get(fname) or "").strip().lower()
                                f_key = (f_hex if is_valid_cricsheet_hex(f_hex) else fname, season_label, slugify(player_team_map[fname]))
                                if f_key in aggregates:
                                    if kind in {"caught", "caught and bowled"}:
                                        aggregates[f_key].catches += 1
                                    elif kind == "stumped":
                                        aggregates[f_key].stumpings += 1

            # Commit innings batting stats
            batted_players = set(bat_runs.keys()) | set(bat_balls.keys()) | bat_out
            for pname in batted_players:
                if pname not in player_team_map:
                    continue
                p_hex = (registry.get(pname) or "").strip().lower()
                p_key = (p_hex if is_valid_cricsheet_hex(p_hex) else pname, season_label, slugify(player_team_map[pname]))
                if p_key not in aggregates:
                    continue
                agg = aggregates[p_key]
                r_score = bat_runs.get(pname, 0)
                not_out = pname not in bat_out
                agg.innings_batted += 1
                agg.runs += r_score
                agg.balls_faced += bat_balls.get(pname, 0)
                if not not_out:
                    agg.dismissals += 1
                if r_score > agg.highest_score or (r_score == agg.highest_score and not_out):
                    agg.highest_score = r_score
                    agg.highest_not_out = not_out
                if r_score >= 100:
                    agg.hundreds += 1
                elif r_score >= 50:
                    agg.fifties += 1

            # Commit innings bowling wickets & 5-fers
            for bname, w_count in bowl_wkts.items():
                if bname not in player_team_map:
                    continue
                b_hex = (registry.get(bname) or "").strip().lower()
                b_key = (b_hex if is_valid_cricsheet_hex(b_hex) else bname, season_label, slugify(player_team_map[bname]))
                if b_key not in aggregates:
                    continue
                agg = aggregates[b_key]
                agg.wickets += w_count
                if w_count >= 5:
                    agg.five_wickets += 1

    metas = [
        CompetitionSeasonMeta(
            competition_slug=competition_slug,
            competition_name=competition_name,
            short_name=short_name,
            format=cricket_format,
            gender=gender,
            tier_level=tier_level,
            country=country,
            governing_body=governing_body,
            season_label=s_label,
            season_start_year=season_start_years[s_label],
            coverage_status="full_stats",
            source_id="cricsheet",
            source_url=source_url,
            matches_tracked=m_count,
            players_tracked=len(season_players[s_label]),
        )
        for s_label, m_count in sorted(season_matches.items())
    ]

    return metas, list(aggregates.values())


def parse_cricsheet_zip_bytes(zip_bytes: bytes) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in zf.namelist():
            if not name.endswith(".json"):
                continue
            matches.append(json.loads(zf.read(name).decode("utf-8")))
    return matches
