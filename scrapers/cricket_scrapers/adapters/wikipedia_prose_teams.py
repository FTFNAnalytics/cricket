"""
English Wikipedia Lead-Prose & Category Harvester for Non-Indexable / Unknown-Bio Cricketer Stubs (CC-BY-SA 4.0).

Unlocks indexability and resolves Unknown nationalities/roles/origin clubs for verified Wikidata
cricketers whose Wikipedia pages have sparse/empty infobox stat tables (e.g.,
"He played in two first-class matches for [[Queensland cricket team|Queensland]] in 1945/46",
"He made his Twenty20 debut for [[Kabul Eagles]] in 2020", "[[Category:Queensland cricketers]]",
"[[Category:Australian cricketers]]", "[[Category:People educated at Eton College]]").

Strict Zero-Fabrication Guardrails:
  - Emits ONLY `coverage_status = 'roster_only'` (`matches = 0`, all stat fields NULL) stints.
  - Requires explicit 4-digit career year (1801..current year) in the matching prose sentence (never uses
    birth/death years as season years!).
  - Maps teams strictly through `classify_p54_team()` (100% slug parity with existing DB) and
    verifies gender parity against `competition.gender`.
  - Resolves nationality ONLY when DB nationality is NULL/'Unknown', using canonicalized
    cricketer categories (`canonicalize_infobox_country()`).
  - Links `origin_school_id` ONLY against pre-existing `teams` rows with `team_type IN ('school','university')`.
  - Enforces 1-to-1 QID -> enwiki article ownership (never links through redirects to list pages).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
import re
from typing import Any, Sequence
import urllib.parse

from ..cache import SnapshotCache
from ..http import MEDIAWIKI_API_URL, post_mediawiki_json_cached
from ..models import CompetitionSeasonMeta, CricketFormat, Gender, PlayerSeasonAggregate
from ..normalize import CANONICAL_CRICKET_NATIONS, canonicalize_infobox_country, slugify
from .wikidata_bulk import (
    P54_COMPETITION_DEFS,
    P54_COMPETITION_FORMAT_GENDER,
    classify_p54_team,
)
from .wikipedia_infobox import _extract_lead_prose, _extract_prose_bio_hints

WOMENS_DOMESTIC_COMP_META = (
    "womens-domestic-cricket-archive",
    "Women's Domestic Cricket Archive",
    "W-DOM",
    "list_a",
    "women",
    3,
    "Global",
    "National Cricket Boards",
)

# High-precision prose team+year matchers (only explicit team-appearance sentences)
_PROSE_PLAYED_FOR_RE = re.compile(
    r"(?:played|appeared|represented|turned\s+out|competed|made\s+(?:his|her)\s+(?:first[- ]class|list\s+a|twenty20|t20|test|one\s+day|odi|domestic|senior|professional)\s+debut)"
    r"[^.\n]{0,95}?"
    r"\b(?:for|with|representing)\s+\[\[([^|\]]+)(?:\|[^\]]+)?\]\]"
    r"([^.\n]{0,100})",
    re.IGNORECASE,
)

# Explicit career year matcher (ignores "born YYYY", "died YYYY", and ref dates)
_CAREER_YEAR_RE = re.compile(r"\b(18[0-9]{2}|19[0-9]{2}|20[012][0-9])\b")
_BORN_DIED_YEAR_RE = re.compile(
    r"\b(?:born|died|aged)\s+(?:in\s+)?(?:c\.?\s*)?(?:\d{1,2}\s+\w+\s+|\w+\s+\d{1,2},?\s+)?\d{4}\b",
    re.IGNORECASE,
)

# Category demonym/nation cricketer extractor
_CAT_NATION_RE = re.compile(
    r"^Category:([A-Za-z][A-Za-z\s\-']+?)\s+(?:women'?s?\s+)?(?:Test\s+|One\s+Day\s+International\s+|Twenty20\s+International\s+|first[- ]class\s+|List\s+A\s+|Twenty20\s+)?cricketers$",
    re.IGNORECASE,
)
_CAT_TEAM_SKIP_TOKENS = (
    "cricketers by ",
    "cricket biography",
    "stubs",
    "century",
    "born",
    "death",
    "living people",
    "disambiguation",
    "cricketers from ",
    "expatriate ",
    "captains",
    "wicket-keepers",
    "coaches",
    "umpires",
    "selectors",
    "lists of ",
)
_CAT_SCHOOL_RE = re.compile(
    r"^Category:(?:People\s+educated\s+at|Alumni\s+of|Educated\s+at)\s+(.+)$",
    re.IGNORECASE,
)
_SCHOOL_PREFIX_STRIP_RE = re.compile(r"^(?:the\s+)", re.IGNORECASE)

_YEAR_FILTER_NON_SEASON_CONTEXT = re.compile(
    r"(?:access[- ]?date|retrieved|archived|published|\|\s*date\s*=)",
    re.IGNORECASE,
)

# Explicitly disallow international cap/match formats for Wikipedia prose roster_only stints
_FORBIDDEN_PROSE_FORMATS: frozenset[str] = frozenset({"test", "odi", "t20i", "franchise_t20"})


@dataclass(slots=True)
class ProseBioUpdate:
    qid: str
    nationality: str | None = None
    batting_hand: str | None = None
    bowling_style: str | None = None
    role: str | None = None
    origin_school_slug: str | None = None
    origin_club_slug: str | None = None


@dataclass(slots=True)
class WikipediaProseTeamsResult:
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    bio_updates: list[ProseBioUpdate] = field(default_factory=list)
    targets_requested: int = 0
    pages_fetched: int = 0
    redirects_to_lists_skipped: int = 0
    failed_batches: int = 0
    stints_emitted: int = 0
    nationalities_found: int = 0
    roles_or_styles_found: int = 0
    schools_matched: int = 0
    origin_clubs_matched: int = 0


_LEAD_SUBJECT_LIFESPAN_RE = re.compile(
    r"(?:'''[^'\n]+'''|^[A-Z][A-Za-z'.,\-]*(?:\s+(?:van|de|der|da|di|le|la|al|el|ul|[A-Z][A-Za-z'.,\-]*)){0,5})"
    r"(?:\s+(?!(?:is|was|played|coached|represented|represents|appeared|captained|led|won|scored|bowled|served|managed|retired|became|began|made|who|for|in|at|with|and|the|a|an)\b)[A-Za-z'.,\-]+){0,3}"
    r"\s*\(([^)\n]{4,120})\)"
)
_LIFESPAN_DEATH_YEAR_RE = re.compile(
    r"(?:1[789]\d{2}|20[012]\d)\s*[–\-—]\s*(?:c\.?\s*)?(?:\d{1,2}\s+[A-Za-z]+\s+|[A-Za-z]+\s+\d{1,2},?\s+)?(1[789]\d{2}|20[012]\d)\b",
    re.IGNORECASE,
)
_RELATIVE_DIED_PREFIX_RE = re.compile(
    r"(?i:\b(?:father|mother|parents?|brother|sister|wife|husband|spouse|(?<!,\s)son(?!\s+of\b)|(?<!,\s)daughter(?!\s+of\b)|uncle|aunt|cousin|grandfather|grandmother|mentor|coach|friend|teammate))"
    r"(?:,\s*[A-Z][A-Za-z'.\-]*(?:\s+[A-Z][A-Za-z'.\-]*){0,3},?|\s+[A-Z][A-Za-z'.\-]*(?:\s+[A-Z][A-Za-z'.\-]*){0,2})?"
    r"(?:\s+(?i:also|had|has|subsequently|later|then|tragically|unexpectedly))*\s+$"
)
_DIED_YEAR_RE = re.compile(
    r"\bdied\b[^.\n]{0,40}?\b(?:c\.?\s*)?(1[789]\d{2}|20[012]\d)\b",
    re.IGNORECASE,
)
_PRE_YEAR_DISAMBIG_RE = re.compile(r"\(\s*pre-\d{4}\s*\)", re.IGNORECASE)
_PROSE_WIKILINK_PIPE_RE = re.compile(r"\[\[[^|\]]+\|([^\]]+)\]\]")
_PROSE_CIT_TPL_PREFIXES: tuple[str, ...] = (
    "cite",
    "citation",
    "sfn",
    "sfnp",
    "sfnm",
    "efn",
    "harv",
    "refn",
    "note",
    "cn",
    "citation needed",
    "dead link",
)


def _strip_prose_citation_templates(text: str) -> str:
    """Remove balanced (and unclosed trailing) {{cite...}}/{{sfn...}}/{{efn...}}/{{harv...}}/{{cn...}} templates from prose tails."""
    n = len(text)
    out: list[str] = []
    pos = 0
    i = 0
    while i < n - 1:
        if text[i] == "{" and text[i + 1] == "{":
            start = i
            depth = 1
            j = i + 2
            while j < n - 1 and depth > 0:
                if text[j] == "{" and text[j + 1] == "{":
                    depth += 1
                    j += 2
                elif text[j] == "}" and text[j + 1] == "}":
                    depth -= 1
                    j += 2
                else:
                    j += 1
            if depth == 0:
                inner = text[start + 2 : j - 2]
                head = re.split(r"[|\n]", inner, maxsplit=1)[0].strip().lower()
                if any(
                    head == p or head.startswith(f"{p} ") or head.startswith(f"{p}-") or head.startswith(f"{p}_")
                    for p in _PROSE_CIT_TPL_PREFIXES
                ):
                    out.append(text[pos:start])
                    out.append(" ")
                    pos = j
                i = j
                continue
            else:
                inner = text[start + 2 :]
                head = re.split(r"[|\n]", inner, maxsplit=1)[0].strip().lower()
                if any(
                    head == p or head.startswith(f"{p} ") or head.startswith(f"{p}-") or head.startswith(f"{p}_")
                    for p in _PROSE_CIT_TPL_PREFIXES
                ):
                    out.append(text[pos:start])
                    out.append(" ")
                    pos = n
                    break
        i += 1
    if pos == 0:
        return text
    out.append(text[pos:])
    return "".join(out)


def _extract_death_year_from_lead(text: str) -> int | None:
    """Extract death year from the bolded subject's lead lifespan parenthetical or explicit 'died ... YYYY'."""
    if not text:
        return None
    current_year = date.today().year
    scope = text[:1200]
    # Anchor lifespan strictly to the subject's opening parenthetical so living players'
    # club/coaching spans like '(1985–1990)' later in the lead never masquerade as death years.
    sm = _LEAD_SUBJECT_LIFESPAN_RE.search(scope)
    if sm:
        paren_body = sm.group(1)
        lm = _LIFESPAN_DEATH_YEAR_RE.search(paren_body)
        if lm:
            yr = int(lm.group(1))
            if 1701 <= yr <= current_year:
                return yr
    for dm in _DIED_YEAR_RE.finditer(scope):
        prefix = scope[max(0, dm.start() - 64) : dm.start()]
        if _RELATIVE_DIED_PREFIX_RE.search(prefix):
            continue
        yr = int(dm.group(1))
        if 1701 <= yr <= current_year:
            return yr
    return None


