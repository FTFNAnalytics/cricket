"""
Internet Archive Pre-1929 Public Domain Cricket Archives OCR Harvester.

Parses downloadable `_hocr.html` word-confidence files (falling back to `_djvu.txt` ONLY when
hOCR is absent AND the volume is not a garbled `_goog` scan) from 75 verified pre-1929 Public
Domain cricket annuals, guides, periodicals, club histories, and 18th-century match lists hosted
on Internet Archive.

Strict Zero-Fabrication & OCR Hygiene Guardrails:
  1. Never ingests noisy OCR numeric columns into career/season statistics — all records are
     explicitly persisted with `coverage_status = 'roster_only'` (`matches = 0`, stat fields NULL).
  2. Extracts player names ONLY from high-precision cricket structures:
       - Pattern A: Club-paired averages rows (`<Name>, <Verified Historical Club>`)
       - Pattern B: Cricket scorecard dismissal lines (`<Name>, (?:lbw|c ... b|b|st ... b|run out|not out)`)
       - Pattern C: Canadian/North American averages rows (`<Rank> <Surname>, <Initials>`)
       - Pattern D: Surname-first scorecard rows (`<Surname>, <Init.>, <dismissal>`, `occ >= 2`)
       - Pattern E: School-suffix scorecard rows (`<Name> (ma.|mi.), <dismissal>`, `occ >= 2`)
       - Pattern F: Book index lines (`<Surname>, <A. B.>`, `occ >= 2`, place-name excluded)
  3. Applies per-occurrence hOCR `x_wconf >= 35`, edit-distance-1 OCR-typo collapse, strict
     OCR/place/non-person stopwords, and alias-aware era-window homonym checks against existing DB.

License: Public Domain (pre-1929 published works; attributed in `sources.id = 'internet_archive_pd'`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
import json
import logging
import re
import time
from typing import Any, Sequence
import urllib.error
import urllib.request

from ..cache import SnapshotCache
from ..http import USER_AGENT
from ..models import CompetitionSeasonMeta, PersonRecord, PlayerRole, PlayerSeasonAggregate
from ..normalize import normalize_name, slugify
from .wikipedia_lists import BAD_NAME_WORDS

logger = logging.getLogger(__name__)

ARCHIVE_META_URL = "https://archive.org/metadata/{ident}"
ARCHIVE_DOWNLOAD_URL = "https://archive.org/download/{ident}/{filename}"
MIN_HOCR_SURNAME_CONF = 35
IA_POLITE_DELAY_SECONDS = 0.6
IA_MAX_ATTEMPTS = 4

# Curated 100% Public Domain (pre-1929, non-lending) historical cricket volumes on Internet Archive
PUBLIC_DOMAIN_VOLUMES: tuple[tuple[str, int, str, str], ...] = (
    # (archive_identifier, default_year, default_country, short_title)
    ("canadiancrickete00phil", 1876, "Canada", "The Canadian Cricketer's Guide (1876)"),
    ("cihm_00434", 1876, "Canada", "The Canadian Cricketer's Guide (CIHM 00434, 1876)"),
    ("cihm_12029", 1877, "Canada", "The Canadian Cricketer's Guide (CIHM 12029, 1877)"),
    ("cihm_11845", 1876, "Canada", "The Canadian Cricketer's Guide (CIHM 11845, 1876)"),
    ("cihm_38217", 1860, "Canada", "The English Cricketers' Trip to Canada and the United States (1860)"),
    ("cihm_09168", 1887, "Canada", "Cricket Across the Sea: Gentlemen of Canada (1887)"),
    ("cihm_05337", 1895, "Canada", "Sixty Years of Canadian Cricket (CIHM 05337, 1895)"),
    ("tourofwestindian00unse", 1886, "West Indies", "Tour of the West Indian Cricketers (1886)"),
    # Note: default_year values below are preserved to avoid drifting 594 existing pre-M9 DB rows/external_ids.
    # Verified title-page copyright years: spalding00=1904, 01=1906, 02=1908, 03=1910, 04=1911, 05=1912, 06=1913,
    # 07=1914, 08=1907, americancricketa00=1904, americancricketa01=1891 (all pre-1929 US PD).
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
    ("india.history.resource.84810", 1897, "England", "The Jubilee Book of Cricket, 2nd ed. (1897)"),
    ("hambledonmenbein00nyreiala", 1907, "England", "The Hambledon Men (1907)"),
    ("memoriesetonand00lubbgoog", 1899, "England", "Memories of Eton and Etonians (1899)"),
    ("bradfieldvradley00stee", 1912, "England", "Bradfield v. Radley Cricket (1853-1911)"),
    ("memorialbiograph00maryuoft", 1919, "England", "Memorial Biography of Dr. W.G. Grace (1919)"),
    ("cricketofabelhir00bens", 1903, "England", "The Cricket of Abel, Hirst, and Shrewsbury (1903)"),
    ("reminiscencesofo00streiala", 1911, "England", "Reminiscences of an Old 'Un (1911)"),
    ("cricketanabyaut00pycrgoog", 1865, "England", "Cricketana (1865)"),
    ("cricketfieldbyj00pycrgoog", 1862, "England", "The Cricket-Field (1862)"),
    ("cricket00langgoog", 1898, "England", "Cricket (1898)"),
    ("india.history.resource.84793", 1898, "Australia", "With Stoddart's Team in Australia (1898)"),
    ("elphinstone-college-tours", 1913, "India", "Elphinstone College Tours (1913)"),
    ("dli.ministry.06652", 1903, "India", "Oxford University Authentics Tour of India and Burma (1902-03)"),
    ("dli.ministry.06533", 1905, "India", "Stray Thoughts on Indian Cricket (1905)"),
    # M9 Curated Net-New Verified Pre-1929 Public Domain Volumes (title-page <= 1928)
    ("annalsoffreefore00bedfrich", 1895, "England", "Annals of the Free Foresters from 1856 (1895)"),
    ("wgcricketingremi00grac", 1899, "England", "\"W.G.\", Cricketing Reminiscences (1899)"),
    ("famouscricketers0000cwal", 1895, "England", "Famous Cricketers and Cricket Grounds (1895)"),
    ("sportingmemoriestroup", 1924, "England", "Sporting Memories: Gloucestershire (1924)"),
    ("southafricavengl0000will", 1926, "South Africa", "South Africa v England & Australia Test Cricket 1888-1924 (pub. 1926)"),
    ("wicketsinwestort00fitz", 1873, "England", "Wickets in the West; or, The Twelve in America (1873)"),
    ("bawlforamericanc00wist", 1893, "United States", "A \"Bawl\" for American Cricket (1893)"),
    ("internationalcri00lytt", 1891, "England", "International Cricket Guide (1891)"),
    ("cricketguidehowt00wrig", 1894, "United States", "Cricket Guide (George Wright, 1894)"),
    ("publicschoolmatc00galeiala", 1853, "England", "The Public School Matches (1853)"),
    ("cihm_18770", 1858, "Canada", "The Canadian Cricketer's Guide (CIHM 18770, 1858)"),
    ("constitutionrule00onta", 1883, "Canada", "Ontario Cricket Association Constitution & Matches (1883)"),
    ("india.history.resource.89302", 1890, "England", "Cricket, 4th ed. Badminton Library (1890)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1793", 1793, "England", "Britcher's Complete List of Grand Matches (1793)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1794", 1794, "England", "Britcher's Complete List of Grand Matches (1794)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1795", 1795, "England", "Britcher's Complete List of Grand Matches (1795)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1796", 1796, "England", "Britcher's Complete List of Grand Matches (1796)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1797", 1797, "England", "Britcher's Complete List of Grand Matches (1797)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1798", 1798, "England", "Britcher's Complete List of Grand Matches (1798)"),
    ("bim_eighteenth-century_a-complete-list-of-all-t_britcher-samuel_1799", 1799, "England", "Britcher's Complete List of Grand Matches (1799)"),
    ("SeventyOneNotOut", 1899, "England", "Seventy One Not Out (1899)"),
    ("in.ernet.dli.2015.109710", 1903, "England", "Cricket (Fry, Ranjitsinhji, Jessop, Townsend, Brann, 1903)"),
    ("crickethigwaysby0000unse", 1927, "England", "Cricket Highways and Byways (1927)"),
    ("englandovercrick0000dudl", 1927, "England", "England Over: A Cricket Book (1927)"),
    ("cricketbatmanshi0000cbfr", 1912, "England", "Cricket (Batsmanship) (C. B. Fry, 1912)"),
    ("cricket00hutcrich", 1903, "England", "Cricket (Horace G. Hutchinson, 1903)"),
    ("internationalcri00phil", 1872, "United States", "International Cricket Fete (1872)"),
    ("howtoplaycricket00newh", 1881, "United States", "How to Play Cricket: A Manual for American Cricketers (1881)"),
    ("the-cricket-players-pocket-companion-1859", 1859, "United States", "The Cricket Player's Pocket Companion (1859)"),
    ("boysbookofcricke0000fahh", 1924, "England", "The Boy's Book of Cricket (F. A. H. Henley, 1924)"),
    ("cihm_52145", 1878, "Canada", "Three Great Cricket Matches, Toronto (1878)"),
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
    "vancouver": ("vancouver-cricket-club", "Vancouver Cricket Club", "Canada"),
    "quebec": ("quebec-cricket-club", "Quebec Cricket Club", "Canada"),
    "kingston": ("kingston-ontario-cricket-club", "Kingston Cricket Club (Ontario)", "Canada"),
    # England historical counties, clubs, universities & schools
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

COUNTRY_SCOPED_HISTORICAL_CLUBS: dict[tuple[str, str], tuple[str, str, str]] = {
    ("victoria", "Canada"): ("victoria-bc-cricket-club", "Victoria Cricket Club (BC)", "Canada"),
    ("victoria", "Australia"): ("victoria", "Victoria", "Australia"),
    ("victoria", "England"): ("victoria", "Victoria", "Australia"),
    ("london", "Canada"): ("london-ontario-cricket-club", "London Cricket Club (Ontario)", "Canada"),
    ("oxford", "England"): ("oxford-university-cricket-club", "Oxford University Cricket Club", "England"),
    ("cambridge", "England"): ("cambridge-university-cricket-club", "Cambridge University Cricket Club", "England"),
}

_BC_QUALIFIER_RE = re.compile(r"\b(?:B\.?\s*C\.?|British\s+Columbia)\b", re.IGNORECASE)
_OX_CAM_UNIV_QUALIFIER_RE = re.compile(r"^\s*(?:University|Univ\.?|U\.?C\.?C\.?)\b", re.IGNORECASE)
_OX_CAM_PRESS_RE = re.compile(
    r"\b(?:(?:university|univ\.?|u\.)[\s,\-]*press|(?:oxford|cambridge)[\s,\-]*press)\b",
    re.IGNORECASE,
)
_CLUB_STREET_SUFFIX_RE = re.compile(
    r"^[\s,\-]*(?:(?:street|road|square|terrace|lane|circus|avenue|row|place|crescent|gardens|chambers|buildings)\b|(?:st|rd|sq|ave)(?:\.(?!\w)|\b))",
    re.IGNORECASE,
)


def _resolve_country_scoped_club(
    club_key: str,
    default_country: str,
    line: str,
    *,
    club_after: str | None = None,
) -> tuple[str, str, str] | None:
    if club_key in ("oxford", "cambridge"):
        if _OX_CAM_PRESS_RE.search(line):
            return None
        if club_after is not None:
            segment = club_after.split(";", 1)[0]
            if _CLUB_STREET_SUFFIX_RE.match(segment):
                return None
            if default_country == "England" or _OX_CAM_UNIV_QUALIFIER_RE.match(segment):
                return COUNTRY_SCOPED_HISTORICAL_CLUBS[(club_key, "England")]
            return None
        if re.search(
            rf"\b{re.escape(club_key)}[\s,\-]*(?:(?:street|road|square|terrace|lane|circus|avenue|row|place|crescent|gardens|chambers|buildings)\b|(?:st|rd|sq|ave)(?:\.(?!\w)|\b))",
            line,
            re.IGNORECASE,
        ):
            return None
        if default_country == "England" or re.search(
            rf"\b{re.escape(club_key)}\s+(?:University|Univ\.?|U\.?C\.?C\.?)\b",
            line,
            re.IGNORECASE,
        ):
            return COUNTRY_SCOPED_HISTORICAL_CLUBS[(club_key, "England")]
        return None
    hit = COUNTRY_SCOPED_HISTORICAL_CLUBS.get((club_key, default_country))
    if hit is not None:
        if club_key in ("victoria", "london"):
            if club_after is not None:
                if _CLUB_STREET_SUFFIX_RE.match(club_after.split(";", 1)[0]):
                    return None
            elif re.search(
                rf"\b{re.escape(club_key)}[\s,\-]*(?:(?:street|road|square|terrace|lane|circus|avenue|row|place|crescent|gardens|chambers|buildings)\b|(?:st|rd|sq|ave)(?:\.(?!\w)|\b))",
                line,
                re.IGNORECASE,
            ):
                return None
        return hit
    if club_key == "victoria" and default_country == "United States" and _BC_QUALIFIER_RE.search(line):
        return ("victoria-bc-cricket-club", "Victoria Cricket Club (BC)", "Canada")
    return None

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
        "phone",
        "building",
        "telegram",
        "gazette",
        "institute",
        "gardens",
        "pagoda",
        "market",
        "hall",
        "coach",
        "electrics",
        "pall",
        "mall",
        "foot",
        "ball",
        "general",
        "manager",
        "sun",
        "tribune",
        "journal",
        "news",
        "daily",
        "mayor",
        "publication",
        "office",
        "christ",
        "church",
        "clarendon",
        "press",
    }
)

_VOWELS = frozenset("aeiouyAEIOUY")
_VALID_V_SURNAMES = frozenset({"dev", "shiv", "lev", "dov", "krav"})
_OCR_CORRUPT_SUBSTRINGS = ("feilow", "pheison", "kcy", "dcy", "tcy", "mcy")

# Pattern A: "<Initials or First> <Surname>, <Club>"
_ALL_CLUB_KEYS = set(VERIFIED_HISTORICAL_CLUBS.keys()) | {k for k, _c in COUNTRY_SCOPED_HISTORICAL_CLUBS.keys()}
_CLUB_ALTERNATIVES = "|".join(
    sorted((re.escape(k) for k in _ALL_CLUB_KEYS), key=len, reverse=True)
)
_PATTERN_A_CLUB_ROW_RE = re.compile(
    rf"^\s*(?:\d{{1,3}}\.?\s+)?([A-Z](?:\.?\s+[A-Z]){{0,2}}\.?\s+[A-Z][a-zA-Z'\-]{{2,22}}|[A-Z][a-z]{{2,14}}\s+(?:[A-Z]\.?\s+)?[A-Z][a-zA-Z'\-]{{2,22}})\s*[,.;:]\s*({_CLUB_ALTERNATIVES})\b",
    re.IGNORECASE,
)
_BAD_PATTERN_A_LINE_RE = re.compile(
    r'[:";]|\b(?:associated\s+press|(?:university|univ\.?|u\.)[\s,\-]*press|(?:oxford|cambridge)[\s,\-]*press|general\s+manager|sun\s*:|foot\s+ball|writing\s+from\s+the\s+office|daily\s+news|chicago\s+tribune|chicago\s+journal|evening\s+telegram|new\s+york\s+sun)\b',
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
_PATTERN_C_DISMISSAL_TAIL_RE = re.compile(r"\b(?:b\.?|c\.?|lbw\.?|st\.?|not\s+out|run\s+out)\b", re.IGNORECASE)

# Pattern D: Surname-first scorecard dismissal row "<Surname>, <Init.>, <dismissal>" (occ >= 2)
_PATTERN_D_SURNAME_SCORECARD_RE = re.compile(
    r"^\s*([A-Z][a-zA-Z'\-]{2,20})\s*,\s*(?:Dr\.?\s+)?([A-Z](?:\.?\s+[A-Z]){0,2}\.?)\s*[,.;]?\s*"
    r"(?:lbw\.?\s*,?\s*b\.?|c\.?\s*(?:&\s*b\.?|[A-Za-z'\-. ]{1,24}[,;.]?\s*b\.?)|c\s*,\s*[A-Z][a-zA-Z'\-]{2,20}"
    r"|st\.?\s+[A-Z][A-Za-z'\-. ]{1,24}[,;.]?\s*b\.?|b\.?\s*,?\s*[A-Z][a-zA-Z'\-]{2,20}|not\s+out|run\s+out)\b"
)

# Pattern E: School-suffix scorecard row "<First/Init Surname> (ma.|mi.), <dismissal>" (occ >= 2)
_PATTERN_E_SCHOOL_SUFFIX_RE = re.compile(
    r"^\s*([A-Z](?:\.?\s+[A-Z]){0,2}\.?\s+[A-Z][a-zA-Z'\-]{2,20}|[A-Z][a-z]{2,14}\s+(?:[A-Z]\.?\s+)?[A-Z][a-zA-Z'\-]{2,20})"
    r"\s*\((?:ma|mi|sen|jun|capt|wk)\.?\)\s*[,.;]?\s*"
    r"(?:lbw\.?\s*,?\s*b\.?|c\.?\s+[A-Z][A-Za-z'\-. ]{1,24}(?:[,;.]?\s*b\.?)?|c\s*&\s*b\.?\s+[A-Z]"
    r"|st\.?\s+[A-Z][A-Za-z'\-. ]{1,24}[,;.]?\s*b\.?|b\.?\s+[A-Z][a-zA-Z'\-]{2,20}|not\s+out|run\s+out)\b",
    re.IGNORECASE,
)

# Pattern F: Book index entry "<Surname>, <A. B.>" (optional trailing page numbers ONLY; occ >= 2 + place filter)
_PATTERN_F_INDEX_RE = re.compile(
    r"^\s*([A-Z][a-zA-Z'\-]{2,20})\s*,\s*([A-Z]\.(?:\s+[A-Z]\.){0,2})(?:\s*,\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?)*\s*\.?\s*$"
)
# Applied strictly to Pattern F (NOT Patterns A-E, preserving real players like N. B. Coleman, C. T. Hole, D. C. Legard)
_PATTERN_F_UK_POSTCODES: frozenset[str] = frozenset({"NW", "SW", "NE", "SE", "EC", "WC"})
_PATTERN_F_GLOBAL_POSTAL_CODES: frozenset[str] = frozenset(
    {"NW", "SW", "NE", "EC", "WC", "NJ", "NY", "RI", "NB", "NS", "ON", "QC", "BC", "PQ", "UC", "SK"}
)
_PATTERN_F_CLUB_ABBR_CODES: frozenset[str] = frozenset({"CC", "FC"})
_PATTERN_F_NA_STATE_CODES: frozenset[str] = frozenset(
    {
        "NJ", "NY", "RI", "NB", "NS", "PE", "ON", "QC", "BC", "LC", "PA", "MD", "VA",
        "KY", "CT", "NH", "VT", "WV", "SC", "NC", "GA", "FL", "IL", "IN", "OH",
        "MI", "WI", "MN", "MO", "IA", "KS", "DC", "US", "UK", "NZ",
    }
)

# Safe pure geographic/place/province/country stopwords (avoid real cricketer surnames like
# Jackson, Hamilton, Wellington, Victoria, Clifton, Oxford, Cambridge, Zug, Llewellyn).
GEO_PLACE_STOPWORDS: frozenset[str] = frozenset(
    {
        "fredericton",
        "seabright",
        "ottawa",
        "toronto",
        "montreal",
        "winnipeg",
        "quebec",
        "vancouver",
        "halifax",
        "edmonton",
        "calgary",
        "saskatchewan",
        "manitoba",
        "alberta",
        "ontario",
        "england",
        "scotland",
        "ireland",
        "wales",
        "canada",
        "australia",
        "india",
        "america",
        "africa",
        "europe",
        "london",
        "belfast",
        "dublin",
        "edinburgh",
        "glasgow",
        "liverpool",
        "manchester",
        "birmingham",
        "sheffield",
        "leeds",
        "nottingham",
        "cardiff",
        "portsmouth",
        "plymouth",
        "southampton",
        "brighton",
        "dover",
        "folkestone",
        "scarborough",
        "eastbourne",
        "hastings",
        "maidstone",
        "croydon",
        "woolwich",
        "greenwich",
        "aldershot",
        "chatham",
        "sandhurst",
        "charterhouse",
        "haileybury",
        "marlborough",
        "cheltenham",
        "westminster",
        "quidnuncs",
        "incogniti",
        "glamorgan",
        "bristol",
        "adelaide",
        "brisbane",
        "hobart",
        "christchurch",
        "dunedin",
        "johannesburg",
        "durban",
        "pretoria",
        "capetown",
        "colombo",
        "karachi",
        "simla",
        "lucknow",
        "allahabad",
        "bangalore",
        "hyderabad",
        "secunderabad",
        "darjeeling",
        "newcastle",
        "norwich",
        "ipswich",
        "exeter",
        "worcester",
        "leicester",
        "northampton",
        "derby",
        "gloucester",
        "shrewsbury",
        "pennsylvania",
        "massachusetts",
        "connecticut",
        "virginia",
        "maryland",
        "newjersey",
        "newyork",
        "brooklyn",
        "baltimore",
        "chicago",
        "boston",
        "pittsburgh",
        "detroit",
        "newark",
        "paterson",
        "germantown",
        "philadelphia",
        "alameda",
        "california",
        "florida",
        "georgia",
        "ohio",
        "illinois",
        "indiana",
        "michigan",
        "wisconsin",
        "texas",
        "barbados",
        "trinidad",
        "jamaica",
        "demerara",
        "guiana",
        "bermuda",
        "gibraltar",
        "malta",
        "ceylon",
        "egypt",
        "france",
        "germany",
        "holland",
        "belgium",
    }
)

_HONORIFIC_RE = re.compile(
    r"\b(?:Dr|Rev|Hon|Capt|Col|Maj|Gen|Lieut|Sgt|Adm|Cmdr|Mr|Mrs|Miss|Jr|Sr|Esq"
    r"|Major|Captain|Colonel|General|Lieutenant|Sergeant|Corporal|Private"
    r"|Reverend|Doctor|Professor|Admiral|Commander|Bishop|Dean|Canon|Archdeacon"
    r"|Messrs|Esquire|Sir|Lord|Lady|Earl|Baron|Viscount|Duke|Count)\.?\b",
    re.IGNORECASE,
)
_PURE_ASCII_SURNAME_RE = re.compile(
    r"^(?:[ODL]'[A-Z][a-z]{2,18}|Ma?c[A-Z][a-z]{2,18}|[A-Z][a-z]{2,19}(?:['\-][A-Z][a-z]{1,14})?)$"
)
_YEAR_HEADER_RE = re.compile(r"\b(17[3-9]\d|18[0-9]\d|19[0-2]\d)\b")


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
    conf_sum: float = 0.0
    conf_count: int = 0

    @property
    def mean_x_wconf(self) -> float:
        return (self.conf_sum / self.conf_count) if self.conf_count > 0 else 50.0


@dataclass(slots=True)
class InternetArchivePdResult:
    people: list[PersonRecord] = field(default_factory=list)
    competition_seasons: list[CompetitionSeasonMeta] = field(default_factory=list)
    player_seasons: list[PlayerSeasonAggregate] = field(default_factory=list)
    volumes_processed: int = 0
    volumes_failed: int = 0
    volumes_hocr: int = 0
    volumes_djvu_fallback: int = 0
    volumes_goog_skipped: int = 0
    raw_matches_parsed: int = 0
    unique_ocr_players: int = 0
    new_players_emitted: int = 0


_HOCR_WCONF_RE = re.compile(r"\bx_wconf\s+(\d{1,3})\b", re.I)
_HOCR_BLOCK_CLASSES = frozenset(
    {"ocr_line", "ocr_header", "ocr_caption", "ocr_textfloat", "ocr_carea", "ocr_par", "ocr_page"}
)
_HOCR_BLOCK_TAGS = frozenset({"p", "div", "section", "article", "body", "header", "footer"})


class _HocrLineParser(HTMLParser):
    """State-machine hOCR parser preserving nested word tags and missing x_wconf tokens."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[tuple[str, list[tuple[str, int]]]] = []
        self._span_stack: list[str] = []
        self._block_tag_stack: list[tuple[str, bool, int]] = []
        self._in_line = False
        self._line_words: list[tuple[str, int]] = []
        self._in_word = False
        self._word_conf = -1
        self._word_parts: list[str] = []

    def _in_caption(self) -> bool:
        return "caption" in self._span_stack or any(is_cap for _tag, is_cap, _depth in self._block_tag_stack)

    def _flush_word(self) -> None:
        if not self._in_word:
            return
        word = re.sub(r"\s+", " ", "".join(self._word_parts)).strip()
        if word and self._in_line:
            self._line_words.append((word, self._word_conf))
        self._in_word = False
        self._word_conf = -1
        self._word_parts = []

    def _flush_line(self, *, clear_stack: bool = False) -> None:
        self._flush_word()
        if self._in_line and self._line_words and not self._in_caption():
            self.lines.append((" ".join(w for w, _ in self._line_words), self._line_words))
        self._in_line = False
        self._line_words = []
        if clear_stack:
            self._span_stack.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_tokens = set(attr_map.get("class", "").lower().split())
        if t in _HOCR_BLOCK_TAGS:
            self._flush_line()
            # HTML5 implicitly closes an open <p> when another <p> starts.
            if t == "p" and self._block_tag_stack and self._block_tag_stack[-1][0] == "p":
                _ptag, _pcap, p_depth = self._block_tag_stack.pop()
                del self._span_stack[p_depth:]
            self._block_tag_stack.append((t, "ocr_caption" in cls_tokens, len(self._span_stack)))
            return
        if t != "span":
            return
        if "ocr_caption" in cls_tokens:
            self._flush_line()
            self._span_stack.append("caption")
        elif "ocr_line" in cls_tokens:
            self._flush_line()
            if not self._in_caption():
                self._in_line = True
                self._line_words = []
            self._span_stack.append("line")
        elif cls_tokens & _HOCR_BLOCK_CLASSES:
            self._flush_line()
            self._span_stack.append("block")
        elif "ocrx_word" in cls_tokens:
            if not self._in_line or self._in_caption():
                self._span_stack.append("other")
                return
            self._flush_word()
            cm = _HOCR_WCONF_RE.search(attr_map.get("title", ""))
            self._in_word = True
            self._word_conf = int(cm.group(1)) if cm else -1
            self._word_parts = []
            self._span_stack.append("word")
        else:
            self._span_stack.append("other")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _HOCR_BLOCK_TAGS:
            for idx in range(len(self._block_tag_stack) - 1, -1, -1):
                if self._block_tag_stack[idx][0] == t:
                    self._flush_line()
                    saved_depth = self._block_tag_stack[idx][2]
                    del self._block_tag_stack[idx:]
                    del self._span_stack[saved_depth:]
                    return
            self._flush_line(clear_stack=not self._in_caption())
            return
        if t != "span" or not self._span_stack:
            return
        kind = self._span_stack.pop()
        if kind == "word":
            self._flush_word()
        elif kind == "line":
            self._flush_line()

    def handle_data(self, data: str) -> None:
        if self._in_word:
            self._word_parts.append(data)

    def finalize(self) -> None:
        self._flush_line()


