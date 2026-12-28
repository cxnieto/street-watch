"""Which report is probably a repeat, and which street should be fixed first, each with its reasons."""

import math
import re
from dataclasses import dataclass, field
from datetime import date

from .photos import distance
from .places import meters, plain, same_street

SAME_STREET = 0.85
SAME_PHOTO = 10
NEAR_METERS = 80
CATEGORY_WEIGHT = {"hueco": 3.0, "inunda": 3.0, "alcantarilla": 2.5, "pintura": 1.0, "otro": 1.0}
DANGER = {
    "accidente": 3, "herido": 3, "moto": 2, "motos": 2, "profundo": 2, "escuela": 2, "colegio": 2, "ninos": 2,
    "hospital": 2, "de noche": 1, "sin luz": 1, "se cayo": 3, "llanta": 1, "rueda": 1, "abierta": 2, "tapa": 1,
}  # fmt: skip
CATEGORY_NAMES = {
    "hueco": "hueco",
    "inunda": "se inunda",
    "alcantarilla": "alcantarilla o tapa",
    "pintura": "pintura o señales",
    "otro": "otro problema",
}
SPELLED = {"ninos": "niños", "se cayo": "se cayó"}
CATEGORY_WORDS = {
    "hueco": ("hueco", "bache", "crater", "hundimiento", "pothole"),
    "inunda": ("inunda", "agua estancada", "se llena de agua", "charco", "flood"),
    "alcantarilla": ("alcantarilla", "tapa", "registro", "drenaje", "cuneta", "tragante"),
    "pintura": ("pintura", "rayas", "senalizacion", "paso peatonal", "cebra", "linea"),
}


@dataclass
class Report:
    id: int
    street: str
    category: str
    text: str = ""
    photo_hash: int | None = None
    gps: tuple[float, float] | None = None
    created: date = field(default_factory=date.today)
    confirmations: int = 0
    reopened: bool = False


def guess_category(text: str) -> str:
    t = plain(text)
    scores = {c: sum(t.count(w) for w in words) for c, words in CATEGORY_WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "otro"


def danger_words(text: str) -> list[str]:
    t = plain(text)
    return [w for w in DANGER if re.search(rf"\b{w}\b", t)]


def duplicates(new: Report, existing: list[Report]) -> list[tuple[Report, list[str]]]:
    """Open reports that are probably the same problem, best first, with the reasons."""
    found = []
    for old in existing:
        reasons, strong = [], False
        if new.photo_hash is not None and old.photo_hash is not None:
            d = distance(new.photo_hash, old.photo_hash)
            if d <= SAME_PHOTO:
                reasons.append(f"foto casi igual ({d} de 64 bits distintos)")
                strong = True
        if new.gps and old.gps:
            m = meters(new.gps, old.gps)
            if m <= NEAR_METERS:
                reasons.append(f"a {m:.0f} m")
        s = same_street(new.street, old.street)
        if s >= SAME_STREET:
            reasons.append(f"misma calle ({s:.0%})")
        same_place = any(r.startswith(("a ", "misma calle")) for r in reasons)
        if strong or (same_place and new.category == old.category):
            if new.category == old.category:
                reasons.append(f"mismo problema ({CATEGORY_NAMES.get(new.category, new.category)})")
            found.append((old, reasons))
    return sorted(found, key=lambda pair: -len(pair[1]))


def priority(r: Report, today: date | None = None) -> tuple[float, list[str]]:
    """Score with its parts, so the person who schedules repairs can see why."""
    today = today or date.today()
    days = (today - r.created).days
    neighbors = r.confirmations + 1
    parts = {
        f"tipo: {CATEGORY_NAMES.get(r.category, r.category)}": CATEGORY_WEIGHT.get(r.category, 1.0),
        f"{neighbors} vecinos lo reportan" if neighbors > 1 else "1 vecino lo reporta": 2 * math.log2(neighbors + 1)
        - 2,
        f"{days} días abierto" if days != 1 else "1 día abierto": min(days / 30, 3.0),
    }
    words = danger_words(r.text)
    if words:
        parts[f"peligro: {', '.join(SPELLED.get(w, w) for w in words)}"] = min(sum(DANGER[w] for w in words), 5)
    if r.reopened:
        parts["se marcó arreglado y volvió"] = 1.5
    score = round(sum(parts.values()), 2)
    reasons = [f"{k} (+{v:.1f})" for k, v in sorted(parts.items(), key=lambda kv: -kv[1]) if v > 0]
    return score, reasons
