"""Wave A/B Honors Extractor: Extracts verified ICC, IPL/WPL, Franchise T20, and Domestic winning XIs from explicit Cricsheet Finals."""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
from typing import Any
import zipfile

from ..cache import SnapshotCache
from ..models import HonorRecord
from ..normalize import is_valid_cricsheet_hex
from .base import AdapterResult
from .cricsheet_common import fetch_cricsheet_bytes

EXPLICIT_FINAL_STAGES: frozenset[str] = frozenset({"final", "grand final"})


@dataclass(frozen=True, slots=True)
class ChampionshipSpec:
    key: str
    url: str
    honor_type: str
    title_prefix: str
    event_names: tuple[str, ...] | None = None
    use_season_in_title: bool = False


CHAMPIONSHIP_SPECS: tuple[ChampionshipSpec, ...] = (
    # ICC Global Championships (world_cup_winner, calendar year in title)
    ChampionshipSpec(
        "mens_odi_wc",
        "https://cricsheet.org/downloads/icc_mens_cricket_world_cup_json.zip",
        "world_cup_winner",
        "ICC Men’s Cricket World Cup Winner",
    ),
    ChampionshipSpec(
        "mens_t20_wc",
        "https://cricsheet.org/downloads/icc_mens_t20_world_cup_json.zip",
        "world_cup_winner",
        "ICC Men’s T20 World Cup Winner",
    ),
    ChampionshipSpec(
        "mens_t20_wc_early",
        "https://cricsheet.org/downloads/t20s_male_json.zip",
        "world_cup_winner",
        "ICC Men’s T20 World Cup Winner",
        event_names=("icc world twenty20", "world t20", "icc men's t20 world cup"),
    ),
    ChampionshipSpec(
        "womens_odi_wc",
        "https://cricsheet.org/downloads/icc_womens_cricket_world_cup_json.zip",
        "world_cup_winner",
        "ICC Women’s Cricket World Cup Winner",
    ),
    ChampionshipSpec(
        "womens_t20_wc",
        "https://cricsheet.org/downloads/icc_womens_t20_world_cup_json.zip",
        "world_cup_winner",
        "ICC Women’s T20 World Cup Winner",
    ),
    ChampionshipSpec(
        "womens_t20_wc_early",
        "https://cricsheet.org/downloads/t20s_female_json.zip",
        "world_cup_winner",
        "ICC Women’s T20 World Cup Winner",
        event_names=("icc women's world twenty20", "women's world t20", "icc women's t20 world cup"),
    ),
    ChampionshipSpec(
        "wtc_final",
        "https://cricsheet.org/downloads/tests_male_json.zip",
        "world_cup_winner",
        "ICC World Test Championship Winner",
        event_names=("icc world test championship",),
    ),
    ChampionshipSpec(
        "champions_trophy",
        "https://cricsheet.org/downloads/odis_male_json.zip",
        "world_cup_winner",
        "ICC Champions Trophy Winner",
        event_names=("icc champions trophy",),
    ),
    # IPL & WPL (dedicated honor types, calendar year in title)
    ChampionshipSpec(
        "ipl_titles",
        "https://cricsheet.org/downloads/ipl_json.zip",
        "ipl_title",
        "IPL Champion",
    ),
    ChampionshipSpec(
        "wpl_titles",
        "https://cricsheet.org/downloads/wpl_json.zip",
        "wpl_title",
        "WPL Champion",
    ),
    # Franchise T20 Leagues (franchise_title, season label in title to avoid same-calendar-year collisions)
    ChampionshipSpec("bbl_titles", "https://cricsheet.org/downloads/bbl_json.zip", "franchise_title", "BBL Champion", use_season_in_title=True),
    ChampionshipSpec("wbbl_titles", "https://cricsheet.org/downloads/wbb_json.zip", "franchise_title", "WBBL Champion", use_season_in_title=True),
    ChampionshipSpec("psl_titles", "https://cricsheet.org/downloads/psl_json.zip", "franchise_title", "PSL Champion", use_season_in_title=True),
    ChampionshipSpec("cpl_titles", "https://cricsheet.org/downloads/cpl_json.zip", "franchise_title", "CPL Champion", use_season_in_title=True),
    ChampionshipSpec("wcpl_titles", "https://cricsheet.org/downloads/wcl_json.zip", "franchise_title", "WCPL Champion", use_season_in_title=True),
    ChampionshipSpec("sa20_titles", "https://cricsheet.org/downloads/sat_json.zip", "franchise_title", "SA20 Champion", use_season_in_title=True),
    ChampionshipSpec("hundred_men_titles", "https://cricsheet.org/downloads/hnd_male_json.zip", "franchise_title", "The Hundred (Men’s) Champion", use_season_in_title=True),
    ChampionshipSpec("hundred_women_titles", "https://cricsheet.org/downloads/hnd_female_json.zip", "franchise_title", "The Hundred (Women’s) Champion", use_season_in_title=True),
    ChampionshipSpec("ilt20_titles", "https://cricsheet.org/downloads/ilt_json.zip", "franchise_title", "ILT20 Champion", use_season_in_title=True),
    ChampionshipSpec("mlc_titles", "https://cricsheet.org/downloads/mlc_json.zip", "franchise_title", "MLC Champion", use_season_in_title=True),
    ChampionshipSpec("bpl_titles", "https://cricsheet.org/downloads/bpl_json.zip", "franchise_title", "BPL Champion", use_season_in_title=True),
    ChampionshipSpec("lpl_titles", "https://cricsheet.org/downloads/lpl_json.zip", "franchise_title", "LPL Champion", use_season_in_title=True),
    ChampionshipSpec("npl_titles", "https://cricsheet.org/downloads/npl_json.zip", "franchise_title", "NPL Champion", use_season_in_title=True),
    ChampionshipSpec("etpl_titles", "https://cricsheet.org/downloads/etpl_json.zip", "franchise_title", "ETPL Champion", use_season_in_title=True),
    ChampionshipSpec("fairbreak_titles", "https://cricsheet.org/downloads/frb_json.zip", "franchise_title", "FairBreak Invitational Champion", use_season_in_title=True),
    ChampionshipSpec("msl_titles", "https://cricsheet.org/downloads/msl_json.zip", "franchise_title", "Mzansi Super League Champion", use_season_in_title=True),
    ChampionshipSpec("wsl_titles", "https://cricsheet.org/downloads/wsl_json.zip", "franchise_title", "Women’s Cricket Super League Champion", use_season_in_title=True),
    ChampionshipSpec("wtc_t20_titles", "https://cricsheet.org/downloads/wtc_json.zip", "franchise_title", "Women’s T20 Challenge Champion", use_season_in_title=True),
    # Domestic Circuits with Verified Explicit Finals (domestic_title, season label in title)
    ChampionshipSpec("t20_blast_titles", "https://cricsheet.org/downloads/ntb_json.zip", "domestic_title", "Vitality T20 Blast Champion", use_season_in_title=True),
    ChampionshipSpec("womens_t20_blast_titles", "https://cricsheet.org/downloads/wtb_json.zip", "domestic_title", "Women’s T20 Blast Champion", use_season_in_title=True),
    ChampionshipSpec("super_smash_men_titles", "https://cricsheet.org/downloads/ssm_male_json.zip", "domestic_title", "Super Smash (Men’s) Champion", use_season_in_title=True),
    ChampionshipSpec("super_smash_women_titles", "https://cricsheet.org/downloads/ssm_female_json.zip", "domestic_title", "Super Smash (Women’s) Champion", use_season_in_title=True),
    ChampionshipSpec("sheffield_shield_titles", "https://cricsheet.org/downloads/ssh_json.zip", "domestic_title", "Sheffield Shield Champion", use_season_in_title=True),
    ChampionshipSpec("aus_odc_titles", "https://cricsheet.org/downloads/odc_json.zip", "domestic_title", "Australian One-Day Cup Champion", use_season_in_title=True),
    ChampionshipSpec("bob_willis_titles", "https://cricsheet.org/downloads/bwt_json.zip", "domestic_title", "Bob Willis Trophy Champion", use_season_in_title=True),
    ChampionshipSpec("eng_odc_titles", "https://cricsheet.org/downloads/rlc_json.zip", "domestic_title", "Metro Bank One-Day Cup Champion", use_season_in_title=True),
    ChampionshipSpec("rhf_trophy_titles", "https://cricsheet.org/downloads/rhf_json.zip", "domestic_title", "Rachael Heyhoe Flint Trophy Champion", use_season_in_title=True),
    ChampionshipSpec("ecb_womens_odc_titles", "https://cricsheet.org/downloads/wod_json.zip", "domestic_title", "ECB Women’s One-Day Cup Champion", use_season_in_title=True),
    ChampionshipSpec("charlotte_edwards_titles", "https://cricsheet.org/downloads/cec_json.zip", "domestic_title", "Charlotte Edwards Cup Champion", use_season_in_title=True),
    ChampionshipSpec("smat_titles", "https://cricsheet.org/downloads/sma_json.zip", "domestic_title", "Syed Mushtaq Ali Trophy Champion", use_season_in_title=True),
    ChampionshipSpec("csa_t20_titles", "https://cricsheet.org/downloads/ctc_json.zip", "domestic_title", "CSA T20 Challenge Champion", use_season_in_title=True),
    ChampionshipSpec("wi_super50_titles", "https://cricsheet.org/downloads/sft_json.zip", "domestic_title", "West Indies Women’s Super50 Champion", use_season_in_title=True),
    ChampionshipSpec("sl_mcl_titles", "https://cricsheet.org/downloads/mcl_json.zip", "domestic_title", "Sri Lanka Major Clubs Limited Over Champion", use_season_in_title=True),
    ChampionshipSpec("sl_mct_titles", "https://cricsheet.org/downloads/mct_json.zip", "domestic_title", "Sri Lanka Major Clubs T20 Champion", use_season_in_title=True),
)


