"""Photo checks: is it usable, is it a copy of one we have, where was it taken, and a copy safe to publish."""

import io
from dataclasses import dataclass

import numpy as np
from PIL import ExifTags, Image, ImageOps

MIN_SIDE = 320
BLUR_LIMIT = 60.0
DARK, BRIGHT = 35, 225


@dataclass
class PhotoCheck:
    ok: bool
    problems: list[str]
    sharpness: float
    brightness: float
    hash: int
    gps: tuple[float, float] | None
    taken: str | None


def _gray(img: Image.Image, side: int = 512) -> np.ndarray:
    g = ImageOps.exif_transpose(img).convert("L")
    g.thumbnail((side, side))
    return np.asarray(g, dtype=np.float32)


def sharpness(gray: np.ndarray) -> float:
    """Variance of the Laplacian: low means blurry."""
    lap = -4 * gray[1:-1, 1:-1] + gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]
    return float(lap.var())


def dhash(img: Image.Image, size: int = 8) -> int:
    """64-bit difference hash. Survives resizing, recompression and small brightness changes."""
    g = ImageOps.exif_transpose(img).convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    a = np.asarray(g, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _ratio(v) -> float:
    return float(v[0]) / float(v[1]) if isinstance(v, tuple) else float(v)


def gps_and_date(img: Image.Image) -> tuple[tuple[float, float] | None, str | None]:
    exif = img.getexif()
    taken = exif.get(0x0132) or exif.get_ifd(ExifTags.IFD.Exif).get(0x9003)
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    if not gps or 2 not in gps or 4 not in gps:
        return None, taken

    def deg(v, ref):
        d = _ratio(v[0]) + _ratio(v[1]) / 60 + _ratio(v[2]) / 3600
        return -d if ref in ("S", "W") else d

    return (round(deg(gps[2], gps.get(1, "N")), 6), round(deg(gps[4], gps.get(3, "E")), 6)), taken


def check(data: bytes) -> PhotoCheck:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return PhotoCheck(False, ["El archivo no es una imagen que se pueda abrir"], 0, 0, 0, None, None)
    gray = _gray(img)
    sharp, light = sharpness(gray), float(gray.mean())
    problems = []
    if min(img.size) < MIN_SIDE:
        problems.append(f"La foto es muy pequeña ({img.size[0]}×{img.size[1]}). Usa al menos {MIN_SIDE} px de lado")
    if sharp < BLUR_LIMIT:
        problems.append("La foto está borrosa. Sostén el teléfono firme y toca la pantalla para enfocar")
    if light < DARK:
        problems.append("La foto está muy oscura. Tómala de día o con más luz")
    if light > BRIGHT:
        problems.append("La foto está quemada por la luz. Evita apuntar al sol")
    gps, taken = gps_and_date(img)
    return PhotoCheck(not problems, problems, round(sharp, 1), round(light, 1), dhash(img), gps, taken)


def public_copy(data: bytes, max_side: int = 1600) -> bytes:
    """Re-encode without EXIF, so the reporter's phone, exact position and time are not published."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()
