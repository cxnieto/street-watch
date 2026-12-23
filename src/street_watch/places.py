"""Street names the way people write them: 'Vía España', 'via espana', 'Ave. España frente al Rey'."""

import difflib
import math
import re
import unicodedata

ABBREVIATIONS = {
    "av": "avenida", "ave": "avenida", "avda": "avenida", "c": "calle", "cl": "calle", "cll": "calle",
    "urb": "urbanizacion", "res": "residencial", "carr": "carretera", "corr": "corredor", "trans": "transistmica",
}  # fmt: skip
NOISE = {"de", "del", "la", "el", "los", "las"}
REFERENCE = re.compile(r"\b(frente|cerca|al lado|diagonal|detras|despues|antes|entrando|saliendo|a la altura)\b.*")


def plain(text: str) -> str:
    t = unicodedata.normalize("NFD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9ñ ]+", " ", t).split())


def street_key(text: str) -> str:
    """'Ave. España, frente al Rey' -> 'avenida espana'. The reference after 'frente', 'cerca'... is dropped."""
    t = REFERENCE.sub("", plain(text))
    words = [ABBREVIATIONS.get(w, w) for w in t.split()]
    return " ".join(w for w in words if w not in NOISE)


def same_street(a: str, b: str) -> float:
    """0..1. Exact key, then 'via' and 'avenida' treated alike, then spelling similarity."""
    ka, kb = street_key(a), street_key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    core = [re.sub(r"\b(via|avenida|calle|carretera)\b", "", k).split() for k in (ka, kb)]
    if core[0] and core[0] == core[1]:
        nums = [re.findall(r"\d+", k) for k in (ka, kb)]
        return 0.9 if nums[0] == nums[1] else 0.0
    if re.findall(r"\d+", ka) != re.findall(r"\d+", kb):
        return 0.0
    return round(difflib.SequenceMatcher(None, ka, kb).ratio(), 3)


def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))
