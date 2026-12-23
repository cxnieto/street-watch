"""Field extraction with a real local model, on the same generated complaints as the rules."""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from run_evals import CATEGORIES, PROBLEM, REFS, STREETS  # noqa: E402

from street_watch.extract import by_model, by_rules  # noqa: E402
from street_watch.places import street_key  # noqa: E402

model = sys.argv[1] if len(sys.argv) > 1 else "qwen2.5:7b"
r = random.Random(3)
rows = {"rules": [0, 0, 0], "model": [0, 0, 0]}
lower = 0
for _ in range(120):
    s, c = r.choice(STREETS), r.choice(CATEGORIES)
    written = s.lower() if r.random() < 0.3 else s
    text = r.choice(
        [f"En la {written} hay {PROBLEM[c]}", f"Hay {PROBLEM[c]} en {written}, {r.choice(REFS)}",
         f"{written}: {PROBLEM[c]} desde hace meses"]
    )  # fmt: skip
    lower += written != s
    for name, fn in (("rules", by_rules), ("model", lambda t: by_model(t, model))):
        got = fn(text)
        ok = street_key(got["calle"]) == street_key(s)
        rows[name][0] += ok
        rows[name][1] += ok and written != s
        rows[name][2] += got["categoria"] == c
result = {
    "model": model,
    "texts": 120,
    "lowercase_texts": lower,
    **{f"{k}_street": v[0] for k, v in rows.items()},
    **{f"{k}_street_lowercase": v[1] for k, v in rows.items()},
    **{f"{k}_category": v[2] for k, v in rows.items()},
}
print("RESULT " + json.dumps(result, ensure_ascii=False))