def _parse_candidate_final_matches(zip_bytes: bytes) -> list[dict[str, Any]]:
    """
    Losslessly pre-filter zip entries for JSONs containing 'final' (case-insensitive)
    before full json.loads(), avoiding parsing 10,000+ non-final international matches.
    """
    matches: list[dict[str, Any]] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in sorted(zf.namelist()):
            if not name.endswith(".json"):
                continue
            blob = zf.read(name)
            if b"final" not in blob.lower():
                continue
            matches.append(json.loads(blob.decode("utf-8")))
    return matches


def extract_final_winners(
    matches: list[dict[str, Any]],
    honor_type: str,
    title_prefix: str,
    *,
    event_names: tuple[str, ...] | None = None,
    use_season_in_title: bool = False,
) -> list[HonorRecord]:
    """
    Strictly extract winning XIs ONLY from matches with explicit stage in {'final', 'grand final'}
    and a verified decisive outcome (winner, or tie resolved by eliminator/bowl_out).
    Never falls back to latest match date and never fabricates winners for draws/no-results/shared ties.
    """
    allowed_events = {ev.strip().lower() for ev in event_names} if event_names is not None else None
    candidates: list[tuple[str, str, dict[str, Any]]] = []
    for m in matches:
        info = m.get("info") or {}
        event = info.get("event")
        if not isinstance(event, dict):
            continue
        stage = str(event.get("stage") or "").strip().lower()
        if stage not in EXPLICIT_FINAL_STAGES:
            continue
        if allowed_events is not None:
            ev_name = str(event.get("name") or "").strip().lower()
            if ev_name not in allowed_events:
                continue
        dates = info.get("dates") or []
        first_date = str(dates[0]) if dates else ""
        season = str(info.get("season") or first_date[:4] or "0000")
        candidates.append((season, first_date, m))

    candidates.sort(key=lambda item: (item[0], item[1]))

    honors: list[HonorRecord] = []
    seen: set[tuple[str, str, str]] = set()
    for season, first_date, final_match in candidates:
        info = final_match.get("info") or {}
        outcome = info.get("outcome") or {}
        result = str(outcome.get("result") or "").strip().lower()
        if result in {"draw", "no result"}:
            continue

        winner = outcome.get("winner")
        if not winner and result == "tie":
            winner = outcome.get("eliminator") or outcome.get("bowl_out")
        if not winner:
            continue

        year = int(first_date[:4]) if len(first_date) >= 4 and first_date[:4].isdigit() else None
        suffix = season if use_season_in_title else str(year or season)
        title = f"{title_prefix} ({suffix})"
        registry = (info.get("registry") or {}).get("people") or {}
        roster = (info.get("players") or {}).get(winner) or []

        for pname in roster:
            hex_id = (registry.get(pname) or "").strip().lower()
            if not is_valid_cricsheet_hex(hex_id):
                continue
            dedup_key = (hex_id, honor_type, title)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            honors.append(
                HonorRecord(
                    cricsheet_id=hex_id,
                    player_name=pname,
                    honor_type=honor_type,
                    title=title,
                    year=year,
                    team_or_nation=winner,
                    source_id="cricsheet",
                )
            )
    return honors


def run(cache: SnapshotCache, force: bool = False, refresh: bool = False) -> AdapterResult:
    result = AdapterResult(adapter_name="cricsheet_honors")
    seen: set[tuple[str, str, str]] = set()
    for spec in CHAMPIONSHIP_SPECS:
        raw = fetch_cricsheet_bytes(spec.url, cache=cache, suffix=".zip", force=force, refresh=refresh)
        matches = _parse_candidate_final_matches(raw)
        spec_honors = extract_final_winners(
            matches,
            spec.honor_type,
            spec.title_prefix,
            event_names=spec.event_names,
            use_season_in_title=spec.use_season_in_title,
        )
        for h in spec_honors:
            if not h.cricsheet_id:
                continue
            dedup_key = (h.cricsheet_id, h.honor_type, h.title)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            result.honors.append(h)
    return result
