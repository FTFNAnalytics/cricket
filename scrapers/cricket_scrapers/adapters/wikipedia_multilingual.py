"""
Multilingual South Asian Wikipedia Cricketer Harvester (CC-BY-SA 4.0).

Harvests verified Wikidata-linked cricketer articles across 6 major South Asian Wikipedias:
  - Urdu (`ur`), Tamil (`ta`), Telugu (`te`), Marathi (`mr`), Bengali (`bn`), Hindi (`hi`)

Delivers three clean, zero-fabrication wins:
  1. Net-new Wikidata cricketers (`P31=Q5; P106=Q12299841`) discovered via non-English sitelinks
     that were missed by English-only queries.
  2. Native-script search aliases (`person_aliases`, Unicode-preserving normalization) so South Asian
     mobile users can search players in Urdu, Hindi, Marathi, Tamil, Bengali, or Telugu.
  3. Biographical enrichment (`birth_date`, `nationality` when Unknown, `batting_hand`,
     `bowling_style`, `role`) from localized `{{Infobox cricketer}}` templates (which overwhelmingly
     retain English parameter keys!) with Eastern-Arabic/Devanagari/Bengali/Tamil/Telugu digit conversion.

License: CC-BY-SA 4.0 (attributed in `sources.id = 'wikipedia_multilingual'`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
import json
import re
from typing import Any, Sequence
import unicodedata
import urllib.parse

from ..cache import SnapshotCache
from ..http import USER_AGENT, fetch_bytes, post_mediawiki_json_cached
from ..models import PersonRecord, Gender, PlayerRole
from ..normalize import (
    CANONICAL_CRICKET_NATIONS,
    canonicalize_infobox_country,
    is_valid_wikidata_qid,
)
from .wikidata_bulk import FEMALE_P21_QIDS, MALE_P21_QIDS, _run_sparql
from .wikipedia_infobox import (
    normalize_batting_hand,
    normalize_bowling_style,
    normalize_infobox_role,
)

WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
MULTILINGUAL_WIKIS: tuple[str, ...] = ("ur", "hi", "mr", "ta", "bn", "te", "pa")
ALIAS_ONLY_WIKIS: tuple[str, ...] = (
    "de",
    "simple",
    "ml",
    "fa",
    "kn",
    "ne",
    "or",
    "si",
    "mai",
    "sat",
    "af",
    "ja",
    "as",
    "gu",
    "nl",
    "da",
    "sv",
    "vi",
    "id",
    "zh",
    "ms",
    "ru",
    "skr",
    "ps",
    "sd",
)

# Unicode digit translation table (Devanagari, Arabic-Indic/Persian/Urdu, Bengali, Gurmukhi, Tamil, Telugu)
_NATIVE_DIGIT_MAP = str.maketrans(
    {
        **{chr(0x0660 + i): str(i) for i in range(10)},  # Arabic-Indic
        **{chr(0x06F0 + i): str(i) for i in range(10)},  # Extended Arabic-Indic / Urdu
        **{chr(0x0966 + i): str(i) for i in range(10)},  # Devanagari (hi, mr)
        **{chr(0x09E6 + i): str(i) for i in range(10)},  # Bengali (bn)
        **{chr(0x0A66 + i): str(i) for i in range(10)},  # Gurmukhi (pa)
        **{chr(0x0BE6 + i): str(i) for i in range(10)},  # Tamil (ta)
        **{chr(0x0C66 + i): str(i) for i in range(10)},  # Telugu (te)
    }
)

_DISAMBIG_PARENS_RE = re.compile(r"\s*\([^)]*\)\s*$")
_BIRTH_DATE_TMPL_RE = re.compile(
    r"\{\{[^}]*birth[^|}]*\|(?:[^|}]*=\s*[^|}]*\|)*(\d{4})\|(\d{1,2})\|(\d{1,2})",
    re.IGNORECASE,
)
_INFOBOX_FIELD_RE = re.compile(r"^\|\s*([a-zA-Z_]+)\s*=\s*(.+?)\s*$", re.MULTILINE)

# Multilingual country tokens -> canonical English cricket nation
_MULTILINGUAL_COUNTRY_MAP: dict[str, str] = {
    # Hindi / Marathi (Devanagari)
    "भारत": "India",
    "भारतीय": "India",
    "भारतीय महिला": "India",
    "इंडिया": "India",
    "पाकिस्तान": "Pakistan",
    "श्रीलंका": "Sri Lanka",
    "बांग्लादेश": "Bangladesh",
    "अफगानिस्तान": "Afghanistan",
    "अफ़ग़ानिस्तान": "Afghanistan",
    "ऑस्ट्रेलिया": "Australia",
    "ऑस्ट्रेलियाई": "Australia",
    "इंग्लैंड": "England",
    "इंग्लंड": "England",
    "न्यूज़ीलैंड": "New Zealand",
    "न्यूजीलैंड": "New Zealand",
    "दक्षिण अफ्रीका": "South Africa",
    "दक्षिण आफ्रिका": "South Africa",
    "वेस्ट इंडीज": "West Indies",
    "वेस्ट इंडीज़": "West Indies",
    "वेस्टइंडीज़": "West Indies",
    "ज़िम्बाब्वे": "Zimbabwe",
    "जिम्बाब्वे": "Zimbabwe",
    "आयरलैंड": "Ireland",
    "स्कॉटलैंड": "Scotland",
    "नीदरलैंड": "Netherlands",
    "नेपाल": "Nepal",
    # Punjabi (Gurmukhi)
    "ਭਾਰਤ": "India",
    "ਪਾਕਿਸਤਾਨ": "Pakistan",
    "ਇੰਗਲੈਂਡ": "England",
    "ਆਸਟ੍ਰੇਲੀਆ": "Australia",
    "ਨਿਊਜ਼ੀਲੈਂਡ": "New Zealand",
    "ਦੱਖਣੀ ਅਫ਼ਰੀਕਾ": "South Africa",
    "ਸ੍ਰੀਲੰਕਾ": "Sri Lanka",
    "ਸ਼੍ਰੀਲੰਕਾ": "Sri Lanka",
    "ਬੰਗਲਾਦੇਸ਼": "Bangladesh",
    "ਅਫ਼ਗ਼ਾਨਿਸਤਾਨ": "Afghanistan",
    "ਵੈਸਟ ਇੰਡੀਜ਼": "West Indies",
    "ਜ਼ਿੰਬਾਬਵੇ": "Zimbabwe",
    "ਆਇਰਲੈਂਡ": "Ireland",
    "ਸਕਾਟਲੈਂਡ": "Scotland",
    "ਨੀਦਰਲੈਂਡ": "Netherlands",
    "ਨੇਪਾਲ": "Nepal",
    # Urdu
    "پاکستان": "Pakistan",
    "بھارت": "India",
    "انڈیا": "India",
    "ہندوستان": "India",
    "سری لنکا": "Sri Lanka",
    "بنگلہ دیش": "Bangladesh",
    "افغانستان": "Afghanistan",
    "آسٹریلیا": "Australia",
    "انگلستان": "England",
    "انگلینڈ": "England",
    "نیوزی لینڈ": "New Zealand",
    "جنوبی افریقا": "South Africa",
    "جنوبی افریقہ": "South Africa",
    "ویسٹ انڈیز": "West Indies",
    "زمبابوے": "Zimbabwe",
    "آئرلینڈ": "Ireland",
    "اسکاٹ لینڈ": "Scotland",
    "نیدرلینڈز": "Netherlands",
    "نیپال": "Nepal",
    # Bengali
    "বাংলাদেশ": "Bangladesh",
    "ভারত": "India",
    "পাকিস্তান": "Pakistan",
    "শ্রীলঙ্কা": "Sri Lanka",
    "আফগানিস্তান": "Afghanistan",
    "অস্ট্রেলিয়া": "Australia",
    "ইংল্যান্ড": "England",
    "নিউজিল্যান্ড": "New Zealand",
    "দক্ষিণ আফ্রিকা": "South Africa",
    "ওয়েস্ট ইন্ডিজ": "West Indies",
    "জিম্বাবুয়ে": "Zimbabwe",
    "আয়ারল্যান্ড": "Ireland",
    # Tamil
    "இந்தியா": "India",
    "பாக்கித்தான்": "Pakistan",
    "பாகிஸ்தான்": "Pakistan",
    "இலங்கை": "Sri Lanka",
    "வங்காளதேசம்": "Bangladesh",
    "ஆப்கானித்தான்": "Afghanistan",
    "ஆஸ்திரேலியா": "Australia",
    "ஆத்திரேலியா": "Australia",
    "இங்கிலாந்து": "England",
    "நியூசிலாந்து": "New Zealand",
    "தென்னாப்பிரிக்கா": "South Africa",
    "மேற்கிந்தியத் தீவுகள்": "West Indies",
    "சிம்பாப்வே": "Zimbabwe",
    "அயர்லாந்து": "Ireland",
    # Telugu
    "భారతదేశం": "India",
    "భారత్": "India",
    "పాకిస్తాన్": "Pakistan",
    "శ్రీలంక": "Sri Lanka",
    "బంగ్లాదేశ్": "Bangladesh",
    "ఆఫ్ఘనిస్తాన్": "Afghanistan",
    "ఆస్ట్రేలియా": "Australia",
    "ఇంగ్లాండ్": "England",
    "న్యూజిలాండ్": "New Zealand",
    "దక్షిణాఫ్రికా": "South Africa",
    "వెస్టిండీస్": "West Indies",
    "జింబాబ్వే": "Zimbabwe",
    "ఐర్లాండ్": "Ireland",
}


def normalize_unicode_alias(raw: str) -> str:
    """
    Unicode-preserving alias normalizer for South Asian native-script search recall.
    Applies NFKC normalization, strips zero-width joiners/disambiguators/punctuation,
    collapses whitespace, and lowercases Latin while preserving Indic/Arabic letters.
    """
    if not raw:
        return ""
    s = _DISAMBIG_PARENS_RE.sub("", raw).strip()
    s = unicodedata.normalize("NFKC", s)
    # Remove ZWJ/ZWNJ/BOM formatting characters
    s = re.sub(r"[\u200b-\u200f\ufeff]", "", s)
    # Keep letters, combining marks (essential for Devanagari/Tamil/Telugu/Bengali matras!), numbers, and spaces
    kept: list[str] = []
    for ch in s:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "M", "N"):
            kept.append(ch.lower())
        elif ch.isspace() or ch in ("-", "–", "—", "_", "'", "’", "."):
            kept.append(" ")
    return re.sub(r"\s+", " ", "".join(kept)).strip()


def translate_native_digits(text: str) -> str:
    return (text or "").translate(_NATIVE_DIGIT_MAP)


def canonicalize_multilingual_country(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = re.sub(r"\[\[([^|\]]+)\|?[^\]]*\]\]", r"\1", raw)
    cleaned = re.sub(r"\{\{[^}]+\}\}|<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:–—-")
    if not cleaned:
        return None
    canon = canonicalize_infobox_country(cleaned)
    if canon and canon in CANONICAL_CRICKET_NATIONS:
        return canon
    for token, nation in _MULTILINGUAL_COUNTRY_MAP.items():
        if token in cleaned:
            return nation
    return None


@dataclass(slots=True)
class UnicodeAliasRecord:
    wikidata_qid: str
    alias_name: str
    normalized_alias: str
    source_id: str = "wikipedia_multilingual"


@dataclass(slots=True)
class MultilingualBioUpdate:
    qid: str
    nationality: str | None = None
    birth_date: date | None = None
    batting_hand: str | None = None
    bowling_style: str | None = None
    role: PlayerRole | None = None


@dataclass(slots=True)
class WikipediaMultilingualResult:
    new_people: list[PersonRecord] = field(default_factory=list)
    aliases: list[UnicodeAliasRecord] = field(default_factory=list)
    bio_updates: list[MultilingualBioUpdate] = field(default_factory=list)
    sitelinks_by_lang: dict[str, int] = field(default_factory=dict)
    new_qids_discovered: int = 0
    new_qids_verified: int = 0
    aliases_emitted: int = 0
    bio_pages_fetched: int = 0


def _claim_item_qids(claims: dict[str, Any], prop: str) -> list[str]:
    vals: list[str] = []
    for stmt in claims.get(prop) or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, dict) and isinstance(dv.get("id"), str):
            q = dv["id"].upper()
            if is_valid_wikidata_qid(q):
                vals.append(q)
    return vals


def _claim_strings(claims: dict[str, Any], prop: str) -> list[str]:
    vals: list[str] = []
    for stmt in claims.get(prop) or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, str) and dv.strip():
            vals.append(dv.strip())
    return vals


def _claim_birth_date(claims: dict[str, Any]) -> date | None:
    for stmt in claims.get("P569") or []:
        dv = ((stmt.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(dv, dict):
            time_str = str(dv.get("time") or "")
            prec = int(dv.get("precision") or 0)
            if prec >= 11:
                m = re.match(r"^[+](\d{4})-(\d{2})-(\d{2})T", time_str)
                if m:
                    yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    if 1700 <= yr <= 2020 and 1 <= mo <= 12 and 1 <= dy <= 31:
                        try:
                            return date(yr, mo, dy)
                        except ValueError:
                            pass
    return None


def _fetch_wikidata_entities_batch(
    qids: Sequence[str],
    cache: SnapshotCache,
    force: bool = False,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    ordered = sorted({q.upper() for q in qids if is_valid_wikidata_qid(q)})
    for i in range(0, len(ordered), 50):
        batch = ordered[i : i + 50]
        url = (
            f"{WIKIDATA_API_URL}?action=wbgetentities&ids={'|'.join(batch)}"
            "&props=claims|labels&languages=en|mul|hi|ur|mr|ta|bn|te|pa&format=json"
        )
        try:
            raw = fetch_bytes(url, cache=cache, suffix=".json", force=force, timeout=30)
            payload = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for qid, ent in (payload.get("entities") or {}).items():
            if isinstance(ent, dict) and "missing" not in ent:
                out[qid.upper()] = ent
    return out


def parse_multilingual_infobox(qid: str, wikitext: str) -> MultilingualBioUpdate | None:
    """Extract canonical bio hints (nationality, birth_date, styles, role) from localized {{Infobox cricketer}}."""
    if not wikitext or "infobox" not in wikitext.lower():
        return None
    norm_wt = translate_native_digits(wikitext[:6000])
    fields: dict[str, str] = {}
    for m in _INFOBOX_FIELD_RE.finditer(norm_wt):
        k = m.group(1).strip().lower()
        if k not in fields:
            fields[k] = m.group(2).strip()

    nat = canonicalize_multilingual_country(fields.get("country") or fields.get("international"))
    dob: date | None = None
    bd_raw = fields.get("birth_date") or ""
    bm = _BIRTH_DATE_TMPL_RE.search(bd_raw)
    if bm:
        yr, mo, dy = int(bm.group(1)), int(bm.group(2)), int(bm.group(3))
        if 1700 <= yr <= 2020 and 1 <= mo <= 12 and 1 <= dy <= 31:
            try:
                dob = date(yr, mo, dy)
            except ValueError:
                pass
    bh = normalize_batting_hand(fields.get("batting"))
    bs = normalize_bowling_style(fields.get("bowling"))
    role = normalize_infobox_role(fields.get("role"))
    if not any((nat, dob, bh, bs, role)):
        return None
    return MultilingualBioUpdate(
        qid=qid,
        nationality=nat,
        birth_date=dob,
        batting_hand=bh,
        bowling_style=bs,
        role=role,
    )


def run(
    cache: SnapshotCache,
    *,
    existing_qids: set[str] | None = None,
    bio_gap_qids: set[str] | None = None,
    langs: Sequence[str] = MULTILINGUAL_WIKIS,
    alias_only_langs: Sequence[str] = (),
    bio_enrich_limit: int = 2500,
    force: bool = False,
) -> WikipediaMultilingualResult:
    """
    Execute multilingual Wikipedia harvest.
    Languages in `alias_only_langs` emit native-script aliases strictly for `qid in known_qids`
    and never create new Wikidata person candidates.
    """
    res = WikipediaMultilingualResult()
    known_qids = {q.upper() for q in (existing_qids or set())}
    gaps = {q.upper() for q in (bio_gap_qids or set())}
    alias_only_set = {lang.strip().lower() for lang in alias_only_langs if lang and lang.strip()}
    ordered_langs: list[str] = []
    seen_langs: set[str] = set()
    for raw_lang in (*langs, *alias_only_langs):
        lang = raw_lang.strip().lower()
        if lang and lang not in seen_langs:
            seen_langs.add(lang)
            ordered_langs.append(lang)

    qid_to_lang_titles: dict[str, list[tuple[str, str]]] = {}
    new_qids: set[str] = set()
    seen_alias_keys: set[tuple[str, str]] = set()

    for lang in ordered_langs:
        is_alias_only = lang in alias_only_set
        query = f"""
