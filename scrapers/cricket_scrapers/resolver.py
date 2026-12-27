"""4-step O(1)-indexed deterministic entity resolver with multi-key cascade & homonym/collision hold queue."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Literal

from .models import EXTERNAL_SOURCE_MAP, PersonRecord
from .normalize import (
    build_person_slug,
    is_valid_cricsheet_hex,
    is_valid_wikidata_qid,
    normalize_name,
)

CASCADE_PRIORITY: tuple[str, ...] = (
    "cricsheet",
    "wikidata",
    "cricinfo_key",
    "cricketarchive_key",
    "wikipedia_lists",
    "wikipedia_multilingual",
    "internet_archive_pd",
    "wikisource_pd",
)
UNIQUE_PER_PERSON_SOURCES: frozenset[str] = frozenset({"cricsheet", "wikidata"})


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
    slug: str = ""
    wikidata_qid: str | None = None
    has_active_matches: bool = False
    first_season_year: int | None = None
    last_season_year: int | None = None


@dataclass(slots=True)
class ResolutionDecision:
    action: Literal["matched", "create_new", "queue_review"]
    matched_person_id: str | None = None
    confidence: float = 0.0
    reason: str = ""
    candidate_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ResolutionQueueItem:
    source_id: str
    external_id: str | None
    raw_name: str
    candidate_person_ids: list[str]
    match_score: float
    reason: str
    notes: str


@dataclass(slots=True)
class BatchResolutionResult:
    updates: list[tuple[str, PersonRecord]]
    inserts: list[tuple[str, str, PersonRecord]]
    queue_items: list[ResolutionQueueItem]


def _canonicalize_ext_pair(raw_src: str, raw_val: str) -> tuple[str, str] | None:
    db_src = EXTERNAL_SOURCE_MAP.get((raw_src or "").strip().lower())
    val = (raw_val or "").strip()
    if not db_src or not val:
        return None
    if db_src == "cricsheet":
        val = val.lower()
    elif db_src == "wikidata":
        val = val.upper()
    return (db_src, val)


def _extract_record_keys(rec: PersonRecord) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for src, val in rec.iter_external_ids():
        if src == "cricsheet" and not is_valid_cricsheet_hex(val):
            continue
        if src == "wikidata" and not is_valid_wikidata_qid(val):
            continue
        grouped.setdefault(src, []).append(val)
    return grouped


def _merge_person_records(base: PersonRecord, other: PersonRecord) -> PersonRecord:
    """Merge duplicate records sharing the exact same primary anchor without losing non-null metadata."""
    merged_ext = dict(base.external_ids)
    extra = list(base.extra_external_ids)
    existing_pairs = set(base.iter_external_ids())
    for src, val in other.iter_external_ids():
        if (src, val) not in existing_pairs:
            existing_pairs.add((src, val))
            if src not in merged_ext:
                merged_ext[src] = val
            else:
                extra.append((src, val))

    codes = list(dict.fromkeys([*base.national_team_codes, *other.national_team_codes]))
    return PersonRecord(
        full_name=other.full_name if len(other.full_name) > len(base.full_name) else base.full_name,
        source_id=base.source_id,
        nationality=base.nationality if base.nationality != "Unknown" else other.nationality,
        gender=other.gender if (other.gender_verified and not base.gender_verified) else base.gender,
        role=base.role if base.role != "unknown" else other.role,
        birth_date=base.birth_date or other.birth_date,
        birth_year=base.birth_year or other.birth_year,
        birth_city=base.birth_city or other.birth_city,
        birth_region=base.birth_region or other.birth_region,
        batting_hand=base.batting_hand or other.batting_hand,
        bowling_style=base.bowling_style or other.bowling_style,
        national_team_codes=codes,
        cricsheet_id=base.cricsheet_id or other.cricsheet_id,
        external_ids=merged_ext,
        origin_club_slug=base.origin_club_slug or other.origin_club_slug,
        origin_school_slug=base.origin_school_slug or other.origin_school_slug,
        source_url=base.source_url or other.source_url,
        extra_external_ids=extra,
        gender_verified=base.gender_verified or other.gender_verified,
    )


class ResolverIndex:
    """O(1)-lookup deterministic identity index over existing DB persons."""

    def __init__(
        self,
        existing_pool: Iterable[ExistingPerson],
        *,
        blocked_collision_qids: Iterable[str] | None = None,
    ) -> None:
        self.by_person_id: dict[str, ExistingPerson] = {}
        self.by_ext_id: dict[tuple[str, str], str] = {}
        self.by_person_ext_ids: dict[str, dict[str, set[str]]] = {}
        self.by_norm_name: dict[str, list[ExistingPerson]] = {}
        self.used_slugs: set[str] = set()
        self.blocked_collision_qids: frozenset[str] = frozenset(
            str(q).strip().upper() for q in (blocked_collision_qids or ()) if q and str(q).strip()
        )
        for cand in existing_pool:
            self._register(cand)

    def _register(self, cand: ExistingPerson) -> None:
        self.by_person_id[cand.person_id] = cand
        if cand.slug:
            self.used_slugs.add(cand.slug)
        norm = cand.normalized_name or normalize_name(cand.full_name)
        self.by_norm_name.setdefault(norm, []).append(cand)

        ext_map = self.by_person_ext_ids.setdefault(cand.person_id, {})
        all_pairs: list[tuple[str, str]] = list(cand.external_ids)
        if cand.cricsheet_id:
            all_pairs.append(("cricsheet", cand.cricsheet_id))
        if cand.wikidata_qid:
            all_pairs.append(("wikidata", cand.wikidata_qid))

        for raw_src, raw_val in all_pairs:
            canon = _canonicalize_ext_pair(raw_src, raw_val)
            if canon is None:
                continue
            src, val = canon
            ext_map.setdefault(src, set()).add(val)
            self.by_ext_id.setdefault((src, val), cand.person_id)
            if src == "cricsheet" and not cand.cricsheet_id:
                cand.cricsheet_id = val
            elif src == "wikidata" and not cand.wikidata_qid:
                cand.wikidata_qid = val

    def _apply_record_to_existing(self, pid: str, rec: PersonRecord) -> None:
        """Propagate newly verified external IDs and DOB from a clean merge into the in-memory index."""
        cand = self.by_person_id.get(pid)
        if cand is None:
            return
        ext_map = self.by_person_ext_ids.setdefault(pid, {})
        for src, val in rec.iter_external_ids():
            if src == "cricsheet" and not is_valid_cricsheet_hex(val):
                continue
            if src == "wikidata" and not is_valid_wikidata_qid(val):
                continue
            cand.external_ids.add((src, val))
            ext_map.setdefault(src, set()).add(val)
            self.by_ext_id.setdefault((src, val), pid)
            if src == "cricsheet" and not cand.cricsheet_id:
                cand.cricsheet_id = val
            elif src == "wikidata" and not cand.wikidata_qid:
                cand.wikidata_qid = val
        if rec.birth_date is not None and cand.birth_date is None:
            cand.birth_date = rec.birth_date
            if cand.birth_year is None:
                cand.birth_year = rec.birth_date.year
        elif rec.birth_year is not None and cand.birth_year is None:
            cand.birth_year = rec.birth_year

    @staticmethod
    def _has_self_anchor_conflict(inc_keys: dict[str, list[str]]) -> bool:
        return len(set(inc_keys.get("wikidata", []))) > 1 or len(set(inc_keys.get("cricsheet", []))) > 1

    @staticmethod
    def _convergent_anchors(
        recs: list[PersonRecord],
        base_cand: ExistingPerson | None = None,
    ) -> list[str] | None:
        distinct_qids: set[str] = set()
        distinct_hexes: set[str] = set()
        if base_cand is not None:
            if base_cand.wikidata_qid:
                distinct_qids.add(base_cand.wikidata_qid.upper())
            if base_cand.cricsheet_id:
                distinct_hexes.add(base_cand.cricsheet_id.lower())
        for r in recs:
            k = _extract_record_keys(r)
            distinct_qids.update(k.get("wikidata", []))
            distinct_hexes.update(k.get("cricsheet", []))
        if len(distinct_qids) >= 2 or len(distinct_hexes) >= 2:
            return sorted(distinct_qids | distinct_hexes)
        return None

    def _is_provably_distinct_from_wikidata(
        self,
        incoming: PersonRecord,
        inc_keys: dict[str, list[str]],
        cand: ExistingPerson,
    ) -> bool:
        inc_qids = inc_keys.get("wikidata", [])
        inc_qid = inc_qids[0] if inc_qids else None
        inc_hexes = inc_keys.get("cricsheet", [])
        inc_hex = inc_hexes[0] if inc_hexes else None

        if inc_qid and cand.wikidata_qid and cand.wikidata_qid.upper() != inc_qid:
            return True
        if inc_hex and cand.cricsheet_id and cand.cricsheet_id.lower() != inc_hex:
            return True
        if incoming.birth_date is not None and cand.birth_date is not None and incoming.birth_date != cand.birth_date:
            return True
        # Era guard: separates historical pre-2003 P2698/P2697 players from modern Cricsheet players with birth_date=None
        if incoming.birth_date is not None and cand.first_season_year is not None:
            age_at_debut = cand.first_season_year - incoming.birth_date.year
            if age_at_debut < 10 or age_at_debut > 65:
                return True

        cand_exts = self.by_person_ext_ids.get(cand.person_id, {})
        same_dob = (
            incoming.birth_date is not None
            and cand.birth_date is not None
            and incoming.birth_date == cand.birth_date
        )
        if not same_dob:
            inc_ci = set(inc_keys.get("cricinfo_key", []))
            cand_ci = cand_exts.get("cricinfo_key", set())
            if inc_ci and cand_ci and inc_ci.isdisjoint(cand_ci):
                return True
            inc_ca = set(inc_keys.get("cricketarchive_key", []))
            cand_ca = cand_exts.get("cricketarchive_key", set())
            if inc_ca and cand_ca and inc_ca.isdisjoint(cand_ca):
                return True
        return False

    def resolve_one(
        self,
        incoming: PersonRecord,
        incoming_team_seasons: set[tuple[str, int]] | None = None,
    ) -> ResolutionDecision:
        norm = normalize_name(incoming.full_name)
        inc_keys = _extract_record_keys(incoming)
        inc_hex = inc_keys["cricsheet"][0] if inc_keys.get("cricsheet") else None
        inc_qid = inc_keys["wikidata"][0] if inc_keys.get("wikidata") else None
        inc_team_seasons = incoming_team_seasons or set()

        matched_by_tier: dict[str, set[str]] = {}
        all_matched_pids: set[str] = set()
        for src, vals in inc_keys.items():
            for val in vals:
                pid = self.by_ext_id.get((src, val))
                if pid:
                    matched_by_tier.setdefault(src, set()).add(pid)
                    all_matched_pids.add(pid)

        # Guard 0: Single incoming record carrying >1 distinct Wikidata QID or >1 distinct Cricsheet hex
        if self._has_self_anchor_conflict(inc_keys):
            return ResolutionDecision(
                action="queue_review",
                confidence=0.30,
                reason="conflicting_self_anchors",
                candidate_ids=sorted(all_matched_pids),
            )

        # Guard 1: Multi-person split collision (e.g. wikidata matches Person A, cricinfo_key matches Person B,
        # or one QID carries two cricinfo_keys pointing to two distinct DB persons like Q107110582)
        if len(all_matched_pids) > 1:
            return ResolutionDecision(
                action="queue_review",
                confidence=0.30,
                reason="external_ids_match_multiple_persons",
                candidate_ids=sorted(all_matched_pids),
            )

        # Guard 2: Single deterministic external-ID match
        if len(all_matched_pids) == 1:
            pid = next(iter(all_matched_pids))
            cand = self.by_person_id[pid]
            best_tier = next((t for t in CASCADE_PRIORITY if matched_by_tier.get(t)), "external")

            # 2a: Cricsheet hex contradiction
            if inc_hex and cand.cricsheet_id and cand.cricsheet_id.lower() != inc_hex:
                return ResolutionDecision(
                    action="queue_review",
                    confidence=0.40,
                    reason="conflicting_cricsheet_hex_ids",
                    candidate_ids=[pid],
                )
            # 2b: Wikidata QID contradiction
            if inc_qid and cand.wikidata_qid and cand.wikidata_qid.upper() != inc_qid:
                return ResolutionDecision(
                    action="queue_review",
                    confidence=0.40,
                    reason="conflicting_wikidata_qid",
                    candidate_ids=[pid],
                )
            # 2b2: ERQ-quarantined multi-QID collision QID must NEVER silently attach even when cand.wikidata_qid IS NULL
            if inc_qid and inc_qid in self.blocked_collision_qids:
                return ResolutionDecision(
                    action="queue_review",
                    confidence=0.30,
                    reason="blocked_collision_qid",
                    candidate_ids=[pid],
                )
            # 2c: Cross-gender contradiction on an active-match DB person
            if incoming.gender_verified and cand.has_active_matches and incoming.gender != cand.gender:
                return ResolutionDecision(
                    action="queue_review",
                    confidence=0.50,
                    reason="cross_gender_conflict",
                    candidate_ids=[pid],
                )

            reason = "exact_cricsheet_hex_id" if best_tier == "cricsheet" else f"exact_{best_tier}_id"
            return ResolutionDecision(
                action="matched",
                matched_person_id=pid,
                confidence=1.0 if best_tier == "cricsheet" else 0.99,
                reason=reason,
            )

        # Guard 2d: ERQ-quarantined collision QID with no DB external-ID hit must also stay in review queue
        if inc_qid and inc_qid in self.blocked_collision_qids:
            name_cands = [c.person_id for c in self.by_norm_name.get(norm, [])] if norm else []
            return ResolutionDecision(
                action="queue_review",
                confidence=0.30,
                reason="blocked_collision_qid",
                candidate_ids=name_cands,
            )

        # Guard 3: Reject blank or punctuation-only names from creating new person rows
        if not incoming.full_name or not incoming.full_name.strip() or not norm:
            return ResolutionDecision(
                action="queue_review",
                confidence=0.0,
                reason="invalid_blank_name",
            )

        # No external ID match -> name-based homonym checks
        name_matches = [c for c in self.by_norm_name.get(norm, []) if c.gender == incoming.gender]
        if not name_matches:
            return ResolutionDecision(
                action="create_new",
                confidence=1.0,
                reason="no_name_collision",
            )

        # Distinct Cricsheet hex homonym guard
        if inc_hex and all(c.cricsheet_id and c.cricsheet_id.lower() != inc_hex for c in name_matches):
            return ResolutionDecision(
                action="create_new",
                confidence=1.0,
                reason="distinct_cricsheet_hex_homonym",
            )

        # Distinct Wikidata QID homonym guard
        if inc_qid and all(self._is_provably_distinct_from_wikidata(incoming, inc_keys, c) for c in name_matches):
            return ResolutionDecision(
                action="create_new",
                confidence=0.99,
                reason="distinct_wikidata_qid_homonym",
            )

        eligible = [
            c
            for c in name_matches
            if not (inc_hex and c.cricsheet_id and c.cricsheet_id.lower() != inc_hex)
            and not (inc_qid and c.wikidata_qid and c.wikidata_qid.upper() != inc_qid)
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
            if eligible and all(c.birth_date is not None and c.birth_date != incoming.birth_date for c in eligible):
                return ResolutionDecision(
                    action="create_new",
                    confidence=0.98,
                    reason="distinct_dob_homonym",
                )

        # Step 3: Normalized name + team/season overlap (birth_year +/- 1)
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

    def _primary_anchor(self, rec: PersonRecord) -> tuple[str, str] | None:
        keys = _extract_record_keys(rec)
        if keys.get("cricsheet"):
            return ("cricsheet", keys["cricsheet"][0])
        if keys.get("wikidata"):
            return ("wikidata", keys["wikidata"][0])
        return None

    def _primary_external_id_for_queue(self, rec: PersonRecord, fallback: str | None = None) -> str | None:
        keys = _extract_record_keys(rec)
        for tier in CASCADE_PRIORITY:
            if keys.get(tier):
                return keys[tier][0]
        return fallback

    def _allocate_slug(self, rec: PersonRecord) -> str:
        keys = _extract_record_keys(rec)
        base = build_person_slug(
            rec.full_name,
            cricsheet_id=keys["cricsheet"][0] if keys.get("cricsheet") else None,
            wikidata_qid=keys["wikidata"][0] if keys.get("wikidata") else None,
            cricinfo_id=keys["cricinfo_key"][0] if keys.get("cricinfo_key") else None,
            cricketarchive_id=keys["cricketarchive_key"][0] if keys.get("cricketarchive_key") else None,
        )
        slug = base
        suffix = 2
        while slug in self.used_slugs:
            slug = f"{base}-{suffix}"
            suffix += 1
        self.used_slugs.add(slug)
        return slug

    def resolve_batch(self, incoming_records: Iterable[PersonRecord]) -> BatchResolutionResult:
        raw_records = list(incoming_records)
        if not raw_records:
            return BatchResolutionResult(updates=[], inserts=[], queue_items=[])

        # Step 0a: Merge intra-batch duplicates sharing the exact same primary anchor (cricsheet or wikidata)
        # Do NOT merge records that already carry conflicting self-anchors (>1 QID or >1 hex)
        deduped: list[PersonRecord] = []
        anchor_idx: dict[tuple[str, str], int] = {}
        for rec in raw_records:
            inc_keys = _extract_record_keys(rec)
            if self._has_self_anchor_conflict(inc_keys):
                deduped.append(rec)
                continue
            anchor = self._primary_anchor(rec)
            if anchor is not None:
                if anchor in anchor_idx:
                    idx = anchor_idx[anchor]
                    deduped[idx] = _merge_person_records(deduped[idx], rec)
                    continue
                anchor_idx[anchor] = len(deduped)
            deduped.append(rec)

        # Step 0b: Intra-batch multi-QID / multi-anchor external-ID collision pre-scan
        ext_claimants: dict[tuple[str, str], list[int]] = {}
        for idx, rec in enumerate(deduped):
            keys = _extract_record_keys(rec)
            for tier in CASCADE_PRIORITY:
                for val in keys.get(tier, []):
                    ext_claimants.setdefault((tier, val), []).append(idx)

        colliding_indices: set[int] = set()
        collision_reasons: dict[int, list[tuple[str, str, set[str], set[str]]]] = {}
        for (src, val), indices in ext_claimants.items():
            if len(indices) < 2:
                continue
            distinct_qids: set[str] = set()
            distinct_hexes: set[str] = set()
            for i in indices:
                k = _extract_record_keys(deduped[i])
                distinct_qids.update(k.get("wikidata", []))
                distinct_hexes.update(k.get("cricsheet", []))
            if len(distinct_qids) >= 2 or len(distinct_hexes) >= 2:
                anchors = sorted(distinct_qids | distinct_hexes)
                db_candidates: set[str] = set()
                for i in indices:
                    for k_src, k_val in deduped[i].iter_external_ids():
                        pid = self.by_ext_id.get((k_src, k_val))
                        if pid:
                            db_candidates.add(pid)
                for i in indices:
                    colliding_indices.add(i)
                    collision_reasons.setdefault(i, []).append((src, val, set(anchors), db_candidates))

        queue_items: list[ResolutionQueueItem] = []
        for i in sorted(colliding_indices):
            rec = deduped[i]
            reasons = collision_reasons[i]
            all_cands: set[str] = set()
            note_parts: list[str] = []
            fallback_val: str | None = None
            for src, val, anchors, db_cands in reasons:
                all_cands.update(db_cands)
                if fallback_val is None:
                    fallback_val = val
                note_parts.append(
                    f"multi_qid_external_id_collision: {src}={val} claimed by multiple entities [{', '.join(sorted(anchors))}]"
                )
            queue_items.append(
                ResolutionQueueItem(
                    source_id=EXTERNAL_SOURCE_MAP.get(rec.source_id.strip().lower(), rec.source_id),
                    external_id=self._primary_external_id_for_queue(rec, fallback=fallback_val),
                    raw_name=rec.full_name,
                    candidate_person_ids=sorted(all_cands),
                    match_score=0.30,
                    reason="multi_qid_external_id_collision",
                    notes="; ".join(note_parts),
                )
            )

        def _make_decision_queue_item(rec: PersonRecord, decision: ResolutionDecision) -> ResolutionQueueItem:
            return ResolutionQueueItem(
                source_id=EXTERNAL_SOURCE_MAP.get(rec.source_id.strip().lower(), rec.source_id),
                external_id=self._primary_external_id_for_queue(rec),
                raw_name=rec.full_name,
                candidate_person_ids=list(decision.candidate_ids),
                match_score=decision.confidence,
                reason=decision.reason,
                notes=f"{decision.reason} (candidates={len(decision.candidate_ids)})",
            )

        def _make_convergent_queue_item(rec: PersonRecord, pid: str, anchors: list[str]) -> ResolutionQueueItem:
            return ResolutionQueueItem(
                source_id=EXTERNAL_SOURCE_MAP.get(rec.source_id.strip().lower(), rec.source_id),
                external_id=self._primary_external_id_for_queue(rec),
                raw_name=rec.full_name,
                candidate_person_ids=[pid],
                match_score=0.35,
                reason="batch_convergent_collision",
                notes=f"batch_convergent_collision: person_id={pid} matched by multiple anchors [{', '.join(anchors)}]",
            )

        # Partition non-colliding records into Pass 1 (deterministic existing-DB ext-ID hits / self-conflicts)
        # and Pass 2 (remaining records evaluated after Pass 1 propagates verified IDs/DOBs in memory).
        pass1_indices: list[int] = []
        pass2_indices: list[int] = []
        for idx, rec in enumerate(deduped):
            if idx in colliding_indices:
                continue
            inc_keys = _extract_record_keys(rec)
            has_db_ext_hit = any(
                (src, val) in self.by_ext_id
                for src, vals in inc_keys.items()
                for val in vals
            )
            if has_db_ext_hit or self._has_self_anchor_conflict(inc_keys):
                pass1_indices.append(idx)
            else:
                pass2_indices.append(idx)

        updates_by_pid: dict[str, PersonRecord] = {}
        updates_order: list[str] = []

        # Pass 1: Resolve all deterministic existing-DB external-ID matches first
        pass1_matched_by_pid: dict[str, list[PersonRecord]] = {}
        pass1_matched_order: list[str] = []
        for idx in pass1_indices:
            rec = deduped[idx]
            decision = self.resolve_one(rec)
            if decision.action == "matched" and decision.matched_person_id:
                pid = decision.matched_person_id
                if pid not in pass1_matched_by_pid:
                    pass1_matched_order.append(pid)
                    pass1_matched_by_pid[pid] = []
                pass1_matched_by_pid[pid].append(rec)
            else:
                queue_items.append(_make_decision_queue_item(rec, decision))

        for pid in pass1_matched_order:
            recs = pass1_matched_by_pid[pid]
            anchors = self._convergent_anchors(recs, base_cand=self.by_person_id.get(pid))
            if anchors is not None:
                for r in recs:
                    queue_items.append(_make_convergent_queue_item(r, pid, anchors))
                continue
            merged = recs[0]
            for r in recs[1:]:
                merged = _merge_person_records(merged, r)
            updates_order.append(pid)
            updates_by_pid[pid] = merged
            # Propagate verified QID/hex/keys/DOB in memory BEFORE Pass 2 homonym checks!
            self._apply_record_to_existing(pid, merged)

        # Pass 2: Resolve remaining records (homonym/DOB/era checks & new inserts) against updated index.
        # Defer merging matches onto both existing DB persons and newly inserted persons until after
        # Pass 2 completes so convergent multi-QID/multi-hex collisions are caught identically for both!
        pass2_matched_by_pid: dict[str, list[PersonRecord]] = {}
        pass2_matched_order: list[str] = []
        inserts: list[tuple[str, str, PersonRecord]] = []
        inserted_idx_by_pid: dict[str, int] = {}

        for idx in pass2_indices:
            rec = deduped[idx]
            decision = self.resolve_one(rec)
            if decision.action == "matched" and decision.matched_person_id:
                pid = decision.matched_person_id
                if pid not in pass2_matched_by_pid:
                    pass2_matched_order.append(pid)
                    pass2_matched_by_pid[pid] = []
                pass2_matched_by_pid[pid].append(rec)
            elif decision.action == "create_new":
                new_pid = str(uuid.uuid4())
                new_slug = self._allocate_slug(rec)
                inserted_idx_by_pid[new_pid] = len(inserts)
                inserts.append((new_pid, new_slug, rec))
                keys = _extract_record_keys(rec)
                new_cand = ExistingPerson(
                    person_id=new_pid,
                    full_name=rec.full_name,
                    normalized_name=normalize_name(rec.full_name),
                    birth_date=rec.birth_date,
                    birth_year=rec.birth_year or (rec.birth_date.year if rec.birth_date else None),
                    nationality=rec.nationality,
                    gender=rec.gender,
                    cricsheet_id=keys["cricsheet"][0] if keys.get("cricsheet") else None,
                    external_ids=set(rec.iter_external_ids()),
                    slug=new_slug,
                    wikidata_qid=keys["wikidata"][0] if keys.get("wikidata") else None,
                    has_active_matches=False,
                )
                self._register(new_cand)
            else:
                queue_items.append(_make_decision_queue_item(rec, decision))

        # Pass 2 convergent-anchor collision check covering BOTH existing DB persons AND newly inserted persons
        for pid in pass2_matched_order:
            recs = pass2_matched_by_pid[pid]
            anchors = self._convergent_anchors(recs, base_cand=self.by_person_id.get(pid))
            if anchors is not None:
                for r in recs:
                    queue_items.append(_make_convergent_queue_item(r, pid, anchors))
                continue
            merged = recs[0]
            for r in recs[1:]:
                merged = _merge_person_records(merged, r)
            if pid in inserted_idx_by_pid:
                ins_i = inserted_idx_by_pid[pid]
                ins_pid, ins_slug, ins_rec = inserts[ins_i]
                combined = _merge_person_records(ins_rec, merged)
                inserts[ins_i] = (ins_pid, ins_slug, combined)
                self._apply_record_to_existing(pid, combined)
            else:
                if pid in updates_by_pid:
                    combined = _merge_person_records(updates_by_pid[pid], merged)
                    updates_by_pid[pid] = combined
                else:
                    updates_order.append(pid)
                    updates_by_pid[pid] = merged
                    combined = merged
                self._apply_record_to_existing(pid, combined)

        updates: list[tuple[str, PersonRecord]] = [(pid, updates_by_pid[pid]) for pid in updates_order]
        return BatchResolutionResult(updates=updates, inserts=inserts, queue_items=queue_items)


def resolve_person(
    incoming: PersonRecord,
    existing_pool: list[ExistingPerson],
    incoming_team_seasons: set[tuple[str, int]] | None = None,
    blocked_collision_qids: set[str] | None = None,
) -> ResolutionDecision:
    """
    4-step deterministic cricket entity resolver:
      1. Exact external ID cascade (cricsheet -> wikidata -> cricinfo_key -> cricketarchive_key) with conflict guards.
      2. Exact normalized name + exact birth_date (only if single unique match, and no conflicting IDs).
      3. Normalized name + team/season overlap (with birth_year +/-1 compatibility & no conflicting IDs).
      4. Ambiguity hold queue: NEVER silently auto-merge homonymous players.
    """
    return ResolverIndex(
        existing_pool,
        blocked_collision_qids=blocked_collision_qids,
    ).resolve_one(incoming, incoming_team_seasons=incoming_team_seasons)
