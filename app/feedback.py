"""Thumbs up/down on answers, kept in a small SQLite file so ratings survive restarts and feed the eval set."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .text import redact


class FeedbackLog:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS feedback(
                 id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, owner TEXT NOT NULL, rating TEXT NOT NULL,
                 question TEXT NOT NULL, answer TEXT NOT NULL, comment TEXT NOT NULL, grounded INTEGER NOT NULL,
                 confidence REAL NOT NULL, model TEXT NOT NULL)"""
        )

    def add(self, owner: str, rating: str, question: str, answer: str, comment: str, grounded: bool, confidence: float, model: str) -> int:
        # personal data is redacted before it is stored
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO feedback(ts,owner,rating,question,answer,comment,grounded,confidence,model) VALUES(?,?,?,?,?,?,?,?,?)",
                (time.time(), owner, rating, redact(question)[:1000], redact(answer)[:4000], redact(comment)[:1000], int(grounded), confidence, model),
            )
            return int(cur.lastrowid)

    def summary(self, owner: str, recent: int = 10) -> dict:
        with self._lock:
            up, down = (self._db.execute("SELECT COUNT(*) FROM feedback WHERE owner=? AND rating=?", (owner, r)).fetchone()[0] for r in ("up", "down"))
            rows = self._db.execute(
                "SELECT ts,question,comment,grounded,confidence FROM feedback WHERE owner=? AND rating='down' ORDER BY id DESC LIMIT ?", (owner, recent)
            ).fetchall()
        return {"up": up, "down": down, "satisfaction": round(up / (up + down), 3) if up + down else None,
                "recent_downvotes": [{"ts": r[0], "question": r[1], "comment": r[2], "grounded": bool(r[3]), "confidence": r[4]} for r in rows]}
