import json
import os
import sqlite3
from datetime import date
from pathlib import Path

from .triage import Report

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    street TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    photo TEXT,
    photo_hash TEXT,
    gps TEXT,
    created TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'fixed')),
    confirmations INTEGER NOT NULL DEFAULT 0,
    reopened INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS confirmations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    text TEXT NOT NULL DEFAULT '',
    photo TEXT,
    created TEXT NOT NULL
);
"""


def data_dir() -> Path:
    d = Path(os.environ.get("STREET_WATCH_DATA", Path.home() / ".street-watch"))
    (d / "photos").mkdir(parents=True, exist_ok=True)
    return d


class Store:
    def __init__(self, path: Path | None = None):
        self.db = sqlite3.connect(path or data_dir() / "reports.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def add(self, street, reference, category, text, photo, photo_hash, gps, created=None) -> int:
        cur = self.db.execute(
            "INSERT INTO reports (street, reference, category, text, photo, photo_hash, gps, created)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (street, reference, category, text, photo, None if photo_hash is None else f"{photo_hash:016x}",
             json.dumps(gps) if gps else None, (created or date.today()).isoformat()),
        )  # fmt: skip
        self.db.commit()
        return cur.lastrowid

    def confirm(self, report_id: int, text: str, photo: str | None) -> bool:
        if not self.get(report_id):
            return False
        self.db.execute(
            "INSERT INTO confirmations (report_id, text, photo, created) VALUES (?, ?, ?, ?)",
            (report_id, text, photo, date.today().isoformat()),
        )
        self.db.execute(
            "UPDATE reports SET confirmations = confirmations + 1, text = text || ' ' || ? WHERE id = ?",
            (text, report_id),
        )
        self.db.commit()
        return True

    def set_status(self, report_id: int, status: str) -> bool:
        row = self.get(report_id)
        if not row:
            return False
        reopened = row["reopened"] or (row["status"] == "fixed" and status == "open")
        self.db.execute("UPDATE reports SET status = ?, reopened = ? WHERE id = ?", (status, int(reopened), report_id))
        self.db.commit()
        return True

    def get(self, report_id: int):
        return self.db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()

    def open_reports(self) -> list[Report]:
        rows = self.db.execute("SELECT * FROM reports WHERE status = 'open'").fetchall()
        return [self.as_report(r) for r in rows]

    @staticmethod
    def as_report(r) -> Report:
        return Report(
            id=r["id"],
            street=r["street"],
            category=r["category"],
            text=r["text"],
            photo_hash=int(r["photo_hash"], 16) if r["photo_hash"] else None,
            gps=tuple(json.loads(r["gps"])) if r["gps"] else None,
            created=date.fromisoformat(r["created"]),
            confirmations=r["confirmations"],
            reopened=bool(r["reopened"]),
        )
