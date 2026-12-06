"""Wave A Adapter: Cricsheet open people.csv register parser (15,000+ disambiguated cricketers)."""

from __future__ import annotations

import csv
import io

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import PersonRecord
from ..normalize import is_valid_cricsheet_hex
from .base import AdapterResult

CRICSHEET_PEOPLE_URL = "https://cricsheet.org/register/people.csv"


def parse_people_csv(csv_text: str) -> list[PersonRecord]:
    """
    Parse Cricsheet's open people.csv mapping:
      identifier (8-char hex), name, unique_name, key_cricinfo, key_cricbuzz, key_wikidata, ...
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    records: list[PersonRecord] = []
    for row in reader:
        ident = (row.get("identifier") or "").strip().lower()
        name = (row.get("name") or row.get("unique_name") or "").strip()
        if not name or not is_valid_cricsheet_hex(ident):
            continue

        ext_ids: dict[str, str] = {"cricsheet": ident}
        if row.get("key_cricinfo"):
            ext_ids["cricinfo"] = row["key_cricinfo"].strip()
        if row.get("key_cricbuzz"):
            ext_ids["cricbuzz"] = row["key_cricbuzz"].strip()
        if row.get("key_wikidata"):
            ext_ids["wikidata"] = row["key_wikidata"].strip()

        records.append(
            PersonRecord(
                full_name=name,
                source_id="cricsheet",
                cricsheet_id=ident,
                external_ids=ext_ids,
                source_url=CRICSHEET_PEOPLE_URL,
            )
        )
    return records


def run(cache: SnapshotCache, force: bool = False) -> AdapterResult:
    raw = fetch_bytes(CRICSHEET_PEOPLE_URL, cache=cache, suffix=".csv", force=force)
    people = parse_people_csv(raw.decode("utf-8", errors="replace"))
    return AdapterResult(adapter_name="cricsheet_people", people=people)