def parse_hocr_lines(hocr_html: str) -> list[tuple[str, list[tuple[str, int]]]]:
    """Pure-stdlib HTMLParser ABBYY/Tesseract hOCR parser handling multi-class lines and nested word tags."""
    if not hocr_html:
        return []
    parser = _HocrLineParser()
    parser.feed(hocr_html)
    parser.close()
    parser.finalize()
    return parser.lines


def _hocr_word_spans(line_words: Sequence[tuple[str, int]]) -> tuple[str, list[tuple[int, int, str, int]]]:
    parts: list[str] = []
    spans: list[tuple[int, int, str, int]] = []
    pos = 0
    for raw_w, conf in line_words:
        tok = re.sub(r"\s+", " ", raw_w).strip()
        if not tok:
            continue
        if parts:
            pos += 1
        start = pos
        end = start + len(tok)
        parts.append(tok)
        spans.append((start, end, tok, conf))
        pos = end
    return " ".join(parts), spans


def _surname_hocr_conf(
    clean_name: str,
    line_words: Sequence[tuple[str, int]] | None,
    *,
    surname_span: tuple[int, int] | None = None,
    line_text: str | None = None,
) -> int | None:
    """Return the minimum hOCR x_wconf for the target surname (-1 if any matched word lacks x_wconf).

    Disambiguated callers (such as parse_ocr_text) should pass both ``surname_span`` and
    ``line_text`` so evaluation is pinned strictly to the matched regex span. Direct callers
    omitting those arguments use a conservative fallback that fails closed by taking the
    minimum across both punctuated-surname and exact-given+surname matches.
    """
    if not line_words:
        return None
    surname_tok = re.sub(r"[^a-z]", "", clean_name.split()[-1].lower())
    if not surname_tok:
        return None

    # Span-exact mode: evaluate strictly the matched regex span in line_text.
    if surname_span is not None and line_text is not None:
        s_start, s_end = surname_span
        joined_line, spans = _hocr_word_spans(line_words)
        overlapping: list[int] = []
        if joined_line == line_text:
            overlapping = [
                conf for w_start, w_end, _tok, conf in spans if w_end > s_start and w_start < s_end
            ]
        else:
            # Handle callers providing joined line_text against split hOCR tokens (e.g., Dris + coll,).
            alpha_start = len(re.sub(r"[^a-z]", "", line_text[:s_start].lower()))
            alpha_end = len(re.sub(r"[^a-z]", "", line_text[:s_end].lower()))
            if alpha_end > alpha_start:
                cur = 0
                acc_alpha: list[str] = []
                for raw_w, conf in line_words:
                    w_alpha = re.sub(r"[^a-z]", "", raw_w.lower())
                    w_a_start = cur
                    w_a_end = cur + len(w_alpha)
                    cur = w_a_end
                    if w_a_end > alpha_start and w_a_start < alpha_end:
                        acc_alpha.append(w_alpha)
                        overlapping.append(conf)
                if "".join(acc_alpha) != surname_tok:
                    return None
        if not overlapping:
            return None
        return -1 if any(c < 0 for c in overlapping) else min(overlapping)

    # Direct-call fallback when no regex span is provided: prefer exact given+surname+punct,
    # then fail closed by taking min() across both (True, False) and (False, True) matches,
    # supporting surnames split or hyphenated across contiguous tokens.
    name_toks = [t for t in (re.sub(r"[^a-z]", "", p.lower()) for p in clean_name.split()) if t]
    given_toks = name_toks[:-1] if len(name_toks) >= 2 else []
    norm_words = [(re.sub(r"[^a-z]", "", w.lower()), w.rstrip(), conf) for w, conf in line_words]

    def _collect(require_punct: bool, require_given: bool) -> list[int]:
        found: list[int] = []
        g_len = len(given_toks) if require_given else 0
        for i in range(len(norm_words)):
            if require_given:
                if i + g_len >= len(norm_words):
                    break
                if [norm_words[i + k][0] for k in range(g_len)] != given_toks:
                    continue
            acc = ""
            confs: list[int] = []
            for j in range(i + g_len, len(norm_words)):
                w_norm, w_raw, w_conf = norm_words[j]
                if not w_norm:
                    continue
                acc += w_norm
                confs.append(w_conf)
                if acc == surname_tok:
                    if not require_punct or w_raw.endswith((",", ";")):
                        found.append(-1 if any(c < 0 for c in confs) else min(confs))
                    break
                if not surname_tok.startswith(acc):
                    break
        return found

    if given_toks:
        exact_hits = _collect(True, True)
        if exact_hits:
            return -1 if any(c < 0 for c in exact_hits) else min(exact_hits)
        ambig_hits = _collect(True, False) + _collect(False, True)
        if ambig_hits:
            return -1 if any(c < 0 for c in ambig_hits) else min(ambig_hits)
    else:
        punct_hits = _collect(True, False)
        if punct_hits:
            return -1 if any(c < 0 for c in punct_hits) else min(punct_hits)

    fallback_hits = _collect(False, False)
    if fallback_hits:
        return -1 if any(c < 0 for c in fallback_hits) else min(fallback_hits)
    return None


