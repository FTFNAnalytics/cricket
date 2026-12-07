"""Shared Cricsheet v1.1.0 JSON match aggregator and polite sequential conditional HTTP fetcher."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
import io
import json
import time
import urllib.error
import urllib.request
import zipfile
from typing import Any

from ..cache import SnapshotCache
from ..http import USER_AGENT
from ..models import CompetitionSeasonMeta, CricketFormat, Gender, PlayerSeasonAggregate
from ..normalize import is_valid_cricsheet_hex, slugify

NON_DISMISSAL_WICKETS: frozenset[str] = frozenset({"retired hurt", "retired not out"})
NON_BOWLER_DISMISSALS: frozenset[str] = frozenset(
    {
        "run out",
        "retired hurt",
        "retired not out",
        "retired out",
        "obstructing the field",
        "handled the ball",
        "timed out",
        "hit the ball twice",
    }
)
DISMISSAL_BUCKET_MAP: dict[str, str] = {
    "bowled": "bowled",
    "lbw": "lbw",
    "caught": "caught",
    "caught and bowled": "caught_and_bowled",
    "stumped": "stumped",
    "run out": "run_out",
}


def _read_cache_meta(cache: SnapshotCache, url: str) -> dict[str, Any]:
    mpath = cache.meta_path(url)
    if not mpath.exists():
        return {}
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _format_http_date_from_iso(iso_ts: str | None) -> str | None:
    if not iso_ts:
        return None
    try:
        dt = datetime.fromisoformat(iso_ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return format_datetime(dt.astimezone(timezone.utc), usegmt=True)
    except Exception:  # noqa: BLE001
        return None


class _NonRetryableHTTPError(Exception):
    """Internal wrapper to bypass retry loop for permanent HTTP 4xx responses."""

    def __init__(self, cause: Exception) -> None:
        super().__init__(str(cause))
        self.cause = cause


def fetch_cricsheet_bytes(
    url: str,
    cache: SnapshotCache,
    suffix: str = ".zip",
    force: bool = False,
    refresh: bool = False,
    timeout: int = 90,
    retries: int = 3,
) -> bytes:
    """
    Sequentially fetch a Cricsheet CSV/ZIP with SHA-256 snapshot caching, optional
    conditional HTTP refresh (If-None-Match / If-Modified-Since -> 304), and polite
    exponential backoff retries. Never bursts concurrent requests to cricsheet.org.
    """
    cached: bytes | None = None
    if not force:
        try:
            cached = cache.get(url, suffix=suffix)
        except Exception:  # noqa: BLE001
            cached = None

    if not force and not refresh and cached is not None:
        return cached

    headers: dict[str, str] = {"User-Agent": USER_AGENT}
    meta = _read_cache_meta(cache, url) if (refresh and not force and cached is not None) else {}
    if refresh and not force and cached is not None:
        etag = meta.get("etag")
        last_mod = meta.get("last_modified") or _format_http_date_from_iso(meta.get("cached_at"))
        if isinstance(etag, str) and etag.strip():
            headers["If-None-Match"] = etag.strip()
        if isinstance(last_mod, str) and last_mod.strip():
            headers["If-Modified-Since"] = last_mod.strip()

    last_exc: Exception | None = None
    max_attempts = max(1, retries)

    for attempt in range(max_attempts):
        try:
            try:
                import httpx  # type: ignore
            except ImportError:
                httpx = None

            if httpx is not None:
                with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
                    resp = client.get(url)
                    if resp.status_code == 304 and cached is not None:
                        return cached
                    if resp.status_code in {429, 500, 502, 503, 504}:
                        raise RuntimeError(f"Transient HTTP {resp.status_code} for {url}")
                    if 400 <= resp.status_code < 500 and resp.status_code != 429:
                        try:
                            resp.raise_for_status()
                        except httpx.HTTPStatusError as exc:
                            raise _NonRetryableHTTPError(exc) from exc
                    resp.raise_for_status()
                    payload = resp.content
                    extra: dict[str, Any] = {}
                    if resp.headers.get("etag"):
                        extra["etag"] = resp.headers["etag"]
                    if resp.headers.get("last-modified"):
                        extra["last_modified"] = resp.headers["last-modified"]
                    cache.put(url, payload, suffix=suffix, extra=extra or None)
                    return payload
            else:
                req = urllib.request.Request(url, headers=headers)
                try:
                    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                        payload = resp.read()
                        extra = {}
                        if resp.headers.get("ETag"):
                            extra["etag"] = resp.headers["ETag"]
                        if resp.headers.get("Last-Modified"):
                            extra["last_modified"] = resp.headers["Last-Modified"]
                        cache.put(url, payload, suffix=suffix, extra=extra or None)
                        return payload
                except urllib.error.HTTPError as herr:
                    if herr.code == 304 and cached is not None:
                        herr.close()
                        return cached
                    if herr.code in {429, 500, 502, 503, 504}:
                        code = herr.code
                        herr.close()
                        raise RuntimeError(f"Transient HTTP {code} for {url}") from herr
                    if 400 <= herr.code < 500 and herr.code != 429:
                        raise _NonRetryableHTTPError(herr) from herr
                    raise
        except _NonRetryableHTTPError as non_retryable:
            raise non_retryable.cause from None
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt + 1 < max_attempts:
                time.sleep(float(2**attempt))

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Failed to fetch {url}")


def _extract_season_year(season_label: str, dates: list[str]) -> int:
    digits = "".join(ch for ch in str(season_label)[:4] if ch.isdigit())
    if len(digits) == 4:
        return int(digits)
    if dates:
        d_digits = "".join(ch for ch in str(dates[0])[:4] if ch.isdigit())
        if len(d_digits) == 4:
            return int(d_digits)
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
    batting, bowling, fielding, and advanced_stats JSONB anchored on info.registry.people hex IDs.
    """
    aggregates: dict[tuple[str, str, str], PlayerSeasonAggregate] = {}
    season_matches: dict[str, int] = {}
    season_players: dict[str, set[str]] = {}
    season_start_years: dict[str, int] = {}

    for match in matches:
        info = match.get("info") or {}
        season_label = str(info.get("season") or (info.get("dates") or ["2024"])[0][:4])
        start_year = _extract_season_year(season_label, info.get("dates") or [])
        match_bpo = int(info.get("balls_per_over") or 6)
        if match_bpo <= 0:
            match_bpo = 6
        season_matches[season_label] = season_matches.get(season_label, 0) + 1
        season_start_years[season_label] = start_year
        season_players.setdefault(season_label, set())

        registry: dict[str, str] = (info.get("registry") or {}).get("people") or {}
        players_by_team: dict[str, list[str]] = info.get("players") or {}

        # Map each player in this match to their aggregate key & register match appearance
        player_agg_key: dict[str, tuple[str, str, str]] = {}
        for team_name, roster in players_by_team.items():
            t_slug = slugify(team_name)
            for pname in roster:
                hex_id = (registry.get(pname) or "").strip().lower()
                valid_hex = hex_id if is_valid_cricsheet_hex(hex_id) else None
                key_player = valid_hex or pname
                season_players[season_label].add(key_player)
                agg_key = (key_player, season_label, t_slug)
                player_agg_key[pname] = agg_key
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
                        balls_per_over=match_bpo,
                    )
                elif match_bpo != 6:
                    aggregates[agg_key].balls_per_over = match_bpo
                aggregates[agg_key].matches += 1

        # Credit Player of the Match awards (including shared awards)
        for pm_name in info.get("player_of_match") or []:
            pm_key = player_agg_key.get(pm_name)
            if pm_key is not None and pm_key in aggregates:
                aggregates[pm_key].player_of_match += 1

        match_bowl_wkts: dict[str, int] = {}

        # Track per-innings batting, bowling, and fielding tallies (excluding super overs)
        for innings in match.get("innings") or []:
            if innings.get("super_over"):
                continue

            bat_runs: dict[str, int] = {}
            bat_balls: dict[str, int] = {}
            bat_dots: dict[str, int] = {}
            bat_fours: dict[str, int] = {}
            bat_sixes: dict[str, int] = {}
            bat_dismissed_kind: dict[str, str] = {}
            bat_retired_not_out: set[str] = set()

            inns_bowlers: set[str] = set()
            bowl_balls: dict[str, int] = {}
            bowl_runs: dict[str, int] = {}
            bowl_wides: dict[str, int] = {}
            bowl_noballs: dict[str, int] = {}
            bowl_wkts: dict[str, int] = {}
            bowl_maidens: dict[str, int] = {}

            for over in innings.get("overs") or []:
                over_bowlers: set[str] = set()
                over_legal = 0
                over_bowler_runs = 0

                for delivery in over.get("deliveries") or []:
                    batter = delivery.get("batter")
                    bowler = delivery.get("bowler")
                    runs = delivery.get("runs") or {}
                    extras = delivery.get("extras") or {}
                    bat_r = int(runs.get("batter", 0))
                    is_wide = "wides" in extras
                    is_noball = "noballs" in extras
                    is_non_boundary = bool(runs.get("non_boundary"))

                    if batter:
                        bat_runs[batter] = bat_runs.get(batter, 0) + bat_r
                        if not is_wide:
                            bat_balls[batter] = bat_balls.get(batter, 0) + 1
                            if bat_r == 0:
                                bat_dots[batter] = bat_dots.get(batter, 0) + 1
                        if bat_r == 4 and not is_non_boundary:
                            bat_fours[batter] = bat_fours.get(batter, 0) + 1
                        elif bat_r == 6 and not is_non_boundary:
                            bat_sixes[batter] = bat_sixes.get(batter, 0) + 1

                    conceded = bat_r + int(extras.get("wides", 0)) + int(extras.get("noballs", 0))
                    if bowler:
                        inns_bowlers.add(bowler)
                        over_bowlers.add(bowler)
                        if not is_wide and not is_noball:
                            bowl_balls[bowler] = bowl_balls.get(bowler, 0) + 1
                            over_legal += 1
                        if is_wide:
                            bowl_wides[bowler] = bowl_wides.get(bowler, 0) + 1
                        if is_noball:
                            bowl_noballs[bowler] = bowl_noballs.get(bowler, 0) + 1
                        bowl_runs[bowler] = bowl_runs.get(bowler, 0) + conceded
                        over_bowler_runs += conceded

                    for wkt in delivery.get("wickets") or []:
                        kind = (wkt.get("kind") or "").strip().lower()
                        out_player = wkt.get("player_out")
                        if out_player:
                            if kind in NON_DISMISSAL_WICKETS:
                                bat_retired_not_out.add(out_player)
                            else:
                                bat_dismissed_kind[out_player] = kind
                        if bowler and kind not in NON_BOWLER_DISMISSALS:
                            bowl_wkts[bowler] = bowl_wkts.get(bowler, 0) + 1

                        if kind == "caught and bowled":
                            b_key = player_agg_key.get(bowler) if bowler else None
                            if b_key is not None and b_key in aggregates:
                                aggregates[b_key].catches += 1
                        elif kind in {"caught", "stumped", "run out"}:
                            seen_ro: set[tuple[str, str, str]] = set()
                            for fielder in wkt.get("fielders") or []:
                                if not isinstance(fielder, dict) or fielder.get("substitute"):
                                    continue
                                fname = fielder.get("name")
                                f_key = player_agg_key.get(fname) if fname else None
                                if f_key is None or f_key not in aggregates:
                                    continue
                                if kind == "caught":
                                    aggregates[f_key].catches += 1
                                elif kind == "stumped":
                                    aggregates[f_key].stumpings += 1
                                elif kind == "run out":
                                    if f_key not in seen_ro:
                                        seen_ro.add(f_key)
                                        aggregates[f_key].run_outs += 1

                if len(over_bowlers) == 1 and over_legal >= match_bpo and over_bowler_runs == 0:
                    single_bowler = next(iter(over_bowlers))
                    bowl_maidens[single_bowler] = bowl_maidens.get(single_bowler, 0) + 1

            # Commit innings batting stats
            batted_players = (
                set(bat_runs.keys())
                | set(bat_balls.keys())
                | set(bat_dismissed_kind.keys())
                | bat_retired_not_out
            )
            for pname in batted_players:
                p_key = player_agg_key.get(pname)
                if p_key is None or p_key not in aggregates:
                    continue
                agg = aggregates[p_key]
                r_score = bat_runs.get(pname, 0)
                not_out = pname not in bat_dismissed_kind
                agg.innings_batted += 1
                agg.runs += r_score
                agg.balls_faced += bat_balls.get(pname, 0)
                agg.dot_balls_faced += bat_dots.get(pname, 0)
                agg.fours += bat_fours.get(pname, 0)
                agg.sixes += bat_sixes.get(pname, 0)
                if not_out:
                    agg.not_outs += 1
                else:
                    agg.dismissals += 1
                    bucket = DISMISSAL_BUCKET_MAP.get(bat_dismissed_kind[pname], "other")
                    agg.dismissal_kinds[bucket] = agg.dismissal_kinds.get(bucket, 0) + 1
                    if r_score == 0:
                        agg.ducks += 1
                if r_score > agg.highest_score or (r_score == agg.highest_score and not_out):
                    agg.highest_score = r_score
                    agg.highest_not_out = not_out
                if r_score >= 100:
                    agg.hundreds += 1
                elif r_score >= 50:
                    agg.fifties += 1

            # Commit innings bowling stats
            for bname in inns_bowlers:
                b_key = player_agg_key.get(bname)
                if b_key is None or b_key not in aggregates:
                    continue
                agg = aggregates[b_key]
                w_count = bowl_wkts.get(bname, 0)
                r_conc = bowl_runs.get(bname, 0)
                agg.innings_bowled += 1
                agg.balls_bowled += bowl_balls.get(bname, 0)
                agg.runs_conceded += r_conc
                agg.wides += bowl_wides.get(bname, 0)
                agg.noballs += bowl_noballs.get(bname, 0)
                agg.maidens += bowl_maidens.get(bname, 0)
                agg.wickets += w_count
                if w_count >= 5:
                    agg.five_wickets += 1
                elif w_count == 4:
                    agg.four_wickets += 1
                if (
                    agg.best_bowling_runs is None
                    or w_count > agg.best_bowling_wickets
                    or (w_count == agg.best_bowling_wickets and r_conc < agg.best_bowling_runs)
                ):
                    agg.best_bowling_wickets = w_count
                    agg.best_bowling_runs = r_conc
                if w_count > 0:
                    match_bowl_wkts[bname] = match_bowl_wkts.get(bname, 0) + w_count

        # Commit match-level 10-wicket hauls
        for bname, mw in match_bowl_wkts.items():
            if mw >= 10:
                b_key = player_agg_key.get(bname)
                if b_key is not None and b_key in aggregates:
                    aggregates[b_key].ten_wickets += 1

    for agg in aggregates.values():
        agg.advanced_stats = agg.build_advanced_stats()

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
        for name in sorted(zf.namelist()):
            if not name.endswith(".json"):
                continue
            matches.append(json.loads(zf.read(name).decode("utf-8")))
    return matches
