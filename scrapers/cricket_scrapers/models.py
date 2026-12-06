"""Typed dataclasses for cricket entities, Cricsheet records, and database loading."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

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
PlayerRole = Literal["batter", "bowler", "all_rounder", "wicketkeeper"]


@dataclass(slots=True)
class PersonRecord:
    full_name: str
    source_id: str
    nationality: str = "Unknown"
    gender: Gender = "men"
    role: PlayerRole = "all_rounder"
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
        complete, rem = divmod(self.balls_bowled, 6)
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
        return round(self.runs_conceded / (self.balls_bowled / 6.0), 2)

    @property
    def highest_score_str(self) -> str | None:
        if self.innings_batted == 0:
            return None
        return f"{self.highest_score}{'*' if self.highest_not_out else ''}"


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