def _extract_first_career_year(
    tail_text: str,
    birth_year: int | None = None,
    death_year: int | None = None,
) -> int | None:
    """Extract the first valid career year (1801..current year) from a prose sentence tail."""
    if not tail_text:
        return None
    current_year = date.today().year
    cleaned = _strip_prose_citation_templates(tail_text)
    if _YEAR_FILTER_NON_SEASON_CONTEXT.search(cleaned):
        cleaned = re.split(r"<ref|\{\{", cleaned, maxsplit=1)[0]
    cleaned = _PROSE_WIKILINK_PIPE_RE.sub(r"\1", cleaned)
    cleaned = _PRE_YEAR_DISAMBIG_RE.sub(" ", cleaned)
    cleaned = _BORN_DIED_YEAR_RE.sub(" ", cleaned)
    for m in _CAREER_YEAR_RE.finditer(cleaned):
        yr = int(m.group(1))
        if yr < 1801 or yr > current_year:
            continue
        if birth_year is not None and yr < birth_year + 12:
            continue
        if death_year is not None and yr > death_year:
            continue
        return yr
    return None


def _ensure_comp_meta(
    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta],
    comp_slug: str,
    season_year: int,
) -> tuple[CricketFormat, Gender] | None:
    season_label = str(season_year)
    if comp_slug == WOMENS_DOMESTIC_COMP_META[0]:
        c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = WOMENS_DOMESTIC_COMP_META
    else:
        cdef = P54_COMPETITION_DEFS.get(comp_slug)
        if cdef is None:
            return None
        c_name, c_short, c_tier, c_country, c_body = cdef
        c_fmt, c_gen = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
        c_slug = comp_slug
    if c_fmt in _FORBIDDEN_PROSE_FORMATS:
        return None
    key = (c_slug, season_label)
    if key not in comp_metas:
        comp_metas[key] = CompetitionSeasonMeta(
            competition_slug=c_slug,
            competition_name=c_name,
            short_name=c_short,
            format=c_fmt,  # type: ignore[arg-type]
            gender=c_gen,  # type: ignore[arg-type]
            tier_level=c_tier,
            country=c_country,
            governing_body=c_body,
            season_label=season_label,
            season_start_year=season_year,
            coverage_status="roster_only",
            source_id="wikipedia",
            source_url="https://en.wikipedia.org",
        )
    return (c_fmt, c_gen)  # type: ignore[return-value]


