"""Turn a free-text complaint into fields. Rules first; a local model may help, but only with words it can quote."""

import json
import re
import urllib.request

from .places import REFERENCE, plain
from .triage import CATEGORY_WORDS, guess_category

NAME = r"[A-ZÁÉÍÓÚÑ][\wáéíóúñ]*\.?"
STREET = re.compile(
    r"\b((?i:v[ií]a|avenida|ave?\.?|calle|c\.|carretera|corredor|trans[ií]stmica)\s+"
    rf"(?:\d+(?:\s?[A-Z]|[a-z])?\b|(?:de\s+(?:los\s+|las\s+|la\s+)?|del\s+)?{NAME}(?:\s+(?:de\s+)?{NAME}){{0,3}}))"
)
PROMPT = """Extrae de esta queja de un vecino de Panamá la calle, la referencia y la categoría.
Responde solo JSON: {{"calle": "...", "referencia": "...", "categoria": "hueco|inunda|alcantarilla|pintura|otro"}}.
Copia la calle y la referencia tal como aparecen en el texto. Si no aparecen, deja "".

Queja: {text}"""


def by_rules(text: str) -> dict:
    m = STREET.search(text)
    street = m.group(1).strip().rstrip(".") if m else ""
    after = re.split(r"[,.;:]", text[m.end() :] if m else text)[0]
    ref = REFERENCE.search(plain(after))
    return {"calle": street, "referencia": ref.group(0)[:80] if ref else "", "categoria": guess_category(text)}


def _quoted(value: str, text: str) -> bool:
    return not value or plain(value) in plain(text)


def by_model(text: str, model: str = "qwen2.5:7b", host: str = "http://localhost:11434") -> dict:
    """Model answer, keeping only fields it copied from the text. Anything else falls back to the rules."""
    rules = by_rules(text)
    body = json.dumps(
        {
            "model": model,
            "prompt": PROMPT.format(text=text),
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": 200},
        }
    ).encode()
    req = urllib.request.Request(f"{host}/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        reply = json.loads(r.read())
    try:
        raw = json.loads(reply["response"])
    except (KeyError, TypeError, ValueError):
        return rules
    if not isinstance(raw, dict):
        return rules
    out = dict(rules)
    for key in ("calle", "referencia"):
        value = str(raw.get(key) or "").strip()
        if value and _quoted(value, text):
            out[key] = value
    if raw.get("categoria") in CATEGORY_WORDS or raw.get("categoria") == "otro":
        out["categoria"] = raw["categoria"]
    return out