def _edit_distance_lte_1(a: str, b: str) -> bool:
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = 0
        for ca, cb in zip(a, b):
            if ca != cb:
                diffs += 1
                if diffs > 1:
                    return False
        return diffs == 1
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    i = j = diffs = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def _name_parts_for_fuzzy(norm_name: str) -> tuple[str, str, tuple[str, ...], str] | None:
    toks = [t for t in norm_name.split() if t]
    if len(toks) < 2:
        return None
    first_tok = toks[0]
    first_init = first_tok[0]
    mid_inits = tuple(t[0] for t in toks[1:-1])
    surname = toks[-1]
    return (first_init, first_tok, mid_inits, surname)


def _can_collapse_ocr_typo(item: OcrExtractedPlayer, keeper: OcrExtractedPlayer) -> bool:
    if (
        item.conf_count > 0
        and item.mean_x_wconf < 50
        and keeper.conf_count > 0
        and keeper.mean_x_wconf >= item.mean_x_wconf + 15
    ):
        return True
    if item.occurrences == 1 and (
        keeper.occurrences >= 3
        or (
            item.conf_count > 0
            and item.mean_x_wconf < 50
            and (
                keeper.occurrences >= 2
                or (keeper.conf_count > 0 and keeper.mean_x_wconf >= item.mean_x_wconf + 15)
            )
        )
    ):
        return True
    if keeper.occurrences >= item.occurrences * 3 and (
        item.conf_count == 0 or item.mean_x_wconf < 55
    ):
        return True
    return False


