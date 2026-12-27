"""Wave A Adapter: Cricsheet open register parsers (people.csv, names.csv, venues.csv)."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
import io

from ..cache import SnapshotCache
from ..models import PersonAliasRecord, PersonRecord, VenueRecord
from ..normalize import is_valid_cricsheet_hex, normalize_name, slugify
from .base import AdapterResult
from .cricsheet_common import fetch_cricsheet_bytes

CRICSHEET_PEOPLE_URL = "https://cricsheet.org/register/people.csv"
CRICSHEET_NAMES_URL = "https://cricsheet.org/register/names.csv"
CRICSHEET_VENUES_URL = "https://cricsheet.org/register/venues.csv"

_PRIMARY_KEY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("key_cricinfo", "cricinfo"),
    ("key_cricbuzz", "cricbuzz"),
    ("key_cricketarchive", "cricketarchive"),
    ("key_pulse", "pulse"),
    ("key_bcci", "bcci"),
    ("key_nvplay", "nvplay"),
    ("key_bigbash", "bigbash"),
    ("key_cricingif", "cricingif"),
    ("key_cricketworld", "cricketworld"),
    ("key_cricheroes", "cricheroes"),
    ("key_opta", "opta"),
    ("key_crichq", "crichq"),
    ("key_wikidata", "wikidata"),
)

_EXTRA_KEY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("key_cricinfo_2", "cricinfo_key"),
    ("key_cricinfo_3", "cricinfo_key"),
    ("key_cricketarchive_2", "cricketarchive_key"),
    ("key_pulse_2", "pulse_key"),
    ("key_bcci_2", "bcci_key"),
    ("key_nvplay_2", "nvplay_key"),
    ("key_opta_2", "opta_key"),
)


@dataclass(slots=True)
class PeopleAdapterResult(AdapterResult):
    aliases: list[PersonAliasRecord] = field(default_factory=list)
    venues: list[VenueRecord] = field(default_factory=list)


def _prefer_alias(existing: str, candidate: str) -> str:
    """Pick cleaner spelling when two aliases collapse to the same normalized_alias."""
    existing_multi = "  " in existing
    candidate_multi = "  " in candidate
    if existing_multi and not candidate_multi:
        return candidate
    if not existing_multi and candidate_multi:
        return existing
    # Prefer diacritic-preserving or slightly richer spelling on ties
    if candidate != candidate.encode("ascii", "ignore").decode("ascii") and existing == existing.encode("ascii", "ignore").decode("ascii"):
        return candidate
    return existing


def parse_people_csv(csv_text: str) -> list[PersonRecord]:
    """
    Parse Cricsheet's open people.csv mapping:
      identifier (8-char hex), name, unique_name, key_cricinfo/_2/_3, key_cricketarchive/_2,
      key_pulse/_2, key_bcci/_2, key_nvplay/_2, key_cricbuzz (and optional key_wikidata).
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    records: list[PersonRecord] = []
    for row in reader:
        ident = (row.get("identifier") or "").strip().lower()
        name = (row.get("name") or row.get("unique_name") or "").strip()
        if not name or not is_valid_cricsheet_hex(ident):
            continue

        ext_ids: dict[str, str] = {"cricsheet": ident}
        for col, key_name in _PRIMARY_KEY_COLUMNS:
            val = (row.get(col) or "").strip()
            if val:
                ext_ids[key_name] = val

        extra_ext_ids: list[tuple[str, str]] = []
        seen_extra: set[tuple[str, str]] = set()
        for col, db_src in _EXTRA_KEY_COLUMNS:
            val = (row.get(col) or "").strip()
            if val and (db_src, val) not in seen_extra:
                seen_extra.add((db_src, val))
                extra_ext_ids.append((db_src, val))

        records.append(
            PersonRecord(
                full_name=name,
                source_id="cricsheet",
                cricsheet_id=ident,
                external_ids=ext_ids,
                source_url=CRICSHEET_PEOPLE_URL,
                extra_external_ids=extra_ext_ids,
            )
        )
    return records


def parse_people_unique_name_aliases(csv_text: str) -> list[PersonAliasRecord]:
    """Emit aliases from people.csv whenever unique_name differs from name after normalization."""
    reader = csv.DictReader(io.StringIO(csv_text))
    by_key: dict[tuple[str, str], PersonAliasRecord] = {}
    for row in reader:
        ident = (row.get("identifier") or "").strip().lower()
        if not is_valid_cricsheet_hex(ident):
            continue
        name = (row.get("name") or "").strip()
        unique_name = (row.get("unique_name") or "").strip()
        if not unique_name:
            continue
        norm_unique = normalize_name(unique_name)
        if not norm_unique:
            continue
        if name and norm_unique == normalize_name(name):
            continue
        key = (ident, norm_unique)
        if key not in by_key:
            by_key[key] = PersonAliasRecord(
                cricsheet_id=ident,
                alias_name=unique_name,
                normalized_alias=norm_unique,
                source_id="cricsheet",
            )
    return list(by_key.values())


