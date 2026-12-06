"""Wave C Adapter: Wikidata SPARQL biographical & origin club/school enrichment keyed on Cricsheet key_wikidata."""

from __future__ import annotations

import json
import urllib.parse
from datetime import date
from typing import Any

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import PersonRecord
from ..normalize import slugify
from .base import AdapterResult

WIKIDATA_SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"


def build_wikidata_sparql(qids: list[str]) -> str:
    values = " ".join(f"wd:{qid.strip()}" for qid in qids if qid.strip().startswith("Q"))
    return f"""
SELECT ?item ?itemLabel ?dob ?birthPlaceLabel ?countryLabel ?schoolLabel ?teamLabel WHERE {{
  VALUES ?item {{ {values} }}
  OPTIONAL {{ ?item wdt:P569 ?dob . }}
  OPTIONAL {{ ?item wdt:P19 ?birthPlace . }}
  OPTIONAL {{ ?item wdt:P27 ?country . }}
  OPTIONAL {{ ?item wdt:P69 ?school . }}
  OPTIONAL {{ ?item wdt:P54 ?team . }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}
""".strip()


def parse_wikidata_bindings(
    bindings: list[dict[str, Any]],
    qid_to_cricsheet: dict[str, str],
) -> list[PersonRecord]:
    by_qid: dict[str, PersonRecord] = {}
    for row in bindings:
        uri = (row.get("item") or {}).get("value", "")
        qid = uri.rsplit("/", 1)[-1]
        if not qid.startswith("Q"):
            continue
        name = (row.get("itemLabel") or {}).get("value") or qid
        rec = by_qid.get(qid)
        if rec is None:
            dob_val = (row.get("dob") or {}).get("value")
            parsed_dob: date | None = None
            if dob_val and len(dob_val) >= 10:
                try:
                    parsed_dob = date.fromisoformat(dob_val[:10])
                except ValueError:
                    parsed_dob = None
            rec = PersonRecord(
                full_name=name,
                source_id="wikidata",
                nationality=(row.get("countryLabel") or {}).get("value") or "Unknown",
                birth_date=parsed_dob,
                birth_city=(row.get("birthPlaceLabel") or {}).get("value"),
                cricsheet_id=qid_to_cricsheet.get(qid),
                external_ids={"wikidata": qid},
                source_url=f"https://www.wikidata.org/wiki/{qid}",
            )
            by_qid[qid] = rec

        school_lbl = (row.get("schoolLabel") or {}).get("value")
        if school_lbl and not rec.origin_school_slug:
            rec.origin_school_slug = slugify(school_lbl)
        team_lbl = (row.get("teamLabel") or {}).get("value")
        if team_lbl and not rec.origin_club_slug:
            rec.origin_club_slug = slugify(team_lbl)

    return list(by_qid.values())


def run(cache: SnapshotCache, qid_to_cricsheet: dict[str, str], force: bool = False) -> AdapterResult:
    if not qid_to_cricsheet:
        return AdapterResult(adapter_name="wikidata_origins")
    query = build_wikidata_sparql(list(qid_to_cricsheet.keys()))
    url = f"{WIKIDATA_SPARQL_ENDPOINT}?format=json&query={urllib.parse.quote(query)}"
    raw = fetch_bytes(url, cache=cache, suffix=".json", force=force)
    payload = json.loads(raw.decode("utf-8"))
    bindings = (payload.get("results") or {}).get("bindings") or []
    people = parse_wikidata_bindings(bindings, qid_to_cricsheet)
    return AdapterResult(adapter_name="wikidata_origins", people=people)
