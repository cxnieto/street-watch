import io
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).parents[1] / "evals"))

from run_evals import jpeg, reupload, scene  # noqa: E402

from street_watch.app import create_app  # noqa: E402
from street_watch.extract import _quoted, by_rules  # noqa: E402
from street_watch.photos import check, dhash, distance, gps_and_date, public_copy  # noqa: E402
from street_watch.places import same_street, street_key  # noqa: E402
from street_watch.store import Store  # noqa: E402
from street_watch.triage import Report, duplicates, priority  # noqa: E402


def with_gps(img: Image.Image) -> bytes:
    exif = Image.Exif()
    gps = exif.get_ifd(0x8825)
    gps.update({1: "N", 2: (8.0, 59.0, 30.0), 3: "W", 4: (79.0, 31.0, 12.0)})
    exif[0x0132] = "2026:12:20 08:15:00"
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif)
    return out.getvalue()


def test_street_keys():
    assert street_key("Ave. España, frente al Rey") == street_key("avenida espana")
    assert same_street("Vía España", "Avenida España") >= 0.85
    assert same_street("Calle 50", "Calle 53") == 0.0
    assert same_street("Vía Brasil", "Vía Israel") < 0.85


def test_photo_checks():
    good = scene(1)
    assert check(jpeg(good)).ok
    blurry = check(jpeg(good.filter(ImageFilter.GaussianBlur(5))))
    assert not blurry.ok and "borrosa" in blurry.problems[0]
    assert not check(b"not an image").ok


def test_reupload_keeps_hash_and_others_do_not():
    import random

    a, b = scene(1), scene(2)
    assert distance(dhash(a), dhash(reupload(a, random.Random(0)))) <= 10
    assert distance(dhash(a), dhash(b)) > 10


def test_gps_is_read_then_removed():
    data = with_gps(scene(3))
    gps, taken = gps_and_date(Image.open(io.BytesIO(data)))
    assert gps == pytest.approx((8.991667, -79.52), abs=1e-5) and taken.startswith("2026:12:20")
    cleaned = Image.open(io.BytesIO(public_copy(data)))
    assert gps_and_date(cleaned) == (None, None)


def test_duplicates_and_priority():
    old = Report(1, "Vía España frente al Rey", "hueco", created=date.today() - timedelta(days=45), confirmations=3)
    new = Report(2, "via espana cerca de la parada", "hueco")
    assert duplicates(new, [old])
    assert not duplicates(Report(3, "Vía España", "pintura"), [old])
    score, reasons = priority(Report(4, "Calle 50", "hueco", "ya se cayó una moto, está profundo"))
    assert score > priority(Report(5, "Calle 50", "pintura"))[0]
    assert any("peligro" in r for r in reasons)


def test_rules_and_quote_check():
    got = by_rules("Hay un hueco enorme en la Vía España frente al Rey, ya se cayó una moto")
    assert got == {"calle": "Vía España", "referencia": "frente al rey", "categoria": "hueco"}
    assert _quoted("via espana", "Hueco en la Vía España") and not _quoted("Vía Israel", "Hueco en la Vía España")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STREET_WATCH_DATA", str(tmp_path))
    return TestClient(create_app(Store(tmp_path / "r.db"), admin_token="secret", llm=""))


def post(client, text, img, **extra):
    return client.post(
        "/api/reports", data={"text": text, **extra}, files={"photo": ("p.jpg", jpeg(img), "image/jpeg")}
    )