SELECT ?item ?title WHERE {{
  ?item wdt:P31 wd:Q5 ; wdt:P106 wd:Q12299841 .
  ?a schema:about ?item ; schema:isPartOf <https://{lang}.wikipedia.org/> ; schema:name ?title .
}}
"""
        try:
            bindings = _run_sparql(query, cache=cache, force=force, timeout=90)
        except Exception:  # noqa: BLE001
            res.sitelinks_by_lang[lang] = 0
            continue
        res.sitelinks_by_lang[lang] = len(bindings)
        for row in bindings:
            uri = (row.get("item") or {}).get("value") or ""
            raw_title = (row.get("title") or {}).get("value") or ""
            qid = uri.rsplit("/", 1)[-1].upper()
            if not is_valid_wikidata_qid(qid) or not raw_title:
                continue
            if is_alias_only and qid not in known_qids:
                continue
            clean_alias = _DISAMBIG_PARENS_RE.sub("", raw_title).strip()
            norm_alias = normalize_unicode_alias(clean_alias)
            if not is_alias_only and qid not in known_qids:
                new_qids.add(qid)
            if not is_alias_only:
                qid_to_lang_titles.setdefault(qid, []).append((lang, raw_title))
            if clean_alias and norm_alias and len(clean_alias) <= 100:
                akey = (qid, norm_alias)
                if akey not in seen_alias_keys:
                    seen_alias_keys.add(akey)
                    res.aliases.append(
                        UnicodeAliasRecord(
                            wikidata_qid=qid,
                            alias_name=clean_alias,
                            normalized_alias=norm_alias,
                        )
                    )

    res.aliases_emitted = len(res.aliases)
    res.new_qids_discovered = len(new_qids)

    # Fetch Wikidata entities for brand-new QIDs discovered only via non-English Wikipedias
    if new_qids:
        entities = _fetch_wikidata_entities_batch(sorted(new_qids), cache=cache, force=force)
        for qid in sorted(new_qids):
            ent = entities.get(qid)
            if not ent:
                continue
            claims = ent.get("claims") or {}
            if "Q5" not in set(_claim_item_qids(claims, "P31")):
                continue
            if "Q12299841" not in set(_claim_item_qids(claims, "P106")):
                continue
            labels = ent.get("labels") or {}
            raw_name = (
                (labels.get("en") or {}).get("value")
                or (labels.get("mul") or {}).get("value")
            )
            if not raw_name:
                # Fallback strictly to Latin-script check or skip non-Latin primary display names lacking en/mul label
                # so canonical English URLs/slugs remain clean (native title still stored as person_aliases!)
                continue
            full_name = _DISAMBIG_PARENS_RE.sub("", str(raw_name).strip()).strip()
            if not full_name or len(full_name) < 3 or re.fullmatch(r"Q\d+", full_name):
                continue

            p21 = set(_claim_item_qids(claims, "P21"))
            gender: Gender = "men"
            gender_verified = False
            if p21 & FEMALE_P21_QIDS:
                gender = "women"
                gender_verified = True
            elif p21 & MALE_P21_QIDS:
                gender = "men"
                gender_verified = True

            dob = _claim_birth_date(claims)
            p2697 = _claim_strings(claims, "P2697")
            p2698 = _claim_strings(claims, "P2698")
            ext_ids: dict[str, str] = {"wikidata": qid}
            if p2697:
                ext_ids["cricinfo_key"] = p2697[0]
            if p2698:
                ext_ids["cricketarchive_key"] = p2698[0]

            res.new_people.append(
                PersonRecord(
                    full_name=full_name,
                    source_id="wikidata",
                    nationality="Unknown",
                    gender=gender,
                    birth_date=dob,
                    birth_year=dob.year if dob else None,
                    external_ids=ext_ids,
                    source_url=f"https://www.wikidata.org/wiki/{qid}",
                    gender_verified=gender_verified,
                )
            )
            res.new_qids_verified += 1
            gaps.add(qid)

    # Enrich bio gaps (Unknown nationality / missing DOB / missing styles) from localized infoboxes
    target_by_lang: dict[str, list[tuple[str, str]]] = {}
    enriched_qids: set[str] = set()
    budget = 0
    for qid in sorted(gaps):
        if qid not in qid_to_lang_titles:
            continue
        if bio_enrich_limit > 0 and budget >= bio_enrich_limit:
            break
        lang, title = qid_to_lang_titles[qid][0]
        target_by_lang.setdefault(lang, []).append((qid, title))
        budget += 1

    for lang, items in sorted(target_by_lang.items()):
        api_url = f"https://{lang}.wikipedia.org/w/api.php"
        for i in range(0, len(items), 50):
            chunk = items[i : i + 50]
            titles = [t for _, t in chunk]
            title_to_qid = {t.replace("_", " ").casefold(): q for q, t in chunk}
            ck = f"wmulti:{lang}:{hashlib.sha256('|'.join(titles).encode('utf-8')).hexdigest()[:18]}"
            try:
                payload = post_mediawiki_json_cached(
                    cache,
                    ck,
                    {
                        "action": "query",
                        "titles": "|".join(titles),
                        "prop": "revisions",
                        "rvprop": "content",
                        "rvslots": "main",
                        "redirects": "1",
                        "format": "json",
                        "formatversion": "2",
                    },
                    api_url=api_url,
                    force=force,
                    pace_seconds=0.06,
                )
            except Exception:  # noqa: BLE001
                continue
            qobj = payload.get("query") or {}
            norm_map = {n["from"].replace("_", " ").casefold(): n["to"] for n in (qobj.get("normalized") or [])}
            redir_map = {r["from"].replace("_", " ").casefold(): r["to"] for r in (qobj.get("redirects") or [])}
            pages_by_title = {
                str(p.get("title") or "").replace("_", " ").casefold(): p
                for p in (qobj.get("pages") or [])
                if p.get("title") and not p.get("missing")
            }
            for raw_t_cf, qid in title_to_qid.items():
                if qid in enriched_qids:
                    continue
                cur = raw_t_cf
                for _ in range(4):
                    if cur in norm_map:
                        cur = norm_map[cur].replace("_", " ").casefold()
                    elif cur in redir_map:
                        cur = redir_map[cur].replace("_", " ").casefold()
                    else:
                        break
                p = pages_by_title.get(cur)
                if not p:
                    continue
                revs = p.get("revisions") or []
                if not revs:
                    continue
                wt = ((revs[0].get("slots") or {}).get("main") or {}).get("content") or ""
                if not wt:
                    continue
                res.bio_pages_fetched += 1
                upd = parse_multilingual_infobox(qid, wt)
                if upd is not None:
                    res.bio_updates.append(upd)
                    enriched_qids.add(qid)

    return res