def _ocr_digraph_skeleton(s: str) -> str:
    return s.replace("rn", "m").replace("li", "h").replace("vv", "w").replace("im", "un").replace("ee", "e")


def collapse_ocr_near_duplicates(
    players: dict[str, OcrExtractedPlayer],
    max_year_gap: int = 10,
) -> dict[str, OcrExtractedPlayer]:
    """Collapse asymmetric edit-distance-1 and digraph OCR surname typos within the same country and era cluster.

    Ranking puts verified clubs, occurrence count, measured hOCR confidence (so unmeasured djvu.txt
    default 50.0 never outranks measured hOCR entries like 49.0), and mean x_wconf ahead of name tie-breaks.
    """
    if len(players) < 2:
        return dict(players)

    def _score(p: OcrExtractedPlayer) -> tuple[int, int, int, float, str]:
        return (
            int(p.club_verified),
            p.occurrences,
            int(p.conf_count > 0),
            p.mean_x_wconf,
            p.normalized_name,
        )

    ordered = sorted(players.items(), key=lambda kv: _score(kv[1]), reverse=True)
    kept: dict[str, OcrExtractedPlayer] = {}
    clusters_by_bucket: dict[
        tuple[str, str, tuple[str, ...]],
        list[list[tuple[str, str, OcrExtractedPlayer]]],
    ] = {}

    for norm, item in ordered:
        parts = _name_parts_for_fuzzy(norm)
        if parts is None:
            kept[norm] = item
            continue
        f_init, f_tok, m_inits, sur = parts
        bucket_key = (item.country, f_init, m_inits)
        collapsed = False
        if len(sur) >= 5:
            # Directional cluster membership: absorbs chain triples (e.g. Hitchen <- Hitehen <- Hitehcn)
            # without allowing an undirected bridge typo, initial-only bridge, full-name-to-initial drop,
            # or multi-hop year drift past max_year_gap relative to the cluster anchor.
            for members in clusters_by_bucket.get(bucket_key, ()):
                root_f_tok, _root_sur, root_item = members[0]
                if abs(item.season_year - root_item.season_year) > max_year_gap:
                    continue
                if len(f_tok) > 1 and (
                    len(root_f_tok) == 1 or not _edit_distance_lte_1(f_tok, root_f_tok)
                ):
                    continue
                for m_f_tok, m_sur, m_item in members:
                    if len(m_sur) < 5:
                        continue
                    if abs(item.season_year - m_item.season_year) > max_year_gap:
                        continue
                    if len(f_tok) > 1 and len(m_f_tok) == 1:
                        continue
                    if len(f_tok) > 1 and len(m_f_tok) > 1 and not _edit_distance_lte_1(f_tok, m_f_tok):
                        continue
                    if not (
                        _edit_distance_lte_1(sur, m_sur)
                        or _ocr_digraph_skeleton(sur) == _ocr_digraph_skeleton(m_sur)
                    ):
                        continue
                    if (
                        item.club_verified
                        and m_item.club_verified
                        and item.team_slug != m_item.team_slug
                        and item.occurrences >= 2
                        and (item.conf_count == 0 or item.mean_x_wconf >= 50)
                    ):
                        continue
                    if _can_collapse_ocr_typo(item, m_item):
                        members.append((f_tok, sur, item))
                        collapsed = True
                        break
                if collapsed:
                    break
        if not collapsed:
            kept[norm] = item
            clusters_by_bucket.setdefault(bucket_key, []).append([(f_tok, sur, item)])
    return kept