def parse_prose_page(
    qid: str,
    page_title: str,
    wikitext: str,
    categories: Sequence[str],
    *,
    player_name: str,
    gender: Gender,
    existing_nationality: str | None,
    birth_year: int | None,
    known_school_slug_by_name: dict[str, str],
    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta],
) -> tuple[ProseBioUpdate | None, list[PlayerSeasonAggregate]]:
    """Parse a single English Wikipedia cricketer article for verified prose teams, categories, nationality, and styles."""
    if not wikitext:
        return None, []
    low_wt = wikitext.lower()
    low_cats = [c.lower() for c in categories]
    if any("disambiguation" in c for c in low_cats):
        return None, []
    # Strict cricketer gate: require cricket signal in prose or categories
    if "cricket" not in low_wt[:2000] and not any("cricket" in c for c in low_cats):
        return None, []

    article_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(page_title.replace(' ', '_'))}"

    # 1. Bio hints (nationality if Unknown, batting/bowling/role)
    lead = _extract_lead_prose(wikitext)
    death_year = _extract_death_year_from_lead(lead or wikitext)
    bat_hand, bowl_style, role_hint, prose_nat = _extract_prose_bio_hints(wikitext)
    resolved_nat: str | None = None
    if not existing_nationality or existing_nationality == "Unknown":
        if prose_nat and prose_nat in CANONICAL_CRICKET_NATIONS:
            resolved_nat = prose_nat
        else:
            for cat in categories:
                cm = _CAT_NATION_RE.match(cat.strip())
                if not cm:
                    continue
                cand = cm.group(1).strip()
                if any(tok in cand.lower() for tok in ("county", "university", "club", "region", "division", "province")):
                    continue
                canon = canonicalize_infobox_country(cand)
                if canon and canon in CANONICAL_CRICKET_NATIONS:
                    resolved_nat = canon
                    break

    # 2. School/university category link (matched ONLY against existing DB schools!)
    matched_school_slug: str | None = None
    for cat in categories:
        sm = _CAT_SCHOOL_RE.match(cat.strip())
        if not sm:
            continue
        raw_school = _SCHOOL_PREFIX_STRIP_RE.sub("", sm.group(1).strip()).strip()
        # Strip trailing disambiguator like ", Oxford" or "(school)"
        cand_keys = [
            raw_school.casefold(),
            re.sub(r"\s*\([^)]*\)\s*$", "", raw_school).strip().casefold(),
            raw_school.split(",")[0].strip().casefold(),
        ]
        for ck in cand_keys:
            if ck in known_school_slug_by_name:
                matched_school_slug = known_school_slug_by_name[ck]
                break
        if matched_school_slug:
            break

    # 3. Extract verified team stints from lead prose ("played/debut/represented for [[Team]] ... YYYY")
    stints: list[PlayerSeasonAggregate] = []
    seen_stint_keys: set[tuple[str, str, str]] = set()
    origin_club_slug: str | None = None

    prose_scope = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^/>]*/>", " ", wikitext[:4500], flags=re.I | re.S)
    for m in _PROSE_PLAYED_FOR_RE.finditer(prose_scope):
        raw_team = m.group(1).strip()
        tail = m.group(2) or ""
        if "#" in raw_team or ":" in raw_team:
            continue
        clean_team = re.sub(r"\s*\([^)]*\)\s*$", "", raw_team).strip()
        p54 = classify_p54_team(None, clean_team)
        if p54 is None:
            p54 = classify_p54_team(None, f"{clean_team} cricket team")
        if p54 is None:
            continue
        tslug, tname, ttype, country, comp_slug = p54
        if ttype in ("grade_club", "county", "academy", "domestic_state") and origin_club_slug is None:
            origin_club_slug = tslug
        comp_def = P54_COMPETITION_DEFS.get(comp_slug)
        if comp_def is None:
            continue
        comp_fmt, comp_gender = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
        # Strictly avoid test/odi/t20i/franchise_t20 roster_only pollution from Wikipedia prose
        if comp_fmt in _FORBIDDEN_PROSE_FORMATS:
            continue
        if gender == "women" and comp_gender == "men":
            comp_slug = WOMENS_DOMESTIC_COMP_META[0]
            comp_fmt = "list_a"
            comp_gender = "women"
        if comp_gender != gender:
            continue

        yr = _extract_first_career_year(tail, birth_year=birth_year, death_year=death_year)
        if yr is None:
            continue
        skey = (comp_slug, str(yr), tslug)
        if skey in seen_stint_keys:
            continue
        meta_fg = _ensure_comp_meta(comp_metas, comp_slug, yr)
        if meta_fg is None:
            continue
        meta_fmt, meta_gen = meta_fg
        if meta_gen != gender:
            continue
        seen_stint_keys.add(skey)
        stints.append(
            PlayerSeasonAggregate(
                cricsheet_id=None,
                wikidata_qid=qid,
                player_name=player_name,
                team_slug=tslug,
                team_name=tname,
                team_type=ttype,
                team_country=country,
                competition_slug=comp_slug,
                season_label=str(yr),
                season_start_year=yr,
                format=meta_fmt,
                matches=0,
                source_id="wikipedia",
                source_url=article_url,
            )
        )

    # 4. Also check [[Category:<Team> cricketers]] for origin club linking (and stint if single explicit year in prose)
    fallback_yr = _extract_first_career_year(lead, birth_year=birth_year, death_year=death_year) if not stints else None
    for cat in categories:
        low_c = cat.lower()
        if any(tok in low_c for tok in _CAT_TEAM_SKIP_TOKENS):
            continue
        cm = re.match(r"^Category:(.+?)\s+cricketers$", cat.strip(), flags=re.IGNORECASE)
        if not cm:
            continue
        team_cand = cm.group(1).strip()
        # Skip plain nationality categories
        if canonicalize_infobox_country(team_cand):
            continue
        p54 = classify_p54_team(None, team_cand)
        if p54 is None:
            p54 = classify_p54_team(None, f"{team_cand} cricket team")
        if p54 is None:
            continue
        tslug, tname, ttype, country, comp_slug = p54
        if ttype in ("grade_club", "county", "academy", "domestic_state") and origin_club_slug is None:
            origin_club_slug = tslug
        if fallback_yr is not None and not stints:
            comp_fmt, comp_gender = P54_COMPETITION_FORMAT_GENDER.get(comp_slug, ("first_class", "men"))
            if comp_fmt in _FORBIDDEN_PROSE_FORMATS:
                continue
            if gender == "women" and comp_gender == "men":
                comp_slug = WOMENS_DOMESTIC_COMP_META[0]
                comp_fmt = "list_a"
                comp_gender = "women"
            if comp_gender != gender:
                continue
            meta_fg = _ensure_comp_meta(comp_metas, comp_slug, fallback_yr)
            if meta_fg is None or meta_fg[1] != gender:
                continue
            skey = (comp_slug, str(fallback_yr), tslug)
            if skey not in seen_stint_keys:
                seen_stint_keys.add(skey)
                stints.append(
                    PlayerSeasonAggregate(
                        cricsheet_id=None,
                        wikidata_qid=qid,
                        player_name=player_name,
                        team_slug=tslug,
                        team_name=tname,
                        team_type=ttype,
                        team_country=country,
                        competition_slug=comp_slug,
                        season_label=str(fallback_yr),
                        season_start_year=fallback_yr,
                        format=meta_fg[0],
                        matches=0,
                        source_id="wikipedia",
                        source_url=article_url,
                    )
                )

    has_bio = any((resolved_nat, bat_hand, bowl_style, role_hint, matched_school_slug, origin_club_slug))
    bio_update = (
        ProseBioUpdate(
            qid=qid,
            nationality=resolved_nat,
            batting_hand=bat_hand,
            bowling_style=bowl_style,
            role=role_hint,
            origin_school_slug=matched_school_slug,
            origin_club_slug=origin_club_slug,
        )
        if has_bio
        else None
    )
    return bio_update, stints


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", " ", (title or "").replace("_", " ").strip()).casefold()