def parse_names_csv(csv_text: str) -> list[PersonAliasRecord]:
    """Parse Cricsheet's open names.csv into deduplicated (cricsheet_id, normalized_alias) records."""
    reader = csv.DictReader(io.StringIO(csv_text))
    by_key: dict[tuple[str, str], str] = {}
    for row in reader:
        ident = (row.get("identifier") or "").strip().lower()
        alias_name = (row.get("name") or "").strip()
        if not alias_name or not is_valid_cricsheet_hex(ident):
            continue
        norm = normalize_name(alias_name)
        if not norm:
            continue
        key = (ident, norm)
        if key in by_key:
            by_key[key] = _prefer_alias(by_key[key], alias_name)
        else:
            by_key[key] = alias_name
    return [
        PersonAliasRecord(
            cricsheet_id=ident,
            alias_name=alias_name,
            normalized_alias=norm,
            source_id="cricsheet",
        )
        for (ident, norm), alias_name in by_key.items()
    ]


def parse_venues_csv(csv_text: str) -> list[VenueRecord]:
    """Parse Cricsheet's open venues.csv into canonical VenueRecord rows with zero fabricated countries."""
    reader = csv.DictReader(io.StringIO(csv_text))
    venues: list[VenueRecord] = []
    seen_slugs: dict[str, VenueRecord] = {}
    for row in reader:
        ident = (row.get("identifier") or "").strip().lower()
        unique_name = (row.get("unique_name") or row.get("name") or "").strip()
        if not unique_name:
            continue
        base_slug = slugify(unique_name)
        city: str | None = None
        if "," in unique_name:
            candidate_city = unique_name.rsplit(",", 1)[1].strip()
            city = candidate_city or None
        cricinfo_vid = (row.get("key_cricinfo") or "").strip() or None

        slug = base_slug
        if slug in seen_slugs:
            existing = seen_slugs[slug]
            if existing.name == unique_name and existing.cricinfo_venue_id == cricinfo_vid:
                continue
            suffix = ident if ident else (cricinfo_vid or str(len(venues) + 1))
            slug = f"{base_slug}-{suffix}"
            if slug in seen_slugs:
                continue

        rec = VenueRecord(
            slug=slug,
            name=unique_name,
            city=city,
            country=None,
            cricinfo_venue_id=cricinfo_vid,
            source_id="cricsheet",
        )
        seen_slugs[slug] = rec
        venues.append(rec)
    return venues


def merge_aliases(*alias_lists: list[PersonAliasRecord]) -> list[PersonAliasRecord]:
    """Combine alias lists deduplicating on (cricsheet_id, normalized_alias)."""
    merged: dict[tuple[str, str], PersonAliasRecord] = {}
    for aliases in alias_lists:
        for rec in aliases:
            key = (rec.cricsheet_id, rec.normalized_alias)
            if key in merged:
                chosen = _prefer_alias(merged[key].alias_name, rec.alias_name)
                if chosen != merged[key].alias_name:
                    merged[key] = PersonAliasRecord(
                        cricsheet_id=rec.cricsheet_id,
                        alias_name=chosen,
                        normalized_alias=rec.normalized_alias,
                        source_id=rec.source_id,
                    )
            else:
                merged[key] = rec
    return list(merged.values())


def run(cache: SnapshotCache, force: bool = False, refresh: bool = False) -> PeopleAdapterResult:
    raw_people = fetch_cricsheet_bytes(CRICSHEET_PEOPLE_URL, cache=cache, suffix=".csv", force=force, refresh=refresh)
    raw_names = fetch_cricsheet_bytes(CRICSHEET_NAMES_URL, cache=cache, suffix=".csv", force=force, refresh=refresh)
    raw_venues = fetch_cricsheet_bytes(CRICSHEET_VENUES_URL, cache=cache, suffix=".csv", force=force, refresh=refresh)

    people_text = raw_people.decode("utf-8", errors="replace")
    names_text = raw_names.decode("utf-8", errors="replace")
    venues_text = raw_venues.decode("utf-8", errors="replace")

    people = parse_people_csv(people_text)
    aliases = merge_aliases(parse_names_csv(names_text), parse_people_unique_name_aliases(people_text))
    venues = parse_venues_csv(venues_text)
    return PeopleAdapterResult(
        adapter_name="cricsheet_people",
        people=people,
        aliases=aliases,
        venues=venues,
    )
