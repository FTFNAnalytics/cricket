"""Typed dataclasses for cricket entities, Cricsheet records, and database loading."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from .normalize import is_valid_cricsheet_hex, is_valid_wikidata_qid

CricketFormat = Literal[
    "test",
    "odi",
    "t20i",
    "first_class",
    "list_a",
    "franchise_t20",
    "domestic_t20",
]
CoverageStatus = Literal["planned", "roster_only", "matchday_sheets", "full_stats"]
Gender = Literal["men", "women"]
PlayerRole = Literal["batter", "bowler", "all_rounder", "wicketkeeper", "unknown"]

EXTERNAL_SOURCE_MAP: dict[str, str] = {
    "cricsheet": "cricsheet",
    "wikidata": "wikidata",
    "cricinfo": "cricinfo_key",
    "cricinfo_key": "cricinfo_key",
    "cricbuzz": "cricbuzz_key",
    "cricbuzz_key": "cricbuzz_key",
    "cricketarchive": "cricketarchive_key",
    "cricketarchive_key": "cricketarchive_key",
    "pulse": "pulse_key",
    "pulse_key": "pulse_key",
    "bcci": "bcci_key",
    "bcci_key": "bcci_key",
    "nvplay": "nvplay_key",
    "nvplay_key": "nvplay_key",
    "bigbash": "bigbash_key",
    "bigbash_key": "bigbash_key",
    "cricingif": "cricingif_key",
    "cricingif_key": "cricingif_key",
    "cricketworld": "cricketworld_key",
    "cricketworld_key": "cricketworld_key",
    "cricheroes": "cricheroes_key",
    "cricheroes_key": "cricheroes_key",
    "opta": "opta_key",
    "opta_key": "opta_key",
    "crichq": "crichq_key",
    "crichq_key": "crichq_key",
    "wikipedia_lists": "wikipedia_lists",
    "wikipedia_multilingual": "wikipedia_multilingual",
    "internet_archive_pd": "internet_archive_pd",
    "wikisource_pd": "wikisource_pd",
}


def _default_dismissal_kinds() -> dict[str, int]:
    return {
        "bowled": 0,
        "lbw": 0,
        "caught": 0,
        "caught_and_bowled": 0,
        "stumped": 0,
        "run_out": 0,
        "other": 0,
    }


@dataclass(slots=True)
class PersonRecord:
    full_name: str
    source_id: str
    nationality: str = "Unknown"
    gender: Gender = "men"
    role: PlayerRole = "unknown"
    birth_date: date | None = None
    birth_year: int | None = None
    birth_city: str | None = None
    birth_region: str | None = None
    batting_hand: str | None = None
    bowling_style: str | None = None
    national_team_codes: list[str] = field(default_factory=list)
    cricsheet_id: str | None = None
    external_ids: dict[str, str] = field(default_factory=dict)
    origin_club_slug: str | None = None
    origin_school_slug: str | None = None
    source_url: str | None = None
    extra_external_ids: list[tuple[str, str]] = field(default_factory=list)
    gender_verified: bool = False

    def iter_external_ids(self) -> list[tuple[str, str]]:
        """Return deduplicated (canonical_db_source_id, external_id) pairs across primary and extra keys."""
        seen: set[tuple[str, str]] = set()
        out: list[tuple[str, str]] = []
        pairs: list[tuple[str, str]] = list(self.external_ids.items())
        pairs.extend(self.extra_external_ids)
        if self.cricsheet_id:
            pairs.insert(0, ("cricsheet", self.cricsheet_id))
        for raw_src, raw_val in pairs:
            db_src = EXTERNAL_SOURCE_MAP.get((raw_src or "").strip().lower())
            val = (raw_val or "").strip()
            if not db_src or not val:
                continue
            if db_src == "cricsheet":
                val = val.lower()
                if not is_valid_cricsheet_hex(val):
                    continue
            elif db_src == "wikidata":
                val = val.upper()
                if not is_valid_wikidata_qid(val):
                    continue
            key = (db_src, val)
            if key not in seen:
                seen.add(key)
                out.append(key)
        return out


@dataclass(slots=True)
class PersonAliasRecord:
    cricsheet_id: str
    alias_name: str
    normalized_alias: str
    source_id: str = "cricsheet"


@dataclass(slots=True)
class VenueRecord:
    slug: str
    name: str
    city: str | None = None
    country: str | None = None
    cricinfo_venue_id: str | None = None
    source_id: str = "cricsheet"


@dataclass(slots=True)
class CompetitionSeasonMeta:
    competition_slug: str
    competition_name: str
    short_name: str
    format: CricketFormat
    gender: Gender
    tier_level: int
    country: str
    governing_body: str
    season_label: str
    season_start_year: int
    coverage_status: CoverageStatus
    source_id: str
    source_url: str | None = None
    matches_tracked: int = 0
    players_tracked: int = 0


@dataclass(slots=True)
class PlayerSeasonAggregate:
    cricsheet_id: str | None
    player_name: str
    team_slug: str
    team_name: str
    team_type: str
    team_country: str
    competition_slug: str
    season_label: str
    season_start_year: int
    format: CricketFormat
    matches: int = 0
    innings_batted: int = 0
    runs: int = 0
    highest_score: int = 0
    highest_not_out: bool = False
    dismissals: int = 0
    balls_faced: int = 0
    fifties: int = 0
    hundreds: int = 0
    balls_bowled: int = 0
    runs_conceded: int = 0
    wickets: int = 0
    five_wickets: int = 0
    catches: int = 0
    stumpings: int = 0
    source_id: str = "cricsheet"
    source_url: str | None = None
    not_outs: int = 0
    fours: int = 0
    sixes: int = 0
    ducks: int = 0
    dot_balls_faced: int = 0
    dismissal_kinds: dict[str, int] = field(default_factory=_default_dismissal_kinds)
    innings_bowled: int = 0
    maidens: int = 0
    four_wickets: int = 0
    ten_wickets: int = 0
    best_bowling_wickets: int = 0
    best_bowling_runs: int | None = None
    wides: int = 0
    noballs: int = 0
    balls_per_over: int = 6
    run_outs: int = 0
    player_of_match: int = 0
    advanced_stats: dict[str, Any] = field(default_factory=dict)
    wikidata_qid: str | None = None
    external_id: str | None = None

    @property
    def batting_avg(self) -> float | None:
        if self.dismissals == 0:
            return None
        return round(self.runs / self.dismissals, 2)

    @property
    def strike_rate(self) -> float | None:
        if self.balls_faced == 0:
            return None
        return round((self.runs / self.balls_faced) * 100.0, 2)

    @property
    def overs_bowled(self) -> float:
        bpo = self.balls_per_over if self.balls_per_over > 0 else 6
        complete, rem = divmod(self.balls_bowled, bpo)
        return float(f"{complete}.{rem}")

    @property
    def bowling_avg(self) -> float | None:
        if self.wickets == 0:
            return None
        return round(self.runs_conceded / self.wickets, 2)

    @property
    def economy(self) -> float | None:
        if self.balls_bowled == 0:
            return None
        bpo = self.balls_per_over if self.balls_per_over > 0 else 6
        return round(self.runs_conceded / (self.balls_bowled / float(bpo)), 2)

    @property
    def highest_score_str(self) -> str | None:
        if self.innings_batted == 0:
            return None
        return f"{self.highest_score}{'*' if self.highest_not_out else ''}"

    @property
    def best_bowling_str(self) -> str | None:
        if self.innings_bowled == 0 or self.best_bowling_runs is None:
            return None
        return f"{self.best_bowling_wickets}/{self.best_bowling_runs}"

    @property
    def bowling_strike_rate(self) -> float | None:
        if self.wickets == 0 or self.balls_bowled == 0:
            return None
        return round(self.balls_bowled / self.wickets, 2)

    def build_advanced_stats(self) -> dict[str, Any]:
        """Build the canonical 20-key JSONB payload matching PROJECT.md and mv_player_format_career."""
        bpo = self.balls_per_over if self.balls_per_over > 0 else 6
        return {
            "balls_faced": int(self.balls_faced),
            "not_outs": int(self.not_outs),
            "fours": int(self.fours),
            "sixes": int(self.sixes),
            "ducks": int(self.ducks),
            "dot_balls_faced": int(self.dot_balls_faced),
            "dismissals": {
                "bowled": int(self.dismissal_kinds.get("bowled", 0)),
                "lbw": int(self.dismissal_kinds.get("lbw", 0)),
                "caught": int(self.dismissal_kinds.get("caught", 0)),
                "caught_and_bowled": int(self.dismissal_kinds.get("caught_and_bowled", 0)),
                "stumped": int(self.dismissal_kinds.get("stumped", 0)),
                "run_out": int(self.dismissal_kinds.get("run_out", 0)),
                "other": int(self.dismissal_kinds.get("other", 0)),
            },
            "innings_bowled": int(self.innings_bowled),
            "balls_bowled": int(self.balls_bowled),
            "runs_conceded": int(self.runs_conceded),
            "maidens": int(self.maidens),
            "four_wickets": int(self.four_wickets),
            "ten_wickets": int(self.ten_wickets),
            "best_bowling": self.best_bowling_str,
            "bowling_strike_rate": self.bowling_strike_rate,
            "wides": int(self.wides),
            "noballs": int(self.noballs),
            "balls_per_over": int(bpo),
            "run_outs": int(self.run_outs),
            "player_of_match": int(self.player_of_match),
        }


@dataclass(slots=True)
class HonorRecord:
    cricsheet_id: str | None
    player_name: str
    honor_type: str
    title: str
    year: int | None
    team_or_nation: str
    cap_number: int | None = None
    source_id: str = "cricsheet"
    wikidata_qid: str | None = None


ArchiveFormat = Literal[
    "test",
    "odi",
    "t20i",
    "first_class",
    "list_a",
    "franchise_t20",
    "domestic_t20",
    "t20_all",
]
ArchiveCoverageStatus = Literal["career_summary", "full_stats", "partial"]


@dataclass(slots=True)
class InfoboxEnrichmentRecord:
    wikidata_qid: str
    source_url: str
    full_name: str | None = None
    legal_full_name: str | None = None
    batting_hand: str | None = None
    bowling_style: str | None = None
    role: PlayerRole | None = None
    birth_date: date | None = None
    birth_city: str | None = None
    birth_region: str | None = None
    gender: Gender | None = None
    nationality: str | None = None
    source_id: str = "wikipedia"


@dataclass(slots=True)
class CareerTotalsRecord:
    wikidata_qid: str
    format: ArchiveFormat
    matches: int
    innings_batted: int | None = None
    not_outs: int | None = None
    runs: int | None = None
    highest_score: str | None = None
    batting_avg: float | None = None
    strike_rate: float | None = None
    hundreds: int | None = None
    fifties: int | None = None
    balls_bowled: int | None = None
    overs_bowled: float | None = None
    runs_conceded: int | None = None
    wickets: int | None = None
    bowling_avg: float | None = None
    economy: float | None = None
    best_bowling: str | None = None
    five_wickets: int | None = None
    ten_wickets: int | None = None
    catches: int | None = None
    stumpings: int | None = None
    coverage_status: ArchiveCoverageStatus = "career_summary"
    source_id: str = "wikipedia"
    source_url: str | None = None
    as_of_date: date | None = None


@dataclass(slots=True)
class InfoboxClubStintRecord:
    wikidata_qid: str
    team_slug: str
    team_name: str
    team_type: str
    country: str
    competition_slug: str | None = None
    start_year: int = 0
    source_url: str | None = None


@dataclass(slots=True)
class InternationalCapRecord:
    wikidata_qid: str
    honor_type: Literal["test_cap", "odi_cap", "t20i_cap"]
    team_or_nation: str
    gender: Gender
    cap_number: int
    debut_year: int | None = None
    source_id: str = "wikipedia"
    source_url: str | None = None

    @property
    def canonical_title(self) -> str:
        prefix = "W-" if self.gender == "women" else ""
        label = {"test_cap": "Test", "odi_cap": "ODI", "t20i_cap": "T20I"}[self.honor_type]
        return f"{self.team_or_nation} {prefix}{label} Cap"