def collapse_dropped_middle_initials(
    players: dict[str, OcrExtractedPlayer],
) -> dict[str, OcrExtractedPlayer]:
    """Collapse unambiguous dropped-middle-initial forms (e.g. A. Baines -> A. M. Baines).

    Preserves hyphens in the surname key (preventing A. Jones -> A. Lloyd-Jones), protects prolific
    short forms (occ > 4, e.g. R. Garnett vs R. J. Garnett), and collapses strictly when exactly one
    longer prefix candidate exists in the same (source_identifier, season_year) — or cross-volume
    within 25y only when no same-volume match exists, occ <= 2, and team_slug matches.
    """
    if len(players) < 2:
        return dict(players)

    by_key: dict[tuple[str, str, str], list[tuple[str, tuple[str, ...], OcrExtractedPlayer]]] = {}
    for norm, item in players.items():
        if not (item.club_verified or item.occurrences >= 2):
            continue
        toks = [t for t in norm.split() if t]
        if len(toks) < 2 or len(toks[0]) != 1:
            continue
        raw_parts = item.full_name.split()
        if not raw_parts:
            continue
        hyphen_sur = raw_parts[-1].lower()
        mi = tuple(t[0] for t in toks[1:-1])
        by_key.setdefault((item.country, toks[0], hyphen_sur), []).append((norm, mi, item))

    drop_norms: set[str] = set()
    for group in by_key.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda g: g[0])
        for s_norm, s_mi, s_item in group:
            if s_norm in drop_norms or s_item.occurrences > 4:
                continue
            cands = [
                (l_norm, l_mi, l_item)
                for l_norm, l_mi, l_item in group
                if l_norm != s_norm
                and l_norm not in drop_norms
                and len(l_mi) > len(s_mi)
                and l_mi[: len(s_mi)] == s_mi
            ]
            if not cands:
                continue
            same_vol = [
                c
                for c in cands
                if c[2].source_identifier == s_item.source_identifier
                and c[2].season_year == s_item.season_year
                and (not (s_item.club_verified and c[2].club_verified) or c[2].team_slug == s_item.team_slug)
            ]
            chosen: tuple[str, tuple[str, ...], OcrExtractedPlayer] | None = None
            if len(same_vol) == 1:
                chosen = same_vol[0]
            elif not same_vol and s_item.occurrences <= 2:
                cross_vol = [
                    c
                    for c in cands
                    if abs(c[2].season_year - s_item.season_year) <= 25
                    and c[2].team_slug == s_item.team_slug
                ]
                if len(cross_vol) == 1:
                    chosen = cross_vol[0]
            if chosen is None:
                continue
            _l_norm, _l_mi, keeper = chosen
            keeper.occurrences += s_item.occurrences
            keeper.conf_sum += s_item.conf_sum
            keeper.conf_count += s_item.conf_count
            if s_item.club_verified and not keeper.club_verified:
                keeper.club_verified = True
                keeper.team_slug = s_item.team_slug
                keeper.team_name = s_item.team_name
            if keeper.role_hint == "unknown" and s_item.role_hint != "unknown":
                keeper.role_hint = s_item.role_hint
            elif {keeper.role_hint, s_item.role_hint} == {"batter", "bowler"}:
                keeper.role_hint = "all_rounder"
            drop_norms.add(s_norm)

    if not drop_norms:
        return dict(players)
    return {k: v for k, v in players.items() if k not in drop_norms}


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
    # Reject classic OCR "I" -> "l"/"1" misreads in McI- surnames (Mclver, Mcllwraith, Mclntosh)
    # while keeping genuine McLean/McLeod/McLaren/McLaughlin where 'l' is followed by a vowel.
    if re.match(r"^Mc[l1][bcdfghjklmnpqrstvwxz]", surname):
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
    *,
    hocr_lines: Sequence[tuple[str, list[tuple[str, int]]]] | None = None,
    min_hocr_conf: int = MIN_HOCR_SURNAME_CONF,
    place_stopwords: frozenset[str] | None = None,
) -> list[OcrExtractedPlayer]:
    """Extract strictly verified historical players from a Public Domain Internet Archive OCR text or hOCR lines."""
    source_url = f"https://archive.org/details/{identifier}"
    by_key: dict[tuple[str, str], OcrExtractedPlayer] = {}
    current_year = default_year if default_year != 1800 else 1799
    in_bowling_section = False
    combined_places = GEO_PLACE_STOPWORDS | (place_stopwords or frozenset())

    hocr_active = hocr_lines is not None

    def _matched_surname_span(m: re.Match[str], group_idx: int = 1) -> tuple[int, int]:
        grp = m.group(group_idx)
        sur_m = re.search(r"([A-Za-z'\-]+)\s*[,.;:]?\s*$", grp)
        if sur_m:
            return (m.start(group_idx) + sur_m.start(1), m.start(group_idx) + sur_m.end(1))
        return m.span(group_idx)

    def _record(
        name: str,
        team_slug: str,
        team_name: str,
        country: str,
        yr: int,
        role_hint: PlayerRole,
        *,
        club_verified: bool,
        word_conf: int | None = None,
    ) -> None:
        if yr == 1800:
            yr = 1799
        if hocr_active and (word_conf is None or word_conf < min_hocr_conf):
            return
        if word_conf is not None and word_conf < min_hocr_conf:
            return
        norm = normalize_name(name)
        if not norm:
            return
        key = (norm, team_slug)
        if key in by_key:
            existing = by_key[key]
            existing.occurrences += 1
            if word_conf is not None:
                existing.conf_sum += float(word_conf)
                existing.conf_count += 1
            if club_verified:
                existing.club_verified = True
            if len(name) > len(existing.full_name):
                existing.full_name = name
            if existing.role_hint == "unknown" and role_hint != "unknown":
                existing.role_hint = role_hint
            elif {existing.role_hint, role_hint} == {"batter", "bowler"}:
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
            conf_sum=float(word_conf) if word_conf is not None else 0.0,
            conf_count=1 if word_conf is not None else 0,
        )

    default_team_slug, default_team_name = _default_team_for_volume(identifier, default_country)
    iterable: Sequence[tuple[str, list[tuple[str, int]] | None]] = (
        hocr_lines if hocr_lines is not None else [(ln, None) for ln in text.splitlines()]
    )

    for raw_line, line_words in iterable:
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        # Length-preserving Unicode punctuation normalization (keeps hOCR span indices aligned).
        line = (
            line.replace("\u2019", "'")
            .replace("\u2018", "'")
            .replace("\u02bc", "'")
            .replace("\u2013", "-")
            .replace("\u2014", "-")
        )
        up = line.upper()
        if "BOWLING AVERAGES" in up or "BOWLING ANALYSIS" in up:
            in_bowling_section = True
            if len(line) <= 60:
                ym = _YEAR_HEADER_RE.search(line)
                if ym and int(ym.group(1)) != 1800:
                    current_year = int(ym.group(1))
            continue
        if "BATTING AVERAGES" in up or (up.startswith("SCORES") and len(line) <= 45):
            in_bowling_section = False
            if len(line) <= 60:
                ym = _YEAR_HEADER_RE.search(line)
                if ym and int(ym.group(1)) != 1800:
                    current_year = int(ym.group(1))
            continue

        # Pattern A: "<Name>, <Verified Club>"
        ma = _PATTERN_A_CLUB_ROW_RE.match(line)
        if ma and not _BAD_PATTERN_A_LINE_RE.search(line):
            clean_nm = clean_and_validate_ocr_name(ma.group(1))
            club_key = ma.group(2).strip().lower()
            club_info = VERIFIED_HISTORICAL_CLUBS.get(club_key) or _resolve_country_scoped_club(
                club_key,
                default_country,
                line,
                club_after=line[ma.end(2) :],
            )
            if clean_nm and club_info:
                tslug, tname, ctry = club_info
                role: PlayerRole = "bowler" if in_bowling_section else "batter"
                wconf = _surname_hocr_conf(
                    clean_nm,
                    line_words,
                    surname_span=_matched_surname_span(ma, 1),
                    line_text=line,
                )
                _record(clean_nm, tslug, tname, ctry, current_year, role, club_verified=True, word_conf=wconf)
            continue

        # Pattern B: Scorecard dismissal line "<Name>, c X b Y" / "b Y" / "lbw b Y" / "not out"
        mb = _PATTERN_B_SCORECARD_RE.match(line)
        if mb:
            clean_nm = clean_and_validate_ocr_name(mb.group(1))
            if clean_nm:
                wconf = _surname_hocr_conf(
                    clean_nm,
                    line_words,
                    surname_span=_matched_surname_span(mb, 1),
                    line_text=line,
                )
                _record(
                    clean_nm,
                    default_team_slug,
                    default_team_name,
                    default_country,
                    current_year,
                    "unknown",
                    club_verified=(identifier == "historyofstateni00walk"),
                    word_conf=wconf,
                )
            continue

        # Pattern C: "<Rank> <Surname>, <Initials>" (Canadian averages)
        mc = _PATTERN_C_SURNAME_FIRST_RE.match(line)
        if mc and not _PATTERN_C_DISMISSAL_TAIL_RE.search(line[mc.end(2) :]):
            reordered = f"{mc.group(2).strip()} {mc.group(1).strip()}"
            clean_nm = clean_and_validate_ocr_name(reordered)
            if clean_nm:
                role = "bowler" if in_bowling_section else "batter"
                tail = line[mc.end(2) :]
                is_stat_row = bool(re.search(r"(?:\.{2,}|\d)", tail)) and not bool(
                    re.search(r"\b(?:17|18|19)\d{2}\b", tail)
                )
                wconf = _surname_hocr_conf(
                    clean_nm,
                    line_words,
                    surname_span=mc.span(1),
                    line_text=line,
                )
                _record(
                    clean_nm,
                    default_team_slug,
                    default_team_name,
                    default_country,
                    current_year,
                    role,
                    club_verified=is_stat_row,
                    word_conf=wconf,
                )
            continue

        # Pattern D: Surname-first scorecard "<Surname>, <Init.>, <dismissal>" (strictly occ >= 2)
        md = _PATTERN_D_SURNAME_SCORECARD_RE.match(line)
        if md:
            raw_sur = md.group(1).strip()
            if raw_sur.lower() not in combined_places:
                reordered = f"{md.group(2).strip()} {raw_sur}"
                clean_nm = clean_and_validate_ocr_name(reordered)
                if clean_nm:
                    wconf = _surname_hocr_conf(
                        clean_nm,
                        line_words,
                        surname_span=md.span(1),
                        line_text=line,
                    )
                    _record(
                        clean_nm,
                        default_team_slug,
                        default_team_name,
                        default_country,
                        current_year,
                        "unknown",
                        club_verified=False,
                        word_conf=wconf,
                    )
            continue

        # Pattern E: School-suffix scorecard "<Name> (ma.|mi.), <dismissal>" (strictly occ >= 2)
        me = _PATTERN_E_SCHOOL_SUFFIX_RE.match(line)
        if me:
            clean_nm = clean_and_validate_ocr_name(me.group(1))
            if clean_nm:
                wconf = _surname_hocr_conf(
                    clean_nm,
                    line_words,
                    surname_span=_matched_surname_span(me, 1),
                    line_text=line,
                )
                _record(
                    clean_nm,
                    default_team_slug,
                    default_team_name,
                    default_country,
                    current_year,
                    "unknown",
                    club_verified=False,
                    word_conf=wconf,
                )
            continue

        # Pattern F: Index line "<Surname>, <A. B.>" (optional trailing page nums; strictly occ >= 2 + place/postal exclusion)
        mf = _PATTERN_F_INDEX_RE.match(line)
        if mf:
            raw_sur = mf.group(1).strip()
            init_code = re.sub(r"[^A-Z]", "", mf.group(2).upper())
            is_postal = (
                init_code in _PATTERN_F_GLOBAL_POSTAL_CODES
                or (default_country in ("United States", "Canada") and init_code in _PATTERN_F_NA_STATE_CODES)
                or (init_code in _PATTERN_F_CLUB_ABBR_CODES and not re.search(r"\d", line[mf.end(2) :]))
            )
            if not is_postal and raw_sur.lower() not in combined_places:
                reordered = f"{mf.group(2).strip()} {raw_sur}"
                clean_nm = clean_and_validate_ocr_name(reordered)
                if clean_nm:
                    wconf = _surname_hocr_conf(
                        clean_nm,
                        line_words,
                        surname_span=mf.span(1),
                        line_text=line,
                    )
                    _record(
                        clean_nm,
                        default_team_slug,
                        default_team_name,
                        default_country,
                        current_year,
                        "unknown",
                        club_verified=False,
                        word_conf=wconf,
                    )

    return list(by_key.values())


