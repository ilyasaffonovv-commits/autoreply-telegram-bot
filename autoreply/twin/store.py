from __future__ import annotations

"""Persistence for the Digital Twin layer.

Uses its own SQLite connection and its own `twin_*` tables. It can point at the
same file as the main bot DB (additive tables, no schema conflict) or a separate
file for tests. The working bot's `Store` is never touched.
"""

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .contact_profile import ContactProfile
from .modes import DEFAULT_MODE, normalize_mode
from .evaluation import owner_similarity_score, aggregate_similarity

SCHEMA = """
CREATE TABLE IF NOT EXISTS twin_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS twin_modes (
    contact_key TEXT PRIMARY KEY,
    tg_id INTEGER,
    mode TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS twin_profiles (
    contact_key TEXT PRIMARY KEY,
    tg_id INTEGER,
    title TEXT,
    profile_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS twin_facts (
    key TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    value TEXT,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS twin_shadow (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_key TEXT,
    incoming TEXT NOT NULL,
    prediction TEXT NOT NULL,
    prediction_msgs TEXT,
    pred_action TEXT DEFAULT 'REPLY',
    real_reply TEXT,
    real_msgs TEXT,
    real_action TEXT,
    scores TEXT,
    verdict TEXT,
    intent TEXT,
    created_at REAL NOT NULL,
    resolved_at REAL
);
CREATE INDEX IF NOT EXISTS idx_twin_shadow_created ON twin_shadow(created_at);

CREATE TABLE IF NOT EXISTS twin_conv_state (
    chat_id INTEGER PRIMARY KEY,
    contact_key TEXT,
    state_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS twin_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    contact_key TEXT,
    incoming TEXT,
    plan_json TEXT NOT NULL,
    mode TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_twin_drafts_created ON twin_drafts(created_at);
"""


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


class TwinStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=30.0)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA busy_timeout=8000")
            self.conn.executescript(SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(twin_shadow)")}
        if "intent" not in cols:
            self.conn.execute("ALTER TABLE twin_shadow ADD COLUMN intent TEXT")

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # ---- global pause (kill switch) ---------------------------------
    def global_pause(self) -> bool:
        with self._lock:
            row = self.conn.execute("SELECT value FROM twin_settings WHERE key='global_pause'").fetchone()
        return bool(row) and str(row["value"]).strip().lower() in {"1", "true", "on", "yes"}

    def set_global_pause(self, value: bool) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO twin_settings(key,value) VALUES('global_pause',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("1" if value else "0",),
            )

    # ---- per-contact mode -----------------------------------------
    def get_mode(self, contact_key: str, tg_id: int | None = None) -> str:
        keys = [k for k in (f"id:{tg_id}" if tg_id else None, _norm(contact_key)) if k]
        with self._lock:
            for k in keys:
                row = self.conn.execute("SELECT mode FROM twin_modes WHERE contact_key=?", (k,)).fetchone()
                if row:
                    return normalize_mode(row["mode"])
        return DEFAULT_MODE

    def set_mode(self, contact_key: str, mode: str, tg_id: int | None = None) -> str:
        m = normalize_mode(mode)
        key = f"id:{tg_id}" if tg_id else _norm(contact_key)
        with self._lock:
            self.conn.execute(
                "INSERT INTO twin_modes(contact_key,tg_id,mode,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(contact_key) DO UPDATE SET mode=excluded.mode, updated_at=excluded.updated_at",
                (key, tg_id, m, time.time()),
            )
        return m

    def list_modes(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT contact_key,tg_id,mode,updated_at FROM twin_modes ORDER BY updated_at DESC"
            )]

    # ---- contact profiles ----------------------------------------
    def save_profile(self, profile: ContactProfile) -> None:
        key = f"id:{profile.tg_id}" if profile.tg_id else _norm(profile.contact_key)
        with self._lock:
            self.conn.execute(
                "INSERT INTO twin_profiles(contact_key,tg_id,title,profile_json,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(contact_key) DO UPDATE SET tg_id=COALESCE(excluded.tg_id,twin_profiles.tg_id), "
                "title=excluded.title, profile_json=excluded.profile_json, updated_at=excluded.updated_at",
                (key, profile.tg_id, profile.title, profile.to_json(), time.time()),
            )

    def get_profile(self, contact_key: str, tg_id: int | None = None) -> ContactProfile | None:
        keys = [k for k in (f"id:{tg_id}" if tg_id else None, _norm(contact_key)) if k]
        with self._lock:
            for k in keys:
                row = self.conn.execute("SELECT profile_json FROM twin_profiles WHERE contact_key=?", (k,)).fetchone()
                if row:
                    return ContactProfile.from_json(row["profile_json"])
        return None

    def list_profiles(self) -> list[ContactProfile]:
        with self._lock:
            rows = self.conn.execute("SELECT profile_json FROM twin_profiles ORDER BY updated_at DESC").fetchall()
        return [ContactProfile.from_json(r["profile_json"]) for r in rows]

    # ---- facts --------------------------------------------------
    def set_fact(self, key: str, status: str, value: str = "") -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO twin_facts(key,status,value,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET status=excluded.status, value=excluded.value, updated_at=excluded.updated_at",
                (_norm(key), status.upper(), value, time.time()),
            )

    def get_fact(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT key,status,value FROM twin_facts WHERE key=?", (_norm(key),)).fetchone()
        return dict(row) if row else None

    # ---- conversation state ----------------------------------
    def get_conv_state(self, chat_id: int) -> str | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT state_json FROM twin_conv_state WHERE chat_id=?", (chat_id,)
            ).fetchone()
        return row["state_json"] if row else None

    def save_conv_state(self, chat_id: int, contact_key: str, state_json: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO twin_conv_state(chat_id,contact_key,state_json,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(chat_id) DO UPDATE SET contact_key=excluded.contact_key, "
                "state_json=excluded.state_json, updated_at=excluded.updated_at",
                (chat_id, _norm(contact_key), state_json, time.time()),
            )

    # ---- twin drafts (DRAFT / SMART REPLY previews) ----------
    def add_twin_draft(self, chat_id: int, contact_key: str, incoming: str, plan_json: str, mode: str) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO twin_drafts(chat_id,contact_key,incoming,plan_json,mode,created_at) VALUES(?,?,?,?,?,?)",
                (chat_id, _norm(contact_key), incoming[:2000], plan_json, mode, time.time()),
            )
            extra = self.conn.execute("SELECT id FROM twin_drafts ORDER BY id DESC LIMIT -1 OFFSET 60").fetchall()
            if extra:
                ids = tuple(r["id"] for r in extra)
                self.conn.execute(f"DELETE FROM twin_drafts WHERE id IN ({','.join('?' * len(ids))})", ids)
            return int(cur.lastrowid)

    def recent_twin_drafts(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM twin_drafts ORDER BY id DESC LIMIT ?", (limit,)
            )]

    # ---- shadow mode -------------------------------------------
    def record_prediction(
        self,
        incoming: str,
        prediction: str,
        *,
        contact_key: str = "",
        prediction_msgs: list[str] | None = None,
        pred_action: str = "REPLY",
        intent: str = "",
    ) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO twin_shadow(contact_key,incoming,prediction,prediction_msgs,pred_action,intent,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    _norm(contact_key),
                    incoming,
                    prediction,
                    json.dumps(prediction_msgs or [], ensure_ascii=False),
                    pred_action,
                    intent,
                    time.time(),
                ),
            )
            return int(cur.lastrowid)

    def open_predictions_older_than(self, age_sec: float) -> list[dict[str, Any]]:
        cutoff = time.time() - age_sec
        with self._lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM twin_shadow WHERE resolved_at IS NULL AND created_at < ?", (cutoff,)
            )]

    def open_prediction(self, contact_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM twin_shadow WHERE contact_key=? AND resolved_at IS NULL ORDER BY id DESC LIMIT 1",
                (_norm(contact_key),),
            ).fetchone()
        return dict(row) if row else None

    def resolve_prediction(
        self,
        shadow_id: int,
        real_reply: str,
        *,
        real_msgs: list[str] | None = None,
        real_action: str = "REPLY",
    ) -> dict[str, Any]:
        with self._lock:
            row = self.conn.execute("SELECT * FROM twin_shadow WHERE id=?", (shadow_id,)).fetchone()
            if not row:
                raise KeyError(f"shadow row {shadow_id} not found")
            row = dict(row)
            pred_msgs = json.loads(row.get("prediction_msgs") or "[]")
            scores = owner_similarity_score(
                row["prediction"],
                real_reply,
                pred_msgs=pred_msgs or None,
                real_msgs=real_msgs,
                pred_action=row.get("pred_action") or "REPLY",
                real_action=real_action,
            )
            verdict = "good" if scores["OWNER_SIMILARITY_SCORE"] >= 0.6 else "bad"
            self.conn.execute(
                "UPDATE twin_shadow SET real_reply=?, real_msgs=?, real_action=?, scores=?, verdict=?, resolved_at=? WHERE id=?",
                (
                    real_reply,
                    json.dumps(real_msgs or [], ensure_ascii=False),
                    real_action,
                    json.dumps(scores, ensure_ascii=False),
                    verdict,
                    time.time(),
                    shadow_id,
                ),
            )
        return scores

    def mark_verdict(self, shadow_id: int, verdict: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE twin_shadow SET verdict=? WHERE id=?", (verdict, shadow_id))

    def shadow_rows(
        self, limit: int = 50, resolved_only: bool = True, include_replay: bool = False
    ) -> list[dict[str, Any]]:
        clauses = []
        if resolved_only:
            clauses.append("resolved_at IS NOT NULL")
        if not include_replay:
            clauses.append("(contact_key IS NULL OR contact_key NOT LIKE 'replay:%')")
        q = "SELECT * FROM twin_shadow"
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id DESC LIMIT ?"
        with self._lock:
            return [dict(r) for r in self.conn.execute(q, (limit,))]

    def evaluation_summary(self, include_replay: bool = False) -> dict | None:
        rows = self.shadow_rows(limit=500, resolved_only=True, include_replay=include_replay)
        samples = []
        for r in rows:
            try:
                samples.append(json.loads(r.get("scores") or "null"))
            except (ValueError, TypeError):
                continue
        return aggregate_similarity([s for s in samples if s])
