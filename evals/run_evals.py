"""Benchmarks with generated data: photo checks, repeated photos, repeated reports and field extraction."""

import io
import json
import random
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from street_watch.extract import by_rules  # noqa: E402
from street_watch.photos import check, dhash, distance  # noqa: E402
from street_watch.places import plain, street_key  # noqa: E402
from street_watch.triage import SAME_PHOTO, Report, duplicates  # noqa: E402

STREETS = [
    "Vía España", "Vía Israel", "Vía Brasil", "Vía Argentina", "Vía Porras", "Vía Transístmica",
    "Vía Ricardo J. Alfaro", "Vía Fernández de Córdoba", "Vía Simón Bolívar", "Vía Cincuentenario",
    "Avenida Balboa", "Avenida Perú", "Avenida Cuba", "Avenida Justo Arosemena", "Avenida Federico Boyd",
    "Avenida Samuel Lewis", "Avenida Ricardo Arango", "Avenida Domingo Díaz", "Avenida de los Mártires",
    "Calle 50", "Calle 53", "Calle 74", "Calle 1", "Calle 12", "Calle Uruguay", "Calle Elvira Méndez",
]  # fmt: skip
CATEGORIES = ["hueco", "inunda", "alcantarilla", "pintura"]
PROBLEM = {
    "hueco": "un hueco enorme", "inunda": "se inunda cuando llueve", "alcantarilla": "una alcantarilla sin tapa",
    "pintura": "no se ve la pintura del paso peatonal",
}  # fmt: skip
REFS = ["frente al supermercado", "cerca de la parada", "al lado de la farmacia", "a la altura del banco", ""]


