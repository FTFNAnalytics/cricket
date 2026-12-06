"""4-step deterministic entity resolver with strict Cricsheet hex ID backbone & homonym hold queue."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from .models import PersonRecord
from .normalize import is_valid_cricsheet_hex, normalize_name


@dataclass(slots=True)
class ExistingPerson:
    person_id: str
    full_name: str
    normalized_name: str
    birth_date: date | None = None
    birth_year: int | None = None
    nationality: str | None = None
    gender: str = "men"
    team_seasons: set[tuple[str, int]] = field(default_factory=set)
    cricsheet_id: str | None = None
    external_ids: set[tuple[str, str]] = field(default_factory=set)


@dataclass(slots=True)
class ResolutionDecision:
    action: Literal["matched", "create_new", "queue_review"]
    matched_person_id: str | None = None
    confidence: float = 0.0
    reason: str = ""
    candidate_ids: list[str] = field(default_factory=list)


def resolve_person(
    incoming: PersonRecord,
    existing_pool: list[ExistingPerson],
    incoming_team_seasons: set[tuple[str, int]] | None = None,
) -> ResolutionDecision:
    """
    4-step deterministic cricket entity resolver:
      1. Exact Cricsheet 8-char hex identifier or linked external ID (key_cricinfo, key_cricbuzz, key_wikidata).
      2. Exact normalized name + exact birth_date (only if single unique match, and no conflicting Cricsheet ID!).
      3. Normalized name + team/season overlap (with birth_year +/-1 compatibility & no conflicting Cricsheet ID).
      4. Ambiguity hold queue: NEVER silently auto-merge homonymous players (e.g. multiple Muhammad Ali / Rohit Sharma / Amit Mishra).
    """
    norm = normalize_name(incoming.full_name)
    inc_hex = incoming.cricsheet_id.strip().lower() if is_valid_cricsheet_hex(incoming.cricsheet_id) else None
    inc_team_seasons = incoming_team_seasons or set()

    # Step 1a: Primary Backbone — Exact Cricsheet 8-char hex ID
    if inc_hex:
        for cand in existing_pool:
            if cand.cricsheet_id and cand.cricsheet_id.lower() == inc_hex:
                return ResolutionDecision(
                    action="matched",
                    matched_person_id=cand.person_id,
                    confidence=1.0,
                    reason="exact_cricsheet_hex_id",
                )

    # Step 1b: Exact secondary external ID (wikidata, cricinfo, cricbuzz, board id)
    if incoming.external_ids:
        inc_pairs = {(src, ext.strip()) for src, ext in incoming.external_ids.items() if ext and ext.strip()}
        for cand in existing_pool:
            if inc_pairs.intersection(cand.external_ids):
                # Guard: never merge two distinct valid Cricsheet hex IDs even if secondary ID collides
                if inc_hex and cand.cricsheet_id and cand.cricsheet_id.lower() != inc_hex:
                    return ResolutionDecision(
                        action="queue_review",
                        confidence=0.40,
                        reason="conflicting_cricsheet_hex_ids",
                        candidate_ids=[cand.person_id],
                    )
                return ResolutionDecision(
                    action="matched",
                    matched_person_id=cand.person_id,
                    confidence=0.99,
                    reason="exact_external_id",
                )

    # Filter same-gender name matches
    name_matches = [
        c for c in existing_pool if c.normalized_name == norm and c.gender == incoming.gender
    ]
    if not name_matches:
        return ResolutionDecision(
            action="create_new",
            confidence=1.0,
            reason="no_name_collision",
        )

    # Critical Homonym Guard: if incoming has a distinct Cricsheet hex ID and every same-name candidate
    # already carries a DIFFERENT verified Cricsheet hex ID, this is provably a distinct homonymous cricketer!
    if inc_hex and all(c.cricsheet_id and c.cricsheet_id.lower() != inc_hex for c in name_matches):
        return ResolutionDecision(
            action="create_new",
            confidence=1.0,
            reason="distinct_cricsheet_hex_homonym",
        )

    # Eligible candidates cannot contradict a known Cricsheet hex ID
    eligible = [
        c for c in name_matches if not (inc_hex and c.cricsheet_id and c.cricsheet_id.lower() != inc_hex)
    ]

    # Step 2: Exact normalized name + exact birth_date
    if incoming.birth_date is not None:
        dob_matches = [c for c in eligible if c.birth_date == incoming.birth_date]
        if len(dob_matches) == 1:
            return ResolutionDecision(
                action="matched",
                matched_person_id=dob_matches[0].person_id,
                confidence=0.98,
                reason="exact_name_and_dob",
            )
        # If incoming DOB contradicts all existing candidates' known DOBs, create distinct identity
        if eligible and all(c.birth_date is not None and c.birth_date != incoming.birth_date for c in eligible):
            return ResolutionDecision(
                action="create_new",
                confidence=0.98,
                reason="distinct_dob_homonym",
            )

    # Step 3: Normalized name + team/season overlap (with birth_year +/- 1 guard if both present)
    if inc_team_seasons:
        inc_year = incoming.birth_year or (incoming.birth_date.year if incoming.birth_date else None)
        overlap_matches: list[ExistingPerson] = []
        for cand in eligible:
            cand_year = cand.birth_year or (cand.birth_date.year if cand.birth_date else None)
            if inc_year is not None and cand_year is not None and abs(inc_year - cand_year) > 1:
                continue
            if inc_team_seasons.intersection(cand.team_seasons):
                overlap_matches.append(cand)
        if len(overlap_matches) == 1:
            return ResolutionDecision(
                action="matched",
                matched_person_id=overlap_matches[0].person_id,
                confidence=0.90,
                reason="name_and_team_season_overlap",
            )

    # Step 4: Ambiguity hold queue — NEVER silently merge homonymous names
    return ResolutionDecision(
        action="queue_review",
        confidence=0.50,
        reason="ambiguous_homonym_collision",
        candidate_ids=[c.person_id for c in name_matches],
    )