def _fetch_url_polite(
    url: str,
    cache: SnapshotCache,
    *,
    suffix: str,
    force: bool = False,
    timeout: int = 90,
    pace_seconds: float = IA_POLITE_DELAY_SECONDS,
    max_attempts: int = IA_MAX_ATTEMPTS,
) -> bytes:
    """Fetch archive.org URL with SHA-256 caching, polite delay, and exponential backoff on 429/5xx/timeouts."""
    if not force:
        cached = cache.get(url, suffix=suffix)
        if cached is not None:
            return cached

    last_err: Exception | None = None
    for attempt in range(max_attempts):
        wait = min(30.0, 2.0 * (2**attempt))
        try:
            try:
                import httpx  # type: ignore

                with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
                    resp = client.get(url)
                    if resp.status_code in {429, 500, 502, 503, 504} and attempt + 1 < max_attempts:
                        last_err = RuntimeError(f"IA HTTP {resp.status_code} for {url}")
                        time.sleep(wait)
                        continue
                    resp.raise_for_status()
                    payload = resp.content
            except ImportError:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                    payload = resp.read()
            cache.put(url, payload, suffix=suffix)
            if pace_seconds > 0:
                time.sleep(pace_seconds)
            return payload
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in {429, 500, 502, 503, 504} and attempt + 1 < max_attempts:
                time.sleep(wait)
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt + 1 < max_attempts:
                time.sleep(wait)
                continue
            raise
    if last_err is not None:
        raise last_err
    raise RuntimeError(f"Failed to fetch {url}")


