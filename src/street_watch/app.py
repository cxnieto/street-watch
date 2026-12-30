import os
import secrets
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from .extract import by_model, by_rules
from .photos import check, public_copy
from .store import Store, data_dir
from .triage import CATEGORY_NAMES, CATEGORY_WEIGHT, Report, duplicates, priority

MAX_BYTES = 12 * 1024 * 1024
PAGE = Path(__file__).with_name("page.html")


class Status(BaseModel):
    status: str


def create_app(store: Store | None = None, admin_token: str | None = None, llm: str | None = None) -> FastAPI:
    app = FastAPI(title="street-watch")
    db = store or Store()
    token = admin_token or os.environ.get("STREET_WATCH_ADMIN_TOKEN")
    model = llm if llm is not None else os.environ.get("STREET_WATCH_LLM")
    photos = data_dir() / "photos"

    async def read_photo(photo: UploadFile | None):
        if not photo or not photo.filename:
            return None, None
        data = await photo.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "La foto pesa más de 12 MB")
        result = await run_in_threadpool(check, data)
        if not result.ok:
            raise HTTPException(422, {"message": "La foto no sirve todavía", "problems": result.problems})
        name = f"{uuid.uuid4().hex}.jpg"
        (photos / name).write_bytes(await run_in_threadpool(public_copy, data))
        return name, result

    def fields(text: str, street: str, category: str) -> dict:
        found = by_rules(text)
        if model and not (street and category):
            try:
                found = by_model(text, model)
            except (OSError, ValueError):
                pass
        return {
            "calle": street.strip() or found["calle"],
            "referencia": found["referencia"],
            "categoria": category if category in CATEGORY_WEIGHT else found["categoria"],
        }

    @app.get("/", response_class=HTMLResponse)
    def page():
        return PAGE.read_text(encoding="utf-8")

    @app.post("/api/reports", status_code=201)
    async def create(
        text: Annotated[str, Form()] = "",
        street: Annotated[str, Form()] = "",
        category: Annotated[str, Form()] = "",
        force: Annotated[bool, Form()] = False,
        photo: Annotated[UploadFile | None, File()] = None,
    ):
        f = await run_in_threadpool(fields, text, street, category)
        if not f["calle"]:
            raise HTTPException(422, {"message": "Escribe la calle. No la encontré en tu mensaje.", "problems": []})
        name, result = await read_photo(photo)
        if not name:
            raise HTTPException(422, {"message": "La foto es obligatoria", "problems": []})
        candidate = Report(0, f["calle"], f["categoria"], text, result.hash, result.gps)
        dups = duplicates(candidate, db.open_reports())
        if dups and not force:
            (photos / name).unlink(missing_ok=True)
            raise HTTPException(
                409,
                {
                    "message": "Parece que ya está reportado. Súmate al reporte existente o confirma que es otro.",
                    "candidates": [{"id": r.id, "street": r.street, "reasons": why} for r, why in dups[:3]],
                },
            )
        new_id = db.add(f["calle"], f["referencia"], f["categoria"], text, name, result.hash, result.gps)
        return {"id": new_id, **f, "tipo": CATEGORY_NAMES[f["categoria"]], "gps": result.gps}

    @app.post("/api/reports/{report_id}/confirm")
    async def confirm(
        report_id: int, text: Annotated[str, Form()] = "", photo: Annotated[UploadFile | None, File()] = None
    ):
        if not db.get(report_id):
            raise HTTPException(404, "Reporte no encontrado")
        name, _ = await read_photo(photo)
        db.confirm(report_id, text, name)
        return {"ok": True}

    @app.get("/api/queue")
    def queue():
        rows = []
        for r in db.open_reports():
            score, reasons = priority(r)
            row = db.get(r.id)
            rows.append(
                {"id": r.id, "street": r.street, "reference": row["reference"], "category": r.category,
                 "photo": row["photo"], "score": score, "reasons": reasons, "reports": r.confirmations + 1}
            )  # fmt: skip
        return sorted(rows, key=lambda x: -x["score"])

    @app.patch("/api/reports/{report_id}")
    def set_status(report_id: int, body: Status, authorization: Annotated[str, Header()] = ""):
        if not token or not secrets.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(401, "Solo el equipo de mantenimiento puede cambiar el estado")
        if body.status not in ("open", "fixed"):
            raise HTTPException(422, "Estado no válido")
        if not db.set_status(report_id, body.status):
            raise HTTPException(404, "Reporte no encontrado")
        return {"ok": True}

    @app.get("/photos/{name}")
    def photo(name: str):
        path = photos / Path(name).name
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg")

    return app


def main() -> None:
    import argparse

    import uvicorn

    p = argparse.ArgumentParser(prog="street-watch")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    uvicorn.run(create_app(), host=a.host, port=a.port)