def test_api_flow(client):
    assert client.get("/").status_code == 200
    r = post(client, "Hueco profundo en la Vía España frente al Rey, ya se cayó una moto", scene(1))
    assert r.status_code == 201, r.text
    blurry = post(client, "Hueco en Calle 50", scene(2).filter(ImageFilter.GaussianBlur(6)))
    assert blurry.status_code == 422 and blurry.json()["detail"]["problems"]
    dup = post(client, "hueco grande", scene(9), street="Avenida España")
    assert dup.status_code == 409 and dup.json()["detail"]["candidates"][0]["id"] == 1
    assert client.post("/api/reports/1/confirm", data={"text": "sigue igual"}).status_code == 200
    assert post(client, "otro hueco", scene(9), street="Avenida España", force="true").status_code == 201
    assert post(client, "Se inunda la Calle 50", scene(5)).status_code == 201
    queue = client.get("/api/queue").json()
    assert queue[0]["id"] == 1 and queue[0]["reports"] == 2
    photo = client.get(f"/photos/{queue[0]['photo']}")
    assert photo.status_code == 200 and Image.open(io.BytesIO(photo.content)).getexif() == {}


def test_only_maintenance_can_close(client):
    post(client, "Hueco en la Calle 50", scene(1))
    assert client.patch("/api/reports/1", json={"status": "fixed"}).status_code == 401
    h = {"Authorization": "Bearer secret"}
    assert client.patch("/api/reports/1", json={"status": "fixed"}, headers=h).status_code == 200
    assert client.get("/api/queue").json() == []
    assert client.patch("/api/reports/1", json={"status": "open"}, headers=h).status_code == 200
    assert any("volvió" in r for r in client.get("/api/queue").json()[0]["reasons"])


def test_missing_street_and_photo(client):
    assert post(client, "hay un hueco", scene(1)).status_code == 422
    assert client.post("/api/reports", data={"text": "Hueco en la Calle 50"}).status_code == 422


@pytest.mark.parametrize(
    ("text", "street"),
    [
        ("Hueco en Calle 50 y se llena de agua", "Calle 50"),
        ("Hueco en Calle 50 B", "Calle 50 B"),
        ("Se inunda la Avenida de los Mártires cada tarde", "Avenida de los Mártires"),
        ("Hueco en la Vía Ricardo J. Alfaro frente al banco", "Vía Ricardo J. Alfaro"),
        ("La calle está rota", ""),
    ],
)
def test_streets_with_numbers_initials_and_articles(text, street):
    assert by_rules(text)["calle"] == street


@pytest.mark.parametrize("reply", [b"not json", b"[]", b'{"error": "x"}', b'{"response": "{\\"calle\\": \\"V"}'])
def test_a_broken_model_reply_falls_back_to_the_rules(tmp_path, monkeypatch, reply):
    monkeypatch.setenv("STREET_WATCH_DATA", str(tmp_path))
    monkeypatch.setattr("street_watch.extract.urllib.request.urlopen", lambda *a, **k: io.BytesIO(reply))
    with_model = TestClient(create_app(Store(tmp_path / "r.db"), llm="any"))
    r = post(with_model, "Hueco en la Vía España", scene(1))
    assert r.status_code == 201 and r.json()["calle"] == "Vía España"


def test_a_slow_model_does_not_stop_the_other_visitors(tmp_path, monkeypatch):
    import threading

    started, release = threading.Event(), threading.Event()

    def slow(text, model):
        started.set()
        release.wait(10)
        return by_rules(text)

    monkeypatch.setenv("STREET_WATCH_DATA", str(tmp_path))
    monkeypatch.setattr("street_watch.app.by_model", slow)
    with TestClient(create_app(Store(tmp_path / "r.db"), llm="any")) as visitors:
        waiting = threading.Thread(target=post, args=(visitors, "Hueco en la Vía España", scene(1)))
        waiting.start()
        assert started.wait(5)
        answered = threading.Event()
        threading.Thread(target=lambda: visitors.get("/api/queue") and answered.set(), daemon=True).start()
        seen = answered.wait(3)
        release.set()
        waiting.join()
    assert seen


def test_a_photo_for_a_report_that_does_not_exist_is_not_kept(client, tmp_path):
    files = {"photo": ("p.jpg", jpeg(scene(1)), "image/jpeg")}
    assert client.post("/api/reports/99/confirm", files=files).status_code == 404
    assert not list((tmp_path / "photos").iterdir())