def _fetch_volume_ocr_text(identifier: str, cache: SnapshotCache, force: bool = False) -> str | None:
    meta_url = ARCHIVE_META_URL.format(ident=identifier)
    raw_meta = _fetch_url_polite(meta_url, cache=cache, suffix=".json", force=force, timeout=30)
    meta = json.loads(raw_meta.decode("utf-8"))
    files = meta.get("files") or []
    djvu_txt = next(
        (str(f["name"]) for f in files if isinstance(f, dict) and str(f.get("name", "")).endswith("_djvu.txt")),
        None,
    )
    if not djvu_txt:
        return None
    dl_url = ARCHIVE_DOWNLOAD_URL.format(ident=identifier, filename=djvu_txt)
    raw_txt = _fetch_url_polite(dl_url, cache=cache, suffix=".txt", force=force, timeout=90)
    return raw_txt.decode("utf-8", errors="ignore")


def _fetch_volume_hocr_html(identifier: str, cache: SnapshotCache, force: bool = False) -> str | None:
    meta_url = ARCHIVE_META_URL.format(ident=identifier)
    raw_meta = _fetch_url_polite(meta_url, cache=cache, suffix=".json", force=force, timeout=30)
    meta = json.loads(raw_meta.decode("utf-8"))
    files = meta.get("files") or []
    hocr_name = next(
        (str(f["name"]) for f in files if isinstance(f, dict) and str(f.get("name", "")).endswith("_hocr.html")),
        None,
    )
    if not hocr_name:
        return None
    dl_url = ARCHIVE_DOWNLOAD_URL.format(ident=identifier, filename=hocr_name)
    raw_html = _fetch_url_polite(dl_url, cache=cache, suffix=".html", force=force, timeout=180)
    return raw_html.decode("utf-8", errors="ignore")


_TITLE_TOKENS_LOWER: frozenset[str] = frozenset(
    {"lord", "sir", "lady", "hon", "dr", "rev", "capt", "col", "maj", "gen", "lieut", "major", "captain", "colonel", "general", "lieutenant", "mr", "mrs", "miss", "master", "prince", "duke", "earl", "baron", "viscount", "count", "admiral", "commander", "bishop", "dean", "canon", "professor", "doctor", "reverend"}
)


def _initial_surname_key(norm_name: str) -> tuple[str, str] | None:
    toks = [t for t in norm_name.split() if t]
    while len(toks) > 2 and toks[0] in _TITLE_TOKENS_LOWER:
        toks.pop(0)
    if len(toks) < 2:
        return None
    return (toks[0][0], toks[-1])


def _ocr_skeleton(surname: str) -> str:
    """Collapse classic 19th-century serif OCR homoglyphs (rn->m, li->h, vv->w, ee->e, g->c, im->un, l->i; NO f->p)."""
    return (
        surname.replace("rn", "m")
        .replace("li", "h")
        .replace("vv", "w")
        .replace("ee", "e")
        .replace("g", "c")
        .replace("im", "un")
        .replace("l", "i")
    )


def _strip_leading_titles(norm_name: str) -> str:
    toks = [t for t in norm_name.split() if t]
    while len(toks) > 2 and toks[0] in _TITLE_TOKENS_LOWER:
        toks.pop(0)
    return " ".join(toks)