def scene(seed: int, size=(1024, 768)) -> Image.Image:
    """A made-up street photo: asphalt grain, a lane line, a dark patch and a strip of sky."""
    r = np.random.default_rng(seed)
    w, h = size
    img = r.normal(95, 18, (h // 8, w // 8)).clip(0, 255)
    img = np.kron(img, np.ones((8, 8))) + r.normal(0, 10, (h, w))
    yy, xx = np.mgrid[:h, :w]
    img[: int(h * r.uniform(0.15, 0.4))] = r.uniform(160, 220)
    lane = int(w * r.uniform(0.2, 0.8))
    img[(abs(xx - lane - (yy - h) * r.uniform(-0.4, 0.4)) < 10) & (yy > h * 0.4)] = 230
    cx, cy, rx, ry = r.uniform(0.2, 0.8) * w, r.uniform(0.55, 0.85) * h, r.uniform(60, 200), r.uniform(30, 90)
    img[((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 < 1] *= 0.35
    rgb = np.stack([img, img * 0.98, img * 0.95], -1).clip(0, 255).astype(np.uint8)
    return Image.fromarray(rgb)


def jpeg(img: Image.Image, q: int = 85) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=q)
    return out.getvalue()


def reupload(img: Image.Image, r: random.Random, crop: float = 0.0) -> Image.Image:
    """The same photo sent again through a chat app: resized, recompressed, light changed, maybe cropped."""
    w, h = img.size
    img = img.crop((int(w * crop), int(h * crop), int(w * (1 - crop)), int(h * (1 - crop))))
    side = r.choice([640, 800, 1280])
    img = img.resize((side, round(side * img.height / img.width)))
    img = ImageEnhance.Brightness(img).enhance(r.uniform(0.85, 1.15))
    return Image.open(io.BytesIO(jpeg(img, r.choice([60, 75, 90]))))


def other_angle(img: Image.Image, r: random.Random) -> Image.Image:
    """A second photo of the same spot from a step to the side: a 30% shift."""
    w, h = img.size
    dx = int(w * 0.3)
    return img.crop((dx, 0, w, h)).resize((w, h))


def photo_eval(n: int = 80) -> dict:
    r = random.Random(1)
    scenes = [scene(i) for i in range(n)]
    hashes = [dhash(s) for s in scenes]
    same = [distance(h, dhash(reupload(s, r))) <= SAME_PHOTO for s, h in zip(scenes, hashes, strict=True)]
    cropped = [
        distance(h, dhash(reupload(s, r, r.uniform(0.03, 0.05)))) <= SAME_PHOTO
        for s, h in zip(scenes, hashes, strict=True)
    ]
    angle = [distance(h, dhash(other_angle(s, r))) <= SAME_PHOTO for s, h in zip(scenes, hashes, strict=True)]
    false = sum(distance(a, b) <= SAME_PHOTO for a, b in combinations(hashes, 2))
    bad = {
        "blurry": lambda im: im.filter(ImageFilter.GaussianBlur(r.uniform(3, 6))),
        "dark": lambda im: ImageEnhance.Brightness(im).enhance(0.25),
        "burnt": lambda im: ImageEnhance.Brightness(im).enhance(3.0),
        "tiny": lambda im: im.resize((240, 180)),
    }
    rejected = {k: sum(not check(jpeg(f(s))).ok for s in scenes[:40]) for k, f in bad.items()}
    accepted = sum(check(jpeg(s)).ok for s in scenes[:40])
    return {
        "reuploads_matched": f"{sum(same)}/{n}",
        "cropped_reuploads_matched": f"{sum(cropped)}/{n}",
        "other_angle_matched": f"{sum(angle)}/{n}",
        "different_photos_wrongly_matched": f"{false}/{n * (n - 1) // 2}",
        "good_photos_accepted": f"{accepted}/40",
        "bad_photos_rejected": {k: f"{v}/40" for k, v in rejected.items()},
    }


def typo(s: str, r: random.Random) -> str:
    i = r.randrange(1, len(s) - 1)
    return s[:i] + s[i + 1] + s[i] + s[i + 2 :] if s[i].isalpha() and s[i + 1].isalpha() else s


def variant(street: str, r: random.Random) -> str:
    v = street
    if r.random() < 0.4:
        v = plain(v)
    if r.random() < 0.3:
        v = v.replace("Avenida", r.choice(["Ave.", "Av."])).replace("avenida", "av").replace("Calle", "C.")
    if r.random() < 0.3:
        v = v.replace("Vía", "Avenida") if "Vía" in v and r.random() < 0.3 else typo(v, r)
    ref = r.choice(REFS)
    return f"{v} {ref}".strip()


def report_eval(n: int = 300) -> dict:
    r = random.Random(2)
    truth = [(r.choice(STREETS), r.choice(CATEGORIES)) for _ in range(n)]
    reports = [Report(i, variant(s, r), c) for i, (s, c) in enumerate(truth)]
    tp = fp = fn = 0
    wrong = []
    for i, j in combinations(range(n), 2):
        same = truth[i] == truth[j]
        said = bool(duplicates(reports[i], [reports[j]]))
        tp += same and said
        fp += said and not same
        fn += same and not said
        if said != same and len(wrong) < 8:
            wrong.append([reports[i].street, reports[j].street, "missed" if same else "false"])
    return {
        "pairs": n * (n - 1) // 2,
        "true_repeats": tp + fn,
        "precision": round(tp / max(tp + fp, 1), 3),
        "recall": round(tp / max(tp + fn, 1), 3),
        "examples": wrong,
    }


def extract_eval(n: int = 120) -> dict:
    r = random.Random(3)
    street_ok = cat_ok = lower_total = lower_ok = 0
    for _ in range(n):
        s, c = r.choice(STREETS), r.choice(CATEGORIES)
        written = s.lower() if r.random() < 0.3 else s
        text = r.choice([f"En la {written} hay {PROBLEM[c]}", f"Hay {PROBLEM[c]} en {written}, {r.choice(REFS)}",
                         f"{written}: {PROBLEM[c]} desde hace meses"])  # fmt: skip
        got = by_rules(text)
        ok = street_key(got["calle"]) == street_key(s)
        street_ok += ok
        cat_ok += got["categoria"] == c
        if written != s:
            lower_total += 1
            lower_ok += ok
    return {
        "texts": n,
        "street_found": f"{street_ok}/{n}",
        "street_found_when_written_in_lowercase": f"{lower_ok}/{lower_total}",
        "category_right": f"{cat_ok}/{n}",
    }


if __name__ == "__main__":
    result = {"photos": photo_eval(), "reports": report_eval(), "extraction": extract_eval()}
    print(json.dumps(result, ensure_ascii=False, indent=1))
    (Path(__file__).parent / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
