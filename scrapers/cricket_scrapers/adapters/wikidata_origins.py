"""Wave C Adapter: Wikidata SPARQL biographical & origin club/school enrichment via key_wikidata or key_cricinfo (P2697)."""

from __future__ import annotations

import json
import urllib.parse
from datetime import date
from typing import Any

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import PersonRecord
from ..normalize import is_valid_wikidata_qid, slugify
from .base import AdapterResult

WIKIDATA_SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"


def build_wikidata_sparql(qids: list[str]) -> str:
    values = " ".join(
        f"wd:{qid.strip().upper()}"
        for qid in qids
        if is_valid_wikidata_qid(qid)
    )
    return f"""
SELECT ?item ?itemLabel ?dob ?birthPlaceLabel ?countryLabel ?schoolLabel ?teamLabel WHERE {{
  VALUES ?item {{ {values} }}
  OPTIONAL {{ ?item wdt:P569 ?dob . }}
  OPTIONAL {{ ?item wdt:P19 ?birthPlace . }}
  OPTIONAL {{ ?item wdt:P27 ?country . }}
  OPTIONAL {{ ?item wdt:P69 ?school . }}
  OPTIONAL {{ ?item wdt:P54 ?team . }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
}}
""".strip()


def build_wikidata_sparql_by_cricinfo(cricinfo_ids: list[str]) -> str:
    cleaned = [cid.strip() for cid in cricinfo_ids if cid.strip().isdigit()]
    values = " ".join(f'"{cid}"' for cid in cleaned)
    return f"""
SELECT ?item ?itemLabel ?cid ?dob ?birthPlaceLabel ?countryLabel ?schoolLabel WHERE {{
  VALUES ?cid {{ {values} }}
  ?item wdt:P2697 ?cid .
  OPTIONAL {{ ?item wdt:P569 ?dob . }}
  OPTIONAL {{ ?item wdt:P19 ?birthPlace . }}
  OPTIONAL {{ ?item wdt:P27 ?country . }}
  OPTIONAL {{ ?item wdt:P69 ?school . }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul". }}
}}
""".strip()


def _parse_iso_dob(raw: str | None) -> date | None:
    if not raw or len(raw) < 10:
        return None
    s = raw.strip()
    if s.startswith("+"):
        s = s[1:]
    if len(s) < 10 or s.startswith("-"):
        return None
    try:
        parsed = date.fromisoformat(s[:10])
    except ValueError:
        return None
    if parsed.year < 1700 or parsed > date.today():
        return None
    return parsed


def _clean_label(raw: str | None) -> str | None:
    if not raw:
        return None
    val = raw.strip()
    if val.startswith("Q") and val[1:].isdigit():
        return None
    return val or None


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
        name = _clean_label((row.get("itemLabel") or {}).get("value")) or qid
        rec = by_qid.get(qid)
        if rec is None:
            rec = PersonRecord(
                full_name=name,
                source_id="wikidata",
                nationality=_clean_label((row.get("countryLabel") or {}).get("value")) or "Unknown",
                birth_date=_parse_iso_dob((row.get("dob") or {}).get("value")),
                birth_city=_clean_label((row.get("birthPlaceLabel") or {}).get("value")),
                cricsheet_id=qid_to_cricsheet.get(qid),
                external_ids={"wikidata": qid},
                source_url=f"https://www.wikidata.org/wiki/{qid}",
            )
            by_qid[qid] = rec

        school_lbl = _clean_label((row.get("schoolLabel") or {}).get("value"))
        if school_lbl and not rec.origin_school_slug:
            rec.origin_school_slug = slugify(school_lbl)
        team_lbl = _clean_label((row.get("teamLabel") or {}).get("value"))
        if team_lbl and not rec.origin_club_slug:
            rec.origin_club_slug = slugify(team_lbl)

    return list(by_qid.values())


def parse_wikidata_cricinfo_bindings(
    bindings: list[dict[str, Any]],
    cricinfo_to_cricsheet: dict[str, str],
) -> list[PersonRecord]:
    by_cid: dict[str, PersonRecord] = {}
    for row in bindings:
        cid = (row.get("cid") or {}).get("value", "").strip()
        hex_id = cricinfo_to_cricsheet.get(cid)
        uri = (row.get("item") or {}).get("value", "")
        qid = uri.rsplit("/", 1)[-1]
        if not cid or not hex_id or not qid.startswith("Q"):
            continue
        if cid in by_cid:
            continue
        name = _clean_label((row.get("itemLabel") or {}).get("value")) or f"Player {cid}"
        school_lbl = _clean_label((row.get("schoolLabel") or {}).get("value"))
        by_cid[cid] = PersonRecord(
            full_name=name,
            source_id="wikidata",
            nationality=_clean_label((row.get("countryLabel") or {}).get("value")) or "Unknown",
            birth_date=_parse_iso_dob((row.get("dob") or {}).get("value")),
            birth_city=_clean_label((row.get("birthPlaceLabel") or {}).get("value")),
            cricsheet_id=hex_id,
            external_ids={"wikidata": qid, "cricinfo": cid},
            origin_school_slug=slugify(school_lbl) if school_lbl else None,
            source_url=f"https://www.wikidata.org/wiki/{qid}",
        )
    return list(by_cid.values())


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


def run_by_cricinfo(
    cache: SnapshotCache,
    cricinfo_to_cricsheet: dict[str, str],
    force: bool = False,
) -> AdapterResult:
    if not cricinfo_to_cricsheet:
        return AdapterResult(adapter_name="wikidata_origins")
    query = build_wikidata_sparql_by_cricinfo(list(cricinfo_to_cricsheet.keys()))
    url = f"{WIKIDATA_SPARQL_ENDPOINT}?format=json&query={urllib.parse.quote(query)}"
    raw = fetch_bytes(url, cache=cache, suffix=".json", force=force)
    payload = json.loads(raw.decode("utf-8"))
    bindings = (payload.get("results") or {}).get("bindings") or []
    people = parse_wikidata_cricinfo_bindings(bindings, cricinfo_to_cricsheet)
    return AdapterResult(adapter_name="wikidata_origins", people=people)
