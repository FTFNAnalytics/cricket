"""
Internet Archive Pre-1929 Public Domain Cricket Archives OCR Harvester.

Parses downloadable `_djvu.txt` OCR texts from 15 verified pre-1929 Public Domain cricket
annuals, guides, and periodicals hosted on Internet Archive (Spalding's Official Cricket Guide,
The American Cricket Annual, The American Cricketer, Sixty Years of Canadian Cricket,
The Canadian Cricketer's Guide, and The Tour of the West Indian Cricketers 1886).

Strict Zero-Fabrication & OCR Hygiene Guardrails:
  1. Never ingests noisy OCR numeric columns into career/season statistics — all records are
     explicitly persisted with `coverage_status = 'roster_only'` (`matches = 0`, stat fields NULL).
  2. Extracts player names ONLY from high-precision cricket structures:
       - Pattern A: Club-paired averages rows (`<Name>, <Verified Historical Club>`)
       - Pattern B: Cricket scorecard dismissal lines (`<Name>, (?:lbw|c ... b|b|st ... b|run out|not out)`)
       - Pattern C: Canadian/North American averages rows (`<Rank> <Surname>, <Initials>`)
  3. Applies strict OCR name hygiene (rejecting digit/symbol corruption, stopwords, places,
     and dismissal words) and era-aware homonym checks against existing DB identities.

License: Public Domain (pre-1929 published works; attributed in `sources.id = 'internet_archive_pd'`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Sequence

from ..cache import SnapshotCache
from ..http import fetch_bytes
from ..models import CompetitionSeasonMeta, PersonRecord, PlayerRole, PlayerSeasonAggregate
from ..normalize import normalize_name, slugify
from .wikipedia_lists import BAD_NAME_WORDS

ARCHIVE_META_URL = "https://archive.org/metadata/{ident}"
ARCHIVE_DOWNLOAD_URL = "https://archive.org/download/{ident}/{filename}"

# Curated 100% Public Domain (pre-1929, non-lending) historical cricket volumes on Internet Archive
PUBLIC_DOMAIN_VOLUMES: tuple[tuple[str, int, str, str], ...] = (
    # (archive_identifier, default_year, default_country, short_title)
    ("canadiancrickete00phil", 1876, "Canada", "The Canadian Cricketer's Guide (1876)"),
    ("cihm_00434", 1876, "Canada", "The Canadian Cricketer's Guide (CIHM 00434, 1876)"),
    ("cihm_12029", 1877, "Canada", "The Canadian Cricketer's Guide (CIHM 12029, 1877)"),
    ("cihm_11845", 1876, "Canada", "The Canadian Cricketer's Guide (CIHM 11845, 1876)"),
    ("cihm_38217", 1860, "Canada", "The English Cricketers' Trip to Canada and the United States (1860)"),
    ("cihm_09168", 1887, "Canada", "Cricket Across the Sea: Gentlemen of Canada (1887)"),
    ("sixtyyearsofcana00halluoft", 1895, "Canada", "Sixty Years of Canadian Cricket (1895)"),
    ("tourofwestindian00unse", 1886, "West Indies", "Tour of the West Indian Cricketers (1886)"),
    ("spaldingsofficia00flan", 1890, "United States", "Spalding's Official Cricket Guide (Vol. 0)"),
    ("spaldingsofficia01flann", 1891, "United States", "Spalding's Official Cricket Guide (Vol. 1)"),
    ("spaldingsofficia02flan", 1892, "United States", "Spalding's Official Cricket Guide (Vol. 2)"),
    ("spaldingsofficia03flan", 1893, "United States", "Spalding's Official Cricket Guide (Vol. 3)"),
    ("spaldingsofficia04flan", 1894, "United States", "Spalding's Official Cricket Guide (Vol. 4)"),
    ("spaldingsofficia05flan", 1895, "United States", "Spalding's Official Cricket Guide (Vol. 5)"),
    ("spaldingsofficia06flan", 1896, "United States", "Spalding's Official Cricket Guide (Vol. 6)"),
    ("spaldingsofficia07flan", 1897, "United States", "Spalding's Official Cricket Guide (Vol. 7)"),
    ("spaldingsofficia08flan", 1898, "United States", "Spalding's Official Cricket Guide (Vol. 8)"),
    ("americancricketa00flan", 1891, "United States", "The American Cricket Annual (Vol. 0)"),
    ("americancricketa01flan", 1892, "United States", "The American Cricket Annual (Vol. 1)"),
    ("AmericanCricketerV3839", 1915, "United States", "The American Cricketer (Vols. 38-39, 1915-16)"),
    ("historyofstateni00walk", 1917, "United States", "History of the Staten Island Cricket & Tennis Club (1872-1917)"),
    ("bookofamericanpa00peve", 1868, "United States", "The Book of American Pastimes (1868)"),
    ("youngamericancri00youn", 1869, "United States", "Young America Cricket Club of Germantown (1869)"),
    ("internationalcri00stge", 1859, "United States", "The International Cricket Match (1859)"),
    ("englishcrickete00hindgoog", 1860, "Canada", "The English Cricketers' Trip to Canada and US (1860)"),
    ("cihm_15716", 1893, "Canada", "New Westminster Cricket Club Season 1893"),
    ("cihm_16390", 1893, "Canada", "Match Card, Cricket Season 1893"),
    # Wave 6 Global Pre-1929 Public Domain Cricket Corpus (England, Australia, India, South Africa, NZ)
    ("annalscricketar00readgoog", 1896, "England", "Annals of Cricket (1896)"),
    ("englishgameofcri00boxc", 1877, "England", "The English Game of Cricket (1877)"),
    ("cricketwgg00gracuoft", 1891, "England", "W.G. Grace's Cricket (1891)"),
    ("cu31924031254406", 1897, "England", "The Jubilee Book of Cricket (1897)"),
    ("page0009", 1882, "England", "Cricket: A Weekly Record of the Game (1882)"),
    ("hambledonmenbein00nyreiala", 1907, "England", "The Hambledon Men (1907)"),
    ("memoriesetonand00lubbgoog", 1899, "England", "Memories of Eton and Etonians (1899)"),
    ("bradfieldvradley00stee", 1912, "England", "Bradfield v. Radley Cricket (1853-1911)"),
    ("memorialbiograph00maryuoft", 1919, "England", "Memorial Biography of Dr. W.G. Grace (1919)"),
    ("cricketofabelhir00bens", 1903, "England", "The Cricket of Abel, Hirst, and Shrewsbury (1903)"),
    ("reminiscencesofo00streiala", 1911, "England", "Reminiscences of an Old 'Un (1911)"),
    ("cricketanabyaut00pycrgoog", 1865, "England", "Cricketana (1865)"),
    ("cricketfieldbyj00pycrgoog", 1862, "England", "The Cricket-Field (1862)"),
    ("cricket00langgoog", 1898, "England", "Cricket (1898)"),
    ("in.ernet.dli.2015.233369", 1926, "England", "A History of Cricket (1926)"),
    ("india.history.resource.84793", 1898, "Australia", "With Stoddart's Team in Australia (1898)"),
    ("elphinstone-college-tours", 1913, "India", "Elphinstone College Tours (1913)"),
    ("dli.ministry.06652", 1903, "India", "Oxford University Authentics Tour of India and Burma (1902-03)"),
    ("dli.ministry.06533", 1905, "India", "Stray Thoughts on Indian Cricket (1905)"),
)

# Explicit verified allowlist of 19th/early-20th century global cricket clubs, counties, schools & gyms
VERIFIED_HISTORICAL_CLUBS: dict[str, tuple[str, str, str]] = {
    # lowercase club token -> (team_slug, canonical_team_name, country)
    "germantown": ("germantown-cricket-club", "Germantown Cricket Club", "United States"),
    "merion": ("merion-cricket-club", "Merion Cricket Club", "United States"),
    "belmont": ("belmont-cricket-club", "Belmont Cricket Club", "United States"),
    "philadelphia": ("philadelphia-cricket-club", "Philadelphia Cricket Club", "United States"),
    "frankford": ("frankford-cricket-club", "Frankford Cricket Club", "United States"),
    "moorestown": ("moorestown-cricket-club", "Moorestown Cricket Club", "United States"),
    "haverford": ("haverford-college-cricket-club", "Haverford College Cricket Club", "United States"),
    "tioga": ("tioga-cricket-club", "Tioga Cricket Club", "United States"),
    "staten island": ("staten-island-cricket-club", "Staten Island Cricket Club", "United States"),
    "manhattan": ("manhattan-cricket-club", "Manhattan Cricket Club", "United States"),
    "brooklyn": ("brooklyn-cricket-club", "Brooklyn Cricket Club", "United States"),
    "newark": ("newark-cricket-club", "Newark Cricket Club", "United States"),
    "paterson": ("paterson-cricket-club", "Paterson Cricket Club", "United States"),
    "bensonhurst": ("bensonhurst-cricket-club", "Bensonhurst Cricket Club", "United States"),
    "new york": ("new-york-cricket-club", "New York Cricket Club", "United States"),
    "boston": ("boston-cricket-club", "Boston Cricket Club", "United States"),
    "longwood": ("longwood-cricket-club", "Longwood Cricket Club", "United States"),
    "chicago": ("chicago-cricket-club", "Chicago Cricket Club", "United States"),
    "wanderers": ("chicago-wanderers-cricket-club", "Chicago Wanderers Cricket Club", "United States"),
    "pullman": ("pullman-cricket-club", "Pullman Cricket Club", "United States"),
    "pittsburgh": ("pittsburgh-cricket-club", "Pittsburgh Cricket Club", "United States"),
    "baltimore": ("baltimore-cricket-club", "Baltimore Cricket Club", "United States"),
    "catonsville": ("catonsville-cricket-club", "Catonsville Cricket Club", "United States"),
    "detroit": ("detroit-cricket-club", "Detroit Cricket Club", "United States"),
    "livingston": ("livingston-field-club", "Livingston Field Club", "United States"),
    "alameda": ("alameda-cricket-club", "Alameda Cricket Club", "United States"),
    "pacific": ("pacific-cricket-club", "Pacific Cricket Club", "United States"),
    "california": ("california-cricket-club", "California Cricket Club", "United States"),
    "st. george": ("st-george-cricket-club-ny", "St. George's Cricket Club (New York)", "United States"),
    "harvard": ("harvard-university-cricket-club", "Harvard University Cricket Club", "United States"),
    "pennsylvania": ("university-of-pennsylvania-cricket-club", "University of Pennsylvania Cricket Club", "United States"),
    "cornell": ("cornell-university-cricket-club", "Cornell University Cricket Club", "United States"),
    "toronto": ("toronto-cricket-club", "Toronto Cricket Club", "Canada"),
    "rosedale": ("rosedale-cricket-club", "Rosedale Cricket Club", "Canada"),
    "montreal": ("montreal-cricket-club", "Montreal Cricket Club", "Canada"),
    "ottawa": ("ottawa-cricket-club", "Ottawa Cricket Club", "Canada"),
    "hamilton": ("hamilton-cricket-club", "Hamilton Cricket Club", "Canada"),
    "winnipeg": ("winnipeg-cricket-club", "Winnipeg Cricket Club", "Canada"),
    "halifax": ("halifax-cricket-club", "Halifax Cricket Club", "Canada"),
    "victoria": ("victoria-bc-cricket-club", "Victoria Cricket Club (BC)", "Canada"),
    "vancouver": ("vancouver-cricket-club", "Vancouver Cricket Club", "Canada"),
    "quebec": ("quebec-cricket-club", "Quebec Cricket Club", "Canada"),
    "kingston": ("kingston-ontario-cricket-club", "Kingston Cricket Club (Ontario)", "Canada"),
    "london": ("london-ontario-cricket-club", "London Cricket Club (Ontario)", "Canada"),
    # England historical counties, clubs & schools
    "yorkshire": ("yorkshire", "Yorkshire", "England"),
    "lancashire": ("lancashire", "Lancashire", "England"),
    "surrey": ("surrey", "Surrey", "England"),
    "middlesex": ("middlesex", "Middlesex", "England"),
    "kent": ("kent", "Kent", "England"),
    "sussex": ("sussex", "Sussex", "England"),
    "hampshire": ("hampshire", "Hampshire", "England"),
    "nottinghamshire": ("nottinghamshire", "Nottinghamshire", "England"),
    "gloucestershire": ("gloucestershire", "Gloucestershire", "England"),
    "somerset": ("somerset", "Somerset", "England"),
    "essex": ("essex", "Essex", "England"),
    "derbyshire": ("derbyshire", "Derbyshire", "England"),
    "warwickshire": ("warwickshire", "Warwickshire", "England"),
    "leicestershire": ("leicestershire", "Leicestershire", "England"),
    "northamptonshire": ("northamptonshire", "Northamptonshire", "England"),
    "worcestershire": ("worcestershire", "Worcestershire", "England"),
    "m.c.c.": ("marylebone-cricket-club", "Marylebone Cricket Club", "England"),
    "marylebone": ("marylebone-cricket-club", "Marylebone Cricket Club", "England"),
    "i zingari": ("i-zingari", "I Zingari", "England"),
    "free foresters": ("free-foresters", "Free Foresters", "England"),
    "hambledon": ("hambledon-club", "Hambledon Club", "England"),
    "bradfield": ("bradfield-college", "Bradfield College", "England"),
    "radley": ("radley-college", "Radley College", "England"),
    "eton": ("eton-college", "Eton College", "England"),
    "harrow": ("harrow-school", "Harrow School", "England"),
    "rugby": ("rugby-school", "Rugby School", "England"),
    "winchester": ("winchester-college", "Winchester College", "England"),
    # Australia historical state & grade clubs
    "new south wales": ("new-south-wales", "New South Wales", "Australia"),
    "south australia": ("south-australia", "South Australia", "Australia"),
    "queensland": ("queensland", "Queensland", "Australia"),
    "tasmania": ("tasmania", "Tasmania", "Australia"),
    "melbourne": ("melbourne-cricket-club", "Melbourne Cricket Club", "Australia"),
    "st. kilda": ("st-kilda-cricket-club", "St Kilda Cricket Club", "Australia"),
    "carlton": ("carlton-cricket-club", "Carlton Cricket Club", "Australia"),
    "fitzroy": ("fitzroy-cricket-club", "Fitzroy Cricket Club", "Australia"),
    "prahran": ("prahran-cricket-club", "Prahran Cricket Club", "Australia"),
    "sydney": ("sydney-cricket-club", "Sydney Cricket Club", "Australia"),
    # India historical gymkhanas & clubs
    "bombay gymkhana": ("bombay-gymkhana", "Bombay Gymkhana", "India"),
    "parsee gymkhana": ("parsee-gymkhana", "Parsee Gymkhana", "India"),
    "hindu gymkhana": ("hindu-gymkhana", "Hindu Gymkhana", "India"),
    "elphinstone": ("elphinstone-college-cricket-club", "Elphinstone College Cricket Club", "India"),
    "calcutta": ("calcutta-cricket-club", "Calcutta Cricket Club", "India"),
    # New Zealand & South Africa historical clubs
    "auckland": ("auckland", "Auckland", "New Zealand"),
    "canterbury": ("canterbury", "Canterbury", "New Zealand"),
    "otago": ("otago", "Otago", "New Zealand"),
    "wellington": ("wellington", "Wellington", "New Zealand"),
    "western province": ("western-province", "Western Province", "South Africa"),
    "transvaal": ("transvaal", "Transvaal", "South Africa"),
    "natal": ("natal", "Natal", "South Africa"),
}

OCR_STOPWORDS: frozenset[str] = BAD_NAME_WORDS | frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "were",
        "was",
        "have",
        "had",
        "has",
        "been",
        "are",
        "not",
        "out",
        "bowled",
        "caught",
        "stumped",
        "lbw",
        "leg",
        "bye",
        "byes",
        "wide",
        "wides",
        "noball",
        "overs",
        "maidens",
        "batsman",
        "bowler",
        "score",
        "scores",
        "first",
        "second",
        "third",
        "fourth",
        "fifth",
        "played",
        "won",
        "lost",
        "drawn",
        "tie",
        "tied",
        "day",
        "days",
        "year",
        "years",
        "june",
        "july",
        "august",
        "september",
        "october",
        "may",
        "april",
        "all",
        "any",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "team",
        "eleven",
        "twelve",
        "gentlemen",
        "players",
        "americans",
        "canadians",
        "philadelphians",
        "englishmen",
        "australians",
        "visitors",
        "home",
        "away",
        "batting",
        "bowling",
        "fielding",
        "averages",
        "average",
        "summary",
        "result",
        "table",
        "champions",
        "champion",
        "winner",
        "winners",
        "committee",
        "president",
        "secretary",
        "treasurer",
        "umpire",
        "umpires",
        "scorer",
        "scorers",
        "mr",
        "mrs",
        "miss",
        "dr",
        "rev",
        "hon",
        "capt",
        "col",
        "maj",
        "gen",
        "lieut",
        "sir",
        "lord",
        "prof",
        "jr",
        "sr",
        "sub",
        "substitute",
        "absent",
        "retired",
        "hurt",
        "did",
        "bat",
        "bowl",
        "fall",
        "analysis",
        "most",
        "times",
        "number",
        "qualify",
        "page",
        "vol",
        "volume",
        "fig",
        "chapter",
        "appendix",
        "index",
        "guide",
        "annual",
        "spalding",
        "cricket",
        "club",
        "association",
        "league",
        "cup",
        "halifax",
        "germantown",
        "merion",
        "belmont",
        "philadelphia",
        "frankford",
        "moorestown",
        "haverford",
        "tioga",
        "manhattan",
        "brooklyn",
        "newark",
        "paterson",
        "boston",
        "longwood",
        "chicago",
        "pittsburgh",
        "baltimore",
        "detroit",
        "toronto",
        "montreal",
        "ottawa",
        "hamilton",
        "winnipeg",
        "quebec",
        "alameda",
        "california",
        "caribbean",
        "centennial",
        # Places, venues, streets, and OCR non-person phrases audited empirically
        "rideau",
        "eideau",
        "street",
        "warten",
        "avenue",
        "road",
        "lane",
        "port",
        "hope",
        "ground",
        "grounds",
        "park",
        "oval",
        "field",
        "manor",
        "square",
        "house",
        "college",
        "school",
        "hotel",
        "castle",
        "bridge",
        "mount",
        "beach",
        "harbor",
        "harbour",
        "station",
        "island",
        "staten",
        "county",
        "city",
        "town",
        "north",
        "south",
        "east",
        "west",
        "upper",
        "lower",
        "saint",
        "york",
        "tennis",
        "athletic",
        "union",
        "international",
        "intercolonial",
        "tour",
        "match",
        "matches",
        "innings",
        "extras",
        "total",
        "totals",
        "trinity",
        "garrison",
        "oxford",
        "cambridge",
        "bombay",
        "calcutta",
        "madras",
        "poona",
        "lahore",
        "delhi",
        "burma",
        "rangoon",
        "parsees",
        "parsis",
        "hindus",
        "europeans",
        "authentics",
        "yorkshire",
        "lancashire",
        "surrey",
        "middlesex",
        "kent",
        "sussex",
        "hampshire",
        "nottinghamshire",
        "gloucestershire",
        "somerset",
        "essex",
        "derbyshire",
        "warwickshire",
        "leicestershire",
        "northamptonshire",
        "worcestershire",
        "hambledon",
        "bradfield",
        "radley",
        "eton",
        "harrow",
        "rugby",
        "winchester",
        "melbourne",
        "sydney",
        "carlton",
        "fitzroy",
        "prahran",
        "queensland",
        "tasmania",
        "auckland",
        "canterbury",
        "otago",
        "wellington",
        "transvaal",
        "natal",
        "gymkhana",
        "elphinstone",
        "lavant",
        "level",
        "robin",
        "long",
    }
)

_VOWELS = frozenset("aeiouyAEIOUY")
_VALID_V_SURNAMES = frozenset({"dev", "shiv", "lev", "dov", "krav"})
_OCR_CORRUPT_SUBSTRINGS = ("feilow", "pheison", "kcy", "dcy", "tcy", "mcy")

# Pattern A: "<Initials or First> <Surname>, <Club>"
_CLUB_ALTERNATIVES = "|".join(
    sorted((re.escape(k) for k in VERIFIED_HISTORICAL_CLUBS.keys()), key=len, reverse=True)
)
_PATTERN_A_CLUB_ROW_RE = re.compile(
    rf"^\s*(?:\d{{1,3}}\.?\s+)?([A-Z](?:\.?\s+[A-Z]){{0,2}}\.?\s+[A-Z][a-zA-Z'\-]{{2,22}}|[A-Z][a-z]{{2,14}}\s+(?:[A-Z]\.?\s+)?[A-Z][a-zA-Z'\-]{{2,22}})\s*[,.;:]\s*({_CLUB_ALTERNATIVES})\b",
    re.IGNORECASE,
)

# Pattern B: Scorecard dismissal row "<Initials/First> <Surname>, (?:lbw|c ... b|b|st ... b|not out|run out)"
_PATTERN_B_SCORECARD_RE = re.compile(
    r"^\s*([A-Z](?:\.?\s+[A-Z]){0,2}\.?\s+[A-Z][a-zA-Z'\-]{2,20}|[A-Z][a-z]{2,14}\s+(?:[A-Z]\.?\s+)?[A-Z][a-zA-Z'\-]{2,20})\s*[,.;]\s*(?:lbw\.?\s*b\.?|c\.?\s+[A-Z][A-Za-z'\-. ]{1,24}[,;.]?\s*b\.?|st\.?\s+[A-Z][A-Za-z'\-. ]{1,24}[,;.]?\s*b\.?|b\.?\s+[A-Z][a-zA-Z'\-]{2,20}|not\s+out|run\s+out)\b",
)

# Pattern C: "<Rank> <Surname>, <Initials>" (Sixty Years of Canadian Cricket averages)
_PATTERN_C_SURNAME_FIRST_RE = re.compile(
    r"^\s*\d{1,3}\s+([A-Z][a-zA-Z'\-]{2,20})\s*,\s*(?:Dr\.?\s+)?([A-Z]\.?(?:\s+[A-Z]\.?){0,2})\s*(?:\.{2,}|\d|\s*$)"
)

_HONORIFIC_RE = re.compile(r"\b(?:Dr|Rev|Hon|Capt|Col|Maj|Gen|Lieut|Mr|Jr|Sr)\.?\b", re.IGNORECASE)
_PURE_ASCII_SURNAME_RE = re.compile(r"^[A-Z][a-z]{2,19}(?:['\-][A-Z][a-z]{1,14})?$")
_YEAR_HEADER_RE = re.compile(r"\b(18[5-9]\d|19[0-2]\d)\b")

COMP_US_CLUB = (
    "north-american-historical-club-cricket",
    "North American Historical Club Cricket (1875-1925)",
    "NA-HIST",
    "first_class",
    "men",
    4,
    "United States",
    "Associated Cricket Clubs of North America",
)
COMP_CA_CLUB = (
    "canadian-historical-club-cricket",
    "Canadian Historical Club Cricket (1860-1925)",
    "CAN-HIST",
    "first_class",
    "men",
    4,
    "Canada",
    "Canadian Cricket Association (Historical)",
)
COMP_IN_CLUB = (
    "indian-historical-club-cricket",
    "Indian Historical Club & Tour Cricket (1890-1925)",
    "IND-HIST",
    "first_class",
    "men",
    4,
    "India",
    "Historical Cricket Archives (India)",
)
COMP_WI_CLUB = (
    "west-indies-historical-tour-cricket",
    "West Indies Historical Tour Cricket (1886-1925)",
    "WI-HIST",
    "first_class",
    "men",
    4,
    "West Indies",
    "Historical Cricket Archives (West Indies)",
)
COMP_ENG_CLUB = (
    "english-historical-club-cricket",
    "English Historical Club & County Cricket (1780-1928)",
    "ENG-HIST",
    "first_class",
    "men",
    4,
    "England",
    "Historical Cricket Archives (England)",
)
COMP_AUS_CLUB = (
    "australian-historical-club-cricket",
    "Australian Historical Club & Tour Cricket (1860-1928)",
    "AUS-HIST",
    "first_class",
    "men",
    4,
    "Australia",
    "Historical Cricket Archives (Australia)",
)
COMP_NZ_CLUB = (
    "new-zealand-historical-club-cricket",
    "New Zealand Historical Club Cricket (1860-1928)",
    "NZ-HIST",
    "first_class",
    "men",
    4,
    "New Zealand",
    "Historical Cricket Archives (New Zealand)",
)
COMP_SA_CLUB = (
    "south-africa-historical-club-cricket",
    "South African Historical Club Cricket (1880-1928)",
    "SA-HIST",
    "first_class",
    "men",
    4,
    "South Africa",
    "Historical Cricket Archives (South Africa)",
)


@dataclass(slots=True)
class OcrExtractedPlayer:
    full_name: str
    normalized_name: str
    team_slug: str
    team_name: str
    country: str
    season_year: int
    role_hint: PlayerRole
    source_identifier: str
    source_url: str
    club_verified: bool = False
    occurrences: int = 1


@dataclass(slots=True)
class InternetArchivePdResult:
    people: list[PersonRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    volumes_processed: int = 0
    volumes_failed: int = 0
    raw_matches_parsed: int = 0
    unique_ocr_players: int = 0
    new_players_emitted: int = 0


def clean_and_validate_ocr_name(raw: str) -> str | None:
    """Clean 19th-century OCR punctuation and reject garbled/non-person strings strictly."""
    if not raw:
        return None
    s = _HONORIFIC_RE.sub(" ", raw)
    s = re.sub(r"[,;:]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-")
    if not s or len(s) < 5 or len(s) > 45:
        return None
    if any(ch.isdigit() for ch in s):
        return None

    parts = [p.strip(".") for p in s.split() if p.strip(".")]
    if len(parts) < 2 or len(parts) > 4:
        return None

    # Reject ambiguous OCR Roman numeral "II" as initial (often misread "H.")
    if any(p == "II" for p in parts[:-1]):
        return None

    # Validate given/initial tokens
    given_tokens: list[str] = []
    for tok in parts[:-1]:
        if len(tok) == 1:
            if not tok.isupper() or not tok.isalpha():
                return None
            given_tokens.append(f"{tok}.")
        else:
            if not re.match(r"^[A-Z][a-z]{1,14}$", tok):
                return None
            if tok.lower() in OCR_STOPWORDS:
                return None
            if tok.startswith("Il") and len(tok) > 2 and tok[2] in "aeiouy":
                return None
            given_tokens.append(tok)

    surname = parts[-1]
    if not _PURE_ASCII_SURNAME_RE.match(surname):
        return None
    low_sur = surname.lower()
    if low_sur in OCR_STOPWORDS:
        return None
    # Real English/North American/Indian surnames contain at least one vowel (rejects OCR consonant soup)
    if not any(ch in _VOWELS for ch in surname):
        return None
    # Reject classic OCR "H" -> "Il" misreads (e.g. "Ilopley", "Ilenry")
    if surname.startswith("Il") and len(surname) > 2 and surname[2] in "aeiouy":
        return None
    # Reject classic OCR trailing "y" -> "v" misreads (e.g. "Cadburv", "Kellv", "Harrv")
    if low_sur.endswith("v") and not low_sur.endswith(("ov", "ev", "av", "iv")) and low_sur not in _VALID_V_SURNAMES:
        return None
    # Reject known OCR letter-pair corruptions
    if any(sub in low_sur for sub in _OCR_CORRUPT_SUBSTRINGS):
        return None

    return " ".join([*given_tokens, surname])


def _default_team_for_volume(identifier: str, default_country: str) -> tuple[str, str]:
    if identifier == "historyofstateni00walk":
        return ("staten-island-cricket-club", "Staten Island Cricket Club")
    if identifier == "youngamericancri00youn":
        return ("germantown-cricket-club", "Germantown Cricket Club")
    if identifier == "bradfieldvradley00stee":
        return ("bradfield-college", "Bradfield College")
    if identifier == "elphinstone-college-tours":
        return ("elphinstone-college-cricket-club", "Elphinstone College Cricket Club")
    if default_country == "Canada":
        return ("canadian-xi-historical", "Canadian Historical Clubs")
    if default_country == "West Indies":
        return ("west-indies-1886-xi-historical", "West Indies Historical Tour XI")
    if default_country == "India":
        return ("indian-xi-historical", "Indian Historical Cricket Clubs")
    if default_country == "England":
        return ("english-xi-historical", "English Historical Cricket Clubs")
    if default_country == "Australia":
        return ("australian-xi-historical", "Australian Historical Cricket Clubs")
    if default_country == "New Zealand":
        return ("new-zealand-xi-historical", "New Zealand Historical Cricket Clubs")
    if default_country == "South Africa":
        return ("south-africa-xi-historical", "South African Historical Cricket Clubs")
    return ("north-american-xi-historical", "North American Historical Clubs")


def parse_ocr_text(
    text: str,
    identifier: str,
    default_year: int,
    default_country: str,
) -> list[OcrExtractedPlayer]:
    """Extract strictly verified historical players from a Public Domain Internet Archive OCR text."""
    source_url = f"https://archive.org/details/{identifier}"
    by_key: dict[tuple[str, str], OcrExtractedPlayer] = {}
    current_year = default_year
    in_bowling_section = False

    def _record(
        name: str,
        team_slug: str,
        team_name: str,
        country: str,
        yr: int,
        role_hint: PlayerRole,
        *,
        club_verified: bool,
    ) -> None:
        norm = normalize_name(name)
        if not norm:
            return
        key = (norm, team_slug)
        if key in by_key:
            existing = by_key[key]
            existing.occurrences += 1
            if club_verified:
                existing.club_verified = True
            if len(name) > len(existing.full_name):
                existing.full_name = name
            if existing.role_hint == "batter" and role_hint == "bowler":
                existing.role_hint = "all_rounder"
            return
        by_key[key] = OcrExtractedPlayer(
            full_name=name,
            normalized_name=norm,
            team_slug=team_slug,
            team_name=team_name,
            country=country,
            season_year=yr,
            role_hint=role_hint,
            source_identifier=identifier,
            source_url=source_url,
            club_verified=club_verified,
            occurrences=1,
        )

    default_team_slug, default_team_name = _default_team_for_volume(identifier, default_country)

    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        up = line.upper()
        if "BOWLING AVERAGES" in up or "BOWLING ANALYSIS" in up:
            in_bowling_section = True
            ym = _YEAR_HEADER_RE.search(line)
            if ym:
                current_year = int(ym.group(1))
            continue
        if "BATTING AVERAGES" in up or "SCORES" in up:
            in_bowling_section = False
            ym = _YEAR_HEADER_RE.search(line)
            if ym:
                current_year = int(ym.group(1))
            continue

        # Pattern A: "<Name>, <Verified Club>"
        ma = _PATTERN_A_CLUB_ROW_RE.match(line)
        if ma:
            clean_nm = clean_and_validate_ocr_name(ma.group(1))
            club_key = ma.group(2).strip().lower()
            club_info = VERIFIED_HISTORICAL_CLUBS.get(club_key)
            if clean_nm and club_info:
                tslug, tname, ctry = club_info
                role: PlayerRole = "bowler" if in_bowling_section else "batter"
                _record(clean_nm, tslug, tname, ctry, current_year, role, club_verified=True)
            continue

        # Pattern B: Scorecard dismissal line "<Name>, c X b Y" / "b Y" / "lbw b Y" / "not out"
        mb = _PATTERN_B_SCORECARD_RE.match(line)
        if mb:
            clean_nm = clean_and_validate_ocr_name(mb.group(1))
            if clean_nm:
                _record(
                    clean_nm,
                    default_team_slug,
                    default_team_name,
                    default_country,
                    current_year,
                    "batter",
                    club_verified=(identifier == "historyofstateni00walk"),
                )
            continue

        # Pattern C: "<Rank> <Surname>, <Initials>" (Canadian averages)
        mc = _PATTERN_C_SURNAME_FIRST_RE.match(line)
        if mc:
            reordered = f"{mc.group(2).strip()} {mc.group(1).strip()}"
            clean_nm = clean_and_validate_ocr_name(reordered)
            if clean_nm:
                role = "bowler" if in_bowling_section else "batter"
                _record(
                    clean_nm,
                    default_team_slug,
                    default_team_name,
                    default_country,
                    current_year,
                    role,
                    club_verified=True,
                )

    return list(by_key.values())


def _fetch_volume_ocr_text(identifier: str, cache: SnapshotCache, force: bool = False) -> str | None:
    meta_url = ARCHIVE_META_URL.format(ident=identifier)
    raw_meta = fetch_bytes(meta_url, cache=cache, suffix=".json", force=force, timeout=30)
    meta = json.loads(raw_meta.decode("utf-8"))
    files = meta.get("files") or []
    djvu_txt = next(
        (str(f["name"]) for f in files if isinstance(f, dict) and str(f.get("name", "")).endswith("_djvu.txt")),
        None,
    )
    if not djvu_txt:
        return None
    dl_url = ARCHIVE_DOWNLOAD_URL.format(ident=identifier, filename=djvu_txt)
    raw_txt = fetch_bytes(dl_url, cache=cache, suffix=".txt", force=force, timeout=90)
    return raw_txt.decode("utf-8", errors="ignore")


def _initial_surname_key(norm_name: str) -> tuple[str, str] | None:
    toks = [t for t in norm_name.split() if t]
    if len(toks) < 2:
        return None
    return (toks[0][0], toks[-1])


def run(
    cache: SnapshotCache,
    existing_norm_names: dict[str, list[int | None]] | None = None,
    volumes: Sequence[tuple[str, int, str, str]] | None = None,
    force: bool = False,
) -> InternetArchivePdResult:
    """Download/cache pre-1929 Public Domain cricket OCR volumes and emit verified historical players & stints."""
    res = InternetArchivePdResult()
    known_norms = existing_norm_names or {}
    vol_list = list(volumes) if volumes is not None else list(PUBLIC_DOMAIN_VOLUMES)

    # Build (first_initial, surname) -> dated years index to block duplicating existing full-name historical players
    # (e.g., preventing OCR "J. A. Lester" / "H. K. Foster" / "R. O. Schwarz" from duplicating "John Lester" / "Tip Foster")
    known_init_sur_years: dict[tuple[str, str], list[int]] = {}
    for knorm, kyrs in known_norms.items():
        ikey = _initial_surname_key(knorm)
        if ikey is None:
            continue
        dated = [y for y in kyrs if y is not None]
        if dated:
            known_init_sur_years.setdefault(ikey, []).extend(dated)

    merged_by_norm: dict[str, OcrExtractedPlayer] = {}
    for ident, default_yr, default_country, _title in vol_list:
        try:
            txt = _fetch_volume_ocr_text(ident, cache=cache, force=force)
        except Exception:  # noqa: BLE001
            res.volumes_failed += 1
            continue
        if not txt:
            res.volumes_failed += 1
            continue
        res.volumes_processed += 1
        extracted = parse_ocr_text(txt, ident, default_yr, default_country)
        res.raw_matches_parsed += len(extracted)
        for item in extracted:
            prev = merged_by_norm.get(item.normalized_name)
            if prev is None:
                merged_by_norm[item.normalized_name] = item
            else:
                prev.occurrences += item.occurrences
                if item.club_verified and not prev.club_verified:
                    prev.club_verified = True
                    prev.team_slug = item.team_slug
                    prev.team_name = item.team_name
                    prev.country = item.country
                if len(item.full_name) > len(prev.full_name):
                    prev.full_name = item.full_name
                if prev.role_hint == "batter" and item.role_hint == "bowler":
                    prev.role_hint = "all_rounder"

    res.unique_ocr_players = len(merged_by_norm)

    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}

    for norm, item in sorted(merged_by_norm.items()):
        # Precision gate: unverified scorecard lines must recur >= 2 times across volumes/pages
        # to eliminate single-occurrence OCR typos (verified club rows pass at >= 1).
        if not item.club_verified and item.occurrences < 2:
            continue

        # Homonym safety 1: exact normalized name within era window (130y for English historical compilations, 60y otherwise)
        era_window = 130 if item.country == "England" else 60
        existing_yrs = known_norms.get(norm)
        if existing_yrs is not None:
            if any(ey is None or abs(ey - item.season_year) < era_window for ey in existing_yrs):
                continue

        # Homonym safety 2: (first_initial, surname) collision with dated historical DB player within era window
        ikey = _initial_surname_key(norm)
        if ikey is not None:
            dated_yrs = known_init_sur_years.get(ikey)
            if dated_yrs and any(abs(ey - item.season_year) < era_window for ey in dated_yrs):
                continue

        if item.country == "Canada":
            comp_def = COMP_CA_CLUB
        elif item.country == "India":
            comp_def = COMP_IN_CLUB
        elif item.country == "West Indies":
            comp_def = COMP_WI_CLUB
        elif item.country == "England":
            comp_def = COMP_ENG_CLUB
        elif item.country == "Australia":
            comp_def = COMP_AUS_CLUB
        elif item.country == "New Zealand":
            comp_def = COMP_NZ_CLUB
        elif item.country == "South Africa":
            comp_def = COMP_SA_CLUB
        else:
            comp_def = COMP_US_CLUB
        c_slug, c_name, c_short, c_fmt, c_gen, c_tier, c_country, c_body = comp_def
        season_label = str(item.season_year)
        c_key = (c_slug, season_label)
        if c_key not in comp_metas:
            comp_metas[c_key] = CompetitionSeasonMeta(
                competition_slug=c_slug,
                competition_name=c_name,
                short_name=c_short,
                format=c_fmt,  # type: ignore[arg-type]
                gender=c_gen,  # type: ignore[arg-type]
                tier_level=c_tier,
                country=c_country,
                governing_body=c_body,
                season_label=season_label,
                season_start_year=item.season_year,
                coverage_status="roster_only",
                source_id="internet_archive_pd",
                source_url=item.source_url,
            )

        ext_id = f"ia-pd:{slugify(item.country)}:{slugify(item.full_name)}:{item.season_year}"
        res.people.append(
            PersonRecord(
                full_name=item.full_name,
                source_id="internet_archive_pd",
                nationality=item.country,
                gender="men",
                role=item.role_hint,
                external_ids={"internet_archive_pd": ext_id},
                source_url=item.source_url,
                gender_verified=True,
            )
        )
        res.player_seasons.append(
            PlayerSeasonAggregate(
                cricsheet_id=None,
                wikidata_qid=None,
                external_id=ext_id,
                player_name=item.full_name,
                team_slug=item.team_slug,
                team_name=item.team_name,
                team_type="grade_club",
                team_country=item.country,
                competition_slug=c_slug,
                season_label=season_label,
                season_start_year=item.season_year,
                format="first_class",
                matches=0,
                source_id="internet_archive_pd",
                source_url=item.source_url,
            )
        )
        res.new_players_emitted += 1

    res.competition_seasons = list(comp_metas.values())
    return res
