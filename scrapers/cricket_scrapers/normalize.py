"""Romanization, diacritic, and spacing normalizer for global cricket names."""

from __future__ import annotations

import re
import unicodedata

# Common South Asian, Arabic/Pashto, and transliteration variants normalized strictly for candidate indexing
_TOKEN_CANONICAL: dict[str, str] = {
    "mohammad": "muhammad",
    "mohammed": "muhammad",
    "mohamad": "muhammad",
    "mohamed": "muhammad",
    "muhammed": "muhammad",
    "md": "muhammad",
    "mohd": "muhammad",
    "sayed": "syed",
    "saiyed": "syed",
    "sayyid": "syed",
    "shaik": "shaikh",
    "sheikh": "shaikh",
    "shiekh": "shaikh",
    "abdul": "abdul",
    "abdal": "abdul",
    "usman": "usman",
    "osman": "usman",
    "yousuf": "yusuf",
    "yousaf": "yusuf",
    "siddiqui": "siddiqui",
    "siddiqi": "siddiqui",
    "chaudhary": "chaudhry",
    "choudhary": "chaudhry",
    "choudhury": "chaudhry",
}

_NOBILIARY_PARTICLES = {"de", "van", "der", "den", "du", "la", "le", "al", "ul", "ur", "bin"}
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_RE = re.compile(r"\s+")


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_name(raw_name: str) -> str:
    """
    Normalize personal names across South Asian, Arabic/Pashto, Caribbean, and Dutch/Afrikaans
    naming conventions while preserving particles like 'de Villiers' and 'van der Merwe'.
    """
    cleaned = strip_diacritics(raw_name).lower().replace("-", " ").replace("'", "").replace("’", "")
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    tokens = [tok for tok in _MULTISPACE_RE.split(cleaned.strip()) if tok]
    normalized_tokens: list[str] = []
    for tok in tokens:
        if tok in _NOBILIARY_PARTICLES:
            normalized_tokens.append(tok)
        else:
            normalized_tokens.append(_TOKEN_CANONICAL.get(tok, tok))
    return " ".join(normalized_tokens)


def slugify(text: str) -> str:
    cleaned = strip_diacritics(text).lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return cleaned or "unknown"


def is_valid_cricsheet_hex(identifier: str | None) -> bool:
    if not identifier:
        return False
    return bool(re.fullmatch(r"[0-9a-f]{8}", identifier.strip().lower()))
