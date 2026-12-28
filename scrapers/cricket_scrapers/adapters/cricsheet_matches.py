"""M12 Adapter: Extract match summaries & venue player stats from cached Cricsheet v1.1.0 JSON zips (CC-BY 4.0).

Zero fabricated rows, zero network requests when `.raw_cache/` is warm, and exact match-ID deduplication
matching `cricsheet_domestic.py`. Populates `matches`, `venue_player_stats`, `mv_venue_summary`, and
`mv_team_rivalries`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import json
from typing import Any

from ..cache import SnapshotCache
from ..models import CricketFormat, Gender
from ..normalize import is_valid_cricsheet_hex, slugify
from .cricsheet_common import NON_BOWLER_DISMISSALS, _extract_season_year, fetch_cricsheet_bytes
from .cricsheet_domestic import (
    COMPOSITE_DOMESTIC_BUNDLES,
    SPECIFIC_DOMESTIC_BUNDLES,
    classify_composite_match,
    parse_zip_matches_with_ids,
)
from .cricsheet_franchises import FRANCHISE_BUNDLES
from .cricsheet_intl import INTL_BUNDLES


@dataclass(slots=True)
class MatchSummaryRecord:
    cricsheet_match_id: str
    competition_slug: str
    cricket_format: CricketFormat
    gender: Gender
    season_label: str
    season_start_year: int
    match_date: date
    venue_name: str | None
    venue_city: str | None
    team_a_slug: str
    team_b_slug: str
    toss_winner_slug: str | None
    toss_decision: str | None
    winner_slug: str | None
    result_type: str  # 'win' | 'tie' | 'draw' | 'no_result'
    margin_text: str | None
    player_of_match_hex: str | None
    innings_scores: list[dict[str, Any]] = field(default_factory=list)
    source_url: str = ""


@dataclass(slots=True)
class VenuePlayerStatRecord:
    venue_name: str
    cricsheet_hex: str
    matches: int = 0
    runs: int = 0
    balls_faced: int = 0
    highest_score: int | None = None
    hundreds: int = 0
    fifties: int = 0
    wickets: int = 0
    balls_bowled: int = 0
    runs_conceded: int = 0
    five_wickets: int = 0


@dataclass(slots=True)
class CricsheetMatchesResult:
    matches: list[MatchSummaryRecord] = field(default_factory=list)
    venue_player_stats: list[VenuePlayerStatRecord] = field(default_factory=list)
    skipped_invalid: int = 0


def _format_overs(legal_balls: int, balls_per_over: int) -> str:
    bpo = balls_per_over if balls_per_over > 0 else 6
    return f"{legal_balls // bpo}.{legal_balls % bpo}"


def _extract_outcome(outcome: dict[str, Any], team_slug_map: dict[str, str]) -> tuple[str | None, str, str | None]:
    winner_name = outcome.get("winner")
    if isinstance(winner_name, str) and winner_name.strip():
        w_slug = team_slug_map.get(winner_name.strip()) or slugify(winner_name)
        by = outcome.get("by") or {}
        margin: str | None = None
        if isinstance(by, dict):
            if by.get("innings"):
                inn = int(by["innings"])
                parts = [f"an innings" if inn == 1 else f"{inn} innings"]
                if by.get("runs"):
                    r = int(by["runs"])
                    parts.append(f"{r} {'run' if r == 1 else 'runs'}")
                margin = " and ".join(parts)
            elif by.get("runs"):
                r = int(by["runs"])
                margin = f"{r} {'run' if r == 1 else 'runs'}"
            elif by.get("wickets"):
                wk = int(by["wickets"])
                margin = f"{wk} {'wicket' if wk == 1 else 'wickets'}"
        return w_slug, "win", margin

    res = str(outcome.get("result") or "").strip().lower()
    if res == "tie":
        elim = outcome.get("eliminator")
        if isinstance(elim, str) and elim.strip():
            return team_slug_map.get(elim.strip()) or slugify(elim), "tie", "Super Over"
        return None, "tie", None
    if res == "draw":
        return None, "draw", None
    return None, "no_result", None


def _parse_match_date(info: dict[str, Any]) -> date | None:
    dates = info.get("dates") or []
    if not dates:
        return None
    raw = str(dates[0]).strip()[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def extract_all_cached_matches(cache: SnapshotCache) -> CricsheetMatchesResult:
    """Parse all cached Cricsheet zips in canonical precedence order with zero duplicate match IDs."""
    result = CricsheetMatchesResult()
    seen_match_ids: set[str] = set()
    vps_map: dict[tuple[str, str], VenuePlayerStatRecord] = {}

    bundles: list[tuple[str, str, str, CricketFormat, Gender, bool]] = []
    for s in INTL_BUNDLES:
        bundles.append((s.key, s.url, s.competition_slug, s.cricket_format, s.gender, False))
    for s in FRANCHISE_BUNDLES:
        bundles.append((s.key, s.url, s.competition_slug, s.cricket_format, s.gender, False))
    for s in SPECIFIC_DOMESTIC_BUNDLES:
        bundles.append((s.key, s.url, s.competition_slug, s.cricket_format, s.gender, False))
    for s in COMPOSITE_DOMESTIC_BUNDLES:
        bundles.append((s.key, s.url, s.competition_slug, s.cricket_format, s.gender, True))

    for b_key, url, comp_slug, fmt, gender, is_composite in bundles:
        raw = cache.get(url, suffix=".zip")
        if raw is None:
            raw = fetch_cricsheet_bytes(url, cache=cache, suffix=".zip", force=False, refresh=False)
        items = parse_zip_matches_with_ids(raw, exclude_ids=seen_match_ids)
        for match_id, match in items:
            if match_id in seen_match_ids:
                continue
            seen_match_ids.add(match_id)

            info = match.get("info") or {}
            teams_list = [str(t).strip() for t in (info.get("teams") or []) if str(t).strip()]
            match_dt = _parse_match_date(info)
            if len(teams_list) != 2 or teams_list[0] == teams_list[1] or match_dt is None:
                result.skipped_invalid += 1
                continue

            if is_composite:
                tgt = classify_composite_match(b_key, match)
                eff_comp_slug = tgt.competition_slug
                eff_fmt = tgt.cricket_format
                eff_gender = tgt.gender
            else:
                eff_comp_slug = comp_slug
                eff_fmt = fmt
                eff_gender = gender

            season_label = str(info.get("season") or str(match_dt.year))
            start_year = _extract_season_year(season_label, info.get("dates") or [match_dt.isoformat()])
            venue_name_raw = info.get("venue")
            venue_name = str(venue_name_raw).strip() if isinstance(venue_name_raw, str) and venue_name_raw.strip() else None
            venue_city_raw = info.get("city")
            venue_city = str(venue_city_raw).strip() if isinstance(venue_city_raw, str) and venue_city_raw.strip() else None

            team_slug_map = {t: slugify(t) for t in teams_list}
            team_a_slug = team_slug_map[teams_list[0]]
            team_b_slug = team_slug_map[teams_list[1]]
            if team_a_slug == team_b_slug:
                result.skipped_invalid += 1
                continue

            toss = info.get("toss") or {}
            toss_winner_raw = toss.get("winner") if isinstance(toss, dict) else None
            toss_winner_slug = team_slug_map.get(str(toss_winner_raw).strip()) if toss_winner_raw else None
            toss_decision = str(toss.get("decision")).strip().lower() if isinstance(toss, dict) and toss.get("decision") else None

            winner_slug, result_type, margin_text = _extract_outcome(info.get("outcome") or {}, team_slug_map)

            registry: dict[str, str] = (info.get("registry") or {}).get("people") or {}
            pom_hex: str | None = None
            pms = info.get("player_of_match") or []
            if isinstance(pms, list) and pms:
                cand = (registry.get(str(pms[0])) or "").strip().lower()
                if is_valid_cricsheet_hex(cand):
                    pom_hex = cand

            bpo = int(info.get("balls_per_over") or 6)
            if bpo <= 0:
                bpo = 6

            innings_scores: list[dict[str, Any]] = []
            innings_list = match.get("innings") or []
            match_bat_runs: dict[str, int] = {}
            match_bat_balls: dict[str, int] = {}
            match_bowl_wkts: dict[str, int] = {}
            match_bowl_balls: dict[str, int] = {}
            match_bowl_runs: dict[str, int] = {}

            for inn in innings_list:
                if inn.get("super_over"):
                    continue
                inn_team = str(inn.get("team") or "").strip()
                if not inn_team:
                    continue
                inn_runs = 0
                inn_wkts = 0
                inn_balls = 0
                inn_bat_runs: dict[str, int] = {}
                inn_bowl_wkts: dict[str, int] = {}

                for over_obj in inn.get("overs") or []:
                    for deliv in over_obj.get("deliveries") or []:
                        runs_obj = deliv.get("runs") or {}
                        total_r = int(runs_obj.get("total") or 0)
                        batter_r = int(runs_obj.get("batter") or 0)
                        inn_runs += total_r

                        extras = deliv.get("extras") or {}
                        wides = int(extras.get("wides") or 0)
                        noballs = int(extras.get("noballs") or 0)
                        is_legal = (wides == 0 and noballs == 0)
                        if is_legal:
                            inn_balls += 1

                        if venue_name:
                            batter_name = deliv.get("batter")
                            b_hex = (registry.get(str(batter_name)) or "").strip().lower() if batter_name else ""
                            if is_valid_cricsheet_hex(b_hex):
                                inn_bat_runs[b_hex] = inn_bat_runs.get(b_hex, 0) + batter_r
                                match_bat_runs[b_hex] = match_bat_runs.get(b_hex, 0) + batter_r
                                if wides == 0:
                                    match_bat_balls[b_hex] = match_bat_balls.get(b_hex, 0) + 1

                            bowler_name = deliv.get("bowler")
                            bo_hex = (registry.get(str(bowler_name)) or "").strip().lower() if bowler_name else ""
                            if is_valid_cricsheet_hex(bo_hex):
                                byes = int(extras.get("byes") or 0)
                                legbyes = int(extras.get("legbyes") or 0)
                                penalty = int(extras.get("penalty") or 0)
                                conceded = max(0, total_r - byes - legbyes - penalty)
                                match_bowl_runs[bo_hex] = match_bowl_runs.get(bo_hex, 0) + conceded
                                if is_legal:
                                    match_bowl_balls[bo_hex] = match_bowl_balls.get(bo_hex, 0) + 1

                        for w in deliv.get("wickets") or []:
                            kind = str(w.get("kind") or "").strip().lower()
                            if kind not in ("retired hurt", "retired not out"):
                                inn_wkts += 1
                            if venue_name and kind and kind not in NON_BOWLER_DISMISSALS:
                                bowler_name = deliv.get("bowler")
                                bo_hex = (registry.get(str(bowler_name)) or "").strip().lower() if bowler_name else ""
                                if is_valid_cricsheet_hex(bo_hex):
                                    inn_bowl_wkts[bo_hex] = inn_bowl_wkts.get(bo_hex, 0) + 1
                                    match_bowl_wkts[bo_hex] = match_bowl_wkts.get(bo_hex, 0) + 1

                innings_scores.append(
                    {
                        "team_slug": team_slug_map.get(inn_team) or slugify(inn_team),
                        "team_name": inn_team,
                        "runs": inn_runs,
                        "wickets": inn_wkts,
                        "overs": _format_overs(inn_balls, bpo),
                    }
                )

                if venue_name:
                    for b_hex, r_val in inn_bat_runs.items():
                        rec = vps_map.setdefault((venue_name, b_hex), VenuePlayerStatRecord(venue_name, b_hex))
                        if rec.highest_score is None or r_val > rec.highest_score:
                            rec.highest_score = r_val
                        if r_val >= 100:
                            rec.hundreds += 1
                        elif r_val >= 50:
                            rec.fifties += 1
                    for bo_hex, w_val in inn_bowl_wkts.items():
                        if w_val >= 5:
                            rec = vps_map.setdefault((venue_name, bo_hex), VenuePlayerStatRecord(venue_name, bo_hex))
                            rec.five_wickets += 1

            if venue_name:
                match_hexes: set[str] = set()
                for roster in (info.get("players") or {}).values():
                    for pname in roster:
                        hx = (registry.get(str(pname)) or "").strip().lower()
                        if is_valid_cricsheet_hex(hx):
                            match_hexes.add(hx)
                for hx in match_hexes:
                    rec = vps_map.setdefault((venue_name, hx), VenuePlayerStatRecord(venue_name, hx))
                    rec.matches += 1
                    rec.runs += match_bat_runs.get(hx, 0)
                    rec.balls_faced += match_bat_balls.get(hx, 0)
                    rec.wickets += match_bowl_wkts.get(hx, 0)
                    rec.balls_bowled += match_bowl_balls.get(hx, 0)
                    rec.runs_conceded += match_bowl_runs.get(hx, 0)

            result.matches.append(
                MatchSummaryRecord(
                    cricsheet_match_id=match_id,
                    competition_slug=eff_comp_slug,
                    cricket_format=eff_fmt,
                    gender=eff_gender,
                    season_label=season_label,
                    season_start_year=start_year,
                    match_date=match_dt,
                    venue_name=venue_name,
                    venue_city=venue_city,
                    team_a_slug=team_a_slug,
                    team_b_slug=team_b_slug,
                    toss_winner_slug=toss_winner_slug,
                    toss_decision=toss_decision,
                    winner_slug=winner_slug,
                    result_type=result_type,
                    margin_text=margin_text,
                    player_of_match_hex=pom_hex,
                    innings_scores=innings_scores,
                    source_url=url,
                )
            )

    result.venue_player_stats = list(vps_map.values())
    return result


def load_matches_and_venue_stats(database_url: str, res: CricsheetMatchesResult) -> dict[str, int]:
    """Batch upsert matches + venue_player_stats into PostgreSQL and refresh M12 materialized views."""
    import psycopg

    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute("SELECT slug, id FROM competitions")
        comp_ids = dict(cur.fetchall())
        cur.execute("SELECT competition_id, season_label, id FROM competition_seasons")
        cs_ids = {(r[0], r[1]): r[2] for r in cur.fetchall()}
        cur.execute("SELECT slug, id FROM teams")
        team_ids = dict(cur.fetchall())
        cur.execute("SELECT name, id FROM venues")
        venue_by_name = dict(cur.fetchall())
        cur.execute("SELECT slug, id FROM venues")
        venue_by_slug = dict(cur.fetchall())
        cur.execute("SELECT external_id, person_id FROM person_external_ids WHERE source_id = 'cricsheet'")
        person_by_hex = dict(cur.fetchall())

        def _resolve_venue_id(v_name: str | None) -> str | None:
            if not v_name:
                return None
            return venue_by_name.get(v_name) or venue_by_slug.get(slugify(v_name))

        match_rows = []
        skipped_fk = 0
        for m in res.matches:
            cid = comp_ids.get(m.competition_slug)
            ta = team_ids.get(m.team_a_slug)
            tb = team_ids.get(m.team_b_slug)
            if not cid or not ta or not tb or ta == tb:
                skipped_fk += 1
                continue
            csid = cs_ids.get((cid, m.season_label))
            vid = _resolve_venue_id(m.venue_name)
            tw = team_ids.get(m.toss_winner_slug) if m.toss_winner_slug else None
            win = team_ids.get(m.winner_slug) if m.winner_slug else None
            pom = person_by_hex.get(m.player_of_match_hex) if m.player_of_match_hex else None
            match_rows.append(
                (
                    m.cricsheet_match_id,
                    cid,
                    csid,
                    m.cricket_format,
                    m.gender,
                    m.season_label,
                    m.season_start_year,
                    m.match_date,
                    vid,
                    ta,
                    tb,
                    tw,
                    m.toss_decision,
                    win,
                    m.result_type,
                    m.margin_text,
                    pom,
                    json.dumps(m.innings_scores),
                    m.source_url,
                )
            )

        cur.executemany(
            """
            INSERT INTO matches (
              cricsheet_match_id, competition_id, competition_season_id, format, gender,
              season_label, season_start_year, match_date, venue_id, team_a_id, team_b_id,
              toss_winner_team_id, toss_decision, winner_team_id, result_type, margin_text,
              player_of_match_id, innings_scores, source_id, source_url
            ) VALUES (
              %s, %s, %s, %s, %s,
              %s, %s, %s, %s, %s, %s,
              %s, %s, %s, %s, %s,
              %s, %s::jsonb, 'cricsheet', %s
            )
            ON CONFLICT (cricsheet_match_id) DO UPDATE SET
              competition_id = EXCLUDED.competition_id,
              competition_season_id = EXCLUDED.competition_season_id,
              venue_id = EXCLUDED.venue_id,
              winner_team_id = EXCLUDED.winner_team_id,
              result_type = EXCLUDED.result_type,
              margin_text = EXCLUDED.margin_text,
              player_of_match_id = EXCLUDED.player_of_match_id,
              innings_scores = EXCLUDED.innings_scores,
              source_url = EXCLUDED.source_url
            """,
            match_rows,
        )

        # Merge venue_player_stats by resolved (venue_id, person_id)
        vps_merged: dict[tuple[str, str], list[Any]] = {}
        for s in res.venue_player_stats:
            vid = _resolve_venue_id(s.venue_name)
            pid = person_by_hex.get(s.cricsheet_hex)
            if not vid or not pid:
                continue
            key = (str(vid), str(pid))
            prev = vps_merged.get(key)
            if prev is None:
                vps_merged[key] = [
                    vid, pid, s.matches, s.runs, s.balls_faced, s.highest_score,
                    s.hundreds, s.fifties, s.wickets, s.balls_bowled, s.runs_conceded, s.five_wickets,
                ]
            else:
                prev[2] += s.matches
                prev[3] += s.runs
                prev[4] += s.balls_faced
                if s.highest_score is not None and (prev[5] is None or s.highest_score > prev[5]):
                    prev[5] = s.highest_score
                prev[6] += s.hundreds
                prev[7] += s.fifties
                prev[8] += s.wickets
                prev[9] += s.balls_bowled
                prev[10] += s.runs_conceded
                prev[11] += s.five_wickets

        cur.execute("TRUNCATE TABLE venue_player_stats")
        with cur.copy(
            """
            COPY venue_player_stats (
              venue_id, person_id, matches, runs, balls_faced, highest_score,
              hundreds, fifties, wickets, balls_bowled, runs_conceded, five_wickets
            ) FROM STDIN
            """
        ) as cp:
            for row in vps_merged.values():
                cp.write_row(row)

        cur.execute("SELECT refresh_match_materialized_views()")
        conn.commit()

    return {
        "matches_upserted": len(match_rows),
        "matches_skipped_fk": skipped_fk,
        "venue_player_rows": len(vps_merged),
    }
