"""Language detection for Tamil / English / mixed (Tanglish) questions."""
from __future__ import annotations

import re

TAMIL_RE = re.compile(r"[஀-௿]")
LATIN_RE = re.compile(r"[A-Za-z]")
_TA_DIGITS = str.maketrans("௦௧௨௩௪௫௬௭௮௯", "0123456789")

# Tamil written in Latin script ("Tanglish") markers
TANGLISH = {
    "enna", "ennaachu", "evlo", "evvalavu", "evvalavo", "epo", "eppo", "eppadi", "yaaru", "yaar", "yaarukku", "irukku",
    "iruku", "irukka", "irundhuchu", "pannu", "panni", "pannina", "pannunga", "kudu", "kaattu", "kaatu", "sollu",
    "solunga", "ethana", "ethanai", "romba", "ippo", "inga", "anga", "adhu", "idhu", "athu", "ithu", "vandhu", "pesina",
    "pesunanga", "paisa", "panam", "kanakku", "varudhu", "pochu", "pona", "ooru", "sethu", "thaan", "dhaan", "la", "ku",
    "oda", "kita", "mela", "mudhal", "kadaisi", "nerathula", "raathiri", "iravu", "number-ku", "madhiri", "illa", "ila",
    "illai", "irukkum", "irukkaa", "ah", "nu", "pathi", "pathina", "vechu", "seiyunga", "anuppina", "anupunanga",
}
_TANGLISH_STRONG = {w for w in TANGLISH if len(w) > 2 and w not in {"ooru", "inga", "anga", "thaan"}}


def to_ascii_digits(text: str) -> str:
    """Tamil numerals to ASCII digits."""
    return text.translate(_TA_DIGITS)


def tamil_ratio(text: str) -> float:
    """Share of Tamil letters among all Tamil + Latin letters."""
    ta = len(TAMIL_RE.findall(text))
    la = len(LATIN_RE.findall(text))
    return ta / (ta + la) if (ta + la) else 0.0


def detect_lang(text: str) -> str:
    """Return 'ta', 'en' or 'mixed'.

    Tamil Unicode block U+0B80-U+0BFF ratio decides first: >= 0.75 is Tamil, anything with Tamil letters below that
    is mixed. Pure Latin text is mixed when it contains Tanglish words, else English.
    """
    r = tamil_ratio(text)
    if r >= 0.75:
        return "ta"
    if r > 0.0:
        return "mixed"
    words = re.findall(r"[a-z\-]+", text.lower())
    hits = sum(1 for w in words if w in _TANGLISH_STRONG)
    if hits >= 1 and not re.fullmatch(r"[^a-z]*", text.lower()):
        # a single strong Tanglish token inside an otherwise English sentence still counts as mixed
        return "mixed"
    return "en"


def answer_lang(text: str) -> str:
    """Language the answer is written in: Tamil only when the question has Tamil script, else English."""
    return "ta" if tamil_ratio(text) >= 0.25 else "en"