def run(
    cache: SnapshotCache,
    existing_norm_names: dict[str, list[int | None]] | None = None,
    volumes: Sequence[tuple[str, int, str, str]] | None = None,
    force: bool = False,
    *,
    use_hocr: bool = False,
    place_stopwords: frozenset[str] | None = None,
    existing_ia_players: Sequence[tuple[str, str, int | None]] | None = None,
) -> InternetArchivePdResult:
    """Download/cache pre-1929 Public Domain cricket OCR volumes and emit verified historical players & stints."""
    res = InternetArchivePdResult()
    known_norms = existing_norm_names or {}
    vol_list = list(volumes) if volumes is not None else list(PUBLIC_DOMAIN_VOLUMES)

    existing_ia_by_bucket: dict[tuple[str, str, tuple[str, ...]], list[tuple[str, int | None]]] = {}
    known_skel_country_years: dict[tuple[str, str, str], list[int]] = {}
    known_skel_gc_mi_years: dict[tuple[str, str, tuple[str, ...], str], list[int]] = {}
    for ex_norm, ex_ctry, ex_yr in existing_ia_players or ():
        stripped = _strip_leading_titles(ex_norm)
        eparts = _name_parts_for_fuzzy(stripped)
        if eparts is None:
            continue
        ef_init, _ef_tok, em_inits, esur = eparts
        if len(esur) >= 5:
            existing_ia_by_bucket.setdefault((ex_ctry, ef_init, em_inits), []).append((esur, ex_yr))
        if ex_yr is not None and len(esur) >= 4:
            skel = _ocr_skeleton(esur)
            known_skel_country_years.setdefault((ex_ctry, ef_init, skel), []).append(ex_yr)
            known_skel_gc_mi_years.setdefault(
                (ex_ctry, ef_init.replace("g", "c"), em_inits, skel), []
            ).append(ex_yr)

    # Build (first_initial, surname) -> dated years index to block duplicating existing full-name historical players
    # (e.g., preventing OCR "J. A. Lester" / "H. K. Foster" / "R. O. Schwarz" from duplicating "John Lester" / "Tip Foster")
    known_init_sur_years: dict[tuple[str, str], list[int]] = {}
    known_skel_years: dict[tuple[str, str], list[int]] = {}
    use_uncountried_skel = not existing_ia_players
    for knorm, kyrs in known_norms.items():
        ikey = _initial_surname_key(knorm)
        if ikey is None:
            continue
        dated = [y for y in kyrs if y is not None]
        if dated:
            known_init_sur_years.setdefault(ikey, []).extend(dated)
            if use_uncountried_skel and len(ikey[1]) >= 4:
                known_skel_years.setdefault((ikey[0], _ocr_skeleton(ikey[1])), []).extend(dated)

    merged_by_norm: dict[str, OcrExtractedPlayer] = {}
    for ident, default_yr, default_country, _title in vol_list:
        hocr_lines: list[tuple[str, list[tuple[str, int]]]] | None = None
        txt: str | None = None
        try:
            if use_hocr:
                hocr_html = _fetch_volume_hocr_html(ident, cache=cache, force=force)
                if hocr_html is not None:
                    hocr_lines = parse_hocr_lines(hocr_html)
                    txt = ""
                    if not hocr_lines:
                        logger.warning(
                            "hOCR HTML for %s yielded 0 ocr_line spans (len=%d); skipping djvu.txt fallback",
                            ident,
                            len(hocr_html),
                        )
                    else:
                        res.volumes_hocr += 1
                elif ident.endswith("goog"):
                    logger.info("Skipping no-hOCR _goog scan %s to avoid noisy OCR fallback", ident)
                    res.volumes_goog_skipped += 1
                    continue
            if hocr_lines is None:
                txt = _fetch_volume_ocr_text(ident, cache=cache, force=force)
                if txt:
                    res.volumes_djvu_fallback += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch IA volume %s: %s", ident, exc)
            res.volumes_failed += 1
            continue
        if hocr_lines is None and not txt:
            res.volumes_failed += 1
            continue
        res.volumes_processed += 1
        extracted = parse_ocr_text(
            txt or "",
            ident,
            default_yr,
            default_country,
            hocr_lines=hocr_lines,
            place_stopwords=place_stopwords,
        )
        res.raw_matches_parsed += len(extracted)
        for item in extracted:
            prev = merged_by_norm.get(item.normalized_name)
            if prev is None:
                merged_by_norm[item.normalized_name] = item
            else:
                prev.occurrences += item.occurrences
                prev.conf_sum += item.conf_sum
                prev.conf_count += item.conf_count
                if item.club_verified and not prev.club_verified:
                    prev.club_verified = True
                    prev.team_slug = item.team_slug
                    prev.team_name = item.team_name
                    prev.country = item.country
                if len(item.full_name) > len(prev.full_name):
                    prev.full_name = item.full_name
                if prev.role_hint == "unknown" and item.role_hint != "unknown":
                    prev.role_hint = item.role_hint
                elif {prev.role_hint, item.role_hint} == {"batter", "bowler"}:
                    prev.role_hint = "all_rounder"

    merged_by_norm = collapse_ocr_near_duplicates(merged_by_norm)
    merged_by_norm = collapse_dropped_middle_initials(merged_by_norm)
    res.unique_ocr_players = len(merged_by_norm)

    comp_metas: dict[tuple[str, str], CompetitionSeasonMeta] = {}

    for norm, item in sorted(merged_by_norm.items()):
        # Precision gate: unverified scorecard/index lines (Patterns B/D/E/F) must recur >= 2 times across
        # lines/volumes to eliminate single-occurrence OCR typos (verified club rows pass at >= 1).
        if not item.club_verified and item.occurrences < 2:
            continue

        season_yr = item.season_year if item.season_year != 1800 else 1799
        # Homonym safety 1: exact normalized name within era window (130y for English historical compilations, 60y otherwise)
        era_window = 130 if item.country == "England" else 60
        existing_yrs = known_norms.get(norm)
        if existing_yrs is not None:
            if any(ey is None or abs(ey - season_yr) < era_window for ey in existing_yrs):
                continue

        # Homonym safety 2: (first_initial, surname) collision with dated historical DB player within era window
        # plus country-scoped v2_nof OCR skeleton (len >= 4, NO f->p) when existing_ia_players is provided.
        ikey = _initial_surname_key(norm)
        if ikey is not None:
            dated_yrs = known_init_sur_years.get(ikey)
            if dated_yrs and any(abs(ey - season_yr) < era_window for ey in dated_yrs):
                continue
            if len(ikey[1]) >= 4:
                item_skel = _ocr_skeleton(ikey[1])
                if known_skel_country_years:
                    skel_yrs = known_skel_country_years.get((item.country, ikey[0], item_skel))
                else:
                    skel_yrs = known_skel_years.get((ikey[0], item_skel))
                if skel_yrs and any(abs(ey - season_yr) < 60 for ey in skel_yrs):
                    continue

        # Homonym safety 3: cross-DB same-country edit-distance-1 (len>=5, w<=25) and g->c initial exact-mi
        # skeleton (len>=4, w<=30) OCR typo guards against all pre-1929 dated players & aliases.
        # Kept asymmetric (conf < 65 OR unverified occ <= 2 OR occ == 1) so G. E. Gobb (62.0, occ=2) and
        # F. Solbee (61.0, occ=2) are caught while high-confidence club-verified pairs (e.g. C. C. Norris) survive.
        eparts = _name_parts_for_fuzzy(norm)
        if eparts is not None and (existing_ia_by_bucket or known_skel_gc_mi_years):
            low_conf_or_rare = (
                (item.conf_count > 0 and item.mean_x_wconf < 65)
                or (not item.club_verified and item.occurrences <= 2)
                or item.occurrences == 1
            )
            if low_conf_or_rare:
                if len(eparts[3]) >= 4 and known_skel_gc_mi_years:
                    gc_yrs = known_skel_gc_mi_years.get(
                        (item.country, eparts[0].replace("g", "c"), eparts[2], _ocr_skeleton(eparts[3]))
                    )
                    if gc_yrs and any(abs(ey - season_yr) <= 30 for ey in gc_yrs):
                        continue
                if len(eparts[3]) >= 5 and existing_ia_by_bucket:
                    ex_list = existing_ia_by_bucket.get((item.country, eparts[0], eparts[2]), ())
                    if any(
                        ex_sur != eparts[3]
                        and _edit_distance_lte_1(eparts[3], ex_sur)
                        and (ex_yr is None or abs(ex_yr - season_yr) <= 25)
                        for ex_sur, ex_yr in ex_list
                    ):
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
        season_label = str(season_yr)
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
                season_start_year=season_yr,
                coverage_status="roster_only",
                source_id="internet_archive_pd",
                source_url=item.source_url,
            )

        ext_id = f"ia-pd:{slugify(item.country)}:{slugify(item.full_name)}:{season_yr}"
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
                season_start_year=season_yr,
                format=c_fmt,  # type: ignore[arg-type]
                matches=0,
                source_id="internet_archive_pd",
                source_url=item.source_url,
            )
        )
        res.new_players_emitted += 1

    res.competition_seasons = list(comp_metas.values())
    return res
