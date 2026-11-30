from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .secrets import redact

BIZ_CACHE_DAYS = 14  # how long incoming messages are remembered for the edited/deleted cards
BIZ_CACHE_MAX_ROWS = 5000


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chats (
    chat_id INTEGER PRIMARY KEY,
    chat_type TEXT NOT NULL,
    title TEXT,
    mode TEXT NOT NULL,
    persona TEXT,
    last_bot_ts REAL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    user_id INTEGER,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    tg_message_id INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat_created ON messages(chat_id, created_at);

CREATE TABLE IF NOT EXISTS processed_updates (
    update_id INTEGER PRIMARY KEY,
    seen_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_seen REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS business_connections (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    user_chat_id INTEGER,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    can_reply INTEGER NOT NULL DEFAULT 1,
    rights_json TEXT,
    username TEXT,
    first_name TEXT,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    business_connection_id TEXT,
    incoming TEXT NOT NULL,
    draft TEXT NOT NULL,
    reason TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_drafts_created ON drafts(created_at);

CREATE TABLE IF NOT EXISTS counters (
    key TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""

CHAT_COLUMNS = (
    ("auto_mode", "TEXT DEFAULT 'auto'"),
    ("pause_until", "REAL DEFAULT 0"),
    ("summary", "TEXT"),
    ("business_connection_id", "TEXT"),
    ("excluded", "INTEGER DEFAULT 0"),
    ("last_summary_at", "REAL DEFAULT 0"),
    ("gender", "TEXT"),
    ("relation", "TEXT"),
    ("tone", "TEXT"),
)


class Store:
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
        existing = {row["name"] for row in self.conn.execute("PRAGMA table_info(chats)")}
        for name, spec in CHAT_COLUMNS:
            if name not in existing:
                self.conn.execute(f"ALTER TABLE chats ADD COLUMN {name} {spec}")
        if not self.get_setting("dry_run"):
            self.set_setting("dry_run", "1")
        if not self.get_setting("global_auto"):
            self.set_setting("global_auto", "1")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS voice_lines ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "content TEXT NOT NULL,"
            "source TEXT,"
            "created_at REAL NOT NULL"
            ")"
        )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS stickers ("
            "file_id TEXT PRIMARY KEY,"
            "unique_id TEXT,"
            "emoji TEXT,"
            "source TEXT,"
            "sha TEXT,"
            "created_at REAL NOT NULL"
            ")"
        )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS ratings ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "chat_id INTEGER,"
            "content TEXT NOT NULL,"
            "verdict TEXT NOT NULL,"
            "created_at REAL NOT NULL"
            ")"
        )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS contact_memory ("
            "key TEXT PRIMARY KEY,"
            "tg_id INTEGER,"
            "title TEXT,"
            "summary TEXT,"
            "snippets TEXT,"
            "updated_at REAL NOT NULL"
            ")"
        )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS biz_cache ("
            "chat_id INTEGER NOT NULL,"
            "message_id INTEGER NOT NULL,"
            "from_id INTEGER,"
            "name TEXT,"
            "username TEXT,"
            "kind TEXT NOT NULL DEFAULT 'text',"
            "file_id TEXT,"
            "text TEXT,"
            "created_at REAL NOT NULL,"
            "PRIMARY KEY (chat_id, message_id)"
            ")"
        )

    def cache_biz_message(
        self,
        chat_id: int,
        message_id: int,
        *,
        from_id: int,
        name: str,
        username: str | None,
        kind: str,
        file_id: str,
        text: str,
    ) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO biz_cache(chat_id, message_id, from_id, name, username, kind, file_id, text, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(chat_id, message_id) DO UPDATE SET "
                "from_id=excluded.from_id, name=excluded.name, username=excluded.username, kind=excluded.kind, "
                "file_id=excluded.file_id, text=excluded.text",
                (chat_id, message_id, from_id, name, username, kind, file_id, text, self._now()),
            )

    def get_biz_message(self, chat_id: int, message_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM biz_cache WHERE chat_id=? AND message_id=?", (chat_id, message_id)
            ).fetchone()
        return dict(row) if row else None

    def take_biz_messages(self, chat_id: int, message_ids: list[int]) -> list[dict[str, Any]]:
        """Remove the given messages from the cache and return what was known about them (oldest first)."""
        ids = [int(x) for x in message_ids]
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        with self._lock:
            rows = self.conn.execute(
                f"SELECT * FROM biz_cache WHERE chat_id=? AND message_id IN ({marks}) ORDER BY message_id",
                (chat_id, *ids),
            ).fetchall()
            self.conn.execute(f"DELETE FROM biz_cache WHERE chat_id=? AND message_id IN ({marks})", (chat_id, *ids))
        return [dict(r) for r in rows]

    def clear_biz_cache(self) -> int:
        with self._lock:
            n = self.conn.execute("SELECT COUNT(*) AS n FROM biz_cache").fetchone()["n"]
            self.conn.execute("DELETE FROM biz_cache")
        return int(n)

    def count_biz_cache(self) -> int:
        with self._lock:
            return int(self.conn.execute("SELECT COUNT(*) AS n FROM biz_cache").fetchone()["n"])

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def _now(self) -> float:
        return time.time()

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def get_bool(self, key: str, default: bool = True) -> bool:
        raw = (self.get_setting(key) or ("1" if default else "0")).strip().lower()
        return raw not in {"0", "false", "off", "no"}

    def set_bool(self, key: str, value: bool) -> None:
        self.set_setting(key, "1" if value else "0")

    def get_owner_id(self) -> int:
        raw = self.get_setting("owner_id", "0") or "0"
        try:
            return int(raw)
        except ValueError:
            return 0

    def set_owner_id(self, owner_id: int) -> None:
        self.set_setting("owner_id", str(int(owner_id)))

    def bump(self, key: str, n: int = 1) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO counters(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=value+?",
                (key, n, n),
            )

    def get_counter(self, key: str) -> int:
        with self._lock:
            row = self.conn.execute("SELECT value FROM counters WHERE key=?", (key,)).fetchone()
        return int(row["value"]) if row else 0

    def seen_update(self, update_id: int) -> bool:
        """Return True if this update was already processed. Otherwise mark and return False."""
        now = self._now()
        with self._lock:
            try:
                self.conn.execute(
                    "INSERT INTO processed_updates(update_id, seen_at) VALUES(?, ?)",
                    (int(update_id), now),
                )
                self.conn.execute(
                    "DELETE FROM processed_updates WHERE update_id < ?",
                    (int(update_id) - 10000,),
                )
                return False
            except sqlite3.IntegrityError:
                return True

    def ensure_chat(self, chat_id: int, chat_type: str, title: str | None, default_mode: str) -> dict[str, Any]:
        now = self._now()
        with self._lock:
            row = self.conn.execute("SELECT * FROM chats WHERE chat_id=?", (chat_id,)).fetchone()
            if row:
                self.conn.execute(
                    "UPDATE chats SET chat_type=?, title=?, updated_at=? WHERE chat_id=?",
                    (chat_type, title, now, chat_id),
                )
            else:
                mode = "always" if chat_type == "private" else default_mode
                self.conn.execute(
                    "INSERT INTO chats(chat_id, chat_type, title, mode, persona, last_bot_ts, created_at, updated_at, auto_mode) "
                    "VALUES(?,?,?,?,NULL,0,?,?, 'auto')",
                    (chat_id, chat_type, title, mode, now, now),
                )
            row = self.conn.execute("SELECT * FROM chats WHERE chat_id=?", (chat_id,)).fetchone()
        return dict(row)

    def get_chat(self, chat_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM chats WHERE chat_id=?", (chat_id,)).fetchone()
        return dict(row) if row else None

    def set_mode(self, chat_id: int, mode: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET mode=?, updated_at=? WHERE chat_id=?",
                (mode, self._now(), chat_id),
            )

    def set_auto_mode(self, chat_id: int, auto_mode: str) -> None:
        excluded = 1 if auto_mode == "exclude" else 0
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET auto_mode=?, excluded=?, updated_at=? WHERE chat_id=?",
                (auto_mode, excluded, self._now(), chat_id),
            )

    def set_excluded(self, chat_id: int, excluded: bool) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET excluded=?, auto_mode=?, updated_at=? WHERE chat_id=?",
                (1 if excluded else 0, "exclude" if excluded else "auto", self._now(), chat_id),
            )

    def set_pause_until(self, chat_id: int, until: float) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET pause_until=?, updated_at=? WHERE chat_id=?",
                (until, self._now(), chat_id),
            )

    def set_chat_connection(self, chat_id: int, connection_id: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET business_connection_id=?, updated_at=? WHERE chat_id=?",
                (connection_id, self._now(), chat_id),
            )

    def set_summary(self, chat_id: int, summary: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET summary=?, last_summary_at=?, updated_at=? WHERE chat_id=?",
                (summary, self._now(), self._now(), chat_id),
            )

    def set_persona(self, chat_id: int, persona: str | None) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET persona=?, updated_at=? WHERE chat_id=?",
                (persona, self._now(), chat_id),
            )

    def set_chat_profile(
        self,
        chat_id: int,
        *,
        gender: str | None = None,
        relation: str | None = None,
        tone: str | None = None,
    ) -> None:
        row = self.get_chat(chat_id) or {}
        gender = gender if gender is not None else row.get("gender")
        relation = relation if relation is not None else row.get("relation")
        tone = tone if tone is not None else row.get("tone")
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET gender=?, relation=?, tone=?, updated_at=? WHERE chat_id=?",
                (gender, relation, tone, self._now(), chat_id),
            )

    def touch_bot_reply(self, chat_id: int) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE chats SET last_bot_ts=?, updated_at=? WHERE chat_id=?",
                (self._now(), self._now(), chat_id),
            )

    def add_message(
        self,
        chat_id: int,
        role: str,
        content: str,
        user_id: int | None = None,
        tg_message_id: int | None = None,
        limit: int = 24,
    ) -> None:
        now = self._now()
        with self._lock:
            self.conn.execute(
                "INSERT INTO messages(chat_id, user_id, role, content, tg_message_id, created_at) VALUES(?,?,?,?,?,?)",
                (chat_id, user_id, role, content, tg_message_id, now),
            )
            extra = self.conn.execute(
                "SELECT id FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                (chat_id, limit),
            ).fetchall()
            if extra:
                ids = tuple(r["id"] for r in extra)
                q = ",".join("?" * len(ids))
                old = self.conn.execute(
                    f"SELECT role, content FROM messages WHERE id IN ({q}) ORDER BY id",
                    ids,
                ).fetchall()
                bits = [f"{(r['role'] or '?')[0]}:{(r['content'] or '')[:70]}" for r in old]
                prev = self.conn.execute("SELECT summary FROM chats WHERE chat_id=?", (chat_id,)).fetchone()
                old_sum = str((prev["summary"] if prev else "") or "")
                merged = (old_sum + " | " + " | ".join(bits)).strip(" |")[:500]
                self.conn.execute(
                    "UPDATE chats SET summary=?, last_summary_at=?, updated_at=? WHERE chat_id=?",
                    (merged, now, now, chat_id),
                )
                self.conn.execute(f"DELETE FROM messages WHERE id IN ({q})", ids)

    def history(self, chat_id: int, limit: int = 24) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT role, content, user_id, created_at FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?",
                (chat_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def memory_count(self, chat_id: int) -> int:
        with self._lock:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM messages WHERE chat_id=?", (chat_id,)).fetchone()
        return int(row["n"] if row else 0)

    def clear_memory(self, chat_id: int) -> int:
        with self._lock:
            cur = self.conn.execute("DELETE FROM messages WHERE chat_id=?", (chat_id,))
            self.conn.execute(
                "UPDATE chats SET summary=NULL, last_summary_at=0, updated_at=? WHERE chat_id=?",
                (self._now(), chat_id),
            )
            return int(cur.rowcount or 0)

    def upsert_user(self, user_id: int, username: str | None, first_name: str | None) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO users(user_id, username, first_name, last_seen) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name, last_seen=excluded.last_seen",
                (user_id, username, first_name, self._now()),
            )

    def upsert_connection(self, conn: dict[str, Any]) -> None:
        cid = str(conn.get("id") or "")
        if not cid:
            return
        user = conn.get("user") or {}
        rights = conn.get("rights") or {}
        can_reply = conn.get("can_reply")
        if can_reply is None:
            can_reply = rights.get("can_reply", True)

        with self._lock:
            self.conn.execute(
                "INSERT INTO business_connections(id, user_id, user_chat_id, is_enabled, can_reply, rights_json, username, first_name, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET user_id=excluded.user_id, user_chat_id=excluded.user_chat_id, "
                "is_enabled=excluded.is_enabled, can_reply=excluded.can_reply, rights_json=excluded.rights_json, "
                "username=excluded.username, first_name=excluded.first_name, updated_at=excluded.updated_at",
                (
                    cid,
                    int(user.get("id") or conn.get("user_id") or 0),
                    int(conn.get("user_chat_id") or 0),
                    1 if conn.get("is_enabled", True) else 0,
                    1 if can_reply else 0,
                    json.dumps(rights, ensure_ascii=False) if rights else None,
                    user.get("username"),
                    user.get("first_name"),
                    self._now(),
                ),
            )

    def _row_connection(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        raw = data.get("rights_json")
        if raw:
            try:
                data["rights"] = json.loads(raw)
            except Exception:
                data["rights"] = {}
        return data

    def get_connection(self, connection_id: str | None) -> dict[str, Any] | None:
        if not connection_id:
            return None
        with self._lock:
            row = self.conn.execute("SELECT * FROM business_connections WHERE id=?", (connection_id,)).fetchone()
        return self._row_connection(row) if row else None

    def list_connections(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM business_connections ORDER BY updated_at DESC"
            ).fetchall()
        return [self._row_connection(r) for r in rows]

    def active_connection(self) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM business_connections WHERE is_enabled=1 ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return self._row_connection(row) if row else None

    def add_draft(
        self,
        chat_id: int,
        incoming: str,
        draft: str,
        reason: str,
        business_connection_id: str | None = None,
    ) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO drafts(chat_id, business_connection_id, incoming, draft, reason, created_at) VALUES(?,?,?,?,?,?)",
                (chat_id, business_connection_id, incoming[:4000], draft[:4000], reason, self._now()),
            )
            extra = self.conn.execute(
                "SELECT id FROM drafts ORDER BY id DESC LIMIT -1 OFFSET 80"
            ).fetchall()
            if extra:
                ids = tuple(r["id"] for r in extra)
                q = ",".join("?" * len(ids))
                self.conn.execute(f"DELETE FROM drafts WHERE id IN ({q})", ids)

    def recent_drafts(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, chat_id, business_connection_id, incoming, draft, reason, created_at "
                "FROM drafts ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def last_rateable(self, hint_chat: int | None = None) -> tuple[int | None, str]:
        skip = ("cancelled", "needs_owner", "rejected_quality")
        with self._lock:
            asst = None
            draft = None
            if hint_chat:
                asst = self.conn.execute(
                    "SELECT chat_id, content, created_at FROM messages "
                    "WHERE chat_id=? AND role='assistant' AND content!='' AND content NOT LIKE '[стикер]%' "
                    "ORDER BY id DESC LIMIT 1",
                    (hint_chat,),
                ).fetchone()
                draft = self.conn.execute(
                    "SELECT chat_id, draft AS content, created_at FROM drafts "
                    "WHERE chat_id=? AND draft!='' AND draft!='[стикер]' "
                    "AND reason NOT IN ('cancelled','needs_owner','rejected_quality') "
                    "ORDER BY id DESC LIMIT 1",
                    (hint_chat,),
                ).fetchone()
                picks = [r for r in (asst, draft) if r and str(r["content"] or "").strip()]
                if not picks:
                    return None, ""
                picks.sort(key=lambda r: float(r["created_at"] or 0), reverse=True)
                top = picks[0]
                return int(top["chat_id"]), str(top["content"]).strip()
            draft = self.conn.execute(
                "SELECT chat_id, draft AS content, created_at FROM drafts "
                "WHERE draft!='' AND draft!='[стикер]' "
                "AND reason NOT IN ('cancelled','needs_owner','rejected_quality') "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
            asst = self.conn.execute(
                "SELECT chat_id, content, created_at FROM messages "
                "WHERE role='assistant' AND content!='' AND content NOT LIKE '[стикер]%' "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        picks = [r for r in (asst, draft) if r and str(r["content"] or "").strip()]
        if not picks:
            return None, ""
        picks.sort(key=lambda r: float(r["created_at"] or 0), reverse=True)
        top = picks[0]
        return int(top["chat_id"]), str(top["content"]).strip()

    def log_event(self, level: str, kind: str, message: str, keep: int = 400) -> None:
        now = self._now()
        with self._lock:
            self.conn.execute(
                "INSERT INTO events(level, kind, message, created_at) VALUES(?,?,?,?)",
                (level, kind, redact(message)[:4000], now),
            )
            extra = self.conn.execute(
                "SELECT id FROM events ORDER BY id DESC LIMIT -1 OFFSET ?",
                (keep,),
            ).fetchall()
            if extra:
                ids = tuple(r["id"] for r in extra)
                q = ",".join("?" * len(ids))
                self.conn.execute(f"DELETE FROM events WHERE id IN ({q})", ids)

    def prune_housekeeping(self) -> None:
        now = self._now()
        with self._lock:
            self.conn.execute("DELETE FROM events WHERE created_at < ?", (now - 3 * 86400,))
            self.conn.execute("DELETE FROM biz_cache WHERE created_at < ?", (now - BIZ_CACHE_DAYS * 86400,))
            self.conn.execute(
                "DELETE FROM biz_cache WHERE rowid IN "
                "(SELECT rowid FROM biz_cache ORDER BY created_at DESC LIMIT -1 OFFSET ?)",
                (BIZ_CACHE_MAX_ROWS,),
            )
            extra = self.conn.execute(
                "SELECT id FROM drafts ORDER BY id DESC LIMIT -1 OFFSET 80"
            ).fetchall()
            if extra:
                ids = tuple(r["id"] for r in extra)
                q = ",".join("?" * len(ids))
                self.conn.execute(f"DELETE FROM drafts WHERE id IN ({q})", ids)
            extra_m = self.conn.execute(
                "SELECT id FROM messages ORDER BY id DESC LIMIT -1 OFFSET 25000"
            ).fetchall()
            if extra_m:
                ids = tuple(r["id"] for r in extra_m)
                q = ",".join("?" * len(ids))
                self.conn.execute(f"DELETE FROM messages WHERE id IN ({q})", ids)

    def recent_events(self, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT level, kind, message, created_at FROM events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_chats(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.chat_id=c.chat_id) AS memory_count "
                "FROM chats c ORDER BY c.updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def paused_chats(self, now: float | None = None) -> list[dict[str, Any]]:
        now = now if now is not None else self._now()
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM chats WHERE auto_mode IN ('paused','exclude') OR excluded=1 OR pause_until > ? ORDER BY updated_at DESC",
                (now,),
            ).fetchall()
        return [dict(r) for r in rows]

    def managed_chats(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM chats WHERE business_connection_id IS NOT NULL AND business_connection_id != '' ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict[str, int]:
        with self._lock:
            chats = self.conn.execute("SELECT COUNT(*) AS n FROM chats").fetchone()["n"]
            msgs = self.conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()["n"]
            users = self.conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
            updates = self.conn.execute("SELECT COUNT(*) AS n FROM processed_updates").fetchone()["n"]
            drafts = self.conn.execute("SELECT COUNT(*) AS n FROM drafts").fetchone()["n"]
            connections = self.conn.execute("SELECT COUNT(*) AS n FROM business_connections").fetchone()["n"]
            enabled = self.conn.execute(
                "SELECT COUNT(*) AS n FROM business_connections WHERE is_enabled=1"
            ).fetchone()["n"]
        return {
            "chats": int(chats),
            "messages": int(msgs),
            "users": int(users),
            "processed_updates": int(updates),
            "drafts": int(drafts),
            "connections": int(connections),
            "enabled_connections": int(enabled),
            "messages_processed": self.get_counter("messages_processed"),
            "replies_generated": self.get_counter("replies_generated"),
            "replies_sent": self.get_counter("replies_sent"),
            "needs_owner": self.get_counter("needs_owner"),
        }

    def add_voice(self, content: str, source: str = "live") -> None:
        text = (content or "").strip()
        if not text:
            return
        with self._lock:
            self.conn.execute(
                "INSERT INTO voice_lines(content, source, created_at) VALUES(?,?,?)",
                (text[:500], source, self._now()),
            )
            extra = self.conn.execute(
                "SELECT id FROM voice_lines ORDER BY id DESC LIMIT -1 OFFSET 400"
            ).fetchall()
            if extra:
                ids = tuple(r["id"] for r in extra)
                q = ",".join("?" * len(ids))
                self.conn.execute(f"DELETE FROM voice_lines WHERE id IN ({q})", ids)

    def voice_lines(self, limit: int = 250) -> list[str]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT content FROM voice_lines ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [str(r["content"]) for r in reversed(rows)]

    def upsert_contact_memory(
        self,
        key: str,
        title: str,
        snippets: list[str],
        tg_id: int | None = None,
    ) -> None:
        key = re.sub(r"\s+", " ", (key or "").strip().lower())
        if not key:
            return
        snip = json.dumps([s for s in snippets if s][-16:], ensure_ascii=False)
        summary = " | ".join(snippets[-8:])[:500]
        now = self._now()
        with self._lock:
            self.conn.execute(
                "INSERT INTO contact_memory(key, tg_id, title, summary, snippets, updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET title=excluded.title, summary=excluded.summary, "
                "snippets=excluded.snippets, tg_id=COALESCE(excluded.tg_id, contact_memory.tg_id), updated_at=excluded.updated_at",
                (key, tg_id, (title or key)[:80], summary, snip, now),
            )
            if tg_id:
                idkey = f"id:{int(tg_id)}"
                self.conn.execute(
                    "INSERT INTO contact_memory(key, tg_id, title, summary, snippets, updated_at) VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET title=excluded.title, summary=excluded.summary, "
                    "snippets=excluded.snippets, updated_at=excluded.updated_at",
                    (idkey, int(tg_id), (title or key)[:80], summary, snip, now),
                )

    def find_contact_memory(self, *names: str, tg_id: int | None = None) -> dict[str, Any] | None:
        keys: list[str] = []
        if tg_id:
            keys.append(f"id:{int(tg_id)}")
        for raw in names:
            n = re.sub(r"\s+", " ", (raw or "").strip().lower())
            n = n.lstrip("@")
            if not n:
                continue
            keys.append(n)
            w = n.split()[0]
            keys.append(w)
            if w.endswith("ка") and len(w) > 4:
                keys.append(w[:-2] + "а")
        seen: set[str] = set()
        with self._lock:
            for k in keys:
                if not k or k in seen:
                    continue
                seen.add(k)
                row = self.conn.execute("SELECT * FROM contact_memory WHERE key=?", (k,)).fetchone()
                if row:
                    return dict(row)
            for k in keys:
                if not k or k.startswith("id:") or len(k) < 4:
                    continue
                row = self.conn.execute(
                    "SELECT * FROM contact_memory WHERE key LIKE ? AND key NOT LIKE 'id:%' LIMIT 1",
                    (k[:4] + "%",),
                ).fetchone()
                if row:
                    return dict(row)
        return None

    def contact_memory_count(self) -> int:
        with self._lock:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM contact_memory").fetchone()
        return int(row["n"] if row else 0)

    def memory_prompt(self, mem: dict[str, Any] | None) -> str:
        if not mem:
            return ""
        raw = mem.get("snippets") or "[]"
        try:
            lines = json.loads(raw) if isinstance(raw, str) else list(raw)
        except Exception:
            lines = []
        body = "\n".join(str(x) for x in lines[-6:] if x)
        if not body:
            body = str(mem.get("summary") or "")[:280]
        title = mem.get("title") or ""
        return f"память {title} (я=ты):\n{body}"[:700]

    def append_contact_exchange(
        self,
        *names: str,
        them: str,
        me: str,
        tg_id: int | None = None,
    ) -> None:
        them = re.sub(r"\[[^\]]*\]", " ", them or "")
        me = re.sub(r"\[[^\]]*\]", " ", me or "")
        them = re.sub(r"\s+", " ", them).strip()[:140]
        me = re.sub(r"\s+", " ", me).strip()[:140]
        if len(them) < 2 or len(me) < 2:
            return
        mem = self.find_contact_memory(*names, tg_id=tg_id)
        lines: list[str] = []
        if mem:
            raw = mem.get("snippets") or "[]"
            try:
                lines = json.loads(raw) if isinstance(raw, str) else list(raw)
            except Exception:
                lines = []
        lines.append(f"они: {them}")
        lines.append(f"я: {me}")
        key = str((mem or {}).get("key") or "")
        if not key:
            for n in names:
                n = re.sub(r"\s+", " ", (n or "").strip().lower())
                if n and not n.startswith("id:"):
                    key = n.split()[0]
                    break
        if not key:
            return
        title = str((mem or {}).get("title") or names[0] or key)
        self.upsert_contact_memory(key, title, lines[-20:], tg_id=tg_id)

    def add_rating(self, chat_id: int, content: str, verdict: str) -> None:
        text = (content or "").strip()
        if not text or verdict not in {"good", "bad"}:
            return
        with self._lock:
            self.conn.execute(
                "INSERT INTO ratings(chat_id, content, verdict, created_at) VALUES(?,?,?,?)",
                (chat_id, text[:400], verdict, self._now()),
            )
        if verdict == "good":
            self.add_voice(text, source="good")
        else:
            self.add_voice(text, source="bad")

    def rated_lines(self, verdict: str, chat_id: int | None = None, limit: int = 6) -> list[str]:
        with self._lock:
            if chat_id:
                rows = self.conn.execute(
                    "SELECT content FROM ratings WHERE verdict=? AND chat_id=? ORDER BY id DESC LIMIT ?",
                    (verdict, chat_id, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT content FROM ratings WHERE verdict=? ORDER BY id DESC LIMIT ?",
                    (verdict, limit),
                ).fetchall()
        return [str(r["content"]) for r in rows]

    def owner_outgoing(self, owner_id: int, limit: int = 250) -> list[str]:
        if not owner_id:
            return []
        with self._lock:
            rows = self.conn.execute(
                "SELECT content FROM messages WHERE user_id=? AND role='assistant' ORDER BY id DESC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
        return [str(r["content"]) for r in reversed(rows)]

    def add_sticker(
        self,
        file_id: str,
        unique_id: str | None = None,
        emoji: str | None = None,
        source: str = "live",
        sha: str | None = None,
    ) -> None:
        if not file_id:
            return
        with self._lock:
            self.conn.execute(
                "INSERT INTO stickers(file_id, unique_id, emoji, source, sha, created_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(file_id) DO UPDATE SET emoji=COALESCE(excluded.emoji, stickers.emoji), "
                "unique_id=COALESCE(excluded.unique_id, stickers.unique_id)",
                (file_id, unique_id, emoji, source, sha, self._now()),
            )

    def has_sticker_sha(self, sha: str) -> bool:
        if not sha:
            return False
        with self._lock:
            row = self.conn.execute("SELECT 1 FROM stickers WHERE sha=? LIMIT 1", (sha,)).fetchone()
        return bool(row)

    def sticker_count(self) -> int:
        with self._lock:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM stickers").fetchone()
        return int(row["n"] if row else 0)

    def sticker_with_emoji(self, emoji: str) -> str | None:
        """Стикер ровно с этим эмодзи; без запасного «любого» — случайный стикер не к месту."""
        if not emoji:
            return None
        with self._lock:
            row = self.conn.execute(
                "SELECT file_id FROM stickers WHERE emoji=? ORDER BY RANDOM() LIMIT 1", (emoji,)
            ).fetchone()
        return str(row["file_id"]) if row else None

    def pick_sticker(self, emoji: str | None = None) -> str | None:
        with self._lock:
            if emoji:
                row = self.conn.execute(
                    "SELECT file_id FROM stickers WHERE emoji=? ORDER BY RANDOM() LIMIT 1",
                    (emoji,),
                ).fetchone()
                if row:
                    return str(row["file_id"])
            row = self.conn.execute("SELECT file_id FROM stickers ORDER BY RANDOM() LIMIT 1").fetchone()
        return str(row["file_id"]) if row else None
