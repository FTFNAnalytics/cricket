"""Shared base protocol for cricket data adapters."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import CompetitionSeasonMeta, HonorRecord, PersonRecord, PlayerSeasonAggregate


@dataclass(slots=True)
class AdapterResult:
    adapter_name: str
    people: list[PersonRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    honors: list[HonorRecord] = field(default_factory=list)