def run(
    cache: SnapshotCache,
    targets: Sequence[dict[str, Any]],
    *,
    known_school_slug_by_name: dict[str, str] | None = None,
    title_to_owner_qid: dict[str, str] | None = None,
    batch_size: int = 50,
    limit: int = 0,
    force: bool = False,
) -> WikipediaProseTeamsResult:
    """
    Fetch English Wikipedia lead prose + categories for target QIDs (non-indexable or Unknown-nat stubs)
    and emit zero-fabrication roster_only stints + nationality/style/school/club links.

    Each target dict expects: qid, title, full_name, gender, nationality, birth_year.
    """
    res = WikipediaProseTeamsResult()
    schools_map = known_school_slug_by_name or {}
    owner_lookup: dict[str, str] = (
        {_norm_title(k): v.strip().upper() for k, v in title_to_owner_qid.items() if k and v}
        if title_to_owner_qid
        else {}
    )

    ordered = sorted(
        (t for t in targets if t.get("qid") and t.get("title")),
        key=lambda t: str(t["qid"]).upper(),
    )
    if limit > 0:
        ordered = ordered[:limit]
    res.targets_requested = len(ordered)
    if not ordered:
        return res

    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}
    used_article_urls: set[str] = set()

    for i in range(0, len(ordered), batch_size):
        chunk = ordered[i : i + batch_size]
        titles = [str(t["title"]).strip() for t in chunk]
        form_data = {
            "action": "query",
            "titles": "|".join(titles),
            "prop": "revisions|categories|pageprops",
            "ppprop": "wikibase_item|disambiguation",
            "rvprop": "content",
            "rvslots": "main",
            "cllimit": "500",
            "redirects": "1",
            "format": "json",
            "formatversion": "2",
        }
        ck = f"wprose:batch:{hashlib.sha256('|'.join(titles).encode('utf-8')).hexdigest()[:20]}"
        try:
            payload = post_mediawiki_json_cached(
                cache, ck, form_data, api_url=MEDIAWIKI_API_URL, force=force, pace_seconds=0.05
            )
        except Exception:  # noqa: BLE001
            res.failed_batches += 1
            continue

        qobj = payload.get("query") or {}
        norm_map = {_norm_title(n["from"]): n["to"] for n in (qobj.get("normalized") or []) if "from" in n and "to" in n}
        redir_map: dict[str, str] = {}
        fragment_redir_sources: set[str] = set()
        for r in qobj.get("redirects") or []:
            if "from" in r and "to" in r:
                src_norm = _norm_title(str(r["from"]))
                if r.get("tofragment"):
                    fragment_redir_sources.add(src_norm)
                else:
                    redir_map[src_norm] = str(r["to"])
        pages_by_title: dict[str, dict[str, Any]] = {}
        for p in qobj.get("pages") or []:
            pt = str(p.get("title") or "").strip()
            if pt and not p.get("missing"):
                pages_by_title[_norm_title(pt)] = p

        for t in chunk:
            qid = str(t["qid"]).upper()
            raw_title = str(t["title"]).strip()
            cur = raw_title
            hit_fragment = False
            for _ in range(5):
                key = _norm_title(cur)
                if key in fragment_redir_sources:
                    hit_fragment = True
                    break
                if key in norm_map:
                    cur = norm_map[key]
                elif key in redir_map:
                    cur = redir_map[key]
                else:
                    break
            if hit_fragment:
                res.redirects_to_lists_skipped += 1
                continue
            p = pages_by_title.get(_norm_title(cur))
            if p is None:
                continue
            pp = p.get("pageprops") or {}
            if "disambiguation" in pp:
                res.redirects_to_lists_skipped += 1
                continue
            final_title = str(p.get("title") or "").strip()
            final_low = final_title.lower()
            if (
                final_low.startswith("list of ")
                or final_low.endswith((" squads", " cricket team", " cricket club", " county cricket club"))
                or re.search(r"\bcricket team in .+ in \d{4}\b", final_low)
            ):
                res.redirects_to_lists_skipped += 1
                continue
            if _norm_title(final_title) != _norm_title(raw_title):
                owner_qid = owner_lookup.get(_norm_title(final_title))
                if owner_qid and owner_qid != qid:
                    res.redirects_to_lists_skipped += 1
                    continue
                pp_qid = str(pp.get("wikibase_item") or "").strip().upper()
                if pp_qid and pp_qid != qid:
                    res.redirects_to_lists_skipped += 1
                    continue
            article_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(final_title.replace(' ', '_'))}"
            if article_url in used_article_urls:
                # Guarantee Check 9.26: zero cross-person duplicate Wikipedia stint URLs!
                continue
            revs = p.get("revisions") or []
            if not revs:
                continue
            wt = ((revs[0].get("slots") or {}).get("main") or {}).get("content") or ""
            if not wt:
                continue
            cats = [str(c.get("title") or "") for c in (p.get("categories") or []) if c.get("title")]
            res.pages_fetched += 1

            bio_upd, stints = parse_prose_page(
                qid,
                final_title,
                wt,
                cats,
                player_name=str(t.get("full_name") or final_title),
                gender="women" if t.get("gender") == "women" else "men",
                existing_nationality=t.get("nationality"),
                birth_year=int(t["birth_year"]) if t.get("birth_year") is not None else None,
                known_school_slug_by_name=schools_map,
                comp_metas=comp_metas,
            )
            if stints:
                used_article_urls.add(article_url)
                res.player_seasons.extend(stints)
                res.stints_emitted += len(stints)
            if bio_upd is not None:
                res.bio_updates.append(bio_upd)
                if bio_upd.nationality:
                    res.nationalities_found += 1
                if bio_upd.batting_hand or bio_upd.bowling_style or bio_upd.role:
                    res.roles_or_styles_found += 1
                if bio_upd.origin_school_slug:
                    res.schools_matched += 1
                if bio_upd.origin_club_slug:
                    res.origin_clubs_matched += 1

    res.competition_seasons = list(comp_metas.values())
    return res
